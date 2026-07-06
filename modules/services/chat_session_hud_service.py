"""Build unified Chat Session HUD payloads for auth and public chat surfaces."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Content, Conversation, DegradationState, User
from modules.permissions.access_policy import AccessPolicyChecker

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso_or_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _compute_context_metrics(
    db: Session,
    *,
    conversation: Conversation,
    agent: Optional[Agent],
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Mirror conversation stats context fields without importing API layer."""
    if not agent:
        return {
            "current_tokens": 0,
            "model_context_limit": 128000,
            "usage_percentage": 0.0,
            "tools_count": 0,
            "file_count": 0,
            "status": "unavailable",
        }

    tools_count = len(agent.tools) if isinstance(agent.tools, list) else 0
    file_count = (
        db.query(Content)
        .filter(
            Content.conversation_id == conversation.id,
            Content.ecosystem_id == ecosystem_id,
        )
        .count()
    )

    model_context_limit = 128000
    if agent.model and agent.provider:
        try:
            from modules.providers.capability_detector import CapabilityDetector
            from modules.providers.factory import ProviderFactory

            model_metadata: Dict[str, Any] = {}
            try:
                provider_client = ProviderFactory.get_llm_client(
                    ecosystem_id=ecosystem_id,
                    provider=agent.provider,
                    model=agent.model,
                )
                if provider_client and hasattr(provider_client, "get_model_metadata"):
                    model_metadata = provider_client.get_model_metadata(agent.model) or {}
            except Exception:
                pass
            context_caps = CapabilityDetector.detect_context_caps(
                agent.provider,
                agent.model,
                model_metadata,
            )
            if context_caps:
                model_context_limit = context_caps.max_context
        except Exception as exc:
            logger.debug("context cap detection failed: %s", exc)

    from modules.api.conversations import _calculate_full_context_tokens

    context_analysis = _calculate_full_context_tokens(conversation.id, agent, db)
    current_tokens = int(context_analysis.get("total_tokens") or 0)
    comprehensive_limit = int(context_analysis.get("context_limit") or model_context_limit)
    final_limit = max(model_context_limit, comprehensive_limit)
    usage_pct = (current_tokens / final_limit * 100.0) if final_limit > 0 else 0.0

    return {
        "current_tokens": current_tokens,
        "model_context_limit": final_limit,
        "usage_percentage": round(usage_pct, 2),
        "tools_count": tools_count,
        "file_count": file_count,
        "status": "ok",
    }


def _build_chat_quota(
    db: Session,
    *,
    agent: Agent,
    viewer: Optional[User],
    ip_address: Optional[str],
) -> Dict[str, Any]:
    limits = agent.chat_rate_limits if isinstance(agent.chat_rate_limits, dict) else {}
    per_hour = int(limits.get("per_hour") or 10)
    per_day = int(limits.get("per_day") or 100)
    policy = getattr(agent, "chat_policy", None) or "disabled"

    checker = AccessPolicyChecker(db)
    interaction = checker.can_interact(agent, viewer, "chat", ip_address)

    return {
        "policy": policy,
        "limit_per_hour": per_hour,
        "limit_per_day": per_day,
        "remaining": interaction.rate_limit_remaining,
        "resets_at": _iso_or_none(interaction.rate_limit_reset),
        "rate_limited": not interaction.allowed or bool(
            interaction.rate_limit_remaining is not None and interaction.rate_limit_remaining <= 0
        ),
    }


def _build_action_quota(
    db: Session,
    *,
    agent: Agent,
    ecosystem_id: int,
    include: bool,
) -> Optional[Dict[str, Any]]:
    if not include:
        return None
    try:
        from modules.api.resource_management import get_or_create_agent_quota

        quota = get_or_create_agent_quota(agent.id, db)
        if not quota or not quota.action_points_enabled:
            return None
        max_pts = int(quota.max_action_points or 0)
        current = int(quota.current_action_points or 0)
        usage_pct = (current / max_pts * 100.0) if max_pts > 0 else 0.0
        return {
            "current_action_points": current,
            "max_action_points": max_pts,
            "usage_percentage": round(usage_pct, 2),
            "quota_exhausted": bool(quota.quota_exhausted),
            "suspended": bool(quota.suspended),
            "quota_profile": getattr(quota, "quota_profile", None) or "standard",
        }
    except Exception as exc:
        logger.debug("action quota block skipped: %s", exc)
        return None


