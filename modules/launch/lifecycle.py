"""Lifecycle hooks for per-ecosystem launch convergence."""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def mark_ecosystem_create_convergence(
    db: Session,
    ecosystem_id: int,
    *,
    slug: Optional[str] = None,
) -> None:
    """API create path: provisioning + per-eco convergence (not platform-wide)."""
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.launch.convergence_policy import start_ecosystem_launch_convergence

    if ecosystem_id == ADMIN_ECOSYSTEM_ID:
        return
    try:
        start_ecosystem_launch_convergence(
            db,
            ecosystem_id,
            state_type="onboarding_burst",
            phase="vectorize",
            source="create",
            slug=slug,
        )
    except Exception as exc:
        logger.warning(
            "Could not start ecosystem launch convergence for %s: %s",
            ecosystem_id,
            exc,
        )


def mark_ecosystem_import_convergence(
    db: Session,
    ecosystem_id: int,
    *,
    slug: Optional[str] = None,
    source: str = "import",
) -> None:
    """ZIP import / content-heavy package apply: provisioning + import convergence."""
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.services.activity_readiness import mark_ecosystem_provisioning
    from modules.launch.convergence_policy import start_ecosystem_launch_convergence

    if ecosystem_id == ADMIN_ECOSYSTEM_ID:
        return
    try:
        mark_ecosystem_provisioning(db, ecosystem_id, slug=slug, source=source)
        start_ecosystem_launch_convergence(
            db,
            ecosystem_id,
            state_type="import",
            phase="vectorize",
            source=source,
            slug=slug,
        )
    except Exception as exc:
        logger.warning(
            "Could not mark import convergence for ecosystem %s: %s",
            ecosystem_id,
            exc,
        )
