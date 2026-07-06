"""
Seed LLM Availability Service

Checks LLM provider availability before seeding and tracks skipped steps
for later recovery. This enables fail-fast behavior when providers have
credit exhaustion or other issues.

Usage:
    service = SeedLLMAvailabilityService(db, ecosystem_id)
    status = await service.check_availability()

    if not status.llm_available:
        # Skip LLM-dependent steps
        logger.warning(f"LLM unavailable: {status.reason}")
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class LLMUnavailabilityReason(Enum):
    """Reasons why LLM might be unavailable."""
    AVAILABLE = "available"
    NO_CREDITS = "no_credits"
    RATE_LIMITED = "rate_limited"
    AUTH_FAILED = "auth_failed"
    CIRCUIT_OPEN = "circuit_open"
    PROVIDER_ERROR = "provider_error"
    NO_PROVIDER_CONFIGURED = "no_provider_configured"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"


@dataclass
class LLMAvailabilityStatus:
    """Status of LLM availability for seeding."""
    llm_available: bool
    reason: LLMUnavailabilityReason
    provider: Optional[str] = None
    model: Optional[str] = None
    error_message: Optional[str] = None
    retry_after_seconds: Optional[int] = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "llm_available": self.llm_available,
            "reason": self.reason.value,
            "provider": self.provider,
            "model": self.model,
            "error_message": self.error_message,
            "retry_after_seconds": self.retry_after_seconds,
            "checked_at": self.checked_at.isoformat(),
        }


@dataclass
class SkippedSeedStep:
    """A seed step that was skipped due to LLM unavailability."""
    step_name: str
    step_type: str  # "branding", "conversation", "memory", "embedding"
    entity_type: Optional[str] = None  # "ecosystem", "agent", etc.
    entity_id: Optional[int] = None
    reason: str = ""
    skipped_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class SeedLLMAvailabilityService:
    """
    Service to check LLM availability and track skipped steps during seeding.

    This service provides:
    1. Pre-seed availability check with fail-fast detection
    2. Tracking of skipped LLM-dependent steps
    3. Recovery information for later retries
    """

    def __init__(self, db: Session, ecosystem_id: int = 1):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._skipped_steps: List[SkippedSeedStep] = []
        self._availability_status: Optional[LLMAvailabilityStatus] = None

    @property
    def skipped_steps(self) -> List[SkippedSeedStep]:
        return self._skipped_steps

    @property
    def last_status(self) -> Optional[LLMAvailabilityStatus]:
        return self._availability_status

    def check_availability(self, force_check: bool = False) -> LLMAvailabilityStatus:
        """
        Check if LLM is available for seeding operations.

        This performs:
        1. Circuit breaker state check
        2. Credential validation
        3. Optional: minimal API health check

        Args:
            force_check: If True, performs actual API call to verify

        Returns:
            LLMAvailabilityStatus with availability info
        """
        try:
            # Get default provider from ecosystem settings
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db, self.ecosystem_id)
            settings = config_manager.get_merged_settings()

            # Get default LLM provider
            default_models = settings.get("default_models", {})
            provider = default_models.get("llm_provider", "openrouter")
            # Strip the provider prefix from the "provider:model" chat entry with
            # the canonical parser. A naive split(":")[-1] mangles Ollama model
            # names (which are "model:tag"): "ollama:qwen3:8b" -> "8b", a model
            # the provider then 404s on, scoring local-model health critical and
            # spuriously degrading every local-mode ecosystem. The parser splits
            # on the FIRST colon only, preserving the tag — "ollama:qwen3:8b" ->
            # ("ollama", "qwen3:8b"). Cloud (slash) model names were unaffected,
            # which is why this only ever bit local mode.
            from modules.services.model_name_parser import parse_provider_model
            _chat_entry = default_models.get("chat", "")
            model = parse_provider_model(_chat_entry)[1] if _chat_entry else None

            if not provider:
                self._availability_status = LLMAvailabilityStatus(
                    llm_available=False,
                    reason=LLMUnavailabilityReason.NO_PROVIDER_CONFIGURED,
                    error_message="No default LLM provider configured",
                )
                return self._availability_status

            # Check circuit breaker state
            try:
                from modules.services.provider_health_service import (
                    ProviderHealthService,
                    CircuitState,
                )

                health_service = ProviderHealthService()
                circuit = health_service.get_circuit_state(provider, model, self.ecosystem_id)

                if circuit.state == CircuitState.OPEN:
                    reason = LLMUnavailabilityReason.CIRCUIT_OPEN
                    error_msg = f"Circuit breaker open for {provider}"

                    # Check if it's a credit/auth issue
                    if circuit.last_error_type == "auth":
                        reason = LLMUnavailabilityReason.AUTH_FAILED
                        error_msg = "Authentication failed - check API key"
                    elif circuit.last_error_type == "rate_limited":
                        reason = LLMUnavailabilityReason.RATE_LIMITED
                        error_msg = "Rate limited by provider"
                    elif "402" in str(circuit.last_error_message) or "credit" in str(circuit.last_error_message).lower():
                        reason = LLMUnavailabilityReason.NO_CREDITS
                        error_msg = "No credits available - payment required"

                    self._availability_status = LLMAvailabilityStatus(
                        llm_available=False,
                        reason=reason,
                        provider=provider,
                        model=model,
                        error_message=error_msg,
                        retry_after_seconds=circuit.recovery_timeout_seconds,
                    )
                    return self._availability_status

            except ImportError:
                logger.debug("Provider health service not available, skipping circuit check")
            except Exception as e:
                logger.debug(f"Circuit breaker check failed: {e}")

            # Check credentials exist
            try:
                from modules.services.credential_service import UnifiedCredentialService

                cred_service = UnifiedCredentialService(self.db, self.ecosystem_id)
                creds = cred_service.get_provider_credentials(provider)

                if not creds.api_key:
                    self._availability_status = LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.AUTH_FAILED,
                        provider=provider,
                        error_message=f"No API key configured for {provider}",
                    )
                    return self._availability_status

                if creds.is_expired:
                    self._availability_status = LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.AUTH_FAILED,
                        provider=provider,
                        error_message=f"API key expired for {provider}",
                    )
                    return self._availability_status

            except Exception as e:
                logger.warning(f"Credential check failed: {e}")

            # Optional: perform actual API call to verify
            if force_check:
                status = self._perform_health_check(provider, model)
                if status:
                    return status

            # All checks passed
            self._availability_status = LLMAvailabilityStatus(
                llm_available=True,
                reason=LLMUnavailabilityReason.AVAILABLE,
                provider=provider,
                model=model,
            )
            return self._availability_status

        except Exception as e:
            logger.error(f"LLM availability check failed: {e}")
            self._availability_status = LLMAvailabilityStatus(
                llm_available=False,
                reason=LLMUnavailabilityReason.UNKNOWN,
                error_message=str(e),
            )
            return self._availability_status

    def _perform_health_check(self, provider: str, model: Optional[str]) -> Optional[LLMAvailabilityStatus]:
        """
        Perform actual API call to verify provider is working.

        This is a minimal check that tries to make a small request
        to detect credit exhaustion or other issues early.
        """
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.providers.factory import get_llm_client

            config_manager = CascadingConfigManager(self.db, self.ecosystem_id)
            settings = config_manager.get_merged_settings()

            # Try to create client with health check
            try:
                client = get_llm_client(
                    provider,
                    settings,
                    ecosystem_id=self.ecosystem_id,
                    check_health=True,
                    model=model,
                )
                # If we get here, client creation succeeded
                return None  # No error status to return

            except Exception as client_error:
                error_str = str(client_error).lower()

                # Detect specific error types
                if "402" in error_str or "credit" in error_str or "payment" in error_str or "insufficient" in error_str:
                    return LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.NO_CREDITS,
                        provider=provider,
                        model=model,
                        error_message="No credits available - payment required (402)",
                    )
                elif "401" in error_str or "auth" in error_str or "unauthorized" in error_str:
                    return LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.AUTH_FAILED,
                        provider=provider,
                        model=model,
                        error_message="Authentication failed - check API key",
                    )
                elif "429" in error_str or "rate" in error_str:
                    return LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.RATE_LIMITED,
                        provider=provider,
                        model=model,
                        error_message="Rate limited by provider",
                    )
                elif "timeout" in error_str:
                    return LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.TIMEOUT,
                        provider=provider,
                        model=model,
                        error_message="Provider timeout",
                    )
                else:
                    return LLMAvailabilityStatus(
                        llm_available=False,
                        reason=LLMUnavailabilityReason.PROVIDER_ERROR,
                        provider=provider,
                        model=model,
                        error_message=str(client_error)[:200],
                    )

        except Exception as e:
            logger.warning(f"Health check failed: {e}")
            return None

    def record_skipped_step(
        self,
        step_name: str,
        step_type: str,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        reason: str = "",
    ) -> None:
        """
        Record a step that was skipped due to LLM unavailability.

        Args:
            step_name: Human-readable name of the step
            step_type: Category (branding, conversation, memory, embedding)
            entity_type: Type of entity (ecosystem, agent, etc.)
            entity_id: ID of the entity
            reason: Additional context
        """
        step = SkippedSeedStep(
            step_name=step_name,
            step_type=step_type,
            entity_type=entity_type,
            entity_id=entity_id,
            reason=reason or (self._availability_status.error_message if self._availability_status else "LLM unavailable"),
        )
        self._skipped_steps.append(step)
        logger.info(f"Recorded skipped step: {step_name} ({step_type}) - {reason}")

    def get_recovery_summary(self) -> Dict[str, Any]:
        """
        Get a summary of skipped steps for recovery.

        Returns:
            Dictionary with recovery information that can be persisted
            and used to retry failed steps later.
        """
        steps_by_type: Dict[str, List[Dict[str, Any]]] = {}

        for step in self._skipped_steps:
            if step.step_type not in steps_by_type:
                steps_by_type[step.step_type] = []
            steps_by_type[step.step_type].append({
                "step_name": step.step_name,
                "entity_type": step.entity_type,
                "entity_id": step.entity_id,
                "reason": step.reason,
                "skipped_at": step.skipped_at.isoformat(),
            })

        return {
            "total_skipped": len(self._skipped_steps),
            "llm_status": self._availability_status.to_dict() if self._availability_status else None,
            "steps_by_type": steps_by_type,
            "recovery_commands": self._generate_recovery_commands(),
        }

    def _generate_recovery_commands(self) -> List[str]:
        """Generate CLI commands to recover skipped steps."""
        commands = []

        step_types = set(s.step_type for s in self._skipped_steps)

        if "branding" in step_types:
            commands.append("laborforge seed --branding-only")
        if "conversation" in step_types:
            commands.append("laborforge seed --conversations-only")
        if "memory" in step_types:
            commands.append("laborforge seed --memories-only")
        if "embedding" in step_types:
            commands.append("laborforge seed --embeddings-only")

        if not commands and self._skipped_steps:
            commands.append("laborforge seed --retry-failed")

        return commands

    def save_recovery_state(self, run_id: str) -> str:
        """
        Save recovery state to a JSON file for later use.

        Args:
            run_id: Unique identifier for this seed run

        Returns:
            Path to the saved recovery file
        """
        import json
        from pathlib import Path

        recovery_dir = Path("/app/logs/reset_results") / run_id
        recovery_dir.mkdir(parents=True, exist_ok=True)

        recovery_file = recovery_dir / "recovery_state.json"

        recovery_data = {
            "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "ecosystem_id": self.ecosystem_id,
            **self.get_recovery_summary(),
        }

        with open(recovery_file, "w") as f:
            json.dump(recovery_data, f, indent=2)

        logger.info(f"Saved recovery state to {recovery_file}")
        return str(recovery_file)


# Module-level convenience functions
_global_availability_service: Optional[SeedLLMAvailabilityService] = None


def get_seed_llm_service(db: Session, ecosystem_id: int = 1) -> SeedLLMAvailabilityService:
    """Get or create the global seed LLM availability service."""
    global _global_availability_service
    if _global_availability_service is None:
        _global_availability_service = SeedLLMAvailabilityService(db, ecosystem_id)
    return _global_availability_service


def reset_seed_llm_service() -> None:
    """Reset the global service (for testing or new seed runs)."""
    global _global_availability_service
    _global_availability_service = None


def check_llm_for_seeding(db: Session, ecosystem_id: int = 1, force_check: bool = False) -> LLMAvailabilityStatus:
    """
    Quick check if LLM is available for seeding.

    This is the main entry point for seed scripts to check availability
    before attempting LLM-dependent operations.
    """
    service = get_seed_llm_service(db, ecosystem_id)
    return service.check_availability(force_check=force_check)
