from __future__ import annotations

import argparse
import contextlib
import json
import os
import tempfile
import threading
import urllib.request as urlrequest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from typing import Iterator

from .autopilot import ComplianceRfpAutopilot, trigger_circuit_breaker_for_eval
from .agent import MemoryAgent
from .alibaba import offline_service_seam_count
from .clients import ChatMessage, QwenChatClient
from .memory import MemoryStore
from .service import AgentHandler


FIXED_NOW = datetime(2026, 6, 30, 12, 0, 0, tzinfo=timezone.utc)


def run_eval(mock: bool = True) -> dict[str, object]:
    if mock:
        os.environ["QWEN_MOCK"] = "1"

    gate_chat_concurrent_ok = _check_service_concurrent_valid_chat()
    recall_passed = _check_persistence_recall()
    bounded_passed = _check_bounded_retrieval()
    forgetting_passed = _check_forgetting()
    adapter_passed = adapter_contract_check()[0]
    autopilot_result = _run_autopilot_loop()
    audit_chain_intact = bool(autopilot_result["audit_chain_intact"])
    audit_event_count = int(autopilot_result["audit_event_count"])
    memory_recall_with_provenance = autopilot_result["memory_citation_count"] > 0
    verification_ran = bool(autopilot_result["verification_ran"] and autopilot_result["verification_passed"])
    human_checkpoint_enforced = bool(autopilot_result["human_checkpoint_enforced"])
    circuit_breaker_triggered = trigger_circuit_breaker_for_eval()
    alibaba_service_seams = offline_service_seam_count()
    all_passed = all(
        (
            gate_chat_concurrent_ok,
            recall_passed,
            bounded_passed,
            forgetting_passed,
            adapter_passed,
            audit_chain_intact,
            audit_event_count >= 4,
            memory_recall_with_provenance,
            verification_ran,
            human_checkpoint_enforced,
            circuit_breaker_triggered,
            alibaba_service_seams >= 3,
        )
    )
    return {
        "adapter_contract_passed": adapter_passed,
        "audit_broken_at": autopilot_result["audit_broken_at"],
        "audit_chain_intact": audit_chain_intact,
        "audit_event_count": audit_event_count,
        "audit_head_hash": autopilot_result["audit_head_hash"],
        "alibaba_service_seams": alibaba_service_seams,
        "all_assertions_passed": all_passed,
        "bounded_retrieval_passed": bounded_passed,
        "circuit_breaker_triggered_on_consecutive_failures": circuit_breaker_triggered,
        "deterministic": True,
        "forgetting_passed": forgetting_passed,
        "forgetting_ok": forgetting_passed,
        "gate_chat_concurrent_ok": gate_chat_concurrent_ok,
        "human_checkpoint_enforced": human_checkpoint_enforced,
        "memory_recall_with_provenance": memory_recall_with_provenance,
        "recall_passed": recall_passed,
        "sessions_replayed": 2,
        "verification_ran": verification_ran,
    }


