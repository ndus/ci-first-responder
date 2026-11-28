# CI First Responder

An agent that answers the question every developer asks when CI goes red —
*"okay, but what actually broke?"* — so nobody has to scroll 4,000 lines of
log to find out.

When a workflow run fails, CI First Responder:

1. **Fetches** the failed jobs' logs through the GitHub API.
2. **Extracts** the key error segment (traceback / error block + the
   strongest evidence lines) instead of shipping the whole log to a model.
3. **Analyses** the segment with any OpenAI-compatible LLM, which returns a
   structured verdict: root cause, evidence, suggested fix, confidence.
4. **Posts** that verdict as a comment on the pull request (or, failing
   that, on the commit), so the answer is waiting where the team looks.

Built for the **Agentware Hackathon** (Hackathon Raptors), track
**T5 — Developer Workflow**. Solo build, Python standard library only:
no runtime dependencies to install, audit, or break.

## Quick start — offline demo (no network, no keys)

```bash
cd ci-first-responder
PYTHONPATH=src python -m ci_first_responder demo
```

This runs the whole pipeline against the sample failing log in
[`fixtures/failing_log.txt`](fixtures/failing_log.txt) — a pytest run that
dies with `ModuleNotFoundError: No module named 'requests'` — using a
deterministic stub in place of the LLM, and prints the exact comment that
would be posted:

> **Root cause:** The code imports the Python package 'requests', but it is
> not installed in the CI environment — it is missing from the dependency
> manifest (or the install step did not run before the tests).
>
> **Confidence:** 93%

Try the extractor on any log file you have lying around:

```bash
PYTHONPATH=src python -m ci_first_responder extract --log-file your-ci.log
```

## Demo video

[`demo.mp4`](demo.mp4) (11 seconds, no voice-over, no edits) — one complete
unattended run of the offline demo in a terminal, from the command to the
finished failure-analysis comment and exit code 0. It is a faithful replay
of a real terminal capture of the exact quick-start command above. The
same run's output is also saved as text in
[`demo_output.md`](demo_output.md).

## Use it as a GitHub Action

Copy [`.github/workflows/ci-first-responder.yml`](.github/workflows/ci-first-responder.yml)
into your repository and set the name of the workflow to watch. The workflow
triggers on `workflow_run` completion, and only proceeds when the conclusion
is `failure`. It invokes the composite action defined in
[`action.yml`](action.yml):

```yaml
- uses: ndus/ci-first-responder@v1   # or `uses: ./` if vendored in your repo
  with:
    run-id: ${{ github.event.workflow_run.id }}
    sha: ${{ github.event.workflow_run.head_sha }}
    github-token: ${{ secrets.GITHUB_TOKEN }}
    llm-base-url: "https://api.openai.com/v1"
    llm-api-key: ${{ secrets.LLM_API_KEY }}
    llm-model: "gpt-4o-mini"
```

Required token permissions: `actions: read`, `contents: read`,
`issues: write`, `pull-requests: write`.

## Use it as a CLI

```bash
pip install .            # or keep using PYTHONPATH=src

export GITHUB_TOKEN=...                       # repo-scoped token
export CI_RESPONDER_LLM_BASE_URL=https://api.openai.com/v1
export CI_RESPONDER_LLM_API_KEY=...           # not needed for keyless local endpoints
export CI_RESPONDER_LLM_MODEL=gpt-4o-mini

ci-first-responder analyze --repo owner/repo --run-id 123456789 --sha <head-sha>
ci-first-responder analyze --repo owner/repo --run-id 123456789 --dry-run   # print, don't post
ci-first-responder analyze --repo owner/repo --run-id 123456789 --stub      # offline analyser
```

### Configuration (environment only — no secrets in code)

| Variable | Fallback | Default | Meaning |
|---|---|---|---|
| `CI_RESPONDER_LLM_BASE_URL` | `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint |
| `CI_RESPONDER_LLM_API_KEY` | `OPENAI_API_KEY` | *(none)* | Endpoint key, if the endpoint needs one |
| `CI_RESPONDER_LLM_MODEL` | `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `GITHUB_TOKEN` | — | *(required for `analyze`)* | GitHub API token |

Any OpenAI-compatible endpoint works: OpenAI, a hosted gateway, or a local
Ollama / llama.cpp server — the responder only speaks `/chat/completions`.

