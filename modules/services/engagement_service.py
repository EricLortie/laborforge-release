"""Engagement — the patient, human-paced effort track (P1 spine).

An **Engagement** is a durable unit of agent intent that waits on a human *at the
human's pace*. It is the low-intensity counterpart to a Task: the agent opens
one, parks it, goes off and does other things, and the engagement is resumed
when the human answers — without nagging, without auto-denying, and without
losing the draft.

P1 (this slice) stores engagement state in ``Campaign.settings["engagement"]``
(JSONB — **no migration**) so it reuses Campaign's durable lifecycle, lead-agent
ownership, and check-in cadence. The in-app ask + idempotent resume reuse the
shipped ``request_approval`` Notification + ``/conversations/{slug}/resume``
transport (the 5-minute auto-deny is only the *separate* ToolApprovalRequest
path, which engagements do not use).

This module is two things:
  * the **behavioural core** — the engagement state schema, business-day deadline
    math, and the nudge/escalation decision (the heart of "patience"); pure and
    fully unit-tested.
  * a thin **EngagementService** — opens / lists / resolves Campaign-backed
    engagements through the campaign provider, using that core.

The in-app transport wiring, the agent-facing MCP tools, and the beat-driven
nudge sweep build on this in later slices. See
``docs/architecture/HUMAN_PACED_ENGAGEMENT_KEYSTONE.md``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

ENGAGEMENT_SETTINGS_KEY = "engagement"
ENGAGEMENT_STATE_VERSION = 1


class EngagementStatus:
    """Lifecycle of a single engagement."""

    AWAITING = "awaiting"   # parked, waiting on the human
    RESUMED = "resumed"     # the human answered; the agent is acting on it
    CLOSED = "closed"       # done, answered-and-finished, or withdrawn

    OPEN = (AWAITING, RESUMED)


# --------------------------------------------------------------------------- #
# Behavioural core (pure — no DB, no migration, fully unit-tested)
# --------------------------------------------------------------------------- #

def _parse_iso(ts: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp (accepting a trailing 'Z'); None if absent or
    unparseable. Naive timestamps are treated as UTC."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def add_business_days(start: datetime, n: int) -> datetime:
    """Return ``start`` advanced by ``n`` business days (Mon-Fri; weekends
    skipped). Holidays are out of scope for P1 — see the keystone's open
    decision on the business-day calendar source. ``n <= 0`` returns ``start``.
    """
    if n <= 0:
        return start
    cur = start
    added = 0
    while added < n:
        cur = cur + timedelta(days=1)
        if cur.weekday() < 5:  # 0=Mon .. 4=Fri ; 5,6 = weekend
            added += 1
    return cur


def _dedupe_int_list(values: Optional[List[int]]) -> List[int]:
    """De-duplicated, order-preserving list of ints; tolerant of None / junk."""
    seen: set = set()
    out: List[int] = []
    for value in values or []:
        try:
            iv = int(value)
        except (TypeError, ValueError):
            continue
        if iv not in seen:
            seen.add(iv)
            out.append(iv)
    return out


def build_engagement_state(
    *,
    ask_title: str,
    ask_summary: str,
    human_user_id: int,
    opened_by_agent_id: int,
    now: datetime,
    deadline_business_days: int,
    timezone_name: str,
    conversation_id: Optional[int],
    thread_id: Optional[str],
    recipients: Optional[List[int]] = None,
    operating_mode: Optional[str] = None,
    dedupe_key: Optional[str] = None,
    draft_ref: Optional[Dict[str, Any]] = None,
    nudge_interval_business_days: int = 2,
    max_nudges: int = 3,
) -> Dict[str, Any]:
    """Construct the ``Campaign.settings["engagement"]`` blob for a new
    in-app human-decision engagement (P1).

    Records the **owned operating_mode** (re-applied on resume in a later slice —
    this is how a posture persists across an effort) and the **resume hook**
    (conversation + LangGraph thread) so the human's answer resumes the right
    work with full context.
    """
    deadline_at = add_business_days(now, deadline_business_days)
    return {
        "version": ENGAGEMENT_STATE_VERSION,
        "status": EngagementStatus.AWAITING,
        "kind": "human_decision",
        # The audience: ``user_id`` is the primary recipient (resume + dedupe anchor);
        # ``recipients`` is the full set of humans notified — any of them can answer.
        # Humans are plural here, like agents: a reach-out can address one person, a
        # role, this conversation's participants, or a configured audience of many.
        "human": {
            "user_id": int(human_user_id),
            "recipients": _dedupe_int_list(recipients) or [int(human_user_id)],
        },
        "ask": {"title": ask_title, "summary": ask_summary},
        "draft_ref": draft_ref,
        "opened_at": now.isoformat(),
        "opened_by_agent_id": int(opened_by_agent_id),
        "deadline_at": deadline_at.isoformat(),
        "timezone": timezone_name,
        "nudge": {
            "interval_business_days": int(nudge_interval_business_days),
            "max_nudges": int(max_nudges),
            "count": 0,
            # Opening counts as the first touch — the next nudge is paced from here.
            "last_event_at": now.isoformat(),
            "escalated": False,
        },
        "resume": {"conversation_id": conversation_id, "thread_id": thread_id},
        "operating_mode": operating_mode,
        "dedupe_key": dedupe_key,
    }


@dataclass(frozen=True)
class NudgePlan:
    """What to do with a waiting engagement at a given moment."""

    action: str          # "none" | "nudge" | "escalate"
    reason: str
    due_at: Optional[str] = None  # ISO of when the next action is due (visibility)


def nudge_plan(engagement: Dict[str, Any], now: datetime) -> NudgePlan:
    """Decide, *patiently*, what to do with a waiting engagement right now.

    - Only ``AWAITING`` engagements are ever touched.
    - Reminders are paced in **business days** from the last touch (open counts
      as the first touch), so a human who answers in days isn't pestered hourly.
    - After ``max_nudges`` reminders, **escalate once**, then go quiet. An
      engagement is **never auto-denied** by the passage of time — it parks.
    """
    if not isinstance(engagement, dict):
        return NudgePlan("none", "not_an_engagement")
    if engagement.get("status") != EngagementStatus.AWAITING:
        return NudgePlan("none", "not_awaiting")

    # Business-day cadence is end-to-end: never emit the reminder (or escalation)
    # itself on a weekend. A weekday-paced human won't see a Saturday nudge — it
    # just burns a nudge and compresses the cadence. Defer to the next business day.
    if now.weekday() >= 5:
        return NudgePlan("none", "non_business_day")

    nudge = engagement.get("nudge") or {}
    anchor = _parse_iso(nudge.get("last_event_at")) or _parse_iso(engagement.get("opened_at"))
    if anchor is None:
        return NudgePlan("none", "no_anchor")

    interval = int(nudge.get("interval_business_days", 2) or 2)
    due_at = add_business_days(anchor, interval)
    if now < due_at:
        return NudgePlan("none", "not_due", due_at.isoformat())

    count = int(nudge.get("count", 0) or 0)
    max_nudges = int(nudge.get("max_nudges", 3) or 3)
    if count >= max_nudges:
        if nudge.get("escalated"):
            return NudgePlan("none", "already_escalated")
        return NudgePlan("escalate", "max_nudges_reached", due_at.isoformat())
    return NudgePlan("nudge", "due", due_at.isoformat())


def apply_touch(engagement: Dict[str, Any], now: datetime, *, escalated: bool = False) -> Dict[str, Any]:
    """Return a copy of the engagement blob with a nudge/escalation recorded:
    bumps ``nudge.count``, advances ``last_event_at``, and sets ``escalated``.
    Pure — the caller persists the result."""
    out = dict(engagement)
    nudge = dict(out.get("nudge") or {})
    nudge["count"] = int(nudge.get("count", 0) or 0) + 1
    nudge["last_event_at"] = now.isoformat()
    if escalated:
        nudge["escalated"] = True
    out["nudge"] = nudge
    return out


def is_overdue(engagement: Dict[str, Any], now: datetime) -> bool:
    """True once the human-paced deadline has passed (informational; an overdue
    engagement still parks — it is never auto-denied)."""
    deadline = _parse_iso((engagement or {}).get("deadline_at"))
    return deadline is not None and now >= deadline


# --------------------------------------------------------------------------- #
# EngagementService — Campaign-backed persistence (no migration)
# --------------------------------------------------------------------------- #

class EngagementService:
    """Open / list / resolve Campaign-backed engagements.

    Writes go through the campaign provider (campaigns are not part of the
    entity_management write-spine; the provider factory is their canonical write
    path). Reads query Campaign directly (read-only).
    """

    def __init__(self, db: Any, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ----- reads (direct, read-only) -----

    def list_open(self, *, agent_id: int) -> List[Dict[str, Any]]:
        """The agent's open engagements (AWAITING or RESUMED). This is both the
        agent's "what am I waiting on?" surface and the dedupe-while-pending set.
        """
        from modules.models import Campaign

        rows = (
            self.db.query(Campaign)
            .filter(
                Campaign.ecosystem_id == self.ecosystem_id,
                Campaign.lead_agent_id == int(agent_id),
                Campaign.settings[ENGAGEMENT_SETTINGS_KEY]["status"].astext.in_(
                    list(EngagementStatus.OPEN)
                ),
            )
            .all()
        )
        return [self._summarize(c) for c in rows]

    def find_open(self, *, agent_id: int, dedupe_key: str) -> Optional[Dict[str, Any]]:
        """An open engagement for this dedupe_key, if any — the guard that stops
        an agent re-proposing the same thing while one is already pending."""
        if not dedupe_key:
            return None
        for eng in self.list_open(agent_id=agent_id):
            if eng.get("dedupe_key") == dedupe_key:
                return eng
        return None

    # ----- writes (through the campaign provider) -----

    async def open_human_decision(
        self,
        *,
        agent_id: int,
        ask_title: str,
        ask_summary: str,
        human_user_id: int,
        conversation_id: Optional[int],
        thread_id: Optional[str],
        recipients: Optional[List[int]] = None,
        deadline_business_days: int = 5,
        timezone_name: str = "UTC",
        operating_mode: Optional[str] = None,
        dedupe_key: Optional[str] = None,
        draft_ref: Optional[Dict[str, Any]] = None,
        nudge_interval_business_days: int = 2,
        max_nudges: int = 3,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Open (or dedupe to an existing) in-app human-decision engagement,
        owned by ``agent_id``. Does NOT fire the in-app ask itself — that
        transport wiring is the next slice; this persists the durable record."""
        now = now or datetime.now(timezone.utc)

        if dedupe_key:
            existing = self.find_open(agent_id=agent_id, dedupe_key=dedupe_key)
            if existing is not None:
                return {
                    "engagement_id": existing["engagement_id"],
                    "status": existing["status"],
                    "dedupe_skipped": True,
                    "deadline_at": existing.get("deadline_at"),
                }

        state = build_engagement_state(
            ask_title=ask_title,
            ask_summary=ask_summary,
            human_user_id=human_user_id,
            opened_by_agent_id=agent_id,
            now=now,
            deadline_business_days=deadline_business_days,
            timezone_name=timezone_name,
            conversation_id=conversation_id,
            thread_id=thread_id,
            recipients=recipients,
            operating_mode=operating_mode,
            dedupe_key=dedupe_key,
            draft_ref=draft_ref,
            nudge_interval_business_days=nudge_interval_business_days,
            max_nudges=max_nudges,
        )

        client = self._client(agent_id=agent_id)
        campaign = await client.create_campaign(self._create_request(agent_id, ask_title, ask_summary, state))
        return {
            "engagement_id": getattr(campaign, "id", None),
            "status": EngagementStatus.AWAITING,
            "dedupe_skipped": False,
            "deadline_at": state["deadline_at"],
        }

    async def record_touch(
        self, *, agent_id: int, engagement_id: int, now: Optional[datetime] = None, escalated: bool = False
    ) -> Dict[str, Any]:
        """Record a nudge (or escalation) on an engagement — bumps the count and
        advances the business-day clock so the next reminder is paced correctly."""
        now = now or datetime.now(timezone.utc)
        state = self._read_state(engagement_id)
        if state is None:
            return {"status": "error", "error": "engagement not found"}
        updated = apply_touch(state, now, escalated=escalated)
        await self._write_state(agent_id, engagement_id, updated)
        return {"status": "success", "nudge": updated["nudge"]}

    async def resolve(
        self,
        *,
        agent_id: int,
        engagement_id: int,
        decision: str,
        reason: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Close an engagement with a decision (e.g. "approved"/"declined"/
        "withdrawn"). The owning effort is done; nothing further nudges."""
        now = now or datetime.now(timezone.utc)
        state = self._read_state(engagement_id)
        if state is None:
            return {"status": "error", "error": "engagement not found"}
        state = dict(state)
        state["status"] = EngagementStatus.CLOSED
        state["resolution"] = {"decision": decision, "reason": reason, "closed_at": now.isoformat()}
        await self._write_state(agent_id, engagement_id, state)
        return {"status": "success", "engagement_id": engagement_id, "decision": decision}

    # ----- internals -----

    def _client(self, *, agent_id: int):
        from modules.campaign_providers import get_internal_campaign_client

        return get_internal_campaign_client(ecosystem_id=self.ecosystem_id, db=self.db, agent_id=int(agent_id))

    def _create_request(self, agent_id: int, ask_title: str, ask_summary: str, state: Dict[str, Any]):
        from modules.campaign_providers.base import CampaignType, CreateCampaignRequest

        return CreateCampaignRequest(
            name=f"Engagement: {ask_title}"[:255],
            campaign_type=CampaignType.CUSTOM,
            description=ask_summary,
            lead_agent_id=int(agent_id),
            settings={ENGAGEMENT_SETTINGS_KEY: state},
        )

    def _read_state(self, engagement_id: int) -> Optional[Dict[str, Any]]:
        from modules.models import Campaign

        c = (
            self.db.query(Campaign)
            .filter(Campaign.id == int(engagement_id), Campaign.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if c is None:
            return None
        return (c.settings or {}).get(ENGAGEMENT_SETTINGS_KEY)

    async def _write_state(self, agent_id: int, engagement_id: int, state: Dict[str, Any]) -> None:
        from modules.models import Campaign

        c = (
            self.db.query(Campaign)
            .filter(Campaign.id == int(engagement_id), Campaign.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if c is None:
            return
        settings = dict(c.settings or {})
        settings[ENGAGEMENT_SETTINGS_KEY] = state
        # Reassign (not in-place) so SQLAlchemy flushes the JSONB column.
        c.settings = settings
        self.db.add(c)
        self.db.commit()

    @staticmethod
    def _summarize(campaign: Any) -> Dict[str, Any]:
        state = (getattr(campaign, "settings", None) or {}).get(ENGAGEMENT_SETTINGS_KEY) or {}
        return {
            "engagement_id": getattr(campaign, "id", None),
            "status": state.get("status"),
            "ask": state.get("ask"),
            "human": state.get("human"),
            "deadline_at": state.get("deadline_at"),
            "dedupe_key": state.get("dedupe_key"),
            "operating_mode": state.get("operating_mode"),
            "nudge": state.get("nudge"),
        }
