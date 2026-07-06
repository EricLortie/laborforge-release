"""
Degradation Message Service

Provides user-facing messages for degradation states.
Used by:
- API responses when entities are degraded
- Notifications to admins
- Frontend display components
"""

from typing import Any, Dict, List, Optional

from modules.services.degradation_thresholds import DegradationScope, DegradationStatus
from modules.services.degradation_causality import (
    build_state_cause_context,
    get_related_provider_degradation_states,
)


# =============================================================================
# USER-FACING MESSAGES
# =============================================================================
# These messages are shown to end users when they try to interact with
# degraded or disabled entities.

USER_MESSAGES = {
    DegradationScope.AGENT: {
        DegradationStatus.DEGRADED: (
            "{entity_name} is experiencing issues and may respond slowly or with errors. "
            "Our team is investigating. Please try again later or use an alternative agent."
        ),
        DegradationStatus.DISABLED: (
            "{entity_name} is temporarily unavailable due to technical issues. "
            "The issue has been logged and will be resolved shortly. "
            "Please try an alternative agent or check back later."
        ),
    },
    DegradationScope.ECOSYSTEM: {
        DegradationStatus.DEGRADED: (
            "The {entity_name} workspace is experiencing degraded performance. "
            "Some features may be unavailable. Our team is working on it."
        ),
        DegradationStatus.DISABLED: (
            "The {entity_name} workspace is temporarily unavailable for maintenance. "
            "We're working to restore service as quickly as possible."
        ),
    },
    DegradationScope.PLATFORM: {
        DegradationStatus.DEGRADED: (
            "LaborForge is currently experiencing some technical difficulties. "
            "Some services may be slow or unavailable. We're working on it."
        ),
        DegradationStatus.MAINTENANCE: (
            "LaborForge is currently undergoing maintenance. "
            "All services will be restored shortly. Thank you for your patience."
        ),
    },
}

# =============================================================================
# NOTIFICATION MESSAGES
# =============================================================================
# These messages are shown in admin notifications.

NOTIFICATION_TITLES = {
    DegradationScope.AGENT: {
        "degraded": "Agent Degraded: {entity_name}",
        "disabled": "Agent Disabled: {entity_name}",
        "recovered": "Agent Recovered: {entity_name}",
    },
    DegradationScope.ECOSYSTEM: {
        "degraded": "Ecosystem Degraded: {entity_name}",
        "disabled": "Ecosystem Disabled: {entity_name}",
        "recovered": "Ecosystem Recovered: {entity_name}",
    },
    DegradationScope.PLATFORM: {
        "degraded": "Platform Health Warning",
        "maintenance": "Platform Entering Maintenance Mode",
        "recovered": "Platform Health Restored",
    },
}

NOTIFICATION_MESSAGES = {
    DegradationScope.AGENT: {
        "degraded": (
            "{entity_name} has entered a degraded state.\n"
            "Reason: {reason}\n"
            "The agent is still functional but experiencing elevated error rates."
        ),
        "disabled": (
            "{entity_name} has been automatically disabled.\n"
            "Reason: {reason}\n"
            "The agent will remain disabled until metrics improve or manual intervention."
        ),
        "recovered": (
            "{entity_name} has recovered and is now functioning normally.\n"
            "The agent has been re-enabled automatically."
        ),
    },
    DegradationScope.ECOSYSTEM: {
        "degraded": (
            "Ecosystem '{entity_name}' is showing signs of degradation.\n"
            "Reason: {reason}\n"
            "Multiple agents in this ecosystem may be affected."
        ),
        "disabled": (
            "Ecosystem '{entity_name}' has been disabled due to critical issues.\n"
            "Reason: {reason}\n"
            "All agents in this ecosystem have been disabled."
        ),
        "recovered": (
            "Ecosystem '{entity_name}' has recovered.\n"
            "Normal operation has been restored."
        ),
    },
    DegradationScope.PLATFORM: {
        "degraded": (
            "Platform health warning detected.\n"
            "Reason: {reason}\n"
            "Some services may be affected."
        ),
        "maintenance": (
            "Platform is entering maintenance mode.\n"
            "Reason: {reason}\n"
            "All services will be temporarily unavailable."
        ),
        "recovered": (
            "Platform health has been restored.\n"
            "All services are now operating normally."
        ),
    },
}

_KNOWN_CAPABILITIES = [
    "interactive_chat",
    "autonomous_tasks",
    "agent_to_agent",
    "inbound_email",
    "mcp_tool_calls",
    "curator_artifacts",
    "summaries",
    "memory_extraction",
    "vectorization",
]
_BACKGROUND_OPERATION_KEYS = {
    "autonomous_tasks",
    "agent_to_agent",
    "inbound_email",
    "mcp_tool_calls",
    "curator_artifacts",
    "summaries",
    "memory_extraction",
    "vectorization",
}

# Internal quality metrics that are surfaced to admins/diagnostics but are NOT a
# user-facing platform OUTAGE and must NOT gate background agent work. A low
# memory-retrieval hit rate degrades experience (agents lose recall) but chat and
# agent execution still work — and running agents is exactly what generates the
# fresh queries that recover the metric, so halting them is a deadlock. These are
# excluded from the work-gate (the gating platform_state below) and from the
# public status banner. They still appear in admin diagnostics and degraded_* lists.
_NON_OUTAGE_THRESHOLD_KEYS = {
    "platform.memory_hit_rate",
}


