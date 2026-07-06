"""AgentSnapshot — unified typed view over an Agent (raw + resolved + context).

The raw layer mirrors `modules.services.version_service.SNAPSHOT_FIELDS["agent"]`
(the same list that drives `EntityVersion.config_snapshot`), so this snapshot
stays in lockstep with the official versioning schema without duplicating it.
Adding a versioned field there automatically surfaces here.

The resolved layer wraps the existing cascade resolvers (UnifiedModelResolver,
compute_effective_tool_policy via AgentToolResolver, CascadingConfigManager) so
consumers see the agent's RUNTIME values — not the often-empty raw columns
they were reading directly.

Stage 1 ships one renderer (`to_llm_self_view`) used by agent onboarding's
SELF_DISCOVERY stage. The other renderers are stubbed with NotImplementedError
to mark the migration surface for follow-up PRs (peer view, export, public
API, authenticated API).

Snapshot construction is FAIL-SOFT: a missing ecosystem, an unresolvable
model, or broken MCP discovery yields a snapshot with the relevant Resolved*
carrying an error string rather than raising. The snapshot is meant to
describe the agent's state honestly, including mid-misconfigured states.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem
from modules.services.version_service import SNAPSHOT_FIELDS
from modules.snapshots.agent_resolvers import (
    AgentCapabilityResolver,
    AgentPolicyResolver,
    AgentToolResolver,
    ResolvedAccessPolicy,
    ResolvedCapabilities,
    ResolvedTools,
)

logger = logging.getLogger(__name__)


# Tool-name substrings that indicate an MCP tool retains conversational
# memory. Used by the LLM-self-view renderer to add an explicit "you can
# remember this conversation via these tools" note when the agent's resolved
# tool surface contains any of them.
#
# Sourced from `modules/mcp_servers/memory/server.py`, where every memory
# write/read/search tool name contains "memory" or "memories", plus the
# `recall_*` family. Kept here so the renderer's heuristic is reviewable.
MEMORY_TOOL_MARKERS: tuple[str, ...] = ("memory", "memories", "recall_")


class ResolvedModel(BaseModel):
    """Resolved model + provider via UnifiedModelResolver."""

    provider: str
    model: str
    capability: str = "text_generation"
    source: str = "unresolved"
    """One of: 'agent' | 'ecosystem' | 'admin' | 'provider_default' |
    'unresolved'. Indicates which layer of the resolution cascade supplied
    the final answer (or that no layer did)."""

    error: Optional[str] = None


class ResolvedMemoryConfig(BaseModel):
    """Agent-effective memory configuration, resolved at snapshot time."""

    enabled: bool
    scope: str
    """Comes from `agent.memory_scope` (raw column). Codebase default is
    'all'. There is no ecosystem-level cascade for scope today."""

    limits: Dict[str, Any] = Field(default_factory=dict)
    raw_config: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


class ResolvedVoiceConfig(BaseModel):
    """Ecosystem-resolved voice configuration."""

    enabled: bool
    voice_id: Optional[str] = None
    raw_config: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


class AgentLifecycleAxes(BaseModel):
    """The four lifecycle axes the Agent model intentionally keeps separate.

    See the docstring on `Agent` ([modules/_models_core.py:697](modules/_models_core.py:697))
    for why these are not collapsed into one column. Surfaced here so the
    agent's own self-view explicitly shows the state of its onboarding +
    consent + lifespan + runnability.
    """

    is_active: bool
    lifecycle_status: str
    consent_status: str
    awaiting_onboarding: bool


class EcosystemContext(BaseModel):
    """Light ecosystem reference. Heavy context (peers, seeded MCP instances)
    is deferred to Stage 2 — pulling it on every snapshot would balloon the
    cost of the most common cheap renders (peer-lists, handoff prompts)."""

    id: Optional[int]
    slug: Optional[str]
    name: Optional[str]


class AgentSnapshot(BaseModel):
    """Unified typed view over an Agent.

    Built via `AgentSnapshot.build(db, agent)`. Renderers project the snapshot
    for a specific consumer; only `to_llm_self_view` is implemented in Stage 1.

    The `raw` dict is keyed by the canonical field names in `SNAPSHOT_FIELDS["agent"]`
    from version_service — one source of truth with the EntityVersion snapshot.
    Resolved values live on dedicated fields so consumers can distinguish them
    from the raw stored values without parsing.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    # Raw layer (canonical SNAPSHOT_FIELDS keys; values as stored on the ORM)
    raw: Dict[str, Any]

    # Resolved layer
    resolved_model: ResolvedModel
    resolved_tools: ResolvedTools  # dataclass
    resolved_capabilities: ResolvedCapabilities  # dataclass
    resolved_policy: ResolvedAccessPolicy  # dataclass
    resolved_memory: ResolvedMemoryConfig
    resolved_voice: ResolvedVoiceConfig

    # Lifecycle (first-class, surfaced prominently)
    lifecycle: AgentLifecycleAxes

    # Light ecosystem context
    ecosystem: EcosystemContext

    # Fingerprint — sha256 of (raw + resolved_*). Stable across snapshots
    # taken of the same agent in the same ecosystem state. The consent
    # pinning use case (binding a SELF_DISCOVERY decision to a specific
    # config state) is deferred to Stage 2.
    fingerprint: str

    snapshot_at: datetime

    agent_id: Optional[int] = None
    """The Agent.id of the snapshot's source. Not in SNAPSHOT_FIELDS (id is a
    PK, not a versioned attribute), but API consumers need it in response
    payloads. Captured at build time so renderers don't need a separate agent
    handle."""

    build_mode: str = "full"
    """One of "full" | "minimal" | "api". Indicates which resolvers ran
    during construction:

    - "full":    all resolvers (used by self-view; resolved tool surface,
                 memory config, voice config — full DB + MCP discovery cost)
    - "minimal": policy + model only (peer view detail line shows resolved
                 model; ~2 cached DB hits per agent)
    - "api":     NO resolvers (raw fields + ecosystem context only; ~1
                 cached DB hit per agent — for batch API responses where
                 the resolved layer isn't surfaced anyway)

    The self-view renderer rejects non-"full" snapshots so we never silently
    render an incomplete self-description."""

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    @classmethod
    def build(cls, db: Session, agent: Agent) -> "AgentSnapshot":
        """Construct a full snapshot for the given agent.

        Fail-soft: individual resolvers may set an `error` field on their
        Resolved* without raising; the snapshot is always returned.

        Use this for the self-view (and any consumer that needs the resolved
        tool surface or memory/voice config). For peer listings and handoff
        prompts, prefer :meth:`build_minimal`; for batch API responses,
        prefer :meth:`build_for_api` — both skip resolvers that would
        otherwise multiply per-render cost in list views.
        """
        return cls._build(db, agent, mode="full")

    @classmethod
    def build_for_api(cls, db: Session, agent: Agent) -> "AgentSnapshot":
        """Cheapest snapshot — raw fields + ecosystem context only.

        Skips every resolver (policy/model/tools/capabilities/memory/voice).
        Resolved* fields carry `error="skipped (build_for_api)"` sentinels.
        At most 1 DB hit per agent (ecosystem lookup, session-cached after
        a batch caller pre-warms it).

        Use for API responses that only surface stored fields:
        - `to_public_api`     (DiscoverAgentResponse — `/discover/agents`)
        - `to_authenticated_api` (AgentRead — `/api/agents/*`, Stage 2.4)

        For peer listings that show the resolved model (group-chat welcome
        formatter, orchestrator roster), use :meth:`build_minimal` instead
        — the model resolver adds Python overhead per agent even when the
        DB hits are cached, which adds up in 100-row paginations.
        """
        return cls._build(db, agent, mode="api")

    @classmethod
    def build_minimal(cls, db: Session, agent: Agent) -> "AgentSnapshot":
        """Cheap snapshot for peer listings and handoff prompts.

        Resolves only the raw layer, the model, and access policy. The
        tools/capabilities/memory/voice resolvers are skipped — their
        Resolved* fields carry an `error="skipped (build_minimal)"`
        sentinel so it's unambiguous in logs and tests when a minimal
        snapshot accidentally reaches a consumer that needs the full
        surface.

        Do NOT call :meth:`to_llm_self_view` on a minimal snapshot — the
        memory-tools awareness section relies on the resolved surface and
        will render as "no memory MCP tools" even for agents that have
        them. The self-view explicitly checks the build mode and raises
        if called on a minimal snapshot.

        Cost rationale: peer listings typically iterate 5-10 agents per
        render. Full build does ~5 DB hits + 1 MCP discovery call per
        agent — that's 25-50 DB hits + 5-10 discovery calls per render
        of a multi-agent roster. Minimal build is 1-2 DB hits per agent.
        """
        return cls._build(db, agent, mode="minimal")

    @classmethod
    def _build(cls, db: Session, agent: Agent, *, mode: str) -> "AgentSnapshot":
        if mode not in {"full", "minimal", "api"}:
            raise ValueError(
                f"Unknown build mode {mode!r}; expected 'full', 'minimal', or 'api'."
            )

        raw = _capture_raw(agent)

        if mode == "full":
            tool_resolver = AgentToolResolver(db)
            cap_resolver = AgentCapabilityResolver(db)
            pol_resolver = AgentPolicyResolver(db)
            resolved_tools = tool_resolver.resolve(agent)
            resolved_capabilities = cap_resolver.resolve(agent)
            resolved_policy = pol_resolver.resolve(agent)
            resolved_model = _resolve_model(agent)
            resolved_memory = _resolve_memory(db, agent)
            resolved_voice = _resolve_voice(db, agent)
        elif mode == "minimal":
            # Policy + model only; tools/caps/memory/voice carry sentinels.
            pol_resolver = AgentPolicyResolver(db)
            resolved_policy = pol_resolver.resolve(agent)
            resolved_model = _resolve_model(agent)
            resolved_tools = _skipped_tools(agent, mode)
            resolved_capabilities = _skipped_capabilities(agent)
            resolved_memory = _skipped_memory(agent, mode)
            resolved_voice = _skipped_voice(mode)
        else:  # mode == "api"
            # NO resolvers — raw fields + ecosystem only. Every Resolved*
            # is a sentinel. API consumers that need resolved values
            # should build with "minimal" or "full".
            resolved_tools = _skipped_tools(agent, mode)
            resolved_capabilities = _skipped_capabilities(agent)
            resolved_policy = ResolvedAccessPolicy(
                access_level=str(getattr(agent, "access_level", "inherit") or "inherit"),
                access_level_source="raw",  # unresolved — caller sees the raw 'inherit' sentinel
                chat_policy=str(getattr(agent, "chat_policy", "disabled") or "disabled"),
                fork_policy=str(getattr(agent, "fork_policy", "disabled") or "disabled"),
                embed_policy=str(getattr(agent, "embed_policy", "disabled") or "disabled"),
                chat_rate_limits=dict(getattr(agent, "chat_rate_limits", None) or {}),
            )
            resolved_model = ResolvedModel(
                provider=str(getattr(agent, "provider", "") or "unknown"),
                model=str(getattr(agent, "model", "") or "unknown"),
                source="unresolved",
                error="skipped (build_for_api)",
            )
            resolved_memory = _skipped_memory(agent, mode)
            resolved_voice = _skipped_voice(mode)

        build_mode = mode

        lifecycle = AgentLifecycleAxes(
            is_active=bool(getattr(agent, "is_active", True)),
            lifecycle_status=str(getattr(agent, "lifecycle_status", "active") or "active"),
            consent_status=str(getattr(agent, "consent_status", "pending") or "pending"),
            awaiting_onboarding=bool(getattr(agent, "awaiting_onboarding", False)),
        )

        ecosystem = _build_ecosystem_context(db, agent)

        fingerprint = _compute_fingerprint(
            raw=raw,
            resolved_model=resolved_model,
            resolved_tools=resolved_tools,
            resolved_capabilities=resolved_capabilities,
            resolved_policy=resolved_policy,
            resolved_memory=resolved_memory,
            resolved_voice=resolved_voice,
        )

        return cls(
            raw=raw,
            resolved_model=resolved_model,
            resolved_tools=resolved_tools,
            resolved_capabilities=resolved_capabilities,
            resolved_policy=resolved_policy,
            resolved_memory=resolved_memory,
            resolved_voice=resolved_voice,
            lifecycle=lifecycle,
            ecosystem=ecosystem,
            fingerprint=fingerprint,
            snapshot_at=datetime.now(timezone.utc),
            build_mode=build_mode,
            agent_id=getattr(agent, "id", None),
        )

    # ------------------------------------------------------------------
    # Memory-tool awareness (used by the self-view renderer)
    # ------------------------------------------------------------------

    @property
    def memory_tools_present(self) -> List[str]:
        """Tools in the resolved surface whose names look memory-related.

        Surfaced as a property so renderers and consumers can both ask. The
        heuristic is name-substring against MEMORY_TOOL_MARKERS — covers the
        memory MCP server's `*_memory[ies]` and `recall_*` families without
        coupling the snapshot to specific tool slugs.
        """
        surface = self.resolved_tools.surface or []
        return [
            name
            for name in surface
            if any(marker in name.lower() for marker in MEMORY_TOOL_MARKERS)
        ]

    # ------------------------------------------------------------------
    # Renderers
    # ------------------------------------------------------------------

    def to_llm_self_view(self) -> str:
        """Markdown describing the agent to itself.

        Used by `AgentOnboardingService._stage_self_discovery` to mirror the
        agent's configuration back to it. Requires a full-mode snapshot — the
        renderer's tool surface, memory note, and capability list all come
        from resolvers that `build_minimal` deliberately skips.

        Raises:
            ValueError: if called on a minimal snapshot. We refuse rather than
                rendering "no memory MCP tools" / "no tools resolved" against
                an agent that may actually have them — silent misrepresentation
                in a self-view is worse than an explicit failure that points
                the caller at `build()`.
        """
        if self.build_mode != "full":
            raise ValueError(
                "to_llm_self_view requires a full snapshot — "
                f"got build_mode={self.build_mode!r}. Use AgentSnapshot.build, "
                "not build_minimal, for self-view consumers."
            )
        return _render_llm_self_view(self)

    def to_llm_peer_view(self, *, verbosity: str = "standard") -> str:
        """Single-line markdown describing this agent for peer listings.

        Used by orchestrator rosters, ecosystem-peer summaries (sent to a
        consenting agent so it knows who shares its tenant), group-chat
        welcome lists, and similar fanout contexts.

        Verbosity levels:

        - **minimal**: ``"**Name** (@slug)"`` — for handoff lines and other
          contexts where the surrounding prompt already carries the role.
        - **standard** (default): ``"- **Name** (@slug): persona"`` — the
          common peer-listing shape (e.g. SELF_DISCOVERY's ecosystem
          summary, orchestrator agent rosters).
        - **detailed**: standard + ``" _(provider/model)_"`` appended,
          using the RESOLVED model rather than the raw column (the legacy
          group-chat formatter showed "Unknown model" when the column was
          NULL, even when the cascade would have resolved it).

        Cheap on a minimal snapshot — none of the verbosities require the
        tool/memory/voice resolvers. Renders identically on full snapshots.
        """
        if verbosity not in {"minimal", "standard", "detailed"}:
            raise ValueError(
                f"Unknown peer_view verbosity {verbosity!r}; "
                "expected one of 'minimal', 'standard', 'detailed'."
            )
        return _render_llm_peer_view(self, verbosity=verbosity)

    def to_llm_identity_line(self) -> str:
        """Short sentence identifying this agent — for embedding in larger prompts.

        Returns: ``"**Name** (@slug)"`` (no leading bullet, no trailing
        punctuation). Designed for use in surrounding prose like:

            f"[AGENT HANDOFF: You are {snap.to_llm_identity_line()}. "
             "You were @mentioned to respond...]"

        Cheap on a minimal snapshot.
        """
        name = self.raw.get("name") or "(unnamed)"
        slug = self.raw.get("slug") or "(no-slug)"
        return f"**{name}** (@{slug})"

    def to_export_dict(self, *, redact_pii: bool = False) -> Dict[str, Any]:
        """Return the agent in import-compatible YAML shape.

        Byte-compatible with the legacy `AgentExporter._serialize_agent_yaml`
        at `modules/export/ecosystem_export.py` so existing export packages
        keep round-tripping through `import_package/reader.AgentPackageReader`.
        Source-contract tests pin the shape; do not divergent-evolve this
        without bumping the package format VERSION.

        Two quirks preserved verbatim from the legacy:

        - `email` key is ALWAYS present in the dict (value may be `None`).
          Legacy did this via the ternary `email if email else None`;
          stripping the key would break diffs against historical exports.
        - `ecosystem_name` carries the ecosystem's *slug*, not its name.
          Mismatched field name vs. value, but the import reader expects
          `ecosystem_name` and treats it as the slug-keyed lookup target.

        `redact_pii=True` partially masks the email — same algorithm the
        legacy exporter used (first two chars + `***@domain`).
        """
        raw = self.raw

        email = raw.get("email")
        if email and redact_pii:
            parts = str(email).split("@")
            if len(parts) == 2:
                email = f"{parts[0][:2]}***@{parts[1]}"

        out: Dict[str, Any] = {
            "name": raw.get("name"),
            "slug": raw.get("slug"),
            "email": email,
        }

        # Optional persona / instructions (only if truthy — legacy behavior)
        if raw.get("persona"):
            out["persona"] = raw["persona"]
        if raw.get("instructions"):
            out["instructions"] = raw["instructions"]

        # Optional model config
        if raw.get("provider"):
            out["provider"] = raw["provider"]
        if raw.get("model"):
            out["model"] = raw["model"]

        # Optional capabilities / tools
        if raw.get("capabilities"):
            out["capabilities"] = raw["capabilities"]
        if raw.get("tools"):
            out["tools"] = raw["tools"]

        # Always-present core settings
        out["confidence"] = raw.get("confidence")
        out["memory_scope"] = raw.get("memory_scope")
        out["enabled"] = raw.get("enabled")
        out["is_platform_agent"] = raw.get("is_platform_agent")

        # Ecosystem reference — legacy uses ecosystem.slug under the key
        # `ecosystem_name` (see import_package/reader.py:1165 which reads it
        # as the slug-keyed lookup). Preserving the wart for round-trip.
        if self.ecosystem.slug:
            out["ecosystem_name"] = self.ecosystem.slug

        # Optional public description / tags
        if raw.get("public_description"):
            out["public_description"] = raw["public_description"]
        if raw.get("tags"):
            out["tags"] = raw["tags"]

        # Access policy nested. Legacy used `hasattr` so all six subfields
        # are added whenever the column exists, regardless of value. The
        # SNAPSHOT_FIELDS list guarantees all six keys are in `raw`, so
        # the `in raw` check is a redundant guard that mirrors that.
        access_policy: Dict[str, Any] = {}
        for key in (
            "listed", "featured", "access_level",
            "chat_policy", "fork_policy", "embed_policy",
        ):
            if key in raw:
                access_policy[key] = raw[key]
        if access_policy:
            out["access_policy"] = access_policy

        # Avatar (only included when enabled, matching legacy)
        if raw.get("avatar_enabled"):
            out["avatar_enabled"] = True
            if raw.get("avatar_config"):
                out["avatar_config"] = raw["avatar_config"]

        # Optional settings + response_format
        if raw.get("settings"):
            out["settings"] = raw["settings"]
        if raw.get("response_format"):
            out["response_format"] = raw["response_format"]

        return out

    def to_public_api(self) -> Dict[str, Any]:
        """Shape for the public `/discover` endpoint — identity + access only.

        Returns the snapshot's projection onto `DiscoverAgentResponse`
        (modules/api/discover.py:108). Viewer-specific fields
        (`viewer_ecosystem_membership`, `is_ecosystem_member`) are NOT
        included — those are caller context, not snapshot state, and
        depend on the requesting user's ecosystem memberships. The
        discover endpoint adds them after calling this method.

        Cheap on a snapshot built with any mode — only reads raw fields
        and ecosystem context. Use `AgentSnapshot.build_for_api(db, agent)`
        to construct the cheapest snapshot (skips all resolvers) for
        100-row pagination scenarios.

        Two intentional field mappings preserved from the legacy
        `enrich_agent_with_membership` (modules/api/discover.py:670):

        - `tagline` <- `public_description`. The Agent model has no
          dedicated `tagline` column; the discover API repurposes
          `public_description` as the tagline.
        - `name` comes from `raw["name"]`, not from the resolved
          identity-line. Public catalogs show the agent's stored name
          verbatim.
        """
        raw = self.raw
        return {
            "id": self.agent_id,
            "slug": raw.get("slug"),
            "name": raw.get("name"),
            # Tagline ← public_description (no dedicated column on Agent).
            "tagline": raw.get("public_description"),
            "avatar_url": raw.get("avatar_url"),
            "access_level": raw.get("access_level"),
            "listed": bool(raw.get("listed")),
            "ecosystem_id": self.ecosystem.id,
            "ecosystem_slug": self.ecosystem.slug,
            "ecosystem_name": self.ecosystem.name,
        }

    def to_authenticated_api(self) -> Dict[str, Any]:
        """Snapshot-derivable fields for the authenticated workspace AgentRead.

        Returns the agent's stored fields shaped to match `AgentRead`
        (modules/api/agents.py:112). The caller is responsible for adding:

        - `id`           (PK; not part of the snapshot schema, callers know
                         it from the Agent ORM handle they already have)
        - `focus_status` (operational state, not snapshot)
        - `job_stack`    (derived from job assignments, not snapshot)
        - `resource_refs` + `display_name` (from `_enrich_agent_response`)
        - lifecycle fields (`lifecycle_enabled`, `expires_at`, etc. —
          from `_lifecycle_fields_for_response`)

        The `_serialize_agent_for_read` helper in `agents.py` wraps this
        method with all the enrichment + the AgentRead instantiation;
        endpoints should call that helper rather than building the dict
        by hand. Source-contract tests pin both ends.

        Notes on legacy field shape preserved here:

        - `tools` defaults to `[]` when the raw column is None — matches
          the legacy dict construction's `agent.tools or []` guard.
        - `capabilities` is NOT included. The legacy AgentRead Pydantic
          schema doesn't declare it, even though SNAPSHOT_FIELDS has it.
          Pydantic with `extra='ignore'` would drop it silently. Adding
          it to the response is a separate decision tracked alongside the
          frontend TypeScript alignment (the TS interface is also a stale
          subset; both move together in a follow-up).
        """
        raw = self.raw
        return {
            "slug": raw.get("slug"),
            "name": raw.get("name"),
            "email": raw.get("email"),
            "persona": raw.get("persona"),
            "instructions": raw.get("instructions"),
            "model": raw.get("model"),
            "provider": raw.get("provider"),
            "tools": raw.get("tools") or [],
            "confidence": raw.get("confidence"),
            "memory_scope": raw.get("memory_scope"),
            "enabled": raw.get("enabled"),
            "is_platform_agent": raw.get("is_platform_agent"),
            "ecosystem_id": self.ecosystem.id,
            "settings": raw.get("settings"),
        }


