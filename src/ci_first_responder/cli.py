"""Command-line interface for CI First Responder.

Usage:
    ci-first-responder demo [--fixture PATH] [--out PATH]
    ci-first-responder extract --log-file PATH
    ci-first-responder analyze --repo OWNER/REPO --run-id N [--sha SHA]
                                [--dry-run] [--stub]

Environment:
    GITHUB_TOKEN                 token with actions:read + issues/pull-requests write
    CI_RESPONDER_LLM_BASE_URL    OpenAI-compatible endpoint (or OPENAI_BASE_URL)
    CI_RESPONDER_LLM_API_KEY     endpoint key, if any (or OPENAI_API_KEY)
    CI_RESPONDER_LLM_MODEL       model name (or OPENAI_MODEL)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .github_client import GitHubClient, GitHubError
from .llm_client import LLMClient, LLMConfig, StubLLM
from .log_extract import extract_segment
from .pipeline import run_demo, run_live

DEFAULT_FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "failing_log.txt"
)


def _add_llm_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--llm-base-url", help="OpenAI-compatible base URL")
    parser.add_argument("--llm-api-key", help="API key for the LLM endpoint")
    parser.add_argument("--llm-model", help="Model name")
    parser.add_argument(
        "--stub",
        action="store_true",
        help="Use the offline stub analyser instead of a real LLM endpoint",
    )


def _build_llm(args: argparse.Namespace):
    if getattr(args, "stub", False):
        return StubLLM()
    config = LLMConfig.from_env()
    if args.llm_base_url:
        config.base_url = args.llm_base_url.rstrip("/")
    if args.llm_api_key:
        config.api_key = args.llm_api_key
    if args.llm_model:
        config.model = args.llm_model
    return LLMClient(config)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ci-first-responder",
        description="Triage failed GitHub CI runs and post a root-cause comment.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser(
        "demo", help="Offline demo on a fixture log (no network calls)"
    )
    p_demo.add_argument(
        "--fixture",
        default=str(DEFAULT_FIXTURE),
        help="Path to a sample failing CI log",
    )
    p_demo.add_argument("--out", help="Also write the rendered comment here")

    p_extract = sub.add_parser(
        "extract", help="Print the extracted error segment of a log file"
    )
    p_extract.add_argument("--log-file", required=True)

    p_analyze = sub.add_parser(
        "analyze", help="Analyse a real failed workflow run and comment on it"
    )
    p_analyze.add_argument("--repo", required=True, help="OWNER/REPO")
    p_analyze.add_argument("--run-id", required=True, type=int)
    p_analyze.add_argument(
        "--sha", help="Head commit SHA of the run (used to find the PR)"
    )
    p_analyze.add_argument(
        "--dry-run",
        action="store_true",
        help="Print comments instead of posting them",
    )
    _add_llm_args(p_analyze)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "demo":
        run_demo(args.fixture, out_path=args.out)
        return 0

    if args.command == "extract":
        segment = extract_segment(Path(args.log_file).read_text(encoding="utf-8"))
        print(segment.text)
        print(
            f"\n[segment: lines {segment.line_range}, "
            f"found_error={segment.found_error}, "
            f"evidence={len(segment.evidence)} lines]",
            file=sys.stderr,
        )
        return 0

    if args.command == "analyze":
        if "/" not in args.repo:
            print("error: --repo must be OWNER/REPO", file=sys.stderr)
            return 2
        owner, repo = args.repo.split("/", 1)
        token = os.environ.get("GITHUB_TOKEN", "")
        if not token:
            print(
                "error: GITHUB_TOKEN is not set (needed to read logs and post "
                "comments)",
                file=sys.stderr,
            )
            return 2
        try:
            gh = GitHubClient(token)
            run_live(
                gh,
                _build_llm(args),
                owner=owner,
                repo=repo,
                run_id=args.run_id,
                sha=args.sha,
                dry_run=args.dry_run,
            )
        except GitHubError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
