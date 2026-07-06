"""Unit tests for the /health (liveness) and /health/ready (readiness) split.

Prior to this fix, ``/health`` ran a full alembic migration check on every
probe. Under cold caches that took 10+ s, exceeding the Docker healthcheck
timeout (10 s); the api would be marked unhealthy and any service that
depended on it would log "dependency api failed to start" — even though
the api was actually fine. Observed live 2026-05-12: FailingStreak=40
after a rebuild, every probe failing at 9 s timeout.

The fix:
  - ``/health`` becomes a fast liveness probe (DB connectivity only).
  - ``/health/ready`` keeps the deep check (connectivity + migrations).

These tests pin:
  - ``/health`` does NOT call ``check_migration_status`` (the slow path)
  - ``/health/ready`` DOES call both checks
  - 503 with the right reason when connectivity fails
  - 503 with ``reason='migrations_required'`` only from the readiness path
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Build a TestClient against the FastAPI app.

    We import here so the app's startup machinery is initialized in
    pytest's normal flow. Each test patches the health-check service
    so we never touch a real DB.
    """
    from runtime.api import app
    return TestClient(app)


def _patch_health_service(*, connected: bool = True, migration_status=None):
    """Patch DatabaseHealthCheck with a stub for all probe methods.

    Both ``check_migration_status`` (uncached path, for tests that need to
    assert it's NOT called from liveness) and ``cached_check_migration_status``
    (the path actually used by ``/health/ready`` and ``/ready``) are stubbed
    with the same payload so callers can assert against either.
    """
    from modules.database_health import MigrationStatus

    service = MagicMock()
    service.check_database_connectivity.return_value = {
        "connected": connected,
        "message": "" if connected else "stub: db down",
    }
    migration_payload = {
        "status": migration_status or MigrationStatus.UP_TO_DATE,
        "message": "stub: migrations OK",
    }
    service.check_migration_status.return_value = migration_payload
    service.cached_check_migration_status.return_value = migration_payload
    return patch(
        "modules.database_health.DatabaseHealthCheck",
        return_value=service,
    ), service


# ---------------------------------------------------------------------------
# /health — liveness only
# ---------------------------------------------------------------------------


def test_health_does_not_call_check_migration_status(client):
    """The headline regression: liveness must not run the slow migration walk
    (cached or uncached)."""
    patcher, service = _patch_health_service()
    with patcher:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"
    service.check_database_connectivity.assert_called_once()
    service.check_migration_status.assert_not_called()
    service.cached_check_migration_status.assert_not_called()


def test_health_returns_503_when_db_down(client):
    patcher, _service = _patch_health_service(connected=False)
    with patcher:
        resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["reason"] == "database_unavailable"


def test_health_does_not_include_migrations_field(client):
    """Liveness response shape should NOT expose a `migrations` field —
    migration state isn't a liveness concern. Pins the response shape so
    a future refactor that bolts on migration info to /health fails here."""
    patcher, _service = _patch_health_service()
    with patcher:
        resp = client.get("/health")
    assert "migrations" not in resp.json()


# ---------------------------------------------------------------------------
# /health/ready — deep readiness
# ---------------------------------------------------------------------------


def test_ready_calls_both_checks(client):
    """Readiness runs connectivity + migration check. The migration check goes
    through the cached path (TTL-cached) so high-frequency orchestration probes
    don't compound the 10+ s alembic walk."""
    patcher, service = _patch_health_service()
    with patcher:
        resp = client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert "migrations" in body
    service.check_database_connectivity.assert_called_once()
    service.cached_check_migration_status.assert_called_once()
    # The uncached path is reserved for operator tooling and deploy gates;
    # serving a probe through it would defeat the cache.
    service.check_migration_status.assert_not_called()


def test_ready_503_when_migrations_required(client):
    from modules.database_health import MigrationStatus

    patcher, _service = _patch_health_service(
        migration_status=MigrationStatus.UNINITIALIZED,
    )
    with patcher:
        resp = client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["reason"] == "migrations_required"


def test_ready_accepts_pending_migrations(client):
    """PENDING is treated as ready (matches prior /health permissive behavior)
    so the api can come up even if a migration hasn't run yet."""
    from modules.database_health import MigrationStatus

    patcher, _service = _patch_health_service(
        migration_status=MigrationStatus.PENDING,
    )
    with patcher:
        resp = client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_ready_503_when_db_down(client):
    patcher, service = _patch_health_service(connected=False)
    with patcher:
        resp = client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["reason"] == "database_unavailable"
    # Connectivity fails fast — migration check (cached or uncached) skipped.
    service.check_migration_status.assert_not_called()
    service.cached_check_migration_status.assert_not_called()
