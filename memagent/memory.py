from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable


TOKEN_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = {
    "a",
    "an",
    "and",
    "for",
    "is",
    "me",
    "my",
    "of",
    "please",
    "should",
    "that",
    "the",
    "to",
    "what",
    "you",
}


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    user_id: str
    text: str
    importance: float
    created_at: datetime
    last_accessed_at: datetime | None
    expires_at: datetime | None
    forgotten_at: datetime | None
    score: float = 0.0

    @property
    def token_count(self) -> int:
        return len(_tokens(self.text))


class MemoryStore:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def write_memory(
        self,
        user_id: str,
        text: str,
        importance: float = 0.5,
        tags: Iterable[str] = (),
        now: datetime | None = None,
        ttl_seconds: int | None = None,
        metadata: dict[str, object] | None = None,
    ) -> int:
        timestamp = now or datetime.now(timezone.utc)
        expires_at = timestamp + timedelta(seconds=ttl_seconds) if ttl_seconds is not None else None
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO memories
                    (user_id, text, tags, importance, created_at, last_accessed_at,
                     expires_at, forgotten_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, ?)
                """,
                (
                    user_id,
                    text.strip(),
                    ",".join(tags),
                    float(importance),
                    _to_iso(timestamp),
                    _to_iso(expires_at) if expires_at else None,
                    json.dumps(metadata or {}, sort_keys=True),
                ),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def retrieve(
        self,
        user_id: str,
        query: str,
        limit: int = 5,
        token_budget: int = 80,
        now: datetime | None = None,
    ) -> list[MemoryRecord]:
        timestamp = now or datetime.now(timezone.utc)
        query_tokens = set(_tokens(query))
        if query.strip() and not query_tokens:
            return []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM memories
                WHERE user_id = ?
                  AND forgotten_at IS NULL
                  AND (expires_at IS NULL OR expires_at > ?)
                """,
                (user_id, _to_iso(timestamp)),
            ).fetchall()

            scored: list[MemoryRecord] = []
            for row in rows:
                record = _record_from_row(row)
                score = self._score(record, query_tokens, timestamp)
                if score is None:
                    continue
                scored.append(_with_score(record, score))

            scored.sort(key=lambda item: (-item.score, -item.created_at.timestamp(), item.id))

            selected: list[MemoryRecord] = []
            remaining_budget = max(0, int(token_budget))
            for record in scored:
                if len(selected) >= limit:
                    break
                cost = max(1, record.token_count)
                if cost > remaining_budget:
                    continue
                selected.append(record)
                remaining_budget -= cost

            if selected:
                ids = [record.id for record in selected]
                placeholders = ",".join("?" for _ in ids)
                self._conn.execute(
                    f"UPDATE memories SET last_accessed_at = ? WHERE id IN ({placeholders})",
                    (_to_iso(timestamp), *ids),
                )
                self._conn.commit()
            return selected

    def forget(
        self,
        user_id: str,
        memory_id: int | None = None,
        contains: str | None = None,
        now: datetime | None = None,
    ) -> int:
        timestamp = now or datetime.now(timezone.utc)
        if memory_id is None and not contains:
            raise ValueError("forget requires memory_id or contains")

        if memory_id is not None:
            with self._lock:
                cursor = self._conn.execute(
                    """
                    UPDATE memories
                    SET forgotten_at = ?
                    WHERE user_id = ? AND id = ? AND forgotten_at IS NULL
                    """,
                    (_to_iso(timestamp), user_id, memory_id),
                )
                self._conn.commit()
        else:
            with self._lock:
                cursor = self._conn.execute(
                    """
                    UPDATE memories
                    SET forgotten_at = ?
                    WHERE user_id = ? AND lower(text) LIKE ? ESCAPE '\\' AND forgotten_at IS NULL
                    """,
                    (_to_iso(timestamp), user_id, f"%{_escape_like(contains.lower())}%"),
                )
                self._conn.commit()
        return int(cursor.rowcount)

    def _score(self, record: MemoryRecord, query_tokens: set[str], now: datetime) -> float | None:
        memory_tokens = set(_tokens(record.text))
        if query_tokens:
            overlap = len(query_tokens & memory_tokens)
            if overlap == 0:
                return None
            relevance = overlap / len(query_tokens)
        else:
            relevance = 1.0
        age_days = max((now - record.created_at).total_seconds() / 86400, 0.0)
        recency = 1 / (1 + age_days)
        return relevance * 10 + record.importance * 2 + recency

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    text TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    importance REAL NOT NULL DEFAULT 0.5,
                    created_at TEXT NOT NULL,
                    last_accessed_at TEXT,
                    expires_at TEXT,
                    forgotten_at TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_user ON memories(user_id)")
            self._conn.commit()


def _tokens(value: str) -> list[str]:
    return [token for token in TOKEN_RE.findall(value.lower()) if token not in STOPWORDS]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _record_from_row(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(
        id=int(row["id"]),
        user_id=str(row["user_id"]),
        text=str(row["text"]),
        importance=float(row["importance"]),
        created_at=_from_iso(str(row["created_at"])),
        last_accessed_at=_from_iso(row["last_accessed_at"]) if row["last_accessed_at"] else None,
        expires_at=_from_iso(row["expires_at"]) if row["expires_at"] else None,
        forgotten_at=_from_iso(row["forgotten_at"]) if row["forgotten_at"] else None,
    )


def _with_score(record: MemoryRecord, score: float) -> MemoryRecord:
    return MemoryRecord(
        id=record.id,
        user_id=record.user_id,
        text=record.text,
        importance=record.importance,
        created_at=record.created_at,
        last_accessed_at=record.last_accessed_at,
        expires_at=record.expires_at,
        forgotten_at=record.forgotten_at,
        score=score,
    )


def _to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
