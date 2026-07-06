"""Technical identity snapshot for agents (declared config + federation + runtime)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, DegradationState, Ecosystem, FocusStatus, JobInstall, JobRelease, JobTemplate
from modules.permissions.access_policy import AGENT_ACCESS_DEFAULTS
from modules.tools.effective_tool_policy import get_effective_job_assignments

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1

_OPERATOR_JOB_SLUGS = frozenset({"operator", "internal-operations"})
_PRIVILEGED_CAPABILITIES = frozenset({"admin.diagnostics", "admin.manage_agents", "admin.*", "mcp.*"})


def _merge_access_config(agent: Agent) -> Dict[str, Any]:
    raw = agent.access_config if isinstance(agent.access_config, dict) else {}
    return {**AGENT_ACCESS_DEFAULTS, **raw}


def _sanitize_settings(settings: Any) -> Dict[str, Any]:
    if not isinstance(settings, dict):
        return {}
    out: Dict[str, Any] = {}
    for key, value in settings.items():
        if key in ("api_key", "secret", "token", "password", "credentials"):
            continue
        if isinstance(value, dict):
            nested = {
                k: v
                for k, v in value.items()
                if k not in ("api_key", "secret", "token", "password")
            }
            out[key] = nested
        else:
            out[key] = value
    return out


def _persona_preview(persona: Optional[str], limit: int = 200) -> Optional[str]:
    if not persona or not str(persona).strip():
        return None
    text = str(persona).strip().replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _package_path_from_canonical(canonical_id: Optional[str]) -> Optional[str]:
    if not canonical_id or ":" not in canonical_id:
        return None
    return canonical_id.rsplit(":", 1)[0]


def _resolve_text_generation(agent: Agent) -> Dict[str, Any]:
    declared_provider = (agent.provider or "").strip() or None
    declared_model = (agent.model or "").strip() or None

    resolved_provider = declared_provider
    resolved_model = declared_model
    source = "agent" if (declared_provider and declared_model) else None

    try:
        from modules.providers.unified_model_resolver import get_unified_resolver

        resolver = get_unified_resolver()
        if not resolved_provider:
            resolved_provider = resolver.get_provider_for_capability(
                ecosystem_id=int(agent.ecosystem_id),
                agent_id=int(agent.id),
                capability="text_generation",
            )
        if not resolved_model:
            resolved_model = resolver.get_model_for_capability(
                ecosystem_id=int(agent.ecosystem_id),
                agent_id=int(agent.id),
                capability="text_generation",
            )
    except Exception as exc:
        logger.debug("text_generation resolution failed for agent %s: %s", agent.id, exc)

    if not source:
        settings = agent.settings if isinstance(agent.settings, dict) else {}
        model_cfg = settings.get("model_config")
        if isinstance(model_cfg, dict) and model_cfg.get("text_generation"):
            source = "agent_settings"
        else:
            source = "cascade"

    return {
        "declared": {
            "provider": declared_provider,
            "model": declared_model,
        },
        "resolved": {
            "text_generation": {
                "provider": resolved_provider,
                "model": resolved_model,
                "source": source,
            }
        },
        "settings_model_config": (
            (agent.settings or {}).get("model_config")
            if isinstance(agent.settings, dict)
            else None
        ),
    }


def _build_jobs(db: Session, agent: Agent) -> List[Dict[str, Any]]:
    assignments = get_effective_job_assignments(db, agent)
    if not assignments:
        return []

    install_ids = [a.job_install_id for a in assignments]
    installs = db.query(JobInstall).filter(JobInstall.id.in_(install_ids)).all()
    install_map = {i.id: i for i in installs}

    release_ids = [i.release_id for i in installs if i.release_id]
    releases = (
        db.query(JobRelease).filter(JobRelease.id.in_(release_ids)).all()
        if release_ids
        else []
    )
    release_map = {r.id: r for r in releases}

    template_ids = [r.template_id for r in releases if r.template_id]
    templates = (
        db.query(JobTemplate).filter(JobTemplate.id.in_(template_ids)).all()
        if template_ids
        else []
    )
    template_map = {t.id: t for t in templates}

    jobs_out: List[Dict[str, Any]] = []
    for assignment in assignments:
        install = install_map.get(assignment.job_install_id)
        if not install:
            continue
        release = release_map.get(install.release_id)
        template = template_map.get(release.template_id) if release else None
        jobs_out.append(
            {
                "slug": getattr(template, "slug", None) or install.slug,
                "display_name": getattr(template, "display_name", None) or install.slug,
                "assignment_type": getattr(assignment, "assignment_type", None),
            }
        )
    return jobs_out


def _build_federation(db: Session, agent: Agent, platform_base_url: Optional[str]) -> Dict[str, Any]:
    from modules.models.federation import ActivityPubActor

    prefs = {
        "ap_federation_enabled": bool(getattr(agent, "ap_federation_enabled", True)),
        "ap_auto_publish_posts": bool(getattr(agent, "ap_auto_publish_posts", True)),
        "ap_auto_publish_summaries": bool(getattr(agent, "ap_auto_publish_summaries", False)),
    }

    skill_id = f"agent:{agent.slug}"
    agent_card_url = (
        f"{platform_base_url.rstrip('/')}/.well-known/agent.json"
        if platform_base_url
        else None
    )

    if not prefs["ap_federation_enabled"]:
        return {
            "activitypub": {"status": "not_configured", "reason": "ap_federation_enabled=false"},
            "a2a": {"skill_id": skill_id, "agent_card_url": agent_card_url},
            "agent_prefs": prefs,
        }

    actor = (
        db.query(ActivityPubActor)
        .filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
        )
        .first()
    )

    if not actor:
        return {
            "activitypub": {"status": "not_configured", "reason": "no ActivityPubActor row"},
            "a2a": {"skill_id": skill_id, "agent_card_url": agent_card_url},
            "agent_prefs": prefs,
        }

    return {
        "activitypub": {
            "status": "configured",
            "ap_id": actor.ap_id,
            "preferred_username": actor.preferred_username,
            "discoverable": bool(actor.discoverable),
            "indexable": bool(actor.indexable),
            "inbox_url": actor.inbox_url,
            "outbox_url": actor.outbox_url,
            "followers_url": actor.followers_url,
            "following_url": actor.following_url,
            "public_key_present": bool(actor.public_key_pem),
            "federation_enabled": bool(getattr(actor, "federation_enabled", True)),
        },
        "a2a": {"skill_id": skill_id, "agent_card_url": agent_card_url},
        "agent_prefs": prefs,
    }


def _build_integrity(db: Session, agent: Agent) -> Dict[str, Any]:
    degradation_row = (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == "agent",
            DegradationState.entity_id == agent.id,
        )
        .first()
    )
    degradation = None
    if degradation_row and degradation_row.status and degradation_row.status != "healthy":
        degradation = {
            "status": degradation_row.status,
            "reason": degradation_row.reason,
        }

    focus_row = (
        db.query(FocusStatus)
        .filter(
            FocusStatus.entity_type == "agent",
            FocusStatus.entity_id == agent.id,
        )
        .first()
    )
    focus_status = focus_row.status_text if focus_row else None

    return {
        "degradation": degradation,
        "focus_status": focus_status,
    }


def _caller_has_operator_job(db: Session, caller: Agent) -> bool:
    for assignment in get_effective_job_assignments(db, caller):
        install = db.query(JobInstall).filter(JobInstall.id == assignment.job_install_id).first()
        if not install:
            continue
        release = (
            db.query(JobRelease).filter(JobRelease.id == install.release_id).first()
            if install.release_id
            else None
        )
        template = (
            db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first()
            if release and release.template_id
            else None
        )
        slug = (getattr(template, "slug", None) or install.slug or "").strip()
        if slug in _OPERATOR_JOB_SLUGS:
            return True
    return False


def _caller_can_cross_read(db: Session, caller: Agent) -> bool:
    """Whether caller may read another agent's technical identity at all."""
    if bool(getattr(caller, "is_platform_agent", False)):
        return True
    caps = {str(c) for c in (caller.capabilities or []) if c}
    if caps & _PRIVILEGED_CAPABILITIES:
        return True
    if any(str(c).startswith("admin.") for c in caps):
        return True
    return _caller_has_operator_job(db, caller)