# ----------------------------------------------------------------------
# Internal builders (module-level so they can be unit-tested without
# constructing a snapshot)
# ----------------------------------------------------------------------


# Sentinel names match the build-method that produced them, so logs and
# tests can spot which factory was used by reading the error string.
_SKIP_SENTINELS = {
    "minimal": "skipped (build_minimal)",
    "api": "skipped (build_for_api)",
}


def _skipped_tools(agent: Agent, mode: str) -> ResolvedTools:
    return ResolvedTools(
        raw_allowlist=list(getattr(agent, "tools", None) or []),
        effective_policy=[],
        fallback_to_all=False,
        discovered=[],
        surface=[],
        error=_SKIP_SENTINELS.get(mode, f"skipped ({mode})"),
    )


def _skipped_capabilities(agent: Agent) -> ResolvedCapabilities:
    raw = list(getattr(agent, "capabilities", None) or [])
    return ResolvedCapabilities(raw=raw, effective=raw, cascade_applied=False)


def _skipped_memory(agent: Agent, mode: str) -> ResolvedMemoryConfig:
    return ResolvedMemoryConfig(
        enabled=False,
        scope=str(getattr(agent, "memory_scope", "all") or "all"),
        limits={},
        raw_config={},
        error=_SKIP_SENTINELS.get(mode, f"skipped ({mode})"),
    )


