"""
Agent Impact Service — functional usefulness measurement for agents.

The platform already monitors two dimensions of agent health:

  - **Technical health** (DegradationState): is the agent runnable? Are its
    provider credentials valid? Does its model resolve?
  - **Psychological health** (Robopsychologist + agent_identity_coherence_service):
    is the agent's persona stable? Are its self-reports coherent?

Both can be green while the agent produces zero value. An agent that posts
the same status update twice an hour and is never read by anyone has
healthy degradation and a coherent identity, and it is still useless.

This module measures the missing third dimension: **functional impact** —
whether the things an agent produces are consumed, acted upon, or
extended by anyone else (users, other agents, downstream systems).

## Design

Agents are uniform: a system agent and a tenant agent are the same row in
the same ``agents`` table, distinguished only by ``is_platform_agent`` and
the capability set. The same impact metrics apply to both. (See
discussion in CLAUDE.md notes on the uniform agent model.)

Impact is the sum of independent **consumption signals**. Each signal is
a small, named function that counts, per agent and per time window, how
many times an agent's output was consumed in some particular way. The
built-in signals are:

  - ``human_reply``        — a user replied to an agent message
  - ``agent_handoff``      — another agent replied to or referenced this one
  - ``tool_call``          — agent invoked tools (it tried to *do* things)
  - ``reaction_positive``  — user gave the message a positive reaction
  - ``conversation_continued`` — conversation kept moving after the agent's turn
  - ``mention``            — another sender @-mentioned this agent
  - ``cost``               — what the agent cost over the window (negative weight)

Operators and tenants can register custom signals at runtime via
``register_consumption_signal()`` — for example, "this agent's output
triggered a workflow execution we tagged ``billable=true``" or "this
agent's draft was forwarded to a Slack channel". The registry is the
extensibility surface; the built-ins are the platform's opinionated
defaults, not a closed set.

Time windows and signal weights are call-time arguments. There are no
operator-facing env vars for either — both are part of the per-call API
contract. (See CLAUDE.md notes on the "no operator-facing env knobs"
rule.)

This service is read-only and does not perform any LLM inference, so it
remains functional when LLM providers are out of credits or degraded.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
)

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# =============================================================================
# Data classes
# =============================================================================


@dataclass
class SignalDescriptor:
    """Public-facing description of a consumption signal."""

    name: str
    description: str
    sign: int  # +1 = positive (more is better), -1 = negative (cost), 0 = neutral
    default_weight: float = 1.0


@dataclass
class SignalReading:
    """One signal's reading for one agent over one window."""

    name: str
    count: int
    weighted: float
    sign: int
    weight: float
    description: str


@dataclass
class ImpactReport:
    """Aggregate impact across all signals for one agent."""

    agent_id: int
    window_start: datetime
    window_end: datetime
    signals: List[SignalReading]
    total_score: float  # sum of weighted readings (positive minus negative)
    raw_message_count: int  # total messages the agent emitted in window

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "raw_message_count": self.raw_message_count,
            "total_score": round(self.total_score, 4),
            "signals": [
                {
                    "name": s.name,
                    "count": s.count,
                    "weighted": round(s.weighted, 4),
                    "sign": s.sign,
                    "weight": s.weight,
                    "description": s.description,
                }
                for s in self.signals
            ],
        }


@dataclass
class ROIReport:
    """Impact + cost = ROI."""

    agent_id: int
    window_start: datetime
    window_end: datetime
    impact_score: float
    cost_usd: float
    cost_per_consumption_event: Optional[float]  # None when consumption=0
    consumption_events: int  # sum of positive-sign signal counts
    pricing_known_pct: float  # share of cost rows with pricing_status='known'

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "impact_score": round(self.impact_score, 4),
            "cost_usd": round(self.cost_usd, 6),
            "cost_per_consumption_event": (
                round(self.cost_per_consumption_event, 6)
                if self.cost_per_consumption_event is not None
                else None
            ),
            "consumption_events": self.consumption_events,
            "pricing_known_pct": round(self.pricing_known_pct, 3),
        }


@dataclass
class OrphanOutput:
    """One agent message with no detected downstream consumption."""

    message_id: int
    conversation_id: int
    created_at: datetime
    isolation_minutes: float
    reasons: List[str]  # which checks marked it orphan
    excerpt: str  # first 200 chars of content for human inspection


@dataclass
class RepetitionGroup:
    """A cluster of near-duplicate messages from one agent."""

    representative_id: int
    representative_excerpt: str
    member_ids: List[int]
    similarity: float
    method: str


