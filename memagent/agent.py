from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from .clients import ChatMessage, QwenChatClient
from .memory import MemoryRecord, MemoryStore


@dataclass(frozen=True)
class AgentResponse:
    user_id: str
    session_id: str
    reply: str
    memories_used: list[MemoryRecord]
    written_memory_ids: list[int]
    forgotten_count: int


class MemoryAgent:
    """Multi-turn agent loop with disk-backed memory and a Qwen chat seam."""

    def __init__(
        self,
        store: MemoryStore,
        chat_client: QwenChatClient | None = None,
        context_token_budget: int = 80,
    ) -> None:
        self.store = store
        self.chat_client = chat_client or QwenChatClient.from_env()
        self.context_token_budget = context_token_budget

    @classmethod
    def from_path(cls, db_path: str, **kwargs: object) -> "MemoryAgent":
        return cls(MemoryStore(db_path), **kwargs)

    def close(self) -> None:
        self.store.close()

    def handle_message(self, user_id: str, session_id: str, message: str) -> AgentResponse:
        now = datetime.now(timezone.utc)
        forgotten_count = self._apply_forgetting(user_id, message, now)
        written_ids = self._apply_memory_writes(user_id, message, now)
        memories = self.store.retrieve(
            user_id=user_id,
            query=message,
            limit=5,
            token_budget=self.context_token_budget,
            now=now,
        )
        completion = self.chat_client.complete(self._prompt_messages(message, memories))
        return AgentResponse(
            user_id=user_id,
            session_id=session_id,
            reply=completion.content,
            memories_used=memories,
            written_memory_ids=written_ids,
            forgotten_count=forgotten_count,
        )

    def _prompt_messages(self, message: str, memories: Iterable[MemoryRecord]) -> list[ChatMessage]:
        memory_lines = [f"- {memory.text}" for memory in memories]
        memory_context = "\n".join(memory_lines) if memory_lines else "- no relevant stored memories"
        return [
            ChatMessage(
                role="system",
                content=(
                    "You are a persistent-memory assistant. Use only the supplied "
                    "memory context for remembered facts, and be concise."
                ),
            ),
            ChatMessage(role="system", content=f"Memory context:\n{memory_context}"),
            ChatMessage(role="user", content=message),
        ]

    def _apply_memory_writes(self, user_id: str, message: str, now: datetime) -> list[int]:
        if _extract_forget_target(message):
            return []
        fact = _extract_remember_fact(message)
        if not fact:
            return []
        memory_id = self.store.write_memory(
            user_id=user_id,
            text=fact,
            importance=0.9,
            tags=("explicit",),
            now=now,
            metadata={"source": "agent_remember_instruction"},
        )
        return [memory_id]

    def _apply_forgetting(self, user_id: str, message: str, now: datetime) -> int:
        target = _extract_forget_target(message)
        if not target:
            return 0
        return self.store.forget(user_id=user_id, contains=target, now=now)


def _extract_remember_fact(message: str) -> str | None:
    if _looks_like_recall_question(message) or _extract_forget_target(message):
        return None
    patterns = [
        r"\bplease\s+remember\s+that\s+(?P<fact>.+)$",
        r"\bremember\s+that\s+(?P<fact>.+)$",
        r"\bplease\s+remember\s+(?P<fact>.+)$",
        r"\bremember\s+(?P<fact>.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, message, flags=re.IGNORECASE)
        if match:
            fact = _clean_fact(match.group("fact"))
            if not fact or re.match(r"(?i)^to\s+\w+\b", fact):
                return None
            return fact
    return None


def _extract_forget_target(message: str) -> str | None:
    match = re.search(r"\bforget(?:\s+that)?\s+(?P<target>.+)$", message, flags=re.IGNORECASE)
    if not match:
        return None
    return _clean_fact(match.group("target"))


def _clean_fact(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value).strip(" \t\r\n.?!")
    return cleaned[:500]


def _looks_like_recall_question(message: str) -> bool:
    stripped = message.strip()
    if "?" in stripped:
        return True
    return bool(
        re.match(
            r"(?i)^(what|when|where|why|how|who|can|could|should|would|do|does|did|is|are|will)\b",
            stripped,
        )
    )
