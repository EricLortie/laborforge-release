"""
Seed: Platform Instance Identity

Creates/ensures a DB-backed instance identity used to sign the public Instance Card.

This identity is intentionally stored in the database (admin ecosystem settings),
so it rotates when the database is reset/reseeded.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.services.platform_instance_service import PlatformInstanceService

logger = logging.getLogger(__name__)


def seed_platform_instance_identity(db: Session) -> Dict[str, Any]:
    """
    Ensure the platform instance identity exists.
    Returns a minimal summary that is safe to log.
    """
    svc = PlatformInstanceService(db)
    ident = svc.ensure_instance_identity()
    return {
        "success": True,
        "instance_id": ident.instance_id,
        "created_at": ident.created_at.isoformat(),
        "key_version": ident.key_version,
        "signature_algorithm": ident.algorithm,
        "notes": {
            "identity_rotates_on_reset": True,
        },
    }


