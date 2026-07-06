"""Canonical, visibility-aware query over the AgentEvent activity stream.

ONE service for the authenticated HTTP endpoint (`GET /api/activity`), the
read-scoped MCP tool (`get_recent_activity`), and — as a follow-up — the admin
timeline tools. Visibility is derived from the authenticated **principal**;
scope/filter params narrow *within* what the principal may see and can never
widen it. Fail-closed: an out-of-scope request raises ``ActivityAccessError``.

`agent_events` deliberately has NO database-level RLS, unlike the memory tables
(migration 7a1e9c0b2d4f). This is an intentional, security-relevant invariant —
do NOT "fix" it by adding a tenant_isolation policy:

  Activity reads are scoped by the *principal's* readable ecosystems, not by the
  request's X-Ecosystem-ID tenant. A superuser (scope=platform) reads across ALL
  ecosystems, and a multi-ecosystem member may read any ecosystem they belong to
  — both from the API's non-bypass role (laborforge_app). RLS keys off
  `SET LOCAL app.ecosystem_id` (a single request-tenant), so a tenant_isolation
  policy would silently hide cross-ecosystem rows and break the platform and
  cross-ecosystem activity views. The table also has many governed direct
  readers (api/timeline, api/public/activity, the admin timeline tools, the
  event aggregator, trace_service), each enforcing its own principal-derived
  scoping; a single per-tenant policy cannot express that.

Because isolation lives in the application layer, every reader — this service
and the others above — MUST derive scope from the authenticated principal and
never trust a caller-supplied ecosystem_id. If true DB-level isolation is ever
required, it needs a membership-aware session var (the principal's full
readable-ecosystem set plus a superuser bypass), not a single-tenant policy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, FrozenSet, Optional

from sqlalchemy import asc, desc
from sqlalchemy.orm import Session

from modules.models import Agent, AgentEvent, Ecosystem, User, UserEcosystemMembership

# Categories a NON-system agent may see for agents OTHER than itself — the
# ecosystem-level signals only. Mirrors the admin search_events carve-out
# (modules/mcp_servers/admin/tools/timeline_tools.py): an agent shouldn't snoop
# another agent's full activity, but degradation/lifecycle are shared signals.
_CROSS_AGENT_OPEN_CATEGORIES = ("degradation", "lifecycle")

MAX_PAGE_SIZE = 200


class ActivityAccessError(Exception):
    """Raised when a principal requests a scope it is not permitted to read."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class ActivityPrincipal:
    """Who is asking — built from the authenticated context, never from request params."""

    is_superuser: bool = False
    user: Optional[User] = None
    agent_id: Optional[int] = None
    is_platform_agent: bool = False
    # ecosystems this principal may read in full
    member_ecosystem_ids: FrozenSet[int] = field(default_factory=frozenset)
    # may read cross-ecosystem (superuser, or an admin-ecosystem system agent)
    platform_ok: bool = False

    @classmethod
    def from_user(cls, db: Session, user: Optional[User]) -> "ActivityPrincipal":
        if user is None:
            return cls()
        if getattr(user, "is_superuser", False):
            return cls(is_superuser=True, user=user, platform_ok=True)
        eco_ids = {
            m.ecosystem_id
            for m in db.query(UserEcosystemMembership)
            .filter(UserEcosystemMembership.user_id == user.id)
            .all()
        }
        return cls(user=user, member_ecosystem_ids=frozenset(eco_ids))

    @classmethod
    def from_agent(
        cls, db: Session, agent_id: Optional[int], ecosystem_id: Optional[int]
    ) -> "ActivityPrincipal":
        """Build a principal for an MCP/agent caller.

        ``agent_id``/``ecosystem_id`` are the framework-injected caller context
        (modules/mcp/client_manager.py — the LLM cannot override them). An
        admin-ecosystem system agent is platform-eligible; everyone else is
        scoped to their own ecosystem.
        """
        agent = db.query(Agent).filter(Agent.id == agent_id).first() if agent_id else None
        is_system = bool(getattr(agent, "is_platform_agent", False))
        home = getattr(agent, "ecosystem_id", None)
        admin = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        platform_ok = bool(is_system and admin and home == admin.id)
        member = set()
        if ecosystem_id is not None:
            member.add(ecosystem_id)
        if home is not None:
            member.add(home)
        return cls(
            agent_id=agent_id,
            is_platform_agent=is_system,
            member_ecosystem_ids=frozenset(member),
            platform_ok=platform_ok,
        )

    @property
    def is_agent(self) -> bool:
        return self.agent_id is not None

    def may_read_ecosystem(self, ecosystem_id: Optional[int]) -> bool:
        if ecosystem_id is None:
            return False
        return self.platform_ok or self.is_superuser or ecosystem_id in self.member_ecosystem_ids


