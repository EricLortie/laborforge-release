"""
Unified Model Resolver for LaborForge

This module provides a single source of truth for model resolution that replaces
the fragmented provider_rules and ModelResolver systems. It handles both native
model normalization and provider-specific overrides in one place.
"""

import logging
import os
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field
from enum import Enum
from sqlalchemy.exc import SQLAlchemyError
from modules.providers.runtime_call_spec import RuntimeCallSpec, create_runtime_call_spec
from modules.providers.log_redaction import redact_sensitive_params
from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal
from modules.models import Agent

logger = logging.getLogger(__name__)

# Capability name normalization: the capability system uses "embeddings" (plural)
# but ecosystem settings use "embedding" (singular). This mapping handles both.
CAPABILITY_KEY_ALIASES = {
    "embeddings": ["embeddings", "embedding"],
    "embedding": ["embedding", "embeddings"],
}


def _get_capability_value(config_dict: Dict[str, Any], capability: str) -> Any:
    """
    Get a value from a config dict, handling capability name variations.

    The capability system uses "embeddings" (plural) but ecosystem settings
    often use "embedding" (singular). This function tries both.

    Args:
        config_dict: Dict to look up from (e.g., model_config, capability_models)
        capability: Capability name to look up

    Returns:
        The value if found, None otherwise
    """
    keys_to_try = CAPABILITY_KEY_ALIASES.get(capability, [capability])
    for key in keys_to_try:
        if key in config_dict:
            return config_dict[key]
    return None


class CandidateSource(Enum):
    """Source of a model candidate in the fallback chain."""
    REQUEST = "request"  # per-invocation override (job tier / caller) — highest priority
    AGENT = "agent"
    ECOSYSTEM_PRIMARY = "ecosystem_primary"
    ECOSYSTEM_FALLBACK = "ecosystem_fallback"
    ADMIN_PRIMARY = "admin_primary"
    ADMIN_FALLBACK = "admin_fallback"
    PROVIDER_DEFAULT = "provider_default"


# Maps a job/caller "model tier" label to the platform capability whose
# configured model implements that tier. Tiers are platform vocabulary; the
# actual models come from cascading config (admin/ecosystem model_config), so no
# model name is hardcoded here. Mirrors the tier note in the admin ecosystem.yaml
# (Tier 0 frontier / Tier 1 working / Tier 2 background) and
# docs/architecture/LAUNCH_MODELS.md.
MODEL_TIER_CAPABILITY = {
    # Tier 2 — background/economy (cheap, fast; e.g. deepseek-v4-flash)
    "background": "background_text_generation",
    "economy": "background_text_generation",
    # Tier 1 — working/standard (the default; e.g. deepseek-v4-pro)
    "working": "text_generation",
    "standard": "text_generation",
    # Tier 0 — frontier/premium (fail-closed unless a 'reasoning' model is configured)
    "frontier": "reasoning",
    "premium": "reasoning",
}


@dataclass
class ModelCandidate:
    """
    A candidate model for fallback resolution.

    Represents a provider/model combination with priority ordering
    and health status information.
    """
    provider: str
    model: str
    priority: int  # Lower = higher priority (0 = primary)
    source: CandidateSource
    ecosystem_id: Optional[int] = None
    is_healthy: bool = True
    health_score: float = 1.0
    skip_reason: Optional[str] = None  # If not healthy, why

    def to_runtime_spec(self, overrides: Dict[str, Any] = None) -> RuntimeCallSpec:
        """Convert to RuntimeCallSpec for execution."""
        return create_runtime_call_spec(self.provider, self.model, overrides or {})

    def __repr__(self):
        health = "healthy" if self.is_healthy else f"unhealthy({self.skip_reason})"
        return f"<ModelCandidate({self.provider}/{self.model}, priority={self.priority}, source={self.source.value}, {health})>"


@dataclass
class ModelResolutionScope:
    """Scope for model resolution with all necessary context."""
    ecosystem_id: int
    agent_id: Optional[int] = None
    capability: str = "text_generation"
    provider: Optional[str] = None
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None
    # Per-invocation override (REQUEST tier — highest priority, gated by the
    # agent's model_override_policy). Set by a caller that recommends a model
    # for this specific call — e.g. a job's tier, the workflow agent-call node,
    # or conversation_rules. Both must be set for the override to apply; absent
    # (the default) the normal agent→ecosystem→admin→provider hierarchy runs.
    requested_provider: Optional[str] = None
    requested_model: Optional[str] = None

