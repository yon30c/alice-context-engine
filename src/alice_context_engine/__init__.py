"""Independent context management core for Alice."""

from .context_builder import build_context
from .checkpointing import (
    persist_checkpoint,
    plan_checkpoint_range,
    validate_checkpoint,
)
from .ports import CheckpointStore, HistoryRetriever, TokenCounter
from .prompts import build_checkpoint_prompt
from .validation import CheckpointContentValidation, validate_checkpoint_content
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
    "CheckpointContentValidation",
    "CheckpointStore",
    "ContextRequest",
    "ContextResult",
    "ExcludedMessage",
    "Message",
    "MessageRange",\n    "HistoryRetriever",
    "TokenCounter",
    "build_checkpoint_prompt",
    "build_context",
    "persist_checkpoint",
    "plan_checkpoint_range",
    "validate_checkpoint",
    "validate_checkpoint_content",
]
