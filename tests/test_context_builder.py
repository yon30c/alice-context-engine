from datetime import datetime, timezone
import unittest

from alice_context_engine import (
    Checkpoint,
    ContextRequest,
    Message,
    MessageRange,
    build_context,
)


class LengthCounter:
    """Predictable test counter; production adapters provide a real tokenizer."""

    def count_text(self, text: str) -> int:
        return len(text)


def message(
    sequence: int,
    message_id: str,
    role: str,
    content: str,
    request_id: str | None = None,
    **kwargs,
) -> Message:
    return Message(
        conversation_id="conversation-1",
        sequence=sequence,
        message_id=message_id,
        role=role,
        content=content,
        request_id=request_id,
        **kwargs,
    )


class ContextBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.counter = LengthCounter()

    def request(self, messages, current_id, budget, **kwargs) -> ContextRequest:
        return ContextRequest(
            conversation_id="conversation-1",
            current_message_id=current_id,
            messages=tuple(messages),
            token_budget=budget,
            **kwargs,
        )

    def test_keeps_user_and_final_messages_even_when_budget_is_exceeded(self):
        messages = (
            message(1, "u1", "user", "old question", "r1"),
            message(2, "a1", "assistant", "old answer", "r1", message_type="assistant_final"),
            message(3, "u2", "user", "current question", "r2"),
        )
        result = build_context(self.request(messages, "u2", 5), self.counter)

        self.assertEqual([item.message_id for item in result.messages], ["u1", "a1", "u2"])
        self.assertTrue(result.budget_exceeded)
        self.assertTrue(result.current_message_fits is False)

    def test_prunes_an_entire_old_tool_only_request_group(self):
        messages = (
            message(
                1,
                "tool-call",
                "assistant",
                "requesting an old tool action",
                "tool-request",
                tool_call_ids=("call-1",),
            ),
            message(
                2,
                "tool-result",
                "tool",
                "old tool output",
                "tool-request",
                tool_call_id="call-1",
            ),
            message(3, "user", "user", "new question", "new-request"),
        )
        current_cost = len("user: new question\n")
        result = build_context(
            self.request(messages, "user", current_cost),
            self.counter,
        )

        self.assertEqual([item.message_id for item in result.messages], ["user"])
        self.assertEqual(
            {item.message_id for item in result.excluded},
            {"tool-call", "tool-result"},
        )
        self.assertTrue(
            all(item.reason == "old_tool_trace_pruned_to_fit_budget" for item in result.excluded)
        )

    def test_checkpoint_covers_only_its_declared_range(self):
        messages = (
            message(1, "old-1", "user", "first"),
            message(2, "old-2", "assistant", "second"),
            message(3, "current", "user", "now"),
        )
        checkpoint = Checkpoint(
            checkpoint_id="cp-1",
            covered_range=MessageRange("conversation-1", 1, 2),
            content="prior conversation checkpoint",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        result = build_context(
            self.request(messages, "current", 500, checkpoint=checkpoint),
            self.counter,
        )

        self.assertEqual([item.message_id for item in result.messages], ["current"])
        self.assertIs(result.checkpoint, checkpoint)
        self.assertEqual(
            {item.message_id for item in result.excluded},
            {"old-1", "old-2"},
        )

    def test_checkpoint_omission_restores_source_messages(self):
        messages = (
            message(1, "old", "user", "old context"),
            message(2, "current", "user", "now"),
        )
        checkpoint = Checkpoint(
            checkpoint_id="large-cp",
            covered_range=MessageRange("conversation-1", 1, 1),
            content="this checkpoint is intentionally too large",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        budget = len("user: now\n")
        result = build_context(self.request(messages, "current", budget, checkpoint=checkpoint), self.counter)
        self.assertIsNone(result.checkpoint)
        self.assertEqual([m.message_id for m in result.messages], ["old", "current"])
        self.assertEqual(result.excluded, ())
        self.assertTrue(result.budget_exceeded)

    def test_checkpoint_fallback_reapplies_complete_turn_pruning(self):
        messages = (
            message(1, "anchor", "user", "initial goal"),
            message(2, "anchor-answer", "assistant", "initial answer"),
            message(3, "middle-user", "user", "middle question"),
            message(4, "middle-answer", "assistant", "middle answer"),
            message(5, "recent-user", "user", "recent question"),
            message(6, "recent-answer", "assistant", "recent answer"),
            message(7, "current", "user", "now"),
        )
        checkpoint = Checkpoint(
            checkpoint_id="oversized",
            covered_range=MessageRange("conversation-1", 1, 2),
            content="this checkpoint is much too large to fit",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        budget = sum(
            len(f"{role}: {content}\\n")
            for role, content in (
                ("user", "initial goal"),
                ("assistant", "initial answer"),
                ("user", "recent question"),
                ("assistant", "recent answer"),
                ("user", "now"),
            )
        )
        result = build_context(
            self.request(messages, "current", budget, checkpoint=checkpoint),
            self.counter,
        )

        self.assertIsNone(result.checkpoint)
        self.assertEqual(
            [item.message_id for item in result.messages],
            ["anchor", "anchor-answer", "recent-user", "recent-answer", "current"],
        )
        self.assertEqual(
            {item.message_id for item in result.excluded},
            {"middle-user", "middle-answer"},
        )
        self.assertTrue(
            all(
                item.reason == "older_turn_omitted_to_fit_budget"
                for item in result.excluded
            )
        )
        self.assertFalse(result.budget_exceeded)

    def test_rejects_checkpoint_from_another_conversation(self):
        current = message(3, "current", "user", "now")
        checkpoint = Checkpoint(
            checkpoint_id="foreign",
            covered_range=MessageRange("another-conversation", 1, 2),
            content="foreign checkpoint",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        with self.assertRaisesRegex(ValueError, "different conversation"):
            build_context(
                self.request((current,), "current", 100, checkpoint=checkpoint),
                self.counter,
            )

    def test_rejects_checkpoint_that_covers_current_message(self):
        current = message(2, "current", "user", "now")
        checkpoint = Checkpoint(
            checkpoint_id="overlap",
            covered_range=MessageRange("conversation-1", 1, 2),
            content="checkpoint overlaps current",
            format_version=1,
            created_at=datetime.now(timezone.utc),
            validated=True,
        )
        with self.assertRaisesRegex(ValueError, "must not cover the current"):
            build_context(
                self.request((current,), "current", 100, checkpoint=checkpoint),
                self.counter,
            )

    def test_current_message_is_never_truncated_or_removed(self):
        current = message(1, "current", "user", "a very long current message")
        result = build_context(
            self.request((current,), "current", 2),
            self.counter,
        )

        self.assertEqual(result.messages, (current,))
        self.assertFalse(result.current_message_fits)
        self.assertTrue(result.budget_exceeded)

    def test_recovered_history_is_dropped_before_original_user_messages(self):
        current = message(1, "current", "user", "now")
        recovered = message(0, "recovered", "user", "old retrieved detail")
        budget = len("user: now\n")
        result = build_context(
            self.request((current,), "current", budget, recovered_messages=(recovered,)),
            self.counter,
        )

        self.assertEqual(result.messages, (current,))
        self.assertEqual(result.recovered_messages, ())
        self.assertEqual(result.excluded[0].reason, "recovered_fragment_omitted_to_fit_budget")

    def test_keeps_messages_from_failed_and_pending_requests(self):
        messages = (
            message(1, "failed-user", "user", "failed request", "failed", request_status="failed"),
            message(2, "pending-user", "user", "pending request", "pending", request_status="processing"),
            message(3, "current", "user", "new request", "current", request_status="completed"),
        )
        result = build_context(self.request(messages, "current", 500), self.counter)

        self.assertEqual(
            [item.message_id for item in result.messages],
            ["failed-user", "pending-user", "current"],
        )

    def test_rejects_duplicate_sequence_numbers(self):
        messages = (
            message(1, "one", "user", "one"),
            message(1, "two", "assistant", "two"),
        )
        with self.assertRaisesRegex(ValueError, "duplicate sequence"):
            build_context(self.request(messages, "one", 100), self.counter)

    def test_rejects_duplicate_ids_in_recovered_history(self):
        current = message(5, "current", "user", "now")
        recovered = (
            message(1, "old", "user", "first"),
            message(2, "old", "assistant", "duplicate id"),
        )
        with self.assertRaisesRegex(ValueError, "duplicate message_id in recovered"):
            build_context(
                self.request((current,), "current", 500, recovered_messages=recovered),
                self.counter,
            )

    def test_rejects_recovered_sequence_collision_with_transcript(self):
        current = message(2, "current", "user", "now")
        recovered = message(2, "different", "assistant", "ambiguous history")
        with self.assertRaisesRegex(ValueError, "duplicate sequence across transcript"):
            build_context(
                self.request((current,), "current", 500, recovered_messages=(recovered,)),
                self.counter,
            )

    def test_tool_call_and_result_stay_together_across_request_ids(self):
        messages = (
            message(1, "call", "assistant", "call", "request-a", tool_call_ids=("shared-call",)),
            message(2, "other", "user", "interleaved request", "request-b"),
            message(3, "result", "tool", "result", "request-c", tool_call_id="shared-call"),
            message(4, "current", "user", "now", "request-d"),
        )
        budget = len("user: interleaved request\n") + len("user: now\n")
        result = build_context(self.request(messages, "current", budget), self.counter)
        kept = {item.message_id for item in result.messages}
        excluded = {item.message_id for item in result.excluded}
        self.assertNotIn("call", kept)
        self.assertNotIn("result", kept)
        self.assertIn("call", excluded)
        self.assertIn("result", excluded)
        self.assertIn("other", kept)
        self.assertIn("current", kept)
    def test_unkeyed_tool_call_and_result_are_pruned_as_one_unit(self):
        messages = (
            message(1, "call", "assistant", "call", tool_call_ids=("c1",)),
            message(2, "result", "tool", "result", tool_call_id="c1"),
            message(3, "current", "user", "now"),
        )
        result = build_context(
            self.request(messages, "current", len("user: now\n")),
            self.counter,
        )
        self.assertEqual([item.message_id for item in result.messages], ["current"])
        self.assertEqual(
            {item.message_id for item in result.excluded},
            {"call", "result"},
        )


    def test_omits_old_complete_turns_but_keeps_anchor_and_recent_turn(self):
        messages = (
            message(1, "anchor", "user", "initial goal", "r1"),
            message(2, "anchor-answer", "assistant", "initial response", "r1", message_type="assistant_final"),
            message(3, "middle-user", "user", "middle question", "r2"),
            message(4, "middle-answer", "assistant", "middle response", "r2", message_type="assistant_final"),
            message(5, "recent-user", "user", "recent question", "r3"),
            message(6, "recent-answer", "assistant", "recent response", "r3", message_type="assistant_final"),
            message(7, "current", "user", "now", "r4"),
        )
        budget = sum(len(f"{role}: {content}\n") for role, content in (
            ("user", "initial goal"), ("assistant", "initial response"),
            ("user", "recent question"), ("assistant", "recent response"), ("user", "now"),
        ))
        result = build_context(self.request(messages, "current", budget), self.counter)
        self.assertEqual([m.message_id for m in result.messages], ["anchor", "anchor-answer", "recent-user", "recent-answer", "current"])
        self.assertEqual({m.message_id for m in result.excluded}, {"middle-user", "middle-answer"})
        self.assertTrue(all(m.reason == "older_turn_omitted_to_fit_budget" for m in result.excluded))
        self.assertFalse(result.budget_exceeded)

    def test_unkeyed_messages_are_pruned_as_complete_turns(self):
        messages = (
            message(1, "anchor", "user", "initial goal"),
            message(2, "anchor-answer", "assistant", "initial answer", message_type="assistant_final"),
            message(3, "old-user", "user", "old question"),
            message(4, "old-answer", "assistant", "old answer", message_type="assistant_final"),
            message(5, "recent-user", "user", "recent question"),
            message(6, "recent-answer", "assistant", "recent answer", message_type="assistant_final"),
            message(7, "current", "user", "now"),
        )
        budget = sum(len(f"{role}: {content}\n") for role, content in (
            ("user", "initial goal"), ("assistant", "initial answer"),
            ("user", "recent question"), ("assistant", "recent answer"), ("user", "now"),
        ))
        result = build_context(self.request(messages, "current", budget), self.counter)
        self.assertEqual([m.message_id for m in result.messages], ["anchor", "anchor-answer", "recent-user", "recent-answer", "current"])
        self.assertEqual({m.message_id for m in result.excluded}, {"old-user", "old-answer"})


if __name__ == "__main__":
    unittest.main()
