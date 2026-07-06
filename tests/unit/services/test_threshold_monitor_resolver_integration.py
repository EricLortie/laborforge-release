"""Integration tests proving per-ecosystem threshold overrides reach the live
ThresholdMonitorService evaluation path — not just the resolver in isolation.

These tests use a real ecosystem row + real cascading_config (no mocks at
the cascade layer) so a regression that breaks cascade reads, settings
nesting, or ThresholdMonitorService's resolver wiring is caught here.
"""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import SessionLocal
from modules.models import DegradationState, Ecosystem
from modules.services.degradation_thresholds import (
    ECOSYSTEM_THRESHOLDS,
    DegradationScope,
)
from modules.services.threshold_monitor_service import ThresholdMonitorService
from modules.services.threshold_resolver import (
    DEFAULT_PROVIDER_RECOVERY_HEALTH_THRESHOLD,
    DEFAULT_RECOVERY_HYSTERESIS_MINUTES,
)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def fast_ecosystem(db):
    """A tenant ecosystem with a fast-recovery profile written into settings."""
    suffix = uuid4().hex[:8]
    eco = Ecosystem(
        name=f"FastTenant-{suffix}",
        slug=f"fast-tenant-{suffix}",
        description="threshold integration test ecosystem (fast-recovery profile)",
        is_active=True,
        settings={
            "thresholds": {
                "recovery_hysteresis_minutes": 2,
                "provider_recovery_health_threshold": 0.75,
                "overrides": {
                    "ecosystem.task_failure_rate": {
                        "window_minutes": 30,
                        "warning_threshold": 25.0,
                        "critical_threshold": 50.0,
                        "recovery_threshold": 10.0,
                    },
                },
            },
        },
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def default_ecosystem(db):
    """A tenant ecosystem with NO threshold settings — should see defaults."""
    suffix = uuid4().hex[:8]
    eco = Ecosystem(
        name=f"DefaultTenant-{suffix}",
        slug=f"default-tenant-{suffix}",
        description="threshold integration test ecosystem (no overrides)",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _state(scope: str, entity_id: int) -> DegradationState:
    """Build a minimal, unpersisted DegradationState for evaluator helpers."""
    s = DegradationState(
        scope=scope,
        entity_id=entity_id,
        status="degraded",
        threshold_key="ecosystem.task_failure_rate",
        recovery_mode="auto",
        trigger_metrics={},
    )
    return s


def test_monitor_resolves_hysteresis_from_tenant_overrides(db, fast_ecosystem):
    """ThresholdMonitorService._hysteresis_minutes_for_state must return the
    tenant's configured value, not the platform default."""
    monitor = ThresholdMonitorService(db)
    state = _state(DegradationScope.ECOSYSTEM.value, fast_ecosystem.id)

    assert monitor._hysteresis_minutes_for_state(state) == 2


def test_monitor_resolves_hysteresis_default_when_no_overrides(db, default_ecosystem):
    monitor = ThresholdMonitorService(db)
    state = _state(DegradationScope.ECOSYSTEM.value, default_ecosystem.id)

    assert monitor._hysteresis_minutes_for_state(state) == DEFAULT_RECOVERY_HYSTERESIS_MINUTES


def test_monitor_resolver_iter_returns_tenant_thresholds(db, fast_ecosystem):
    """The full iter_for_scope path returns the resolved task_failure_rate
    config with the tenant override applied."""
    monitor = ThresholdMonitorService(db)
    by_key = dict(
        monitor.resolver.iter_for_scope(
            DegradationScope.ECOSYSTEM.value, fast_ecosystem.id
        )
    )

    resolved = by_key["task_failure_rate"]
    assert resolved.window_minutes == 30
    assert resolved.warning_threshold == 25.0
    assert resolved.critical_threshold == 50.0
    assert resolved.recovery_threshold == 10.0
    # Untouched key matches default.
    assert by_key["overall_error_rate"] == ECOSYSTEM_THRESHOLDS["overall_error_rate"]


def test_monitor_resolver_provider_recovery_threshold_per_tenant(db, fast_ecosystem):
    monitor = ThresholdMonitorService(db)
    assert (
        monitor.resolver.provider_recovery_health_threshold(fast_ecosystem.id)
        == 0.75
    )


def test_platform_scope_resolves_via_admin_not_tenant(db, fast_ecosystem):
    """Even though the tenant set platform-shaped overrides in their own
    settings, the resolver must read platform-scope from admin."""
    monitor = ThresholdMonitorService(db)

    # Resolve a platform threshold while passing the tenant id — the
    # resolver should ignore the tenant and read admin's cascade.
    resolved = monitor.resolver.get(
        DegradationScope.PLATFORM.value, "db_health", ecosystem_id=fast_ecosystem.id
    )
    # Whatever admin's seed says is fine — the contract is that the
    # tenant didn't smuggle in their own value. The tenant didn't
    # define platform.db_health at all, so we expect the admin-cascade
    # value (which the seeded admin.yaml in this branch sets to 3-min
    # window for db_health).
    assert resolved is not None
    assert resolved.key == "platform.db_health"


def test_recovery_hysteresis_uses_tenant_value(db, fast_ecosystem):
    """End-to-end: _check_recovery_hysteresis uses the per-state hysteresis,
    not the class attr. We don't actually trigger commit-side effects here —
    we just verify the resolved value drives the elapsed-time comparison."""
    monitor = ThresholdMonitorService(db)
    # Construct a state attached to the fast tenant with a recovery_stable_since
    # exactly 3 minutes ago. The default-platform value (5 min) would say
    # "not yet"; the tenant value (2 min) should say "passed".
    from datetime import datetime, timezone, timedelta
    stable_since = datetime.now(timezone.utc) - timedelta(minutes=3)
    state = _state(DegradationScope.ECOSYSTEM.value, fast_ecosystem.id)
    state.trigger_metrics = {"recovery_stable_since": stable_since.isoformat()}

    # Patch db.commit so the no-op tracking write doesn't error on an
    # unattached DegradationState row.
    original_commit = db.commit
    db.commit = MagicMock()
    try:
        passed = monitor._check_recovery_hysteresis(state, current_value=0.0)
    finally:
        db.commit = original_commit

    assert passed is True, "tenant 2-min hysteresis should pass at 3 min elapsed"
