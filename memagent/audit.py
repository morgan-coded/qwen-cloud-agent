from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType


GENESIS_HASH = "0" * 64
SAMPLE_NOW = datetime(2026, 6, 30, 12, 0, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class ChainVerification:
    intact: bool
    broken_at: int | None

    def to_dict(self) -> dict[str, object]:
        return {"intact": self.intact, "broken_at": self.broken_at}


@dataclass(frozen=True)
class AuditReceipt:
    entry_count: int
    head_hash: str

    def to_dict(self) -> dict[str, object]:
        return {"entry_count": self.entry_count, "head_hash": self.head_hash}


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    logical_ts: str
    event_type: str
    payload: Mapping[str, object]
    prev_hash: str
    entry_hash: str

    def to_dict(self) -> dict[str, object]:
        return {
            "seq": self.seq,
            "logical_ts": self.logical_ts,
            "event_type": self.event_type,
            "payload": _thaw_json(self.payload),
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


class AuditTrail:
    def __init__(self, seed: str = "qwen-audit") -> None:
        self.seed = _safe_seed(seed)
        self._entries: list[AuditEntry] = []

    def __len__(self) -> int:
        return len(self._entries)

    def append(self, event_type: str, payload: Mapping[str, object]) -> AuditEntry:
        clean_event_type = event_type.strip()
        if not clean_event_type:
            raise ValueError("event_type is required")
        clean_payload = _freeze_payload(payload)
        seq = len(self._entries) + 1
        logical_ts = f"{self.seed}:{seq:06d}"
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_HASH
        entry_hash = compute_entry_hash(
            prev_hash=prev_hash,
            seq=seq,
            logical_ts=logical_ts,
            event_type=clean_event_type,
            payload=clean_payload,
        )
        entry = AuditEntry(
            seq=seq,
            logical_ts=logical_ts,
            event_type=clean_event_type,
            payload=clean_payload,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self._entries.append(entry)
        return entry

    def to_dicts(self) -> list[dict[str, object]]:
        return [entry.to_dict() for entry in self._entries]

    def receipt(self) -> AuditReceipt:
        head_hash = self._entries[-1].entry_hash if self._entries else GENESIS_HASH
        return AuditReceipt(entry_count=len(self._entries), head_hash=head_hash)

    def verify_chain(self) -> ChainVerification:
        return verify_chain(self._entries, receipt=self.receipt())


def compute_entry_hash(
    prev_hash: str,
    seq: int,
    logical_ts: str,
    event_type: str,
    payload: Mapping[str, object],
) -> str:
    body = {
        "event_type": event_type,
        "logical_ts": logical_ts,
        "payload": _thaw_json(payload),
        "seq": seq,
    }
    return hashlib.sha256((prev_hash + _canonical_json(body)).encode("utf-8")).hexdigest()


def verify_chain(
    entries: Iterable[AuditEntry | Mapping[str, object]],
    receipt: AuditReceipt | Mapping[str, object] | None = None,
) -> ChainVerification:
    expected_seq = 1
    previous_hash = GENESIS_HASH
    last_hash = GENESIS_HASH

    for raw_entry in entries:
        entry = _entry_from_any(raw_entry)
        if entry.seq != expected_seq:
            return ChainVerification(intact=False, broken_at=entry.seq)
        expected_hash = compute_entry_hash(
            prev_hash=previous_hash,
            seq=entry.seq,
            logical_ts=entry.logical_ts,
            event_type=entry.event_type,
            payload=entry.payload,
        )
        if entry.prev_hash != previous_hash or entry.entry_hash != expected_hash:
            return ChainVerification(intact=False, broken_at=entry.seq)
        previous_hash = entry.entry_hash
        last_hash = entry.entry_hash
        expected_seq += 1

    entry_count = expected_seq - 1
    if receipt is not None:
        expected_receipt = _receipt_from_any(receipt)
        if entry_count != expected_receipt.entry_count:
            if entry_count < expected_receipt.entry_count:
                return ChainVerification(intact=False, broken_at=entry_count + 1)
            return ChainVerification(intact=False, broken_at=entry_count)
        if last_hash != expected_receipt.head_hash:
            return ChainVerification(intact=False, broken_at=entry_count if entry_count else None)

    return ChainVerification(intact=True, broken_at=None)


def render_human_readable(
    entries: Iterable[AuditEntry | Mapping[str, object]],
    receipt: AuditReceipt | Mapping[str, object] | None = None,
) -> str:
    normalized_entries = [_entry_from_any(entry) for entry in entries]
    effective_receipt = _receipt_from_any(receipt) if receipt is not None else _receipt_for_entries(normalized_entries)
    verification = verify_chain(normalized_entries, receipt=effective_receipt)
    lines = [
        "# qwen-cloud-agent decision audit trail",
        "",
        f"intact status: {str(verification.intact).lower()}",
        f"broken_at: {json.dumps(verification.broken_at)}",
        f"event_count: {effective_receipt.entry_count}",
        f"head_hash: {effective_receipt.head_hash}",
        "",
    ]
    for entry in normalized_entries:
        payload = _thaw_json(entry.payload)
        lines.append(f"## {entry.seq:04d} {entry.event_type} @ {entry.logical_ts}")
        citation_ids = payload.get("citation_ids")
        if isinstance(citation_ids, list) and citation_ids:
            lines.append(f"cited evidence: {', '.join(str(citation_id) for citation_id in citation_ids)}")
        citations = payload.get("citations")
        if isinstance(citations, list):
            for citation in citations:
                if isinstance(citation, dict):
                    citation_id = citation.get("citation_id")
                    excerpt = " ".join(str(citation.get("excerpt", "")).split())
                    if citation_id and excerpt:
                        lines.append(f"- {citation_id}: {excerpt}")
        lines.append(f"payload: {_canonical_json(payload)}")
        lines.append(f"prev_hash: {entry.prev_hash}")
        lines.append(f"entry_hash: {entry.entry_hash}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_sample_trail() -> tuple[list[dict[str, object]], AuditReceipt]:
    from .autopilot import ComplianceRfpAutopilot
    from .memory import MemoryStore

    store = MemoryStore(":memory:")
    try:
        store.write_memory(
            user_id="eval-user",
            text="Acme Corp RFP requires SOC2 evidence, insurance limits, and accessibility notes.",
            importance=0.95,
            now=SAMPLE_NOW,
            metadata={"source": "client_profile", "source_id": "acme-rfp-context"},
        )
        autopilot = ComplianceRfpAutopilot(store)
        result = autopilot.run_intake(
            user_id="eval-user",
            session_id="audit-render-sample",
            noisy_intake=(
                "Noisy intake: Acme RFP asks for SOC2 proof, insurance language, "
                "and a concise response before Friday."
            ),
            now=SAMPLE_NOW,
        )
        return result.audit_trail.to_dicts(), result.audit_trail.receipt()
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the deterministic qwen-cloud-agent audit trail.")
    parser.add_argument("--render", action="store_true", help="Print the judge-facing audit trail sample.")
    args = parser.parse_args(argv)
    if not args.render:
        parser.print_help()
        return 2

    entries, receipt = build_sample_trail()
    print(render_human_readable(entries, receipt=receipt), end="")
    return 0


def _entry_from_any(raw_entry: AuditEntry | Mapping[str, object]) -> AuditEntry:
    if isinstance(raw_entry, AuditEntry):
        return raw_entry
    if hasattr(raw_entry, "seq") and hasattr(raw_entry, "payload"):
        return AuditEntry(
            seq=int(getattr(raw_entry, "seq")),
            logical_ts=str(getattr(raw_entry, "logical_ts")),
            event_type=str(getattr(raw_entry, "event_type")),
            payload=_freeze_payload(getattr(raw_entry, "payload")),
            prev_hash=str(getattr(raw_entry, "prev_hash")),
            entry_hash=str(getattr(raw_entry, "entry_hash")),
        )
    payload = raw_entry.get("payload")
    if not isinstance(payload, Mapping):
        raise ValueError("audit entry payload must be an object")
    return AuditEntry(
        seq=int(raw_entry["seq"]),
        logical_ts=str(raw_entry["logical_ts"]),
        event_type=str(raw_entry["event_type"]),
        payload=_freeze_payload(payload),
        prev_hash=str(raw_entry["prev_hash"]),
        entry_hash=str(raw_entry["entry_hash"]),
    )


def _receipt_from_any(raw_receipt: AuditReceipt | Mapping[str, object]) -> AuditReceipt:
    if isinstance(raw_receipt, AuditReceipt):
        return raw_receipt
    if hasattr(raw_receipt, "entry_count") and hasattr(raw_receipt, "head_hash"):
        return AuditReceipt(
            entry_count=int(getattr(raw_receipt, "entry_count")),
            head_hash=str(getattr(raw_receipt, "head_hash")),
        )
    return AuditReceipt(
        entry_count=int(raw_receipt["entry_count"]),
        head_hash=str(raw_receipt["head_hash"]),
    )


def _receipt_for_entries(entries: list[AuditEntry]) -> AuditReceipt:
    head_hash = entries[-1].entry_hash if entries else GENESIS_HASH
    return AuditReceipt(entry_count=len(entries), head_hash=head_hash)


def _freeze_payload(payload: Mapping[str, object]) -> Mapping[str, object]:
    copied = json.loads(_canonical_json(payload))
    return _freeze_json(copied)


def _freeze_json(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _safe_seed(value: str) -> str:
    cleaned = "".join(character if character.isalnum() or character in "-_:" else "-" for character in value)
    return cleaned or "qwen-audit"


if __name__ == "__main__":
    raise SystemExit(main())
