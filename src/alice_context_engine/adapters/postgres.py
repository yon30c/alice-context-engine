"""PostgreSQL implementation of the checkpoint store port.

The schema is installed separately from this adapter; see sql/001_checkpoint_store.sql.
The adapter accepts an asyncpg-compatible pool without importing asyncpg in the core.
"""

from __future__ import annotations

from typing import Any

from ..contracts import Checkpoint, MessageRange


class PostgresCheckpointStore:
    """Persist checkpoints and advance each conversation head transactionally."""

    def __init__(self, pool: Any) -> None:
        self._pool = pool

    async def latest_valid(self, conversation_id: str) -> Checkpoint | None:
        query = """
            SELECT c.checkpoint_id, c.conversation_id, c.start_sequence,
                   c.end_sequence, c.content, c.format_version, c.created_at,
                   c.validated
            FROM alice_context.checkpoint_heads AS h
            JOIN alice_context.checkpoints AS c
              ON c.checkpoint_id = h.checkpoint_id
            WHERE h.conversation_id = $1 AND c.validated = TRUE
        """
        async with self._pool.acquire() as connection:
            row = await connection.fetchrow(query, conversation_id)
        return self._checkpoint_from_row(row) if row is not None else None

    async def save(
        self,
        checkpoint: Checkpoint,
        *,
        expected_previous_checkpoint_id: str | None,
    ) -> bool:
        """Insert a checkpoint and move its head using one locked transaction.

        Returns False for a stale predecessor. A continuity violation raises
        ValueError. Any database failure rolls back both the checkpoint row
        and the head update.
        """
        conversation_id = checkpoint.covered_range.conversation_id

        async with self._pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO alice_context.checkpoint_heads
                        (conversation_id, checkpoint_id)
                    VALUES ($1, NULL)
                    ON CONFLICT (conversation_id) DO NOTHING
                    """,
                    conversation_id,
                )
                head = await connection.fetchrow(
                    """
                    SELECT checkpoint_id
                    FROM alice_context.checkpoint_heads
                    WHERE conversation_id = $1
                    FOR UPDATE
                    """,
                    conversation_id,
                )
                current_id = head["checkpoint_id"]

                if current_id != expected_previous_checkpoint_id:
                    return False

                if current_id is not None:
                    previous = await connection.fetchrow(
                        """
                        SELECT end_sequence
                        FROM alice_context.checkpoints
                        WHERE checkpoint_id = $1 AND conversation_id = $2
                        """,
                        current_id,
                        conversation_id,
                    )
                    if previous is None:
                        raise RuntimeError("checkpoint head references a missing checkpoint")
                    if checkpoint.covered_range.start_sequence != previous["end_sequence"] + 1:
                        raise ValueError("checkpoint range must immediately follow current coverage")

                await connection.execute(
                    """
                    INSERT INTO alice_context.checkpoints (
                        checkpoint_id, conversation_id, start_sequence, end_sequence,
                        content, format_version, created_at, validated
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE)
                    """,
                    checkpoint.checkpoint_id,
                    conversation_id,
                    checkpoint.covered_range.start_sequence,
                    checkpoint.covered_range.end_sequence,
                    checkpoint.content,
                    checkpoint.format_version,
                    checkpoint.created_at,
                )
                await connection.execute(
                    """
                    UPDATE alice_context.checkpoint_heads
                    SET checkpoint_id = $2
                    WHERE conversation_id = $1
                    """,
                    conversation_id,
                    checkpoint.checkpoint_id,
                )

        return True

    @staticmethod
    def _checkpoint_from_row(row: Any) -> Checkpoint:
        return Checkpoint(
            checkpoint_id=row["checkpoint_id"],
            covered_range=MessageRange(
                conversation_id=row["conversation_id"],
                start_sequence=row["start_sequence"],
                end_sequence=row["end_sequence"],
            ),
            content=row["content"],
            format_version=row["format_version"],
            created_at=row["created_at"],
            validated=row["validated"],
        )