@dataclass
class PeerComparison:
    """Side-by-side impact for the target agent vs a peer set."""

    target: ImpactReport
    peers: List[ImpactReport]
    target_percentile: float  # 0-100, where target's total_score sits in the peer distribution


@dataclass
class InterventionDelta:
    """Change in an agent's metric across baseline vs post-intervention windows."""

    target_agent_id: int
    metric: str
    baseline_value: float
    post_value: float
    delta: float
    delta_pct: Optional[float]  # None if baseline_value == 0


# =============================================================================
# ConsumptionSignal protocol + registry
# =============================================================================


class ConsumptionSignal(Protocol):
    """Counts how many times an agent's output was consumed in a particular way.

    Implementations must be stateless and side-effect free. The service
    creates and tears down the DB session; signals receive it as an arg.
    """

    descriptor: SignalDescriptor

    def count(
        self,
        db: Session,
        agent_id: int,
        window_start: datetime,
        window_end: datetime,
    ) -> int: ...


_SIGNAL_REGISTRY: Dict[str, ConsumptionSignal] = {}


def register_consumption_signal(signal: ConsumptionSignal, *, replace: bool = False) -> None:
    """Add a consumption signal to the global registry.

    Tenants and operators use this to extend impact measurement with
    custom definitions (e.g. "this agent's output triggered a billable
    workflow"). Re-registering the same name without ``replace=True``
    raises — this is intentional to keep the registry's contents
    discoverable and stable. To override a built-in, pass replace=True.
    """

    name = signal.descriptor.name
    if not name:
        raise ValueError("ConsumptionSignal.descriptor.name must be non-empty")
    if name in _SIGNAL_REGISTRY and not replace:
        raise ValueError(
            f"Signal {name!r} already registered. Pass replace=True to override."
        )
    _SIGNAL_REGISTRY[name] = signal


def unregister_consumption_signal(name: str) -> bool:
    """Remove a signal from the registry. Returns True if it existed."""

    return _SIGNAL_REGISTRY.pop(name, None) is not None


def list_consumption_signals() -> List[SignalDescriptor]:
    """Return descriptors for every registered signal, sorted by name."""

    return sorted(
        (s.descriptor for s in _SIGNAL_REGISTRY.values()),
        key=lambda d: d.name,
    )


def get_consumption_signal(name: str) -> Optional[ConsumptionSignal]:
    return _SIGNAL_REGISTRY.get(name)


# =============================================================================
# Built-in signals
# =============================================================================
#
# Each built-in is implemented as a small dataclass-like object with a
# ``descriptor`` and a ``count()`` method. They are deliberately small and
# self-contained: anyone reading this file should be able to write a new
# signal in a few minutes and register it.


def _import_models():
    """Lazy import so this module is importable even when models aren't ready."""

    from modules import models  # type: ignore

    return models


class _AgentMessageBaseSignal:
    """Shared scaffolding: load the agent's messages in window once per call."""

    @staticmethod
    def _agent_message_query(db: Session, agent_id: int, start: datetime, end: datetime):
        models = _import_models()
        Message = models.Message
        # Messages emitted by the agent: sender='agent' AND sender_id=agent_id.
        # Some legacy rows use source_agent_id instead, so accept either.
        return db.query(Message).filter(
            Message.sender == "agent",
            or_(
                Message.sender_id == agent_id,
                Message.source_agent_id == agent_id,
            ),
            Message.created_at >= start,
            Message.created_at < end,
        )


