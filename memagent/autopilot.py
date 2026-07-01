from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .alibaba import AlibabaServiceSeam, service_seams_from_env
from .audit import AuditTrail
from .memory import MemoryRecord, MemoryStore


VERTICAL = "Compliance RFP response autopilot for solo consultants and small vendors"


@dataclass(frozen=True)
class VerificationResult:
    ran: bool
    passed: bool
    confidence: float
    grounded_sources: list[str]
    reason: str


@dataclass(frozen=True)
class Checkpoint:
    enforced: bool
    status: str
    critical_action: str
    human_escalation: str


@dataclass(frozen=True)
class CircuitDecision:
    halted: bool
    reason: str
    human_escalation: str


@dataclass(frozen=True)
class AutopilotResult:
    vertical: str
    recalled_memory_citations: list[dict[str, object]]
    verification: VerificationResult
    checkpoint: Checkpoint
    circuit_breaker: CircuitDecision
    draft_action: str
    written_memory_ids: list[int]
    alibaba_service_seams: list[AlibabaServiceSeam]
    audit_trail: AuditTrail

    def to_eval_dict(self) -> dict[str, object]:
        audit_receipt = self.audit_trail.receipt()
        audit_verification = self.audit_trail.verify_chain()
        return {
            "audit_broken_at": audit_verification.broken_at,
            "audit_chain_intact": audit_verification.intact,
            "audit_event_count": len(self.audit_trail),
            "audit_head_hash": audit_receipt.head_hash,
            "alibaba_service_seams": len(self.alibaba_service_seams),
            "circuit_breaker_halted": self.circuit_breaker.halted,
            "draft_action": self.draft_action,
            "human_checkpoint_enforced": self.checkpoint.enforced,
            "memory_citation_count": len(self.recalled_memory_citations),
            "vertical": self.vertical,
            "verification_confidence": self.verification.confidence,
            "verification_ran": self.verification.ran,
            "verification_passed": self.verification.passed,
            "written_memory_ids": self.written_memory_ids,
        }


class SourceGroundedVerifier:
    """Deterministic Verifier-style guard: actions must cite intake and recalled memory."""

    def verify(
        self,
        intake: str,
        draft_action: str,
        citations: list[dict[str, object]],
    ) -> VerificationResult:
        grounded_sources = ["intake:noisy_request"]
        grounded_sources.extend(str(citation["citation_id"]) for citation in citations)
        has_intake_source = "intake:noisy_request" in draft_action
        cites_all_memories = all(str(citation["citation_id"]) in draft_action for citation in citations)
        has_enough_intake = len(intake.strip()) >= 20
        passed = has_intake_source and cites_all_memories and has_enough_intake
        confidence = 0.86 if passed and citations else 0.54
        reason = "source-grounded" if passed else "missing required source citation"
        return VerificationResult(
            ran=True,
            passed=passed,
            confidence=confidence,
            grounded_sources=grounded_sources,
            reason=reason,
        )


class CircuitBreaker:
    def __init__(self, max_consecutive_failures: int = 2, min_confidence: float = 0.65) -> None:
        self.max_consecutive_failures = max_consecutive_failures
        self.min_confidence = min_confidence
        self.consecutive_failures = 0

    def assess(self, verification: VerificationResult) -> CircuitDecision:
        if verification.confidence < self.min_confidence:
            return CircuitDecision(
                halted=True,
                reason="low confidence before critical action",
                human_escalation="route to human reviewer with verification packet",
            )
        if not verification.passed:
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0
        if self.consecutive_failures >= self.max_consecutive_failures:
            return CircuitDecision(
                halted=True,
                reason="max consecutive verification failures reached",
                human_escalation="stop automation and page human owner",
            )
        return CircuitDecision(halted=False, reason="within safety limits", human_escalation="")


