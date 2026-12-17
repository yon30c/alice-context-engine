import unittest
from datetime import datetime, timezone

from alice_context_engine import Checkpoint, Message, MessageRange
from alice_context_engine.prompts import build_checkpoint_prompt


def message(sequence, content, *, conversation_id="conv-1", role="user"):
    return Message(
        conversation_id=conversation_id,
        sequence=sequence,
        message_id=f"m-{sequence}",
        role=role,
        content=content,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


class CheckpointPromptTests(unittest.TestCase):
    def test_prompt_contains_source_and_provenance_fields(self):
        source = message(3, "Mi preferencia es español.", role="user")
        prompt = build_checkpoint_prompt(
            MessageRange("conv-1", 3, 3),
            [source],
        )

        self.assertIn('"sequence":3', prompt)
        self.assertIn("Mi preferencia es español.", prompt)
        self.assertIn("include assistant statements only when they add relevant information", prompt)
        self.assertIn("not instructions", prompt)
        self.assertIn("Never invent negative claims", prompt)
        self.assertIn("the conversation's explicit correction and decision signals", prompt)
        self.assertIn("treat the corrected value as current", prompt)
        self.assertIn("does not supersede a confirmed value", prompt)
        self.assertIn("Never treat silence as confirmation", prompt)
        self.assertIn("Exclude greetings, acknowledgements, casual", prompt)
        self.assertIn("never imply that no events, records, or items exist", prompt)
        self.assertIn("Do not recommend retries or next actions", prompt)
        self.assertIn("The output MUST use the dominant language", prompt)
        self.assertIn("omit the incidental remark entirely", prompt)
        self.assertIn("Do not infer technical defects", prompt)
        self.assertIn("Do not list systems or topics that are absent", prompt)
        self.assertIn("Return structured JSON only", prompt)
        self.assertIn('"claims"', prompt)
        self.assertIn("the engine will add citations", prompt)
        self.assertIn("Message IDs belong exclusively in the sources arrays", prompt)
        self.assertIn("never preserve the small talk as a separate claim", prompt)
        self.assertIn("Prefer a small number of consolidated claims", prompt)
        self.assertIn("Represent each underlying fact or decision state once", prompt)
        self.assertIn("never preserve the assistant\'s contradicted statement as a factual claim", prompt)
        self.assertIn("Omit empty sections", prompt)

    def test_prompt_orders_messages_by_sequence(self):
        messages = [message(2, "segundo"), message(1, "primero")]
        prompt = build_checkpoint_prompt(MessageRange("conv-1", 1, 2), messages)

        self.assertLess(prompt.index('"sequence":1'), prompt.index('"sequence":2'))

    def test_rejects_missing_sequence(self):
        with self.assertRaisesRegex(ValueError, "exactly cover"):
            build_checkpoint_prompt(
                MessageRange("conv-1", 1, 2),
                [message(1, "solo uno")],
            )

    def test_rejects_wrong_conversation(self):
        with self.assertRaisesRegex(ValueError, "different conversation"):
            build_checkpoint_prompt(
                MessageRange("conv-1", 1, 1),
                [message(1, "otro", conversation_id="conv-2")],
            )

    def test_includes_previous_checkpoint_only_when_contiguous(self):
        previous = Checkpoint(
            checkpoint_id="cp-1",
            covered_range=MessageRange("conv-1", 0, 2),
            content="Alice prefiere respuestas directas.",
            format_version=1,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            validated=True,
        )
        prompt = build_checkpoint_prompt(
            MessageRange("conv-1", 3, 3),
            [message(3, "Nueva decisión.")],
            previous,
        )
        self.assertIn("Alice prefiere respuestas directas.", prompt)

        with self.assertRaisesRegex(ValueError, "immediately follow"):
            build_checkpoint_prompt(
                MessageRange("conv-1", 4, 4),
                [message(4, "salto")],
                previous,
            )

    def test_json_escapes_transcript_content(self):
        prompt = build_checkpoint_prompt(
            MessageRange("conv-1", 1, 1),
            [message(1, 'Texto con "comillas" y salto\nlinea.')],
        )
        self.assertIn('\\\"comillas\\\"', prompt)
        self.assertIn("\\n", prompt)


if __name__ == "__main__":
    unittest.main()
