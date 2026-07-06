"""Tests for the discovery concurrency guards.

``discover_and_sync_tools`` has many entry points across containers (the
beat sweep in the worker, the API startup hook, the readiness service,
manual sync endpoints, the mcp_management server). Overlapping syncs of the
same server interleave their status writes out of order — e.g. a stale
zero-tools failure committing status=error AFTER a concurrent success
committed healthy — hiding the server's catalog until the next sweep.

Two layers under test:

  * Per-server: an in-process set + a cross-process Redis SET NX EX lock in
    ``modules.mcp.tool_discovery``. Concurrent callers skip with a benign
    ``{"success": True, "skipped": True}`` result. Fail-open when Redis is
    unavailable (Redis-less stacks must keep discovering).
  * Sweep-level: ``discover_tools_periodically`` takes a task lock so a
    manually triggered sweep can't overlap a beat-scheduled one. Same
    fail-open contract on Redis errors.
"""

from __future__ import annotations

import asyncio

import pytest

from modules.mcp.tool_discovery import (
    MCPToolDiscoveryService,
    _acquire_cross_process_discovery_lock,
    _acquire_discovery_lock,
    _release_cross_process_discovery_lock,
    _release_discovery_lock,
    _server_discovery_lock_key,
)
from modules.tasks.mcp_discovery_tasks import _try_acquire_sweep_lock
from modules.tools.tool_cache import ToolCache


class FakeRedis:
    """Minimal stand-in for the redis client surface the locks use."""

    def __init__(self):
        self.store = {}
        self.deleted = []

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.deleted.append(key)
        self.store.pop(key, None)


# ---------------------------------------------------------------------------
# Cross-process per-server lock
# ---------------------------------------------------------------------------


def test_cross_process_lock_acquire_and_release(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(ToolCache, "get_redis_client", staticmethod(lambda: fake))

    acquired, token = _acquire_cross_process_discovery_lock(101)
    assert acquired is True
    assert token
    assert _server_discovery_lock_key(101) in fake.store

    _release_cross_process_discovery_lock(101, token)
    assert _server_discovery_lock_key(101) not in fake.store


def test_cross_process_lock_skips_when_held(monkeypatch):
    fake = FakeRedis()
    fake.store[_server_discovery_lock_key(102)] = "someone-else"
    monkeypatch.setattr(ToolCache, "get_redis_client", staticmethod(lambda: fake))

    acquired, token = _acquire_cross_process_discovery_lock(102)
    assert acquired is False
    assert token is None


def test_cross_process_release_respects_token_ownership(monkeypatch):
    """A holder whose TTL expired must not stomp the next holder's lock."""
    fake = FakeRedis()
    monkeypatch.setattr(ToolCache, "get_redis_client", staticmethod(lambda: fake))

    _, stale_token = _acquire_cross_process_discovery_lock(103)
    # Simulate TTL expiry + reacquisition by another process.
    fake.store[_server_discovery_lock_key(103)] = "new-holder-token"

    _release_cross_process_discovery_lock(103, stale_token)
    assert fake.store[_server_discovery_lock_key(103)] == "new-holder-token"
    assert fake.deleted == []


def test_cross_process_lock_fails_open_without_redis(monkeypatch):
    monkeypatch.setattr(ToolCache, "get_redis_client", staticmethod(lambda: None))
    acquired, token = _acquire_cross_process_discovery_lock(104)
    assert acquired is True
    assert token is None


def test_cross_process_lock_fails_open_on_redis_error(monkeypatch):
    def boom():
        raise ConnectionError("redis down")

    monkeypatch.setattr(ToolCache, "get_redis_client", staticmethod(boom))
    acquired, token = _acquire_cross_process_discovery_lock(105)
    assert acquired is True
    assert token is None


# ---------------------------------------------------------------------------
# In-process per-server lock + skip path through discover_and_sync_tools
# ---------------------------------------------------------------------------


def test_in_process_lock_round_trip():
    server_id = 424242
    assert _acquire_discovery_lock(server_id) is True
    try:
        assert _acquire_discovery_lock(server_id) is False
    finally:
        _release_discovery_lock(server_id)
    assert _acquire_discovery_lock(server_id) is True
    _release_discovery_lock(server_id)


def test_discover_and_sync_skips_when_server_lock_held():
    """A concurrent sync of the same server returns a benign skipped result
    (success=True so callers don't mark the server failed/degraded) without
    touching the network or the catalog."""
    service = MCPToolDiscoveryService()
    server_id = 987654321  # guard fires before any instance lookup

    assert _acquire_discovery_lock(server_id) is True
    try:
        result = asyncio.run(service.discover_and_sync_tools(server_id))
    finally:
        _release_discovery_lock(server_id)

    assert result.get("success") is True
    assert result.get("skipped") is True
    assert result.get("tools_discovered") == 0
    assert result.get("tools_removed") == 0


# ---------------------------------------------------------------------------
# Sweep-level lock (discover_tools_periodically)
# ---------------------------------------------------------------------------


def _fake_acquire(result):
    def fake(task_name, lock_suffix="", ttl=300):
        assert task_name == "mcp_tool_discovery_sweep"
        return result

    return fake


def test_sweep_lock_proceeds_when_acquired(monkeypatch):
    monkeypatch.setattr(
        "modules.tasks.base.acquire_task_lock",
        _fake_acquire((True, "task_lock:mcp_tool_discovery_sweep")),
    )
    proceed, lock_key = _try_acquire_sweep_lock()
    assert proceed is True
    assert lock_key == "task_lock:mcp_tool_discovery_sweep"


def test_sweep_lock_skips_when_held(monkeypatch):
    monkeypatch.setattr(
        "modules.tasks.base.acquire_task_lock",
        _fake_acquire((False, "task_lock:mcp_tool_discovery_sweep")),
    )
    proceed, lock_key = _try_acquire_sweep_lock()
    assert proceed is False
    assert lock_key == ""


def test_sweep_lock_fails_open_on_redis_error(monkeypatch):
    # acquire_task_lock reports Redis errors as (False, "") — distinct from
    # an actually-held lock, which carries the lock key.
    monkeypatch.setattr(
        "modules.tasks.base.acquire_task_lock", _fake_acquire((False, ""))
    )
    proceed, lock_key = _try_acquire_sweep_lock()
    assert proceed is True
    assert lock_key == ""
