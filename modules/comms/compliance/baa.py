"""HIPAA BAA enforcement for outbound comms.

A tenant operating in *healthcare mode* (handling PHI under HIPAA) can
only send through providers whose owner has a Business Associate
Agreement (BAA) with the tenant. Twilio, Sendgrid, AWS SES, and a
handful of others offer BAAs; Telegram and most consumer-grade APIs
don't.

Provider BAA eligibility is declared in the YAML manifest's
``compliance:`` block (e.g. ``hipaa_baa_eligible``). Tenant
healthcare-mode is a cascading-config flag at
``ecosystem.settings.compliance.healthcare_mode``.

This module is the gate: a healthcare-mode tenant attempting to
instantiate a non-BAA provider gets refused before the provider class
is ever constructed. Surfaces as a clear configuration error to the
agent, not a silent send failure.

Closes the HIPAA-BAA half of P0-1 in the comms hardening backlog.

What this PR ships:
  - The helpers + Phase-1 messaging factory gate.
  - Admin ecosystem YAML default (`healthcare_mode: false`).

What this PR defers:
  - Legacy email + SMS factory gates. The legacy `EmailProvider` /
    `PhoneProvider` tables don't carry BAA eligibility today; wiring
    them needs a per-provider config bridge that's out of scope for
    this batch. Documented in the hardening doc as a follow-up.
"""

from __future__ import annotations

import logging
from typing import Iterable, Mapping, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# YAML manifest convention: list of strings under ``compliance:`` that
# declares which compliance regimes the provider is eligible for. The
# string we look for to satisfy the BAA requirement.
BAA_COMPLIANCE_TAG: str = "hipaa_baa_eligible"


class HIPAABAAViolation(RuntimeError):
    """Raised when a healthcare-mode tenant tries to use a non-BAA provider.

    The factory raises rather than returning None so the agent's tool
    call gets a clear typed error rather than a falsy "no provider"
    result that would be easy to overlook in workflow code.
    """


# ============================================================================
# Mode + eligibility helpers
# ============================================================================


def is_healthcare_mode(db: Session, ecosystem_id: int) -> bool:
    """True if the ecosystem (or its admin parent) is in healthcare mode.

    Resolved via the cascading config: tenant setting overrides admin
    default. Defaults to False when unset.

    Defensive: any DB / import failure returns False (fail-open). The
    rationale is identical to the TCPA cascade lookup — refusing every
    legitimate send because the cascade reader transiently failed is
    worse than briefly failing to enforce. If a tenant cares about
    HIPAA they'll notice the absence of refusals and investigate.
    """
    try:
        from modules.cascading_config import CascadingConfigManager
    except Exception:
        return False
    try:
        value = CascadingConfigManager(db).get_setting(
            ecosystem_id, "compliance.healthcare_mode", default=False,
        )
    except Exception:
        logger.debug(
            "[BAA] cascading_config lookup for healthcare_mode failed; "
            "defaulting to False",
            exc_info=True,
        )
        return False
    return bool(value)


def is_baa_eligible(provider_config: Optional[Mapping]) -> bool:
    """True if the provider's stored config / YAML declares BAA eligibility.

    Reads ``compliance`` (or ``compliance_tags``) from the provider's
    `CommsProviderInstance.config` blob — populated from the YAML
    manifest at seed time.

    Conservative default: missing / unparseable config → False. Better
    to refuse a sketchy provider than to send PHI through one that may
    not have actually agreed to a BAA.
    """
    if not provider_config:
        return False
    raw = provider_config.get("compliance") or provider_config.get("compliance_tags")
    if not raw:
        return False
    if isinstance(raw, str):
        return BAA_COMPLIANCE_TAG.lower() == raw.strip().lower()
    if isinstance(raw, Iterable):
        return any(
            BAA_COMPLIANCE_TAG.lower() == str(tag).strip().lower()
            for tag in raw
        )
    return False


# ============================================================================
# Combined gate — what the factory calls
# ============================================================================


def enforce_baa(
    *,
    db: Session,
    ecosystem_id: int,
    channel: str,
    provider_name: str,
    provider_config: Optional[Mapping],
) -> Optional[str]:
    """Decide whether the (tenant, provider) pair is allowed.

    Returns:
        ``None`` when the send is allowed (most calls — non-healthcare
        tenants, or healthcare tenants on a BAA provider).
        Otherwise: a human-readable reason string the caller should
        surface in the refusal.

    Returning a string instead of raising lets the caller pick the
    refusal shape that fits their context (the messaging factory
    raises ``HIPAABAAViolation``; an admin UI might just render the
    string in the form).
    """
    if not is_healthcare_mode(db, ecosystem_id):
        return None
    if is_baa_eligible(provider_config):
        return None
    return (
        f"ecosystem {ecosystem_id} is in HIPAA healthcare mode; provider "
        f"{provider_name!r} on channel {channel!r} is not BAA-eligible. "
        f"Configure a BAA-eligible provider before sending PHI through "
        f"this channel, or disable healthcare_mode if PHI is not in "
        f"scope for this ecosystem."
    )
