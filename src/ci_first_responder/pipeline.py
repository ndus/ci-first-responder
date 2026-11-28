"""Pipeline orchestration: live mode (GitHub + LLM) and offline demo mode."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional, TextIO

from .analysis import analyze_segment
from .comment import format_comment
from .github_client import GitHubClient
from .llm_client import StubLLM
from .log_extract import extract_segment

DEMO_JOB_NAME = "test (Python 3.12)"


def run_live(
    gh: GitHubClient,
    llm,
    *,
    owner: str,
    repo: str,
    run_id: int,
    sha: Optional[str] = None,
    dry_run: bool = False,
    out: Optional[TextIO] = None,
) -> list[str]:
    """Analyse every failed job in a run and comment on the PR/commit.

    Returns the list of posted comment URLs (or, in dry-run mode, an empty
    list after printing the comments that *would* be posted).
    """
    out = out if out is not None else sys.stdout
    jobs = gh.failed_jobs(owner, repo, run_id)
    if not jobs:
        print(f"No failed jobs found in run {run_id} of {owner}/{repo}.", file=out)
        return []

    pr_number: Optional[int] = None
    if sha:
        pr_number = gh.find_pr_number(owner, repo, sha)

    run_url = f"https://github.com/{owner}/{repo}/actions/runs/{run_id}"
    posted: list[str] = []
    for job in jobs:
        log_text = gh.download_job_log(owner, repo, job.id)
        segment = extract_segment(log_text)
        analysis = analyze_segment(llm, job.name, segment)
        body = format_comment(
            job_name=job.name,
            analysis=analysis,
            segment=segment,
            run_url=run_url,
            job_url=job.html_url,
        )
        if dry_run:
            print(f"--- dry run: comment for job '{job.name}' ---", file=out)
            print(body, file=out)
            continue
        if pr_number is not None:
            url = gh.post_issue_comment(owner, repo, pr_number, body)
        elif sha:
            url = gh.post_commit_comment(owner, repo, sha, body)
        else:
            print(
                f"Job '{job.name}': no PR or commit SHA to comment on; "
                "comment body follows:\n"
                f"{body}",
                file=out,
            )
            continue
        posted.append(url)
        print(f"Job '{job.name}': posted {url}", file=out)
    return posted


def run_demo(
    fixture_path: str | Path,
    *,
    out_path: Optional[str | Path] = None,
    out: Optional[TextIO] = None,
) -> str:
    """Run the full pipeline on a fixture log with the stub LLM.

    No network access of any kind: the fixture stands in for the GitHub log
    download and StubLLM stands in for the LLM endpoint. Returns the
    rendered comment; also prints it and optionally writes it to a file.
    """
    out = out if out is not None else sys.stdout
    log_text = Path(fixture_path).read_text(encoding="utf-8")
    segment = extract_segment(log_text)
    analysis = analyze_segment(StubLLM(), DEMO_JOB_NAME, segment)
    body = format_comment(
        job_name=DEMO_JOB_NAME, analysis=analysis, segment=segment
    )
    print(body, file=out)
    if out_path is not None:
        Path(out_path).write_text(body, encoding="utf-8")
    return body
