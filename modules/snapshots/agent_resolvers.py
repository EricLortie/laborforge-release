"""Resolvers that compute an agent's effective runtime values.

The Agent ORM stores raw user-supplied values (e.g. `agent.model` can be NULL,
`agent.tools` can be an empty list). What an agent ACTUALLY runs with is
computed by walking ecosystem → admin → defaults cascades and by intersecting
with the MCP tool surface that's seeded in the current environment.

These resolvers wrap the existing cascade functions so AgentSnapshot has one
place to call into; they do NOT reinvent the cascades. Where a real cascade
already exists (model via `UnifiedModelResolver`, tool policy via
`compute_effective_tool_policy`, memory/voice via `CascadingConfigManager`),
the resolver wraps that. Where no cascade exists yet (capabilities), the
resolver passes the raw value through and documents the gap so a future
ecosystem-level cascade has a clear hook point.

All resolvers are designed to be FAIL-SOFT: if the underlying cascade raises
(e.g. provider config missing, MCP discovery unavailable), the resolver
returns a Resolved* with `source='unresolved'` (or equivalent) and an error
string instead of propagating. Snapshot construction must never fail because
one resolver is broken — the snapshot is meant to describe an agent's state,
including the state of being mid-misconfigured.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedTools:
    """An agent's effective MCP tool surface, computed at snapshot time."""

    raw_allowlist: List[str]
    """The stored `agent.tools` value (or empty list if unset)."""

    effective_policy: List[str]
    """The resolved allowlist after applying ecosystem defaults, job stack,
    and agent overrides. Output of `compute_effective_tool_policy`. May
    contain the wildcard `'*'`."""

    fallback_to_all: bool
    """Whether the policy permits falling back to all discovered tools when
    the allowlist is empty or matches zero discovered tools."""

    discovered: List[str]
    """The set of tool names that MCP discovery surfaces for this agent in
    this ecosystem. Reflects the seeded MCP environment profile."""

    surface: List[str]
    """The actual runnable tool surface — the intersection of effective
    policy and discovery, expanded for the wildcard case."""

    error: Optional[str] = None
    """If resolution failed at any step, the error message. `surface` will
    fall back to `raw_allowlist` in that case so the snapshot still has
    something to render."""

    @property
    def has_wildcard(self) -> bool:
        return "*" in self.effective_policy


@dataclass(frozen=True)
class ResolvedCapabilities:
    """An agent's effective capability set.

    Today this is a pure passthrough: there is NO ecosystem/admin cascade for
    `agent.capabilities` in the current schema (verified during the snapshot
    audit). The resolver exists so when that cascade is added, every consumer
    that reads through the snapshot picks it up without code changes.
    """

    raw: List[str]
    effective: List[str]
    cascade_applied: bool = False
    """Will flip to True when the (future) ecosystem capability cascade
    lands and contributes additional capabilities."""


@dataclass(frozen=True)
class ResolvedAccessPolicy:
    """An agent's effective access/interaction policies.

    Only `access_level` has an `'inherit'` sentinel in the agent schema; the
    other policy fields are concrete enums per the CHECK constraints on the
    Agent table. The resolver still bundles them all so consumers have one
    place to read policy state from.
    """

    access_level: str
    access_level_source: str  # 'agent' | 'ecosystem' | 'default'
    chat_policy: str
    fork_policy: str
    embed_policy: str
    chat_rate_limits: Dict[str, int] = field(default_factory=dict)