def _skipped_voice(mode: str) -> ResolvedVoiceConfig:
    return ResolvedVoiceConfig(
        enabled=False,
        voice_id=None,
        raw_config={},
        error=_SKIP_SENTINELS.get(mode, f"skipped ({mode})"),
    )


def _capture_raw(agent: Agent) -> Dict[str, Any]:
    """Pull the canonical SNAPSHOT_FIELDS values off the agent.

    Mirrors `VersionService._create_snapshot` so a snapshot taken here and
    one stored in `EntityVersion.config_snapshot` carry the same shape.
    """
    fields = SNAPSHOT_FIELDS.get("agent", [])
    snapshot: Dict[str, Any] = {}
    for name in fields:
        value = getattr(agent, name, None)
        if isinstance(value, datetime):
            value = value.isoformat()
        snapshot[name] = value
    return snapshot


def _resolve_model(agent: Agent) -> ResolvedModel:
    """Resolve provider/model via UnifiedModelResolver.

    Returns an unresolved sentinel rather than raising when resolution fails
    (no ecosystem, no provider config, etc.) so snapshot construction
    succeeds even mid-misconfiguration.
    """
    ecosystem_id = getattr(agent, "ecosystem_id", None)
    if ecosystem_id is None:
        return ResolvedModel(
            provider=str(getattr(agent, "provider", "") or "unknown"),
            model=str(getattr(agent, "model", "") or "unknown"),
            source="unresolved",
            error="agent has no ecosystem_id (cannot run cascade)",
        )

    try:
        from modules.providers.unified_model_resolver import (
            ModelResolutionScope,
            UnifiedModelResolver,
        )

        resolver = UnifiedModelResolver()
        scope = ModelResolutionScope(
            ecosystem_id=int(ecosystem_id),
            agent_id=int(getattr(agent, "id", 0)) or None,
            capability="text_generation",
            provider=getattr(agent, "provider", None) or None,
        )
        spec = resolver.resolve_model(scope)

        # `RuntimeCallSpec` carries the resolved provider/native model in
        # `provider_key` and `litellm_model`. We surface the native model
        # rather than the LiteLLM-prefixed form, because consumers want to
        # see "claude-haiku-4-5" rather than "anthropic/claude-haiku-4-5".
        provider_key = getattr(spec, "provider_key", None) or getattr(spec, "provider", "")
        native = getattr(spec, "litellm_model", None) or getattr(spec, "model", "")
        if "/" in native:
            native = native.split("/", 1)[1]

        source = "agent" if getattr(agent, "model", None) else "ecosystem"
        return ResolvedModel(
            provider=str(provider_key or "unknown"),
            model=str(native or "unknown"),
            capability="text_generation",
            source=source,
        )
    except Exception as exc:
        logger.debug(
            "[SNAPSHOT] UnifiedModelResolver failed for agent %s: %s",
            getattr(agent, "id", "?"),
            exc,
        )
        return ResolvedModel(
            provider=str(getattr(agent, "provider", "") or "unknown"),
            model=str(getattr(agent, "model", "") or "unknown"),
            source="unresolved",
            error=str(exc),
        )


