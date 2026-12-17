"""Deterministic validation of generated checkpoint content."""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Sequence

from .contracts import Message, MessageRange


_MESSAGE_REFERENCE = re.compile(r"\(source:([^()<>\s]+)\)")
_ANY_MESSAGE_ID = re.compile(r"(?<![\w-])(?:m[-_][A-Za-z0-9_-]+|m\d+)(?![\w-])")
_SEQUENCE_REFERENCE = re.compile(r"\[seq:(\d+)\]", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CheckpointContentValidation:
    """Deterministic validation findings; this is not proof of semantic truth."""

    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors


def normalize_source_references(
    content: str,
    source_messages: Sequence[Message],
) -> str:
    """Normalize only parenthesized IDs that exactly match supplied messages.

    Repairs an unambiguous formatting omission such as (m12) without guessing
    from sequence numbers or changing unknown IDs and ordinary text. Validation
    remains responsible for rejecting every other malformed form.
    """
    source_ids = {message.message_id for message in source_messages}
    if not source_ids or not isinstance(content, str):
        return content

    def replace_reference(match: re.Match[str]) -> str:
        message_id = match.group(1)
        if message_id in source_ids:
            return f"(source:{message_id})"
        return match.group(0)

    return re.sub(r"\\(([^()\\s]+)\\)", replace_reference, content)

def validate_checkpoint_content(
    content: str,
    expected_range: MessageRange,
    source_messages: Sequence[Message],
) -> CheckpointContentValidation:
    """Check basic content integrity and every explicit source reference.

    This catches malformed/empty output and references to messages or sequence
    positions outside the supplied source range. It deliberately does not claim
    to understand natural-language meaning or prove that every statement is true.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(content, str) or not content.strip():
        errors.append("checkpoint content must not be empty")
        return CheckpointContentValidation(tuple(errors), tuple(warnings))

    ordered = tuple(sorted(source_messages, key=lambda item: item.sequence))
    expected_sequences = tuple(
        range(expected_range.start_sequence, expected_range.end_sequence + 1)
    )
    actual_sequences = tuple(item.sequence for item in ordered)

    if any(item.conversation_id != expected_range.conversation_id for item in ordered):
        errors.append("source messages belong to a different conversation")
    if actual_sequences != expected_sequences:
        errors.append("source messages must exactly cover the expected range")
    if len({item.message_id for item in ordered}) != len(ordered):
        errors.append("source messages contain duplicate message IDs")

    source_ids = {item.message_id for item in ordered}
    valid_reference_spans = [match.span() for match in _MESSAGE_REFERENCE.finditer(content)]
    references = _MESSAGE_REFERENCE.findall(content)
    for reference in references:
        if reference not in source_ids:
            errors.append(f"unknown source message reference: {reference}")

    # Message IDs must use the explicit (source:<exact-id>) syntax. Bare IDs,
    # angle-bracket examples, and informal source lists are not valid citations.
    unmasked = list(content)
    for start, end in valid_reference_spans:
        unmasked[start:end] = " " * (end - start)
    for malformed in _ANY_MESSAGE_ID.findall("".join(unmasked)):
        errors.append(f"malformed source message reference: {malformed}")

    for raw_sequence in _SEQUENCE_REFERENCE.findall(content):
        sequence = int(raw_sequence)
        if sequence not in expected_sequences:
            errors.append(f"source sequence reference is outside the range: {sequence}")

    if not _MESSAGE_REFERENCE.search(content) and not _ANY_MESSAGE_ID.search(content) and not _SEQUENCE_REFERENCE.search(content):
        warnings.append("checkpoint contains no explicit source references")

    # Preserve order while avoiding duplicate findings.
    return CheckpointContentValidation(
        errors=tuple(dict.fromkeys(errors)),
        warnings=tuple(dict.fromkeys(warnings)),
    )
