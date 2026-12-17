"""Deterministic context composition without an LLM or database."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import logging
from typing import Iterable, Sequence

from .contracts import (
    Checkpoint,
    ContextRequest,
    ContextResult,
    ExcludedMessage,
    Message,
)
from .ports import TokenCounter


_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _MessageUnit:
    """An indivisible group of messages for safe tool-trace pruning."""

    messages: tuple[Message, ...]
    tool_only: bool

    @property
    def first_sequence(self) -> int:
        return self.messages[0].sequence


def _message_units(messages: Sequence[Message]) -> list[_MessageUnit]:
    """Build indivisible components from request and tool-call relationships."""
    ordered = tuple(sorted(messages, key=lambda item: item.sequence))
    parents = list(range(len(ordered)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        root_left = find(left)
        root_right = find(right)
        if root_left != root_right:
            parents[root_right] = root_left

    request_owner: dict[str, int] = {}
    call_owner: dict[str, int] = {}
    previous_unkeyed_tool: int | None = None
    previous_unkeyed_user: int | None = None
    for index, message in enumerate(ordered):
        if message.request_id is not None:
            previous = request_owner.setdefault(message.request_id, index)
            union(index, previous)
            previous_unkeyed_user = None
        elif message.role == "user":
            previous_unkeyed_user = index
        elif previous_unkeyed_user is not None:
            # Without request IDs, keep the user turn and its following
            # assistant/tool events together until the next user message.
            union(index, previous_unkeyed_user)

        call_ids = set(message.tool_call_ids)
        if message.tool_call_id is not None:
            call_ids.add(message.tool_call_id)
        for call_id in call_ids:
            previous = call_owner.setdefault(call_id, index)
            union(index, previous)

        has_identity = message.request_id is not None or bool(call_ids)
        is_tool_trace = message.role == "tool" or bool(call_ids)
        if not has_identity and is_tool_trace:
            if previous_unkeyed_tool is not None:
                union(index, previous_unkeyed_tool)
            previous_unkeyed_tool = index
        else:
            previous_unkeyed_tool = None

    components: dict[int, list[Message]] = {}
    for index, message in enumerate(ordered):
        components.setdefault(find(index), []).append(message)

    units: list[_MessageUnit] = []
    for group in components.values():
        group_tuple = tuple(sorted(group, key=lambda item: item.sequence))
        tool_only = all(
            item.role == "tool"
            or item.tool_call_id is not None
            or bool(item.tool_call_ids)
            for item in group_tuple
        )
        units.append(_MessageUnit(group_tuple, tool_only))

    return sorted(units, key=lambda unit: unit.first_sequence)


def _count(counter: TokenCounter, text: str) -> int:
    amount = counter.count_text(text)
    if amount < 0:
        raise ValueError("TokenCounter returned a negative token count")
    return amount


def _message_cost(counter: TokenCounter, message: Message) -> int:
    # Include role and separators so content-only estimates do not undercount.
    return _count(counter, f"{message.role}: {message.content}\n")


def _messages_cost(counter: TokenCounter, messages: Iterable[Message]) -> int:
    return sum(_message_cost(counter, message) for message in messages)


def build_context(
    request: ContextRequest,
    token_counter: TokenCounter,
) -> ContextResult:
    """Build a deterministic context view.

    The first user turn and current turn are protected. When needed, complete
    older turns are omitted before recent turns; tool traces are indivisible.
    The current message is always retained, even when it alone exceeds budget.
    """
    messages = tuple(sorted(request.messages, key=lambda item: item.sequence))
    if len({item.message_id for item in messages}) != len(messages):
        raise ValueError("duplicate message_id in transcript input")
    if len({item.sequence for item in messages}) != len(messages):
        raise ValueError("duplicate sequence in transcript input")

    current_matches = [
        item for item in messages if item.message_id == request.current_message_id
    ]
    if len(current_matches) != 1:
        raise ValueError("current_message_id must identify exactly one transcript message")
    current = current_matches[0]

    checkpoint = request.checkpoint
    if checkpoint and checkpoint.covered_range.conversation_id != request.conversation_id:
        raise ValueError("checkpoint belongs to a different conversation")
    if checkpoint and (
        checkpoint.covered_range.start_sequence
        <= current.sequence
        <= checkpoint.covered_range.end_sequence
    ):
        raise ValueError("checkpoint must not cover the current message")

    excluded: list[ExcludedMessage] = list()
    active = list(messages)
    if checkpoint:
        covered = checkpoint.covered_range
        retained: list[Message] = []
        for message in active:
            if covered.start_sequence <= message.sequence <= covered.end_sequence:
                excluded.append(
                    ExcludedMessage(
                        message.message_id,
                        message.sequence,
                        "represented_by_checkpoint",
                    )
                )
            else:
                retained.append(message)
        active = retained

    # The current message must remain available as its original, unmodified entry.
    if current not in active:
        active.append(current)
        active.sort(key=lambda item: item.sequence)
        excluded = [
            item for item in excluded if item.message_id != current.message_id
        ]

    units = _message_units(active)
    kept_ids = {item.message_id for item in active}
    recovered_ids = [item.message_id for item in request.recovered_messages]
    if len(set(recovered_ids)) != len(recovered_ids):
        raise ValueError("duplicate message_id in recovered history")

    recovered_by_id = {
        item.message_id: item
        for item in request.recovered_messages
        if item.message_id not in kept_ids
    }
    recovered = tuple(sorted(recovered_by_id.values(), key=lambda item: item.sequence))

    active_sequences = {item.sequence for item in active}
    recovered_sequences: set[int] = set()
    for item in recovered:
        if item.sequence in active_sequences or item.sequence in recovered_sequences:
            raise ValueError("duplicate sequence across transcript and recovered history")
        recovered_sequences.add(item.sequence)

    available = request.token_budget - request.reserved_tokens
    current_cost = _message_cost(token_counter, current)
    current_fits = current_cost <= available

    selected_checkpoint = checkpoint
    selected_units = list(units)
    selected_recovered = list(recovered)

    def total_cost() -> int:
        message_list = [
            message
            for unit in selected_units
            for message in unit.messages
        ]
        value = _messages_cost(token_counter, message_list)
        value += _messages_cost(token_counter, selected_recovered)
        if selected_checkpoint:
            value += _count(token_counter, selected_checkpoint.content)
        return value

    # Prune only complete tool-only units, oldest first. Never split a trace.
    for unit in units:
        if total_cost() <= available:
            break
        if not unit.tool_only or current in unit.messages:
            continue
        selected_units.remove(unit)
        for message in unit.messages:
            excluded.append(
                ExcludedMessage(
                    message.message_id,
                    message.sequence,
                    "old_tool_trace_pruned_to_fit_budget",
                )
            )

    # If tool pruning is insufficient, omit complete older conversation units.
    # Preserve the first user contribution and the unit containing the current
    # message. Units remain indivisible, including linked tool traces.
    first_user = next((item for item in messages if item.role == "user"), None)
    protected_ids = {current.message_id}
    if first_user is not None:
        protected_ids.add(first_user.message_id)
    protected_units = {
        id(unit) for unit in units
        if any(item.message_id in protected_ids for item in unit.messages)
    }
    for unit in units:
        if total_cost() <= available:
            break
        if unit in selected_units and id(unit) not in protected_units:
            selected_units.remove(unit)
            for message in unit.messages:
                excluded.append(ExcludedMessage(message.message_id, message.sequence, "older_turn_omitted_to_fit_budget"))

    # Retrieved history is optional material supplied by the caller. Drop the
    # oldest retrieved fragments first, with an explicit reason, if necessary.
    for message in recovered:
        if total_cost() <= available:
            break
        if message in selected_recovered:
            selected_recovered.remove(message)
            excluded.append(
                ExcludedMessage(
                    message.message_id,
                    message.sequence,
                    "recovered_fragment_omitted_to_fit_budget",
                )
            )

    # A checkpoint is a derived convenience, not a reason to lose live messages.
    if selected_checkpoint and total_cost() > available:
        selected_checkpoint = None
        # Without the checkpoint, its source messages must be restored.
        excluded = [item for item in excluded if item.reason != "represented_by_checkpoint"]
        # Discard pruning decisions made against the checkpoint-backed view.
        # The source transcript is authoritative and must be evaluated afresh.
        transcript_ids = {item.message_id for item in messages}
        excluded = [item for item in excluded if item.message_id not in transcript_ids]
        selected_units = _message_units(messages)
        first_user = next((item for item in messages if item.role == "user"), None)
        protected_ids = {current.message_id}
        if first_user is not None:
            protected_ids.add(first_user.message_id)
        protected_units = {
            id(unit) for unit in selected_units
            if any(item.message_id in protected_ids for item in unit.messages)
        }

        # Reapply the complete normal policy: tool traces first, then older
        # complete turns. Never split a unit or remove the anchor/current turn.
        for unit in selected_units:
            if total_cost() <= available:
                break
            if id(unit) not in protected_units and unit.tool_only:
                selected_units.remove(unit)
                for message in unit.messages:
                    excluded.append(
                        ExcludedMessage(
                            message.message_id,
                            message.sequence,
                            "old_tool_trace_pruned_to_fit_budget",
                        )
                    )

        for unit in selected_units:
            if total_cost() <= available:
                break
            if id(unit) not in protected_units:
                selected_units.remove(unit)
                for message in unit.messages:
                    excluded.append(
                        ExcludedMessage(
                            message.message_id,
                            message.sequence,
                            "older_turn_omitted_to_fit_budget",
                        )
                    )

    selected_messages = tuple(
        sorted(
            (message for unit in selected_units for message in unit.messages),
            key=lambda item: item.sequence,
        )
    )
    estimated = (
        _messages_cost(token_counter, selected_messages)
        + _messages_cost(token_counter, selected_recovered)
        + (
            _count(token_counter, selected_checkpoint.content)
            if selected_checkpoint
            else 0
        )
    )

    result = ContextResult(
        messages=selected_messages,
        checkpoint=selected_checkpoint,
        recovered_messages=tuple(selected_recovered),
        estimated_tokens=estimated,
        available_tokens=available,
        excluded=tuple(sorted(excluded, key=lambda item: item.sequence)),
        current_message_fits=current_fits,
        budget_exceeded=estimated > available,
    )
    exclusion_counts = dict(Counter(item.reason for item in result.excluded))
    _logger.debug(
        "context_composition_completed",
        extra={
            "event": "context_composition_completed",
            "input_message_count": len(messages),
            "selected_message_count": len(result.messages),
            "recovered_message_count": len(result.recovered_messages),
            "excluded_message_count": len(result.excluded),
            "exclusion_counts": exclusion_counts,
            "checkpoint_included": result.checkpoint is not None,
            "estimated_tokens": result.estimated_tokens,
            "available_tokens": result.available_tokens,
            "current_message_fits": result.current_message_fits,
            "budget_exceeded": result.budget_exceeded,
        },
    )
    return result
