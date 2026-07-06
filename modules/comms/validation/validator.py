"""4-step provider validator.

Designed against a structural :class:`ValidatableProvider` Protocol so each
channel's ``BaseProvider`` can satisfy it without inheriting from a comms-
specific base. Phase 1+ subclasses just need to implement the four methods.

The validator:

  1. Checks every name returned by ``required_secrets()`` is set in the
     resolved secrets bundle.
  2. Awaits ``validate_auth()`` — provider hits its own no-op endpoint.
  3. Awaits ``validate_capabilities()`` — provider returns a per-capability
     bool dict; any False degrades the overall state.
  4. If ``messaging.receive_webhook`` is declared, awaits
     ``validate_webhook_registration()`` — provider confirms the webhook
     signing key is exchanged.

Network failures collapse into ``unreachable``; auth failures into
``misconfigured``; partial capability success into ``degraded``.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Protocol, Set, runtime_checkable

from modules.comms.validation.health_status import (
    ProviderHealthState,
    ProviderHealthStatus,
)

logger = logging.getLogger(__name__)


@runtime_checkable
class ValidatableProvider(Protocol):
    """Structural shape every comms provider must satisfy to be validated.

    The four methods correspond 1:1 to the validator's four steps.
    Implementers may raise on any step — the validator catches and converts
    to a typed health status.
    """

    name: str

    def required_secrets(self) -> List[str]: ...
    def supported_capabilities(self) -> Set[str]: ...

    async def validate_auth(self) -> bool: ...
    async def validate_capabilities(self) -> Mapping[str, bool]: ...

    # Optional — only called when 'messaging.receive_webhook' is declared.
    async def validate_webhook_registration(self) -> bool: ...


@dataclass(frozen=True)
class ValidationContext:
    """Per-call context passed to the validator.

    ``secrets`` is the resolved secret bundle for the provider — pulled
    from ``ecosystem.secrets`` by the caller. We pass it in rather than
    look it up here so the validator stays independent of the credential
    service.
    """
    ecosystem_id: int
    channel: str
    provider_name: str
    secrets: Mapping[str, Any]


class ProviderValidator:
    """Runs the 4-step validation against a provider instance."""

    WEBHOOK_CAPABILITY = "messaging.receive_webhook"

    async def validate(
        self,
        *,
        provider: ValidatableProvider,
        context: ValidationContext,
    ) -> ProviderHealthStatus:
        declared = set(provider.supported_capabilities() or set())

        # ----- step 1: secrets ---------------------------------------------
        missing = self._missing_secrets(provider, context.secrets)
        if missing:
            return ProviderHealthStatus.misconfigured(
                declared=declared,
                reason=(
                    f"missing secret(s): {sorted(missing)}; check "
                    f"ecosystem.secrets for {context.provider_name}"
                ),
            )

        # ----- step 2: auth handshake --------------------------------------
        t_start = time.monotonic()
        try:
            ok = await provider.validate_auth()
        except Exception as e:  # network or unexpected provider error
            return ProviderHealthStatus.unreachable(
                declared=declared,
                reason=f"validate_auth raised: {e}",
            )
        if not ok:
            return ProviderHealthStatus.misconfigured(
                declared=declared,
                reason="validate_auth returned False — credentials rejected",
            )

        # ----- step 3: capability ping -------------------------------------
        try:
            caps = await provider.validate_capabilities()
        except Exception as e:
            return ProviderHealthStatus.unreachable(
                declared=declared,
                reason=f"validate_capabilities raised: {e}",
            )

        available: Set[str] = {
            cap for cap, ok in (caps or {}).items() if ok and cap in declared
        }

        # ----- step 4: webhook registration --------------------------------
        if self.WEBHOOK_CAPABILITY in declared:
            try:
                wh_ok = await provider.validate_webhook_registration()
            except Exception as e:
                logger.warning(
                    "[COMMS_VALIDATOR] webhook registration check raised for "
                    "%s/%s/%s: %s",
                    context.ecosystem_id, context.channel, context.provider_name, e,
                )
                wh_ok = False
            if not wh_ok:
                # Webhook missing → drop just that capability, keep the rest.
                available.discard(self.WEBHOOK_CAPABILITY)

        latency_ms = (time.monotonic() - t_start) * 1000.0
        return ProviderHealthStatus.healthy(
            declared=declared,
            available=available,
            latency_ms=latency_ms,
        )

    # ----- helpers ---------------------------------------------------------

    @staticmethod
    def _missing_secrets(
        provider: ValidatableProvider, secrets: Mapping[str, Any]
    ) -> Set[str]:
        required = set(provider.required_secrets() or [])
        present = {k for k, v in (secrets or {}).items() if v not in (None, "")}
        return required - present