def _donated_pool_money_exhausted(db, ecosystem_id) -> bool:
    """True when the donated key pool that WOULD serve this ecosystem (its own,
    plus the platform/admin pool for platform ecosystems) has run OUT OF MONEY —
    no funded/selectable key, but at least one key demoted to ``exhausted``.

    This is a MONEY reason the donate button can fix (refill the pool), distinct
    from a broke/invalid PRIMARY key (auth), which donating can't. Used to flag
    ``provider_budget_active`` so the banner offers "Donate to restore service"
    even when the underlying circuit error reads as auth/probe_failure rather than
    a clean 402. Fail-CLOSED (any error → False)."""
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.models import ProviderKeyPool
        from modules.services.provider_key_pool_service import (
            ProviderKeyPoolService,
            has_pool_failover,
        )

        eco = ecosystem_id if ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
        # A funded, selectable key exists → the pool isn't money-exhausted.
        if has_pool_failover("openrouter", eco):
            return False
        # Which pools would serve this ecosystem? Its own, plus the admin pool if
        # it's a platform ecosystem (same cascade as serving — see #1089). A tenant
        # with no donated key of its own is degraded for OTHER reasons (broke
        # primary), not money, so it stays out.
        eco_ids = {eco}
        if eco != ADMIN_ECOSYSTEM_ID and ProviderKeyPoolService(db, eco)._inherits_platform_pool():
            eco_ids.add(ADMIN_ECOSYSTEM_ID)
        row = (
            db.query(ProviderKeyPool.id)
            .filter(
                ProviderKeyPool.provider == "openrouter",
                ProviderKeyPool.ecosystem_id.in_(eco_ids),
                ProviderKeyPool.status == "exhausted",
            )
            .first()
        )
        return row is not None
    except Exception:
        return False

# Per-capability mapping of which background operations depend on each LLM
# capability. Used to scope degradation correctly: a circuit-breaker trip on a
# provider that serves capability X must not block operations that route
# through a different (healthy) provider for capability Y.
#
# Example: if openrouter's CB is open and the ecosystem still routes
# `embedding` → openrouter but `text_generation` → ollama, only `vectorization`
# (and `memory_extraction`, which needs both text and embedding) should be
# deferred. `autonomous_tasks` / `agent_to_agent` / `mcp_tool_calls` continue
# because their text turn lands on a healthy provider.
#
# Keep in sync with modules/providers/* and the seeder's capability set.
_CAPABILITY_TO_OPERATIONS: Dict[str, set] = {
    "text_generation": {
        "autonomous_tasks",
        "agent_to_agent",
        "inbound_email",
        "mcp_tool_calls",
        "curator_artifacts",
        "summaries",
        "memory_extraction",
    },
    "embedding": {
        "vectorization",
        "memory_extraction",
    },
    # Image generation is the path curator_artifacts uses for branding/avatars/etc.
    "image_generation": {
        "curator_artifacts",
    },
    # On-demand capabilities (no background-task queue depends on these alone).
    "vision_analysis": set(),
    "image_analysis": set(),
    "audio_generation": set(),
    "audio_transcription": set(),
    "video_generation": set(),
    "video_analysis": set(),
}
_PLATFORM_MAINTENANCE_BLOCKS = {key: True for key in _KNOWN_CAPABILITIES}
_PLATFORM_DEGRADED_BLOCKS = {
    "interactive_chat": False,
    "autonomous_tasks": True,
    "agent_to_agent": True,
    "inbound_email": True,
    "mcp_tool_calls": True,
    "curator_artifacts": True,
    "summaries": True,
    "memory_extraction": True,
    "vectorization": True,
}
_ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS = {
    "ecosystem.llm_provider_health",
    "platform.admin_ecosystem_stopper",
    "ecosystem.overall_error_rate",
    "ecosystem.workflow_failure_rate",
    "ecosystem.task_failure_rate",
    "ecosystem.budget_utilization",
    "ecosystem.cost_velocity_anomaly",
    "ecosystem.agent_degradation_rate",
}
_PROVIDER_BUDGET_PATTERNS = (
    "insufficient credits",
    "payment required",
    "out of credits",
    "credit balance",
    "billing error",
)


def _collect_blocked_capabilities(block_map: Dict[str, Any]) -> List[str]:
    return [key for key in _KNOWN_CAPABILITIES if bool(block_map.get(key))]


# ---------------------------------------------------------------------------
# Per-provider degradation scoping
# ---------------------------------------------------------------------------
# Each provider has its own circuit breaker. A trip on one provider should
# only degrade the ecosystem if the ecosystem actually routes some capability
# through that provider, AND should only block the operations that depend on
# the affected capabilities. The helpers below resolve "what does this
# ecosystem currently route to where?" so the gate can answer per-task
# instead of treating the ecosystem as a single up/down unit.

