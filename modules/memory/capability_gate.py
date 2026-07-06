"""
Memory capability gate.

Enforces which agents may write which kinds of memory. Applied at the MCP tool
layer so a compromised agent prompt can't escalate its write capabilities —
the gate is outside the agent's control surface.

Capability levels:
  personal       — write to own namespace; always allowed.
  institutional  — write is_institutional=True memories visible to every agent
                   in the ecosystem. Restricted by default.
  procedural     — write procedural memories that influence future agent
                   behaviors (workflows, learned preferences). Restricted.

Resolution order:
  1. agent.settings["memory"] if present (per-agent override)
  2. ecosystem.settings["memory"]["agent_capabilities"] keyed by agent slug
  3. role-based heuristic (historian/admin/strategist → institutional allowed)
  4. platform default: {write_personal: true, write_institutional: false,
                        write_procedural: false, verification_queue: false}

When denied, callers receive a MemoryCapabilityError with a clear message. The
MCP tool surfaces this as a standard error response; the agent sees that its
write was refused and why.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Default capability sets
# -----------------------------------------------------------------------------

PLATFORM_DEFAULT_CAPS: Dict[str, Any] = {
    "write_personal": True,
    "write_institutional": False,
    "write_procedural": False,
    "read_scope": ["own", "about_shared_users", "institutional"],
    "verification_queue": False,
}

# Final-fallback slug sets — used only when admin's
# `settings.memory.institutional_write_default_roles` /
# `procedural_write_default_roles` are unreadable (DB unavailable, admin
# ecosystem missing, or fields not yet seeded). Kept minimal and platform-
# generic; the canonical lists live in admin/ecosystem.yaml settings and
# cascade to every other ecosystem unless overridden.
_FALLBACK_INSTITUTIONAL_WRITE_ROLES: frozenset = frozenset({"admin", "admin-agent"})
_FALLBACK_PROCEDURAL_WRITE_ROLES: frozenset = frozenset({"admin", "admin-agent"})


# Module-level cache for the platform-default role lists. Avoids hitting
# the DB on every memory write. Invalidated on process restart.
_role_defaults_cache: Optional[Dict[str, frozenset]] = None


def _load_platform_role_defaults(db: Session) -> Dict[str, frozenset]:
    """Read the platform-default role lists from admin.settings.memory.

    Returns a dict with `institutional` and `procedural` keys, each a
    frozenset of agent slugs that get the corresponding write capability
    by default. Cached across calls.
    """
    global _role_defaults_cache
    if _role_defaults_cache is not None:
        return _role_defaults_cache

    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.models import Ecosystem

        admin = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()
        if admin and isinstance(admin.settings, dict):
            mem = admin.settings.get("memory") or {}
            if isinstance(mem, dict):
                inst = mem.get("institutional_write_default_roles") or []
                proc = mem.get("procedural_write_default_roles") or []
                if isinstance(inst, list) and isinstance(proc, list):
                    _role_defaults_cache = {
                        "institutional": frozenset(
                            s for s in inst if isinstance(s, str) and s.strip()
                        ),
                        "procedural": frozenset(
                            s for s in proc if isinstance(s, str) and s.strip()
                        ),
                    }
                    return _role_defaults_cache
    except Exception as e:  # noqa: BLE001
        logger.debug("Could not load platform role defaults from admin: %s", e)

    # Fallback if admin's settings aren't available.
    _role_defaults_cache = {
        "institutional": _FALLBACK_INSTITUTIONAL_WRITE_ROLES,
        "procedural": _FALLBACK_PROCEDURAL_WRITE_ROLES,
    }
    return _role_defaults_cache


def _reset_role_defaults_cache() -> None:
    """Clear the role-defaults cache. Call after seeding admin settings."""
    global _role_defaults_cache
    _role_defaults_cache = None


class MemoryCapabilityError(PermissionError):
    """Raised when an agent attempts a memory write it is not authorized for."""


# -----------------------------------------------------------------------------
# Resolution
# -----------------------------------------------------------------------------

def _agent_slug(agent) -> str:
    """Best-effort slug lookup for an Agent model, tolerant of fields."""
    for attr in ("slug", "name", "role", "agent_type"):
        val = getattr(agent, attr, None)
        if val:
            return str(val).lower().replace(" ", "-")
    return ""


def resolve_memory_capabilities(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
) -> Dict[str, Any]:
    """
    Compute the effective memory capability block for an agent.

    Returns a dict matching PLATFORM_DEFAULT_CAPS' shape. Never raises — callers
    get the safe default on any error.
    """
    try:
        from modules.models import Agent, Ecosystem

        caps = dict(PLATFORM_DEFAULT_CAPS)

        agent = db.query(Agent).filter(
            Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id
        ).first()
        if not agent:
            return caps

        slug = _agent_slug(agent)

        # 3. Role heuristic. Match by prefix so that test fixtures can append
        # a uuid suffix to slugs (avoiding the global UNIQUE constraint on
        # agents.slug) while still benefiting from the heuristic. Split on
        # `-` and check whether the role token appears as the leading
        # component(s) — avoids false positives where some unrelated slug
        # happens to contain "admin" as a substring.
        def _slug_matches(candidate: str, role_set) -> bool:
            parts = candidate.split("-")
            for n in range(min(len(parts), 3), 0, -1):
                prefix = "-".join(parts[:n])
                if prefix in role_set:
                    return True
            return False

        role_defaults = _load_platform_role_defaults(db)
        if _slug_matches(slug, role_defaults["institutional"]):
            caps["write_institutional"] = True
        if _slug_matches(slug, role_defaults["procedural"]):
            caps["write_procedural"] = True

        # 2. Ecosystem-level per-agent map.
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if eco and isinstance(eco.settings, dict):
            mem_cfg = (eco.settings or {}).get("memory") or {}
            eco_agent_caps = (mem_cfg.get("agent_capabilities") or {}).get(slug)
            if isinstance(eco_agent_caps, dict):
                caps.update({k: v for k, v in eco_agent_caps.items() if k in caps})

        # 1. Agent-level override (highest priority).
        if isinstance(getattr(agent, "settings", None), dict):
            agent_mem = (agent.settings or {}).get("memory")
            if isinstance(agent_mem, dict):
                caps.update({k: v for k, v in agent_mem.items() if k in caps})

        return caps

    except Exception as e:  # noqa: BLE001
        logger.debug(
            "resolve_memory_capabilities failed for agent=%s eco=%s: %s",
            agent_id, ecosystem_id, e,
        )
        return dict(PLATFORM_DEFAULT_CAPS)


# -----------------------------------------------------------------------------
# Enforcement
# -----------------------------------------------------------------------------

def enforce_write_capability(
    db: Session,
    *,
    ecosystem_id: int,
    agent_id: Optional[int],
    requested_capability: str,
) -> Dict[str, Any]:
    """
    Check whether the given agent may perform the requested write.

    Args:
        db: DB session.
        ecosystem_id: Tenant.
        agent_id: Acting agent. If None (e.g., user-initiated writes via admin
            UI), all capabilities are allowed — the caller is responsible for
            auth.
        requested_capability: one of {'personal', 'institutional', 'procedural'}.

    Raises:
        MemoryCapabilityError if the capability is denied.

    Returns:
        The resolved caps dict (for logging / response metadata).
    """
    if agent_id is None:
        return dict(PLATFORM_DEFAULT_CAPS, write_institutional=True, write_procedural=True)

    requested = (requested_capability or "personal").lower()
    caps = resolve_memory_capabilities(db, ecosystem_id, agent_id)

    if requested == "personal":
        if caps.get("write_personal", True):
            return caps
        raise MemoryCapabilityError(
            f"Agent {agent_id} is not permitted to write personal memories "
            f"(ecosystem {ecosystem_id})."
        )
    if requested == "institutional":
        if caps.get("write_institutional", False):
            return caps
        raise MemoryCapabilityError(
            f"Agent {agent_id} is not permitted to write institutional memories. "
            f"Set agent.settings.memory.write_institutional = true, or grant via "
            f"ecosystem.settings.memory.agent_capabilities."
        )
    if requested == "procedural":
        if caps.get("write_procedural", False):
            return caps
        raise MemoryCapabilityError(
            f"Agent {agent_id} is not permitted to write procedural memories."
        )

    raise MemoryCapabilityError(f"Unknown requested_capability: {requested_capability!r}")


def infer_requested_capability(
    *,
    is_institutional: bool = False,
    memory_type: Optional[str] = None,
) -> str:
    """Convert save-call arguments into a single capability label."""
    if is_institutional:
        return "institutional"
    if memory_type and "procedural" in str(memory_type).lower():
        return "procedural"
    return "personal"
