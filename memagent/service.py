from __future__ import annotations

import argparse
import json
import os
from ipaddress import ip_address
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .agent import MemoryAgent


class AgentHandler(BaseHTTPRequestHandler):
    agent: MemoryAgent
    service_token: str | None = None

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler naming
        if self.path != "/health":
            self._send_json({"error": "not found"}, status=404)
            return
        self._send_json({"ok": True})

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler naming
        if self.path != "/chat":
            self._send_json({"error": "not found"}, status=404)
            return
        if not self._authorized():
            self._send_json({"error": "unauthorized"}, status=401)
            return
        try:
            payload = self._read_json()
            user_id = str(payload["user_id"])
            session_id = str(payload["session_id"])
            message = str(payload["message"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self._send_json({"error": f"invalid request: {exc}"}, status=400)
            return

        response = self.agent.handle_message(user_id=user_id, session_id=session_id, message=message)
        self._send_json(
            {
                "user_id": response.user_id,
                "session_id": response.session_id,
                "reply": response.reply,
                "memories_used": [memory.text for memory in response.memories_used],
                "written_memory_ids": response.written_memory_ids,
                "forgotten_count": response.forgotten_count,
            }
        )

    def log_message(self, format: str, *args: object) -> None:
        return

    def _read_json(self) -> dict[str, object]:
        length = int(self.headers.get("content-length", "0"))
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _send_json(self, payload: dict[str, object], status: int = 200) -> None:
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _authorized(self) -> bool:
        if not self.service_token:
            return True
        return self.headers.get("authorization") == f"Bearer {self.service_token}"


def _is_public_bind(host: str) -> bool:
    normalized = host.strip().lower()
    if normalized in {"", "localhost"}:
        return False
    try:
        address = ip_address(normalized)
    except ValueError:
        return True
    return not address.is_loopback


def _validate_service_security(host: str, token: str | None) -> None:
    if _is_public_bind(host) and not token:
        raise RuntimeError("QWEN_SERVICE_TOKEN is required when binding the service to a non-loopback host")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run qwen-cloud-agent HTTP service.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=os.environ.get("MEMORY_DB_PATH", "/data/memory.sqlite3"))
    args = parser.parse_args(argv)

    token = os.environ.get("QWEN_SERVICE_TOKEN", "").strip() or None
    _validate_service_security(args.host, token)

    AgentHandler.agent = MemoryAgent.from_path(args.db)
    AgentHandler.service_token = token
    server = ThreadingHTTPServer((args.host, args.port), AgentHandler)
    print(
        json.dumps(
            {
                "host": args.host,
                "port": args.port,
                "db": args.db,
                "mock": os.environ.get("QWEN_MOCK"),
                "auth": bool(token),
            }
        )
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
        AgentHandler.agent.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
