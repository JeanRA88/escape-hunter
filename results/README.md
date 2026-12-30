# Saved measurements

One file per run, with the per-file numbers: what the label expected, what the agents
reported, where the review ended, model calls, tokens, and file reads through the MCP
server (and how many were denied).

- `2026-12-16_*.json` were measured on 16 Dec 2026 with `qwen3.5:9b`. They are summaries of
  the original run files, with the field names in English. The raw run folders (the
  model's full text for every step) are not kept in the repository.
- `2026-12-30_regression_langgraph.json` is the run made after the identifiers were renamed
  to English: same prompts, same result on the tuning set.

`python -m hunter.evaluate` writes new runs to `runs/`, which is not kept in git.
