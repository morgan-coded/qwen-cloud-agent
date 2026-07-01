# qwen-cloud-agent hardening

Date: 2026-06-30

## Summary

Defects found: 2 new minor defects
Defects fixed: 2
New teeth-tests: 3
Prior fixes reconfirmed: 4
Gate verdict: pass
Secrets: clean

## H1 Injection / Unescaped Input

Classification: SAFE(with evidence; prior fix reconfirmed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forget_wildcard_is_literal -v'
```

Output:

```text
test_forget_wildcard_is_literal (tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forget_wildcard_is_literal) ... ok
OK
```

Evidence: `forget %` is treated literally and does not wildcard-delete rows. Memory queries use bound SQL parameters, and `LIKE` search terms are escaped with `ESCAPE '\'`.

## H2 Edge-Input Logic Bypass

Classification: SAFE(with evidence; prior fix reconfirmed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_stopword_only_query_returns_nothing -v'
```

Output:

```text
test_stopword_only_query_returns_nothing (tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_stopword_only_query_returns_nothing) ... ok
OK
```

Evidence: non-empty stopword-only queries return no memories instead of all rows.

## H3 Over-Eager Trigger

Classification: SAFE(with evidence; prior fix reconfirmed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_recall_question_does_not_write -v'
```

Output:

```text
test_recall_question_does_not_write (tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_recall_question_does_not_write) ... ok
OK
```

Evidence: recall questions do not create junk memories; forget intent wins over remember intent.

## H4 Hollow / Tautological Eval

Classification: SAFE(with evidence; prior eval teeth reconfirmed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forgetting_positive_control tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_recall_asserts_retrieval -v'
```

Output:

```text
test_forgetting_positive_control ... ok
test_recall_asserts_retrieval ... ok
OK
```

Evidence: forgetting has before/after positive controls and a survivor; recall asserts actual retrieved memory via `memories_used`.

## H5 Mock-Only Path Hides Real-Path Bug

Classification: DEFECT(fixed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_real_transport_wraps_non_json_success_response -v'
```

Old behavior with new test:

```text
test_real_transport_wraps_non_json_success_response ... ERROR
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
```

New behavior:

```text
test_real_transport_wraps_non_json_success_response ... ok
OK
```

Fix: `memagent/clients.py` now wraps HTTP 200 non-JSON bodies from the OpenAI-compatible Qwen transport in a clean `RuntimeError`.

## H6 Secrets / Exposure

Classification: DEFECT(fixed)

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_service_requires_token_for_public_bind tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_service_rejects_chat_without_bearer_token_when_configured -v'
```

Old behavior with new tests:

```text
test_service_requires_token_for_public_bind ... FAIL
AssertionError: RuntimeError not raised
test_service_rejects_chat_without_bearer_token_when_configured ... ERROR
http.client.RemoteDisconnected: Remote end closed connection without response
```

New behavior:

```text
test_service_requires_token_for_public_bind ... ok
test_service_rejects_chat_without_bearer_token_when_configured ... ok
OK
```

Fix: `memagent/service.py` now defaults to `127.0.0.1`, rejects non-loopback binds without `QWEN_SERVICE_TOKEN`, and requires `Authorization: Bearer <token>` for `/chat` when a token is configured. README service docs now include the token requirement.

Secrets/model-id scan:

```powershell
rg -n "<provider-key-or-real-model-id-patterns>" C:\projects\contra-comp\entries\qwen-cloud-agent
```

Output: no matches, exit 1.

## H7 Crash / Ungraceful Failure

Classification: SAFE(with evidence after fix)

Evidence: malformed service JSON already returns 400; non-JSON real-provider success bodies now produce a clean `RuntimeError`; unauthenticated mutating `/chat` requests now return 401 before entering the agent/store path.

Probe command:

```powershell
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && QWEN_MOCK=1 python3 -m unittest tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_real_transport_wraps_non_json_success_response tests.test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_service_rejects_chat_without_bearer_token_when_configured -v'
```

Output:

```text
test_real_transport_wraps_non_json_success_response ... ok
test_service_rejects_chat_without_bearer_token_when_configured ... ok
OK
```

## Prior Hardening Reconfirmation

The previously added hardening tests still pass in the full suite:

```text
test_forget_wildcard_is_literal ... ok
test_stopword_only_query_returns_nothing ... ok
test_recall_question_does_not_write ... ok
test_forgetting_positive_control ... ok
test_recall_asserts_retrieval ... ok
```

## Full Gate Evidence

Docker build:

```text
wsl -- bash -lc 'cd /mnt/c/Projects/contra-comp/entries/qwen-cloud-agent && docker build -t qwen-cloud-agent .'
Successfully built a93bf661d39f
Successfully tagged qwen-cloud-agent:latest
```

Docker offline deterministic eval:

```text
wsl -- bash -lc 'docker run --rm --network none -e QWEN_MOCK=1 qwen-cloud-agent python -m memagent.eval --mock --report json > /tmp/qwen-docker-eval-1.json && docker run --rm --network none -e QWEN_MOCK=1 qwen-cloud-agent python -m memagent.eval --mock --report json > /tmp/qwen-docker-eval-2.json && cmp -s /tmp/qwen-docker-eval-1.json /tmp/qwen-docker-eval-2.json && cat /tmp/qwen-docker-eval-1.json && printf "determinism=byte-identical\n"'
{"adapter_contract_passed": true, "all_assertions_passed": true, "bounded_retrieval_passed": true, "forgetting_passed": true, "recall_passed": true, "sessions_replayed": 2}
determinism=byte-identical
```

Docker tests:

```text
wsl -- bash -lc 'docker run --rm --network none -e QWEN_MOCK=1 qwen-cloud-agent python -m unittest discover -s tests -v'
test_adapter_contract_uses_same_client_against_openai_compatible_endpoint (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_adapter_contract_uses_same_client_against_openai_compatible_endpoint) ... ok
test_bounded_retrieval_excludes_irrelevant_and_lower_ranked_memories (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_bounded_retrieval_excludes_irrelevant_and_lower_ranked_memories) ... ok
test_forget_wildcard_is_literal (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forget_wildcard_is_literal) ... ok
test_forgetting_excludes_explicit_and_expired_memories (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forgetting_excludes_explicit_and_expired_memories) ... ok
test_forgetting_positive_control (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_forgetting_positive_control) ... ok
test_persistence_cross_session_recall_survives_restart (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_persistence_cross_session_recall_survives_restart) ... ok
test_real_transport_wraps_non_json_success_response (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_real_transport_wraps_non_json_success_response) ... ok
test_recall_asserts_retrieval (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_recall_asserts_retrieval) ... ok
test_recall_question_does_not_write (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_recall_question_does_not_write) ... ok
test_service_rejects_chat_without_bearer_token_when_configured (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_service_rejects_chat_without_bearer_token_when_configured) ... ok
test_service_requires_token_for_public_bind (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_service_requires_token_for_public_bind) ... ok
test_stopword_only_query_returns_nothing (test_required_behaviors.RequiredMemoryAgentBehaviorsTest.test_stopword_only_query_returns_nothing) ... ok

----------------------------------------------------------------------
Ran 12 tests in 1.180s

OK
```