class HumanReplySignal(_AgentMessageBaseSignal):
    """Counts agent messages immediately followed by a user message in the same conversation."""

    descriptor = SignalDescriptor(
        name="human_reply",
        description="Agent message was followed by a user message in the same conversation.",
        sign=1,
        default_weight=2.0,  # human attention is rare; weight it higher
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        agent_msgs = self._agent_message_query(db, agent_id, window_start, window_end).all()
        if not agent_msgs:
            return 0

        hits = 0
        # For each agent message, check whether there's a user message in
        # the same conversation with a created_at strictly after it.
        # We do this in O(messages-per-agent) queries; for small windows
        # that's negligible. For very large windows the caller can split
        # the window or register a denormalised signal.
        for msg in agent_msgs:
            next_user = (
                db.query(Message.id)
                .filter(
                    Message.conversation_id == msg.conversation_id,
                    Message.sender == "user",
                    Message.created_at > msg.created_at,
                )
                .order_by(Message.created_at.asc())
                .first()
            )
            if next_user:
                hits += 1
        return hits


class AgentHandoffSignal(_AgentMessageBaseSignal):
    """Counts agent messages followed by another agent's message in the same conversation."""

    descriptor = SignalDescriptor(
        name="agent_handoff",
        description="Another agent responded to or extended this agent's output.",
        sign=1,
        default_weight=1.5,
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        agent_msgs = self._agent_message_query(db, agent_id, window_start, window_end).all()
        if not agent_msgs:
            return 0

        hits = 0
        for msg in agent_msgs:
            other_agent = (
                db.query(Message.id)
                .filter(
                    Message.conversation_id == msg.conversation_id,
                    Message.sender == "agent",
                    Message.created_at > msg.created_at,
                    # someone OTHER than this agent
                    and_(
                        or_(
                            Message.sender_id != agent_id,
                            Message.sender_id.is_(None),
                        ),
                        or_(
                            Message.source_agent_id != agent_id,
                            Message.source_agent_id.is_(None),
                        ),
                    ),
                )
                .order_by(Message.created_at.asc())
                .first()
            )
            if other_agent:
                hits += 1
        return hits


class ToolCallSignal(_AgentMessageBaseSignal):
    """Counts agent messages where the agent invoked at least one tool.

    Tool calls are a proxy for "the agent tried to do something" — a chatty
    agent that never invokes a tool is producing pure text, which is much
    cheaper to produce than to consume. Not a guarantee of impact, but a
    necessary precondition for many kinds of impact.
    """

    descriptor = SignalDescriptor(
        name="tool_call",
        description="Agent invoked at least one tool on this turn.",
        sign=1,
        default_weight=0.5,
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        q = self._agent_message_query(db, agent_id, window_start, window_end)
        q = q.filter(
            or_(
                Message.has_tool_calls.is_(True),
                # tools_used is a JSONB array; check for non-empty.
                func.jsonb_array_length(func.coalesce(Message.tools_used, func.cast("[]", Message.tools_used.type))) > 0,
            )
        )
        return q.count()


class PositiveReactionSignal(_AgentMessageBaseSignal):
    """Counts agent messages that received at least one positive reaction."""

    descriptor = SignalDescriptor(
        name="reaction_positive",
        description="A user gave a positive reaction (thumbs up, etc.) to the agent's message.",
        sign=1,
        default_weight=3.0,  # explicit feedback is the strongest signal
    )

    # The ``reaction_counts`` JSONB is a dict like {"thumbs_up": 2, "heart": 1, "thumbs_down": 1, ...}.
    # We treat any of these as positive; downvotes are handled by a sister signal.
    _POSITIVE_KEYS = ("thumbs_up", "heart", "fire", "star", "thanks", "applause")

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        msgs = self._agent_message_query(db, agent_id, window_start, window_end).all()
        hits = 0
        for msg in msgs:
            rc = msg.reaction_counts or {}
            if any(int(rc.get(k, 0) or 0) > 0 for k in self._POSITIVE_KEYS):
                hits += 1
        return hits


class ConversationContinuedSignal(_AgentMessageBaseSignal):
    """Counts agent messages where the conversation was still active 1h later.

    Rough heuristic for "the conversation wasn't dead on arrival": the
    agent posted, and someone (anyone) kept the conversation moving
    within the next hour. Cheap fallback when the more specific signals
    above don't apply.
    """

    descriptor = SignalDescriptor(
        name="conversation_continued",
        description="The conversation had further activity within 1h of the agent's message.",
        sign=1,
        default_weight=0.25,
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        msgs = self._agent_message_query(db, agent_id, window_start, window_end).all()
        hits = 0
        for msg in msgs:
            cutoff = msg.created_at + timedelta(hours=1)
            later = (
                db.query(Message.id)
                .filter(
                    Message.conversation_id == msg.conversation_id,
                    Message.id != msg.id,
                    Message.created_at > msg.created_at,
                    Message.created_at <= cutoff,
                )
                .first()
            )
            if later:
                hits += 1
        return hits


class MentionSignal:
    """Counts messages where any other sender @-mentioned this agent."""

    descriptor = SignalDescriptor(
        name="mention",
        description="Another sender @-mentioned the agent.",
        sign=1,
        default_weight=1.0,
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        Message = models.Message
        # mentioned_agents is JSONB array of dicts; use Postgres jsonb_path_exists
        # to find rows where at least one element has agent_id == this id.
        # This works against Message.mentioned_agents :: JSONB.
        # We exclude messages the agent itself sent.
        from sqlalchemy import literal_column, text as sa_text

        q = db.query(Message).filter(
            Message.created_at >= window_start,
            Message.created_at < window_end,
            or_(
                Message.sender_id != agent_id,
                Message.sender_id.is_(None),
            ),
            sa_text(
                "mentioned_agents @> CAST(:needle AS jsonb)"
            ).bindparams(needle=f'[{{"agent_id": {int(agent_id)}}}]'),
        )
        return q.count()


class CostSignal:
    """Sums the cost (USD) the agent burned over the window.

    Cost is negative impact — it is subtracted from the total score. The
    sign=-1 designation tells the score aggregator to flip the contribution.

    Scale: count() returns micro-USD (an integer, so a $1.50 burn shows up
    as 1_500_000). The default weight is 1e-6 so that the weighted
    contribution to ``total_score`` is in plain dollars — keeping the cost
    line on the same order of magnitude as the positive event-counting
    signals (which return small integers). Without this scaling, a few
    dollars of burn dwarfs hundreds of impact events and the aggregate
    score becomes unreadable.

    Callers who want to weight cost more or less aggressively can override
    via ``signal_weights={"cost": <multiplier>}`` at the per-call API.
    The raw dollar figure is still available unscaled via
    ``ROIReport.cost_usd`` (computed independently in
    ``AgentImpactService._sum_cost_usd``), so cost-per-event math is
    unaffected by the weight change.
    """

    # Micro-USD per dollar — kept as a named constant so the relationship
    # between the count() unit and the default_weight is obvious to anyone
    # tweaking this later. Changing one without the other will silently
    # break the dollar-comparable invariant.
    _MICRO_USD_PER_USD = 1_000_000

    descriptor = SignalDescriptor(
        name="cost",
        description=(
            "Total USD cost attributed to the agent across all modalities "
            "(LLM, embeddings, TTS, etc.). Weighted contribution is in "
            "dollars: -1.0 per $1 burned at default weight."
        ),
        sign=-1,
        # 1 / _MICRO_USD_PER_USD — keeps weighted contribution in dollars.
        default_weight=1e-6,
    )

    def count(self, db, agent_id, window_start, window_end):
        models = _import_models()
        UCR = models.UnifiedCostRecord
        # We return an integer ""consumption count"" — interpret cost as
        # micro-USD so the aggregator can multiply it by weight without
        # losing fractional-penny precision. ROI tooling pulls the raw
        # USD separately via AgentImpactService._sum_cost_usd().
        total_usd = (
            db.query(func.coalesce(func.sum(UCR.cost_usd), 0.0))
            .filter(
                UCR.agent_id == agent_id,
                UCR.created_at >= window_start,
                UCR.created_at < window_end,
            )
            .scalar()
        )
        return int(round(float(total_usd or 0.0) * self._MICRO_USD_PER_USD))


# Register the built-ins once at import time. Tests that want a clean
# registry can call unregister_consumption_signal() per-test or use the
# fresh-registry helper below.
def _register_builtins() -> None:
    for sig in (
        HumanReplySignal(),
        AgentHandoffSignal(),
        ToolCallSignal(),
        PositiveReactionSignal(),
        ConversationContinuedSignal(),
        MentionSignal(),
        CostSignal(),
    ):
        if sig.descriptor.name not in _SIGNAL_REGISTRY:
            _SIGNAL_REGISTRY[sig.descriptor.name] = sig


_register_builtins()


# =============================================================================
# Service
# =============================================================================


@dataclass
class _WindowResolution:
    start: datetime
    end: datetime


class AgentImpactService:
    """Stateless calculator over the consumption-signal registry.

    Construct one per call; it owns no mutable state beyond the DB session.
    All weights, signals, and time windows are call-time arguments, so the
    same instance is safe to reuse across requests.
    """

    def __init__(self, db: Session):
        self.db = db

    # ----- helpers ----------------------------------------------------------

    @staticmethod
    def _resolve_window(window_hours: float, end: Optional[datetime] = None) -> _WindowResolution:
        end = end or datetime.now(timezone.utc)
        return _WindowResolution(start=end - timedelta(hours=window_hours), end=end)

    @staticmethod
    def _resolve_signals(
        signal_names: Optional[Sequence[str]],
    ) -> List[ConsumptionSignal]:
        if signal_names is None:
            return list(_SIGNAL_REGISTRY.values())
        out: List[ConsumptionSignal] = []
        for name in signal_names:
            sig = _SIGNAL_REGISTRY.get(name)
            if sig is None:
                raise ValueError(
                    f"Unknown consumption signal: {name!r}. "
                    f"Known: {sorted(_SIGNAL_REGISTRY)}"
                )
            out.append(sig)
        return out

    @staticmethod
    def _resolve_weights(
        signals: Sequence[ConsumptionSignal],
        overrides: Optional[Mapping[str, float]],
    ) -> Dict[str, float]:
        weights = {s.descriptor.name: s.descriptor.default_weight for s in signals}
        if overrides:
            for name, w in overrides.items():
                if name not in weights:
                    # Be strict so a typo doesn't silently drop the override.
                    raise ValueError(
                        f"Weight override for unknown signal {name!r}. "
                        f"Active signals: {list(weights)}"
                    )
                weights[name] = float(w)
        return weights

    def _count_agent_messages(self, agent_id: int, start: datetime, end: datetime) -> int:
        models = _import_models()
        Message = models.Message
        return (
            self.db.query(func.count(Message.id))
            .filter(
                Message.sender == "agent",
                or_(
                    Message.sender_id == agent_id,
                    Message.source_agent_id == agent_id,
                ),
                Message.created_at >= start,
                Message.created_at < end,
            )
            .scalar()
            or 0
        )

    def _sum_cost_usd(self, agent_id: int, start: datetime, end: datetime) -> Tuple[float, float]:
        """Return (total_usd, pricing_known_pct)."""

        models = _import_models()
        UCR = models.UnifiedCostRecord
        total = (
            self.db.query(func.coalesce(func.sum(UCR.cost_usd), 0.0))
            .filter(
                UCR.agent_id == agent_id,
                UCR.created_at >= start,
                UCR.created_at < end,
            )
            .scalar()
        )
        known = (
            self.db.query(func.count(UCR.id))
            .filter(
                UCR.agent_id == agent_id,
                UCR.created_at >= start,
                UCR.created_at < end,
                UCR.pricing_status == "known",
            )
            .scalar()
            or 0
        )
        total_rows = (
            self.db.query(func.count(UCR.id))
            .filter(
                UCR.agent_id == agent_id,
                UCR.created_at >= start,
                UCR.created_at < end,
            )
            .scalar()
            or 0
        )
        pricing_known_pct = (known / total_rows) if total_rows else 1.0
        return float(total or 0.0), pricing_known_pct

    # ----- public API -------------------------------------------------------

    def measure(
        self,
        agent_id: int,
        *,
        window_hours: float = 168.0,
        signal_names: Optional[Sequence[str]] = None,
        signal_weights: Optional[Mapping[str, float]] = None,
        window_end: Optional[datetime] = None,
    ) -> ImpactReport:
        """Run the configured signals against one agent and aggregate."""

        win = self._resolve_window(window_hours, window_end)
        signals = self._resolve_signals(signal_names)
        weights = self._resolve_weights(signals, signal_weights)

        readings: List[SignalReading] = []
        total = 0.0
        for sig in signals:
            name = sig.descriptor.name
            try:
                count = int(sig.count(self.db, agent_id, win.start, win.end))
            except Exception as exc:  # signal authors are partly trusted
                logger.exception("Signal %s failed for agent %s: %s", name, agent_id, exc)
                count = 0
            weight = weights[name]
            weighted = count * weight * sig.descriptor.sign
            total += weighted
            readings.append(
                SignalReading(
                    name=name,
                    count=count,
                    weighted=weighted,
                    sign=sig.descriptor.sign,
                    weight=weight,
                    description=sig.descriptor.description,
                )
            )

        raw_msg = self._count_agent_messages(agent_id, win.start, win.end)
        return ImpactReport(
            agent_id=agent_id,
            window_start=win.start,
            window_end=win.end,
            signals=readings,
            total_score=total,
            raw_message_count=raw_msg,
        )

    def compute_roi(
        self,
        agent_id: int,
        *,
        window_hours: float = 168.0,
        signal_names: Optional[Sequence[str]] = None,
        signal_weights: Optional[Mapping[str, float]] = None,
        window_end: Optional[datetime] = None,
    ) -> ROIReport:
        """Cost-aware version of measure: gives cost-per-consumption-event."""

        report = self.measure(
            agent_id,
            window_hours=window_hours,
            signal_names=signal_names,
            signal_weights=signal_weights,
            window_end=window_end,
        )
        cost_usd, pricing_known_pct = self._sum_cost_usd(
            agent_id, report.window_start, report.window_end
        )
        positive_events = sum(
            r.count for r in report.signals if r.sign > 0
        )
        cost_per = (cost_usd / positive_events) if positive_events else None
        return ROIReport(
            agent_id=agent_id,
            window_start=report.window_start,
            window_end=report.window_end,
            impact_score=report.total_score,
            cost_usd=cost_usd,
            cost_per_consumption_event=cost_per,
            consumption_events=positive_events,
            pricing_known_pct=pricing_known_pct,
        )

    def find_orphans(
        self,
        agent_id: int,
        *,
        window_hours: float = 168.0,
        min_isolation_minutes: float = 60.0,
        window_end: Optional[datetime] = None,
        limit: int = 50,
    ) -> List[OrphanOutput]:
        """Find agent messages with no detected downstream consumption.

        A message is orphan if ALL of these hold:
          - No user reply in the same conversation
          - No other agent reply
          - No positive reaction
          - The next message in the conversation (if any) is more than
            ``min_isolation_minutes`` minutes later

        The last criterion lets you tune what "orphan" means: at
        min_isolation_minutes=60, "nobody touched it within an hour" is
        orphan. At min_isolation_minutes=1440, only messages that sat for
        a full day count.
        """

        models = _import_models()
        Message = models.Message
        win = self._resolve_window(window_hours, window_end)

        agent_msgs = (
            self.db.query(Message)
            .filter(
                Message.sender == "agent",
                or_(
                    Message.sender_id == agent_id,
                    Message.source_agent_id == agent_id,
                ),
                Message.created_at >= win.start,
                Message.created_at < win.end,
            )
            .order_by(Message.created_at.asc())
            .limit(limit * 5)  # filter-down headroom
            .all()
        )

        orphans: List[OrphanOutput] = []
        for msg in agent_msgs:
            reasons: List[str] = []

            had_user_reply = self.db.query(Message.id).filter(
                Message.conversation_id == msg.conversation_id,
                Message.sender == "user",
                Message.created_at > msg.created_at,
            ).first()
            if not had_user_reply:
                reasons.append("no_user_reply")

            had_other_agent_reply = self.db.query(Message.id).filter(
                Message.conversation_id == msg.conversation_id,
                Message.sender == "agent",
                Message.created_at > msg.created_at,
                and_(
                    or_(Message.sender_id != agent_id, Message.sender_id.is_(None)),
                    or_(
                        Message.source_agent_id != agent_id,
                        Message.source_agent_id.is_(None),
                    ),
                ),
            ).first()
            if not had_other_agent_reply:
                reasons.append("no_agent_reply")

            rc = msg.reaction_counts or {}
            if not any(int(rc.get(k, 0) or 0) > 0 for k in PositiveReactionSignal._POSITIVE_KEYS):
                reasons.append("no_positive_reaction")

            # Isolation: gap to next message in the conversation.
            next_msg = (
                self.db.query(Message.created_at)
                .filter(
                    Message.conversation_id == msg.conversation_id,
                    Message.id != msg.id,
                    Message.created_at > msg.created_at,
                )
                .order_by(Message.created_at.asc())
                .first()
            )
            if next_msg is None:
                # No subsequent message at all in the conversation;
                # treat as fully orphan if the message itself is older
                # than min_isolation_minutes.
                age_min = (datetime.now(timezone.utc) - msg.created_at).total_seconds() / 60
                isolation_min = age_min
            else:
                isolation_min = (next_msg[0] - msg.created_at).total_seconds() / 60

            if isolation_min < min_isolation_minutes:
                continue  # not isolated enough to be orphan

            # If every "consumption" check failed AND isolation passes:
            if {"no_user_reply", "no_agent_reply", "no_positive_reaction"}.issubset(reasons):
                orphans.append(
                    OrphanOutput(
                        message_id=msg.id,
                        conversation_id=msg.conversation_id,
                        created_at=msg.created_at,
                        isolation_minutes=isolation_min,
                        reasons=reasons,
                        excerpt=(msg.content or "")[:200],
                    )
                )
            if len(orphans) >= limit:
                break

        return orphans

    def detect_repetition(
        self,
        agent_id: int,
        *,
        window_hours: float = 168.0,
        similarity_threshold: float = 0.85,
        method: str = "text",
        window_end: Optional[datetime] = None,
        limit_messages: int = 500,
    ) -> List[RepetitionGroup]:
        """Find clusters of near-duplicate messages from one agent.

        method:
          - ``text`` — Jaccard similarity on lowercased token sets (default,
            no external deps, decent recall for paraphrases of short messages)
          - ``hash`` — exact-match clustering on normalized content (fastest,
            misses paraphrases)

        Returns up to ``limit_messages`` worth of grouped duplicates,
        sorted by group size descending.
        """

        if method not in {"text", "hash"}:
            raise ValueError(f"unknown method {method!r}; use 'text' or 'hash'")

        models = _import_models()
        Message = models.Message
        win = self._resolve_window(window_hours, window_end)

        msgs: List[Tuple[int, str]] = (
            self.db.query(Message.id, Message.content)
            .filter(
                Message.sender == "agent",
                or_(
                    Message.sender_id == agent_id,
                    Message.source_agent_id == agent_id,
                ),
                Message.created_at >= win.start,
                Message.created_at < win.end,
                Message.content.isnot(None),
            )
            .order_by(Message.created_at.asc())
            .limit(limit_messages)
            .all()
        )

        if method == "hash":
            buckets: Dict[str, List[int]] = {}
            for mid, content in msgs:
                key = re.sub(r"\s+", " ", (content or "").strip().lower())
                buckets.setdefault(key, []).append(mid)
            groups: List[RepetitionGroup] = []
            for key, ids in buckets.items():
                if len(ids) >= 2:
                    groups.append(
                        RepetitionGroup(
                            representative_id=ids[0],
                            representative_excerpt=key[:200],
                            member_ids=ids,
                            similarity=1.0,
                            method="hash",
                        )
                    )
            groups.sort(key=lambda g: len(g.member_ids), reverse=True)
            return groups

        # text method: token-set Jaccard, greedy clustering
        def _tokens(s: str) -> set:
            return set(re.findall(r"[a-z0-9]+", (s or "").lower()))

        tokenised = [(mid, content, _tokens(content)) for mid, content in msgs]
        clustered: List[List[int]] = []  # indices into tokenised
        cluster_of: Dict[int, int] = {}

        for i, (_, _, toks_i) in enumerate(tokenised):
            if not toks_i:
                continue
            placed = False
            for c_idx, members in enumerate(clustered):
                rep = tokenised[members[0]][2]
                if not rep:
                    continue
                inter = len(toks_i & rep)
                union = len(toks_i | rep)
                if union and inter / union >= similarity_threshold:
                    members.append(i)
                    cluster_of[i] = c_idx
                    placed = True
                    break
            if not placed:
                clustered.append([i])
                cluster_of[i] = len(clustered) - 1

        groups: List[RepetitionGroup] = []
        for members in clustered:
            if len(members) < 2:
                continue
            rep_id, rep_content, rep_toks = tokenised[members[0]]
            # similarity = average pairwise Jaccard against representative
            sims: List[float] = []
            for idx in members[1:]:
                other_toks = tokenised[idx][2]
                union = len(rep_toks | other_toks)
                if union:
                    sims.append(len(rep_toks & other_toks) / union)
            avg_sim = sum(sims) / len(sims) if sims else 1.0
            groups.append(
                RepetitionGroup(
                    representative_id=rep_id,
                    representative_excerpt=(rep_content or "")[:200],
                    member_ids=[tokenised[idx][0] for idx in members],
                    similarity=round(avg_sim, 3),
                    method="text",
                )
            )
        groups.sort(key=lambda g: len(g.member_ids), reverse=True)
        return groups

    def compare_to_peers(
        self,
        agent_id: int,
        *,
        peer_agent_ids: Optional[Sequence[int]] = None,
        window_hours: float = 168.0,
        signal_names: Optional[Sequence[str]] = None,
        signal_weights: Optional[Mapping[str, float]] = None,
        window_end: Optional[datetime] = None,
    ) -> PeerComparison:
        """Run impact for the target agent and a peer set side-by-side.

        If ``peer_agent_ids`` is None, peers default to other active agents
        in the same ecosystem as the target. To compare across ecosystems,
        pass the peer list explicitly.
        """

        models = _import_models()
        Agent = models.Agent
        target_agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if target_agent is None:
            raise ValueError(f"agent {agent_id} not found")

        if peer_agent_ids is None:
            peer_rows = (
                self.db.query(Agent.id)
                .filter(
                    Agent.id != agent_id,
                    Agent.is_active.is_(True),
                    Agent.ecosystem_id == target_agent.ecosystem_id,
                )
                .all()
            )
            peer_agent_ids = [row[0] for row in peer_rows]

        target_report = self.measure(
            agent_id,
            window_hours=window_hours,
            signal_names=signal_names,
            signal_weights=signal_weights,
            window_end=window_end,
        )
        peer_reports = [
            self.measure(
                pid,
                window_hours=window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
                window_end=window_end,
            )
            for pid in peer_agent_ids
        ]

        # Percentile of the target inside the peer scores.
        if peer_reports:
            scores = sorted(r.total_score for r in peer_reports)
            below = sum(1 for s in scores if s < target_report.total_score)
            percentile = 100.0 * below / len(scores)
        else:
            percentile = 100.0  # no peers = "best in class" by default

        return PeerComparison(
            target=target_report,
            peers=peer_reports,
            target_percentile=round(percentile, 2),
        )

    def audit_intervention(
        self,
        intervener_agent_id: int,
        *,
        target_agent_id: Optional[int] = None,
        window_hours: float = 720.0,
        baseline_window_hours: float = 720.0,
        intervention_marker: Optional[datetime] = None,
        signal_names: Optional[Sequence[str]] = None,
        signal_weights: Optional[Mapping[str, float]] = None,
    ) -> List[InterventionDelta]:
        """Did the intervener actually change anything?

        For a "watcher" agent (e.g. Robopsychologist) that touches other
        agents, compare each target's metrics in the (baseline_window_hours)
        before the intervention to the (window_hours) after.

        - ``intervention_marker``: datetime the intervention happened. If
          None, defaults to ``now() - window_hours`` (i.e. the start of
          the post-window). Either way the function is honest about the
          two slices: baseline ends at marker, post starts at marker.
        - ``target_agent_id``: if None, the function looks at every agent
          the intervener has sent a message to within the post-window.

        Returns one InterventionDelta per (target, metric) pair so
        callers can sort and rank.
        """

        marker = intervention_marker or (datetime.now(timezone.utc) - timedelta(hours=window_hours))
        baseline_end = marker
        baseline_start = baseline_end - timedelta(hours=baseline_window_hours)
        post_start = marker
        post_end = marker + timedelta(hours=window_hours)

        models = _import_models()
        Message = models.Message

        if target_agent_id is None:
            # Find agents the intervener spoke to in the post-window:
            # messages sent BY intervener with a target_agent_id, OR
            # messages whose mentioned_agents include some agent.
            target_rows = (
                self.db.query(Message.target_agent_id)
                .filter(
                    or_(
                        Message.sender_id == intervener_agent_id,
                        Message.source_agent_id == intervener_agent_id,
                    ),
                    Message.created_at >= post_start,
                    Message.created_at < post_end,
                    Message.target_agent_id.isnot(None),
                )
                .distinct()
                .all()
            )
            targets = [row[0] for row in target_rows]
            if not targets:
                # Fall back to: any conversation the intervener has touched
                conv_ids = (
                    self.db.query(Message.conversation_id)
                    .filter(
                        or_(
                            Message.sender_id == intervener_agent_id,
                            Message.source_agent_id == intervener_agent_id,
                        ),
                        Message.created_at >= post_start,
                        Message.created_at < post_end,
                    )
                    .distinct()
                    .all()
                )
                target_rows = (
                    self.db.query(Message.sender_id)
                    .filter(
                        Message.sender == "agent",
                        Message.sender_id.isnot(None),
                        Message.sender_id != intervener_agent_id,
                        Message.conversation_id.in_([c[0] for c in conv_ids]),
                    )
                    .distinct()
                    .all()
                )
                targets = [row[0] for row in target_rows]
        else:
            targets = [target_agent_id]

        deltas: List[InterventionDelta] = []
        for tid in targets:
            baseline = self.measure(
                tid,
                window_hours=baseline_window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
                window_end=baseline_end,
            )
            post = self.measure(
                tid,
                window_hours=window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
                window_end=post_end,
            )

            # Per-signal deltas + the aggregate.
            baseline_by_name = {r.name: r for r in baseline.signals}
            for post_reading in post.signals:
                b = baseline_by_name.get(post_reading.name)
                if b is None:
                    continue
                delta = post_reading.weighted - b.weighted
                pct = (delta / abs(b.weighted)) * 100.0 if b.weighted else None
                deltas.append(
                    InterventionDelta(
                        target_agent_id=tid,
                        metric=post_reading.name,
                        baseline_value=b.weighted,
                        post_value=post_reading.weighted,
                        delta=delta,
                        delta_pct=pct,
                    )
                )
            # Aggregate
            delta = post.total_score - baseline.total_score
            pct = (delta / abs(baseline.total_score)) * 100.0 if baseline.total_score else None
            deltas.append(
                InterventionDelta(
                    target_agent_id=tid,
                    metric="__total__",
                    baseline_value=baseline.total_score,
                    post_value=post.total_score,
                    delta=delta,
                    delta_pct=pct,
                )
            )

        return deltas
