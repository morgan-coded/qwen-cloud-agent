# AGENTS.md - qwen-cloud-agent durable rules

This entry is governed by `C:/Projects/contra-comp/prompts/qwen-cloud-agent.md`.

## Scope
- Write only inside `C:/Projects/contra-comp/entries/qwen-cloud-agent/` and append only to `C:/Projects/contra-comp/outbox/qwen-cloud-agent-progress.md`.
- Do not edit sibling entries, prompts, state files, repo metadata, `D:/amk-home`, or `D:/Vault PC`.
- Do not commit, push, deploy, register accounts, store API keys, or add network-dependent done gates.

## Build Rules
- Python 3.11 plus Docker, with lean pinned dependencies.
- Offline-first: every required proof runs with `QWEN_MOCK=1`, no network, and no API key.
- Keep all Qwen/DashScope details behind the adapter seam. Real endpoint values come only from env vars: `QWEN_BASE_URL`, `QWEN_API_KEY`, `QWEN_MODEL`.
- Do not hardcode a real Qwen model id. The launch-day model is selected later.
- The mock path and real OpenAI-compatible transport path must share the same call sites.

## Memory Rules
- Memory must persist to disk and survive process restart.
- Retrieval must score by relevance, importance, and recency, then fit a bounded context window.
- Forgetting must exclude explicitly forgotten or expired memories from retrieval.

## Progress Protocol
- After each milestone, re-read the progress file, append a dated checkpoint with commands/results, verified state, remaining work, and `BLOCKED? yes/no`.
- On a genuine block, stop and report the exact failing check and the smallest needed input.
- Done means the Docker build, unit tests, eval JSON, docs, hygiene files, and final progress evidence all pass exactly as required.
