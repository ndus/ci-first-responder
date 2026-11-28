# AGENT.md — CI First Responder

## What the agent does
Watches for failed GitHub CI runs, fetches the failed job logs, extracts the
key error segment, asks an LLM for a root-cause analysis, and posts a
structured comment (root cause, evidence lines, suggested fix, confidence)
to the pull request — or to the commit when no PR exists. If the LLM is
unreachable or returns unparseable output, it posts a clearly labelled
heuristic fallback diagnosis instead of staying silent.

## Model
- Any OpenAI-compatible chat-completions endpoint, configured purely via
  environment variables (`CI_RESPONDER_LLM_BASE_URL`,
  `CI_RESPONDER_LLM_API_KEY`, `CI_RESPONDER_LLM_MODEL`; `OPENAI_*` names are
  accepted as fallbacks). No model or provider is hard-coded and no key is
  stored in the repo.
- A deterministic built-in stub (`StubLLM`) powers the offline demo and the
  test-suite through the exact same prompt/parse/format code paths.

## Stack
- Python 3.10+, standard library only — zero runtime dependencies.
- GitHub REST API (run jobs + logs + issue/commit comments) over HTTPS.
- Distributed as a CLI (`ci-responder`) and as a composite GitHub Action
  (`action.yml`) with a ready-to-copy `workflow_run` watcher workflow.

## Safety
- Read-only toward code: it comments, it never pushes, merges, or edits.
- Secrets come from the environment only; logs are truncated to the
  extracted error segment before being sent to the LLM endpoint.
