"""Turn an extracted log segment into a structured failure analysis.

The LLM is asked to answer with JSON only:

    {"root_cause": str, "evidence": [str, ...],
     "suggested_fix": str, "confidence": 0.0-1.0}

Parsing is tolerant (code fences and surrounding prose are stripped) but
strict about shape: anything unusable raises ValueError, and the caller can
fall back to `fallback_analysis`, a heuristic answer with low confidence —
a responder that stays silent on an odd model reply is worse than one that
posts a clearly-labelled best effort.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .log_extract import ExtractedSegment

SYSTEM_PROMPT = (
    "You are CI First Responder, an agent that triages failed CI jobs. "
    "You are given the most relevant segment of a failed job's log. "
    "Identify the single most likely root cause, quote the exact log lines "
    "that prove it, and suggest the smallest concrete fix. "
    "Respond with JSON only, no prose, in exactly this shape: "
    '{"root_cause": string, "evidence": [string], '
    '"suggested_fix": string, "confidence": number between 0 and 1}.'
)


@dataclass
class Analysis:
    root_cause: str
    evidence: list[str] = field(default_factory=list)
    suggested_fix: str = ""
    confidence: float = 0.0
    source: str = "llm"  # "llm" | "stub" | "fallback"


def build_messages(job_name: str, segment: ExtractedSegment) -> list[dict]:
    user = (
        f"Failed CI job: {job_name}\n"
        f"Log segment (lines {segment.line_range} of the job log):\n"
        f"```\n{segment.text}\n```"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _extract_json(raw: str) -> dict:
    text = raw.strip()
    fenced = _FENCE_RE.search(text)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object found in LLM reply")
        text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM reply JSON is not an object")
    return data


def parse_analysis(raw: str, *, source: str = "llm") -> Analysis:
    """Parse an LLM reply into an Analysis; raises ValueError if unusable."""
    data = _extract_json(raw)
    root_cause = str(data.get("root_cause") or "").strip()
    if not root_cause:
        raise ValueError("LLM reply is missing 'root_cause'")
    evidence_raw = data.get("evidence") or []
    if isinstance(evidence_raw, str):
        evidence_raw = [evidence_raw]
    evidence = [str(e).strip()[:300] for e in evidence_raw if str(e).strip()]
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(1.0, max(0.0, confidence))
    return Analysis(
        root_cause=root_cause,
        evidence=evidence[:8],
        suggested_fix=str(data.get("suggested_fix") or "").strip(),
        confidence=confidence,
        source=source,
    )


def fallback_analysis(segment: ExtractedSegment) -> Analysis:
    """Heuristic answer used when the LLM is unreachable or unparseable."""
    evidence = [line for _no, line in segment.evidence[:4]]
    lead = evidence[0] if evidence else "see the log segment"
    return Analysis(
        root_cause=(
            "Automated analysis was unavailable, so no root cause could be "
            f"determined. The strongest error signal in the log is: {lead}"
        ),
        evidence=evidence,
        suggested_fix=(
            "Open the full job log at the evidence lines and work from the "
            "first error downwards."
        ),
        confidence=0.1,
        source="fallback",
    )


def analyze_segment(llm, job_name: str, segment: ExtractedSegment) -> Analysis:
    """Run the LLM over a segment; never raises for LLM/parse problems."""
    source = "stub" if llm.__class__.__name__ == "StubLLM" else "llm"
    try:
        raw = llm.chat(build_messages(job_name, segment))
        return parse_analysis(raw, source=source)
    except Exception:
        return fallback_analysis(segment)
