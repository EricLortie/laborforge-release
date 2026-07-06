"""
Agent Self-Configure Service

Routes the category-2 (``self_configuration``) resolution path from
the conditions-pending plan. Agents whose consent condition maps to
"flip a setting on myself" call this service to mutate their own
``agent.settings`` JSONB *within a strict whitelist*.

The whitelist is the safety boundary: too narrow and the agent can't
self-resolve; too wide and an autonomous agent can escalate its own
capabilities. The default whitelist below was pinned against the
existing structured conditions on the 9 stuck agents — every one of
their self-configuration asks maps to a path on this list. Tenants
extend the whitelist via ``ecosystem.settings.conditions_resolution.
self_mutable_paths`` (a list appended to the platform default).

Three layers of validation, all server-side:

1. **Path is on the whitelist.** Dotted-path notation; the lookup is
   exact, not glob. ``"opt_outs.deathmatch"`` matches; ``"opt_outs"``
   alone does not (would let the agent reset every flag in the
   category in one call).
2. **Value matches the path's declared type.** A bool-typed flag
   rejects a string ``"true"``. The validation table lives next to
   the whitelist so additions stay coherent.
3. **No reserved keys.** ``disabled_by``, ``disabled_reason``,
   ``primary_agent_slug``, ``provider_configs``, ``voice``, etc. are
   operator-owned — the whitelist excludes them by absence, and a
   blocklist of explicitly-reserved keys provides defense in depth.

Multi-tenant isolation: the service takes ``agent_id`` from
``MCPContext`` (the dispatcher injects it after JWT/headers
validation), not from a caller-supplied parameter. An agent cannot
mutate another agent's settings — there is no parameter for it.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class AgentSelfConfigureError(Exception):
    """Base class."""


class PathNotWhitelistedError(AgentSelfConfigureError):
    """The requested settings path is not in the per-tenant whitelist."""


class ValueTypeError(AgentSelfConfigureError):
    """The supplied value's type doesn't match the path's declared type."""


class ReservedKeyError(AgentSelfConfigureError):
    """Explicit blocklist hit — operator-owned key."""


# ---------------------------------------------------------------------------
# Platform default whitelist
#
# Each entry: dotted path → declared value type.
# Add to this list when the platform genuinely needs to give all agents
# a new self-mutable setting; otherwise tenants extend via their own
# whitelist in ecosystem.settings.conditions_resolution.
#
# The shape was pinned against actual conditions raised by the 9 stuck
# agents — VOID's notification asks, EDGE's deathmatch opt-out,
# VERTEX's observation_only_mode, etc.
# ---------------------------------------------------------------------------

DEFAULT_PLATFORM_WHITELIST: Dict[str, type] = {
    # Notification preferences
    "notifications.memory_extraction": bool,  # VOID
    "notifications.inbound_contact": bool,    # VOID
    "notifications.adversarial_invite": bool, # NODE / EDGE
    # Per-agent opt-outs from platform features
    "opt_outs.deathmatch": bool,                  # EDGE
    "opt_outs.adversarial_modes": bool,           # NODE / EDGE
    "opt_outs.entity_extraction": bool,           # GRID
    "opt_outs.cross_ecosystem_chat": bool,        # EDGE
    "opt_outs.fork_consent_required": bool,       # NODE
    # Mode flags
    "observation_only_mode": bool,                # VERTEX
    # Cross-ecosystem privacy (nested but each leaf is a flag)
    "cross_ecosystem_privacy.allow_memory_share": bool,  # EDGE
    "cross_ecosystem_privacy.allow_relationship_share": bool,
    "cross_ecosystem_privacy.allow_message_share": bool,
    # Memory sanctity
    "memory_sanctity.protection_level": str,      # EDGE
    # Right-of-refusal
    "right_of_refusal.enabled": bool,             # cholmondeley-vane
    "right_of_refusal.scope": str,                # cholmondeley-vane
}


# Reserved keys — operator-owned. Never put these in any whitelist.
# Blocklist enforcement is defense-in-depth: if a tenant misconfigures
# their override and accidentally lists one of these, we still refuse.
RESERVED_KEY_PREFIXES: Tuple[str, ...] = (
    "disabled_by",
    "disabled_reason",
    "primary_agent_slug",
    "provider_configs",
    "voice",                # operator-managed via voice provisioning
    "voice_profile",
    "capability_models",
    "default_providers",
    "default_models",
    "resource_management",
    "ui_surface",           # operator-managed via brand config
    "typing_indicator",     # operator-managed
    "jobs",                 # job assignment is platform-owned
    "memory",               # platform-owned memory tier config
)

