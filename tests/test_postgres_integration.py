"""Opt-in integration tests against a dedicated PostgreSQL test database.

Set ALICE_CONTEXT_TEST_DATABASE_URL and apply sql/001_checkpoint_store.sql
before running this module. Use a disposable database, never Alice's live DB.
"""

from __future__ import annotations

import asyncio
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
        if hasattr(self, "pool"):
            await self.pool.close()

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