class AgentToolResolver:
    """Resolves the agent's effective MCP tool surface.

    Wraps `compute_effective_tool_policy` (policy allowlist + fallback flag)
    and `get_tools_for_agent` from MCP discovery (what's actually available).
    The intersection of the two is the agent's real runnable tool surface.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def resolve(
        self,
        agent: Agent,
        *,
        ecosystem_id: Optional[int] = None,
    ) -> ResolvedTools:
        raw_allowlist = list(agent.tools or [])
        target_eco = ecosystem_id if ecosystem_id is not None else agent.ecosystem_id

        try:
            from modules.tools.effective_tool_policy import compute_effective_tool_policy

            effective_policy, fallback_to_all = compute_effective_tool_policy(
                self.db,
                agent=agent,
                conversation=None,
            )
        except Exception as exc:
            logger.debug(
                "[SNAPSHOT] AgentToolResolver: effective_tool_policy failed for agent %s: %s",
                getattr(agent, "id", "?"),
                exc,
            )
            return ResolvedTools(
                raw_allowlist=raw_allowlist,
                effective_policy=raw_allowlist,
                fallback_to_all=False,
                discovered=[],
                surface=raw_allowlist,
                error=f"effective_tool_policy: {exc}",
            )

        discovered: List[str] = []
        try:
            from modules.mcp.tool_discovery import get_tool_discovery_service

            discovery = get_tool_discovery_service()
            if target_eco is not None and getattr(agent, "id", None) is not None:
                raw_discovered = discovery.get_tools_for_agent(
                    agent_id=int(agent.id),
                    ecosystem_id=int(target_eco),
                )
                discovered = sorted(
                    str(t.get("name", "")).strip()
                    for t in (raw_discovered or [])
                    if str(t.get("name", "")).strip()
                )
        except Exception as exc:
            logger.debug(
                "[SNAPSHOT] AgentToolResolver: MCP discovery failed for agent %s: %s",
                getattr(agent, "id", "?"),
                exc,
            )
            return ResolvedTools(
                raw_allowlist=raw_allowlist,
                effective_policy=effective_policy,
                fallback_to_all=fallback_to_all,
                discovered=[],
                surface=effective_policy,
                error=f"mcp_discovery: {exc}",
            )

        if "*" in effective_policy:
            surface = list(discovered)
        elif effective_policy:
            discovered_set = set(discovered)
            surface = [t for t in effective_policy if t in discovered_set]
            if not surface and fallback_to_all:
                surface = list(discovered)
        else:
            surface = list(discovered) if fallback_to_all else []

        return ResolvedTools(
            raw_allowlist=raw_allowlist,
            effective_policy=list(effective_policy),
            fallback_to_all=bool(fallback_to_all),
            discovered=discovered,
            surface=surface,
        )


class AgentCapabilityResolver:
    """Resolves the agent's effective capability set.

    Passthrough today — the audit found no ecosystem/admin cascade for
    capabilities in the current schema. The resolver exists so the snapshot
    has a stable hook the cascade can plug into later without touching
    every consumer.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def resolve(self, agent: Agent) -> ResolvedCapabilities:
        raw = list(agent.capabilities or [])
        return ResolvedCapabilities(
            raw=raw,
            effective=raw,
            cascade_applied=False,
        )


class AgentPolicyResolver:
    """Resolves agent access/chat/fork/embed policies.

    Only `access_level` carries an `'inherit'` sentinel that walks to the
    ecosystem. The other policy columns are concrete enums per the Agent
    CHECK constraints. The resolver still bundles them all so consumers
    have one entry point for policy state.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def resolve(self, agent: Agent) -> ResolvedAccessPolicy:
        access_level = getattr(agent, "access_level", "inherit") or "inherit"
        source = "agent"

        if access_level == "inherit":
            ecosystem = self._load_ecosystem(agent.ecosystem_id)
            if ecosystem is not None:
                access_level = getattr(ecosystem, "access_level", None) or "private"
                source = "ecosystem"
            else:
                access_level = "private"
                source = "default"

        rate_limits = getattr(agent, "chat_rate_limits", None) or {}
        if not isinstance(rate_limits, dict):
            rate_limits = {}

        return ResolvedAccessPolicy(
            access_level=access_level,
            access_level_source=source,
            chat_policy=getattr(agent, "chat_policy", "disabled") or "disabled",
            fork_policy=getattr(agent, "fork_policy", "disabled") or "disabled",
            embed_policy=getattr(agent, "embed_policy", "disabled") or "disabled",
            chat_rate_limits=dict(rate_limits),
        )

    def _load_ecosystem(self, ecosystem_id: Optional[int]) -> Optional[Ecosystem]:
        if ecosystem_id is None:
            return None
        try:
            return self.db.get(Ecosystem, int(ecosystem_id))
        except Exception as exc:
            logger.debug(
                "[SNAPSHOT] AgentPolicyResolver: ecosystem load failed for id=%s: %s",
                ecosystem_id,
                exc,
            )
            return None


__all__ = [
    "AgentToolResolver",
    "AgentCapabilityResolver",
    "AgentPolicyResolver",
    "ResolvedTools",
    "ResolvedCapabilities",
    "ResolvedAccessPolicy",
]
