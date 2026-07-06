"""Shared fixtures for federation identity/VC tests.

These tests sign with the platform instance key, which PlatformInstanceService
stores on the admin ecosystem (id=1). Under the root conftest's isolated,
empty test schema that row does not exist, so ``ensure_instance_identity()``
would raise. This autouse fixture ensures it exists — a no-op against a seeded
dev database, and the missing prerequisite under schema isolation.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _ensure_admin_ecosystem():
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.database import SessionLocal
    from modules.models import Ecosystem

    session = SessionLocal()
    try:
        existing = (
            session.query(Ecosystem)
            .filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID)
            .first()
        )
        if existing is None:
            session.add(
                Ecosystem(
                    id=ADMIN_ECOSYSTEM_ID,
                    name="admin",
                    slug="admin",
                    description="test admin ecosystem",
                    is_active=True,
                    settings={},
                )
            )
            session.commit()
    except Exception:
        session.rollback()
    finally:
        session.close()
    yield
