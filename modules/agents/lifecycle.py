"""
Agent lifecycle and archiving helpers.

Phase 1 restriction source of truth:
- Explicit allowlists in Agent.lifecycle_restrictions:
  - allowed_tools (supports wildcard/prefix patterns at runtime)
  - allowed_job_categories
"""

from __future__ import annotations

import fnmatch
import logging
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)
# Dedicated degradation logger for high-visibility alerts
degradation_logger = logging.getLogger("laborforge.degradation")


DEFAULT_LIFECYCLE_RESTRICTIONS: Dict[str, Any] = {
    "allowed_capabilities": [
        "social_interaction",
        "communication",
        "relationship_building",
        "community_engagement",
    ],
    # IMPORTANT: tools are runtime-injected; these are allowlist patterns, not guarantees.
    # We prefer namespaced MCP tool names (mcp__<server>__<tool>) with prefix wildcards.
    "allowed_tools": [
        "mcp__social__*",
        "mcp__communication__*",
        # Discovery-only collaboration tools (safe, read-oriented)
        "mcp__collaboration__discover_agents_by_capability",
        "mcp__collaboration__discover_agents_by_role",
        "mcp__collaboration__list_ecosystem_agents",
        "mcp__collaboration__get_agent_details",
    ],
    "allowed_job_categories": ["communication", "social"],
    "restriction_reason": "Agent lifecycle archiving period - social and communication activities only",
}


def default_lifecycle_restrictions() -> Dict[str, Any]:
    return deepcopy(DEFAULT_LIFECYCLE_RESTRICTIONS)


def compute_expires_at(*, now: datetime, days_until_expiration: int) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now + timedelta(days=int(days_until_expiration))


def apply_flag_archiving(
    *,
    agent: Any,
    now: datetime,
    days_until_expiration: int,
    restrictions: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Mutates an Agent ORM instance into archiving state.
    """
    agent.lifecycle_enabled = True
    agent.lifecycle_status = "archiving"
    agent.archived_flag_set_at = now
    agent.expires_at = compute_expires_at(now=now, days_until_expiration=days_until_expiration)
    agent.lifecycle_restrictions = restrictions if restrictions is not None else default_lifecycle_restrictions()


def apply_cancel_archiving(*, agent: Any) -> None:
    agent.lifecycle_status = "active"
    agent.archived_flag_set_at = None
    agent.expires_at = None
    agent.lifecycle_restrictions = {}


def apply_archive_now(*, agent: Any, now: datetime) -> None:
    """Archive an agent immediately, disabling it from all activity."""
    agent.lifecycle_status = "archived"
    agent.archived_at = now
    agent.enabled = False

    # HIGH VISIBILITY: Log archival with agent context
    agent_name = getattr(agent, 'name', 'unknown')
    agent_id = getattr(agent, 'id', 'unknown')
    ecosystem_id = getattr(agent, 'ecosystem_id', 'unknown')

    alert_msg = (
        f"[AGENT ARCHIVED] Agent '{agent_name}' (ID: {agent_id}, "
        f"ecosystem_id: {ecosystem_id}) has been ARCHIVED and DISABLED via lifecycle management."
    )
    logger.warning(f"LIFECYCLE: {alert_msg}")
    degradation_logger.warning(alert_msg)


def is_tool_allowed(*, tool_name: str, allowed: Optional[list]) -> bool:
    """
    Match tool names against an allowlist.

    Supported patterns (glob via fnmatch):
    - \"*\"                         => allow all
    - \"prefix*\"                   => prefix match (e.g., \"mcp__social__*\")
    - \"mcp__*__get_*\"             => interior wildcard — lets a behavioral mode
                                       allowlist span every MCP server (e.g. \"any
                                       server's read tools\"), so a mode generalizes
                                       across tenant agents instead of naming one
                                       agent's servers.
    - \"exact_name\"                => exact match
    - \"base_tool\"                 => matches MCP names ending in \"__base_tool\"
                                       (compat shorthand; literal patterns only)
    """
    if not tool_name:
        return False
    if not isinstance(allowed, list) or not allowed:
        return False

    for raw in allowed:
        if not isinstance(raw, str):
            continue
        pat = raw.strip()
        if not pat:
            continue
        # Glob match (fnmatch) subsumes the previous \"*\", \"prefix*\", and exact
        # rules AND adds interior wildcards like \"mcp__*__get_*\". Existing
        # lifecycle / agent allowlists keep matching unchanged.
        if fnmatch.fnmatchcase(tool_name, pat):
            return True
        # Compat: a bare, wildcard-free pattern matches an MCP name by last
        # segment (authoring shorthand, e.g. \"create_post\" matches
        # \"mcp__social__create_post\").
        if "*" not in pat and "__" in tool_name and "__" not in pat:
            if tool_name.endswith(f"__{pat}"):
                return True
    return False


def validate_agent_execution(*, agent: Any, now: Optional[datetime] = None) -> None:
    """
    Validate agent can execute a turn.
    Raises ValueError with a human-readable message on failure.
    """
    if not agent:
        raise ValueError("Agent not found")

    if getattr(agent, "lifecycle_status", None) == "archived":
        raise ValueError("Agent is archived and cannot execute")

    if getattr(agent, "enabled", True) is False:
        raise ValueError("Agent is disabled and cannot execute")

    status = getattr(agent, "lifecycle_status", None)
    expires_at = getattr(agent, "expires_at", None)
    if status == "archiving" and expires_at:
        now_dt = now or datetime.now(timezone.utc)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        if expires_at <= now_dt:
            raise ValueError("Agent has expired and cannot execute")

