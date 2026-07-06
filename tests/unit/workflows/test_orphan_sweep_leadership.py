"""Unit tests for the single-leader orphan-sweep lease.

The queue processor's orphan sweep runs in every uvicorn worker process
(prod: ``--workers 4``) and in the workflow MCP server, all against one
shared ``workflow_executions`` table. ``_acquire_sweep_leadership`` elects a
single sweeper per interval via a Redis ``SET NX EX`` lease so the other
processors don't re-enqueue and adopt the same untracked pending rows.

These tests pin the three branches (acquired / contended / backend error)
and the TTL-vs-interval invariant, mocking Redis so no broker is required.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.workflows.queue_processor import (
    QueueProcessor,
    _ORPHAN_SWEEP_INTERVAL_SECONDS,
    _ORPHAN_SWEEP_LEADER_LOCK_KEY,
    _ORPHAN_SWEEP_LEADER_TTL_SECONDS,
)


def _patch_cache(set_return=None, set_side_effect=None):
    fake_cache = MagicMock()
    if set_side_effect is not None:
        fake_cache.redis_client.set.side_effect = set_side_effect
    else:
        fake_cache.redis_client.set.return_value = set_return
    return fake_cache, patch("modules.cache_manager.cache_manager", fake_cache)


@pytest.mark.asyncio
async def test_leadership_acquired_when_lock_free():
    proc = QueueProcessor()
    fake_cache, ctx = _patch_cache(set_return=True)  # SET NX succeeded
    with ctx:
        assert await proc._acquire_sweep_leadership() is True
    # Uses the shared task_lock key + a TTL it does NOT release.
    fake_cache.redis_client.set.assert_called_once_with(
        _ORPHAN_SWEEP_LEADER_LOCK_KEY,
        "1",
        nx=True,
        ex=_ORPHAN_SWEEP_LEADER_TTL_SECONDS,
    )


@pytest.mark.asyncio
async def test_leadership_denied_when_lock_held():
    """Another processor holds the lease ⇒ this one skips the sweep."""
    proc = QueueProcessor()
    _fake_cache, ctx = _patch_cache(set_return=None)  # SET NX returns nil
    with ctx:
        assert await proc._acquire_sweep_leadership() is False


@pytest.mark.asyncio
async def test_leadership_fails_open_on_redis_error():
    """If the lock backend errors we sweep anyway — the atomic adoption claim
    makes a redundant sweep harmless, and reclaim must not stall."""
    proc = QueueProcessor()
    _fake_cache, ctx = _patch_cache(set_side_effect=RuntimeError("redis down"))
    with ctx:
        assert await proc._acquire_sweep_leadership() is True


def test_leader_ttl_below_sweep_interval():
    """Lease must expire within one sweep interval so leadership re-arms each
    cycle (and a crashed leader's lease frees promptly)."""
    assert _ORPHAN_SWEEP_LEADER_TTL_SECONDS < _ORPHAN_SWEEP_INTERVAL_SECONDS
