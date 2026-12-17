"""Run a human-reviewable semantic evaluation against a local Ollama model.

Usage:
  python scripts/evaluate_checkpoints.py
  python scripts/evaluate_checkpoints.py --output evaluation/results.md
"""
from __future__ import annotations

import argparse
import asyncio
import os
import time
from pathlib import Path

from alice_context_engine.contracts import Message, MessageRange
from alice_context_engine.adapters.ollama import (
    OllamaCheckpointGenerator,
    OllamaGenerationError,
)
from alice_context_engine.validation import (
    normalize_source_references,
    validate_checkpoint_content,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "evaluation" / "cases.json"


async def run(args: argparse.Namespace) -> str:
    import json

    cases_data = json.loads(args.cases.read_text(encoding="utf-8"))
    model = args.model or os.getenv("ALICE_CONTEXT_OLLAMA_MODEL", "alice-mimo-v2.6:latest")
    generator = OllamaCheckpointGenerator(
        base_url=args.base_url,
        model=model,
        timeout_seconds=args.timeout,
        max_output_tokens=args.max_output_tokens,
        retries=args.retries,
    )

    lines = [
        "# Evaluación semántica de checkpoints",
        "",
        f"- Modelo: `{model}`",
        f"- Casos: {len(cases_data['cases'])}",
        "- Persistencia: desactivada; solo se generan propuestas.",
        "",
        "> Evaluación orientada a revisión humana. La validación automática comprueba",
        "> referencias y cobertura estructural; no demuestra fidelidad semántica.",
        "",
    ]

    for case in cases_data["cases"]:
        messages = tuple(
            Message(
                conversation_id=case["id"],
                sequence=item["sequence"],
                message_id=item["message_id"],
                role=item["role"],
                content=item["content"],
                message_type=item.get("message_type"),
                request_id=item.get("request_id"),
                request_status=item.get("request_status"),
                tool_call_id=item.get("tool_call_id"),
                tool_call_ids=tuple(item.get("tool_call_ids", ())),
            )
            for item in case["messages"]
        )
        message_range = MessageRange(
            conversation_id=case["id"],
            start_sequence=messages[0].sequence,
            end_sequence=messages[-1].sequence,
        )
        lines.extend([f"## {case['title']} (`{case['id']}`)", "", "### Criterios de revisión"])
        lines.extend(f"- [ ] {criterion}" for criterion in case["expected_review"])
        lines.extend(["", "### Resultado"])
        started = time.perf_counter()
        try:
            content = await generator.generate(message_range, messages)
            elapsed = time.perf_counter() - started
            content = normalize_source_references(content, messages)
            validation = validate_checkpoint_content(content, message_range, messages)
            lines.extend([
                f"- Latencia: {elapsed:.2f} s",
                f"- Integridad: {'válida' if validation.valid else 'inválida'}",
            ])
            if validation.errors:
                lines.extend(f"- Error: {error}" for error in validation.errors)
            if validation.warnings:
                lines.extend(f"- Advertencia: {warning}" for warning in validation.warnings)
            lines.extend(["", content, ""])
        except (OllamaGenerationError, ValueError) as exc:
            elapsed = time.perf_counter() - started
            category = getattr(exc, "category", "invalid_input")
            lines.extend([
                f"- Latencia hasta el fallo: {elapsed:.2f} s",
                f"- Fallo: `{category}` — {exc}",
                "",
                "No se generó checkpoint para este caso.",
                "",
            ])

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, help="Markdown destination; stdout if omitted")
    parser.add_argument("--model", help="Ollama model (or ALICE_CONTEXT_OLLAMA_MODEL)")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument("--retries", type=int, default=0)
    args = parser.parse_args()
    report = asyncio.run(run(args))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report + "\n", encoding="utf-8")
        print(f"Informe guardado en: {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()
