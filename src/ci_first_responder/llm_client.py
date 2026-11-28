"""OpenAI-compatible LLM access, configured purely through the environment.

No secrets live in the code. Configuration sources, in priority order:

    CI_RESPONDER_LLM_BASE_URL   (fallback: OPENAI_BASE_URL,
                                 default https://api.openai.com/v1)
    CI_RESPONDER_LLM_API_KEY    (fallback: OPENAI_API_KEY, may be empty for
                                 local endpoints that need no key)
    CI_RESPONDER_LLM_MODEL      (fallback: OPENAI_MODEL, default gpt-4o-mini)

Any OpenAI-compatible endpoint works: OpenAI itself, a local llama.cpp /
Ollama server, or any hosted gateway that speaks /chat/completions.

A deterministic StubLLM is included for the offline demo and the tests: it
"reads" the prompt it is given and answers with rule-based JSON, so the full
pipeline (prompt -> response -> parsing) is exercised without any network.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Callable, Mapping, Optional

# transport(method, url, headers, body_bytes) -> (status, headers, body_bytes)
Transport = Callable[[str, str, dict, Optional[bytes]], tuple[int, dict, bytes]]


def _urllib_transport(
    method: str, url: str, headers: dict, body: Optional[bytes]
) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:  # surface the body to the caller
        return exc.code, dict(exc.headers or {}), exc.read()


@dataclass
class LLMConfig:
    base_url: str = "https://api.openai.com/v1"
    api_key: Optional[str] = None
    model: str = "gpt-4o-mini"
    timeout: float = 60.0

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "LLMConfig":
        env = os.environ if env is None else env
        return cls(
            base_url=(
                env.get("CI_RESPONDER_LLM_BASE_URL")
                or env.get("OPENAI_BASE_URL")
                or "https://api.openai.com/v1"
            ).rstrip("/"),
            api_key=(
                env.get("CI_RESPONDER_LLM_API_KEY") or env.get("OPENAI_API_KEY")
            ),
            model=(
                env.get("CI_RESPONDER_LLM_MODEL")
                or env.get("OPENAI_MODEL")
                or "gpt-4o-mini"
            ),
        )


class LLMError(RuntimeError):
    pass


class LLMClient:
    """Minimal /chat/completions client (standard library only)."""

    def __init__(
        self, config: LLMConfig, transport: Optional[Transport] = None
    ) -> None:
        self.config = config
        self._transport = transport or _urllib_transport

    def chat(self, messages: list[dict], *, temperature: float = 0.2) -> str:
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        url = f"{self.config.base_url}/chat/completions"
        status, _resp_headers, body = self._transport(
            "POST", url, headers, json.dumps(payload).encode("utf-8")
        )
        if status >= 400:
            raise LLMError(
                f"LLM endpoint returned HTTP {status}: "
                f"{body.decode('utf-8', 'replace')[:300]}"
            )
        try:
            data = json.loads(body.decode("utf-8"))
            return data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected LLM response shape: {exc}") from exc


class StubLLM:
    """Deterministic, offline stand-in used by the demo and the tests.

    It pattern-matches the log segment embedded in the prompt and returns a
    JSON string shaped exactly like a real model's answer, so downstream
    parsing and comment formatting run through the real code paths.
    """

    def chat(self, messages: list[dict], *, temperature: float = 0.0) -> str:
        prompt = "\n".join(m.get("content", "") for m in messages)

        match = re.search(r"ModuleNotFoundError: No module named '([^']+)'", prompt)
        if match:
            module = match.group(1)
            return json.dumps(
                {
                    "root_cause": (
                        f"The code imports the Python package '{module}', but it "
                        "is not installed in the CI environment — it is missing "
                        "from the dependency manifest (or the install step did "
                        "not run before the tests)."
                    ),
                    "evidence": self._evidence_lines(
                        prompt, ("ModuleNotFoundError", f"import {module}")
                    ),
                    "suggested_fix": (
                        f"Add '{module}' to requirements.txt (or your "
                        f"pyproject/Poetry manifest) and make sure the "
                        f"dependency-install step runs before pytest. "
                        f"Reproduce locally with: pip install {module}"
                    ),
                    "confidence": 0.93,
                }
            )

        match = re.search(r"^E\s+.*AssertionError: (.*)$", prompt, re.MULTILINE)
        if match or "AssertionError" in prompt:
            detail = match.group(1).strip() if match else "assertion failed"
            return json.dumps(
                {
                    "root_cause": (
                        f"A test assertion failed: {detail}. The code under "
                        "test produced a value the test did not expect."
                    ),
                    "evidence": self._evidence_lines(
                        prompt, ("AssertionError", "FAILED")
                    ),
                    "suggested_fix": (
                        "Run the failing test locally with -vv, compare the "
                        "actual vs expected values, and fix either the code "
                        "regression or the outdated expectation."
                    ),
                    "confidence": 0.66,
                }
            )

        if "SyntaxError" in prompt:
            return json.dumps(
                {
                    "root_cause": (
                        "Python could not parse a source file (SyntaxError), "
                        "so the job failed before any tests ran."
                    ),
                    "evidence": self._evidence_lines(prompt, ("SyntaxError",)),
                    "suggested_fix": (
                        "Open the file and line named in the evidence, fix the "
                        "syntax problem, and run python -m py_compile on it "
                        "locally before pushing."
                    ),
                    "confidence": 0.9,
                }
            )

        return json.dumps(
            {
                "root_cause": (
                    "The job failed, but the stub analyser could not match a "
                    "known failure pattern in the extracted segment."
                ),
                "evidence": self._evidence_lines(prompt, ("error", "Error")),
                "suggested_fix": (
                    "Open the full job log around the evidence lines and "
                    "inspect the first error from the top."
                ),
                "confidence": 0.35,
            }
        )

    @staticmethod
    def _evidence_lines(prompt: str, needles: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for line in prompt.splitlines():
            stripped = line.strip()
            if stripped and any(n in stripped for n in needles):
                if stripped not in out:
                    out.append(stripped[:300])
            if len(out) >= 4:
                break
        return out
