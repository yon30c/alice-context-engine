from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
import unittest

from alice_context_engine import Checkpoint, MessageRange
from alice_context_engine.adapters.postgres import PostgresCheckpointStore


class FakeConnection:
    def __init__(self):
        self.heads = {}
        self.checkpoints = {}
        self.fail_on_head_update = False

    @asynccontextmanager
    async def transaction(self):
        heads_before = deepcopy(self.heads)
        checkpoints_before = deepcopy(self.checkpoints)
        try:
            yield
        except Exception:
            self.heads = heads_before
            self.checkpoints = checkpoints_before
            raise

    async def execute(self, query, *args):
        normalized = " ".join(query.split()).upper()
        if normalized.startswith("INSERT INTO ALICE_CONTEXT.CHECKPOINT_HEADS"):
            conversation_id = args[0]
            self.heads.setdefault(conversation_id, None)
        elif normalized.startswith("INSERT INTO ALICE_CONTEXT.CHECKPOINTS"):
            checkpoint_id, conversation_id, start, end, content, version, created_at = args
            self.checkpoints[checkpoint_id] = {
                "checkpoint_id": checkpoint_id,
                "conversation_id": conversation_id,
                "start_sequence": start,
                "end_sequence": end,
                "content": content,
                "format_version": version,
                "created_at": created_at,
                "validated": True,
            }
        elif normalized.startswith("UPDATE ALICE_CONTEXT.CHECKPOINT_HEADS"):
            if self.fail_on_head_update:
                raise RuntimeError("simulated database failure")
            conversation_id, checkpoint_id = args
            self.heads[conversation_id] = checkpoint_id
        else:
            raise AssertionError(f"Unexpected SQL: {normalized}")

    async def fetchrow(self, query, *args):
        normalized = " ".join(query.split()).upper()
        if "FROM ALICE_CONTEXT.CHECKPOINT_HEADS" in normalized:
            return {"checkpoint_id": self.heads.get(args[0])}
        if "FROM ALICE_CONTEXT.CHECKPOINTS" in normalized and "END_SEQUENCE" in normalized:
            row = self.checkpoints.get(args[0])
            if row is None or row["conversation_id"] != args[1]:
                return None
            return {"end_sequence": row["end_sequence"]}
        if "JOIN ALICE_CONTEXT.CHECKPOINTS" in normalized:
            checkpoint_id = self.heads.get(args[0])
            return self.checkpoints.get(checkpoint_id) if checkpoint_id else None
        raise AssertionError(f"Unexpected SQL: {normalized}")


class FakePool:
    def __init__(self):
        self.connection = FakeConnection()

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


def checkpoint(checkpoint_id, start, end):
    return Checkpoint(
        checkpoint_id=checkpoint_id,
        covered_range=MessageRange("conv-1", start, end),
        content=f"checkpoint {checkpoint_id}",
        format_version=1,
        created_at=datetime.now(timezone.utc),
        validated=True,
    )


class PostgresCheckpointStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_saves_checkpoint_and_advances_head(self):
        pool = FakePool()
        store = PostgresCheckpointStore(pool)
        item = checkpoint("cp-1", 0, 4)

        saved = await store.save(item, expected_previous_checkpoint_id=None)

        self.assertTrue(saved)
        self.assertEqual(pool.connection.heads["conv-1"], "cp-1")
        self.assertIn("cp-1", pool.connection.checkpoints)

    async def test_loads_latest_valid_checkpoint(self):
        pool = FakePool()
        store = PostgresCheckpointStore(pool)
        item = checkpoint("cp-1", 0, 4)
        await store.save(item, expected_previous_checkpoint_id=None)

        loaded = await store.latest_valid("conv-1")

        self.assertEqual(loaded, item)

    async def test_rejects_stale_predecessor_without_writing(self):
        pool = FakePool()
        store = PostgresCheckpointStore(pool)
        await store.save(checkpoint("cp-1", 0, 4), expected_previous_checkpoint_id=None)

        saved = await store.save(
            checkpoint("cp-stale", 5, 8),
            expected_previous_checkpoint_id=None,
        )

        self.assertFalse(saved)
        self.assertNotIn("cp-stale", pool.connection.checkpoints)
        self.assertEqual(pool.connection.heads["conv-1"], "cp-1")

    async def test_rejects_gap_even_if_predecessor_matches(self):
        pool = FakePool()
        store = PostgresCheckpointStore(pool)
        await store.save(checkpoint("cp-1", 0, 4), expected_previous_checkpoint_id=None)

        with self.assertRaisesRegex(ValueError, "immediately follow"):
            await store.save(
                checkpoint("cp-gap", 6, 9),
                expected_previous_checkpoint_id="cp-1",
            )

        self.assertEqual(pool.connection.heads["conv-1"], "cp-1")
        self.assertNotIn("cp-gap", pool.connection.checkpoints)

    async def test_rolls_back_checkpoint_insert_if_head_update_fails(self):
        pool = FakePool()
        store = PostgresCheckpointStore(pool)
        pool.connection.fail_on_head_update = True

        with self.assertRaisesRegex(RuntimeError, "simulated database failure"):
            await store.save(
                checkpoint("cp-1", 0, 4),
                expected_previous_checkpoint_id=None,
            )

        self.assertEqual(pool.connection.heads, {})
        self.assertEqual(pool.connection.checkpoints, {})


if __name__ == "__main__":
    unittest.main()
