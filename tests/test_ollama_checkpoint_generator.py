import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from alice_context_engine import Checkpoint, Message, MessageRange
from alice_context_engine.adapters.ollama import (
    OllamaCheckpointGenerator,
    OllamaGenerationError,
)


def source():
    return [Message(
        conversation_id="conv-1",
        sequence=0,
        message_id="m-0",
        role="user",
        content="Alice debe conservar esta decisión.",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )]


class OllamaCheckpointGeneratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_nonempty_generated_checkpoint(self):
        generator = OllamaCheckpointGenerator(model="test-model")
        response = {"message": {"content": '{"claims":[{"text":"Decisión conservada","sources":["m-0"]}]}'}, "done_reason": "stop"}
        with patch.object(generator, "_post_chat", return_value=response) as call:
            result = await generator.generate(MessageRange("conv-1", 0, 0), source())

        self.assertEqual(result, "Decisión conservada (source:m-0)")
        self.assertEqual(call.call_count, 1)
        payload = call.call_args.args[0]
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual(payload["format"], "json")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["num_predict"], 2048)

    async def test_renders_multiple_claims_and_sources_from_structured_output(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        response = {
            "message": {
                "content": '{"claims":['
                '{"text":"Primera afirmación","sources":["m-0"]},'
                '{"text":"Segunda afirmación","sources":["m-0"]}'
                ']}'
            },
            "done_reason": "stop",
        }
        with patch.object(generator, "_post_chat", return_value=response):
            result = await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(
            result,
            "Primera afirmación (source:m-0)\nSegunda afirmación (source:m-0)",
        )

    async def test_preserves_verified_sources_from_previous_checkpoint(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        previous = Checkpoint(
            checkpoint_id="cp-1",
            covered_range=MessageRange("conv-1", 0, 0),
            content="Preferencia anterior (source:m-0)",
            format_version=1,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            validated=True,
        )
        current = [Message("conv-1", 1, "m-1", "user", "La preferencia sigue vigente.")]
        response = {
            "message": {
                "content": '{"claims":[{"text":"Preferencia vigente","sources":["m-0","m-1"]}]}'
            },
            "done_reason": "stop",
        }
        with patch.object(generator, "_post_chat", return_value=response):
            result = await generator.generate(
                MessageRange("conv-1", 1, 1), current, previous
            )
        self.assertEqual(
            result,
            "Preferencia vigente (source:m-0) (source:m-1)",
        )

    async def test_rejects_message_ids_inside_claim_text(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        response = {
            "message": {
                "content": '{"claims":[{"text":"La intención indicada en m-0 sigue pendiente","sources":["m-0"]}]}'
            },
            "done_reason": "stop",
        }
        with patch.object(generator, "_post_chat", return_value=response):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "invalid_output")
        self.assertIn("must not contain message IDs", str(raised.exception))

    async def test_rejects_unknown_structured_source_id(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        response = {
            "message": {
                "content": '{"claims":[{"text":"Afirmación","sources":["m-99"]}]}'
            },
            "done_reason": "stop",
        }
        with patch.object(generator, "_post_chat", return_value=response):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "invalid_output")

    async def test_rejects_non_json_structured_output(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        response = {"message": {"content": "Texto libre"}, "done_reason": "stop"}
        with patch.object(generator, "_post_chat", return_value=response):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "invalid_output")

    async def test_rejects_prompt_over_limit_without_network(self):
        generator = OllamaCheckpointGenerator(model="test-model", max_prompt_chars=10)
        with patch.object(generator, "_post_chat") as call:
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "input_limit")
        call.assert_not_called()

    async def test_rejects_output_token_limit(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        with patch.object(
            generator,
            "_post_chat",
            return_value={"message": {"content": '{"claims":[]}'}, "done_reason": "length"},
        ):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "output_limit")

    async def test_rejects_empty_output(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        with patch.object(
            generator, "_post_chat", return_value={"message": {"content": "  "}}
        ):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "invalid_output")

    async def test_rejects_malformed_message_object(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        for response in ({"message": None}, {"message": "not-an-object"}, {}):
            with self.subTest(response=response):
                with patch.object(generator, "_post_chat", return_value=response):
                    with self.assertRaises(OllamaGenerationError) as raised:
                        await generator.generate(MessageRange("conv-1", 0, 0), source())
                self.assertEqual(raised.exception.category, "invalid_output")

    async def test_output_limit_takes_precedence_over_empty_partial_content(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        with patch.object(
            generator,
            "_post_chat",
            return_value={"message": {"content": ""}, "done_reason": "length"},
        ):
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(raised.exception.category, "output_limit")

    async def test_retries_transient_failure_once(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=1)
        response = {"message": {"content": '{"claims":[{"text":"Correcto","sources":["m-0"]}]}'}, "done_reason": "stop"}
        with patch.object(
            generator,
            "_post_chat",
            side_effect=[OllamaGenerationError("transient", "temporary", attempts=1), response],
        ) as call:
            result = await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(result, "Correcto (source:m-0)")
        self.assertEqual(call.call_count, 2)

    async def test_stops_after_configured_transient_retries(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=2)
        with patch.object(
            generator,
            "_post_chat",
            side_effect=OllamaGenerationError("transient", "server unavailable", attempts=1),
        ) as call:
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())

        self.assertEqual(call.call_count, 3)
        self.assertEqual(raised.exception.category, "transient")
        self.assertEqual(raised.exception.attempts, 3)

    async def test_retries_timeout_and_reports_final_attempt_count(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=1)
        with patch.object(
            generator,
            "_post_chat",
            side_effect=TimeoutError("request timed out"),
        ) as call:
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())

        self.assertEqual(call.call_count, 2)
        self.assertEqual(raised.exception.category, "timeout")
        self.assertEqual(raised.exception.attempts, 2)

    async def test_does_not_retry_invalid_output(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=3)
        with patch.object(
            generator,
            "_post_chat",
            return_value={"message": {"content": ""}},
        ) as call:
            with self.assertRaises(OllamaGenerationError) as raised:
                await generator.generate(MessageRange("conv-1", 0, 0), source())

        self.assertEqual(raised.exception.category, "invalid_output")
        self.assertEqual(call.call_count, 1)

    async def test_does_not_retry_permanent_failure(self):
        generator = OllamaCheckpointGenerator(model="test-model", retries=3)
        with patch.object(
            generator,
            "_post_chat",
            side_effect=OllamaGenerationError("permanent", "bad request", attempts=1),
        ) as call:
            with self.assertRaises(OllamaGenerationError):
                await generator.generate(MessageRange("conv-1", 0, 0), source())
        self.assertEqual(call.call_count, 1)

    async def test_constructor_rejects_invalid_limits(self):
        with self.assertRaises(ValueError):
            OllamaCheckpointGenerator(model="test-model", timeout_seconds=0)
        with self.assertRaises(ValueError):
            OllamaCheckpointGenerator(model="test-model", retries=-1)


    async def test_generation_metrics_are_logged_without_prompt_or_output(self):
        private_prompt = "private-source-content-456"
        private_output = '{"claims":[{"text":"private-checkpoint-content-789","sources":["m-0"]}]}'
        generator = OllamaCheckpointGenerator(model="test-model", retries=0)
        response = {"message": {"content": private_output}, "done_reason": "stop"}
        with patch.object(generator, "_post_chat", return_value=response):
            with self.assertLogs("alice_context_engine.adapters.ollama", level="INFO") as captured:
                await generator.generate(
                    MessageRange("conv-1", 0, 0),
                    [Message(
                        conversation_id="conv-1",
                        sequence=0,
                        message_id="m-0",
                        role="user",
                        content=private_prompt,
                    )],
                )

        record = captured.records[0]
        self.assertEqual(record.getMessage(), "checkpoint_generation_succeeded")
        self.assertGreaterEqual(record.duration_ms, 0)
        self.assertGreater(record.prompt_chars, len(private_prompt))
        self.assertEqual(record.output_chars, len("private-checkpoint-content-789 (source:m-0)"))
        self.assertNotIn(private_prompt, record.getMessage())
        self.assertNotIn(private_output, record.getMessage())


if __name__ == "__main__":
    unittest.main()
