# Memory Design

This build is intentionally small and auditable: deterministic mock chat,
SQLite persistence, lexical retrieval, explicit forgetting, and one adapter
seam for a launch-day Qwen/DashScope endpoint.

## Persistence

Memories are rows in SQLite. Each row stores:

- `user_id`
- memory `text`
- numeric `importance`
- `created_at` and `last_accessed_at`
- optional `expires_at`
- optional `forgotten_at`
- optional metadata JSON

The eval tears down the first `MemoryAgent`, reopens the same SQLite file with
a new `MemoryAgent`, and asks a later-session recall question. Passing recall
therefore requires disk persistence, not process memory.

## Retrieval Scoring

Retrieval is lexical and deterministic. A non-empty query must produce at
least one non-stopword token, and those query tokens must overlap candidate
memory tokens or the memory is excluded before scoring. A non-empty query made
only of stopwords returns no memories instead of treating every memory as
relevant.

Score:

```text
score = (token_overlap / query_token_count) * 10
      + importance * 2
      + 1 / (1 + age_days)
```

This exercises relevance first, then importance, then recency. The mock eval
uses a fixed clock:

```text
query: "late-night drink preference build"
selected: "Morgan prefers matcha for late-night build reviews."
  overlap = 3 / 5 = 0.60
  importance = 0.90
  age_days = 0
  score = 6.00 + 1.80 + 1.00 = 8.80

older candidate: "Morgan once drank cola during late-night build reviews."
  overlap = 3 / 5 = 0.60
  importance = 0.20
  age_days = 30
  score = 6.00 + 0.40 + 0.03 = 6.43

irrelevant candidate: "Morgan files travel receipts in blue folders."
  overlap = 0 / 5
  excluded before scoring
```

## Bounded Context Selection

After scoring, memories are sorted by score descending, then creation time
descending, then id ascending. The selector walks that ordered list and keeps
only memories that fit the remaining approximate token budget. In the mock eval,
the budget is eight tokens, which admits the top matcha memory and excludes the
older cola memory even though both share query terms.

## Forgetting And Decay

Two rules remove memories from retrieval:

- explicit forgetting sets `forgotten_at`
- TTL decay sets `expires_at`, and expired rows are skipped at read time

Rows are kept in the database for auditability, but retrieval never returns a
row whose `forgotten_at` is set or whose `expires_at` is at or before `now`.
Text-based forgetting treats `%`, `_`, and `\` as literal user text, not SQL
wildcards, before applying the substring match.

## Agent Write Rules

The agent stores explicit fact-shaped remember instructions, such as
`remember that my preferred launch snack is tamari almonds`. It does not write
new memories for recall questions (`What ... should you remember ...?`) or
imperative `remember to <verb>` phrasings. If a message contains both remember
and forget intent, the forget intent wins and no new memory is written.

## Adapter Seam

`QwenChatClient` is the only chat client used by the agent. It reads:

- `QWEN_MOCK`
- `QWEN_BASE_URL`
- `QWEN_API_KEY`
- `QWEN_MODEL`

When `QWEN_MOCK=1`, the same `complete(...)` call is served by a deterministic
local mock transport. When `QWEN_MOCK=0`, the same call goes through an
OpenAI-compatible `/chat/completions` transport. The unit and eval adapter
contract checks point that real transport at a local fake OpenAI-compatible
server, never a real network endpoint.

PLUG REVEALED MODEL HERE: on launch day, set `QWEN_BASE_URL`,
`QWEN_API_KEY`, and `QWEN_MODEL` to the confirmed DashScope/Qwen values and
leave call sites unchanged.
