# qwen-cloud-agent architecture

Committed vertical: compliance RFP response autopilot for solo consultants and
small vendors.

```mermaid
flowchart TD
    intake["Noisy client intake"] --> service["/chat service with bearer auth"]
    service --> memory["SQLite persistent memory substrate"]
    memory --> recall["Recall org and user context"]
    recall --> citations["Attach memory provenance citations"]
    citations --> verifier["Source-grounded verifier"]
    verifier --> breaker{"Circuit breaker"}
    breaker -->|low confidence or repeated failures| escalate["Human escalation packet"]
    breaker -->|safe draft| draft["Draft RFP response action"]
    draft --> checkpoint{"Human approval checkpoint"}
    checkpoint -->|not approved| stop["Stop before critical send action"]
    checkpoint -->|approved later by human| execute["Human-run send or deploy action"]
    stop --> learn["Log outcome back to persistent memory"]
    execute --> learn
    intake -. audit event .-> audit["Append-only hash-chained audit trail"]
    citations -. audit event .-> audit
    verifier -. audit event .-> audit
    breaker -. audit event when tripped .-> audit
    checkpoint -. audit event .-> audit
    learn -. audit event .-> audit

    subgraph alibaba["Alibaba Cloud service topology"]
        dashscope["DashScope / Qwen model API"]
        ecs["ECS container runtime"]
        oss["OSS artifact store"]
        rds["RDS or Tablestore memory upgrade seam"]
    end

    verifier -. judged reasoning seam .-> dashscope
    service -. deploy target .-> ecs
    verifier -. verification packet .-> oss
    memory -. launch-day persistence seam .-> rds
```

## Safety Loop

1. Intake is normalized but not trusted.
2. Memory recall returns bounded context and every recalled item is represented
   as a `memory:<id>` citation before it can influence the draft.
3. `SourceGroundedVerifier` requires the draft action to cite the intake and all
   recalled memories before the critical action is allowed to reach checkpoint.
4. `CircuitBreaker` halts on low confidence or repeated verification failures
   and routes to a human escalation packet.
5. The critical action is always held at `PENDING_HUMAN_APPROVAL`; the offline
   autopilot does not send client responses or mutate cloud resources.
6. The checkpoint outcome is written back to memory so future sessions remember
   prior automation decisions.
7. Every decision step is instrumented into an append-only local audit trail:
   `intake_received`, `memories_recalled`, `verification_verdict`,
   `human_checkpoint`, optional `circuit_breaker_trip`, and `final_outcome`.

## Tamper-Evident Audit Trail

`memagent.audit.AuditTrail` stores ordered entries as `{seq, logical_ts,
event_type, payload, prev_hash, entry_hash}`. `logical_ts` is a deterministic
seeded counter, not wall-clock time. `entry_hash` is the SHA-256 hash of the
previous hash plus canonical JSON for `{seq, logical_ts, event_type, payload}`.

`verify_chain()` recomputes the chain and returns `{intact, broken_at}`.
Callers can pass the emitted receipt `{entry_count, head_hash}` so mutation,
reordering, and truncation/deletion are all detected. The judge-facing command
is:

```bash
python -m memagent.audit --render
```

It prints the human-readable event trail, cited memory evidence, chain hashes,
and intact/tamper status without network access.

## Offline Proof Boundary

Tests and eval run with `QWEN_MOCK=1` and no real credentials. The live
DashScope/Qwen model, ECS deployment, OSS artifact capture, and RDS/Tablestore
persistence upgrade are explicit seams for the human deployer to fill after
Alibaba Cloud access is available.
