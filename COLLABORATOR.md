# Collaborator Brief — Compliance/RFP Autopilot Agent (Qwen Cloud Hackathon)

**TL;DR:** a working, tested, containerized agent core for the Qwen Cloud hackathon. The *hard, trust-critical
engineering is done and verified*; what's left is deploy + vertical polish + demo — the parts a teammate covers.
I own the agent/verification/backend core and I'm looking for demo/frontend, pitch, and Alibaba-deploy help.

## What it is
An **Autopilot Agent** for a compliance/RFP-response workflow. It takes a noisy intake → recalls persistent
client/org context (with provenance) → runs **source-grounded verification** → drafts an action → **stops at a
human-approval checkpoint** → logs the decision to a **tamper-evident audit trail** and learns from the outcome.
Memory is the substrate; *provable trust* is the headline — the exact pattern this enterprise rubric rewards.

## Architecture (full Mermaid in `ARCHITECTURE.md`)
```
intake → memory recall (provenance/citations) → verify (cited-evidence gate) → draft
       → HUMAN CHECKPOINT (hard stop) → circuit-breaker (halt on repeated failure)
       → append-only hash-chain AUDIT TRAIL → outcome logged back to memory
```
Backed by 4 Alibaba service seams (config/adapter stubs, offline-mockable): **DashScope/Qwen** (the judged
model), **ECS** (deploy target), **OSS** (artifacts), **RDS/Tablestore** (memory persistence).

## What's DONE & VERIFIED (independently re-checked)
- ✅ Persistent cross-session **memory** (SQLite): provenance/citations, bounded relevance+recency retrieval,
  hardened **forgetting** (SQL-injection-safe, stopword-gated) — with adversarial regression tests.
- ✅ **Source-grounded verifier** (gates an action on cited evidence + intake — fails closed on missing citations).
- ✅ **Human-approval checkpoint** — a real hard stop; there is *no* auto-send/execute code path.
- ✅ **Fail-safe circuit-breaker** — halts after N consecutive failures / low confidence, escalates to a human.
- ✅ **Tamper-evident audit trail** — append-only sha256 hash chain; judge-facing `python -m memagent.audit
  --render`. Tamper-tested: catches payload mutation, reordering, *and* deletion (each flags the right entry).
- ✅ **Qwen adapter** — OpenAI-compatible DashScope wire shape, env-keyed, with an offline mock mode.
- ✅ **`/chat` service** concurrency bug fixed (thread-safe SQLite) — a valid-bearer request returns 200; unauth 401.
- ✅ **Containerized**, **21 tests green**, **deterministic** offline eval (byte-identical re-runs), **secrets-clean**.

## What's LEFT (honest — this is the teammate slice)
- ⬜ **Wire the real Qwen model** into the draft/decision step (today it's a deterministic scaffold that proves
  the *safety architecture* offline; the real Qwen model makes the decisions autonomous). ← the key one.
- ⬜ **Deploy to Alibaba Cloud** + capture the required **deployment-proof recording**; real-Qwen smoke test.
- ⬜ **Sharpen the vertical + problem framing** (Problem Value, 25%) and the pitch.
- ⬜ **<3-min demo video**, the Devpost write-up, and presentation polish (Presentation, 15%).
- ⬜ Publish as a public OSS repo (currently private/local).

## Why it's a strong base (Qwen rubric fit)
- **Technical Depth 30% + Innovation 30%** → already carried by the verification + circuit-breaker + audit trail
  + memory depth (the tamper-proof trail is a genuine differentiator most teams won't have).
- **Problem Value 25% + Presentation 15%** → the open gaps above — exactly what a demo/pitch teammate adds.

## Roles
- **I own:** the agent/verification/memory/backend core (it's built + tested — I'll wire Qwen and keep it solid).
- **You bring:** demo/frontend, pitch/business framing, and ideally **Alibaba Cloud deploy** experience.

## Run it in ~2 minutes (see for yourself)
```
docker build -t qwen-cloud-agent .
docker run --rm qwen-cloud-agent python -m unittest discover -s tests      # 21 tests, offline
docker run --rm qwen-cloud-agent python -m memagent.eval --mock --report json   # deterministic proof
docker run --rm qwen-cloud-agent python -m memagent.audit --render          # scroll the audit trail
```
(On a machine with Docker only in WSL: prefix with `wsl -- bash -lc "cd <path> && ..."`.)