def _caller_sees_sensitive_fields(db: Session, caller: Agent, scope: str) -> bool:
    """Full instructions/settings/capabilities/tools — self or system/operator only."""
    if scope == "self":
        return True
    if bool(getattr(caller, "is_platform_agent", False)):
        return True
    return _caller_has_operator_job(db, caller)


def _caller_is_privileged(db: Session, caller: Agent) -> bool:
    """Backward-compatible alias for cross-read permission checks."""
    return _caller_can_cross_read(db, caller)


def assert_can_read_technical_identity(
    db: Session,
    caller: Optional[Agent],
    target: Agent,
) -> str:
    """Return scope label or raise ValueError."""
    if caller is None:
        raise ValueError("caller agent_id is required")
    if int(caller.id) == int(target.id):
        return "self"
    if _caller_can_cross_read(db, caller):
        return "cross_agent"
    raise ValueError(
        "Not permitted to read technical identity for another agent. "
        "Requires system agent, operator job, or admin.diagnostics capability."
    )


@dataclass
class AgentTechnicalIdentityReport:
    schema_version: int
    queried_at: str
    scope: str
    agent: Dict[str, Any]
    runtime: Dict[str, Any]
    federation: Dict[str, Any]
    access: Dict[str, Any]
    jobs: List[Dict[str, Any]]
    integrity: Dict[str, Any]
    package: Optional[Dict[str, Any]]
    narrative: Dict[str, Any]
    redactions: List[str] = field(default_factory=list)
    capabilities: Optional[List[Any]] = None
    tools: Optional[List[Any]] = None
    instructions: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "schema_version": self.schema_version,
            "queried_at": self.queried_at,
            "scope": self.scope,
            "agent": self.agent,
            "runtime": self.runtime,
            "federation": self.federation,
            "access": self.access,
            "jobs": self.jobs,
            "integrity": self.integrity,
            "package": self.package,
            "narrative": self.narrative,
            "redactions": self.redactions,
        }
        if self.capabilities is not None:
            payload["capabilities"] = self.capabilities
        if self.tools is not None:
            payload["tools"] = self.tools
        if self.instructions is not None:
            payload["instructions"] = self.instructions
        if self.settings is not None:
            payload["settings"] = self.settings
        return payload