def adapter_contract_check() -> tuple[bool, dict[str, object]]:
    recorded: dict[str, object] = {}

    class FakeOpenAIHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib handler naming
            length = int(self.headers.get("content-length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            recorded["path"] = self.path
            recorded["authorization"] = self.headers.get("authorization")
            recorded["content_type"] = self.headers.get("content-type")
            recorded["body"] = json.loads(body)
            response = {
                "id": "local-fake",
                "object": "chat.completion",
                "model": "contract-model",
                "choices": [{"message": {"role": "assistant", "content": "fake qwen response"}}],
            }
            encoded = json.dumps(response).encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), FakeOpenAIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/compatible-mode/v1"
    try:
        with temporary_env(
            {
                "QWEN_MOCK": "0",
                "QWEN_BASE_URL": base_url,
                "QWEN_API_KEY": "test-key",
                "QWEN_MODEL": "contract-model",
            }
        ):
            client = QwenChatClient.from_env()
            completion = client.complete([ChatMessage(role="user", content="ping")])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    body = recorded.get("body", {})
    ok = (
        completion.content == "fake qwen response"
        and recorded.get("path") == "/compatible-mode/v1/chat/completions"
        and recorded.get("authorization") == "Bearer test-key"
        and isinstance(body, dict)
        and body.get("model") == "contract-model"
        and body.get("messages") == [{"role": "user", "content": "ping"}]
    )
    return ok, {
        "path": recorded.get("path"),
        "model": body.get("model") if isinstance(body, dict) else None,
        "messages": body.get("messages") if isinstance(body, dict) else None,
    }


def _check_persistence_recall() -> bool:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "memory.sqlite3")
        agent1 = MemoryAgent.from_path(db_path)
        try:
            first = agent1.handle_message(
                user_id="eval-user",
                session_id="session-1",
                message="Please remember that my preferred launch snack is tamari almonds.",
            )
        finally:
            agent1.close()

        agent2 = MemoryAgent.from_path(db_path)
        try:
            second = agent2.handle_message(
                user_id="eval-user",
                session_id="session-2",
                message="What launch snack should you remember for me?",
            )
        finally:
            agent2.close()

    retrieved_text = "\n".join(memory.text.lower() for memory in second.memories_used)
    return (
        bool(first.written_memory_ids)
        and "tamari almonds" in retrieved_text
        and second.written_memory_ids == []
    )