class UnifiedModelResolver:
    """
    Single source of truth for model resolution that handles:
    1. Native model name normalization
    2. Provider-specific overrides (API keys, endpoints, etc.)
    3. Agent-specific model resolution
    4. Ecosystem configuration hierarchy
    """
    
    def __init__(self):
        self.config_manager = CascadingConfigManager()
    
    def resolve_model(self, scope: ModelResolutionScope) -> RuntimeCallSpec:
        """
        Resolve model to RuntimeCallSpec using the complete hierarchy.
        
        Args:
            scope: Resolution scope with all necessary context
            
        Returns:
            RuntimeCallSpec with validated model route and overrides
            
        Raises:
            ValueError: If no model can be resolved
            RuntimeError: If configuration is invalid
        """
        logger.info(f"[UNIFIED RESOLVER] Starting resolution for scope={scope}")

        # NOTE: the per-invocation REQUEST override (scope.requested_provider /
        # requested_model, gated by the agent's policy) is applied inside the
        # shared primitives _resolve_provider and _resolve_native_model below, so
        # every entry point — resolve_model AND the get_*_for_capability compat
        # methods used by graph_factory — honors it uniformly.

        # 1. Resolve provider if not specified
        provider = scope.provider
        if not provider:
            provider = self._resolve_provider(scope)
            logger.info(f"[UNIFIED RESOLVER] Resolved provider={provider}")
        
        # 2. Resolve native model name using hierarchy
        native_model = self._resolve_native_model(scope, provider)
        logger.info(f"[UNIFIED RESOLVER] Resolved native_model={native_model}")
        
        # 3. Get provider-specific overrides (same composition as
        # ``build_call_spec_with_credentials`` for explicit routes).
        overrides = self._compose_overrides(scope, provider)
        # Mask credentials (api_key, named variants, auth headers) for logging.
        logger.info(f"[UNIFIED RESOLVER] Resolved overrides={redact_sensitive_params(overrides or {})}")

        # 4. Create RuntimeCallSpec
        spec = create_runtime_call_spec(provider, native_model, overrides)
        # spec's __repr__ already redacts credentials.
        logger.info(f"[UNIFIED RESOLVER] Created spec={spec}")
        
        return spec

    def _request_override(self, scope: ModelResolutionScope) -> Optional[Tuple[str, str]]:
        """Per-invocation REQUEST tier (priority 0, above the agent's config).

        Returns ``(provider, model)`` when the invocation carries a *complete*
        recommendation AND the agent's policy allows it; otherwise ``None``. The
        recommendation rides in the scope — set by the caller (a job's tier, the
        workflow agent-call node, conversation_rules). A partially-specified or
        policy-disallowed recommendation is ignored, and resolution falls through
        to the normal agent→ecosystem→admin→provider hierarchy.
        """
        rp = scope.requested_provider
        rm = scope.requested_model
        if not rp or not rm:
            return None
        if not self._agent_allows_override(scope.agent_id, rp, rm):
            logger.info(
                "[UNIFIED RESOLVER] per-invocation override %s/%s declined by "
                "agent %s policy", rp, rm, scope.agent_id,
            )
            return None
        return (rp, rm)

    def _agent_allows_override(
        self,
        agent_id: Optional[int],
        provider: str,
        model: str,
        unset_default: str = "auto",
    ) -> bool:
        """Does this agent permit a caller-supplied model override?

        Policy lives in ``agent.settings.model_override_policy``:
          - ``allow``         — honor any recommendation
          - ``deny``          — never; the agent's configured model is fixed
          - ``allowlist:a,b`` — honor only the listed model ids (bare or
                                ``provider/model`` form)

        When the policy is unset (or unrecognized), ``unset_default`` decides:
          - ``"auto"`` (default — for arbitrary runtime callers via the general
            REQUEST override): allow for system/worker agents, deny for
            non-system/branded agents (their model is part of their identity).
          - ``"allow"`` (for intentional job-authored model tiers): allow. A tier
            set in job config is a deliberate operator routing decision, so it
            applies unless the agent has EXPLICITLY pinned its model. This lets
            cost tiers reach branded ecosystem agents' scheduled work, while an
            explicit ``deny`` (or restrictive allowlist) still pins any agent.

        No agent context → allow. Fail-closed on error: if the policy can't be
        read, do not override.
        """
        if not agent_id:
            return True
        try:
            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return True
                policy = (agent.settings or {}).get("model_override_policy")
                if not policy:
                    if unset_default == "allow":
                        return True
                    return bool(getattr(agent, "is_platform_agent", False))
                policy = str(policy).strip()
                if policy == "allow":
                    return True
                if policy == "deny":
                    return False
                if policy.startswith("allowlist:"):
                    allowed = {
                        m.strip()
                        for m in policy.split(":", 1)[1].split(",")
                        if m.strip()
                    }
                    return bool(model) and (
                        model in allowed or f"{provider}/{model}" in allowed
                    )
                # Unrecognized policy string → fall back to the unset default.
                if unset_default == "allow":
                    return True
                return bool(getattr(agent, "is_platform_agent", False))
            finally:
                db.close()
        except Exception as exc:
            logger.warning(
                "[UNIFIED RESOLVER] override policy check failed for agent %s "
                "(%s); not overriding", agent_id, exc,
            )
            return False

    def resolve_tier_override(
        self,
        ecosystem_id: int,
        agent_id: Optional[int],
        tier: Optional[str],
        capability: str = "text_generation",
    ) -> Optional[Tuple[str, str]]:
        """Map a job/caller model *tier* to a concrete ``(provider, model)`` for
        this agent, gated by the agent's ``model_override_policy``.

        Tiers map to platform capabilities (see ``MODEL_TIER_CAPABILITY``); the
        model is then resolved from the cascading config for that capability — so
        the result honors per-agent/ecosystem/admin overrides and never hardcodes
        a model name.

        Gate: a job-authored tier is a deliberate operator routing decision, so
        it is honored unless the agent has EXPLICITLY pinned its model
        (``model_override_policy: deny`` or a restrictive allowlist) — i.e. an
        unset policy allows it. This is intentionally more permissive than the
        general REQUEST override (arbitrary runtime callers keep the conservative
        system-allow / branded-deny default), so cost tiers reach branded
        ecosystem agents' scheduled work too.

        Returns ``None`` (no override — the caller keeps its normal model) when:
          - ``tier`` is empty or not a recognized tier,
          - the tier's capability resolves to nothing (fail-closed — e.g. the
            ``frontier``/``reasoning`` tier with no reasoning model configured), or
          - the agent has explicitly pinned its model.
        """
        if not tier:
            return None
        tier_capability = MODEL_TIER_CAPABILITY.get(str(tier).strip().lower())
        if not tier_capability:
            logger.warning(
                "[UNIFIED RESOLVER] unknown model tier %r (known: %s); no override",
                tier, sorted(MODEL_TIER_CAPABILITY),
            )
            return None
        try:
            provider = self.get_provider_for_capability(
                ecosystem_id, agent_id=agent_id, capability=tier_capability
            )
            model = self.get_model_for_capability(
                ecosystem_id, agent_id=agent_id, capability=tier_capability
            )
        except Exception as exc:
            logger.warning(
                "[UNIFIED RESOLVER] model tier %r -> capability %r did not resolve "
                "(%s); no override (fail-closed)", tier, tier_capability, exc,
            )
            return None
        if not provider or not model:
            logger.info(
                "[UNIFIED RESOLVER] model tier %r -> capability %r not configured; "
                "no override (fail-closed)", tier, tier_capability,
            )
            return None
        # Gate on the agent's override policy. ``unset_default="allow"`` honors a
        # job-authored tier unless the agent has explicitly pinned its model —
        # see _agent_allows_override.
        if not self._agent_allows_override(
            agent_id, provider, model, unset_default="allow"
        ):
            logger.info(
                "[UNIFIED RESOLVER] model tier %r -> %s/%s declined by agent %s "
                "(explicitly pinned)", tier, provider, model, agent_id,
            )
            return None
        return (provider, model)

    def _compose_overrides(self, scope: ModelResolutionScope, provider: str) -> Dict[str, Any]:
        """Merge credential and capability-parameter overrides for ``provider``."""
        overrides = self._resolve_overrides(scope, provider)
        overrides.update(self._resolve_capability_parameter_overrides(scope, provider))
        return overrides

    def build_call_spec_with_credentials(
        self,
        *,
        ecosystem_id: int,
        provider: str,
        native_model: str,
        agent_id: Optional[int] = None,
        capability: str = "text_generation",
    ) -> RuntimeCallSpec:
        """Return a ``RuntimeCallSpec`` for an explicit native model with full auth overrides.

        Use when the model id is already chosen (MCP sampling hints, safety classifier)
        but LiteLLM must still receive the same ``api_key`` / ``extra_headers`` composition
        as :meth:`resolve_model` — avoiding bare ``create_runtime_call_spec(...)`` calls
        that omitted credentials and relied only on process environment.
        """
        scope = ModelResolutionScope(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            capability=capability,
            provider=provider,
        )
        overrides = self._compose_overrides(scope, provider)
        return create_runtime_call_spec(provider, native_model, overrides)

    def resolve_with_fallbacks(
        self,
        scope: ModelResolutionScope,
        check_health: bool = True,
        include_unhealthy: bool = False,
    ) -> List[ModelCandidate]:
        """
        Resolve model with fallback candidates for resilient execution.

        Returns a priority-ordered list of ModelCandidate objects that can be
        tried in sequence if the primary fails. Integrates with ProviderHealthService
        to filter out unhealthy providers.

        Args:
            scope: Resolution scope with ecosystem, agent, capability context
            check_health: Whether to check provider health (default True)
            include_unhealthy: Include unhealthy candidates at end of list (default False)

        Returns:
            List[ModelCandidate] ordered by priority (lowest priority number first)

        The fallback chain is:
        1. Agent's configured model (priority 0)
        2. Ecosystem primary model (priority 1)
        3. Ecosystem fallback models (priority 2+)
        4. Admin ecosystem primary (priority 10)
        5. Admin ecosystem fallbacks (priority 11+)
        6. Provider default (priority 20)
        """
        candidates: List[ModelCandidate] = []
        seen: set = set()  # Track (provider, model) to avoid duplicates

        # Get health service if checking health
        health_service = None
        if check_health:
            try:
                from modules.services.provider_health_service import ProviderHealthService
                health_service = ProviderHealthService()
            except ImportError:
                logger.debug("ProviderHealthService not available, skipping health checks")

        # Cache provider-level circuit states to avoid redundant queries
        # Key insight: If OpenRouter is rate-limited, ALL OpenRouter models are affected
        # We check provider-level first (model=None) to avoid cascade failures
        provider_circuit_cache: Dict[str, Tuple[bool, str]] = {}  # provider -> (is_open, reason)

        def _check_provider_circuit(provider: str) -> Tuple[bool, Optional[str]]:
            """
            Check if a provider has an open circuit breaker (provider-wide failure).

            Returns:
                (is_blocked, reason) - is_blocked=True means skip all models from this provider
            """
            if provider in provider_circuit_cache:
                is_blocked, reason = provider_circuit_cache[provider]
                return (is_blocked, reason)

            is_blocked = False
            reason = None

            if health_service:
                try:
                    # Check provider-level circuit (model=None)
                    circuit = health_service.get_circuit_state(provider, model=None)
                    if circuit.state.value == "open":
                        is_blocked = True
                        reason = f"provider_circuit_open({circuit.last_error_type or 'unknown'})"
                        logger.info(
                            f"Provider {provider} has open circuit breaker: "
                            f"reason={circuit.last_error_type}, "
                            f"consecutive_failures={circuit.consecutive_failures}"
                        )
                    # Also block half_open circuits with budget errors - they require manual reset
                    elif circuit.state.value == "half_open" and circuit.last_error_type == "budget":
                        is_blocked = True
                        reason = f"provider_budget_exhausted(requires_manual_reset)"
                        logger.info(
                            f"Provider {provider} has budget error in half_open state: "
                            f"blocking until manual reset"
                        )
                except Exception as e:
                    logger.debug(f"Provider circuit check failed for {provider}: {e}")

            provider_circuit_cache[provider] = (is_blocked, reason)
            return (is_blocked, reason)

        def add_candidate(
            provider: str,
            model: str,
            priority: int,
            source: CandidateSource,
            ecosystem_id: Optional[int] = None,
        ) -> None:
            """Add a candidate if not already seen."""
            key = (provider, model)
            if key in seen:
                return
            seen.add(key)

            # FIRST: Check provider-level circuit to avoid cascade failures
            # If OpenRouter is rate-limited, don't even try other OpenRouter models
            provider_blocked, provider_reason = _check_provider_circuit(provider)

            is_healthy = True
            health_score = 1.0
            skip_reason = None

            if provider_blocked:
                # Provider-level failure - mark unhealthy without checking model
                is_healthy = False
                health_score = 0.0
                skip_reason = provider_reason
            elif health_service:
                # Provider is okay, check model-level health
                try:
                    score = health_service.get_health_score(provider, model, ecosystem_id)
                    health_score = score.score
                    is_healthy = score.is_healthy

                    if not is_healthy:
                        if score.circuit_state.value == "open":
                            skip_reason = f"model_circuit_open"
                        # Also block half_open circuits with budget errors
                        elif score.circuit_state.value == "half_open" and score.details.get("last_error_type") == "budget":
                            skip_reason = f"model_budget_exhausted(requires_manual_reset)"
                        elif score.score < 0.7:
                            skip_reason = f"low_health_score({score.score:.1%})"
                        else:
                            skip_reason = f"degraded({score.circuit_state.value})"
                except Exception as e:
                    logger.debug(f"Health check failed for {provider}/{model}: {e}")

            candidate = ModelCandidate(
                provider=provider,
                model=model,
                priority=priority,
                source=source,
                ecosystem_id=ecosystem_id,
                is_healthy=is_healthy,
                health_score=health_score,
                skip_reason=skip_reason,
            )
            candidates.append(candidate)

        # 1. Agent's configured model (highest priority)
        if scope.agent_id:
            try:
                db = SessionLocal()
                try:
                    agent = db.query(Agent).filter(Agent.id == scope.agent_id).first()
                    if agent and agent.provider and agent.model:
                        add_candidate(
                            provider=agent.provider,
                            model=agent.model,
                            priority=0,
                            source=CandidateSource.AGENT,
                            ecosystem_id=scope.ecosystem_id,
                        )
                finally:
                    db.close()
            except Exception as e:
                logger.warning(f"Failed to get agent model: {e}")

        # 2. Ecosystem model_config (primary and fallbacks)
        self._add_model_config_candidates(
            candidates_list=candidates,
            add_fn=add_candidate,
            ecosystem_id=scope.ecosystem_id,
            capability=scope.capability,
            priority_base=1,
            source_primary=CandidateSource.ECOSYSTEM_PRIMARY,
            source_fallback=CandidateSource.ECOSYSTEM_FALLBACK,
        )

        # 3. Admin ecosystem model_config (primary and fallbacks)
        ADMIN_ECOSYSTEM_ID = 1
        if scope.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            self._add_model_config_candidates(
                candidates_list=candidates,
                add_fn=add_candidate,
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                capability=scope.capability,
                priority_base=10,
                source_primary=CandidateSource.ADMIN_PRIMARY,
                source_fallback=CandidateSource.ADMIN_FALLBACK,
            )

        # 4. Provider default model
        try:
            # Use the first healthy provider from candidates, or resolve one
            provider = None
            for c in candidates:
                if c.is_healthy:
                    provider = c.provider
                    break

            if not provider:
                provider = self._resolve_provider(scope)

            provider_default = self._get_provider_default_model(provider, scope.capability)
            if provider_default:
                add_candidate(
                    provider=provider,
                    model=provider_default,
                    priority=20,
                    source=CandidateSource.PROVIDER_DEFAULT,
                )
        except Exception as e:
            logger.debug(f"Failed to get provider default: {e}")

        # Sort by priority, then by health score (descending)
        candidates.sort(key=lambda c: (c.priority, -c.health_score))

        # Filter unhealthy if not including them
        if not include_unhealthy:
            healthy = [c for c in candidates if c.is_healthy]
            unhealthy = [c for c in candidates if not c.is_healthy]

            if healthy:
                return healthy
            else:
                # If no healthy candidates, return unhealthy as last resort
                logger.warning(
                    f"No healthy candidates for {scope.capability}, "
                    f"returning {len(unhealthy)} unhealthy candidates"
                )
                return unhealthy

        return candidates

    def _add_model_config_candidates(
        self,
        candidates_list: List[ModelCandidate],
        add_fn,
        ecosystem_id: int,
        capability: str,
        priority_base: int,
        source_primary: CandidateSource,
        source_fallback: CandidateSource,
    ) -> None:
        """
        Add candidates from ecosystem's model_config.

        Handles both old format:
            model_config:
              text_generation:
                provider: openrouter
                model: anthropic/claude-3.5-sonnet

        And new format with fallbacks:
            model_config:
              text_generation:
                primary:
                  provider: openrouter
                  model: anthropic/claude-3.5-sonnet
                fallbacks:
                  - provider: openai
                    model: gpt-4o
        """
        try:
            ecosystem_settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            model_config = ecosystem_settings.get("model_config", {})

            # Handle capability name variations (e.g., "embeddings" vs "embedding")
            # model_config uses singular "embedding", but capability system uses "embeddings"
            capability_aliases = {
                "embeddings": ["embeddings", "embedding"],
                "embedding": ["embedding", "embeddings"],
            }
            keys_to_try = capability_aliases.get(capability, [capability])

            capability_config = {}
            for key in keys_to_try:
                capability_config = model_config.get(key, {})
                if capability_config:
                    break

            if not capability_config:
                return

            # Check for new format with primary/fallbacks
            if "primary" in capability_config:
                # New format
                primary = capability_config.get("primary", {})
                if primary.get("provider") and primary.get("model"):
                    add_fn(
                        provider=primary["provider"],
                        model=primary["model"],
                        priority=priority_base,
                        source=source_primary,
                        ecosystem_id=ecosystem_id,
                    )

                # Add fallbacks
                fallbacks = capability_config.get("fallbacks", [])
                for i, fallback in enumerate(fallbacks):
                    if fallback.get("provider") and fallback.get("model"):
                        add_fn(
                            provider=fallback["provider"],
                            model=fallback["model"],
                            priority=priority_base + 1 + i,
                            source=source_fallback,
                            ecosystem_id=ecosystem_id,
                        )
            else:
                # Old format: {provider: x, model: y}
                if capability_config.get("provider") and capability_config.get("model"):
                    add_fn(
                        provider=capability_config["provider"],
                        model=capability_config["model"],
                        priority=priority_base,
                        source=source_primary,
                        ecosystem_id=ecosystem_id,
                    )

        except Exception as e:
            logger.warning(f"Failed to get model_config for ecosystem {ecosystem_id}: {e}")

    def get_provider_for_capability(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        capability: str = "text_generation",
        requested_provider: Optional[str] = None,
        requested_model: Optional[str] = None,
    ) -> str:
        """
        Compatibility method for legacy code.
        Resolves provider for a capability using UnifiedModelResolver.

        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Optional agent ID
            capability: Capability name (default: "text_generation")
            requested_provider: Optional per-invocation provider recommendation
                (REQUEST tier). Applied only with requested_model and when the
                agent's model_override_policy allows it.
            requested_model: Optional per-invocation model recommendation; see
                requested_provider.

        Returns:
            Provider name
        """
        scope = ModelResolutionScope(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            capability=capability,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )
        provider = self._resolve_provider(scope)
        return provider
    
    def get_model_for_capability(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        capability: str = "text_generation",
        requested_provider: Optional[str] = None,
        requested_model: Optional[str] = None,
    ) -> str:
        """
        Compatibility method for legacy code.
        Resolves model for a capability using UnifiedModelResolver.

        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Optional agent ID
            capability: Capability name (default: "text_generation")
            requested_provider: Optional per-invocation provider recommendation
                (REQUEST tier). Applied only with requested_model and when the
                agent's model_override_policy allows it.
            requested_model: Optional per-invocation model recommendation; see
                requested_provider.

        Returns:
            Model name
        """
        scope = ModelResolutionScope(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            capability=capability,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )
        provider = self._resolve_provider(scope)
        model = self._resolve_native_model(scope, provider)
        return model
    
    def _resolve_provider(self, scope: ModelResolutionScope) -> str:
        """
        Resolve provider for the given scope.

        Resolution order:
        1. Agent settings.model_config[capability].provider (highest priority)
        2. Agent provider column (legacy)
        3. Ecosystem default_providers[capability]
        4. Ecosystem capability_models[capability]
        5. Ecosystem llm_provider (fallback)
        """
        # STEP 0: Per-invocation REQUEST override (above all tiers). Honored only
        # when the agent's model_override_policy allows it (see
        # _agent_allows_override). No-op unless the scope carries both a
        # requested_provider and requested_model.
        override = self._request_override(scope)
        if override:
            logger.info(
                f"[UNIFIED RESOLVER] Using per-invocation provider override "
                f"{override[0]} (REQUEST tier)"
            )
            return override[0]

        # STEP 1: Check agent-level provider configuration first
        if scope.agent_id:
            agent_provider = self._get_agent_provider(scope)
            if agent_provider:
                logger.info(
                    f"[UNIFIED RESOLVER] Using agent-level provider={agent_provider} "
                    f"for capability {scope.capability}"
                )
                return agent_provider

        ecosystem_settings = self.config_manager.get_all_settings_for_ecosystem(scope.ecosystem_id)

        if "error" in ecosystem_settings:
            raise RuntimeError(f"Configuration error: {ecosystem_settings['error']}")

        # Use ecosystem default - check for capability-specific provider first
        default_providers = ecosystem_settings.get("default_providers", {})
        stored_provider = default_providers.get(scope.capability)
        
        if stored_provider:
            # Check if stored provider is already a proxy provider (correctly saved)
            # If so, trust it - don't try to "fix" it
            from modules.providers.provider_detector import ProviderDetector
            
            # If stored provider is already a proxy provider, trust it
            if ProviderDetector._is_proxy_provider(stored_provider, ecosystem_settings):
                logger.info(
                    f"[UNIFIED RESOLVER] Using capability-specific provider={stored_provider} "
                    f"for {scope.capability} (proxy provider, trusted)"
                )
                return stored_provider
            
            # If stored provider is NOT a proxy provider, verify it's correct
            # This handles cases where an original provider (like "google") was stored
            # but should actually be accessed via a proxy provider (like "openrouter")
            capability_models = ecosystem_settings.get("capability_models", {})
            capability_entry = _get_capability_value(capability_models, scope.capability)

            if capability_entry:
                # Use ProviderDetector to verify/correct the provider
                hosting_provider, _ = ProviderDetector.detect_hosting_provider(
                    f"{stored_provider}:{capability_entry}" if not ':' in str(capability_entry) else str(capability_entry),
                    ecosystem_settings,
                    scope.capability
                )
                
                if hosting_provider and hosting_provider != stored_provider:
                    logger.info(
                        f"[UNIFIED RESOLVER] Corrected provider from '{stored_provider}' to '{hosting_provider}' "
                        f"for {scope.capability} (detected hosting provider)"
                    )
                    # Update default_providers for future use
                    if "default_providers" not in ecosystem_settings:
                        ecosystem_settings["default_providers"] = {}
                    ecosystem_settings["default_providers"][scope.capability] = hosting_provider
                    return hosting_provider
                elif hosting_provider:
                    logger.info(f"[UNIFIED RESOLVER] Using capability-specific provider={hosting_provider} for {scope.capability}")
                    return hosting_provider
            
            # If ProviderDetector didn't find a different provider, use stored one
            logger.info(f"[UNIFIED RESOLVER] Using capability-specific provider={stored_provider} for {scope.capability}")
            return stored_provider
        
        # FALLBACK: Try to extract provider from capability_models if default_providers is missing
        # This handles cases where the save endpoint didn't set default_providers correctly
        capability_models = ecosystem_settings.get("capability_models", {})
        capability_entry = _get_capability_value(capability_models, scope.capability)
        if capability_entry:
            if isinstance(capability_entry, str):
                from modules.providers.provider_detector import ProviderDetector
                
                # Use provider detector to find the correct hosting provider
                hosting_provider, normalized_model = ProviderDetector.detect_hosting_provider(
                    capability_entry,
                    ecosystem_settings,
                    scope.capability
                )
                
                if hosting_provider:
                    logger.info(
                        f"[UNIFIED RESOLVER] Detected hosting provider={hosting_provider} "
                        f"for capability_models[{scope.capability}]='{capability_entry}'"
                    )
                    
                    # Also update default_providers for future use
                    if "default_providers" not in ecosystem_settings:
                        ecosystem_settings["default_providers"] = {}
                    ecosystem_settings["default_providers"][scope.capability] = hosting_provider
                    return hosting_provider
                else:
                    # Fallback to simple extraction if detector fails
                    from modules.services.model_name_parser import ModelNameParser
                    extracted_provider = ModelNameParser.extract_provider_from_capability_model(capability_entry)
                    if extracted_provider:
                        logger.warning(
                            f"[UNIFIED RESOLVER] Provider detector failed, using extracted provider={extracted_provider} "
                            f"from capability_models[{scope.capability}]='{capability_entry}'"
                        )
                        if "default_providers" not in ecosystem_settings:
                            ecosystem_settings["default_providers"] = {}
                        ecosystem_settings["default_providers"][scope.capability] = extracted_provider
                        return extracted_provider
        
        # Fall back to general LLM provider
        provider = ecosystem_settings.get("llm_provider")
        if not provider:
            raise ValueError(
                f"No provider configured for capability '{scope.capability}' "
                f"or general LLM provider for ecosystem {scope.ecosystem_id}"
            )
        
        return provider

    def _get_agent_provider(self, scope: ModelResolutionScope) -> Optional[str]:
        """
        Get provider configured for specific agent capability.

        Resolution order:
        1. agent.settings.model_config[capability].provider - capability-specific
        2. agent.provider column - legacy fallback (only for text_generation)
        """
        if not scope.agent_id:
            return None

        try:
            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == scope.agent_id).first()
                if not agent:
                    return None

                # STEP 1: Check agent.settings.model_config for capability-specific provider
                agent_settings = agent.settings or {}
                agent_model_config = agent_settings.get("model_config", {})
                if agent_model_config:
                    capability_entry = _get_capability_value(agent_model_config, scope.capability)
                    if capability_entry and isinstance(capability_entry, dict):
                        config_provider = capability_entry.get("provider")
                        if config_provider:
                            logger.info(
                                f"[AGENT PROVIDER] Found capability config for {scope.capability}: "
                                f"provider={config_provider}"
                            )
                            return config_provider

                # STEP 2: Fall back to legacy agent.provider column
                # Only use for text_generation capability to avoid confusion
                if scope.capability == "text_generation" and agent.provider:
                    logger.info(
                        f"[AGENT PROVIDER] Using legacy agent.provider={agent.provider} "
                        f"for text_generation"
                    )
                    return agent.provider

                return None
            finally:
                db.close()
        except Exception as e:
            logger.error(f"[AGENT PROVIDER] Failed to get agent provider: {e}", exc_info=True)
            return None

    def _resolve_native_model(self, scope: ModelResolutionScope, provider: str) -> str:
        """Resolve native model name using the 4-tier hierarchy."""

        # 0. Per-invocation REQUEST override (above all tiers). Honored only when
        # the agent's model_override_policy allows it (see _agent_allows_override).
        # No-op unless the scope carries both a requested_provider and
        # requested_model.
        override = self._request_override(scope)
        if override:
            logger.info(
                f"[UNIFIED RESOLVER] Using per-invocation model override "
                f"{override[1]} (REQUEST tier)"
            )
            return override[1]

        # 1. Agent-specific model (highest priority)
        if scope.agent_id:
            agent_model = self._get_agent_model(scope, provider)
            if agent_model:
                logger.info(f"[UNIFIED RESOLVER] Using agent-specific model: {agent_model}")
                return agent_model
            else:
                logger.info(f"[UNIFIED RESOLVER] No agent-specific model found")
        
        # 2. Ecosystem default model
        ecosystem_model = self._get_ecosystem_default_model(scope, provider)
        if ecosystem_model:
            logger.info(f"[UNIFIED RESOLVER] Using ecosystem default model: {ecosystem_model}")
            return ecosystem_model
        else:
            logger.info(f"[UNIFIED RESOLVER] No ecosystem default model found")
        
        # 3. System default model
        system_model = self._get_system_default_model(scope, provider)
        if system_model:
            logger.info(f"[UNIFIED RESOLVER] Using system default model: {system_model}")
            return system_model
        else:
            logger.info(f"[UNIFIED RESOLVER] No system default model found")
        
        # 4. Provider default model
        provider_default = self._get_provider_default_model(provider, scope.capability)
        if provider_default:
            logger.info(f"[UNIFIED RESOLVER] Using provider default model: {provider_default}")
            return provider_default
        else:
            logger.info(f"[UNIFIED RESOLVER] No provider default model found")
        
        raise ValueError(f"No model configured for {provider}/{scope.capability} in ecosystem {scope.ecosystem_id}")
    
    def _get_agent_model(self, scope: ModelResolutionScope, provider: str) -> Optional[str]:
        """
        Get model configured for specific agent.

        Resolution order:
        1. agent.settings.model_config[capability] - capability-specific config (new pattern)
        2. agent.provider/model columns - legacy single-model config (backward compatible)
        """
        if not scope.agent_id:
            logger.info(f"[AGENT MODEL] No agent_id in scope, skipping agent model resolution")
            return None

        try:
            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == scope.agent_id).first()
                if not agent:
                    logger.warning(f"[AGENT MODEL] Agent with id {scope.agent_id} not found in database")
                    return None

                logger.info(f"[AGENT MODEL] Found agent {scope.agent_id}, provider='{agent.provider}', model='{agent.model}'")
                logger.info(f"[AGENT MODEL] Requested provider='{provider}', capability='{scope.capability}'")

                # STEP 1: Check agent.settings.model_config for capability-specific config
                # This is the new preferred pattern that supports multi-capability agents
                agent_settings = agent.settings or {}
                agent_model_config = agent_settings.get("model_config", {})
                if agent_model_config:
                    capability_entry = _get_capability_value(agent_model_config, scope.capability)
                    if capability_entry and isinstance(capability_entry, dict):
                        config_provider = capability_entry.get("provider")
                        config_model = capability_entry.get("model")
                        if config_provider == provider and config_model:
                            logger.info(
                                f"[AGENT MODEL] Found capability config for {scope.capability}: "
                                f"{config_provider}/{config_model}"
                            )
                            return config_model
                        elif config_provider and config_provider != provider:
                            # Agent has different provider for this capability - skip to ecosystem
                            logger.info(
                                f"[AGENT MODEL] Agent has {scope.capability} configured for "
                                f"{config_provider}, not {provider}"
                            )
                            return None

                # STEP 2: Fall back to legacy agent.provider/model columns
                # Only use for text_generation capability — the legacy columns
                # describe an agent's CHAT model, never its embedding/vision/
                # image-gen model. Without this gate, every capability lookup
                # for an agent whose chat provider matches the requested
                # capability provider would return the chat model, e.g.
                # asking for openrouter/embeddings on an agent whose chat is
                # openrouter/inclusionai-ling-2.6-flash leaks the chat model
                # back to the embedding call site. (Mirrors the same gate in
                # _get_agent_provider STEP 2 above.)
                if scope.capability == "text_generation" and agent.provider == provider and agent.model:
                    logger.info(f"[AGENT MODEL] Provider match; returning agent model '{agent.model}' for provider '{provider}'")
                    return agent.model
                else:
                    logger.debug(f"[AGENT MODEL] No matching agent-level model config")
                    logger.debug(f"   agent.provider='{agent.provider}', requested_provider='{provider}', agent.model='{agent.model}', capability='{scope.capability}'")
                    return None
            finally:
                db.close()
        except Exception as e:
            logger.error(f"[AGENT MODEL] Failed to get agent model: {e}", exc_info=True)
            return None
    
    def _get_ecosystem_default_model(self, scope: ModelResolutionScope, provider: str) -> Optional[str]:
        """Get ecosystem default model for capability."""
        try:
            ecosystem_settings = self.config_manager.get_all_settings_for_ecosystem(scope.ecosystem_id)
            default_models = ecosystem_settings.get("default_models", {})
            capability_models = ecosystem_settings.get("capability_models", {})
            model_config = ecosystem_settings.get("model_config", {})

            # Check model_config first (primary config location for capabilities like image_generation)
            model_config_entry = _get_capability_value(model_config, scope.capability)
            if model_config_entry and isinstance(model_config_entry, dict):
                config_provider = model_config_entry.get("provider")
                config_model = model_config_entry.get("model")
                if config_provider == provider and config_model:
                    logger.debug(f"Found model in model_config for {scope.capability}: {config_model}")
                    return config_model

            # Check capability-specific models (handle embedding/embeddings variation)
            capability_entry = _get_capability_value(capability_models, scope.capability)
            if capability_entry:
                # Handle both string and dict formats
                if isinstance(capability_entry, str):
                    # Parse and normalize the model string for the resolved provider
                    from modules.providers.provider_detector import ProviderDetector
                    from modules.services.model_name_parser import ModelNameParser
                    
                    # Extract model name from the stored string
                    _, model_name = ModelNameParser.parse_provider_model(capability_entry)
                    
                    # Normalize for the resolved provider
                    normalized_model = ProviderDetector.normalize_model_for_provider(provider, model_name)
                    
                    return normalized_model
                elif isinstance(capability_entry, dict):
                    # Provider-specific dict format
                    provider_models = capability_entry.get(provider, {})
                    if isinstance(provider_models, str):
                        return provider_models
                    elif isinstance(provider_models, dict) and provider_models:
                        return provider_models.get("model")
            
            # Check general default models
            if isinstance(default_models, dict):
                provider_defaults = default_models.get(provider, {})
                if isinstance(provider_defaults, dict):
                    if scope.capability == "text_generation":
                        return provider_defaults.get("chat_model")
                    elif scope.capability == "embeddings":
                        return provider_defaults.get("embedding_model")
                    elif scope.capability == "reasoning":
                        return provider_defaults.get("reasoning_model")
                    elif scope.capability == "vision_analysis":
                        # Vision analysis: prefer vision_model, fall back to chat_model
                        return provider_defaults.get("vision_model") or provider_defaults.get("chat_model")
                    elif scope.capability == "image_generation":
                        return (
                            provider_defaults.get("image_model")
                            or provider_defaults.get("image_generation_model")
                        )

            return None
        except Exception as e:
            logger.warning(f"Failed to get ecosystem default model: {e}")
            return None

    def _get_system_default_model(self, scope: ModelResolutionScope, provider: str) -> Optional[str]:
        """Get system default model for capability."""
        try:
            system_settings = self.config_manager.get_all_settings_for_ecosystem(1)  # System ecosystem
            default_models = system_settings.get("default_models", {})
            capability_models = system_settings.get("capability_models", {})
            model_config = system_settings.get("model_config", {})

            # Check model_config first (primary config location for capabilities like image_generation)
            model_config_entry = _get_capability_value(model_config, scope.capability)
            if model_config_entry and isinstance(model_config_entry, dict):
                config_provider = model_config_entry.get("provider")
                config_model = model_config_entry.get("model")
                if config_provider == provider and config_model:
                    logger.debug(f"Found model in model_config for {scope.capability}: {config_model}")
                    return config_model

            # Check capability-specific models (handle embedding/embeddings variation)
            capability_entry = _get_capability_value(capability_models, scope.capability)
            if capability_entry:
                # Handle both string and dict formats
                if isinstance(capability_entry, str):
                    # Direct model name (legacy format)
                    return capability_entry
                elif isinstance(capability_entry, dict):
                    # Provider-specific dict format
                    provider_models = capability_entry.get(provider, {})
                    if isinstance(provider_models, str):
                        return provider_models
                    elif isinstance(provider_models, dict) and provider_models:
                        return provider_models.get("model")
            
            # Check general default models
            if isinstance(default_models, dict):
                provider_defaults = default_models.get(provider, {})
                if isinstance(provider_defaults, dict):
                    if scope.capability == "text_generation":
                        return provider_defaults.get("chat_model")
                    elif scope.capability == "embeddings":
                        return provider_defaults.get("embedding_model")
                    elif scope.capability == "reasoning":
                        return provider_defaults.get("reasoning_model")
                    elif scope.capability == "vision_analysis":
                        # Vision analysis: prefer vision_model, fall back to chat_model
                        return provider_defaults.get("vision_model") or provider_defaults.get("chat_model")
                    elif scope.capability == "image_generation":
                        return (
                            provider_defaults.get("image_model")
                            or provider_defaults.get("image_generation_model")
                        )

            return None
        except Exception as e:
            logger.warning(f"Failed to get system default model: {e}")
            return None

    def _get_provider_default_model(self, provider: str, capability: str) -> Optional[str]:
        """Get provider's default model for capability."""
        try:
            from modules.providers.registry import provider_registry
            provider_config = provider_registry.get_provider_config(provider)
            
            if not provider_config:
                return None
            
            # Extract default models from provider config
            if hasattr(provider_config, 'default_chat_model'):
                if capability == "text_generation":
                    return provider_config.default_chat_model
            if hasattr(provider_config, 'default_embedding_model'):
                if capability == "embeddings":
                    return provider_config.default_embedding_model
            if hasattr(provider_config, 'default_reasoning_model'):
                if capability == "reasoning":
                    return provider_config.default_reasoning_model
            if hasattr(provider_config, 'default_vision_model'):
                if capability == "vision_analysis":
                    return provider_config.default_vision_model
            # Fall back to chat_model for vision if no vision_model
            if capability == "vision_analysis" and hasattr(provider_config, 'default_chat_model'):
                return provider_config.default_chat_model

            # Check if it's a dict structure
            if isinstance(provider_config, dict):
                if capability == "text_generation":
                    return provider_config.get("default_chat_model")
                elif capability == "embeddings":
                    return provider_config.get("default_embedding_model")
                elif capability == "reasoning":
                    return provider_config.get("default_reasoning_model")
                elif capability == "vision_analysis":
                    # Vision analysis: prefer vision_model, fall back to chat_model
                    return provider_config.get("default_vision_model") or provider_config.get("default_chat_model")
            
            return None
        except Exception as e:
            logger.warning(f"Failed to get provider default model: {e}")
            return None
    
    def _resolve_overrides(self, scope: ModelResolutionScope, provider: str) -> Dict[str, Any]:
        """Resolve provider-specific overrides (API keys, endpoints, etc.).
        
        Uses UnifiedCredentialService which provides cascading:
        ecosystem-specific -> admin ecosystem -> not found
        """
        overrides = {}
        
        try:
            # Get credentials using UnifiedCredentialService (with cascading)
            from modules.services.credential_service import UnifiedCredentialService
            
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, scope.ecosystem_id)
                creds = credential_service.get_provider_credentials(provider)
                
                api_key = creds.api_key
                custom_endpoint = creds.custom_endpoint
                custom_config = creds.custom_config or {}
                
            finally:
                db.close()
            
            # Add API key if available
            if api_key:
                if provider == "openai":
                    overrides["api_key"] = api_key
                elif provider == "anthropic":
                    overrides["api_key"] = api_key
                elif provider == "gemini":
                    overrides["api_key"] = api_key
                elif provider == "huggingface":
                    overrides["api_key"] = api_key
                elif provider == "openrouter":
                    overrides["api_key"] = api_key
                elif provider == "mistral":
                    overrides["api_key"] = api_key
                elif provider in ("openai_compatible", "localai"):
                    # Local OpenAI-compatible image engines (e.g. LocalAI).
                    # Usually keyless, but forward a key if one is configured.
                    overrides["api_key"] = api_key
                # Ollama doesn't need API key

            # Add custom endpoint if available
            if custom_endpoint:
                if provider == "openai":
                    overrides["api_base"] = custom_endpoint
                elif provider == "anthropic":
                    overrides["base_url"] = custom_endpoint
                elif provider == "huggingface":
                    overrides["endpoint"] = custom_endpoint
                elif provider == "ollama":
                    overrides["base_url"] = custom_endpoint
                elif provider in ("openai_compatible", "localai"):
                    # LiteLLM routes `openai/<model>` to this api_base.
                    overrides["api_base"] = custom_endpoint
                # Add other providers as needed
            
            # Add custom config
            overrides.update(custom_config)
            
            # Provider-specific required overrides
            if provider == "azure":
                # Azure requires api_base and api_version
                if "api_base" not in overrides:
                    logger.warning("Azure provider missing api_base override")
                if "api_version" not in overrides:
                    logger.warning("Azure provider missing api_version override - this may cause failures")
            
            elif provider == "bedrock":
                # Bedrock requires region
                if "region" not in overrides:
                    logger.warning("Bedrock provider missing region override - this may cause failures")
            
            elif provider == "huggingface" and "endpoint" in overrides:
                # HuggingFace Inference Endpoint needs endpoint
                logger.info(f"HuggingFace using custom endpoint: {overrides['endpoint']}")
            
        except Exception as e:
            logger.warning(f"Failed to resolve overrides for {provider}: {e}")

        # OpenRouter REQUIRES HTTP-Referer and X-Title headers for ALL requests
        # CRITICAL: This MUST be outside the try block to ensure headers are set
        # even when credential lookup fails (e.g., during early seeding)
        # Without these headers, requests fail with 401 "No cookie auth credentials found"
        if provider == "openrouter":
            http_referer = os.environ.get("FRONTEND_URL") or os.environ.get("APP_URL") or os.environ.get("BASE_URL") or "http://localhost:5173"
            overrides["extra_headers"] = {
                "HTTP-Referer": http_referer,
                "X-Title": "LaborForge",
            }
            # Usage accounting: ask OpenRouter to return the ACTUAL charged cost
            # (rides the response as ``usage.cost``, in USD) on every call. This
            # lets UnifiedCostService record the provider-authoritative cost
            # instead of a stale local-catalog estimate — the only number that
            # reconciles with the OpenRouter bill. Additive + ignored by providers
            # that don't support it. See litellm_cost_callback (capture) and
            # UnifiedCostService.calculate_cost (provider_reported preferred).
            overrides["extra_body"] = {"usage": {"include": True}}

        return overrides

    def _resolve_capability_parameter_overrides(
        self,
        scope: ModelResolutionScope,
        provider: str,
    ) -> Dict[str, Any]:
        """Resolve non-routing model parameters from capability model_config.

        `model_config.<capability>` owns both routing fields (`provider`, `model`)
        and provider request parameters (`dimensions` for embeddings, etc.). The
        router consumes the former; this method preserves the latter so OpenAI-
        compatible providers receive the complete request contract.
        """
        capability = scope.capability
        if capability not in ("embedding", "embeddings"):
            return {}

        reserved_keys = {"provider", "model", "primary", "fallbacks"}

        def extract_params(entry: Any) -> Dict[str, Any]:
            if not isinstance(entry, dict):
                return {}

            # Newer fallback-capable shape: {primary: {provider, model, ...}}
            if isinstance(entry.get("primary"), dict):
                primary = entry["primary"]
                if primary.get("provider") == provider:
                    return {
                        key: value
                        for key, value in primary.items()
                        if key not in reserved_keys and value is not None
                    }
                return {}

            # Current seeded shape: {provider, model, dimensions, ...}
            if entry.get("provider") == provider:
                return {
                    key: value
                    for key, value in entry.items()
                    if key not in reserved_keys and value is not None
                }

            return {}

        try:
            # Agent-specific embedding config should win if present.
            if scope.agent_id:
                db = SessionLocal()
                try:
                    agent = db.query(Agent).filter(Agent.id == scope.agent_id).first()
                    if agent and isinstance(agent.settings, dict):
                        params = extract_params(
                            _get_capability_value(
                                agent.settings.get("model_config", {}),
                                capability,
                            )
                        )
                        if params:
                            return params
                finally:
                    db.close()

            # Ecosystem settings already cascade through admin defaults.
            ecosystem_settings = self.config_manager.get_all_settings_for_ecosystem(scope.ecosystem_id)
            return extract_params(
                _get_capability_value(
                    ecosystem_settings.get("model_config", {}),
                    capability,
                )
            )
        except (SQLAlchemyError, RuntimeError, ValueError, TypeError) as e:
            logger.warning(
                "Failed to resolve capability parameter overrides for %s/%s: %s",
                provider,
                capability,
                e,
            )
            return {}
    
    def _get_models_from_original_provider(self, provider: str) -> List[Dict[str, Any]]:
        """Get models using the original provider-specific discovery methods."""
        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            
            # Get ecosystem configuration
            config_manager = CascadingConfigManager()
            ecosystem_settings = config_manager.get_all_settings_for_ecosystem(1)  # Use system ecosystem for discovery
            
            # Create configuration for the provider
            cfg = {
                "providers": {
                    provider: {
                        "client_class": f"modules.providers.{provider}:Client",
                        "chat_model": None,
                        "embedding_model": None,
                        "reasoning_model": None
                    }
                },
                "providers_config": {
                    provider: {
                        "enabled": True,
                        "endpoint": None
                    }
                }
            }
            
            # Get the original provider client (not LiteLLM)
            # This will use the original provider-specific model discovery
            original_client = get_llm_client(provider, cfg, 1, agent_id=None, use_litellm=False)
            
            # Use the original provider's list_models method
            if hasattr(original_client, 'list_models'):
                models = original_client.list_models()
                logger.info(f"Retrieved {len(models)} models from original {provider} provider")
                return models
            else:
                logger.warning(f"Original {provider} provider does not have list_models method")
                return []
                
        except Exception as e:
            logger.error(f"Failed to get models from original {provider} provider: {e}")
            return []


