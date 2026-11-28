import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ci_first_responder.analysis import Analysis
from ci_first_responder.comment import format_comment
from ci_first_responder.log_extract import ExtractedSegment


class FormatCommentTests(unittest.TestCase):
    def setUp(self):
        self.segment = ExtractedSegment(
            text="...",
            evidence=[(52, "E   ModuleNotFoundError: No module named 'requests'")],
            start_line=41,
            end_line=57,
            found_error=True,
        )
        self.analysis = Analysis(
            root_cause="The package 'requests' is not installed.",
            evidence=["E   ModuleNotFoundError: No module named 'requests'"],
            suggested_fix="Add 'requests' to requirements.txt.",
            confidence=0.93,
            source="llm",
        )

    def test_comment_contains_all_sections(self):
        body = format_comment(
            job_name="test (Python 3.12)",
            analysis=self.analysis,
            segment=self.segment,
            run_url="https://github.com/o/r/actions/runs/42",
        )
        self.assertIn("## CI First Responder", body)
        self.assertIn("test (Python 3.12)", body)
        self.assertIn("**Root cause:** The package 'requests' is not installed.", body)
        self.assertIn("> `E   ModuleNotFoundError", body)
        self.assertIn("**Suggested fix:** Add 'requests' to requirements.txt.", body)
        self.assertIn("**Confidence:** 93%", body)
        self.assertIn("lines 41–57", body)
        self.assertIn("https://github.com/o/r/actions/runs/42", body)

    def test_comment_falls_back_to_segment_evidence(self):
        self.analysis.evidence = []
        body = format_comment(
            job_name="job", analysis=self.analysis, segment=self.segment
        )
        self.assertIn("ModuleNotFoundError", body)


if __name__ == "__main__":
    unittest.main()
