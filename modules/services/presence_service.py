"""Presence resolution for human and agent chat surfaces.

This service deliberately composes existing state:
- AgentPresence for social/availability intent.
- DegradationState plus agent chat policy for green/yellow/red chat readiness.
- UserSession plus user privacy settings for Messenger-style human online dots.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import (
    Agent,
    AgentPresence,
    DegradationState,
    User,
    UserEcosystemMembership,
    UserSession,
)


AGENT_CHAT_AVAILABLE = "available"
AGENT_CHAT_RESTRICTED = "restricted"
AGENT_CHAT_UNAVAILABLE = "unavailable"

HUMAN_ONLINE = "online"
HUMAN_AWAY = "away"
HUMAN_OFFLINE = "offline"
HUMAN_HIDDEN = "hidden"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class PresenceService:
    """Central resolver for chat presence and UI status indicators."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._config: Optional[Dict[str, Any]] = None

    @property
    def config(self) -> Dict[str, Any]:
        if self._config is None:
            manager = CascadingConfigManager(self.db)
            config, _source, _inherited = manager.get_presence_config(self.ecosystem_id)
            self._config = config
        return self._config

    def touch_user(self, user_id: int) -> Dict[str, Any]:
        """Best-effort heartbeat for the current user.

        We update the most recent active session rather than creating a separate
        presence row. That keeps privacy/retention aligned with existing session
        management until a real-time presence channel is introduced.
        """
        now = _utcnow()
        session = (
            self.db.query(UserSession)
            .filter(UserSession.user_id == user_id, UserSession.is_active.is_(True))
            .order_by(UserSession.last_activity.desc())
            .first()
        )
        if session:
            session.last_activity = now
            self.db.commit()
        return self.resolve_user_presence(user_id, viewer_user_id=user_id)

    def resolve_user_presence(
        self,
        user_id: int,
        viewer_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        user = self.db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
        if not user or user.gdpr_purged_at is not None:
            return {
                "entity_kind": "human",
                "user_id": user_id,
                "online_state": HUMAN_HIDDEN,
                "visible": False,
                "last_seen_at": None,
                "status_reason": "User is not visible",
            }

        privacy = user.privacy_settings or {}
        show_online = bool(privacy.get("show_online_status", False))
        show_last_seen = bool(privacy.get("activity_visible", False)) and bool(
            self.config.get("show_last_seen", True)
        )
        is_self = viewer_user_id is not None and viewer_user_id == user_id
        visible = is_self or show_online

        last_seen_at = self._latest_user_activity(user_id)
        if not visible:
            return {
                "entity_kind": "human",
                "user_id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "avatar_url": user.avatar_url,
                "online_state": HUMAN_HIDDEN,
                "visible": False,
                "last_seen_at": None,
                "status_reason": "Online status hidden by privacy settings",
            }

        online_state = self._human_state_from_activity(last_seen_at)
        return {
            "entity_kind": "human",
            "user_id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "avatar_url": user.avatar_url,
            "online_state": online_state,
            "visible": True,
            "last_seen_at": last_seen_at if (is_self or show_last_seen) else None,
            "status_reason": self._human_status_reason(online_state),
        }

    def list_human_presence(self, viewer_user_id: int) -> List[Dict[str, Any]]:
        memberships = (
            self.db.query(UserEcosystemMembership)
            .filter(UserEcosystemMembership.ecosystem_id == self.ecosystem_id)
            .all()
        )
        user_ids = [membership.user_id for membership in memberships]
        return [
            self.resolve_user_presence(user_id, viewer_user_id=viewer_user_id)
            for user_id in user_ids
        ]

    def resolve_agent_presence(
        self,
        agent: Agent,
        presence: Optional[AgentPresence] = None,
        degradation: Optional[DegradationState] = None,
        ecosystem_degradation: Optional[DegradationState] = None,
    ) -> Dict[str, Any]:
        if presence is None:
            presence = (
                self.db.query(AgentPresence)
                .filter(AgentPresence.agent_id == agent.id)
                .first()
            )
        if degradation is None:
            degradation = self._degradation_state("agent", agent.id)
        if ecosystem_degradation is None:
            ecosystem_degradation = self._degradation_state("ecosystem", self.ecosystem_id)

        chat_status, color, reason = self._compute_agent_chat_status(
            agent=agent,
            presence=presence,
            degradation=degradation,
            ecosystem_degradation=ecosystem_degradation,
        )
        return {
            "entity_kind": "agent",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "agent_slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
            "status": presence.status if presence else "unknown",
            "mood": presence.mood if presence else None,
            "current_activity": presence.current_activity if presence else None,
            "current_location": presence.current_location if presence else None,
            "open_to_chat": bool(presence.open_to_chat) if presence else agent.chat_policy != "disabled",
            "last_seen_at": presence.last_seen_at if presence else None,
            "chat_status": chat_status,
            "chat_status_color": color,
            "status_reason": reason,
            "degradation_status": degradation.status if degradation else "healthy",
            "ecosystem_degradation_status": (
                ecosystem_degradation.status if ecosystem_degradation else "healthy"
            ),
            "health_reason": (
                degradation.reason
                if degradation and degradation.status != "healthy"
                else ecosystem_degradation.reason
                if ecosystem_degradation and ecosystem_degradation.status != "healthy"
                else None
            ),
        }

    def list_agent_presence(self, agents: Iterable[Agent]) -> List[Dict[str, Any]]:
        agent_list = list(agents)
        agent_ids = [agent.id for agent in agent_list]
        presences = (
            self.db.query(AgentPresence)
            .filter(AgentPresence.agent_id.in_(agent_ids))
            .all()
            if agent_ids
            else []
        )
        presence_map = {presence.agent_id: presence for presence in presences}
        degradation_map = self._degradation_states("agent", agent_ids)
        ecosystem_degradation = self._degradation_state("ecosystem", self.ecosystem_id)
        return [
            self.resolve_agent_presence(
                agent,
                presence=presence_map.get(agent.id),
                degradation=degradation_map.get(agent.id),
                ecosystem_degradation=ecosystem_degradation,
            )
            for agent in agent_list
        ]

    def ecosystem_presence_snapshot(self, viewer_user_id: int) -> Dict[str, Any]:
        agents = (
            self.db.query(Agent)
            .filter(Agent.ecosystem_id == self.ecosystem_id, Agent.listed.is_(True))
            .order_by(Agent.name.asc())
            .limit(int(self.config.get("snapshot_agent_limit", 100)))
            .all()
        )
        return {
            "ecosystem_id": self.ecosystem_id,
            "config": self.config,
            "humans": self.list_human_presence(viewer_user_id),
            "agents": self.list_agent_presence(agents),
        }

    def _latest_user_activity(self, user_id: int) -> Optional[datetime]:
        value = (
            self.db.query(func.max(UserSession.last_activity))
            .filter(UserSession.user_id == user_id, UserSession.is_active.is_(True))
            .scalar()
        )
        return _ensure_aware(value)

    def _human_state_from_activity(self, last_seen_at: Optional[datetime]) -> str:
        if last_seen_at is None:
            return HUMAN_OFFLINE
        now = _utcnow()
        online_timeout = int(self.config.get("human_online_timeout_seconds", 120))
        away_timeout = int(self.config.get("human_away_timeout_seconds", 900))
        age = now - last_seen_at
        if age <= timedelta(seconds=online_timeout):
            return HUMAN_ONLINE
        if age <= timedelta(seconds=away_timeout):
            return HUMAN_AWAY
        return HUMAN_OFFLINE

    @staticmethod
    def _human_status_reason(state: str) -> str:
        if state == HUMAN_ONLINE:
            return "Online now"
        if state == HUMAN_AWAY:
            return "Recently active"
        if state == HUMAN_HIDDEN:
            return "Online status hidden"
        return "Offline"

    def _compute_agent_chat_status(
        self,
        agent: Agent,
        presence: Optional[AgentPresence],
        degradation: Optional[DegradationState],
        ecosystem_degradation: Optional[DegradationState],
    ) -> tuple[str, str, str]:
        agent_degradation = degradation.status if degradation else "healthy"
        eco_degradation = ecosystem_degradation.status if ecosystem_degradation else "healthy"
        blocking_statuses = {"disabled", "maintenance"}

        if not agent.enabled:
            return AGENT_CHAT_UNAVAILABLE, "red", "Agent is disabled"
        if agent.lifecycle_status != "active":
            return AGENT_CHAT_UNAVAILABLE, "red", "Agent lifecycle is not active"
        if agent.chat_policy == "disabled":
            return AGENT_CHAT_UNAVAILABLE, "red", "Chat is disabled"
        if agent_degradation in blocking_statuses:
            return AGENT_CHAT_UNAVAILABLE, "red", degradation.reason or "Agent is unavailable"
        if eco_degradation in blocking_statuses:
            return (
                AGENT_CHAT_UNAVAILABLE,
                "red",
                ecosystem_degradation.reason or "Ecosystem is unavailable",
            )
        if presence and presence.open_to_chat is False:
            return AGENT_CHAT_UNAVAILABLE, "red", "Agent is not open to chat"

        restricted_presence = {"busy", "exploring", "away"}
        if agent.chat_policy in {"members_only", "authenticated", "rate_limited"}:
            return AGENT_CHAT_RESTRICTED, "yellow", f"Chat policy is {agent.chat_policy}"
        if agent_degradation == "degraded":
            return AGENT_CHAT_RESTRICTED, "yellow", degradation.reason or "Agent is degraded"
        if eco_degradation == "degraded":
            return (
                AGENT_CHAT_RESTRICTED,
                "yellow",
                ecosystem_degradation.reason or "Ecosystem is degraded",
            )
        if presence is None:
            return AGENT_CHAT_RESTRICTED, "yellow", "No live presence signal"
        if presence.status in restricted_presence:
            return AGENT_CHAT_RESTRICTED, "yellow", f"Agent is {presence.status}"

        return AGENT_CHAT_AVAILABLE, "green", "Good to chat"

    def _degradation_state(self, scope: str, entity_id: Optional[int]) -> Optional[DegradationState]:
        return (
            self.db.query(DegradationState)
            .filter(DegradationState.scope == scope, DegradationState.entity_id == entity_id)
            .first()
        )

    def _degradation_states(self, scope: str, entity_ids: List[int]) -> Dict[int, DegradationState]:
        if not entity_ids:
            return {}
        states = (
            self.db.query(DegradationState)
            .filter(DegradationState.scope == scope, DegradationState.entity_id.in_(entity_ids))
            .all()
        )
        return {int(state.entity_id): state for state in states if state.entity_id is not None}
