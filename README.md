# qwen-cloud-agent

A containerized, memory-backed **Autopilot Agent** built for the Qwen Cloud Global AI Hackathon
(Autopilot Agent track). The committed vertical is a compliance RFP response autopilot for solo
consultants and small vendors: a noisy client intake is grounded in durable organization memory,
verified against cited sources, drafted as an action packet, and stopped at a **human approval
checkpoint** before any critical send action — with every decision recorded to an **append-only,
tamper-evident audit trail** a reviewer can inspect and cryptographically verify.

The build is provider-agnostic at the code seam: all judged Qwen/DashScope details live behind
`QwenChatClient`, and the full test/eval suite runs **offline and deterministically** with
`QWEN_MOCK=1` — no network access or API key required to verify the claims below.

**Status:** solo-built, offline-verified core; deploy + demo/pitch polish still to come. Looking
for teammates to help take this to submission — see [`COLLABORATOR.md`](COLLABORATOR.md) for what's
done, what's left, and how to get involved.

**License:** [MIT](LICENSE).

## Quick Start

From this directory on any normal Docker host:

```bash
docker build -t qwen-cloud-agent .
docker run --rm -e QWEN_MOCK=1 qwen-cloud-agent python -m unittest discover -s tests -v
docker run --rm -e QWEN_MOCK=1 qwen-cloud-agent python -m memagent.eval --mock --report json
docker run --rm -e QWEN_MOCK=1 qwen-cloud-agent python -m memagent.audit --render
```

If Docker only runs inside WSL (e.g. Docker Desktop's WSL2 backend on Windows), prefix commands
accordingly:

```powershell
wsl -- bash -lc "cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && docker build -t qwen-cloud-agent . && docker run --rm -e QWEN_MOCK=1 qwen-cloud-agent python -m memagent.eval --mock --report json"
```

The eval prints one deterministic JSON object and exits non-zero if any
assertion fails.

The JSON includes the full autopilot proof flags:

- `audit_chain_intact`
- `audit_event_count`
- `gate_chat_concurrent_ok`
- `memory_recall_with_provenance`
- `verification_ran`
- `human_checkpoint_enforced`
- `circuit_breaker_triggered_on_consecutive_failures`
- `forgetting_ok`
- `alibaba_service_seams`
- `deterministic`

`python -m memagent.audit --render` prints the deterministic judge-facing
decision trail. It includes each ordered audit event, cited memory evidence,
the append-only hash chain, and the intact/tamper status.

## Service

Run the backend service in mock mode:

```bash
mkdir -p data
docker run --rm -p 8080:8080 -e QWEN_MOCK=1 -e QWEN_SERVICE_TOKEN=replace-me-demo-token -e MEMORY_DB_PATH=/data/memory.sqlite3 -v "$PWD/data:/data" qwen-cloud-agent python -m memagent.service --host 0.0.0.0 --port 8080 --db /data/memory.sqlite3
```

When binding to `0.0.0.0`, set `QWEN_SERVICE_TOKEN` and send it as a bearer
token on `/chat`. The service defaults to `127.0.0.1` if `--host` is omitted.

Send a message:

```bash
curl -s http://localhost:8080/chat \
  -H 'content-type: application/json' \
  -H "authorization: Bearer $QWEN_SERVICE_TOKEN" \
  -d '{"user_id":"demo","session_id":"s1","message":"Remember that my preferred launch snack is tamari almonds."}'
```

Then restart the service with the same mounted database path and ask:

```bash
curl -s http://localhost:8080/chat \
  -H 'content-type: application/json' \
  -H "authorization: Bearer $QWEN_SERVICE_TOKEN" \
  -d '{"user_id":"demo","session_id":"s2","message":"What launch snack should you remember for me?"}'
```

## Environment Variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `QWEN_MOCK` | yes for offline proof | Set to `1` for deterministic mock mode. Set to `0` only when using a real compatible endpoint. |
| `QWEN_BASE_URL` | real mode only | Base URL for the OpenAI-compatible Qwen/DashScope endpoint. The client appends `/chat/completions`. |
| `QWEN_API_KEY` | real mode only | Runtime API key. Never commit this value. |
| `QWEN_MODEL` | real mode only | Launch-day confirmed Qwen model id. No real model id is hardcoded in this repo. |
| `MEMORY_DB_PATH` | service mode | SQLite path for persistent memory. |
| `QWEN_SERVICE_TOKEN` | required for non-loopback service bind | Bearer token for `/chat` when binding beyond loopback. Use a private runtime secret, not the README placeholder. |
| `QWEN_EMBED_*` | not used | Reserved only if a future variant adds an embedding adapter. Current retrieval is lexical and deterministic. |
| `ALIBABA_REGION` | deploy proof only | Region used for ECS, OSS, and persistence proof capture. |
| `ALIBABA_ECS_INSTANCE_ID` | deploy proof only | ECS target identifier recorded by the human deployer. |
| `ALIBABA_OSS_BUCKET` | deploy proof only | OSS bucket for optional intake artifacts and verification packets. |
| `ALIBABA_MEMORY_BACKEND` | deploy proof only | Launch-day persistence upgrade seam, for example RDS or Tablestore. |

## Alibaba Cloud Service Seams

The runtime keeps sponsor services behind clean, offline-mockable interfaces:

1. `dashscope_qwen_chat`: Alibaba Cloud DashScope/Qwen judged model API.
2. `ecs_runtime`: Alibaba Cloud ECS container deployment target.
3. `oss_artifact_store`: Alibaba Cloud OSS store for intake artifacts,
   verification reports, and approval packets.
4. `rds_or_tablestore_memory`: Alibaba Cloud RDS or Tablestore seam for a
   launch-day persistence upgrade beyond local SQLite.

`PROOF_ALIBABA_CLOUD.md` is a human-fill template for real deployment evidence.
Actual Alibaba deployment and recording are intentionally out of scope for the
offline proof.

## Launch-Day Plug-In: Point At Real Qwen/DashScope

1. Confirm the current DashScope/Qwen OpenAI-compatible base URL, API key name,
   and model id from Alibaba Cloud Model Studio.
2. Deploy the backend container to Alibaba Cloud.
3. Set runtime env vars:

```bash
QWEN_MOCK=0
QWEN_BASE_URL=<confirmed-openai-compatible-base-url>
QWEN_API_KEY=<runtime-secret>
QWEN_MODEL=<confirmed-qwen-model-id>
MEMORY_DB_PATH=/data/memory.sqlite3
```

4. Run the same service command. The agent code still calls
   `QwenChatClient.complete(...)`; only env values change.
5. Capture the required Alibaba Cloud deployment proof and demo video.

## What Is Tested

- persistence and cross-session recall after reopening the SQLite database
- bounded retrieval that admits the top relevant memory and excludes irrelevant
  or lower-ranked memories
- forgetting via explicit `forgotten_at` and TTL expiry
- adapter contract against a local fake OpenAI-compatible `/chat/completions`
  server, with no real key and no real network endpoint
- authorized concurrent `/chat` requests against `ThreadingHTTPServer`, proving
  the Stage-1 deployment path returns real 200 responses under bearer auth
- compliance RFP autopilot loop with memory provenance, source-grounded
  verification, human checkpoint enforcement, circuit-breaker escalation, and
  3+ Alibaba Cloud service seams
- append-only hash-chained audit trail coverage, clean-chain verification,
  tamper detection, deletion/reorder detection, deterministic reruns, and
  judge-facing render output with cited evidence

See `MEMORY_DESIGN.md` for the scoring, bounded-context, and forgetting rules.
See `ARCHITECTURE.md` for the autopilot loop and service topology.
