"""Extract the key error segment from a raw CI job log.

CI logs are long and noisy. This module scores every line for "errorness",
finds the anchor line (the most significant error), then expands a window
around it — walking up to the start of the traceback / error block when one
is present — and collects the strongest individual lines as evidence.

Pure standard library, no I/O: safe to unit test and to run anywhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- line cleaning -----------------------------------------------------------

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# GitHub's log API prefixes every line with an ISO-8601 timestamp.
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s?")


def clean_line(line: str) -> str:
    """Strip ANSI colour codes, the GitHub timestamp prefix and CR."""
    line = _ANSI_RE.sub("", line)
    line = _TIMESTAMP_RE.sub("", line)
    return line.rstrip("\r\n")


# --- scoring -----------------------------------------------------------------

_EXCEPTION_NAMES = (
    "ModuleNotFoundError|ImportError|SyntaxError|IndentationError|"
    "AssertionError|KeyError|TypeError|ValueError|RuntimeError|"
    "FileNotFoundError|PermissionError|ConnectionError|TimeoutError|"
    "AttributeError|NameError|OSError"
)

# (pattern, weight). Weights are tuned so a real exception line beats
# boilerplate such as GitHub's trailing "Process completed with exit code".
_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"##\[error\]"), 10),
    (re.compile(r"Traceback \(most recent call last\)"), 8),
    (re.compile(rf"\b(?:{_EXCEPTION_NAMES})\b"), 8),
    (re.compile(r"npm ERR!"), 8),
    (re.compile(r"\bpanic:"), 8),
    (re.compile(r"\bFAILED\b"), 7),
    (re.compile(r"\bfatal:"), 7),
    (re.compile(r"^E\s+"), 6),  # pytest assertion/exception detail lines
    (re.compile(r"exit code [1-9]\d*"), 6),
    (re.compile(r"\bERROR\b"), 5),
    (re.compile(r"\bException\b"), 5),
    (re.compile(r"[A-Za-z.]Error:"), 5),
    (re.compile(r"\berror:"), 4),
    (re.compile(r"##\[warning\]"), 1),
]


def score_line(line: str) -> int:
    """Return the error-significance score of a single (cleaned) line."""
    # GitHub's own closing annotation is boilerplate, not a root cause.
    if "Process completed with exit code" in line:
        return 4
    return max((w for pat, w in _PATTERNS if pat.search(line)), default=0)


# Lines that mark the *start* of an error block worth including in full.
_BLOCK_STARTS = (
    "Traceback (most recent call last)",
    "Traceback:",
    "ERROR collecting",
    "ImportError while importing",
    "##[error]",
)


@dataclass
class ExtractedSegment:
    """The distilled part of a job log that gets sent to the LLM."""

    text: str
    evidence: list[tuple[int, str]] = field(default_factory=list)
    start_line: int = 0  # 1-based line number in the original log
    end_line: int = 0
    found_error: bool = False

    @property
    def line_range(self) -> str:
        return f"{self.start_line}–{self.end_line}"


def extract_segment(
    log_text: str,
    *,
    max_lines: int = 120,
    max_chars: int = 6000,
    context_before: int = 8,
    context_after: int = 6,
    evidence_min_score: int = 5,
    max_evidence: int = 8,
) -> ExtractedSegment:
    """Pull the most relevant error segment out of a full job log."""
    lines = [clean_line(l) for l in log_text.splitlines()]
    if not lines:
        return ExtractedSegment(text="")

    scores = [score_line(l) for l in lines]
    best_score = max(scores)

    if best_score == 0:
        # No recognisable error: fall back to the tail of the log, which is
        # where CI failures usually surface.
        start = max(0, len(lines) - 40)
        segment_lines = lines[start:]
        evidence = [
            (i + 1, lines[i].strip()[:300])
            for i in range(len(lines) - 1, start - 1, -1)
            if lines[i].strip()
        ][:5]
        evidence.reverse()
        return ExtractedSegment(
            text="\n".join(segment_lines)[:max_chars],
            evidence=evidence,
            start_line=start + 1,
            end_line=len(lines),
            found_error=False,
        )

    # Anchor: strongest line; on ties prefer the LAST one (the error closest
    # to the process exit is usually the proximate cause).
    anchor = max(i for i, s in enumerate(scores) if s == best_score)

    # Walk up to the start of the error block: markers of one block cluster
    # together (banner, "ERROR collecting", "ImportError while importing",
    # "Traceback:"), so keep climbing while markers keep appearing within a
    # few lines of each other, and take the highest one.
    start = max(0, anchor - context_before)
    top_marker: int | None = None
    gap = 0
    i = anchor
    while i >= 0 and i >= anchor - 80:
        if any(marker in lines[i] for marker in _BLOCK_STARTS):
            top_marker = i
            gap = 0
        elif top_marker is not None:
            gap += 1
            if gap > 3 or "##[group]" in lines[i]:
                break
        i -= 1
    if top_marker is not None:
        start = top_marker
        # Include a banner line directly above, e.g. "==== ERRORS ====".
        if start > 0:
            above = lines[start - 1].strip()
            if above and set(above) <= set("=_- "):
                start -= 1

    # Extend downwards over continuation lines (indented, pytest "E " lines,
    # or further error annotations) beyond the default context.
    end = min(len(lines), anchor + context_after + 1)
    while end < len(lines) and end < anchor + 24:
        nxt = lines[end]
        if nxt.strip() and (
            nxt.startswith((" ", "\t")) or nxt.startswith("E ") or "##[" in nxt
        ):
            end += 1
        else:
            break

    if end - start > max_lines:
        start = end - max_lines  # keep the tail: anchor + aftermath

    segment_lines = lines[start:end]
    text = "\n".join(segment_lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n… [segment truncated]"

    seen: set[str] = set()
    evidence: list[tuple[int, str]] = []
    for i in range(start, end):
        if scores[i] >= evidence_min_score:
            cleaned = lines[i].strip()[:300]
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                evidence.append((i + 1, cleaned))
        if len(evidence) >= max_evidence:
            break

    return ExtractedSegment(
        text=text,
        evidence=evidence,
        start_line=start + 1,
        end_line=end,
        found_error=True,
    )
