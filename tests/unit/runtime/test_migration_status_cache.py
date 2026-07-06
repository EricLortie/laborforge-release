"""Unit tests for ``DatabaseHealthCheck.cached_check_migration_status``.

The cache exists because ``check_migration_status`` walks the Alembic script
directory and opens a fresh transaction — 10+ s cold, ~500 ms warm. The
2026-05-12 audit showed the api healthcheck timing out under load when
parallel probes from orchestration + dashboards compounded that cost.

These tests pin:
  - First call computes; subsequent calls within TTL return cached value
  - After TTL expiry, recompute
  - ERROR responses are NOT cached (we want fast recovery from transients)
  - Different engines get separate cache entries (test isolation)
  - The wrapped uncached call is invoked exactly once during a cache window
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _clear_cache_between_tests():
    """Each test starts with a clean module-level cache."""
    from modules.database_health import clear_migration_status_cache
    clear_migration_status_cache()
    yield
    clear_migration_status_cache()


def _make_health_check(engine_id: int = 1):
    """Build a DatabaseHealthCheck without touching a real DB/alembic.

    We bypass ``__init__`` so ``inspect(engine)`` doesn't run, then attach a
    sentinel ``engine`` whose ``id()`` matches the requested key (so tests can
    create multiple "engines" without sharing cache slots).
    """
    from modules.database_health import DatabaseHealthCheck

    inst = object.__new__(DatabaseHealthCheck)
    # The cache keys on id(self.engine); a fresh list literal gives us a
    # unique object identity per call.
    inst.engine = [engine_id]
    return inst


# ---------------------------------------------------------------------------
# Cache hit / miss
# ---------------------------------------------------------------------------


def test_first_call_computes_and_caches():
    from modules.database_health import MigrationStatus

    hc = _make_health_check()
    payload = {"status": MigrationStatus.UP_TO_DATE, "message": "ok"}

    with patch.object(hc, "check_migration_status", return_value=payload) as mock:
        result = hc.cached_check_migration_status()

    assert result == payload
    mock.assert_called_once()


def test_second_call_within_ttl_returns_cached(monkeypatch):
    """The expensive check runs exactly once across multiple cached calls."""
    from modules.database_health import MigrationStatus

    hc = _make_health_check()
    payload = {"status": MigrationStatus.UP_TO_DATE, "message": "ok"}

    with patch.object(hc, "check_migration_status", return_value=payload) as mock:
        first = hc.cached_check_migration_status(ttl_seconds=30)
        second = hc.cached_check_migration_status(ttl_seconds=30)
        third = hc.cached_check_migration_status(ttl_seconds=30)

    assert first is second is third  # same dict object — proves cache hit
    assert mock.call_count == 1


def test_call_after_ttl_expiry_recomputes(monkeypatch):
    """A call past the TTL window triggers a fresh ``check_migration_status``.

    Uses a programmable clock instead of patching ``time.monotonic`` globally,
    so other test infrastructure calling monotonic during the test stays
    unaffected.
    """
    from modules.database_health import MigrationStatus
    import modules.database_health as dbh

    hc = _make_health_check()
    payload_v1 = {"status": MigrationStatus.UP_TO_DATE, "message": "v1"}
    payload_v2 = {"status": MigrationStatus.UP_TO_DATE, "message": "v2"}

    # Programmable clock: each successive call advances per `bumps`, but
    # extra calls (from unrelated test infra) stay pinned at the last value
    # so we don't risk a StopIteration from over-consumption.
    clock = {"now": 1000.0}
    bumps = iter([0.0, 1.0, 35.0])  # within TTL, within TTL, past TTL

    def fake_monotonic():
        try:
            clock["now"] += next(bumps)
        except StopIteration:
            pass
        return clock["now"]

    monkeypatch.setattr(dbh.time, "monotonic", fake_monotonic)

    with patch.object(
        hc, "check_migration_status", side_effect=[payload_v1, payload_v2],
    ) as mock:
        first = hc.cached_check_migration_status(ttl_seconds=30)
        cached = hc.cached_check_migration_status(ttl_seconds=30)
        refreshed = hc.cached_check_migration_status(ttl_seconds=30)

    assert first == payload_v1
    assert cached == payload_v1  # still in window
    assert refreshed == payload_v2  # recomputed
    assert mock.call_count == 2


# ---------------------------------------------------------------------------
# ERROR responses are not cached
# ---------------------------------------------------------------------------


def test_error_response_is_not_cached():
    """A transient ERROR shouldn't pin /health/ready into a 503 loop. The
    next probe must recompute so recovery is fast.
    """
    from modules.database_health import MigrationStatus

    hc = _make_health_check()
    error_payload = {"status": MigrationStatus.ERROR, "message": "boom"}
    ok_payload = {"status": MigrationStatus.UP_TO_DATE, "message": "ok"}

    with patch.object(
        hc, "check_migration_status", side_effect=[error_payload, ok_payload],
    ) as mock:
        first = hc.cached_check_migration_status()
        second = hc.cached_check_migration_status()

    assert first == error_payload
    assert second == ok_payload  # NOT served from cache
    assert mock.call_count == 2


def test_ok_after_error_is_then_cached():
    """Recovery path: after an ERROR (uncached) we get an OK (cached), then
    the next call is a hit."""
    from modules.database_health import MigrationStatus

    hc = _make_health_check()
    error_payload = {"status": MigrationStatus.ERROR, "message": "boom"}
    ok_payload = {"status": MigrationStatus.UP_TO_DATE, "message": "ok"}

    with patch.object(
        hc, "check_migration_status", side_effect=[error_payload, ok_payload],
    ) as mock:
        hc.cached_check_migration_status()        # error, not cached
        hc.cached_check_migration_status()        # ok, cached
        cached_again = hc.cached_check_migration_status()  # cache hit

    assert cached_again == ok_payload
    assert mock.call_count == 2  # error + ok, no third call


# ---------------------------------------------------------------------------
# Isolation across engines
# ---------------------------------------------------------------------------


def test_different_engines_have_separate_caches():
    """Two DatabaseHealthCheck instances with different engines don't share
    cache slots — important for test isolation and any future multi-engine
    setup (e.g. read replica health probes)."""
    from modules.database_health import MigrationStatus

    hc_a = _make_health_check(engine_id=1)
    hc_b = _make_health_check(engine_id=2)
    payload_a = {"status": MigrationStatus.UP_TO_DATE, "message": "a"}
    payload_b = {"status": MigrationStatus.PENDING, "message": "b"}

    with patch.object(hc_a, "check_migration_status", return_value=payload_a) as mock_a, \
         patch.object(hc_b, "check_migration_status", return_value=payload_b) as mock_b:
        assert hc_a.cached_check_migration_status() == payload_a
        assert hc_b.cached_check_migration_status() == payload_b
        # Repeat — both should hit their respective caches.
        assert hc_a.cached_check_migration_status() == payload_a
        assert hc_b.cached_check_migration_status() == payload_b

    assert mock_a.call_count == 1
    assert mock_b.call_count == 1


def test_clear_cache_helper_forces_recompute():
    """``clear_migration_status_cache`` evicts everything — used by tests
    and by any post-migration verification path that needs a fresh read."""
    from modules.database_health import (
        MigrationStatus,
        clear_migration_status_cache,
    )

    hc = _make_health_check()
    payload = {"status": MigrationStatus.UP_TO_DATE, "message": "ok"}

    with patch.object(hc, "check_migration_status", return_value=payload) as mock:
        hc.cached_check_migration_status()
        hc.cached_check_migration_status()  # cache hit
        clear_migration_status_cache()
        hc.cached_check_migration_status()  # recompute

    assert mock.call_count == 2