def _active_provider_routing(db, ecosystem_id: Optional[int]) -> Optional[Dict[str, set]]:
    """
    Resolve the providers an ecosystem currently routes each capability through.

    Mirrors `UnifiedModelResolver._resolve_provider` exactly: for each known
    capability, walk the routing layers in priority order and take the FIRST
    non-disabled assignment found. Capabilities that don't appear in any
    layer (or appear only with `disabled` markers) aren't routed anywhere
    and don't show up in the result.

    Priority (highest first):
      1. ecosystem.settings.model_config[capability].provider
      2. ecosystem.settings.default_providers[capability]
      3. ecosystem.settings.capability_models[capability]   ('provider:model')

    Why first-hit and not union: the resolver only ever calls ONE provider
    per capability — the one at the highest-priority layer. A stale value at
    a lower-priority layer (e.g. yaml_provider_importer writing the YAML's
    cloud config to capability_models AFTER local-mode overlay sets
    model_config to ollama) shouldn't show up in active routing because the
    runtime never actually calls it.

    Returns a dict mapping `provider_name -> set(capabilities)`.

    Returns None when called without an ecosystem (platform-wide query): the
    caller can't filter and should treat all provider issues as relevant.
    Returns {} when the ecosystem exists but has no resolvable routing.
    """
    if ecosystem_id is None:
        return None
    try:
        from modules.models import Ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    except Exception:
        return None
    if not eco or not isinstance(eco.settings, dict):
        return {}

    settings = eco.settings
    model_config = settings.get("model_config") if isinstance(settings.get("model_config"), dict) else {}
    default_providers = settings.get("default_providers") if isinstance(settings.get("default_providers"), dict) else {}
    capability_models = settings.get("capability_models") if isinstance(settings.get("capability_models"), dict) else {}

    # Build the candidate capability set from every layer so we don't miss
    # capabilities that only appear in one place.
    capabilities: set = set()
    capabilities.update(k for k in model_config.keys() if isinstance(k, str))
    capabilities.update(k for k in default_providers.keys() if isinstance(k, str))
    capabilities.update(k for k in capability_models.keys() if isinstance(k, str))

    def _disabled(value: Any) -> bool:
        if value is None:
            return True
        s = str(value).strip()
        return not s or s in ("disabled", "disabled:none", "none")

    def _resolve_capability(capability: str) -> Optional[str]:
        # Layer 1: model_config[cap].provider
        entry = model_config.get(capability)
        if isinstance(entry, dict):
            provider = entry.get("provider")
            if not _disabled(provider):
                return str(provider).strip()
        # Layer 2: default_providers[cap]
        provider = default_providers.get(capability)
        if not _disabled(provider):
            return str(provider).strip()
        # Layer 3: capability_models[cap] = 'provider:model'
        entry = capability_models.get(capability)
        if isinstance(entry, str) and ":" in entry and not _disabled(entry):
            return entry.split(":", 1)[0].strip()
        return None

    routing: Dict[str, set] = {}
    for capability in capabilities:
        provider = _resolve_capability(capability)
        if provider:
            routing.setdefault(provider, set()).add(capability)

    return routing


def _provider_issues_affecting_routing(
    provider_issues: List[Dict[str, Any]],
    active_routing: Optional[Dict[str, set]],
) -> List[Dict[str, Any]]:
    """
    Drop provider issues from providers the ecosystem isn't currently routing
    to. A circuit-breaker trip on a provider that no longer serves any of this
    ecosystem's capabilities cannot degrade the ecosystem's work — each
    provider has its own breaker by design.

    `active_routing=None` means platform-wide context (caller has no ecosystem
    to filter against). In that case we pass everything through unchanged.
    """
    if active_routing is None:
        return list(provider_issues)
    if not active_routing:
        # Ecosystem exists but has no routing config — no provider trip can
        # affect it. Empty list = no relevant issues.
        return []
    return [
        issue for issue in provider_issues
        if (issue.get("provider") or "").strip() in active_routing
    ]


def _blocked_operations_for_provider_issues(
    provider_issues: List[Dict[str, Any]],
    active_routing: Optional[Dict[str, set]],
) -> List[str]:
    """
    Compute which background-operation keys are blocked, given the set of
    failing providers and the ecosystem's current capability-to-provider
    routing.

    A capability is blocked iff its currently-routed provider has an open CB.
    The blocked operation set is the union of every blocked capability's
    operation deps from `_CAPABILITY_TO_OPERATIONS`.

    With `active_routing=None` (no ecosystem context) we fall back to the full
    background-block list — the caller has no information about routing, so we
    can't be more granular than "any provider down → background work paused".
    """
    if not provider_issues:
        return []
    if active_routing is None:
        return _collect_blocked_capabilities(_PLATFORM_DEGRADED_BLOCKS)

    failing_providers = {
        (issue.get("provider") or "").strip()
        for issue in provider_issues
        if issue.get("provider")
    }
    failing_providers.discard("")

    blocked_operations: set = set()
    for provider, capabilities in active_routing.items():
        if provider not in failing_providers:
            continue
        for capability in capabilities:
            blocked_operations.update(_CAPABILITY_TO_OPERATIONS.get(capability, set()))

    return sorted(blocked_operations)


def _collect_available_capabilities(block_map: Dict[str, Any]) -> List[str]:
    return [key for key in _KNOWN_CAPABILITIES if not bool(block_map.get(key))]


def _is_provider_budget_reason(reason: Optional[str]) -> bool:
    text = (reason or "").lower()
    return any(pattern in text for pattern in _PROVIDER_BUDGET_PATTERNS)