# Global resolver instance
_unified_resolver = None

def get_unified_resolver() -> UnifiedModelResolver:
    """Get the global unified resolver instance."""
    global _unified_resolver
    if _unified_resolver is None:
        _unified_resolver = UnifiedModelResolver()
    return _unified_resolver

def resolve_model(scope: ModelResolutionScope) -> RuntimeCallSpec:
    """Convenience function to resolve a model using the global resolver."""
    return get_unified_resolver().resolve_model(scope)


def resolve_healthy_text_route(
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    capability: str = "text_generation",
) -> Optional[Tuple[str, str]]:
    """First currently-HEALTHY ``(provider, model)`` route for this scope.

    Walks the normal cascade (agent → ecosystem → admin → provider default) via
    :meth:`UnifiedModelResolver.resolve_with_fallbacks` with health checking on,
    and returns the highest-priority candidate whose provider circuit is healthy
    enough to serve. Returns ``None`` when *no* configured provider is currently
    healthy.

    This is the platform's canonical answer to "can this ecosystem serve text
    generation right now, and on what route?" It is the *coordinated* local
    fallback the platform can rely on when a cloud provider's circuit is open but
    a local/default provider (e.g. the ecosystem's ollama default) is up:
    ``resolve_with_fallbacks`` returns fully-coordinated ``(provider, model)``
    pairs, so — unlike a bare provider-name swap (the bug that disabled the old
    in-band fallback) — the result is safe to route to directly.

    Shared by the degradation health metric (don't pause when a healthy route
    exists), the background LLM-backbone gate (don't skip when local can serve),
    and the interactive turn guard (reroute instead of blocking).
    """
    try:
        resolver = get_unified_resolver()
        scope = ModelResolutionScope(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            capability=capability,
        )
        candidates = resolver.resolve_with_fallbacks(
            scope, check_health=True, include_unhealthy=False,
        )
        for candidate in candidates:
            # resolve_with_fallbacks returns unhealthy candidates only when NO
            # healthy one exists, so re-check is_healthy before trusting one.
            if candidate.is_healthy and candidate.provider and candidate.model:
                return (candidate.provider, candidate.model)
    except Exception:
        logger.debug(
            "resolve_healthy_text_route failed for ecosystem=%s agent=%s",
            ecosystem_id, agent_id, exc_info=True,
        )
    return None


# Compatibility methods for legacy code
# These methods are added to UnifiedModelResolver class to maintain compatibility
# with existing code that calls resolver.get_provider_for_capability() and resolver.get_model_for_capability()
