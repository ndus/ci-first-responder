"""CI First Responder — an agent that triages failed GitHub CI runs.

Pipeline: fetch failed job logs from the GitHub API -> extract the key error
segment -> ask an OpenAI-compatible LLM for a root-cause analysis -> post a
structured comment on the pull request (or commit).
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
