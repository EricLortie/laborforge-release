"""Messaging-provider factory + per-channel router resolution.

The factory is intentionally narrower than the email/phone factories:
it doesn't track "default" or "is_active" itself — that lives in
:class:`CommsProviderInstance` (Phase 0). The factory just instantiates
a provider class given a name + tenant config.

Routing — picking *which* provider to use for a given (ecosystem,
channel, purpose) — happens in the Phase 0 routing layer
(``modules.comms.routing.build_router``). The agent-facing MCP tool
calls the router first, then this factory to instantiate the resolved
provider name.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Type

from sqlalchemy.orm import Session

from modules.messaging_providers.base import BaseMessagingProvider
from modules.models import CommsProviderInstance

logger = logging.getLogger(__name__)


class MessagingProviderFactory:
    """Registry of messaging-provider classes by ``name``.

    Providers register themselves at import time via
    :meth:`register_provider` (see ``twilio_whatsapp.py`` and
    ``telegram.py`` for examples).
    """

    _providers: Dict[str, Type[BaseMessagingProvider]] = {}

    @classmethod
    def register_provider(
        cls, name: str, provider_class: Type[BaseMessagingProvider]
    ) -> None:
        cls._providers[name] = provider_class
        logger.info("Registered messaging provider: %s", name)

    @classmethod
    def get_provider_class(cls, name: str) -> Type[BaseMessagingProvider]:
        if name not in cls._providers:
            raise ValueError(
                f"Messaging provider {name!r} not registered. "
                f"Available: {sorted(cls._providers.keys())}"
            )
        return cls._providers[name]

    @classmethod
    def get_registered(cls) -> list:
        return sorted(cls._providers.keys())


def get_messaging_provider(
    *,
    name: str,
    ecosystem_id: int,
    db: Session,
    instance_id: Optional[int] = None,
    instance: Optional[CommsProviderInstance] = None,
) -> BaseMessagingProvider:
    """Instantiate a configured provider for this ecosystem.

    Looks up the per-tenant ``CommsProviderInstance`` row to pull the
    config + health state. Refuses to instantiate if the row is in
    state ``misconfigured`` or ``unreachable`` — those rows don't go
    live for agents until the Phase 0 validator transitions them.

    Pass ``instance`` when the caller has already loaded the enabled row
    (e.g. the inbound webhook, which needs it for dispatch anyway) to skip
    a redundant query — the health/BAA gates still run on it.

    Raises ``ValueError`` if the row is missing; raises ``RuntimeError``
    if the row exists but isn't healthy. Both messages name the
    underlying provider so log search is easy.
    """
    cls = MessagingProviderFactory.get_provider_class(name)

    if instance is None:
        q = db.query(CommsProviderInstance).filter(
            CommsProviderInstance.ecosystem_id == ecosystem_id,
            CommsProviderInstance.provider_name == name,
            CommsProviderInstance.enabled.is_(True),
        )
        if instance_id is not None:
            q = q.filter(CommsProviderInstance.id == instance_id)
        instance = q.first()

    if instance is None:
        raise ValueError(
            f"No enabled CommsProviderInstance for {name!r} in "
            f"ecosystem {ecosystem_id} — configure it via /admin/comms or "
            f"see docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md"
        )

    if instance.state in ("misconfigured", "unreachable"):
        raise RuntimeError(
            f"Provider {name!r} for ecosystem {ecosystem_id} is in state "
            f"{instance.state!r} (last_error: {instance.last_error}); "
            f"the validator must transition it to healthy/degraded "
            f"before sends are accepted."
        )

    # Resolve encrypted secrets (bot token, auth token, webhook secret) out
    # of the credential store into the config the provider class expects.
    # Plaintext-in-config rows fall through unchanged (back-compat).
    from modules.services.messaging_provider_runtime import hydrate_messaging_secrets
    resolved_config = hydrate_messaging_secrets(
        db,
        ecosystem_id,
        provider_name=name,
        secrets_ref=str(instance.secrets_ref or ""),
        config=dict(instance.config or {}),
    )

    # HIPAA BAA gate (P0-1 final piece) — refuses to instantiate a
    # non-BAA provider for healthcare-mode tenants. Lives at the factory
    # so the agent never gets a working provider object it shouldn't
    # have access to in the first place.
    from modules.comms.compliance import HIPAABAAViolation, enforce_baa
    baa_block = enforce_baa(
        db=db,
        ecosystem_id=ecosystem_id,
        channel=str(instance.channel),
        provider_name=name,
        provider_config=resolved_config,
    )
    if baa_block is not None:
        raise HIPAABAAViolation(baa_block)

    return cls(
        ecosystem_id=ecosystem_id,
        config=resolved_config,
    )


# ============================================================================
# Auto-registration of bundled providers
# ============================================================================

# Each provider module self-registers on import. Wrap in try/except so a
# bad import in one provider doesn't prevent the rest from registering.

try:
    from modules.messaging_providers import twilio_whatsapp  # noqa: F401
except Exception as e:
    logger.warning("twilio_whatsapp messaging provider not available: %s", e)

try:
    from modules.messaging_providers import telegram  # noqa: F401
except Exception as e:
    logger.warning("telegram messaging provider not available: %s", e)

try:
    from modules.messaging_providers import twilio_rcs  # noqa: F401
except Exception as e:
    logger.warning("twilio_rcs messaging provider not available: %s", e)
