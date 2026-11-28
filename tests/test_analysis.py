import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ci_first_responder.analysis import (
    analyze_segment,
    fallback_analysis,
    parse_analysis,
)
from ci_first_responder.llm_client import StubLLM
from ci_first_responder.log_extract import extract_segment

FIXTURE = (
    pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "failing_log.txt"
)


class ParseAnalysisTests(unittest.TestCase):
    def test_parses_plain_json(self):
        raw = (
            '{"root_cause": "missing dep", "evidence": ["line 1"], '
            '"suggested_fix": "add it", "confidence": 0.9}'
        )
        a = parse_analysis(raw)
        self.assertEqual(a.root_cause, "missing dep")
        self.assertEqual(a.evidence, ["line 1"])
        self.assertAlmostEqual(a.confidence, 0.9)

    def test_parses_fenced_json(self):
        raw = 'Here you go:\n```json\n{"root_cause": "x", "confidence": 0.5}\n```'
        self.assertEqual(parse_analysis(raw).root_cause, "x")

    def test_parses_prose_wrapped_json(self):
        raw = 'The cause is {"root_cause": "y", "confidence": 0.25} as shown.'
        self.assertEqual(parse_analysis(raw).root_cause, "y")

    def test_confidence_is_clamped(self):
        self.assertEqual(
            parse_analysis('{"root_cause": "x", "confidence": 7}').confidence, 1.0
        )
        self.assertEqual(
            parse_analysis('{"root_cause": "x", "confidence": -2}').confidence, 0.0
        )

    def test_missing_root_cause_raises(self):
        with self.assertRaises(ValueError):
            parse_analysis('{"confidence": 0.5}')

    def test_garbage_raises(self):
        with self.assertRaises(ValueError):
            parse_analysis("no json here at all")


class StubAndFallbackTests(unittest.TestCase):
    def setUp(self):
        self.segment = extract_segment(FIXTURE.read_text(encoding="utf-8"))

    def test_stub_identifies_missing_module(self):
        a = analyze_segment(StubLLM(), "test (Python 3.12)", self.segment)
        self.assertEqual(a.source, "stub")
        self.assertIn("'requests'", a.root_cause)
        self.assertAlmostEqual(a.confidence, 0.93)
        self.assertIn("requirements.txt", a.suggested_fix)

    def test_broken_llm_falls_back(self):
        class BrokenLLM:
            def chat(self, messages, **kwargs):
                raise RuntimeError("endpoint down")

        a = analyze_segment(BrokenLLM(), "job", self.segment)
        self.assertEqual(a.source, "fallback")
        self.assertLessEqual(a.confidence, 0.1)
        self.assertTrue(a.evidence)

    def test_fallback_uses_segment_evidence(self):
        a = fallback_analysis(self.segment)
        self.assertTrue(
            any("ModuleNotFoundError" in line for line in a.evidence)
        )


if __name__ == "__main__":
    unittest.main()
