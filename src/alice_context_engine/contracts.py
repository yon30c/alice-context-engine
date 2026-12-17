"""Neutral data contracts shared by the context engine components.

These types describe information and boundaries only. They do not implement
conversation policy, model reasoning, tool selection, or persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class Message:
    """An immutable view of one original transcript entry."""

    conversation_id: str
    sequence: int
    message_id: str
    role: str
    content: str
    message_type: str | None = None
    request_id: str | None = None
    request_status: str | None = None
    created_at: datetime | None = None
    tool_call_id: str | None = None
    tool_call_ids: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.conversation_id:
            raise ValueError("conversation_id must not be empty")
        if self.sequence < 0:
            raise ValueError("sequence must be non-negative")
        if not self.message_id:
            raise ValueError("message_id must not be empty")
        if not self.role:
            raise ValueError("role must not be empty")


@dataclass(frozen=True, slots=True)
class MessageRange:
    """Inclusive sequence range within one conversation."""

    conversation_id: str
    start_sequence: int
    end_sequence: int

    def __post_init__(self) -> None:
        if not self.conversation_id:
            raise ValueError("conversation_id must not be empty")
        if self.start_sequence < 0 or self.end_sequence < 0:
            raise ValueError("sequences must be non-negative")
        if self.start_sequence > self.end_sequence:
            raise ValueError("start_sequence must be <= end_sequence")

    @property
    def size(self) -> int:
        """Number of sequence positions in this inclusive range."""
        return self.end_sequence - self.start_sequence + 1


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Validated derived representation of a continuous transcript range."""

    checkpoint_id: str
    covered_range: MessageRange
    content: str
    format_version: int
    created_at: datetime
    validated: bool

    def __post_init__(self) -> None:
        if not self.checkpoint_id:
            raise ValueError("checkpoint_id must not be empty")
        if not self.content.strip():
            raise ValueError("checkpoint content must not be empty")
        if self.format_version < 1:
            raise ValueError("format_version must be >= 1")
        if not self.validated:
            raise ValueError("only validated checkpoints may enter the core")


@dataclass(frozen=True, slots=True)
class ExcludedMessage:
    """A message omitted from one context composition, with an explicit reason."""

    message_id: str
    sequence: int
    reason: str


@dataclass(frozen=True, slots=True)
class ContextRequest:
    """Inputs for composing one temporary context view."""

    conversation_id: str
    current_message_id: str
    messages: tuple[Message, ...]
    token_budget: int
    reserved_tokens: int = 0
    checkpoint: Checkpoint | None = None
    recovered_messages: tuple[Message, ...] = ()

    def __post_init__(self) -> None:
        if not self.conversation_id:
            raise ValueError("conversation_id must not be empty")
        if not self.current_message_id:
            raise ValueError("current_message_id must not be empty")
        if self.token_budget < 1:
            raise ValueError("token_budget must be positive")
        if self.reserved_tokens < 0:
            raise ValueError("reserved_tokens must be non-negative")
        if self.reserved_tokens > self.token_budget:
            raise ValueError("reserved_tokens cannot exceed token_budget")
        for message in (*self.messages, *self.recovered_messages):
            if message.conversation_id != self.conversation_id:
                raise ValueError("all messages must belong to the requested conversation")


@dataclass(frozen=True, slots=True)
class ContextResult:
    """A temporary context view plus explicit accounting and exclusions."""

    messages: tuple[Message, ...]
    checkpoint: Checkpoint | None
    recovered_messages: tuple[Message, ...]
    estimated_tokens: int
    available_tokens: int
    excluded: tuple[ExcludedMessage, ...] = ()
    current_message_fits: bool = True
    budget_exceeded: bool = False

    def __post_init__(self) -> None:
        if self.estimated_tokens < 0:
            raise ValueError("estimated_tokens must be non-negative")
        if self.available_tokens < 0:
            raise ValueError("available_tokens must be non-negative")
