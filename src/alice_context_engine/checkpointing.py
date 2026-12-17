"""Deterministic checkpoint range planning and structural validation."""

from __future__ import annotations

from collections.abc import Sequence

from .contracts import Checkpoint, Message, MessageRange


def _validate_source_messages(messages: Sequence[Message]) -> tuple[Message, ...]:
    ordered = tuple(sorted(messages, key=lambda item: item.sequence))
    if not ordered:
        return ordered

    conversation_id = ordered[0].conversation_id
    if any(item.conversation_id != conversation_id for item in ordered):
        raise ValueError("all source messages must belong to one conversation")
    if len({item.message_id for item in ordered}) != len(ordered):
        raise ValueError("duplicate message_id in source messages")
    if len({item.sequence for item in ordered}) != len(ordered):
        raise ValueError("duplicate sequence in source messages")

    for previous, current in zip(ordered, ordered[1:]):
        if current.sequence != previous.sequence + 1:
            raise ValueError("source messages must form a contiguous sequence")
    return ordered


def plan_checkpoint_range(
    messages: Sequence[Message],
    checkpoint: Checkpoint | None = None,
    *,
    max_messages: int = 100,
) -> MessageRange | None:
    """Plan the next oldest contiguous range not yet covered by a checkpoint.

    The caller supplies only source messages after the current checkpoint.
    No request status is filtered: failed, pending, and incomplete requests
    remain part of the sequence and therefore part of the planned range.
    """
    if max_messages < 1:
        raise ValueError("max_messages must be positive")

    ordered = _validate_source_messages(messages)
    if checkpoint is None and not ordered:
        return None

    if checkpoint is not None:
        conversation_id = checkpoint.covered_range.conversation_id
        if ordered and ordered[0].conversation_id != conversation_id:
            raise ValueError("checkpoint belongs to a different conversation")
        if ordered and ordered[0].sequence != checkpoint.covered_range.end_sequence + 1:
            raise ValueError("pending messages must begin immediately after the checkpoint")
        if not ordered:
            return None
    else:
        conversation_id = ordered[0].conversation_id

    selected = ordered[:max_messages]
    return MessageRange(
        conversation_id=conversation_id,
        start_sequence=selected[0].sequence,
        end_sequence=selected[-1].sequence,
    )


def validate_checkpoint(
    checkpoint: Checkpoint,
    expected_range: MessageRange,
    source_messages: Sequence[Message],
) -> None:
    """Validate checkpoint coverage against the exact original source range.

    This checks structural coverage and the validated flag. Semantic fidelity
    of generated text is a separate concern handled by the generation pipeline.
    """
    if not checkpoint.validated:
        raise ValueError("checkpoint is not validated")
    if checkpoint.covered_range != expected_range:
        raise ValueError("checkpoint coverage does not match the expected range")
    if expected_range.conversation_id != checkpoint.covered_range.conversation_id:
        raise ValueError("checkpoint belongs to a different conversation")

    ordered = _validate_source_messages(source_messages)
    expected_sequences = tuple(
        range(expected_range.start_sequence, expected_range.end_sequence + 1)
    )
    actual_sequences = tuple(item.sequence for item in ordered)
    if any(item.conversation_id != expected_range.conversation_id for item in ordered):
        raise ValueError("source messages belong to a different conversation")
    if actual_sequences != expected_sequences:
        raise ValueError("source messages must exactly cover the checkpoint range")
