"""
Communication-specific lifecycle hooks + non-CRUD endpoint handlers.

Wired in by
``imports/packages/platform/system/provider_kinds/communication.yaml``
as the kind's lifecycle hooks, ``extra_serializer``,
``oauth_status_resolver``, and ``extra_endpoints``.

Field-level behaviours here are byte-equal to the original
``modules/api/communication_providers.py`` so the migration is a no-op
for clients. One scoped change: a ``GET /{provider_id}`` "get one"
endpoint is added by the factory's standard CRUD surface. The legacy
router omitted it; the new shape is a strict superset and the new
endpoint follows the standard CRUD contract. Existing
list / create / update / delete / test / available-types routes are
preserved byte-equal.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import AdminPolicy
from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.communication_schemas import TestCommunicationRequest
from modules.database import get_db
from modules.models import (
    Agent,
    CommunicationProvider as CommunicationProviderModel,
    User,
)

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# OAuth status resolver (called by the factory at create + via the
# pre_update hook below at update)
# ──────────────────────────────────────────────────────────────────────


def _provider_requires_oauth(provider_name: str) -> bool:
    return provider_name == "slack"


def resolve_oauth_status(
    provider_name: Optional[str],
    provider_config: Dict[str, Any],
    current_status: Optional[str] = None,
) -> str:
    """Derive ``oauth_status`` from the provider type and its config.

    Byte-equal to the legacy ``_resolve_oauth_status`` in
    ``communication_providers.py``.

    - Non-Slack providers never require OAuth — return ``not_required``.
    - Slack providers with a ``bot_token`` or ``access_token`` in their
      config are ``authenticated`` regardless of what the current
      status field says.
    - If the caller passed an explicit non-trivial status
      (authenticated / connected / expired / error), preserve it.
    - Otherwise default to ``needs_auth``.
    """
    if not _provider_requires_oauth(provider_name or ""):
        return "not_required"

    config = provider_config or {}
    if config.get("bot_token") or config.get("access_token"):
        return "authenticated"

    if current_status in {"authenticated", "connected", "expired", "error"}:
        return current_status

    return "needs_auth"


# ──────────────────────────────────────────────────────────────────────
# Lifecycle hooks (referenced by communication.yaml)
# ──────────────────────────────────────────────────────────────────────


def pre_create_communication_provider(
    provider: CommunicationProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Validate agent_id (if provided) and seed default capabilities.

    Mirrors the existing create endpoint's:

    - 404 raise if ``agent_id`` is set but the agent doesn't exist in
      the calling ecosystem.
    - Default capabilities pulled from
      ``modules.communication_providers.factory.list_available_providers``
      when the caller didn't pass any.
    """
    agent_id = getattr(payload, "agent_id", None)
    if agent_id:
        ecosystem_id = provider.ecosystem_id
        agent = (
            db.query(Agent)
            .filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id)
            .first()
        )
        if not agent:
            raise HTTPException(
                status_code=404,
                detail="Agent not found for agent-specific provider",
            )

    if not getattr(provider, "capabilities", None):
        from modules.communication_providers.factory import list_available_providers

        available = list_available_providers()
        provider.capabilities = (
            available.get(provider.provider_name, {}).get("capabilities", {})
        )