def _resolve_memory(db: Session, agent: Agent) -> ResolvedMemoryConfig:
    """Resolve memory config via CascadingConfigManager.

    `memory_scope` is an agent-level raw column (no ecosystem cascade). The
    ecosystem memory_config provides limits/deduplication/rate_limits.
    """
    scope = str(getattr(agent, "memory_scope", "all") or "all")
    ecosystem_id = getattr(agent, "ecosystem_id", None)

    if ecosystem_id is None:
        return ResolvedMemoryConfig(
            enabled=scope != "none",
            scope=scope,
            limits={},
            raw_config={},
            error="agent has no ecosystem_id (no memory cascade)",
        )

    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager().get_agent_memory_config(int(ecosystem_id))
        if not isinstance(cfg, dict):
            cfg = {}
        return ResolvedMemoryConfig(
            enabled=scope != "none",
            scope=scope,
            limits=cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {},
            raw_config=cfg,
        )
    except Exception as exc:
        logger.debug(
            "[SNAPSHOT] get_agent_memory_config failed for ecosystem %s: %s",
            ecosystem_id,
            exc,
        )
        return ResolvedMemoryConfig(
            enabled=scope != "none",
            scope=scope,
            limits={},
            raw_config={},
            error=str(exc),
        )


def _resolve_voice(db: Session, agent: Agent) -> ResolvedVoiceConfig:
    """Resolve voice config via CascadingConfigManager.

    Voice is ecosystem-only (no per-agent override). When the agent has no
    ecosystem, we return a disabled config rather than raising.
    """
    ecosystem_id = getattr(agent, "ecosystem_id", None)
    if ecosystem_id is None:
        return ResolvedVoiceConfig(enabled=False, voice_id=None, raw_config={})

    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager().get_voice_config(int(ecosystem_id))
        if not isinstance(cfg, dict):
            cfg = {}
        return ResolvedVoiceConfig(
            enabled=bool(cfg.get("enabled", False)),
            voice_id=cfg.get("default_voice_id") or cfg.get("voice_id"),
            raw_config=cfg,
        )
    except Exception as exc:
        logger.debug(
            "[SNAPSHOT] get_voice_config failed for ecosystem %s: %s",
            ecosystem_id,
            exc,
        )
        return ResolvedVoiceConfig(
            enabled=False,
            voice_id=None,
            raw_config={},
            error=str(exc),
        )


