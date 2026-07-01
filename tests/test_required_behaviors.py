from __future__ import annotations

import inspect
import os
import tempfile
import json
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from urllib import request as urlrequest
from urllib.error import HTTPError

from memagent.alibaba import offline_service_seam_count, service_seams_from_env
from memagent.agent import MemoryAgent
from memagent.audit import AuditTrail, render_human_readable, verify_chain
from memagent.autopilot import ComplianceRfpAutopilot, trigger_circuit_breaker_for_eval
from memagent.clients import ChatMessage, QwenChatClient
from memagent.eval import FIXED_NOW, adapter_contract_check, temporary_env
from memagent.memory import MemoryStore
from memagent.service import AgentHandler, _validate_service_security


class RequiredMemoryAgentBehaviorsTest(unittest.TestCase):
    def test_persistence_cross_session_recall_survives_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, temporary_env({"QWEN_MOCK": "1"}):
            db_path = os.path.join(tmpdir, "memory.sqlite3")
            first_agent = MemoryAgent.from_path(db_path)
            try:
                first = first_agent.handle_message(
                    user_id="user-1",
                    session_id="session-1",
                    message="Please remember that my preferred launch snack is tamari almonds.",
                )
            finally:
                first_agent.close()

            second_agent = MemoryAgent.from_path(db_path)
            try:
                second = second_agent.handle_message(
                    user_id="user-1",
                    session_id="session-2",
                    message="What launch snack should you remember for me?",
                )
            finally:
                second_agent.close()

        self.assertTrue(first.written_memory_ids)
        self.assertIn("tamari almonds", "\n".join(memory.text.lower() for memory in second.memories_used))
        self.assertEqual(second.written_memory_ids, [])

    def test_bounded_retrieval_excludes_irrelevant_and_lower_ranked_memories(self) -> None:
        store = MemoryStore(":memory:")
        try:
            store.write_memory(
                user_id="user-1",
                text="Morgan prefers matcha for late-night build reviews.",
                importance=0.9,
                now=FIXED_NOW,
            )
            store.write_memory(
                user_id="user-1",
                text="Morgan once drank cola during late-night build reviews.",
                importance=0.2,
                now=FIXED_NOW - timedelta(days=30),
            )
            store.write_memory(
                user_id="user-1",
                text="Morgan files travel receipts in blue folders.",
                importance=1.0,
                now=FIXED_NOW,
            )
            records = store.retrieve(
                user_id="user-1",
                query="late-night drink preference build",
                limit=3,
                token_budget=8,
                now=FIXED_NOW,
            )
        finally:
            store.close()

        text = "\n".join(record.text.lower() for record in records)
        self.assertIn("matcha", text)
        self.assertNotIn("cola", text)
        self.assertNotIn("receipts", text)

    def test_forgetting_excludes_explicit_and_expired_memories(self) -> None:
        store = MemoryStore(":memory:")
        try:
            store.write_memory(
                user_id="user-1",
                text="Morgan's old launch snack was licorice.",
                importance=0.9,
                now=FIXED_NOW - timedelta(days=2),
                ttl_seconds=60,
            )
            memory_id = store.write_memory(
                user_id="user-1",
                text="Morgan's temporary project code is orchid.",
                importance=0.9,
                now=FIXED_NOW,
            )
            changed = store.forget(user_id="user-1", memory_id=memory_id, now=FIXED_NOW)
            records = store.retrieve(
                user_id="user-1",
                query="old launch snack licorice temporary project code orchid",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
        finally:
            store.close()

        self.assertEqual(changed, 1)
        self.assertEqual(records, [])

    def test_forget_wildcard_is_literal(self) -> None:
        store = MemoryStore(":memory:")
        try:
            store.write_memory(
                user_id="user-1",
                text="alpha stable preference",
                importance=0.8,
                now=FIXED_NOW,
            )
            store.write_memory(
                user_id="user-1",
                text="beta stable preference",
                importance=0.8,
                now=FIXED_NOW,
            )
            with temporary_env({"QWEN_MOCK": "1"}):
                agent = MemoryAgent(store)
                response = agent.handle_message(
                    user_id="user-1",
                    session_id="session-1",
                    message="forget %",
                )
            records = store.retrieve(
                user_id="user-1",
                query="alpha beta stable preference",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
        finally:
            store.close()

        self.assertEqual(response.forgotten_count, 0)
        self.assertEqual({record.text for record in records}, {"alpha stable preference", "beta stable preference"})

    def test_stopword_only_query_returns_nothing(self) -> None:
        store = MemoryStore(":memory:")
        try:
            store.write_memory(
                user_id="user-1",
                text="alpha stable preference",
                importance=0.8,
                now=FIXED_NOW,
            )
            records = store.retrieve(
                user_id="user-1",
                query="what is the",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
        finally:
            store.close()

        self.assertEqual(records, [])

    def test_recall_question_does_not_write(self) -> None:
        store = MemoryStore(":memory:")
        try:
            with temporary_env({"QWEN_MOCK": "1"}):
                agent = MemoryAgent(store)
                agent.handle_message(
                    user_id="user-1",
                    session_id="session-1",
                    message="Please remember that my preferred launch snack is tamari almonds.",
                )
                before_count = _active_memory_count(store, "user-1")
                response = agent.handle_message(
                    user_id="user-1",
                    session_id="session-2",
                    message="What launch snack should you remember for me?",
                )
                after_count = _active_memory_count(store, "user-1")
        finally:
            store.close()

        self.assertEqual(before_count, 1)
        self.assertEqual(after_count, before_count)
        self.assertEqual(response.written_memory_ids, [])

    def test_forgetting_positive_control(self) -> None:
        store = MemoryStore(":memory:")
        try:
            store.write_memory(
                user_id="user-1",
                text="orchid_tag temporary code one",
                importance=0.8,
                now=FIXED_NOW,
            )
            store.write_memory(
                user_id="user-1",
                text="orchid_tag temporary code two",
                importance=0.8,
                now=FIXED_NOW,
            )
            store.write_memory(
                user_id="user-1",
                text="orchidXtag permanent marker",
                importance=0.8,
                now=FIXED_NOW,
            )
            before_target = store.retrieve(
                user_id="user-1",
                query="orchid_tag",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
            before_survivor = store.retrieve(
                user_id="user-1",
                query="permanent marker",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
            changed = store.forget(user_id="user-1", contains="orchid_tag", now=FIXED_NOW)
            after_target = store.retrieve(
                user_id="user-1",
                query="orchid_tag",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
            after_survivor = store.retrieve(
                user_id="user-1",
                query="permanent marker",
                limit=5,
                token_budget=50,
                now=FIXED_NOW,
            )
        finally:
            store.close()

        self.assertEqual(len(before_target), 2)
        self.assertEqual(len(before_survivor), 1)
        self.assertEqual(changed, 2)
        self.assertEqual(after_target, [])
        self.assertEqual([record.text for record in after_survivor], ["orchidXtag permanent marker"])

    def test_recall_asserts_retrieval(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, temporary_env({"QWEN_MOCK": "1"}):
            db_path = os.path.join(tmpdir, "memory.sqlite3")
            first_agent = MemoryAgent.from_path(db_path)
            try:
                first_agent.handle_message(
                    user_id="user-1",
                    session_id="session-1",
                    message="Please remember that my preferred launch snack is tamari almonds.",
                )
            finally:
                first_agent.close()

            second_agent = MemoryAgent.from_path(db_path)
            try:
                second = second_agent.handle_message(
                    user_id="user-1",
                    session_id="session-2",
                    message="What launch snack should you remember for me?",
                )
            finally:
                second_agent.close()

        self.assertIn("tamari almonds", "\n".join(memory.text.lower() for memory in second.memories_used))
        self.assertEqual(second.written_memory_ids, [])

    def test_adapter_contract_uses_same_client_against_openai_compatible_endpoint(self) -> None:
        passed, details = adapter_contract_check()
        self.assertTrue(passed, details)
        self.assertEqual(details["path"], "/compatible-mode/v1/chat/completions")
        self.assertEqual(details["model"], "contract-model")
        self.assertEqual(details["messages"], [{"role": "user", "content": "ping"}])

    def test_real_transport_wraps_non_json_success_response(self) -> None:
        class NonJsonHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                encoded = b"not-json"
                self.send_response(200)
                self.send_header("content-type", "text/plain")
                self.send_header("content-length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = HTTPServer(("127.0.0.1", 0), NonJsonHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with temporary_env(
                {
                    "QWEN_MOCK": "0",
                    "QWEN_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                    "QWEN_API_KEY": "test-key",
                    "QWEN_MODEL": "contract-model",
                }
            ):
                client = QwenChatClient.from_env()
                with self.assertRaisesRegex(RuntimeError, "non-JSON"):
                    client.complete([ChatMessage(role="user", content="ping")])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_service_requires_token_for_public_bind(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "QWEN_SERVICE_TOKEN"):
            _validate_service_security("0.0.0.0", None)
        _validate_service_security("127.0.0.1", None)

    def test_service_rejects_chat_without_bearer_token_when_configured(self) -> None:
        store = MemoryStore(":memory:")
        try:
            with temporary_env({"QWEN_MOCK": "1"}):
                AgentHandler.agent = MemoryAgent(store)
                AgentHandler.service_token = "test-token"
                server = HTTPServer(("127.0.0.1", 0), AgentHandler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    body = json.dumps(
                        {"user_id": "user-1", "session_id": "session-1", "message": "hello"}
                    ).encode("utf-8")
                    request = urlrequest.Request(
                        f"http://127.0.0.1:{server.server_port}/chat",
                        data=body,
                        method="POST",
                        headers={"content-type": "application/json"},
                    )
                    with self.assertRaises(HTTPError) as caught:
                        urlrequest.urlopen(request, timeout=5)
                    caught.exception.read()
                    caught.exception.close()
                    self.assertEqual(caught.exception.code, 401)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)
        finally:
            AgentHandler.agent.close()
            AgentHandler.service_token = None

    def test_service_accepts_concurrent_valid_bearer_chat_requests(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, temporary_env({"QWEN_MOCK": "1"}):
            db_path = os.path.join(tmpdir, "memory.sqlite3")
            agent = MemoryAgent.from_path(db_path)
            agent.handle_message(
                user_id="user-1",
                session_id="seed",
                message="Please remember that my preferred launch snack is tamari almonds.",
            )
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
                            "user_id": "user-1",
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
                except BaseException as exc:  # pragma: no cover - surfaced by assertion below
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
                AgentHandler.agent.close()
                AgentHandler.service_token = None

        for result in results:
            self.assertIsInstance(result, tuple, result)
            status, payload = result
            self.assertEqual(status, 200)
            self.assertIn("tamari almonds", payload["reply"].lower())
            self.assertTrue(any("tamari almonds" in memory.lower() for memory in payload["memories_used"]))

    def test_autopilot_loop_verifies_checkpoint_and_cites_memory(self) -> None:
        result = _run_audited_autopilot()

        self.assertEqual(result.vertical, "Compliance RFP response autopilot for solo consultants and small vendors")
        self.assertTrue(result.verification.ran)
        self.assertTrue(result.verification.passed)
        self.assertTrue(result.checkpoint.enforced)
        self.assertEqual(result.checkpoint.status, "PENDING_HUMAN_APPROVAL")
        self.assertGreaterEqual(len(result.alibaba_service_seams), 3)
        self.assertTrue(result.recalled_memory_citations)
        for citation in result.recalled_memory_citations:
            self.assertIn(str(citation["citation_id"]), result.draft_action)

    def test_trail_covers_full_decision_path(self) -> None:
        result = _run_audited_autopilot()
        entries = result.audit_trail.to_dicts()
        event_types = [str(entry["event_type"]) for entry in entries]
        expected_events = [
            "intake_received",
            "memories_recalled",
            "verification_verdict",
            "human_checkpoint",
            "final_outcome",
        ]

        positions = [event_types.index(event_type) for event_type in expected_events]
        self.assertEqual(positions, sorted(positions))
        memories_event = entries[event_types.index("memories_recalled")]
        citation_ids = memories_event["payload"]["citation_ids"]
        self.assertGreaterEqual(len(citation_ids), 1)
        self.assertIn("memory:1", citation_ids)

    def test_chain_intact_on_clean_run(self) -> None:
        result = _run_audited_autopilot()
        verification = result.audit_trail.verify_chain()

        self.assertTrue(verification.intact)
        self.assertIsNone(verification.broken_at)

    def test_tamper_is_detected(self) -> None:
        result = _run_audited_autopilot()
        tampered = result.audit_trail.to_dicts()
        tampered[1]["payload"]["citation_ids"][0] = "memory:tampered"
        verification = verify_chain(tampered, receipt=result.audit_trail.receipt())

        self.assertFalse(verification.intact)
        self.assertEqual(verification.broken_at, 2)

    def test_append_only(self) -> None:
        trail = AuditTrail(seed="append-only-test")
        trail.append("intake_received", {"value": 1})
        trail.append("memories_recalled", {"citation_ids": ["memory:1"]})
        trail.append("verification_verdict", {"verdict": "pass"})
        exported = trail.to_dicts()
        exported[0]["payload"]["value"] = 99

        self.assertEqual(trail.to_dicts()[0]["payload"]["value"], 1)
        public_methods = {
            name
            for name, value in inspect.getmembers(AuditTrail, inspect.isfunction)
            if not name.startswith("_")
        }
        self.assertEqual(public_methods, {"append", "receipt", "to_dicts", "verify_chain"})

        deleted = trail.to_dicts()
        del deleted[1]
        deletion_check = verify_chain(deleted, receipt=trail.receipt())
        self.assertFalse(deletion_check.intact)
        self.assertIsNotNone(deletion_check.broken_at)

        reordered = trail.to_dicts()
        reordered[0], reordered[1] = reordered[1], reordered[0]
        reorder_check = verify_chain(reordered, receipt=trail.receipt())
        self.assertFalse(reorder_check.intact)
        self.assertIsNotNone(reorder_check.broken_at)

    def test_deterministic(self) -> None:
        first = _run_audited_autopilot().audit_trail.to_dicts()
        second = _run_audited_autopilot().audit_trail.to_dicts()

        self.assertEqual(
            json.dumps(first, sort_keys=True, separators=(",", ":")),
            json.dumps(second, sort_keys=True, separators=(",", ":")),
        )

    def test_judge_facing_render_includes_citations_and_status(self) -> None:
        result = _run_audited_autopilot()
        rendered = render_human_readable(result.audit_trail.to_dicts(), receipt=result.audit_trail.receipt())

        self.assertIn("intact status: true", rendered)
        self.assertIn("memories_recalled", rendered)
        self.assertIn("cited evidence: memory:1", rendered)
        self.assertIn("Acme Corp RFP requires SOC2 evidence", rendered)

    def test_circuit_breaker_and_alibaba_seams_are_explicit(self) -> None:
        self.assertTrue(trigger_circuit_breaker_for_eval())
        seams = service_seams_from_env({})
        self.assertGreaterEqual(offline_service_seam_count(), 3)
        self.assertIn("dashscope_qwen_chat", {seam.name for seam in seams})
        self.assertIn("ecs_runtime", {seam.name for seam in seams})
        self.assertIn("oss_artifact_store", {seam.name for seam in seams})


def _run_audited_autopilot():
    store = MemoryStore(":memory:")
    try:
        store.write_memory(
            user_id="user-1",
            text="Acme Corp RFP requires SOC2 evidence, insurance limits, and accessibility notes.",
            importance=0.95,
            now=FIXED_NOW,
            metadata={"source": "client_profile", "source_id": "acme-rfp-context"},
        )
        autopilot = ComplianceRfpAutopilot(store)
        return autopilot.run_intake(
            user_id="user-1",
            session_id="autopilot-test",
            noisy_intake="Noisy Acme RFP intake asks for SOC2 proof and insurance language.",
            now=FIXED_NOW,
        )
    finally:
        store.close()


def _active_memory_count(store: MemoryStore, user_id: str) -> int:
    row = store._conn.execute(
        "SELECT COUNT(*) AS count FROM memories WHERE user_id = ? AND forgotten_at IS NULL",
        (user_id,),
    ).fetchone()
    return int(row["count"])


if __name__ == "__main__":
    unittest.main()
