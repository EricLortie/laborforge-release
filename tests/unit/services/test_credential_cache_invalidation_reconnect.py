"""Unit tests for the reconnect behavior in credential_cache_manager's
invalidation subscriber loop.

The 2026-05-12 investigation surfaced 3 ``Invalidation subscriber error:
Timeout reading from socket`` events per hour. Each one terminated the
subscriber thread permanently for that process — which silently broke
credential cache invalidation for the entire process lifetime. Agents
then kept using stale credentials until a process restart.

The fix wraps the listen loop in an outer reconnect loop. Transient errors
(``ConnectionError``, ``TimeoutError``, OS-level socket errors, and the
``redis.exceptions.ConnectionError`` / ``TimeoutError`` family) trigger
exponential-backoff reconnect rather than thread termination. Hard errors
still terminate.

These tests mock the redis pubsub layer because spinning up a real Redis
in unit tests would be slow and platform-dependent. The goal is to pin
the *behavior contract* — what counts as transient, what gets retried —
not to validate redis-py itself.
"""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock, patch

import pytest

# We test ``CredentialCacheManager`` directly. It's a singleton with internal
# state, so we instantiate a fresh subclass in each test rather than
# poking the singleton.
from modules.services.credential_cache_manager import CredentialCacheManager


def _make_manager_with_fake_redis(pubsub_mock):
    """Return a CredentialCacheManager wired to a stubbed redis client.

    The manager normally pulls its client from ``modules.cache_manager``;
    here we patch ``_get_redis_client`` directly to return a stub whose
    ``pubsub()`` returns the supplied mock.
    """
    mgr = CredentialCacheManager.__new__(CredentialCacheManager)
    mgr._redis_client = None
    mgr._redis_available = True
    mgr._pubsub_running = False
    mgr._pubsub_thread = None
    mgr._invalidation_channel = "test-invalidations"

    fake_client = MagicMock()
    fake_client.pubsub.return_value = pubsub_mock
    mgr._get_redis_client = MagicMock(return_value=fake_client)
    mgr._is_redis_available = MagicMock(return_value=True)
    return mgr


def _await_thread_exit(thread: threading.Thread, *, timeout: float = 3.0) -> None:
    """Join a daemon thread with a budget so test failures don't hang CI."""
    thread.join(timeout=timeout)
    assert not thread.is_alive(), (
        f"Subscriber thread {thread.name!r} did not exit within {timeout}s"
    )


# ---------------------------------------------------------------------------
# Transient errors → reconnect, not terminate
# ---------------------------------------------------------------------------


def test_connection_error_triggers_reconnect_not_termination():
    """A ``ConnectionError`` mid-listen must NOT kill the subscriber."""
    pubsub = MagicMock()
    pubsub.listen.side_effect = [
        ConnectionError("Timeout reading from socket"),
        # Second listen: yield one message then keep the iterator alive
        # long enough for us to flip _pubsub_running off.
        iter([{"type": "message", "data": b'{"ecosystem_id":1,"key":"x"}'}]),
    ]
    pubsub.close = MagicMock()

    mgr = _make_manager_with_fake_redis(pubsub)
    mgr._handle_invalidation_message = MagicMock()

    mgr.start_invalidation_subscriber()
    # Give the thread enough time to hit the ConnectionError, sleep its
    # initial 1s backoff, and reconnect into the second listen() return.
    time.sleep(1.5)
    mgr.stop_invalidation_subscriber()
    _await_thread_exit(mgr._pubsub_thread)

    # Listen was called at least twice (initial + reconnect).
    assert pubsub.listen.call_count >= 2
    # The retry path closed the first pubsub session before reconnecting.
    assert pubsub.close.call_count >= 1


def test_timeout_error_triggers_reconnect():
    """``TimeoutError`` (stdlib) also classifies as transient."""
    pubsub = MagicMock()
    pubsub.listen.side_effect = [
        TimeoutError("socket timeout"),
        iter([]),  # second listen returns immediately; loop will exit
    ]

    mgr = _make_manager_with_fake_redis(pubsub)

    mgr.start_invalidation_subscriber()
    time.sleep(1.5)
    mgr.stop_invalidation_subscriber()
    _await_thread_exit(mgr._pubsub_thread)

    assert pubsub.listen.call_count >= 2


# ---------------------------------------------------------------------------
# Hard errors → terminate
# ---------------------------------------------------------------------------


def test_value_error_terminates_loop():
    """A non-transient exception kills the subscriber (preserves prior contract).

    Unknown errors shouldn't get caught in an infinite reconnect loop —
    that would mask real bugs. ``ValueError`` is the example here; any
    non-network exception lands in the same path.
    """
    pubsub = MagicMock()
    pubsub.listen.side_effect = ValueError("genuinely broken")

    mgr = _make_manager_with_fake_redis(pubsub)

    mgr.start_invalidation_subscriber()
    _await_thread_exit(mgr._pubsub_thread, timeout=2.0)

    # Single attempt — no reconnect after the hard error.
    assert pubsub.listen.call_count == 1
    assert not mgr._pubsub_running


# ---------------------------------------------------------------------------
# Stop path
# ---------------------------------------------------------------------------


def test_stop_during_transient_backoff_exits_cleanly():
    """If stop is called while the loop is sleeping between reconnects,
    the next iteration should observe ``_pubsub_running=False`` and exit.

    Not strictly observable from outside (the sleep is internal), but the
    bound is: thread exits within the join timeout.
    """
    pubsub = MagicMock()
    # Endlessly raise transient errors until stop flips the flag.
    pubsub.listen.side_effect = ConnectionError("nope")

    mgr = _make_manager_with_fake_redis(pubsub)
    mgr.start_invalidation_subscriber()

    # Let the loop go through one or two reconnect cycles.
    time.sleep(1.2)
    mgr.stop_invalidation_subscriber()
    _await_thread_exit(mgr._pubsub_thread, timeout=5.0)

    assert not mgr._pubsub_running