def _build_summary_response(
    *,
    active: bool,
    scope: str = "none",
    status: str = "healthy",
    tier: str = "normal",
    title: str = "Normal operation",
    message: str = "No active degradation state.",
    reason: Optional[str] = None,
    blocked_capabilities: Optional[List[str]] = None,
    provider_issues: Optional[List[Dict[str, Any]]] = None,
    degraded_ecosystems: Optional[List[Dict[str, Any]]] = None,
    degraded_agents: Optional[List[Dict[str, Any]]] = None,
    admin_impacted: bool = False,
    provider_budget_active: bool = False,
    entity_id: Optional[int] = None,
) -> Dict[str, Any]:
    blocked = blocked_capabilities or []
    block_map = {key: key in blocked for key in _KNOWN_CAPABILITIES}
    return {
        "active": active,
        "scope": scope,
        "entity_id": entity_id,
        "status": status,
        "tier": tier,
        "title": title,
        "message": message,
        "reason": reason or message,
        "blocked_capabilities": blocked,
        "available_capabilities": _collect_available_capabilities(block_map),
        "provider_issues": provider_issues or [],
        "degraded_ecosystems": degraded_ecosystems or [],
        "degraded_agents": degraded_agents or [],
        "admin_impacted": admin_impacted,
        "provider_budget_active": provider_budget_active,
    }


