"""Opt-in integration tests against a dedicated PostgreSQL test database.

Set ALICE_CONTEXT_TEST_DATABASE_URL and apply sql/001_checkpoint_store.sql
before running this module. Use a disposable database, never Alice's live DB.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import os
import unittest
from datetime import datetime, timezone
from uuid import uuid4

DATABASE_URL = os.environ.get("ALICE_CONTEXT_TEST_DATABASE_URL")
_ENABLED = bool(DATABASE_URL)


@unittest.skipUnless(_ENABLED, "set ALICE_CONTEXT_TEST_DATABASE_URL for PostgreSQL integration tests")
class PostgresCheckpointIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            import asyncpg
        except ImportError as exc:
            self.skipTest("install the optional dependency with: pip install -e '.[postgres]'")
        self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=4)
        from alice_context_engine.adapters.postgres import PostgresCheckpointStore
        self.store = PostgresCheckpointStore(self.pool)
        self.conversation_id = f"integration-{uuid4()}"

    async def asyncTearDown(self):
        pool = getattr(self, "pool", None)
        if pool is not None:
            await pool.close()

    def make_checkpoint(self, checkpoint_id, start, end):
        from alice_context_engine import Checkpoint, MessageRange
        return Checkpoint(
            checkpoint_id=checkpoint_id,
            covered_range=MessageRange(self.conversation_id, start, end),
            content=f"Integration checkpoint {checkpoint_id}",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )

    async def test_checkpoint_survives_pool_recreation(self):
        checkpoint = self.make_checkpoint(f"cp-{uuid4()}", 0, 2)
        self.assertTrue(
            await self.store.save(checkpoint, expected_previous_checkpoint_id=None)
        )

        await self.pool.close()
        self.pool = None

        import asyncpg
        self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
        from alice_context_engine.adapters.postgres import PostgresCheckpointStore
        recovered = await PostgresCheckpointStore(self.pool).latest_valid(
            self.conversation_id
        )

        self.assertEqual(recovered, checkpoint)

    async def test_interrupted_checkpoint_generation_resumes_after_restart(self):
        from alice_context_engine import Message
        from alice_context_engine.checkpointing import plan_checkpoint_range
        from alice_context_engine.adapters.postgres import PostgresCheckpointStore

        first = self.make_checkpoint(f"cp-{uuid4()}", 0, 2)
        self.assertTrue(
            await self.store.save(first, expected_previous_checkpoint_id=None)
        )

        # Simulate interruption after planning/generation began but before save:
        # no proposed checkpoint is committed, so the previous head stays valid.
        source_after_head = tuple(
            Message(
                conversation_id=self.conversation_id,
                sequence=sequence,
                message_id=f"m-{sequence}",
                role="user",
                content=f"Original transcript message {sequence}",
            )
            for sequence in range(3, 7)
        )
        interrupted_range = plan_checkpoint_range(
            source_after_head, first, max_messages=2
        )
        self.assertEqual((interrupted_range.start_sequence, interrupted_range.end_sequence), (3, 4))

        await self.pool.close()
        self.pool = None

        import asyncpg
        self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
        recovered_store = PostgresCheckpointStore(self.pool)
        recovered = await recovered_store.latest_valid(self.conversation_id)

        self.assertEqual(recovered, first)
        resumed_range = plan_checkpoint_range(
            source_after_head, recovered, max_messages=2
        )
        self.assertEqual(resumed_range, interrupted_range)

    async def test_failed_insert_does_not_advance_another_conversation_head(self):
        first = self.make_checkpoint(f"shared-checkpoint-{uuid4()}", 0, 1)
        self.assertTrue(
            await self.store.save(first, expected_previous_checkpoint_id=None)
        )

        second_conversation = f"integration-{uuid4()}"
        import asyncpg
        conflicting = replace(
            first,
            covered_range=type(first.covered_range)(second_conversation, 0, 1),
        )

        with self.assertRaises(asyncpg.UniqueViolationError):
            await self.store.save(
                conflicting, expected_previous_checkpoint_id=None
            )

        self.assertIsNone(await self.store.latest_valid(second_conversation))
        current = await self.store.latest_valid(self.conversation_id)
        self.assertEqual(current.checkpoint_id, first.checkpoint_id)

    async def test_concurrent_compare_and_set_and_sequential_advance(self):
        first_a = self.make_checkpoint(f"cp-{uuid4()}", 0, 4)
        first_b = self.make_checkpoint(f"cp-{uuid4()}", 0, 4)

        outcomes = await asyncio.gather(
            self.store.save(first_a, expected_previous_checkpoint_id=None),
            self.store.save(first_b, expected_previous_checkpoint_id=None),
        )

        self.assertEqual(sorted(outcomes), [False, True])
        current = await self.store.latest_valid(self.conversation_id)
        self.assertIsNotNone(current)
        self.assertIn(current.checkpoint_id, {first_a.checkpoint_id, first_b.checkpoint_id})
        self.assertEqual(current.covered_range.start_sequence, 0)
        self.assertEqual(current.covered_range.end_sequence, 4)

        next_checkpoint = self.make_checkpoint(f"cp-{uuid4()}", 5, 9)
        saved = await self.store.save(
            next_checkpoint,
            expected_previous_checkpoint_id=current.checkpoint_id,
        )

        self.assertTrue(saved)
        latest = await self.store.latest_valid(self.conversation_id)
        self.assertEqual(latest.checkpoint_id, next_checkpoint.checkpoint_id)
        self.assertEqual(latest.covered_range.start_sequence, 5)
        self.assertEqual(latest.covered_range.end_sequence, 9)


if __name__ == "__main__":
    unittest.main()
