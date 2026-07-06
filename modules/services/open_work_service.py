"""Unified "my open work" surface — coherence layer C1.

One read-only aggregator answering an agent's question: *what am I carrying?*
Today an agent's open threads live in four separate places — Engagements
(waiting on a human), self-followup Tasks (deferred self-execution), assigned
Issues (backlog), and Campaigns it leads (multi-phase) — queried by four
different tools that don't cross-reference, so an agent can't easily see it's
about to double-track the same intent. This collapses them into one normalized,
urgency-sorted list.

Read-only; no migration. The coherence rules this enables live in
docs/architecture/WORKING_OVER_TIME.md (rule 4: "my open work is one surface").
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Issue statuses that still count as "on someone's plate".
_OPEN_ISSUE_STATUSES = ("backlog", "todo", "in_progress", "in_review")
# Task statuses that still count as "pending execution".
_OPEN_TASK_STATUSES = ("scheduled", "pending", "queued", "running", "retrying")
# Campaign statuses that count as "in flight".
_OPEN_CAMPAIGN_STATUSES = ("draft", "scheduled", "active", "paused")


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return None


class OpenWorkService:
    """Aggregate an agent's open threads across mechanisms (read-only)."""

    def __init__(self, db: Any, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    def list_for_agent(self, *, agent_id: int) -> List[Dict[str, Any]]:
        """The agent's open threads, normalized and urgency-sorted.

        Each item: ``{kind, mechanism, id, title, waiting_on, deadline_at,
        status, tool}`` — where ``tool`` names the canonical tool to act on it.
        """
        agent_id = int(agent_id)
        items: List[Dict[str, Any]] = []
        items.extend(self._engagements(agent_id))
        items.extend(self._self_followups(agent_id))
        items.extend(self._assigned_issues(agent_id))
        items.extend(self._lead_campaigns(agent_id))
        return self._sort(items)

    # ----- per-mechanism collectors -----

    def _engagements(self, agent_id: int) -> List[Dict[str, Any]]:
        from modules.services.engagement_service import EngagementService

        out: List[Dict[str, Any]] = []
        for eng in EngagementService(self.db, self.ecosystem_id).list_open(agent_id=agent_id):
            ask = eng.get("ask") or {}
            out.append({
                "kind": "engagement",
                "mechanism": "engagement",
                "id": eng.get("engagement_id"),
                "title": ask.get("title") or "(engagement)",
                "waiting_on": "human",
                "deadline_at": eng.get("deadline_at"),
                "status": eng.get("status"),
                "tool": "resolve_engagement",
            })
        return out

    def _self_followups(self, agent_id: int) -> List[Dict[str, Any]]:
        from modules.models import Task

        rows = (
            self.db.query(Task)
            .filter(
                Task.ecosystem_id == self.ecosystem_id,
                Task.target_agent_id == agent_id,
                Task.task_type == "self_followup",
                Task.status.in_(_OPEN_TASK_STATUSES),
            )
            .all()
        )
        return [{
            "kind": "self_followup",
            "mechanism": "task",
            "id": t.task_id,
            "title": t.description or "(self-followup)",
            "waiting_on": "schedule",
            "deadline_at": _iso(t.scheduled_for or t.next_run),
            "status": t.status,
            "tool": "schedule_self_followup",
        } for t in rows]

    def _assigned_issues(self, agent_id: int) -> List[Dict[str, Any]]:
        from modules.models import InternalIssue, InternalIssueAssignee, InternalProject

        # Issues are scoped to the ecosystem via their project; the assignee link
        # uses `agent_id` (an agent can be assigned a ticket).
        rows = (
            self.db.query(InternalIssue)
            .join(InternalIssueAssignee, InternalIssueAssignee.issue_id == InternalIssue.id)
            .join(InternalProject, InternalProject.id == InternalIssue.project_id)
            .filter(
                InternalIssueAssignee.agent_id == agent_id,
                InternalProject.ecosystem_id == self.ecosystem_id,
                InternalIssue.status.in_(_OPEN_ISSUE_STATUSES),
            )
            .all()
        )
        return [{
            "kind": "issue",
            "mechanism": "issue",
            "id": i.identifier or i.id,
            "title": i.title,
            "waiting_on": "backlog",
            "deadline_at": _iso(i.due_date),
            "status": i.status,
            "tool": "update_issue",
        } for i in rows]

    def _lead_campaigns(self, agent_id: int) -> List[Dict[str, Any]]:
        from modules.models import Campaign

        rows = (
            self.db.query(Campaign)
            .filter(
                Campaign.ecosystem_id == self.ecosystem_id,
                Campaign.lead_agent_id == agent_id,
                Campaign.status.in_(_OPEN_CAMPAIGN_STATUSES),
                # Engagements live inside a Campaign too — surface those as
                # engagements (above), not campaigns, so the same thread isn't
                # listed twice. (Coherence rule 1: one intent, one row.)
                Campaign.settings["engagement"].is_(None),
            )
            .all()
        )
        return [{
            "kind": "campaign",
            "mechanism": "campaign",
            "id": c.id,
            "title": c.name,
            "waiting_on": "phase",
            "deadline_at": _iso(getattr(c, "target_end_date", None)),
            "status": c.status,
            "tool": "advance_campaign",
        } for c in rows]

    # ----- ordering -----

    @staticmethod
    def _sort(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # Soonest deadline first; undated threads after dated ones; stable within.
        def key(item: Dict[str, Any]):
            deadline = item.get("deadline_at")
            return (deadline is None, deadline or "")

        return sorted(items, key=key)
