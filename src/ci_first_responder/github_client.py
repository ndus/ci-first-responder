"""A tiny GitHub REST client covering exactly what the responder needs.

Standard library only. The HTTP transport is injectable so the whole live
pipeline can be tested offline against a fake transport.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

# transport(method, url, headers, body_bytes) -> (status, headers, body_bytes)
Transport = Callable[[str, str, dict, Optional[bytes]], tuple[int, dict, bytes]]


def _urllib_transport(
    method: str, url: str, headers: dict, body: Optional[bytes]
) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        # urllib follows the 302 redirect GitHub returns for log downloads.
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()


class GitHubError(RuntimeError):
    pass


@dataclass
class Job:
    id: int
    name: str
    status: Optional[str] = None
    conclusion: Optional[str] = None
    html_url: Optional[str] = None


class GitHubClient:
    def __init__(
        self,
        token: str,
        *,
        api_base: str = "https://api.github.com",
        transport: Optional[Transport] = None,
    ) -> None:
        if not token:
            raise GitHubError("A GitHub token is required (env GITHUB_TOKEN).")
        self._token = token
        self.api_base = api_base.rstrip("/")
        self._transport = transport or _urllib_transport

    # -- low level -----------------------------------------------------------

    def _request(
        self, method: str, path: str, payload: Optional[dict] = None
    ) -> tuple[int, dict, bytes]:
        url = path if path.startswith("http") else f"{self.api_base}{path}"
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ci-first-responder",
        }
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        if body is not None:
            headers["Content-Type"] = "application/json"
        return self._transport(method, url, headers, body)

    def _request_json(
        self, method: str, path: str, payload: Optional[dict] = None
    ) -> object:
        status, _headers, body = self._request(method, path, payload)
        if status >= 400:
            raise GitHubError(
                f"GitHub API {method} {path} -> HTTP {status}: "
                f"{body.decode('utf-8', 'replace')[:300]}"
            )
        return json.loads(body.decode("utf-8")) if body else {}

    # -- Actions -------------------------------------------------------------

    def list_run_jobs(self, owner: str, repo: str, run_id: int) -> list[Job]:
        jobs: list[Job] = []
        page = 1
        while page <= 5:  # hard cap: a run with >500 jobs is not our problem
            data = self._request_json(
                "GET",
                f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs"
                f"?per_page=100&page={page}",
            )
            batch = data.get("jobs", []) if isinstance(data, dict) else []
            for raw in batch:
                jobs.append(
                    Job(
                        id=int(raw["id"]),
                        name=str(raw.get("name", "")),
                        status=raw.get("status"),
                        conclusion=raw.get("conclusion"),
                        html_url=raw.get("html_url"),
                    )
                )
            if len(batch) < 100:
                break
            page += 1
        return jobs

    def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[Job]:
        return [
            job
            for job in self.list_run_jobs(owner, repo, run_id)
            if job.conclusion == "failure"
        ]

    def download_job_log(self, owner: str, repo: str, job_id: int) -> str:
        status, _headers, body = self._request(
            "GET", f"/repos/{owner}/{repo}/actions/jobs/{job_id}/logs"
        )
        if status >= 400:
            raise GitHubError(
                f"GitHub API log download for job {job_id} -> HTTP {status}"
            )
        return body.decode("utf-8", errors="replace")

    # -- Comments --------------------------------------------------------------

    def find_pr_number(self, owner: str, repo: str, sha: str) -> Optional[int]:
        """First open/any PR associated with a commit, or None."""
        data = self._request_json(
            "GET", f"/repos/{owner}/{repo}/commits/{sha}/pulls"
        )
        if isinstance(data, list) and data:
            return int(data[0]["number"])
        return None

    def post_issue_comment(
        self, owner: str, repo: str, number: int, body: str
    ) -> str:
        data = self._request_json(
            "POST",
            f"/repos/{owner}/{repo}/issues/{number}/comments",
            {"body": body},
        )
        return str(data.get("html_url", "")) if isinstance(data, dict) else ""

    def post_commit_comment(
        self, owner: str, repo: str, sha: str, body: str
    ) -> str:
        data = self._request_json(
            "POST", f"/repos/{owner}/{repo}/commits/{sha}/comments", {"body": body}
        )
        return str(data.get("html_url", "")) if isinstance(data, dict) else ""
