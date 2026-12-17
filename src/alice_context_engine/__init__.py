"""Independent context management core for Alice."""

from .context_builder import build_context
from .checkpointing import plan_checkpoint_range, validate_checkpoint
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
    "plan_checkpoint_range",
    "validate_checkpoint",
]