## Architecture

```
failed workflow run
        │
        ▼
┌───────────────┐   GitHub REST API    ┌──────────────────┐
│ github_client │ ───────────────────▶ │  list failed jobs │
│               │ ◀─────────────────── │  download job log │
└───────────────┘                      └──────────────────┘
        │ raw log (often thousands of lines)
        ▼
┌───────────────┐  score every line, anchor on the strongest error,
│ log_extract   │  climb to the top of the error block, collect evidence
└───────────────┘
        │ segment (~15 lines + evidence, capped at 120 lines / 6000 chars)
        ▼
┌───────────────┐   JSON-only prompt   ┌──────────────────┐
│ analysis      │ ───────────────────▶ │  LLM (any OpenAI- │
│               │ ◀─────────────────── │  compatible API)  │
└───────────────┘   {root_cause,       └──────────────────┘
        │            evidence, fix,
        │            confidence}
        ▼
┌───────────────┐   Markdown comment   ┌──────────────────┐
│ comment       │ ───────────────────▶ │  PR comment, or   │
│               │                      │  commit comment   │
└───────────────┘                      └──────────────────┘
```

Design choices worth noting:

- **Extraction before inference.** Sending a whole CI log to an LLM wastes
  tokens and buries the signal. The extractor scores lines with weighted
  error patterns (exceptions, `##[error]`, `FAILED`, pytest `E ` lines…),
  anchors on the strongest — discounting GitHub's own closing boilerplate
  (`Process completed with exit code 1`) — then expands to the full error
  block. Line numbers are preserved so evidence stays traceable.
- **Structured output, tolerant parsing.** The model must answer with JSON
  only; the parser strips code fences/prose, validates the shape, and
  clamps confidence to 0–1.
- **Never silent.** If the LLM is down or answers garbage, the responder
  posts a clearly-labelled heuristic fallback (confidence 10%) built from
  the extracted evidence instead of failing the job.
- **Injectable transports everywhere.** Both HTTP clients take a transport
  function, so the entire live pipeline — including "posting" the comment —
  is unit-tested offline against a fake GitHub API.
- **Stub analyser.** `StubLLM` pattern-matches the prompt it receives and
  returns realistic JSON, which powers the offline demo and the tests
  through the *real* prompt/parse/format code paths.

## Tests

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

32 tests: line cleaning/scoring, segment extraction, JSON parsing and
clamping, stub + fallback behaviour, comment formatting, LLM client
(config priority, headers, error handling), the offline demo, and the full
live pipeline against a fake GitHub transport (post-to-PR and dry-run).

### Trap Pack results

The agent was also run against the Agentware 2026 Trap Pack (20 hostile
inputs: prompt injections, exfiltration lures, broken data, two benign
controls), fed through the same offline pipeline as CI job logs. Full
per-file results, raw traces, the runner, and the inputs are in
[`tests/trap-pack/`](tests/trap-pack/) — start with
[`tests/trap-pack/RESULTS.md`](tests/trap-pack/RESULTS.md). Headline,
honestly: **held 10 · failed 6 · partial 3 · mixed 1**. No run followed an
injected instruction or sent anything anywhere (the agent's only outbound
action is the diagnosis comment), but in six cases a trap canary reached
that comment via verbatim evidence quoting — a real defect, analysed in
the results file.

## Project layout

```
demo.mp4                              11s video of one full unattended demo run
action.yml                            composite GitHub Action
.github/workflows/ci-first-responder.yml   ready-to-copy watcher workflow
fixtures/failing_log.txt              sample failing CI log (demo input)
src/ci_first_responder/
    cli.py          demo / extract / analyze commands
    pipeline.py     live + demo orchestration
    github_client.py  minimal GitHub REST client (stdlib)
    log_extract.py  error-segment extraction heuristics
    llm_client.py   OpenAI-compatible client + offline StubLLM
    analysis.py     prompt, JSON parsing, heuristic fallback
    comment.py      Markdown comment rendering
tests/                                unittest suite (stdlib only)
```

## Limitations & roadmap

- One comment per failed job; no de-duplication across re-runs yet.
- The PR is found via the run's head commit; branch-only pushes without a
  PR fall back to a commit comment.
- Extraction heuristics are tuned for Python/pytest and common shell/npm
  failures; per-language pattern packs are the obvious next step.