def _build_agent_block(db: Session, agent: Agent, conversation: Conversation) -> Dict[str, Any]:
    health_status = "healthy"
    health_reason: Optional[str] = None
    if not getattr(agent, "enabled", True):
        health_status = "disabled"
        health_reason = "Agent is disabled"
    else:
        row = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == "agent",
                DegradationState.entity_id == agent.id,
            )
            .first()
        )
        if row and row.status and row.status not in ("healthy", "recovered"):
            health_status = "degraded"
            health_reason = row.reason

    meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
    operating_mode = meta.get("operating_mode")
    if isinstance(operating_mode, dict):
        operating_mode = operating_mode.get("slug") or operating_mode.get("mode")
    elif operating_mode is not None:
        operating_mode = str(operating_mode)

    return {
        "health_status": health_status,
        "health_reason": health_reason,
        "operating_mode": operating_mode,
        "chat_policy": getattr(agent, "chat_policy", None),
    }


def _build_capabilities(
    *,
    surface: str,
    include_action_quota: bool,
    agent: Agent,
) -> Dict[str, bool]:
    settings = agent.settings if isinstance(agent.settings, dict) else {}
    voice_cfg = settings.get("voice") if isinstance(settings.get("voice"), dict) else {}
    voice_enabled = bool(voice_cfg.get("enabled"))
    return {
        "show_context_meter": True,
        "show_chat_quota": True,
        "show_action_quota": include_action_quota,
        "show_operating_modes": surface == "authenticated",
        "show_presentation_modes": True,
        "show_voice_controls": voice_enabled or bool(getattr(agent, "avatar_enabled", False)),
        "show_cost_metrics": surface == "authenticated",
    }


def _build_cost_block(db: Session, conversation: Conversation) -> Optional[Dict[str, Any]]:
    """Conversation running cost for the HUD (authenticated only).

    Thin wrapper over ``conversation_cost_summary`` — authoritative cost-record
    aggregation with a catalog-estimate fallback. Best-effort: never let a cost
    lookup failure break the HUD, which is on the chat hot path.
    """
    try:
        from modules.services.llm_cost_service import conversation_cost_summary

        return conversation_cost_summary(db, int(conversation.id))
    except Exception:
        logger.debug("HUD cost block failed (non-fatal)", exc_info=True)
        return None


@dataclass
class ChatSessionHUDReport:
    schema_version: int
    queried_at: str
    surface: str
    context: Dict[str, Any]
    chat_quota: Dict[str, Any]
    action_quota: Optional[Dict[str, Any]]
    agent: Dict[str, Any]
    capabilities: Dict[str, bool]
    voice: Dict[str, Any] = field(default_factory=dict)
    cost: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "queried_at": self.queried_at,
            "surface": self.surface,
            "context": self.context,
            "chat_quota": self.chat_quota,
            "action_quota": self.action_quota,
            "agent": self.agent,
            "capabilities": self.capabilities,
            "voice": self.voice,
            "cost": self.cost,
        }


def build_chat_session_hud(
    db: Session,
    *,
    conversation: Conversation,
    agent: Optional[Agent],
    viewer: Optional[User],
    guest_session_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    include_action_quota: bool = False,
    include_cost: bool = False,
) -> ChatSessionHUDReport:
    """Assemble HUD payload for a conversation + agent."""
    surface = "authenticated" if viewer is not None else "public"
    eco_id = int(conversation.ecosystem_id or (agent.ecosystem_id if agent else 0))

    context = _compute_context_metrics(db, conversation=conversation, agent=agent, ecosystem_id=eco_id)
    chat_quota: Dict[str, Any] = {
        "policy": "disabled",
        "limit_per_hour": 10,
        "limit_per_day": 100,
        "remaining": None,
        "resets_at": None,
        "rate_limited": False,
    }
    agent_block: Dict[str, Any] = {
        "health_status": "healthy",
        "health_reason": None,
        "operating_mode": None,
        "chat_policy": None,
    }
    capabilities = {
        "show_context_meter": True,
        "show_chat_quota": False,
        "show_action_quota": False,
        "show_operating_modes": False,
        "show_presentation_modes": True,
        "show_voice_controls": False,
        "show_cost_metrics": False,
    }
    action_quota = None
    cost = None

    if agent:
        chat_quota = _build_chat_quota(db, agent=agent, viewer=viewer, ip_address=ip_address)
        agent_block = _build_agent_block(db, agent, conversation)
        capabilities = _build_capabilities(
            surface=surface,
            include_action_quota=include_action_quota,
            agent=agent,
        )
        if include_action_quota:
            action_quota = _build_action_quota(
                db, agent=agent, ecosystem_id=eco_id, include=True
            )
        if include_cost and capabilities.get("show_cost_metrics"):
            cost = _build_cost_block(db, conversation)

    voice_summary = {
        "enabled": bool(capabilities.get("show_voice_controls")),
        "backend": None,
        "active_mode": None,
        "realtime_available": False,
        "missing_requirements": [],
    }

    return ChatSessionHUDReport(
        schema_version=SCHEMA_VERSION,
        queried_at=_iso_now(),
        surface=surface,
        context=context,
        chat_quota=chat_quota,
        action_quota=action_quota,
        agent=agent_block,
        capabilities=capabilities,
        voice=voice_summary,
        cost=cost,
    )