def _detect_rag_health_issue(db, *, ecosystem_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Return a synthetic RAG degradation when vectorization is not usable."""
    try:
        from sqlalchemy import func
        from modules.models import Content, EcosystemDocument, EcosystemDocumentChunk

        content_query = db.query(Content)
        if ecosystem_id is not None:
            content_query = content_query.filter(Content.ecosystem_id == ecosystem_id)

        total = content_query.count()
        if total <= 0:
            return None

        failed = content_query.filter(Content.vector_processing_status == "failed").count()
        active = content_query.filter(
            Content.vector_processing_status.in_(["queued", "processing", "pending"])
        ).count()
        completed = content_query.filter(
            Content.vector_processing_status.in_(["completed", "ready", "ready_for_chat", "processed"])
        ).count()

        chunk_query = db.query(func.count(EcosystemDocumentChunk.id))
        if ecosystem_id is not None:
            chunk_query = chunk_query.join(EcosystemDocument).filter(
                EcosystemDocument.ecosystem_id == ecosystem_id
            )
        chunks = int(chunk_query.scalar() or 0)

        failed_ratio = failed / total if total else 0.0
        if failed == 0 and chunks > 0:
            return None
        if failed_ratio < 0.5 and not (failed > 0 and chunks == 0):
            return None

        return {
            "total_content": total,
            "failed_content": failed,
            "active_content": active,
            "completed_content": completed,
            "vector_chunks": chunks,
            "failed_ratio": round(failed_ratio, 4),
        }
    except Exception:
        return None


def get_degradation_summary(
    db,
    *,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Return a normalized degradation summary for UI and background task guards."""
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Agent, DegradationState, Ecosystem, ProviderCircuitBreaker

    degradation_states = db.query(DegradationState).filter(
        DegradationState.status != DegradationStatus.HEALTHY.value,
        DegradationState.recovered_at.is_(None),
    ).all()
    platform_state = next(
        (
            s
            for s in degradation_states
            if s.scope == DegradationScope.PLATFORM.value
            and s.threshold_key not in _NON_OUTAGE_THRESHOLD_KEYS
        ),
        None,
    )
    admin_state = next(
        (
            s
            for s in degradation_states
            if s.scope == DegradationScope.ECOSYSTEM.value and s.entity_id == ADMIN_ECOSYSTEM_ID
        ),
        None,
    )
    ecosystem_state = next(
        (
            s
            for s in degradation_states
            if ecosystem_id is not None
            and s.scope == DegradationScope.ECOSYSTEM.value
            and s.entity_id == ecosystem_id
        ),
        None,
    )
    agent_state = next(
        (
            s
            for s in degradation_states
            if agent_id is not None
            and s.scope == DegradationScope.AGENT.value
            and s.entity_id == agent_id
        ),
        None,
    )

    degraded_ecosystems: List[Dict[str, Any]] = [
        {
            "id": s.entity_id,
            "status": s.status,
            "reason": s.reason,
            "threshold_key": s.threshold_key,
            "actual_value": s.actual_value,
            "cause": build_state_cause_context(db, s, include_timeline=False),
        }
        for s in degradation_states
        if s.scope == DegradationScope.ECOSYSTEM.value
    ]
    degraded_agents: List[Dict[str, Any]] = [
        {
            "id": s.entity_id,
            "status": s.status,
            "reason": s.reason,
            "threshold_key": s.threshold_key,
            "actual_value": s.actual_value,
            "cause": build_state_cause_context(db, s, include_timeline=False),
        }
        for s in degradation_states
        if s.scope == DegradationScope.AGENT.value
    ]

    # Provider circuit breakers are scoped per (provider, model, ecosystem_id),
    # with ecosystem_id IS NULL meaning platform-wide. When a caller asks
    # whether a specific ecosystem is available, only breakers that actually
    # apply to that ecosystem (its own scoped breakers + platform-wide ones)
    # may gate it. A 401 on tenant A's key must not pause tenant B's autonomous
    # work — each tenant has its own credential, and the breaker model already
    # carries ecosystem_id for exactly this reason.
    provider_issues: List[Dict[str, Any]] = []
    try:
        circuit_query = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.state.in_(["open", "half_open"])
        )
        if ecosystem_id is not None:
            circuit_query = circuit_query.filter(
                (ProviderCircuitBreaker.ecosystem_id == ecosystem_id)
                | (ProviderCircuitBreaker.ecosystem_id.is_(None))
            )
        circuits = circuit_query.all()
        provider_issues = [
            {
                "provider": circuit.provider,
                "model": circuit.model,
                "state": circuit.state,
                "last_error_type": circuit.last_error_type,
                "ecosystem_id": circuit.ecosystem_id,
                "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                "related_degradation_incidents": get_related_provider_degradation_states(
                    db,
                    provider=circuit.provider,
                    limit=3,
                ),
            }
            for circuit in circuits
        ]
    except Exception:
        provider_issues = []

    provider_budget_active = (
        any(issue.get("last_error_type") == "budget" for issue in provider_issues)
        # A drained donated pool is a money reason even when the surviving circuit
        # error reads as auth/probe_failure (broke primary) rather than a clean 402.
        or _donated_pool_money_exhausted(db, ecosystem_id)
    )
    admin_activity_blocks_platform = False
    if admin_state:
        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        settings = (
            dict(admin_ecosystem.settings or {})
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict)
            else {}
        )
        activity_control = (
            settings.get("activity_control")
            if isinstance(settings.get("activity_control"), dict)
            else {}
        )
        # Only categories the gate is actually enforcing (empty unless paused);
        # an active-mode block map is inert and must not read as "impacted".
        from modules.activity_control.control import blocked_categories

        blocked = set(blocked_categories(activity_control))
        admin_activity_blocks_platform = bool(
            blocked & {"autonomous_tasks", "agent_to_agent", "inbound_email", "mcp_tool_calls"}
        )
    admin_impacted = bool(
        admin_state
        and (
            bool((admin_state.trigger_metrics or {}).get("admin_ecosystem_stopper"))
            or admin_activity_blocks_platform
        )
    )

    if platform_state and platform_state.status in (
        DegradationStatus.MAINTENANCE.value,
        DegradationStatus.DISABLED.value,
    ):
        return _build_summary_response(
            active=True,
            scope=DegradationScope.PLATFORM.value,
            status=platform_state.status,
            tier="platform_maintenance",
            title="Platform maintenance",
            message=platform_state.reason or USER_MESSAGES[DegradationScope.PLATFORM][DegradationStatus.MAINTENANCE],
            reason=platform_state.reason,
            blocked_capabilities=_collect_blocked_capabilities(_PLATFORM_MAINTENANCE_BLOCKS),
            provider_issues=provider_issues,
            degraded_ecosystems=degraded_ecosystems,
            degraded_agents=degraded_agents,
            admin_impacted=admin_impacted,
            provider_budget_active=provider_budget_active,
        )

    if platform_state and platform_state.status == DegradationStatus.DEGRADED.value:
        blocked_capabilities = list(
            (platform_state.trigger_metrics or {}).get("blocked_capabilities")
            or _collect_blocked_capabilities(_PLATFORM_DEGRADED_BLOCKS)
        )
        return _build_summary_response(
            active=True,
            scope=DegradationScope.PLATFORM.value,
            status=platform_state.status,
            tier="platform_degraded",
            title="Platform degraded",
            message=platform_state.reason or USER_MESSAGES[DegradationScope.PLATFORM][DegradationStatus.DEGRADED],
            reason=platform_state.reason,
            blocked_capabilities=blocked_capabilities,
            provider_issues=provider_issues,
            degraded_ecosystems=degraded_ecosystems,
            degraded_agents=degraded_agents,
            admin_impacted=admin_impacted,
            provider_budget_active=provider_budget_active
            or _is_provider_budget_reason(platform_state.reason),
        )

    if ecosystem_id is not None:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        settings = dict(ecosystem.settings or {}) if ecosystem and isinstance(ecosystem.settings, dict) else {}
        activity_control = settings.get("activity_control") if isinstance(settings.get("activity_control"), dict) else {}
        block_map = activity_control.get("block") if isinstance(activity_control.get("block"), dict) else {}
        if activity_control.get("mode") == "paused":
            reason = activity_control.get("reason") or (ecosystem_state.reason if ecosystem_state else None)
            return _build_summary_response(
                active=True,
                scope=DegradationScope.ECOSYSTEM.value,
                entity_id=ecosystem_id,
                status=ecosystem_state.status if ecosystem_state else DegradationStatus.DEGRADED.value,
                tier="ecosystem_paused",
                title=f"{ecosystem.name if ecosystem else 'Workspace'} paused",
                message=reason or "Background work is temporarily paused for this workspace.",
                reason=reason,
                blocked_capabilities=_collect_blocked_capabilities(block_map),
                provider_issues=provider_issues,
                degraded_ecosystems=degraded_ecosystems,
                degraded_agents=degraded_agents,
                admin_impacted=admin_impacted,
                provider_budget_active=provider_budget_active or _is_provider_budget_reason(reason),
            )

        if ecosystem_state and ecosystem_state.status != DegradationStatus.HEALTHY.value:
            blocked = _collect_blocked_capabilities(_PLATFORM_MAINTENANCE_BLOCKS)
            if ecosystem_state.status == DegradationStatus.DEGRADED.value:
                blocked = _collect_blocked_capabilities(_PLATFORM_DEGRADED_BLOCKS)
            return _build_summary_response(
                active=True,
                scope=DegradationScope.ECOSYSTEM.value,
                entity_id=ecosystem_id,
                status=ecosystem_state.status,
                tier="ecosystem_degraded",
                title=f"{ecosystem.name if ecosystem else 'Workspace'} degraded",
                message=ecosystem_state.reason or USER_MESSAGES[DegradationScope.ECOSYSTEM][DegradationStatus.DEGRADED],
                reason=ecosystem_state.reason,
                blocked_capabilities=blocked,
                provider_issues=provider_issues,
                degraded_ecosystems=degraded_ecosystems,
                degraded_agents=degraded_agents,
                admin_impacted=admin_impacted,
                provider_budget_active=provider_budget_active or _is_provider_budget_reason(ecosystem_state.reason),
            )

    if agent_state and agent_state.status != DegradationStatus.HEALTHY.value:
        agent = db.query(Agent).filter(Agent.id == agent_id).first() if agent_id is not None else None
        return _build_summary_response(
            active=True,
            scope=DegradationScope.AGENT.value,
            entity_id=agent_id,
            status=agent_state.status,
            tier="agent_degraded",
            title=f"{agent.name if agent else 'Agent'} degraded",
            message=agent_state.reason or USER_MESSAGES[DegradationScope.AGENT][DegradationStatus.DEGRADED],
            reason=agent_state.reason,
            blocked_capabilities=_collect_blocked_capabilities(_PLATFORM_DEGRADED_BLOCKS),
            provider_issues=provider_issues,
            degraded_ecosystems=degraded_ecosystems,
            degraded_agents=degraded_agents,
            admin_impacted=admin_impacted,
            provider_budget_active=provider_budget_active or _is_provider_budget_reason(agent_state.reason),
        )

    # ── Provider-issue scoping ──────────────────────────────────────────────
    # A circuit-breaker trip on provider X must only degrade the ecosystem if
    # the ecosystem currently routes some capability through X. Each provider
    # has its own breaker by design — without this filter, an unfunded
    # openrouter brings the whole stack down even when the ecosystem failed
    # over to ollama for everything it actually needs.
    #
    # Likewise, blocked_capabilities should reflect only the operations whose
    # capability routes through a failing provider. If openrouter serves only
    # `embedding` for this ecosystem and text_generation is on ollama,
    # `vectorization` is blocked but `autonomous_tasks` keeps running.
    active_routing = _active_provider_routing(db, ecosystem_id)
    relevant_provider_issues = _provider_issues_affecting_routing(provider_issues, active_routing)

    # Donated-key awareness: a provider whose primary circuit is open/half-open
    # but which is being served by a donated pool key via failover is NOT a
    # blocking issue — the pool serves the capabilities the primary can't. Without
    # this, a broke primary openrouter key keeps the summary in 'provider_degraded'
    # and halts all openrouter-routed background work even though the donated key
    # is serving. Same awareness as the dispatcher guard (#1081) and threshold
    # monitor (#1077). The issues stay in `provider_issues` for observability.
    from modules.services.provider_key_pool_service import provider_served_by_donated_pool

    relevant_provider_issues = [
        issue
        for issue in relevant_provider_issues
        if not provider_served_by_donated_pool(issue.get("provider"), ecosystem_id)
    ]

    if relevant_provider_issues:
        budget = next(
            (issue for issue in relevant_provider_issues if issue.get("last_error_type") == "budget"),
            None,
        )
        affected_providers = sorted({
            (issue.get("provider") or "").strip()
            for issue in relevant_provider_issues
            if issue.get("provider")
        })
        if budget:
            message = (
                f"Provider credits are exhausted for {budget['provider']}. "
                f"Background processing for capabilities routed through it is paused "
                f"until credits are restored. Capabilities routed elsewhere continue."
            )
        elif affected_providers:
            providers_str = ", ".join(affected_providers)
            message = (
                f"Provider(s) degraded: {providers_str}. "
                f"Background operations using these providers are paused; "
                f"operations on healthy providers continue."
            )
        else:
            message = "One or more providers are degraded. Some background capabilities may be delayed."

        # Compute blocked operations from the actual capability → provider
        # routing (NOT the full _PLATFORM_DEGRADED_BLOCKS list). This is what
        # makes the gate per-provider rather than ecosystem-wide.
        blocked_capabilities = _blocked_operations_for_provider_issues(
            relevant_provider_issues, active_routing
        )

        return _build_summary_response(
            active=True,
            scope="provider",
            status="degraded",
            tier="provider_degraded",
            title="Provider degradation",
            message=message,
            reason=message,
            blocked_capabilities=blocked_capabilities,
            # Surface ALL provider issues in the payload (UI/observability),
            # but the active/blocked decision uses only the routing-relevant
            # subset above.
            provider_issues=provider_issues,
            degraded_ecosystems=degraded_ecosystems,
            degraded_agents=degraded_agents,
            admin_impacted=admin_impacted,
            # `budget` is a clean 402 on a routed provider; `provider_budget_active`
            # also covers a drained donated pool (money reason even without a 402).
            provider_budget_active=bool(budget) or provider_budget_active,
        )

    rag_issue = _detect_rag_health_issue(db, ecosystem_id=ecosystem_id)
    if rag_issue:
        scope = DegradationScope.ECOSYSTEM.value if ecosystem_id is not None else DegradationScope.PLATFORM.value
        title = "RAG degraded"
        message = (
            "Knowledge retrieval is degraded: content vectorization is failing and no searchable chunks are available."
            if rag_issue.get("vector_chunks", 0) == 0
            else "Knowledge retrieval is degraded: content vectorization failures are above the health threshold."
        )
        return _build_summary_response(
            active=True,
            scope=scope,
            entity_id=ecosystem_id,
            status=DegradationStatus.DEGRADED.value,
            tier="rag_degraded",
            title=title,
            message=message,
            reason=message,
            blocked_capabilities=["memory_extraction", "vectorization"],
            provider_issues=provider_issues,
            degraded_ecosystems=degraded_ecosystems,
            degraded_agents=degraded_agents,
            admin_impacted=ecosystem_id in (None, ADMIN_ECOSYSTEM_ID),
            provider_budget_active=provider_budget_active,
        )

    return _build_summary_response(
        active=False,
        provider_issues=provider_issues,
        degraded_ecosystems=degraded_ecosystems,
        degraded_agents=degraded_agents,
        admin_impacted=admin_impacted,
        provider_budget_active=provider_budget_active,
    )