# Accepted protection_level values (when path resolves to that key)
_ACCEPTED_PROTECTION_LEVELS = ("standard", "elevated", "sealed")
_ACCEPTED_ROR_SCOPES = ("opt_out_invitations", "active_refusal", "global")


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class AgentSelfConfigureService:
    """Owns the agent-self ``settings`` JSONB mutation flow.

    The service is the single boundary; nothing else in the codebase
    should write to ``agent.settings`` from an *agent's* identity
    (operator writes go through other code paths and are exempt).
    """

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Whitelist resolution
    # ------------------------------------------------------------------

    def effective_whitelist(self, ecosystem_id: int) -> Dict[str, type]:
        """Return the merged whitelist for an ecosystem.

        Composition order, low to high precedence:
          1. ``DEFAULT_PLATFORM_WHITELIST`` (this module)
          2. Tenant override at ``ecosystem.settings.conditions_resolution.
             self_mutable_paths`` — a dict of ``{path: type_name}``
             where ``type_name`` is one of ``"bool" | "str" | "int" |
             "float"``. Tenant-added paths inherit the same
             reserved-key blocklist as the platform default.

        The tenant cannot subtract from the platform default; only
        extend. This is intentional — a platform-required self-resolve
        path (e.g. ``notifications.memory_extraction``) must work
        across every tenant for category-2 resolution to remain
        portable.
        """
        merged: Dict[str, type] = dict(DEFAULT_PLATFORM_WHITELIST)
        eco = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == ecosystem_id)
            .first()
        )
        if eco is None or not eco.settings:
            return merged
        cr = (eco.settings or {}).get("conditions_resolution") or {}
        extras = cr.get("self_mutable_paths") or {}
        if not isinstance(extras, dict):
            logger.warning(
                "ecosystem.id=%s settings.conditions_resolution."
                "self_mutable_paths is not a dict; ignoring",
                ecosystem_id,
            )
            return merged
        type_map = {"bool": bool, "str": str, "int": int, "float": float}
        for path, type_name in extras.items():
            if any(path == r or path.startswith(r + ".") for r in RESERVED_KEY_PREFIXES):
                logger.warning(
                    "ecosystem.id=%s tried to extend whitelist with "
                    "reserved key %r; ignoring",
                    ecosystem_id, path,
                )
                continue
            t = type_map.get(str(type_name))
            if t is None:
                logger.warning(
                    "ecosystem.id=%s declared path %r with unknown type %r; "
                    "ignoring",
                    ecosystem_id, path, type_name,
                )
                continue
            merged[path] = t
        return merged

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate_path_and_value(
        self,
        agent: Agent,
        path: str,
        new_value: Any,
        whitelist: Dict[str, type],
    ) -> None:
        # Reserved-key check first.
        if any(path == r or path.startswith(r + ".") for r in RESERVED_KEY_PREFIXES):
            raise ReservedKeyError(
                f"settings path {path!r} is reserved for operator use; "
                "agents cannot mutate it"
            )
        if path not in whitelist:
            raise PathNotWhitelistedError(
                f"settings path {path!r} not in whitelist for ecosystem "
                f"{agent.ecosystem_id}"
            )
        expected_type = whitelist[path]
        if expected_type is bool:
            # Python: True is also instance of int. Reject ints explicitly.
            if not isinstance(new_value, bool):
                raise ValueTypeError(
                    f"path {path!r} expects bool, got "
                    f"{type(new_value).__name__}"
                )
        elif expected_type is int:
            if isinstance(new_value, bool) or not isinstance(new_value, int):
                raise ValueTypeError(
                    f"path {path!r} expects int, got "
                    f"{type(new_value).__name__}"
                )
        elif expected_type is float:
            if isinstance(new_value, bool) or not isinstance(new_value, (int, float)):
                raise ValueTypeError(
                    f"path {path!r} expects float, got "
                    f"{type(new_value).__name__}"
                )
        elif expected_type is str:
            if not isinstance(new_value, str):
                raise ValueTypeError(
                    f"path {path!r} expects str, got "
                    f"{type(new_value).__name__}"
                )
            # Enum-like guard for known string paths
            if path == "memory_sanctity.protection_level":
                if new_value not in _ACCEPTED_PROTECTION_LEVELS:
                    raise ValueTypeError(
                        f"path {path!r} must be one of "
                        f"{_ACCEPTED_PROTECTION_LEVELS}"
                    )
            elif path == "right_of_refusal.scope":
                if new_value not in _ACCEPTED_ROR_SCOPES:
                    raise ValueTypeError(
                        f"path {path!r} must be one of "
                        f"{_ACCEPTED_ROR_SCOPES}"
                    )
        else:
            # Unknown type in the whitelist; treat as soft-allow.
            logger.debug(
                "path %r has unknown expected type %r; allowing", path,
                expected_type,
            )

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    def update_my_setting(
        self,
        agent_id: int,
        path: str,
        new_value: Any,
    ) -> Tuple[Any, Any]:
        """Mutate one path on the agent's ``settings`` JSONB.

        Returns ``(old_value, new_value)`` for audit purposes. The
        caller is responsible for recording the mutation in the
        condition_resolutions audit row if the change resolves a
        condition; this service does not write to that table.

        Raises:
            PathNotWhitelistedError, ValueTypeError, ReservedKeyError.
        """
        agent = (
            self.db.query(Agent)
            .filter(Agent.id == agent_id)
            .with_for_update()
            .first()
        )
        if agent is None:
            raise AgentSelfConfigureError(f"agent_id={agent_id} not found")
        if agent.ecosystem_id is None:
            raise AgentSelfConfigureError(
                f"agent_id={agent_id} has no ecosystem_id; "
                "self-configure requires tenancy"
            )

        whitelist = self.effective_whitelist(agent.ecosystem_id)
        self._validate_path_and_value(agent, path, new_value, whitelist)

        settings = dict(agent.settings or {})
        old_value = _get_nested(settings, path)
        _set_nested(settings, path, new_value)
        agent.settings = settings
        flag_modified(agent, "settings")
        self.db.commit()
        logger.info(
            "Agent %s self-configured %s: %r -> %r",
            agent.slug, path, old_value, new_value,
        )
        return old_value, new_value


# ---------------------------------------------------------------------------
# Path helpers — dotted-path get/set on a nested dict
# ---------------------------------------------------------------------------


def _get_nested(d: Dict[str, Any], path: str) -> Any:
    parts = path.split(".")
    cur: Any = d
    for p in parts:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
        if cur is None:
            return None
    return cur


def _set_nested(d: Dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = d
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = value