class ComplianceRfpAutopilot:
    def __init__(
        self,
        store: MemoryStore,
        verifier: SourceGroundedVerifier | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self.store = store
        self.verifier = verifier or SourceGroundedVerifier()
        self.circuit_breaker = circuit_breaker or CircuitBreaker()

    def run_intake(
        self,
        user_id: str,
        session_id: str,
        noisy_intake: str,
        now: datetime | None = None,
    ) -> AutopilotResult:
        timestamp = now or datetime.now(timezone.utc)
        audit_trail = AuditTrail(seed=f"autopilot:{session_id}")
        audit_trail.append(
            "intake_received",
            {
                "intake": " ".join(noisy_intake.split()),
                "session_id": session_id,
                "user_id": user_id,
                "vertical": VERTICAL,
            },
        )
        memories = self.store.retrieve(
            user_id=user_id,
            query=noisy_intake,
            limit=4,
            token_budget=80,
            now=timestamp,
        )
        citations = [_memory_citation(memory) for memory in memories]
        audit_trail.append(
            "memories_recalled",
            {
                "citation_ids": [citation["citation_id"] for citation in citations],
                "citations": citations,
                "memory_count": len(citations),
            },
        )
        draft_action = _draft_rfp_action(noisy_intake, citations)
        verification = self.verifier.verify(noisy_intake, draft_action, citations)
        audit_trail.append(
            "verification_verdict",
            {
                "confidence": verification.confidence,
                "grounded_sources": verification.grounded_sources,
                "reasons": [verification.reason],
                "ran": verification.ran,
                "verdict": "pass" if verification.passed else "fail",
            },
        )
        circuit_decision = self.circuit_breaker.assess(verification)
        if circuit_decision.halted:
            audit_trail.append(
                "circuit_breaker_trip",
                {
                    "human_escalation": circuit_decision.human_escalation,
                    "reason": circuit_decision.reason,
                },
            )
        checkpoint = Checkpoint(
            enforced=True,
            status="PENDING_HUMAN_APPROVAL",
            critical_action="send_client_rfp_response",
            human_escalation="human must approve or edit the outbound response before send",
        )
        audit_trail.append(
            "human_checkpoint",
            {
                "critical_action": checkpoint.critical_action,
                "decision": "PENDING",
                "enforced": checkpoint.enforced,
                "human_escalation": checkpoint.human_escalation,
                "status": checkpoint.status,
            },
        )
        written_ids = [
            self.store.write_memory(
                user_id=user_id,
                text=(
                    "Autopilot drafted a compliance RFP response for "
                    f"session {session_id}; critical send action remains pending human approval."
                ),
                importance=0.7,
                tags=("autopilot", "checkpoint"),
                now=timestamp,
                metadata={
                    "source": "autopilot_outcome_log",
                    "session_id": session_id,
                    "checkpoint": checkpoint.status,
                    "verification_passed": verification.passed,
                },
            )
        ]
        audit_trail.append(
            "final_outcome",
            {
                "circuit_breaker_halted": circuit_decision.halted,
                "outcome": "pending_human_approval",
                "verification_passed": verification.passed,
                "written_memory_ids": written_ids,
            },
        )
        return AutopilotResult(
            vertical=VERTICAL,
            recalled_memory_citations=citations,
            verification=verification,
            checkpoint=checkpoint,
            circuit_breaker=circuit_decision,
            draft_action=draft_action,
            written_memory_ids=written_ids,
            alibaba_service_seams=service_seams_from_env({}),
            audit_trail=audit_trail,
        )


def trigger_circuit_breaker_for_eval() -> bool:
    breaker = CircuitBreaker(max_consecutive_failures=2, min_confidence=0.1)
    failed = VerificationResult(
        ran=True,
        passed=False,
        confidence=0.5,
        grounded_sources=[],
        reason="forced eval failure",
    )
    first = breaker.assess(failed)
    second = breaker.assess(failed)
    return not first.halted and second.halted and second.human_escalation != ""


def _draft_rfp_action(noisy_intake: str, citations: list[dict[str, object]]) -> str:
    citation_text = ", ".join(str(citation["citation_id"]) for citation in citations) or "no-memory-citations"
    cleaned = " ".join(noisy_intake.split())[:180]
    return (
        "Draft a compliance RFP response packet; do not send it. "
        f"Sources: intake:noisy_request, {citation_text}. "
        f"Noisy intake summary: {cleaned}"
    )


def _memory_citation(memory: MemoryRecord) -> dict[str, object]:
    return {
        "citation_id": f"memory:{memory.id}",
        "created_at": memory.created_at.isoformat(),
        "excerpt": memory.text[:160],
        "memory_id": memory.id,
        "score": round(memory.score, 6),
    }
