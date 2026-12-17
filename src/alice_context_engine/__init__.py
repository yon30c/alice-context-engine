"""Independent context management core for Alice."""

from .context_builder import build_context
from .ports import TokenCounter
from .contracts import (
    Checkpoint,
    ContextRequest,
    ContextResult,
    ExcludedMessage,
    Message,
    MessageRange,
)

__all__ = [
    "Checkpoint",
    "ContextRequest",
    "ContextResult",
    "ExcludedMessage",
    "Message",
    "MessageRange",
    "TokenCounter",
    "build_context",
]
