import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ci_first_responder.log_extract import clean_line, extract_segment, score_line

FIXTURE = (
    pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "failing_log.txt"
)


class CleanLineTests(unittest.TestCase):
    def test_strips_timestamp_prefix(self):
        line = "2026-11-28T01:12:10.9901298Z E   ModuleNotFoundError: boom"
        self.assertEqual(clean_line(line), "E   ModuleNotFoundError: boom")

    def test_strips_ansi_codes(self):
        self.assertEqual(clean_line("\x1b[31mred error\x1b[0m"), "red error")


class ScoreLineTests(unittest.TestCase):
    def test_exception_line_scores_high(self):
        self.assertGreaterEqual(
            score_line("E   ModuleNotFoundError: No module named 'requests'"), 8
        )

    def test_github_closing_boilerplate_scores_low(self):
        self.assertEqual(
            score_line("##[error]Process completed with exit code 1."), 4
        )

    def test_plain_line_scores_zero(self):
        self.assertEqual(score_line("Collecting flask==3.0.3"), 0)


class ExtractSegmentTests(unittest.TestCase):
    def setUp(self):
        self.log = FIXTURE.read_text(encoding="utf-8")

    def test_finds_error_in_fixture(self):
        seg = extract_segment(self.log)
        self.assertTrue(seg.found_error)
        self.assertIn("ModuleNotFoundError: No module named 'requests'", seg.text)

    def test_segment_covers_error_line_numbers(self):
        raw_lines = self.log.splitlines()
        error_idx = next(
            i for i, l in enumerate(raw_lines) if "ModuleNotFoundError" in l
        )
        seg = extract_segment(self.log)
        self.assertLessEqual(seg.start_line, error_idx + 1)
        self.assertGreaterEqual(seg.end_line, error_idx + 1)

    def test_segment_starts_at_error_block(self):
        seg = extract_segment(self.log)
        self.assertIn("ERROR collecting tests/test_client.py", seg.text)

    def test_timestamps_are_stripped_from_segment(self):
        seg = extract_segment(self.log)
        self.assertNotIn("T01:12", seg.text)

    def test_evidence_contains_exception_line(self):
        seg = extract_segment(self.log)
        self.assertTrue(
            any("ModuleNotFoundError" in line for _no, line in seg.evidence)
        )

    def test_empty_log(self):
        seg = extract_segment("")
        self.assertEqual(seg.text, "")
        self.assertFalse(seg.found_error)

    def test_log_without_errors_falls_back_to_tail(self):
        log = "\n".join(f"step {i} ok" for i in range(100))
        seg = extract_segment(log)
        self.assertFalse(seg.found_error)
        self.assertIn("step 99 ok", seg.text)

    def test_segment_respects_char_cap(self):
        log = "noise\n" * 500 + "ValueError: boom\n" + "x" * 9000
        seg = extract_segment(log, max_chars=1000)
        self.assertLessEqual(len(seg.text), 1000 + 30)


if __name__ == "__main__":
    unittest.main()
