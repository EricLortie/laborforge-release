"""
Per-tenant integration-provider kind enablement.

PR 7 of the integration-providers initiative.

Each ecosystem can declare an opt-in allowlist of integration-provider
kinds via ``Ecosystem.enabled_integration_kinds``. NULL means "all
kinds enabled" — the default that preserves pre-PR-7 behavior for
every existing ecosystem. A non-NULL value is an explicit allowlist
(empty list = no kinds enabled).

Resolution path (most to least specific):

1. Per-ecosystem ``enabled_integration_kinds`` column (this module's
   ``get_enabled_kinds_for_ecosystem``).
2. Module fallback: ``None`` (all kinds enabled).

A future enhancement may add a cascading-config platform default at the
admin ecosystem; for now the column is the only signal.

Public surface:

- ``is_kind_enabled(db, ecosystem_id, kind_slug)`` — fast boolean
  check used by the factory's per-endpoint guard.
- ``get_enabled_kinds_for_ecosystem(db, ecosystem_id)`` — returns
  ``set[str] | None`` (None = all). Used by the introspection
  endpoint to filter its response.
- ``KindDisabledError`` — raised from inside endpoints. The factory's
  guard turns it into a 404 with a descriptive body.
"""

from __future__ import annotations

import logging
from typing import Optional, Set

from fastapi import HTTPException
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class KindDisabledError(HTTPException):
    """Raised when a request hits a kind that the calling ecosystem has
    explicitly disabled. Renders as 404 because — from the caller's
    perspective — there's no such management surface here.

    The detail body names the kind and points at the
    admin remediation path so an operator (or a frontend showing the
    error) knows what to do.
    """

    def __init__(self, kind: str, ecosystem_id: int):
        super().__init__(
            status_code=404,
            detail={
                "error": "integration_kind_disabled",
                "kind": kind,
                "ecosystem_id": ecosystem_id,
                "message": (
                    f"The {kind!r} integration is not enabled for this "
                    f"ecosystem. An ecosystem admin can enable it via "
                    f"PATCH /api/ecosystems/{{id}} with an "
                    f"enabled_integration_kinds array that includes {kind!r}."
                ),
            },
        )
        self.kind = kind
        self.ecosystem_id = ecosystem_id


def get_enabled_kinds_for_ecosystem(
    db: Session,
    ecosystem_id: int,
) -> Optional[Set[str]]:
    """Return the set of enabled kind slugs, or ``None`` if all enabled.

    Resolution order: per-ecosystem column → cascading-config platform
    default → ``None``.
    """
    from modules.models import Ecosystem

    eco = (
        db.query(Ecosystem)
        .filter(Ecosystem.id == ecosystem_id)
        .first()
    )
    if eco is None:
        # No ecosystem? Don't fail open — return an empty set so the
        # factory rejects the request. Real "missing ecosystem" 404s
        # surface elsewhere.
        return set()

    raw = getattr(eco, "enabled_integration_kinds", None)
    if raw is not None:
        # Materialize to a set for fast lookups.
        return {str(s) for s in raw}

    # NULL means "all kinds enabled".
    return None


def is_kind_enabled(
    db: Session,
    ecosystem_id: int,
    kind: str,
) -> bool:
    """Fast boolean check: is this kind allowed for this ecosystem?

    ``None`` from ``get_enabled_kinds_for_ecosystem`` means "all
    enabled" — so any kind passes.
    """
    enabled = get_enabled_kinds_for_ecosystem(db, ecosystem_id)
    if enabled is None:
        return True
    return kind in enabled


def require_kind_enabled(
    db: Session,
    ecosystem_id: int,
    kind: str,
) -> None:
    """Raise ``KindDisabledError`` if the kind is not enabled.

    Used as a guard inside the factory's per-endpoint flow so that
    every CRUD / OAuth / watch / extras route returns the same 404
    body when the kind is disabled.
    """
    if not is_kind_enabled(db, ecosystem_id, kind):
        raise KindDisabledError(kind=kind, ecosystem_id=ecosystem_id)


