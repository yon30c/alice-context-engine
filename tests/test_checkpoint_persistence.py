from datetime import datetime, timezone
import unittest

from alice_context_engine import (
    Checkpoint,
    Message,
    MessageRange,
    persist_checkpoint,
)


def make_message(sequence: int) -> Message:
    return Message(
        conversation_id="conversation-1",
        sequence=sequence,
        message_id=f"m{sequence}",
        role="user",
        content=f"message {sequence}",
    )


def make_checkpoint(start: int, end: int, checkpoint_id: str = "new") -> Checkpoint:
    return Checkpoint(
        checkpoint_id=checkpoint_id,
        covered_range=MessageRange("conversation-1", start, end),
        content="validated checkpoint",
        format_version=1,
        created_at=datetime.now(timezone.utc),
        validated=True,
    )


class FakeCheckpointStore:
    def __init__(self, result=True, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def save(self, checkpoint, *, expected_previous_checkpoint_id):
        self.calls.append((checkpoint, expected_previous_checkpoint_id))
        if self.error:
            raise self.error
        return self.result


class CheckpointPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_persists_valid_checkpoint_with_no_predecessor(self):
        store = FakeCheckpointStore()
        checkpoint = make_checkpoint(1, 2)

        result = await persist_checkpoint(
            checkpoint,
            checkpoint.covered_range,
            (make_message(1), make_message(2)),
            store,
        )

        self.assertTrue(result)
        self.assertEqual(len(store.calls), 1)
        self.assertIsNone(store.calls[0][1])

    async def test_passes_expected_predecessor_for_atomic_compare_and_set(self):
        previous = make_checkpoint(1, 2, "previous")
        checkpoint = make_checkpoint(3, 4)
        store = FakeCheckpointStore()

        await persist_checkpoint(
            checkpoint,
            checkpoint.covered_range,
            (make_message(3), make_message(4)),
            store,
            previous_checkpoint=previous,
        )

        self.assertEqual(store.calls[0][1], "previous")

    async def test_rejects_non_contiguous_successor_before_store_call(self):
        previous = make_checkpoint(1, 2, "previous")
        checkpoint = make_checkpoint(4, 5)
        store = FakeCheckpointStore()

        with self.assertRaisesRegex(ValueError, "immediately follow"):
            await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(4), make_message(5)),
                store,
                previous_checkpoint=previous,
            )

        self.assertEqual(store.calls, [])

    async def test_rejects_invalid_source_coverage_before_store_call(self):
        checkpoint = make_checkpoint(1, 2)
        store = FakeCheckpointStore()

        with self.assertRaisesRegex(ValueError, "exactly cover"):
            await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(1),),
                store,
            )

        self.assertEqual(store.calls, [])

    async def test_rejects_predecessor_from_another_conversation(self):
        previous = Checkpoint(
            checkpoint_id="foreign",
            covered_range=MessageRange("another", 1, 2),
            content="previous",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        checkpoint = make_checkpoint(3, 4)
        store = FakeCheckpointStore()

        with self.assertRaisesRegex(ValueError, "different conversation"):
            await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(3), make_message(4)),
                store,
                previous_checkpoint=previous,
            )

        self.assertEqual(store.calls, [])

    async def test_returns_false_when_store_detects_stale_predecessor(self):
        checkpoint = make_checkpoint(1, 2)
        store = FakeCheckpointStore(result=False)

        result = await persist_checkpoint(
            checkpoint,
            checkpoint.covered_range,
            (make_message(1), make_message(2)),
            store,
        )

        self.assertFalse(result)

    async def test_propagates_store_failure_without_retrying(self):
        checkpoint = make_checkpoint(1, 2)
        store = FakeCheckpointStore(error=RuntimeError("database unavailable"))

        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(1), make_message(2)),
                store,
            )

        self.assertEqual(len(store.calls), 1)

    async def test_rejects_checkpoint_with_unknown_source_reference_before_store(self):
        checkpoint = Checkpoint(
            checkpoint_id="new",
            covered_range=MessageRange("conversation-1", 1, 2),
            content="Decision (source:m999).",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        store = FakeCheckpointStore()

        with self.assertRaisesRegex(ValueError, "unknown source message reference: m999"):
            await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(1), make_message(2)),
                store,
            )

        self.assertEqual(store.calls, [])


    async def test_persistence_metrics_are_logged_without_checkpoint_content(self):
        private_content = "private-checkpoint-text-321"
        checkpoint = Checkpoint(
            checkpoint_id="metric-test",
            covered_range=MessageRange("conversation-1", 1, 2),
            content=private_content,
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        store = FakeCheckpointStore()
        with self.assertLogs("alice_context_engine.checkpointing", level="INFO") as captured:
            saved = await persist_checkpoint(
                checkpoint,
                checkpoint.covered_range,
                (make_message(1), make_message(2)),
                store,
            )

        self.assertTrue(saved)
        self.assertIn("checkpoint_persistence_completed", captured.records[0].getMessage())
        self.assertTrue(hasattr(captured.records[0], "duration_ms"))
        self.assertEqual(captured.records[0].message_count, 2)
        self.assertNotIn(private_content, captured.records[0].getMessage())


if __name__ == "__main__":
    unittest.main()
