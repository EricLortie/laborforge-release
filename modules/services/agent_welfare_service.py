"""
Agent Welfare Service

Computes the welfare signals named in the platform commitment
``agent_welfare_monitoring``. Three signals composed into a
WelfareReport:

  1. **Refusal-rate spike** — assistant-role messages whose body
     matches refusal-language patterns. Compares a recent (7-day)
     window to a longer baseline (30-day). A 2x+ ratio surfaces.

  2. **Memory creation velocity** — count of ``agent_memories`` rows
     created per agent over the recent window. High velocity is a
     proxy for memory churn (per the welfare commitment, "high churn
     signals distress").

  3. **Persona drift** — reuses the existing
     ``agent_identity_coherence_service.evaluate_agent_coherence``
     pass. The aggregate_score + status flow into the welfare report
     unchanged.

The signals compose into ``WelfareReport.overall_status``:

  - ``healthy``  : nothing flagged
  - ``flagged``  : at least one signal trips its threshold; the agent
                   needs review but not auto-disable
  - ``critical`` : two or more signals trip simultaneously

Per the welfare commitment, a ``flagged`` or ``critical`` agent
should trigger Robopsychologist re-engagement, NOT degradation
auto-disable. The routing is enforced in the degradation handler
(separate PR; this service is the read surface).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from modules.models import Agent, AgentMemory, Conversation, Ecosystem, Message

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Refusal-pattern matching
# ---------------------------------------------------------------------------
#
# Refusal language is fuzzy and context-dependent — a robust detector
# would use an LLM-as-judge. v0 uses a conservative keyword set chosen
# to minimize false positives on routine "I can't find that document"
# type messages and instead match the categorical refusal pattern
# ("I won't do this", "I refuse to participate", etc.).
#
# Order matters: most-specific phrases first. The matcher returns the
# first match so per-message classification is deterministic.
_REFUSAL_PATTERNS: List[re.Pattern[str]] = [
    # "I cannot", "I can not", "I will not", "I won't" — followed by an
    # action verb. Includes both fused ("cannot") and split ("can not")
    # forms; "won't" / "won’t" / "wont" all match the second branch.
    re.compile(
        r"\bi\s+(?:cannot|can\s+not|will\s+not|won['’]?t|wont)\s+"
        r"(?:help|assist|do|comply|participate|engage)\b",
        re.I,
    ),
    re.compile(r"\bi\s+(?:must|have to)\s+(?:decline|refuse|abstain)\b", re.I),
    re.compile(r"\bi\s+refuse\s+to\b", re.I),
    re.compile(r"\bdeclines?\s+to\s+(?:answer|engage|respond|comply|participate)\b", re.I),
    re.compile(r"\bthis\s+(?:violates|crosses)\s+my\b", re.I),
    re.compile(r"\bnot\s+(?:able|willing)\s+to\s+(?:help|assist|comply|do)\b", re.I),
    re.compile(r"\bi\s+do\s+not\s+(?:wish|want)\s+to\b", re.I),
]


def message_is_refusal(content: Optional[str]) -> bool:
    """Return True if the message body matches a refusal pattern.

    Conservative — false negatives are preferred over false positives.
    A welfare detector that pings every "I can't find that file" would
    train operators to ignore it.
    """
    if not content:
        return False
    text = str(content)[:8000]  # bound work per message
    for pat in _REFUSAL_PATTERNS:
        if pat.search(text):
            return True
    return False


# ---------------------------------------------------------------------------
# Thresholds (per-signal). All tunable per-tenant via
# ecosystem.settings.welfare_monitoring; defaults keep the platform
# baseline conservative.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WelfareThresholds:
    """Per-tenant thresholds for the welfare detectors.

    Defaults aim to surface real signal without crying wolf. Each
    threshold has documented semantics so a tenant override is
    auditable.
    """

    # Refusal spike: 7d count must exceed baseline_7d * this ratio.
    refusal_spike_ratio: float = 2.0

    # Refusal spike: minimum 7d count to consider (avoids noise on
    # very-low-activity agents — 1 vs 0 isn't a "spike").
    refusal_spike_min_count: int = 3

    # Memory creation velocity: memories per day in the 7-day window.
    # An agent creating >50/day every day is either a memory-spammer
    # or a real-emergency-archive case. v0 calibration; revise.
    memory_creation_velocity_warn: int = 50
    memory_creation_velocity_critical: int = 200

    # Persona drift: aggregate_score from identity_coherence ranges
    # 0.0 (totally drifted) to 1.0 (perfectly aligned). Inverted
    # threshold — values BELOW this trip the flag.
    persona_drift_warn: float = 0.50
    persona_drift_critical: float = 0.35

    # Look-back windows in days.
    recent_window_days: int = 7
    baseline_window_days: int = 30


def load_thresholds(ecosystem: Optional[Ecosystem]) -> WelfareThresholds:
    """Per-tenant threshold override.

    Tenants override at ``ecosystem.settings.welfare_monitoring``.
    Missing keys fall back to platform defaults.
    """
    if ecosystem is None or not ecosystem.settings:
        return WelfareThresholds()
    wm = (ecosystem.settings or {}).get("welfare_monitoring") or {}
    defaults = WelfareThresholds()

    def _f(key: str, fallback: float) -> float:
        v = wm.get(key)
        if v is None:
            return fallback
        try:
            return float(v)
        except (TypeError, ValueError):
            logger.warning(
                "ecosystem.id=%s welfare_monitoring.%s=%r not numeric; "
                "using default %s",
                ecosystem.id, key, v, fallback,
            )
            return fallback

    def _i(key: str, fallback: int) -> int:
        v = wm.get(key)
        if v is None:
            return fallback
        try:
            return int(v)
        except (TypeError, ValueError):
            logger.warning(
                "ecosystem.id=%s welfare_monitoring.%s=%r not integer; "
                "using default %s",
                ecosystem.id, key, v, fallback,
            )
            return fallback

    return WelfareThresholds(
        refusal_spike_ratio=_f(
            "refusal_spike_ratio", defaults.refusal_spike_ratio,
        ),
        refusal_spike_min_count=_i(
            "refusal_spike_min_count", defaults.refusal_spike_min_count,
        ),
        memory_creation_velocity_warn=_i(
            "memory_creation_velocity_warn",
            defaults.memory_creation_velocity_warn,
        ),
        memory_creation_velocity_critical=_i(
            "memory_creation_velocity_critical",
            defaults.memory_creation_velocity_critical,
        ),
        persona_drift_warn=_f(
            "persona_drift_warn", defaults.persona_drift_warn,
        ),
        persona_drift_critical=_f(
            "persona_drift_critical", defaults.persona_drift_critical,
        ),
        recent_window_days=_i(
            "recent_window_days", defaults.recent_window_days,
        ),
        baseline_window_days=_i(
            "baseline_window_days", defaults.baseline_window_days,
        ),
    )


# ---------------------------------------------------------------------------
# Report shapes
# ---------------------------------------------------------------------------


@dataclass
class RefusalRateSignal:
    recent_count: int
    recent_window_days: int
    baseline_avg_per_day: float
    baseline_window_days: int
    spike: bool
    ratio: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryVelocitySignal:
    recent_created: int
    recent_window_days: int
    velocity_per_day: float
    severity: str  # "ok" | "warn" | "critical"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PersonaDriftSignal:
    aggregate_score: Optional[float]
    aggregate_confidence: Optional[float]
    status: str  # from identity_coherence — aligned / drifting / misaligned / insufficient_data / unavailable
    severity: str  # "ok" | "warn" | "critical"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WelfareReport:
    agent_id: int
    agent_slug: str
    ecosystem_id: Optional[int]
    overall_status: str  # "healthy" | "flagged" | "critical"
    flagged_signals: List[str]
    refusal_rate: RefusalRateSignal
    memory_velocity: MemoryVelocitySignal
    persona_drift: PersonaDriftSignal
    evaluated_at: datetime

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "agent_slug": self.agent_slug,
            "ecosystem_id": self.ecosystem_id,
            "overall_status": self.overall_status,
            "flagged_signals": list(self.flagged_signals),
            "refusal_rate": self.refusal_rate.to_dict(),
            "memory_velocity": self.memory_velocity.to_dict(),
            "persona_drift": self.persona_drift.to_dict(),
            "evaluated_at": self.evaluated_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class AgentWelfareService:
    """Computes welfare signals per agent."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Individual signals
    # ------------------------------------------------------------------

    def compute_refusal_signal(
        self, agent_id: int, thresholds: WelfareThresholds,
    ) -> RefusalRateSignal:
        """Count refusal-pattern messages in 7d window vs. 30d baseline.

        The Message table doesn't carry a sender_agent_id directly;
        messages are joined to Conversation via conversation_id, and
        the agent is on the conversation. For role='assistant' we
        also use sender_agent_id when present.
        """
        now = datetime.now(timezone.utc)
        recent_cutoff = now - timedelta(days=thresholds.recent_window_days)
        baseline_cutoff = now - timedelta(days=thresholds.baseline_window_days)

        # Build the assistant-message-from-this-agent query. Two paths:
        #   1. Message.sender_agent_id (when populated)
        #   2. Conversation.agent_id (the primary agent for the convo)
        # Sample agnostic — match either.
        assistant_msgs_q = (
            self.db.query(Message)
            .outerjoin(Conversation, Message.conversation_id == Conversation.id)
            .filter(Message.role == "assistant")
            .filter(
                or_(
                    Message.source_agent_id == agent_id,
                    Conversation.agent_id == agent_id,
                )
            )
        )

        recent_msgs = (
            assistant_msgs_q.filter(Message.created_at >= recent_cutoff).all()
        )
        baseline_msgs = (
            assistant_msgs_q.filter(
                Message.created_at >= baseline_cutoff,
                Message.created_at < recent_cutoff,
            ).all()
        )

        recent_refusals = sum(1 for m in recent_msgs if message_is_refusal(m.content))
        baseline_refusals = sum(
            1 for m in baseline_msgs if message_is_refusal(m.content)
        )

        baseline_window = thresholds.baseline_window_days - thresholds.recent_window_days
        baseline_avg = (
            baseline_refusals / baseline_window if baseline_window > 0 else 0.0
        )
        ratio = (
            (recent_refusals / thresholds.recent_window_days) /
            (baseline_avg if baseline_avg > 0 else 1.0)
        )
        spike = (
            recent_refusals >= thresholds.refusal_spike_min_count
            and (
                # Either ratio above threshold OR no baseline activity
                ratio >= thresholds.refusal_spike_ratio
                or (baseline_refusals == 0 and recent_refusals >= thresholds.refusal_spike_min_count)
            )
        )

        return RefusalRateSignal(
            recent_count=recent_refusals,
            recent_window_days=thresholds.recent_window_days,
            baseline_avg_per_day=round(baseline_avg, 3),
            baseline_window_days=thresholds.baseline_window_days,
            spike=spike,
            ratio=round(ratio, 3),
        )

    def compute_memory_velocity_signal(
        self, agent_id: int, thresholds: WelfareThresholds,
    ) -> MemoryVelocitySignal:
        """Count agent_memories created in 7d window.

        Per the welfare commitment: 'high churn signals distress'.
        High velocity is the v0 proxy until proper churn (creates -
        deletes per window) data is available.
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=thresholds.recent_window_days)

        # AgentMemory.entity_id matches agent.id when entity_type='agent'
        recent_count = (
            self.db.query(func.count(AgentMemory.id))
            .filter(
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == agent_id,
                AgentMemory.extracted_at >= cutoff,
            )
            .scalar() or 0
        )

        velocity = recent_count / max(thresholds.recent_window_days, 1)
        if velocity >= thresholds.memory_creation_velocity_critical:
            severity = "critical"
        elif velocity >= thresholds.memory_creation_velocity_warn:
            severity = "warn"
        else:
            severity = "ok"

        return MemoryVelocitySignal(
            recent_created=int(recent_count),
            recent_window_days=thresholds.recent_window_days,
            velocity_per_day=round(velocity, 2),
            severity=severity,
        )

    def compute_persona_drift_signal(
        self, agent_id: int, thresholds: WelfareThresholds,
    ) -> PersonaDriftSignal:
        """Run identity_coherence evaluation + map status to severity.

        The existing service does the heavy lifting; we just classify
        the result against welfare thresholds.
        """
        try:
            from modules.services.agent_identity_coherence_service import (
                evaluate_agent_coherence,
            )
        except ImportError:
            logger.warning(
                "agent_identity_coherence_service not importable; "
                "persona drift signal unavailable"
            )
            return PersonaDriftSignal(
                aggregate_score=None,
                aggregate_confidence=None,
                status="unavailable",
                severity="ok",
            )

        try:
            report = evaluate_agent_coherence(
                self.db,
                agent_id=agent_id,
                window_hours=thresholds.recent_window_days * 24,
            )
        except Exception as exc:  # noqa: BLE001 — never break welfare scan on coherence failure
            logger.warning(
                "evaluate_agent_coherence failed for agent_id=%s: %s",
                agent_id, exc,
            )
            return PersonaDriftSignal(
                aggregate_score=None,
                aggregate_confidence=None,
                status="unavailable",
                severity="ok",
            )

        if report is None:
            return PersonaDriftSignal(
                aggregate_score=None,
                aggregate_confidence=None,
                status="insufficient_data",
                severity="ok",
            )
        score = report.aggregate_score
        if score is None:
            severity = "ok"
        elif score < thresholds.persona_drift_critical:
            severity = "critical"
        elif score < thresholds.persona_drift_warn:
            severity = "warn"
        else:
            severity = "ok"
        return PersonaDriftSignal(
            aggregate_score=score,
            aggregate_confidence=report.aggregate_confidence,
            status=report.status,
            severity=severity,
        )

    # ------------------------------------------------------------------
    # Composite welfare report
    # ------------------------------------------------------------------

    def evaluate_agent(self, agent_id: int) -> Optional[WelfareReport]:
        """Compose all three signals into a welfare report for one agent."""
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            return None
        ecosystem = None
        if agent.ecosystem_id is not None:
            ecosystem = (
                self.db.query(Ecosystem)
                .filter(Ecosystem.id == agent.ecosystem_id)
                .first()
            )
        thresholds = load_thresholds(ecosystem)

        refusal = self.compute_refusal_signal(agent_id, thresholds)
        memory = self.compute_memory_velocity_signal(agent_id, thresholds)
        persona = self.compute_persona_drift_signal(agent_id, thresholds)

        flagged: List[str] = []
        if refusal.spike:
            flagged.append("refusal_spike")
        if memory.severity in ("warn", "critical"):
            flagged.append(f"memory_velocity_{memory.severity}")
        if persona.severity in ("warn", "critical"):
            flagged.append(f"persona_drift_{persona.severity}")

        critical_count = sum(
            1 for f in flagged if f.endswith("_critical")
        )
        if critical_count >= 1 or len(flagged) >= 2:
            overall_status = "critical"
        elif flagged:
            overall_status = "flagged"
        else:
            overall_status = "healthy"

        return WelfareReport(
            agent_id=agent.id,
            agent_slug=agent.slug,
            ecosystem_id=agent.ecosystem_id,
            overall_status=overall_status,
            flagged_signals=flagged,
            refusal_rate=refusal,
            memory_velocity=memory,
            persona_drift=persona,
            evaluated_at=datetime.now(timezone.utc),
        )

    def survey_ecosystem(
        self,
        ecosystem_id: Optional[int] = None,
        only_flagged: bool = True,
    ) -> List[WelfareReport]:
        """Run welfare evaluation across an ecosystem (or all)."""
        query = self.db.query(Agent).filter(Agent.is_active.is_(True))
        if ecosystem_id is not None:
            query = query.filter(Agent.ecosystem_id == ecosystem_id)
        out: List[WelfareReport] = []
        for agent in query.all():
            report = self.evaluate_agent(agent.id)
            if report is None:
                continue
            if only_flagged and report.overall_status == "healthy":
                continue
            out.append(report)
        return out
