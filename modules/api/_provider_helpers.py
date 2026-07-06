"""
Shared helpers for the integration-provider API routers
(calendar/communication/email/project).

Scope: only the pieces that are byte-identical across the four routers and
encode no domain-specific policy. See ``docs/refactor/SLOP_REMEDIATION_PLAN.md``
(T1.2) for why ``_require_admin_or_superuser`` and ``_mask_sensitive_config``
intentionally stay per-router: those have genuine semantic variance
(distinct security policies and distinct sensitive-field allowlists).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from modules.log_handlers_utils import get_logger
from modules.services.agent_oauth_notification_service import (
    AgentOAuthNotificationService,
)

logger = get_logger(__name__)


def sync_provider_auth_notifications(
    provider: Any,
    db: Session,
    provider_type: str,
) -> None:
    """
    Fan a provider object into ``AgentOAuthNotificationService``.

    Used by the calendar / communication / email / project provider routers
    after CRUD operations to refresh the dependent-agent OAuth notification
    state. Swallow-and-warn on failure — notification sync is best-effort and
    must not break the surrounding CRUD request.

    Args:
        provider: A provider ORM instance with ``id`` and ``ecosystem_id``.
        db: Active SQLAlchemy session bound to the calling request.
        provider_type: Domain label passed through to the notification
            service, e.g. ``"calendar"``, ``"communication"``, ``"email"``,
            ``"project"``.
    """
    try:
        AgentOAuthNotificationService(
            db, provider.ecosystem_id
        ).sync_provider_oauth_notifications(
            provider_type=provider_type,
            provider=provider,
        )
    except Exception as exc:  # noqa: BLE001 — intentional swallow + warn
        logger.warning(
            "Failed to sync %s provider auth notifications for provider %s: %s",
            provider_type,
            getattr(provider, "id", "<unknown>"),
            exc,
        )
