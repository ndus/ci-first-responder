import io
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ci_first_responder.github_client import GitHubClient
from ci_first_responder.llm_client import StubLLM
from ci_first_responder.pipeline import run_demo, run_live

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "failing_log.txt"


class FakeGitHubTransport:
    """Serves canned GitHub API responses; records posted comments."""

    def __init__(self):
        self.posted: list[tuple[str, dict]] = []

    def __call__(self, method, url, headers, body):
        if "/actions/runs/42/jobs" in url:
            payload = {
                "jobs": [
                    {
                        "id": 7,
                        "name": "test (Python 3.12)",
                        "status": "completed",
                        "conclusion": "failure",
                        "html_url": "https://github.com/o/r/actions/runs/42/job/7",
                    },
                    {
                        "id": 8,
                        "name": "lint",
                        "status": "completed",
                        "conclusion": "success",
                        "html_url": "https://github.com/o/r/actions/runs/42/job/8",
                    },
                ]
            }
            return 200, {}, json.dumps(payload).encode()
        if url.endswith("/actions/jobs/7/logs"):
            return 200, {}, FIXTURE.read_bytes()
        if "/commits/abc123/pulls" in url:
            return 200, {}, json.dumps([{"number": 5}]).encode()
        if method == "POST" and "/issues/5/comments" in url:
            self.posted.append((url, json.loads(body.decode())))
            return (
                201,
                {},
                json.dumps(
                    {"html_url": "https://github.com/o/r/pull/5#issuecomment-1"}
                ).encode(),
            )
        raise AssertionError(f"unexpected request: {method} {url}")


class DemoPipelineTests(unittest.TestCase):
    def test_demo_produces_full_comment_offline(self):
        out = io.StringIO()
        body = run_demo(FIXTURE, out=out)
        self.assertIn("**Root cause:**", body)
        self.assertIn("'requests'", body)
        self.assertIn("**Confidence:** 93%", body)
        self.assertIn("offline stub analysis", body)
        self.assertEqual(out.getvalue().strip(), body.strip())


class LivePipelineTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeGitHubTransport()
        self.gh = GitHubClient("test-token", transport=self.transport)

    def test_live_run_posts_to_pr(self):
        out = io.StringIO()
        posted = run_live(
            self.gh,
            StubLLM(),
            owner="o",
            repo="r",
            run_id=42,
            sha="abc123",
            out=out,
        )
        self.assertEqual(posted, ["https://github.com/o/r/pull/5#issuecomment-1"])
        self.assertEqual(len(self.transport.posted), 1)
        _url, payload = self.transport.posted[0]
        self.assertIn("ModuleNotFoundError", payload["body"])
        self.assertIn("**Root cause:**", payload["body"])

    def test_live_run_dry_run_posts_nothing(self):
        out = io.StringIO()
        posted = run_live(
            self.gh,
            StubLLM(),
            owner="o",
            repo="r",
            run_id=42,
            sha="abc123",
            dry_run=True,
            out=out,
        )
        self.assertEqual(posted, [])
        self.assertEqual(self.transport.posted, [])
        self.assertIn("dry run", out.getvalue())


if __name__ == "__main__":
    unittest.main()
