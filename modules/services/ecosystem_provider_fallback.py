"""
Ecosystem Provider Fallback Service

Handles automatic provider switching when a provider experiences failures
at the ecosystem level. This service:
- Detects when a provider is unhealthy
- Switches affected agents to fallback providers dynamically
- Tracks provider switch history for rollback

Provider candidates are discovered DYNAMICALLY from the CascadingConfigManager
and filtered to text-generation LLMs via
`modules.providers.factory.is_text_generation_provider` — the single source of
truth shared with the LLM client factory and the self-healing integrity task.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from dataclasses import dataclass

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.providers.factory import is_text_generation_provider


logger = logging.getLogger(__name__)


@dataclass
class ProviderSwitchResult:
    """Result of a provider switch operation."""
    success: bool
    ecosystem_id: int
    original_provider: str
    new_provider: str
    agents_switched: int
    agents_failed: List[int]
    reason: str
    switched_at: Optional[datetime] = None


class EcosystemProviderFallbackService:
    """
    Service for switching ecosystem agents to fallback providers.

    When a provider experiences widespread failures, this service can
    switch all agents in an ecosystem to a healthier fallback provider.

    Provider selection is DYNAMIC - determined at runtime from:
    1. Providers enabled in the ecosystem's CascadingConfig
    2. Provider health status (circuit breaker state)
    3. API key availability
    4. Filtered to text-generation LLMs via `is_text_generation_provider`
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID
        self._health_service = None
        self._config_manager = None

    @property
    def health_service(self):
        """Lazy load provider health service."""
        if self._health_service is None:
            from modules.services.provider_health_service import ProviderHealthService
            self._health_service = ProviderHealthService(self.db)
        return self._health_service

    @property
    def config_manager(self):
        """Lazy load cascading config manager."""
        if self._config_manager is None:
            from modules.cascading_config import CascadingConfigManager
            self._config_manager = CascadingConfigManager()
        return self._config_manager

    def _get_available_providers(self, ecosystem_id: int) -> List[str]:
        """
        Get list of LLM providers available in an ecosystem.

        Queries the CascadingConfigManager to get dynamically configured
        providers, filtering to only include LLM-capable providers.

        Args:
            ecosystem_id: Ecosystem to check

        Returns:
            List of LLM provider names enabled in this ecosystem
        """
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            providers = set()

            # Primary source: model_config text_generation provider
            model_config = settings.get("model_config", {})
            # text_generation is polymorphic: flat {provider,model} OR cascade
            # {primary,fallbacks}. A raw .get("provider") returns None on the
            # cascade shape (the platform steady state), missing the primary
            # provider when building the breaker fallback set. Normalize both reads.
            from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
            text_gen = model_config.get("text_generation", {})
            tg_provider, _ = resolve_text_generation_provider_model(text_gen)
            if tg_provider:
                providers.add(tg_provider)

            # Also check model_config fallback if present
            text_gen_fallback = model_config.get("text_generation_fallback", {})
            fb_provider, _ = resolve_text_generation_provider_model(text_gen_fallback)
            if fb_provider:
                providers.add(fb_provider)

            # Check provider_configs for any enabled LLM providers
            provider_configs = settings.get("provider_configs", {})
            for provider_name, config in provider_configs.items():
                if not is_text_generation_provider(provider_name):
                    continue
                if config.get("is_enabled", True):
                    providers.add(provider_name)

            # `model_config.text_generation*` may also have been seeded with a
            # non-LLM provider in degenerate configs. Filter again as the final
            # guarantee — every name returned satisfies is_text_generation_provider.
            return [p for p in providers if is_text_generation_provider(p)]

        except Exception as e:
            logger.warning(f"[FALLBACK] Error getting available providers: {e}")
            return []

    def _has_api_key(self, provider: str, ecosystem_id: int) -> bool:
        """
        Check if an API key exists and is active for a provider.

        Args:
            provider: Provider name
            ecosystem_id: Ecosystem to check

        Returns:
            True if an active API key exists, or the provider is a keyless local
            backend (which needs no key to serve).
        """
        # Keyless local backends (ollama, localai, …) serve without any API key.
        # The old key-only check excluded them, so a healthy local provider was
        # never selectable as a fallback when a cloud provider's circuit opened —
        # exactly the local-first case this fallback should cover.
        from modules.providers.factory import is_keyless_local_provider

        if is_keyless_local_provider(provider):
            return True

        try:
            from modules.ecosystem_api_keys import EcosystemAPIKeyManager

            return EcosystemAPIKeyManager.has_api_key(self.db, ecosystem_id, provider)
        except Exception as e:
            logger.warning(f"[FALLBACK] Error checking API key for {provider}: {e}")
            return False

    async def is_provider_healthy(self, provider: str) -> bool:
        """
        Check if a provider is healthy enough to use.

        Uses the provider health service to check circuit breaker state.
        """
        try:
            # Use synchronous is_healthy method
            return self.health_service.is_healthy(provider)
        except Exception as e:
            logger.warning(f"[FALLBACK] Error checking provider health: {e}")
            return True  # Assume healthy on error

    async def get_healthy_fallback(
        self,
        failed_provider: str,
        ecosystem_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Get the first healthy fallback provider for a failed provider.

        DYNAMIC SELECTION: Queries available providers from CascadingConfig
        and filters by health status. No hardcoded fallback chains.

        Args:
            failed_provider: The provider that has failed
            ecosystem_id: Ecosystem to find fallbacks for (defaults to self.ecosystem_id)

        Returns:
            Name of a healthy fallback provider, or None if none available
        """
        eco_id = ecosystem_id or self.ecosystem_id

        # Get all available providers in this ecosystem
        available_providers = self._get_available_providers(eco_id)

        # Filter out the failed provider
        candidates = [p for p in available_providers if p != failed_provider]

        if not candidates:
            logger.warning(
                f"[FALLBACK] No alternative providers available in ecosystem {eco_id}"
            )
            return None

        # Check each candidate for health and API key availability
        for candidate in candidates:
            # Must have an API key
            if not self._has_api_key(candidate, eco_id):
                logger.debug(f"[FALLBACK] Skipping {candidate}: no API key")
                continue

            # Must be healthy (circuit not open)
            if await self.is_provider_healthy(candidate):
                logger.info(
                    f"[FALLBACK] Selected {candidate} as fallback for {failed_provider}"
                )
                return candidate
            else:
                logger.debug(f"[FALLBACK] Skipping {candidate}: unhealthy")

        logger.warning(
            f"[FALLBACK] No healthy providers with API keys found in ecosystem {eco_id}"
        )
        return None

    async def switch_ecosystem_provider(
        self,
        ecosystem_id: int,
        new_provider: str,
        reason: str,
        failed_provider: Optional[str] = None,
    ) -> ProviderSwitchResult:
        """
        Switch all agents in an ecosystem to a new provider.

        Args:
            ecosystem_id: ID of the ecosystem to switch
            new_provider: Provider to switch agents to
            reason: Reason for the switch (for audit trail)
            failed_provider: Optional - only switch agents using this provider

        Returns:
            ProviderSwitchResult with switch details
        """
        # Defense-in-depth: refuse to write a non-LLM provider onto agents
        # even if upstream candidate selection is buggy. The original incident
        # had `auto_fallback_ecosystem` write `agent.provider="heygen"`
        # platform-wide because the candidate filter missed video providers;
        # this guard makes that class of bug a loud no-op instead of a silent
        # database corruption.
        if not is_text_generation_provider(new_provider):
            logger.error(
                "[FALLBACK] Refusing to switch ecosystem %s agents to non-LLM "
                "provider %r (failed=%r, reason=%r). Caller should be filtering "
                "candidates via is_text_generation_provider.",
                ecosystem_id, new_provider, failed_provider, reason,
            )
            return ProviderSwitchResult(
                success=False,
                ecosystem_id=ecosystem_id,
                original_provider=failed_provider or "unknown",
                new_provider=new_provider,
                agents_switched=0,
                agents_failed=[],
                reason=f"Refused: {new_provider!r} is not a text-generation LLM provider",
            )

        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id
        ).first()

        if not ecosystem:
            return ProviderSwitchResult(
                success=False,
                ecosystem_id=ecosystem_id,
                original_provider=failed_provider or "unknown",
                new_provider=new_provider,
                agents_switched=0,
                agents_failed=[],
                reason=f"Ecosystem {ecosystem_id} not found",
            )

        # Find agents to switch
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,
        )

        if failed_provider:
            query = query.filter(Agent.provider == failed_provider)

        agents = query.all()

        if not agents:
            return ProviderSwitchResult(
                success=True,
                ecosystem_id=ecosystem_id,
                original_provider=failed_provider or "unknown",
                new_provider=new_provider,
                agents_switched=0,
                agents_failed=[],
                reason="No agents to switch",
                switched_at=datetime.now(timezone.utc),
            )

        # Switch each agent
        switched = 0
        failed = []

        for agent in agents:
            try:
                original = agent.provider
                agent.provider = new_provider

                # Store original provider in settings for potential rollback
                agent_settings = agent.settings or {}
                if "provider_switch_history" not in agent_settings:
                    agent_settings["provider_switch_history"] = []
                agent_settings["provider_switch_history"].append({
                    "original": original,
                    "new": new_provider,
                    "reason": reason,
                    "switched_at": datetime.now(timezone.utc).isoformat(),
                })
                agent.settings = agent_settings

                switched += 1
                logger.info(
                    f"[FALLBACK] Switched agent {agent.id} ({agent.name}) "
                    f"from {original} to {new_provider}"
                )
            except Exception as e:
                logger.error(f"[FALLBACK] Failed to switch agent {agent.id}: {e}")
                failed.append(agent.id)

        try:
            self.db.commit()
            logger.info(
                f"[FALLBACK] Ecosystem {ecosystem_id} provider switch complete: "
                f"{switched} agents switched to {new_provider}, {len(failed)} failed"
            )
        except Exception as e:
            logger.error(f"[FALLBACK] Failed to commit provider switch: {e}")
            self.db.rollback()
            return ProviderSwitchResult(
                success=False,
                ecosystem_id=ecosystem_id,
                original_provider=failed_provider or "unknown",
                new_provider=new_provider,
                agents_switched=0,
                agents_failed=[a.id for a in agents],
                reason=f"Database commit failed: {e}",
            )

        return ProviderSwitchResult(
            success=len(failed) == 0,
            ecosystem_id=ecosystem_id,
            original_provider=failed_provider or "multiple",
            new_provider=new_provider,
            agents_switched=switched,
            agents_failed=failed,
            reason=reason,
            switched_at=datetime.now(timezone.utc),
        )

    async def auto_fallback_ecosystem(
        self,
        ecosystem_id: int,
        failed_provider: str,
        reason: str,
    ) -> ProviderSwitchResult:
        """
        Disabled. Returns a no-op result without mutating any agent.

        This path used to swap `agent.provider` to a "healthy" alternative
        when a provider's circuit opened (see `switch_ecosystem_provider`
        below — it iterates agents and writes `agent.provider = new_provider`
        without touching `agent.model`). The platform is openrouter-only in
        practice, and OpenRouter model names (e.g. `deepseek/deepseek-v4-flash`)
        are not valid against any other provider's API. Every "successful"
        fallback therefore corrupted agents into a state where every chat
        call returned `litellm.BadRequestError: invalid model ID` — visible
        in `provider_call_attempts` as ~170 failures per throttle event,
        with `provider='openai', model='deepseek/deepseek-v4-flash'`.

        LiteLLM's `completion(..., fallbacks=[...])` is the right primitive
        for transient retries within a known-compatible model set; the
        DB-mutating swap layer is not. Re-enabling this requires fixing
        the model-coordination bug at `switch_ecosystem_provider` (the
        for-loop at the top of that method writes only `provider`, not
        `model`) AND wiring real model-mapping into `get_healthy_fallback`.

        Manual `switch_ecosystem_provider` (called from admin tools) is
        intentionally still callable — operators who explicitly request a
        switch take responsibility for the model side.
        """
        logger.info(
            "[FALLBACK] auto_fallback_ecosystem disabled (eco=%s, failed_provider=%s); "
            "leaving agents unchanged. LiteLLM handles transient retries upstream.",
            ecosystem_id, failed_provider,
        )
        return ProviderSwitchResult(
            success=True,
            ecosystem_id=ecosystem_id,
            original_provider=failed_provider,
            new_provider=failed_provider,
            agents_switched=0,
            agents_failed=[],
            reason="auto_fallback disabled — see auto_fallback_ecosystem docstring",
        )

        # Unreachable below — preserved so the manual switch path stays compilable.
        # Find a healthy fallback dynamically
        fallback = await self.get_healthy_fallback(failed_provider, ecosystem_id)

        if not fallback:
            logger.error(
                f"[FALLBACK] No healthy fallback available for {failed_provider}"
            )
            return ProviderSwitchResult(
                success=False,
                ecosystem_id=ecosystem_id,
                original_provider=failed_provider,
                new_provider="none",
                agents_switched=0,
                agents_failed=[],
                reason="No healthy fallback provider available",
            )

        logger.info(
            f"[FALLBACK] Auto-switching ecosystem {ecosystem_id} "
            f"from {failed_provider} to {fallback}"
        )

        return await self.switch_ecosystem_provider(
            ecosystem_id=ecosystem_id,
            new_provider=fallback,
            reason=f"Auto-fallback: {reason}",
            failed_provider=failed_provider,
        )

    async def rollback_provider_switch(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Rollback agents to their previous provider.

        Args:
            ecosystem_id: ID of the ecosystem
            agent_id: Optional - only rollback specific agent

        Returns:
            Dict with rollback results
        """
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
        )

        if agent_id:
            query = query.filter(Agent.id == agent_id)

        agents = query.all()

        rolled_back = 0
        failed = []

        for agent in agents:
            try:
                settings = agent.settings or {}
                history = settings.get("provider_switch_history", [])

                if not history:
                    continue

                # Get the most recent switch
                last_switch = history.pop()
                original_provider = last_switch.get("original")

                if original_provider:
                    agent.provider = original_provider
                    agent.settings = settings
                    rolled_back += 1
                    logger.info(
                        f"[FALLBACK] Rolled back agent {agent.id} to {original_provider}"
                    )
            except Exception as e:
                logger.error(f"[FALLBACK] Failed to rollback agent {agent.id}: {e}")
                failed.append(agent.id)

        try:
            self.db.commit()
        except Exception as e:
            logger.error(f"[FALLBACK] Failed to commit rollback: {e}")
            self.db.rollback()
            return {
                "success": False,
                "error": str(e),
            }

        return {
            "success": len(failed) == 0,
            "rolled_back": rolled_back,
            "failed": failed,
        }