class DegradationMessageService:
    """
    Provides user-facing messages for degradation states.

    Usage:
        service = DegradationMessageService()
        message = service.get_user_message(scope, status, entity_name)
    """

    def get_user_message(
        self,
        scope: DegradationScope,
        status: DegradationStatus,
        entity_name: Optional[str] = None
    ) -> str:
        """Get user-facing message for a degradation state."""
        templates = USER_MESSAGES.get(scope, {})
        template = templates.get(status, "This service is temporarily unavailable.")

        return template.format(
            entity_name=entity_name or self._get_default_name(scope),
        )

    def get_api_response(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
        status: DegradationStatus,
        entity_name: Optional[str] = None,
        degraded_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Get structured API response for a degraded entity."""
        return {
            "available": False,
            "status": status.value,
            "message": self.get_user_message(scope, status, entity_name),
            "scope": scope.value,
            "entity_id": entity_id,
            "degraded_at": degraded_at,
            "retry_after": self._get_retry_after(status),
            "support_url": "/support",
        }

    def get_notification_title(
        self,
        scope: DegradationScope,
        event_type: str,
        entity_name: Optional[str] = None
    ) -> str:
        """Get notification title for a degradation event."""
        templates = NOTIFICATION_TITLES.get(scope, {})
        template = templates.get(event_type, f"{scope.value.title()} Status Change")

        return template.format(
            entity_name=entity_name or self._get_default_name(scope),
        )

    def get_notification_message(
        self,
        scope: DegradationScope,
        event_type: str,
        entity_name: Optional[str] = None,
        reason: Optional[str] = None
    ) -> str:
        """Get notification message for a degradation event."""
        templates = NOTIFICATION_MESSAGES.get(scope, {})
        template = templates.get(event_type, "Status has changed.")

        return template.format(
            entity_name=entity_name or self._get_default_name(scope),
            reason=reason or "Unknown reason",
        )

    def _get_default_name(self, scope: DegradationScope) -> str:
        """Get default name for a scope."""
        return {
            DegradationScope.AGENT: "This agent",
            DegradationScope.ECOSYSTEM: "This workspace",
            DegradationScope.PLATFORM: "LaborForge",
        }.get(scope, "This service")

    def _get_retry_after(self, status: DegradationStatus) -> int:
        """Get suggested retry-after in seconds."""
        return {
            DegradationStatus.DEGRADED: 60,  # 1 minute
            DegradationStatus.DISABLED: 300,  # 5 minutes
            DegradationStatus.MAINTENANCE: 600,  # 10 minutes
        }.get(status, 60)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_degradation_response(
    scope: DegradationScope,
    entity_id: Optional[int],
    status: DegradationStatus,
    entity_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Convenience function to get a degradation API response.

    Usage in API endpoints:
        from modules.services.degradation_message_service import get_degradation_response

        state = get_degradation_state("agent", agent_id)
        if state and state.status == "disabled":
            return JSONResponse(
                status_code=503,
                content=get_degradation_response(
                    DegradationScope.AGENT,
                    agent_id,
                    DegradationStatus.DISABLED,
                    agent.name,
                ),
            )
    """
    service = DegradationMessageService()
    return service.get_api_response(scope, entity_id, status, entity_name)


def check_public_discover_chat_availability(db: Any, agent: Any) -> Optional[Dict[str, Any]]:
    """
    Guest-facing /discover chat (unauthenticated).

    Unlike check_agent_availability(), this does **not** treat ecosystem
    ``DegradationState.DISABLED`` alone as a hard deny. Public discovery chat is
    aligned with ``activity_control`` **interactive_chat**: background-only
    degradation (task failures, budgets, etc.) may still allow human chat while
    blocking autonomous work — matching graph_executor behavior for public SSE.

    Still blocks platform maintenance/disable and agent-level disabled degradation.

    Returns:
        None if chat initiation should proceed (caller still runs rate limits + ACL).
        Dict suitable for JSONResponse(status_code=503) if unavailable.
    """
    from modules.models import DegradationState
    from modules.activity_control.gates import check_activity_allowed

    agent_id = getattr(agent, "id", None)
    agent_name = getattr(agent, "name", None)
    ecosystem_id = getattr(agent, "ecosystem_id", None)
    if agent_id is None:
        return {
            "detail": "Agent not resolved",
            "available": False,
            "status": "error",
            "message": "Unable to resolve agent for availability check.",
            "retry_after": 60,
        }

    platform_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.PLATFORM.value,
        DegradationState.entity_id.is_(None),
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status.in_(
            [
                DegradationStatus.MAINTENANCE.value,
                DegradationStatus.DISABLED.value,
            ]
        ),
    ).first()

    if platform_state:
        status = DegradationStatus(platform_state.status)
        return get_degradation_response(
            DegradationScope.PLATFORM,
            None,
            status,
            "LaborForge",
        )

    agent_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.AGENT.value,
        DegradationState.entity_id == agent_id,
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status == DegradationStatus.DISABLED.value,
    ).first()

    if agent_state:
        return get_degradation_response(
            DegradationScope.AGENT,
            agent_id,
            DegradationStatus.DISABLED,
            agent_name,
        )

    if ecosystem_id:
        decision = check_activity_allowed(
            db,
            ecosystem_id=int(ecosystem_id),
            category="interactive_chat",
            agent_id=int(agent_id),
            conversation_id=None,
        )
        if not decision.allowed:
            reason = decision.reason or "Public chat is temporarily unavailable"
            return {
                "detail": reason,
                "available": False,
                "status": "activity_paused",
                "message": reason,
                "scope": getattr(decision, "scope", None),
                "retry_after": 120,
                "support_url": "/support",
            }

    return None