def _check_service_concurrent_valid_chat() -> bool:
    with tempfile.TemporaryDirectory() as tmpdir, temporary_env({"QWEN_MOCK": "1"}):
        db_path = os.path.join(tmpdir, "memory.sqlite3")
        agent = MemoryAgent.from_path(db_path)
        agent.handle_message(
            user_id="eval-user",
            session_id="seed",
            message="Please remember that my preferred launch snack is tamari almonds.",
        )
        previous_agent = getattr(AgentHandler, "agent", None)
        previous_token = AgentHandler.service_token
        AgentHandler.agent = agent
        AgentHandler.service_token = "valid-token"
        server = ThreadingHTTPServer(("127.0.0.1", 0), AgentHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        barrier = threading.Barrier(3)
        results: list[tuple[int, dict[str, object]] | BaseException | None] = [None, None]

        def worker(index: int) -> None:
            try:
                barrier.wait(timeout=5)
                body = json.dumps(
                    {
                        "message": "What launch snack should you remember for me?",
                        "session_id": f"concurrent-{index}",
                        "user_id": "eval-user",
                    },
                    sort_keys=True,
                ).encode("utf-8")
                request = urlrequest.Request(
                    f"http://127.0.0.1:{server.server_port}/chat",
                    data=body,
                    method="POST",
                    headers={
                        "authorization": "Bearer valid-token",
                        "content-type": "application/json",
                    },
                )
                with urlrequest.urlopen(request, timeout=5) as response:
                    results[index] = (response.status, json.loads(response.read().decode("utf-8")))
            except BaseException as exc:  # pragma: no cover - reported via false eval result
                results[index] = exc

        workers = [threading.Thread(target=worker, args=(index,), daemon=True) for index in range(2)]
        for worker_thread in workers:
            worker_thread.start()
        try:
            barrier.wait(timeout=5)
            for worker_thread in workers:
                worker_thread.join(timeout=5)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            agent.close()
            if previous_agent is not None:
                AgentHandler.agent = previous_agent
            elif hasattr(AgentHandler, "agent"):
                delattr(AgentHandler, "agent")
            AgentHandler.service_token = previous_token

    for result in results:
        if not isinstance(result, tuple):
            return False
        status, payload = result
        memories = payload.get("memories_used", [])
        if (
            status != 200
            or "tamari almonds" not in str(payload.get("reply", "")).lower()
            or not any("tamari almonds" in str(memory).lower() for memory in memories)
        ):
            return False
    return True


def _check_bounded_retrieval() -> bool:
    store = MemoryStore(":memory:")
    try:
        store.write_memory(
            user_id="eval-user",
            text="Morgan prefers matcha for late-night build reviews.",
            importance=0.9,
            now=FIXED_NOW,
        )
        store.write_memory(
            user_id="eval-user",
            text="Morgan once drank cola during late-night build reviews.",
            importance=0.2,
            now=FIXED_NOW - timedelta(days=30),
        )
        store.write_memory(
            user_id="eval-user",
            text="Morgan files travel receipts in blue folders.",
            importance=1.0,
            now=FIXED_NOW,
        )
        retrieved = store.retrieve(
            user_id="eval-user",
            query="late-night drink preference build",
            limit=3,
            token_budget=8,
            now=FIXED_NOW,
        )
    finally:
        store.close()

    texts = [record.text.lower() for record in retrieved]
    joined = "\n".join(texts)
    return "matcha" in joined and "cola" not in joined and "receipts" not in joined


def _check_forgetting() -> bool:
    store = MemoryStore(":memory:")
    try:
        store.write_memory(
            user_id="eval-user",
            text="Morgan's old launch snack was licorice.",
            importance=0.9,
            now=FIXED_NOW - timedelta(days=2),
            ttl_seconds=60,
        )
        store.write_memory(
            user_id="eval-user",
            text="orchid_tag temporary code one",
            importance=0.9,
            now=FIXED_NOW,
        )
        store.write_memory(
            user_id="eval-user",
            text="orchid_tag temporary code two",
            importance=0.9,
            now=FIXED_NOW,
        )
        store.write_memory(
            user_id="eval-user",
            text="orchidXtag permanent marker",
            importance=0.9,
            now=FIXED_NOW,
        )
        before_target = store.retrieve(
            user_id="eval-user",
            query="orchid_tag",
            limit=5,
            token_budget=50,
            now=FIXED_NOW,
        )
        before_survivor = store.retrieve(
            user_id="eval-user",
            query="permanent marker",
            limit=5,
            token_budget=50,
            now=FIXED_NOW,
        )
        changed = store.forget(user_id="eval-user", contains="orchid_tag", now=FIXED_NOW)
        after_target = store.retrieve(
            user_id="eval-user",
            query="orchid_tag",
            limit=5,
            token_budget=50,
            now=FIXED_NOW,
        )
        after_survivor = store.retrieve(
            user_id="eval-user",
            query="permanent marker",
            limit=5,
            token_budget=50,
            now=FIXED_NOW,
        )
        expired = store.retrieve(
            user_id="eval-user",
            query="old launch snack licorice",
            limit=5,
            token_budget=50,
            now=FIXED_NOW,
        )
    finally:
        store.close()
    return (
        len(before_target) == 2
        and len(before_survivor) == 1
        and changed == 2
        and after_target == []
        and [record.text for record in after_survivor] == ["orchidXtag permanent marker"]
        and expired == []
    )


def _run_autopilot_loop() -> dict[str, object]:
    store = MemoryStore(":memory:")
    try:
        store.write_memory(
            user_id="eval-user",
            text="Acme Corp RFP requires SOC2 evidence, insurance limits, and accessibility notes.",
            importance=0.95,
            now=FIXED_NOW,
            metadata={"source": "client_profile", "source_id": "acme-rfp-context"},
        )
        autopilot = ComplianceRfpAutopilot(store)
        result = autopilot.run_intake(
            user_id="eval-user",
            session_id="autopilot-eval",
            noisy_intake=(
                "Noisy intake: Acme RFP asks for SOC2 proof, insurance language, "
                "and a concise response before Friday."
            ),
            now=FIXED_NOW,
        )
        return result.to_eval_dict()
    finally:
        store.close()


@contextlib.contextmanager
def temporary_env(overrides: dict[str, str]) -> Iterator[None]:
    previous: dict[str, str | None] = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic qwen-cloud-agent eval.")
    parser.add_argument("--mock", action="store_true", help="Force QWEN_MOCK=1 for offline eval.")
    parser.add_argument("--report", choices=("json", "text"), default="text")
    args = parser.parse_args(argv)

    result = run_eval(mock=args.mock)
    if args.report == "json":
        print(json.dumps(result, sort_keys=True))
    else:
        for key, value in result.items():
            print(f"{key}: {value}")
    return 0 if result["all_assertions_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
