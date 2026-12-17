"""Small async ports for infrastructure adapters.

Implementations belong outside the core (for example, PostgreSQL or Ollama).
"""

from __future__ import annotations

from typing import Protocol, Sequence

from .contracts import Checkpoint, Message, MessageRange


class TokenCounter(Protocol):
    """Estimate tokens for text using a model-compatible tokenizer when available."""

    def count_text(self, text: str) -> int:
        """Return a non-negative token estimate for text."""
        ...


class TranscriptReader(Protocol):
    """Read the canonical transcript without mutating it."""

    async def read_range(self, message_range: MessageRange) -> Sequence[Message]:
        """Return original entries in sequence order, including all request states."""
        ...


class CheckpointStore(Protocol):
    """Read and atomically persist validated derived checkpoints."""

    async def latest_valid(self, conversation_id: str) -> Checkpoint | None:
        """Return the latest valid checkpoint for a conversation, if any."""
        ...

    async def save(
        self,
        checkpoint: Checkpoint,
        *,
        expected_previous_checkpoint_id: str | None,
    ) -> bool:
        """Atomically insert content and coverage if the expected predecessor is current.

        Return False when another writer changed the latest checkpoint.
        The adapter must commit checkpoint content and coverage in one transaction.
        """
        ...


class HistoryRetriever(Protocol):
    """Retrieve original transcript fragments on explicit request."""

    async def search(
        self,
        conversation_id: str,
        query: str,
        *,
        limit: int = 10,
    ) -> Sequence[Message]:
        """Return original matching messages ordered by relevance, with provenance."""
        ...


class CheckpointGenerator(Protocol):
    """Generate a proposed checkpoint; persistence and validation are separate."""

    async def generate(
        self,
        message_range: MessageRange,
        messages: Sequence[Message],
        previous_checkpoint: Checkpoint | None = None,
    ) -> str:
        """Return proposed checkpoint text for the supplied continuous range."""
        ...