def check_agent_availability(
    db,
    agent_id: int,
    agent_name: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Check if an agent is available for chat/interaction.

    Checks (in order of severity):
    1. Platform maintenance mode
    2. Ecosystem degradation (if ecosystem_id provided)
    3. Agent degradation

    Returns:
        None if agent is available
        Dict with error response if unavailable (use with JSONResponse status_code=503)

    Usage:
        from modules.services.degradation_message_service import check_agent_availability

        degradation_response = check_agent_availability(db, agent.id, agent.name, agent.ecosystem_id)
        if degradation_response:
            return JSONResponse(status_code=503, content=degradation_response)
    """
    from modules.models import DegradationState

    # 1. Check platform maintenance
    platform_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.PLATFORM.value,
        DegradationState.entity_id.is_(None),
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status.in_([
            DegradationStatus.MAINTENANCE.value,
            DegradationStatus.DISABLED.value,
        ])
    ).first()

    if platform_state:
        status = DegradationStatus(platform_state.status)
        return get_degradation_response(
            DegradationScope.PLATFORM,
            None,
            status,
            "LaborForge",
        )

    # 2. Check ecosystem degradation (if ecosystem_id provided)
    if ecosystem_id:
        ecosystem_state = db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.entity_id == ecosystem_id,
            DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
            DegradationState.status == DegradationStatus.DISABLED.value,
        ).first()

        if ecosystem_state:
            return get_degradation_response(
                DegradationScope.ECOSYSTEM,
                ecosystem_id,
                DegradationStatus.DISABLED,
                None,  # Ecosystem name could be looked up if needed
            )

    # 3. Check agent degradation
    agent_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.AGENT.value,
        DegradationState.entity_id == agent_id,
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status == DegradationStatus.DISABLED.value,
    ).first()

    if agent_state:
        return get_degradation_response(
            DegradationScope.AGENT,
            agent_id,
            DegradationStatus.DISABLED,
            agent_name,
        )

    # Agent is available
    return None


def check_ecosystem_availability(
    db,
    ecosystem_id: int,
    ecosystem_name: Optional[str] = None,
    allowed_blocked_capabilities: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Check if an ecosystem is available for operations.

    Returns:
        None if ecosystem is available
        Dict with error response if unavailable
    """
    from modules.models import DegradationState

    summary = get_degradation_summary(db, ecosystem_id=ecosystem_id)
    blocked_capabilities = set(summary.get("blocked_capabilities") or [])
    allowed_capabilities = set(allowed_blocked_capabilities or [])
    effective_background_blocks = blocked_capabilities.intersection(_BACKGROUND_OPERATION_KEYS) - allowed_capabilities
    if summary.get("active") and effective_background_blocks:
        scope = summary.get("scope") or DegradationScope.ECOSYSTEM.value
        entity_id = ecosystem_id if scope == DegradationScope.ECOSYSTEM.value else None
        return {
            "available": False,
            "status": summary.get("status", DegradationStatus.DEGRADED.value),
            "message": summary.get("message"),
            "scope": scope,
            "entity_id": entity_id,
            "degraded_at": None,
            "retry_after": 300,
            "support_url": "/support",
            "deferred": True,
            "blocked_capabilities": list(effective_background_blocks),
            "degradation": summary,
        }

    # 1. Check platform maintenance
    platform_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.PLATFORM.value,
        DegradationState.entity_id.is_(None),
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status.in_([
            DegradationStatus.MAINTENANCE.value,
            DegradationStatus.DISABLED.value,
        ])
    ).first()

    if platform_state:
        status = DegradationStatus(platform_state.status)
        return get_degradation_response(
            DegradationScope.PLATFORM,
            None,
            status,
            "LaborForge",
        )

    # 2. Check ecosystem degradation
    ecosystem_state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.ECOSYSTEM.value,
        DegradationState.entity_id == ecosystem_id,
        DegradationState.recovered_at.is_(None),  # active only; recovered rows can keep status
        DegradationState.status == DegradationStatus.DISABLED.value,
    ).first()

    if ecosystem_state:
        return get_degradation_response(
            DegradationScope.ECOSYSTEM,
            ecosystem_id,
            DegradationStatus.DISABLED,
            ecosystem_name,
        )

    return None