def pre_update_communication_provider(
    provider: CommunicationProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Re-resolve ``oauth_status`` from the (possibly updated) config.

    The factory's update flow calls this hook after the payload's
    fields have been set on the ORM row. The legacy code does the same
    re-derivation right before commit.
    """
    provider.oauth_status = resolve_oauth_status(
        provider.provider_name,
        provider.provider_config or {},
        provider.oauth_status,
    )


# ──────────────────────────────────────────────────────────────────────
# Extra serializer — communication has a custom envelope
# ──────────────────────────────────────────────────────────────────────


def serialize_communication_extras(
    provider: CommunicationProviderModel,
    db: Session,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Provide the custom-envelope fields the standard serializer can't.

    The legacy ``_serialize_provider`` builds the whole envelope by
    hand because it needs:
    - Binding-derived counters (``binding_count`` /
      ``dependent_agent_count`` / ``blocked_agent_count``).
    - The ``watch_strategy: "deferred"`` literal.
    - ``created_at`` / ``updated_at`` rendered via ``.isoformat()``
      (the schema declares them as ``str``, not ``datetime``).
    - Falsy-value fallback for ``oauth_scopes`` and ``capabilities``
      (existing code: ``provider.oauth_scopes or []``).

    The factory's standard serializer runs first, then merges this
    dict on top — any field returned here wins.
    """
    from modules.models import AgentCommunicationBinding

    bindings = (
        db.query(AgentCommunicationBinding)
        .filter(
            (AgentCommunicationBinding.communication_provider_id == provider.id)
            | (AgentCommunicationBinding.provider_override_id == provider.id)
        )
        .all()
    )
    dependent_agent_ids = sorted(
        {int(b.agent_id) for b in bindings if b.agent_id is not None}
    )

    blocked_agent_count = (
        len(dependent_agent_ids)
        if provider.oauth_status
        not in {"authenticated", "connected", "not_required"}
        else 0
    )

    return {
        "oauth_scopes": provider.oauth_scopes or [],
        "capabilities": provider.capabilities or {},
        "binding_count": len(bindings),
        "dependent_agent_count": len(dependent_agent_ids),
        "blocked_agent_count": blocked_agent_count,
        "watch_strategy": "deferred",
        "created_at": (
            provider.created_at.isoformat() if provider.created_at else None
        ),
        "updated_at": (
            provider.updated_at.isoformat() if provider.updated_at else None
        ),
    }


# ──────────────────────────────────────────────────────────────────────
# Extra-endpoint handlers (referenced by communication.yaml)
# ──────────────────────────────────────────────────────────────────────


async def test_communication_provider(
    provider_id: int,
    payload: TestCommunicationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Send a test message via the configured provider.

    The factory's default ``POST /{id}/test`` returns canned health
    info; communication's variant actually sends a message via
    ``CommunicationService.send_message``. Wired in as an
    ``extra_endpoint`` so the kind config opts out of the default test
    endpoint (``supports_test_connection: false``).
    """
    require_admin_or_superuser(
        user=user,
        ecosystem_id=ecosystem_id,
        db=db,
        policy=AdminPolicy.LAX_MEMBERSHIP,
    )

    provider = (
        db.query(CommunicationProviderModel)
        .filter(
            CommunicationProviderModel.id == provider_id,
            CommunicationProviderModel.ecosystem_id == ecosystem_id,
            CommunicationProviderModel.is_active.is_(True),
        )
        .first()
    )
    if not provider:
        raise HTTPException(
            status_code=404,
            detail="Communication provider not found or inactive",
        )

    from modules.services.communication_service import CommunicationService

    results = CommunicationService(db, ecosystem_id).send_message(
        channel_id=payload.channel_id,
        text=payload.message,
        provider_id=provider.id,
    )

    success = all(r.success for r in results) if results else False
    return {
        "success": success,
        "results": [
            {
                "success": r.success,
                "provider_message_id": r.provider_message_id,
                "error_message": r.error_message,
                "timestamp": r.timestamp.isoformat() if r.timestamp else None,
            }
            for r in results
        ],
    }


async def get_available_provider_types(
    _user: User = Depends(current_active_user),
):
    """Static listing of provider types supported by the communication
    factory. No auth beyond ``current_active_user`` — informational."""
    from modules.communication_providers.factory import list_available_providers

    available = list_available_providers()
    return {
        "providers": [
            {
                "type": name,
                "name": info.get("display_name", name),
                "description": info.get("description", ""),
                "oauth_required": info.get("oauth_required", True),
                "capabilities": info.get("capabilities", {}),
            }
            for name, info in available.items()
        ]
    }