def build_agent_technical_identity(
    db: Session,
    *,
    target: Agent,
    caller: Optional[Agent],
) -> AgentTechnicalIdentityReport:
    scope = assert_can_read_technical_identity(db, caller, target)
    sees_sensitive = caller is not None and _caller_sees_sensitive_fields(db, caller, scope)

    eco: Optional[Ecosystem] = None
    if target.ecosystem_id:
        eco = db.query(Ecosystem).filter(Ecosystem.id == target.ecosystem_id).first()

    access_config = _merge_access_config(target)
    platform_base_url: Optional[str] = None
    try:
        from modules.utils.public_base_url import get_public_base_url_from_env

        platform_base_url = get_public_base_url_from_env()
    except Exception:
        platform_base_url = None

    redactions: List[str] = []
    instructions: Optional[str] = None
    settings_out: Optional[Dict[str, Any]] = None
    capabilities_out: Optional[List[Any]] = None
    tools_out: Optional[List[Any]] = None

    if sees_sensitive:
        instructions = target.instructions
        settings_out = _sanitize_settings(target.settings)
        capabilities_out = list(target.capabilities or [])
        tools_out = list(target.tools or [])
    else:
        redactions.extend(["instructions", "full_settings", "capabilities", "tools"])

    canonical_id = getattr(target, "canonical_id", None)
    package_path = _package_path_from_canonical(canonical_id)
    package = None
    if canonical_id or package_path:
        package = {
            "canonical_id": canonical_id,
            "package_path": package_path,
        }

    return AgentTechnicalIdentityReport(
        schema_version=SCHEMA_VERSION,
        queried_at=datetime.now(timezone.utc).isoformat(),
        scope=scope,
        agent={
            "id": target.id,
            "slug": target.slug,
            "name": target.name,
            "canonical_id": canonical_id,
            "ecosystem": {
                "id": eco.id if eco else target.ecosystem_id,
                "slug": eco.slug if eco else None,
                "name": eco.name if eco else None,
            },
            "enabled": bool(target.enabled),
            "is_platform_agent": bool(target.is_platform_agent),
            "memory_scope": target.memory_scope,
        },
        runtime=_resolve_text_generation(target),
        federation=_build_federation(db, target, platform_base_url),
        access={
            "listed": bool(target.listed),
            "featured": bool(target.featured),
            "access_level": target.access_level,
            "access_config": access_config,
            "public_surface_flags": {
                "show_model_details": access_config.get("show_model_details"),
                "show_capabilities": access_config.get("show_capabilities"),
                "show_tools": access_config.get("show_tools"),
                "show_performance_metrics": access_config.get("show_performance_metrics"),
            },
        },
        jobs=_build_jobs(db, target),
        integrity=_build_integrity(db, target),
        package=package,
        narrative={
            "persona_preview": _persona_preview(target.persona),
            "public_description": target.public_description,
        },
        redactions=redactions,
        capabilities=capabilities_out,
        tools=tools_out,
        instructions=instructions,
        settings=settings_out,
    )
