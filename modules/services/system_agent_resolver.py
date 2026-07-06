"""Resolve seeded system-role agents without scattering slug/id lookups."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Ecosystem


DEFAULT_SYSTEM_AGENT_SLUGS = {
    "orchestrator": "orchestrator",
    "summarizer": "summarizer",
    "ops": "admin",
}


def _configured_slug(db: Session, ecosystem_id: Optional[int], role: str) -> str:
    default_slug = DEFAULT_SYSTEM_AGENT_SLUGS.get(role, role)
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db).get_setting(
            ecosystem_id or ADMIN_ECOSYSTEM_ID,
            f"system_agents.{role}",
            default={},
        )
        if isinstance(cfg, dict) and cfg.get("agent_slug"):
            return str(cfg["agent_slug"]).strip() or default_slug
        if isinstance(cfg, str) and cfg.strip():
            return cfg.strip()
    except Exception:
        pass
    return default_slug


def resolve_system_agent(
    db: Session,
    *,
    role: str,
    ecosystem_id: Optional[int] = None,
    prefer_local: bool = True,
) -> Optional[Agent]:
    """Resolve a role agent from local ecosystem first, then platform/system scope."""
    slug = _configured_slug(db, ecosystem_id, role)
    if prefer_local and ecosystem_id:
        local = (
            db.query(Agent)
            .filter(
                Agent.ecosystem_id == int(ecosystem_id),
                Agent.slug == slug,
                Agent.enabled == True,  # noqa: E712
            )
            .first()
        )
        if local:
            return local

    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    admin_ecosystem_id = int(admin_ecosystem.id) if admin_ecosystem else ADMIN_ECOSYSTEM_ID
    return (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == admin_ecosystem_id,
            Agent.slug == slug,
            Agent.is_platform_agent == True,  # noqa: E712
            Agent.enabled == True,  # noqa: E712
        )
        .first()
    )

