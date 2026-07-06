"""Tests for the MCP discovery cadence controls.

These guard against the over-polling pattern observed in prod: external/
federated servers (e.g. the Liminal, 254 tools) being re-enumerated every few
seconds by several uncoordinated callers. Three independent mechanisms:

  * Per-server resync freshness floor in ``discover_and_sync_tools`` — honors
    ``force_refresh`` and skips a full ``initialize``+``list_tools`` when the
    server was successfully synced within the floor window.
  * Optional-capability negative cache in the client manager — once a server
    answers ``resources/list``/``prompts/list`` with "Method not found", the
    call is skipped for a TTL instead of being re-issued every pass.
  * Single-leader election in ``MCPBackgroundSync`` — only the worker holding
    the Redis lease runs the discovery loop, so N uvicorn workers don't each
    run an independent full-fleet sweep. Fail-open without Redis.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeQuery:
    def __init__(self, row):
        self._row = row

    def filter(self, *a, **k):
        return self

    def first(self):
        return self._row


class _FakeSession:
    """Stands in for SessionLocal() in the freshness-floor query."""

    def __init__(self, row):
        self._row = row

    def query(self, *a, **k):
        return _FakeQuery(self._row)

    def close(self):
        pass


class FakeRedis:
    """Minimal stand-in for the sync redis client surface the lease uses."""

    def __init__(self):
        self.store = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.store.pop(key, None)


# ---------------------------------------------------------------------------
# 1. Resync freshness floor
# ---------------------------------------------------------------------------


def _patch_floor(monkeypatch, seconds):
    from modules.mcp import tool_discovery

    monkeypatch.setattr(
        tool_discovery.MCPTimeouts, "TOOL_RESYNC_MIN_INTERVAL", seconds
    )


def _patch_row(monkeypatch, row):
    monkeypatch.setattr(
        "modules.mcp.tool_discovery.SessionLocal", lambda: _FakeSession(row)
    )


def test_recent_healthy_sync_is_skipped(monkeypatch):
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)
    recent = datetime.now(timezone.utc) - timedelta(seconds=10)
    _patch_row(monkeypatch, (recent, "healthy"))

    reason = tool_discovery._recent_successful_sync_skip_reason(1)
    assert reason is not None
    assert "resync floor" in reason


def test_external_status_recent_sync_is_skipped(monkeypatch):
    """EXTERNAL servers (the Liminal et al.) are the whole point — they must be
    throttled too. 'external' is a HEALTHY_STATUS."""
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)
    recent = datetime.now(timezone.utc) - timedelta(seconds=10)
    _patch_row(monkeypatch, (recent, "external"))

    assert tool_discovery._recent_successful_sync_skip_reason(43) is not None


def test_stale_sync_proceeds(monkeypatch):
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)
    old = datetime.now(timezone.utc) - timedelta(seconds=900)
    _patch_row(monkeypatch, (old, "healthy"))

    assert tool_discovery._recent_successful_sync_skip_reason(1) is None


def test_never_synced_proceeds(monkeypatch):
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)
    _patch_row(monkeypatch, (None, "healthy"))

    assert tool_discovery._recent_successful_sync_skip_reason(1) is None


def test_error_status_server_always_proceeds(monkeypatch):
    """A non-healthy server may be recovering; never starve it of a retry."""
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)
    recent = datetime.now(timezone.utc) - timedelta(seconds=5)
    _patch_row(monkeypatch, (recent, "error"))

    assert tool_discovery._recent_successful_sync_skip_reason(1) is None


def test_floor_zero_disables_skip(monkeypatch):
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 0.0)
    recent = datetime.now(timezone.utc) - timedelta(seconds=5)
    _patch_row(monkeypatch, (recent, "healthy"))

    assert tool_discovery._recent_successful_sync_skip_reason(1) is None


def test_floor_fails_open_on_db_error(monkeypatch):
    from modules.mcp import tool_discovery

    _patch_floor(monkeypatch, 300.0)

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("modules.mcp.tool_discovery.SessionLocal", boom)
    assert tool_discovery._recent_successful_sync_skip_reason(1) is None


def test_discover_and_sync_returns_skip_when_fresh(monkeypatch):
    from modules.mcp import tool_discovery

    service = tool_discovery.MCPToolDiscoveryService()
    monkeypatch.setattr(
        tool_discovery,
        "_recent_successful_sync_skip_reason",
        lambda sid: "synced 3s ago (resync floor 300s)",
    )

    result = asyncio.run(service.discover_and_sync_tools(123, force_refresh=False))
    assert result.get("success") is True
    assert result.get("skipped") is True
    assert "resync floor" in result.get("reason", "")
    assert result.get("tools_discovered") == 0


def test_force_refresh_bypasses_floor(monkeypatch):
    """force_refresh=True must not even consult the floor (startup/validation
    recovery paths rely on this to always re-enumerate)."""
    from modules.mcp import tool_discovery

    service = tool_discovery.MCPToolDiscoveryService()
    called = {"floor": False}

    def _should_not_run(sid):
        called["floor"] = True
        return "skip"

    monkeypatch.setattr(
        tool_discovery, "_recent_successful_sync_skip_reason", _should_not_run
    )

    # Hold the in-process lock so the call returns a benign skip immediately
    # after the (bypassed) floor check, without any network I/O.
    sid = 555000111
    assert tool_discovery._acquire_discovery_lock(sid) is True
    try:
        result = asyncio.run(
            service.discover_and_sync_tools(sid, force_refresh=True)
        )
    finally:
        tool_discovery._release_discovery_lock(sid)

    assert called["floor"] is False
    # Skipped because the in-process lock was held, not because of the floor.
    assert result.get("skipped") is True
    assert "in progress" in result.get("reason", "")


# ---------------------------------------------------------------------------
# 2. Optional-capability negative cache
# ---------------------------------------------------------------------------


def test_negative_cache_records_and_skips():
    from modules.mcp import client_manager as cm

    cm._method_unsupported_cache.clear()
    assert cm._is_optional_method_unsupported(42, "resources/list") is False

    cm._record_optional_method_unsupported(42, "resources/list")
    assert cm._is_optional_method_unsupported(42, "resources/list") is True

    # Distinct method and distinct server are unaffected.
    assert cm._is_optional_method_unsupported(42, "prompts/list") is False
    assert cm._is_optional_method_unsupported(99, "resources/list") is False


def test_negative_cache_expires(monkeypatch):
    from modules.mcp import client_manager as cm

    cm._method_unsupported_cache.clear()
    monkeypatch.setattr(cm, "_optional_method_unsupported_ttl", lambda: 0)

    cm._record_optional_method_unsupported(7, "resources/list")
    # Expiry == now → next read treats it as expired and evicts it.
    assert cm._is_optional_method_unsupported(7, "resources/list") is False
    assert (7, "resources/list") not in cm._method_unsupported_cache


# ---------------------------------------------------------------------------
# 3. Single-leader election
# ---------------------------------------------------------------------------


class _StubCacheManager:
    """Stand-in for the cache_manager singleton. The real ``redis_client`` is a
    read-only property, so we replace the whole singleton (which is how the
    leader code reads it: ``from modules.cache_manager import cache_manager``
    then ``getattr(cache_manager, "redis_client", None)``)."""

    def __init__(self, redis_client):
        self.redis_client = redis_client


def _make_sync(monkeypatch, redis_client):
    from modules.mcp import background_sync as bs

    monkeypatch.setattr(
        "modules.cache_manager.cache_manager", _StubCacheManager(redis_client)
    )
    return bs.MCPBackgroundSync()


def test_leader_acquires_when_free(monkeypatch):
    from modules.mcp import background_sync as bs

    fake = FakeRedis()
    sync = _make_sync(monkeypatch, fake)

    assert sync._acquire_or_renew_leadership() is True
    assert fake.store.get(bs._LEADER_LOCK_KEY) == sync._leader_token


def test_follower_when_lease_held_by_other(monkeypatch):
    from modules.mcp import background_sync as bs

    fake = FakeRedis()
    fake.store[bs._LEADER_LOCK_KEY] = "another-worker-token"
    sync = _make_sync(monkeypatch, fake)

    assert sync._acquire_or_renew_leadership() is False


def test_leader_renews_own_lease(monkeypatch):
    from modules.mcp import background_sync as bs

    fake = FakeRedis()
    sync = _make_sync(monkeypatch, fake)

    assert sync._acquire_or_renew_leadership() is True  # acquire
    assert sync._acquire_or_renew_leadership() is True  # renew (already ours)
    assert fake.store.get(bs._LEADER_LOCK_KEY) == sync._leader_token


def test_leadership_fails_open_without_redis(monkeypatch):
    sync = _make_sync(monkeypatch, None)
    assert sync._acquire_or_renew_leadership() is True


def test_leadership_fails_open_on_redis_error(monkeypatch):
    class BoomRedis:
        def set(self, *a, **k):
            raise ConnectionError("redis down")

        def get(self, *a, **k):
            raise ConnectionError("redis down")

    sync = _make_sync(monkeypatch, BoomRedis())
    assert sync._acquire_or_renew_leadership() is True


def test_release_leadership_respects_ownership(monkeypatch):
    """A former leader whose lease expired and was reacquired by another worker
    must not delete the new owner's lease."""
    from modules.mcp import background_sync as bs

    fake = FakeRedis()
    sync = _make_sync(monkeypatch, fake)
    sync._acquire_or_renew_leadership()

    fake.store[bs._LEADER_LOCK_KEY] = "new-owner-token"
    sync._release_leadership()

    assert fake.store[bs._LEADER_LOCK_KEY] == "new-owner-token"
