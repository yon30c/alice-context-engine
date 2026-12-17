"""Ollama implementation of the checkpoint-generation port using the stdlib."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any

from ..contracts import Checkpoint, Message, MessageRange
from ..prompts import build_checkpoint_prompt


_logger = logging.getLogger(__name__)
_MESSAGE_ID_IN_TEXT = re.compile(r"(?<![\\w-])(?:m[-_][A-Za-z0-9_-]+|m\\d+)(?![\\w-])")


def _render_structured_checkpoint(
    raw_content: str,
    source_messages: Sequence[Message],
    previous_checkpoint: Checkpoint | None = None,
) -> str:
    """Validate model-provided provenance IDs and render citations deterministically."""
    try:
        payload = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise OllamaGenerationError(
            "invalid_output", "Ollama returned invalid checkpoint JSON", attempts=1
        ) from exc

    if not isinstance(payload, dict) or set(payload) != {"claims"}:
        raise OllamaGenerationError(
            "invalid_output", "checkpoint JSON must contain only a claims array", attempts=1
        )
    claims = payload["claims"]
    if not isinstance(claims, list) or not claims:
        raise OllamaGenerationError(
            "invalid_output", "checkpoint claims must be a non-empty array", attempts=1
        )

    valid_ids = {message.message_id for message in source_messages}
    if previous_checkpoint is not None:
        valid_ids.update(re.findall(r"\(source:([^()<> ]+)\)", previous_checkpoint.content))
    rendered: list[str] = []
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {"text", "sources"}:
            raise OllamaGenerationError(
                "invalid_output", "each checkpoint claim must contain text and sources", attempts=1
            )
        text = claim["text"]
        sources = claim["sources"]
        if not isinstance(text, str) or not text.strip() or not isinstance(sources, list):
            raise OllamaGenerationError(
                "invalid_output", "checkpoint claim text or sources are invalid", attempts=1
            )
        if _MESSAGE_ID_IN_TEXT.search(text):
            raise OllamaGenerationError(
                "invalid_output", "checkpoint claim text must not contain message IDs", attempts=1
            )
        if any(not isinstance(source, str) or source not in valid_ids for source in sources):
            raise OllamaGenerationError(
                "invalid_output", "checkpoint contains an unknown source message ID", attempts=1
            )
        if len(set(sources)) != len(sources):
            raise OllamaGenerationError(
                "invalid_output", "checkpoint claim contains duplicate source IDs", attempts=1
            )
        citations = " ".join(f"(source:{source})" for source in sources)
        rendered.append(f"{text.strip()} {citations}".rstrip())

    return "\n".join(rendered)


class OllamaGenerationError(RuntimeError):
    """A bounded Ollama generation failure with a machine-readable category."""

    def __init__(self, category: str, message: str, *, attempts: int) -> None:
        super().__init__(message)
        self.category = category
        self.attempts = attempts


class OllamaCheckpointGenerator:
    """Generate checkpoint proposals through Ollama's /api/chat endpoint.

    Uses urllib in a worker thread, so the core has no HTTP-client dependency.
    Retries only transient transport/server failures and never logs prompt data.
    """

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model: str,
        timeout_seconds: float = 120.0,
        max_output_tokens: int = 2048,
        max_prompt_chars: int = 120_000,
        retries: int = 1,
    ) -> None:
        if not model.strip():
            raise ValueError("model must not be empty")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_output_tokens < 1 or max_prompt_chars < 1:
            raise ValueError("token and prompt limits must be positive")
        if retries < 0:
            raise ValueError("retries must be non-negative")
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._max_output_tokens = max_output_tokens
        self._max_prompt_chars = max_prompt_chars
        self._retries = retries

    async def generate(
        self,
        message_range: MessageRange,
        messages: Sequence[Message],
        previous_checkpoint: Checkpoint | None = None,
    ) -> str:
        started = time.perf_counter()
        prompt = build_checkpoint_prompt(message_range, messages, previous_checkpoint)
        prompt_chars = len(prompt)
        if prompt_chars > self._max_prompt_chars:
            _logger.warning(
                "checkpoint_generation_failed",
                extra={
                    "event": "checkpoint_generation_failed",
                    "failure_category": "input_limit",
                    "attempts": 0,
                    "prompt_chars": prompt_chars,
                    "message_count": len(messages),
                    "range_start": message_range.start_sequence,
                    "range_end": message_range.end_sequence,
                },
            )
            raise OllamaGenerationError(
                "input_limit",
                "checkpoint prompt exceeds configured character limit",
                attempts=0,
            )

        payload = {
            "model": self._model,
            "format": "json",
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"num_predict": self._max_output_tokens},
        }

        last_error: OllamaGenerationError | None = None
        for attempt in range(1, self._retries + 2):
            try:
                result = await asyncio.to_thread(self._post_chat, payload)
                if result.get("done_reason") == "length":
                    raise OllamaGenerationError(
                        "output_limit",
                        "Ollama stopped at the configured output-token limit",
                        attempts=attempt,
                    )
                message = result.get("message")
                if not isinstance(message, dict):
                    raise OllamaGenerationError(
                        "invalid_output",
                        "Ollama response is missing a valid message object",
                        attempts=attempt,
                    )
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise OllamaGenerationError(
                        "invalid_output",
                        "Ollama returned an empty or invalid checkpoint",
                        attempts=attempt,
                    )
                output = _render_structured_checkpoint(content, messages, previous_checkpoint)
                _logger.info(
                    "checkpoint_generation_succeeded",
                    extra={
                        "event": "checkpoint_generation_succeeded",
                        "attempts": attempt,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                        "prompt_chars": prompt_chars,
                        "output_chars": len(output),
                        "message_count": len(messages),
                        "range_start": message_range.start_sequence,
                        "range_end": message_range.end_sequence,
                    },
                )
                return output
            except OllamaGenerationError as exc:
                if exc.category not in {"transient", "timeout"}:
                    _logger.warning(
                        "checkpoint_generation_failed",
                        extra={
                            "event": "checkpoint_generation_failed",
                            "failure_category": exc.category,
                            "attempts": attempt,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                            "prompt_chars": prompt_chars,
                            "message_count": len(messages),
                            "range_start": message_range.start_sequence,
                            "range_end": message_range.end_sequence,
                        },
                    )
                    raise
                last_error = OllamaGenerationError(
                    exc.category, str(exc), attempts=attempt
                )
                if attempt > self._retries:
                    _logger.warning(
                        "checkpoint_generation_failed",
                        extra={
                            "event": "checkpoint_generation_failed",
                            "failure_category": last_error.category,
                            "attempts": attempt,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                            "prompt_chars": prompt_chars,
                            "message_count": len(messages),
                            "range_start": message_range.start_sequence,
                            "range_end": message_range.end_sequence,
                        },
                    )
                    raise last_error from exc
            except (TimeoutError, urllib.error.URLError) as exc:
                category = "timeout" if isinstance(exc, TimeoutError) else "transient"
                last_error = OllamaGenerationError(category, str(exc), attempts=attempt)
                if attempt > self._retries:
                    _logger.warning(
                        "checkpoint_generation_failed",
                        extra={
                            "event": "checkpoint_generation_failed",
                            "failure_category": last_error.category,
                            "attempts": attempt,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                            "prompt_chars": prompt_chars,
                            "message_count": len(messages),
                            "range_start": message_range.start_sequence,
                            "range_end": message_range.end_sequence,
                        },
                    )
                    raise last_error from exc

        assert last_error is not None
        raise last_error

    def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self._base_url}/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(1024).decode("utf-8", errors="replace")
            if exc.code >= 500:
                raise OllamaGenerationError("transient", f"Ollama HTTP {exc.code}", attempts=1) from exc
            raise OllamaGenerationError("permanent", f"Ollama HTTP {exc.code}: {detail}", attempts=1) from exc
        except TimeoutError:
            raise
        except urllib.error.URLError:
            raise
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OllamaGenerationError("invalid_output", "Ollama returned invalid JSON", attempts=1) from exc

        if not isinstance(data, dict):
            raise OllamaGenerationError("invalid_output", "Ollama response must be a JSON object", attempts=1)
        return data
