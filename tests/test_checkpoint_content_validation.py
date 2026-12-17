import unittest

from alice_context_engine import Message, MessageRange
from alice_context_engine.validation import (
    normalize_source_references,
    validate_checkpoint_content,
)


def source():
    return [
        Message("conv-1", 0, "m0", "user", "Prefiero español."),
        Message("conv-1", 1, "m1", "assistant", "Entendido."),
        Message("conv-1", 2, "m2", "user", "El proyecto se llama Faro."),
    ]


class CheckpointContentValidationTests(unittest.TestCase):
    def test_accepts_known_message_references(self):
        result = validate_checkpoint_content(
            "Idioma: español (source:m0). Proyecto Faro (source:m2).",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertTrue(result.valid)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.warnings, ())

    def test_normalizes_only_exact_parenthesized_source_ids(self):
        raw = "Fecha indicada (m0); propuesta (m2); desconocida (m99)."
        normalized = normalize_source_references(raw, source())
        self.assertEqual(
            normalized,
            "Fecha indicada (source:m0); propuesta (source:m2); desconocida (m99).",
        )

    def test_normalizer_preserves_valid_references_and_bare_ids(self):
        raw = "Cita (source:m0); referencia desnuda m1."
        self.assertEqual(normalize_source_references(raw, source()), raw)

    def test_rejects_unknown_message_reference(self):
        result = validate_checkpoint_content(
            "Proyecto Faro (source:m99).",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertFalse(result.valid)
        self.assertIn("unknown source message reference: m99", result.errors)


    def test_rejects_bare_source_ids(self):
        result = validate_checkpoint_content(
            "La cita fue corregida. Fuente: m0, m1 y m2.",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertFalse(result.valid)
        self.assertIn("malformed source message reference: m0", result.errors)

    def test_rejects_angle_bracket_source_ids(self):
        result = validate_checkpoint_content(
            "Preferencia (source:<m0>).",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertFalse(result.valid)
        self.assertIn("malformed source message reference: m0", result.errors)

    def test_rejects_sequence_reference_outside_range(self):
        result = validate_checkpoint_content(
            "Proyecto Faro [seq:8].",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertFalse(result.valid)
        self.assertIn(
            "source sequence reference is outside the range: 8",
            result.errors,
        )

    def test_rejects_source_with_missing_sequence(self):
        result = validate_checkpoint_content(
            "Resumen (m0).",
            MessageRange("conv-1", 0, 2),
            source()[:2],
        )
        self.assertFalse(result.valid)
        self.assertIn("source messages must exactly cover the expected range", result.errors)

    def test_warns_when_no_references_are_present(self):
        result = validate_checkpoint_content(
            "El proyecto se llama Faro.",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertTrue(result.valid)
        self.assertIn("checkpoint contains no explicit source references", result.warnings)

    def test_rejects_empty_content(self):
        result = validate_checkpoint_content(
            "  ",
            MessageRange("conv-1", 0, 2),
            source(),
        )
        self.assertFalse(result.valid)
        self.assertIn("checkpoint content must not be empty", result.errors)


if __name__ == "__main__":
    unittest.main()