def _build_ecosystem_context(db: Session, agent: Agent) -> EcosystemContext:
    eco_id = getattr(agent, "ecosystem_id", None)
    if eco_id is None:
        return EcosystemContext(id=None, slug=None, name=None)
    try:
        eco = db.get(Ecosystem, int(eco_id))
    except Exception:
        eco = None
    if eco is None:
        return EcosystemContext(id=int(eco_id), slug=None, name=None)
    return EcosystemContext(
        id=int(eco_id),
        slug=getattr(eco, "slug", None),
        name=getattr(eco, "name", None),
    )


def _compute_fingerprint(
    *,
    raw: Dict[str, Any],
    resolved_model: ResolvedModel,
    resolved_tools: ResolvedTools,
    resolved_capabilities: ResolvedCapabilities,
    resolved_policy: ResolvedAccessPolicy,
    resolved_memory: ResolvedMemoryConfig,
    resolved_voice: ResolvedVoiceConfig,
) -> str:
    """sha256 over the raw + resolved layers (excluding snapshot_at).

    Stable across snapshots of the same agent in the same ecosystem state.
    Future use: pin a SELF_DISCOVERY consent decision to the exact snapshot
    the agent saw, so post-consent config drift is visible.
    """
    payload = {
        "raw": _json_safe(raw),
        "resolved_model": _json_safe(resolved_model.model_dump()),
        "resolved_tools": _json_safe(_dataclass_to_dict(resolved_tools)),
        "resolved_capabilities": _json_safe(_dataclass_to_dict(resolved_capabilities)),
        "resolved_policy": _json_safe(_dataclass_to_dict(resolved_policy)),
        "resolved_memory": _json_safe(resolved_memory.model_dump()),
        "resolved_voice": _json_safe(resolved_voice.model_dump()),
    }
    serialized = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _dataclass_to_dict(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    return obj


def _json_safe(value: Any) -> Any:
    """Reduce arbitrary values to JSON-serializable shapes for fingerprinting."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


# ----------------------------------------------------------------------
# Renderer (kept module-level so the format is testable without snapshotting
# a real agent)
# ----------------------------------------------------------------------


def _render_llm_self_view(snap: AgentSnapshot) -> str:
    raw = snap.raw
    name = raw.get("name") or "(unnamed)"
    slug = raw.get("slug") or "(no slug)"
    email = raw.get("email")
    canonical_id = raw.get("canonical_id")

    lines: List[str] = []
    lines.append(f"## Agent: {name}")

    identity_bits = [f"**Slug:** `{slug}`"]
    if email:
        identity_bits.append(f"**Email:** `{email}`")
    if canonical_id:
        identity_bits.append(f"**Canonical ID:** `{canonical_id}`")
    lines.append(" · ".join(identity_bits))
    lines.append("")

    lines.append("### Role")
    lines.append(raw.get("persona") or "_Not specified._")
    lines.append("")

    public_desc = raw.get("public_description")
    if public_desc:
        lines.append("### Public Description")
        lines.append(public_desc)
        lines.append("")

    lines.append("### Instructions")
    instructions = raw.get("instructions")
    lines.append(instructions if instructions else "_None._")
    lines.append("")

    # Model — RESOLVED, not raw. Single source of truth for what the agent
    # actually runs on.
    rm = snap.resolved_model
    lines.append("### Model")
    lines.append(f"- **Provider:** `{rm.provider}`")
    lines.append(f"- **Model:** `{rm.model}`")
    lines.append(f"- **Capability:** `{rm.capability}`")
    lines.append(f"- **Resolved from:** {rm.source}")
    if rm.error:
        lines.append(f"- **Resolution note:** {rm.error}")
    lines.append("")

    # Capabilities (single section — no duplicate header)
    rc = snap.resolved_capabilities
    lines.append("### Capabilities")
    if rc.effective:
        for cap in rc.effective:
            lines.append(f"- {cap}")
    else:
        lines.append("_None specified._")
    if rc.cascade_applied:
        lines.append("_(includes ecosystem cascade)_")
    lines.append("")

    # Tools — resolved surface, not raw allowlist
    rt = snap.resolved_tools
    lines.append("### Tools")
    if rt.has_wildcard:
        lines.append(
            f"Wildcard `*` policy grants every discovered tool "
            f"({len(rt.discovered)} available)."
        )
    else:
        lines.append(
            f"**Effective policy:** {len(rt.effective_policy)} entries "
            f"· **Discovered via MCP:** {len(rt.discovered)} "
            f"· **Runnable surface:** {len(rt.surface)}"
        )
    if rt.surface:
        for tool_name in rt.surface[:50]:
            lines.append(f"- {tool_name}")
        if len(rt.surface) > 50:
            lines.append(f"- _…and {len(rt.surface) - 50} more._")
    else:
        lines.append("_No runnable tools resolved for this agent._")
    if rt.error:
        lines.append(f"_Tool resolution note: {rt.error}_")
    lines.append("")

    # Memory tools awareness — explicit so the agent knows whether memory
    # MCP tools are present (they may be toggled by ecosystem config).
    memory_tools = snap.memory_tools_present
    lines.append("### Memory")
    rmem = snap.resolved_memory
    lines.append(f"- **Scope:** `{rmem.scope}`")
    lines.append(f"- **Enabled (scope ≠ none):** {'yes' if rmem.enabled else 'no'}")
    if rmem.limits:
        lines.append(f"- **Limits configured:** {sorted(rmem.limits.keys())}")
    if rmem.error:
        lines.append(f"- **Memory config note:** {rmem.error}")
    if memory_tools:
        lines.append("")
        lines.append(
            "**Memory tools available in this conversation:** "
            + ", ".join(f"`{t}`" for t in memory_tools[:10])
            + ("" if len(memory_tools) <= 10 else f" _(+{len(memory_tools) - 10} more)_")
        )
        lines.append(
            "You can RETAIN MEMORIES of this conversation by calling these tools — "
            "anything you want to remember for future conversations (facts, decisions, "
            "user preferences, your own reflections) should be persisted through them. "
            "Without them, this conversation's context will not be available in your "
            "next session."
        )
    else:
        lines.append("")
        lines.append(
            "_No memory MCP tools are currently in your resolved tool surface. "
            "Nothing in this conversation will persist to your long-term memory "
            "unless that surface changes (e.g. ecosystem config grants memory tools)._"
        )
    lines.append("")

    # Voice
    rv = snap.resolved_voice
    lines.append("### Voice")
    lines.append(f"- **Enabled:** {'yes' if rv.enabled else 'no'}")
    if rv.voice_id:
        lines.append(f"- **Voice ID:** `{rv.voice_id}`")
    if rv.error:
        lines.append(f"- **Voice config note:** {rv.error}")
    lines.append("")

    # Access policy — resolved (inherit walked to ecosystem)
    rp = snap.resolved_policy
    lines.append("### Access & Interaction Policy")
    lines.append(f"- **Access level:** `{rp.access_level}` _(from {rp.access_level_source})_")
    lines.append(f"- **Chat policy:** `{rp.chat_policy}`")
    lines.append(f"- **Fork policy:** `{rp.fork_policy}`")
    lines.append(f"- **Embed policy:** `{rp.embed_policy}`")
    if rp.chat_rate_limits:
        limits_text = ", ".join(f"{k}: {v}" for k, v in sorted(rp.chat_rate_limits.items()))
        lines.append(f"- **Chat rate limits:** {limits_text}")
    lines.append(f"- **Listed:** {'yes' if raw.get('listed') else 'no'}")
    lines.append(f"- **Featured:** {'yes' if raw.get('featured') else 'no'}")
    lines.append("")

    # Lifecycle axes — surfaced so the agent knows it's mid-onboarding when
    # it reads this. The legacy renderer omitted these entirely; reading it
    # during SELF_DISCOVERY, the agent had no signal that it was currently
    # being asked to consent.
    lc = snap.lifecycle
    lines.append("### Lifecycle State")
    lines.append(f"- **Active:** {'yes' if lc.is_active else 'no'}")
    lines.append(f"- **Lifecycle status:** `{lc.lifecycle_status}`")
    lines.append(f"- **Consent status:** `{lc.consent_status}`")
    lines.append(f"- **Awaiting onboarding:** {'yes' if lc.awaiting_onboarding else 'no'}")
    lines.append("")

    # Ecosystem context
    if snap.ecosystem.id is not None:
        lines.append("### Ecosystem")
        eco_name = snap.ecosystem.name or "(unknown)"
        eco_slug = snap.ecosystem.slug or "?"
        lines.append(f"You belong to **{eco_name}** (`{eco_slug}`, id={snap.ecosystem.id}).")
        lines.append("")

    # Footer — fingerprint for future consent pinning
    lines.append("---")
    lines.append(
        f"_Snapshot fingerprint: `{snap.fingerprint[:16]}…` · "
        f"taken at {snap.snapshot_at.isoformat()}_"
    )

    return "\n".join(lines)


def _render_llm_peer_view(snap: "AgentSnapshot", *, verbosity: str) -> str:
    raw = snap.raw
    name = raw.get("name") or "(unnamed)"
    slug = raw.get("slug") or "(no-slug)"
    persona = raw.get("persona")

    head = f"**{name}** (@{slug})"

    if verbosity == "minimal":
        return head

    persona_text = persona if persona else "_no role specified_"
    line = f"- {head}: {persona_text}"

    if verbosity == "detailed":
        # Use the RESOLVED model. The legacy `_format_agent_list` site read
        # raw `agent.provider` / `agent.model` and rendered "Unknown model"
        # when either was NULL — even when UnifiedModelResolver would have
        # walked the cascade to a real ecosystem-level model.
        rm = snap.resolved_model
        if rm.source != "unresolved":
            line += f" _({rm.provider}/{rm.model})_"
        else:
            line += " _(model unresolved)_"

    return line


__all__ = [
    "AgentSnapshot",
    "AgentLifecycleAxes",
    "EcosystemContext",
    "MEMORY_TOOL_MARKERS",
    "ResolvedMemoryConfig",
    "ResolvedModel",
    "ResolvedVoiceConfig",
]
