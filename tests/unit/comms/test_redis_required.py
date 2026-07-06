"""Unit tests for the P0-3 fix: Redis is a platform invariant in prod.

In production (``LABORFORGE_ENV=prod``), an unreachable Redis surfaces
as a hard failure (``CommsRedisRequired``) so the worker dies +
restarts rather than silently degrading the breaker / anomaly state to
per-process memory (which would drift across workers and produce
inconsistent breaker decisions).

In dev / local profiles, in-mem fallback is allowed for convenience.

There is no operator-facing env knob — the platform's existing
``modules.mcp_environment_profiles.get_current_environment`` decides
based on ``LABORFORGE_ENV``. Operators don't have to remember to flip
a safety switch.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from modules.comms.reliability import circuit_breaker as cb_mod
from modules.comms.reliability import anomaly_detector as ad_mod
from modules.comms.reliability.circuit_breaker import (
    CommsRedisRequired,
    _redis_required,
)


@pytest.fixture(autouse=True)
def _reset_modules():
    cb_mod._reset_state_for_tests()
    ad_mod._reset_state_for_tests()
    yield
    cb_mod._reset_state_for_tests()
    ad_mod._reset_state_for_tests()


# ----- environment-driven required-mode detection -------------------------


@pytest.mark.parametrize("env_value,expected", [
    ("prod", True),
    ("production", True),  # mapped via get_current_environment
    ("dev", False),
    ("development", False),
    ("local", False),
    ("staging", True),     # fail-closed: unrecognized env -> prod (requires redis)
    ("workstation", False),  # mapped to local
    ("", False),           # default falls to 'dev'
])
def test_redis_required_follows_environment_profile(monkeypatch, env_value, expected):
    monkeypatch.setenv("LABORFORGE_ENV", env_value)
    assert _redis_required() is expected


def test_redis_required_default_dev_when_unset(monkeypatch):
    """No LABORFORGE_ENV → defaults to 'dev' → fail-soft allowed."""
    monkeypatch.delenv("LABORFORGE_ENV", raising=False)
    assert _redis_required() is False


def test_redis_required_returns_false_if_env_helper_import_fails(monkeypatch):
    """Defensive: if mcp_environment_profiles can't be imported (test
    stubs, partial environments), we conservatively allow fail-soft
    rather than turn every dev send into a hard error."""
    import sys
    monkeypatch.setitem(sys.modules, "modules.mcp_environment_profiles", None)
    assert _redis_required() is False


# ----- breaker behavior in dev profile -----------------------------------


def test_breaker_get_redis_fails_soft_in_dev(monkeypatch):
    monkeypatch.setenv("LABORFORGE_ENV", "dev")
    with patch.object(cb_mod, "logger") as mock_log:
        with patch("redis.from_url", side_effect=ConnectionError("nope")):
            result = cb_mod._get_redis()
    assert result is None
    assert mock_log.warning.called
    assert not mock_log.error.called


def test_breaker_get_redis_fails_hard_in_prod(monkeypatch):
    monkeypatch.setenv("LABORFORGE_ENV", "prod")
    with patch("redis.from_url", side_effect=ConnectionError("nope")):
        with pytest.raises(CommsRedisRequired, match="unreachable"):
            cb_mod._get_redis()


def test_breaker_get_redis_succeeds_when_reachable_regardless_of_profile(monkeypatch):
    """Profile only changes the failure path. Redis up → client returned
    unchanged in any environment."""
    fake_client = type("C", (), {"ping": lambda self: True})()
    with patch("redis.from_url", return_value=fake_client):
        for env in ("dev", "prod", "local"):
            cb_mod._reset_state_for_tests()
            monkeypatch.setenv("LABORFORGE_ENV", env)
            client = cb_mod._get_redis()
            assert client is fake_client


# ----- anomaly detector behavior -----------------------------------------


def test_anomaly_get_redis_fails_soft_in_dev(monkeypatch):
    monkeypatch.setenv("LABORFORGE_ENV", "dev")
    with patch("redis.from_url", side_effect=ConnectionError("nope")):
        result = ad_mod._get_redis()
    assert result is None


def test_anomaly_get_redis_fails_hard_in_prod(monkeypatch):
    """Anomaly detector reuses the breaker's required-mode helper + the
    same exception type, so operators see one consistent failure signal."""
    monkeypatch.setenv("LABORFORGE_ENV", "prod")
    with patch("redis.from_url", side_effect=ConnectionError("nope")):
        with pytest.raises(CommsRedisRequired, match="unreachable"):
            ad_mod._get_redis()