@dataclass
class ActivityFilters:
    scope: str = "ecosystem"  # platform | ecosystem | agent
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None  # target agent (scope=agent) or a secondary filter
    category: Optional[str] = None
    event_type: Optional[str] = None
    status: Optional[str] = None  # e.g. running | completed | failed
    trace_id: Optional[str] = None
    since_hours: Optional[int] = None
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    sort_order: str = "desc"
    page: int = 1
    page_size: int = 50


class ActivityQueryService:
    def __init__(self, db: Session):
        self.db = db

    def query(self, principal: ActivityPrincipal, filters: ActivityFilters) -> Dict[str, Any]:
        q = self.db.query(AgentEvent)
        scope = (filters.scope or "ecosystem").lower()

        if scope == "platform":
            if not principal.platform_ok:
                raise ActivityAccessError("platform-wide activity requires superuser or an admin-ecosystem system agent")
            # no ecosystem filter — cross-tenant
        elif scope == "ecosystem":
            eco = filters.ecosystem_id
            if eco is None:
                raise ActivityAccessError("ecosystem_id is required for scope=ecosystem")
            if not principal.may_read_ecosystem(eco):
                raise ActivityAccessError("not permitted to read this ecosystem")
            q = q.filter(AgentEvent.ecosystem_id == eco)
        elif scope == "agent":
            target = filters.agent_id
            if target is None:
                raise ActivityAccessError("agent_id is required for scope=agent")
            agent = self.db.query(Agent).filter(Agent.id == target).first()
            if not agent:
                raise ActivityAccessError("agent not found")
            agent_eco = agent.ecosystem_id
            is_self = principal.agent_id is not None and principal.agent_id == target
            if not (is_self or principal.may_read_ecosystem(agent_eco)):
                raise ActivityAccessError("not permitted to read this agent")
            q = q.filter(AgentEvent.agent_id == target)
            if agent_eco is not None:
                q = q.filter(AgentEvent.ecosystem_id == agent_eco)
            # A non-system AGENT principal peeking at a DIFFERENT agent sees only
            # ecosystem-level signals (human members already see the eco fully).
            if not is_self and principal.is_agent and not (principal.is_platform_agent or principal.platform_ok):
                q = q.filter(AgentEvent.category.in_(_CROSS_AGENT_OPEN_CATEGORIES))
        else:
            raise ActivityAccessError(f"invalid scope '{scope}'")

        # secondary agent filter within an ecosystem/platform scope
        if scope != "agent" and filters.agent_id is not None:
            q = q.filter(AgentEvent.agent_id == filters.agent_id)

        if filters.category:
            q = q.filter(AgentEvent.category == filters.category)
        if filters.event_type:
            q = q.filter(AgentEvent.event_type == filters.event_type)
        if filters.status:
            q = q.filter(AgentEvent.status == filters.status)
        if filters.trace_id:
            q = q.filter(AgentEvent.trace_id == filters.trace_id)
        start, end = self._resolve_window(filters)
        if start:
            q = q.filter(AgentEvent.timestamp >= start)
        if end:
            q = q.filter(AgentEvent.timestamp <= end)

        total = q.count()
        order = asc if (filters.sort_order or "desc").lower() == "asc" else desc
        q = q.order_by(order(AgentEvent.timestamp))
        page = max(1, filters.page or 1)
        page_size = max(1, min(filters.page_size or 50, MAX_PAGE_SIZE))
        rows = q.offset((page - 1) * page_size).limit(page_size).all()

        return {
            "items": [e.to_dict() for e in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
            "scope": scope,
        }

    @staticmethod
    def _resolve_window(filters: ActivityFilters):
        start, end = filters.start, filters.end
        if start is None and filters.since_hours:
            start = datetime.now(timezone.utc) - timedelta(hours=filters.since_hours)
        return start, end
