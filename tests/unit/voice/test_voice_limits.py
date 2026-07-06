"""Unit tests for modules.voice.voice_limits (admission + metering).

No database or Redis required: the config manager and counters are injected
stubs, and the VoiceSession row path is exercised with a no-op DB stub whose
refresh() leaves row.id unset (so finalize never opens a real session).
"""
import asyncio
import time
import ast
from types import SimpleNamespace

import pytest

import modules.voice.voice_limits as voice_limits
from modules.voice.voice_limits import (
    CLOSE_LIMIT,
    CLOSE_POLICY,
    CLOSE_UNAVAILABLE,
    ResolvedVoiceLimits,
    VoiceLimitDenied,
    VoiceSessionGuard,
    resolve_voice_limits,
    ws_client_ip,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

TENANT_ECO = ADMIN_ECOSYSTEM_ID + 41


class StubConfigManager:
    """get_voice_config stub keyed by ecosystem id."""

    def __init__(self, configs):
        self.configs = configs

    def get_voice_config(self, ecosystem_id):
        return self.configs.get(ecosystem_id, {}), "test", False


class FakeCounters:
    """Dict-backed stand-in for the redis client subset the guard uses."""

    def __init__(self):
        self.values = {}
        self.ttls = {}

    def incr(self, key):
        self.values[key] = int(self.values.get(key, 0)) + 1
        return self.values[key]

    def decr(self, key):
        self.values[key] = int(self.values.get(key, 0)) - 1
        return self.values[key]

    def expire(self, key, ttl):
        self.ttls[key] = ttl

    def get(self, key):
        return self.values.get(key)

    def incrbyfloat(self, key, amount):
        self.values[key] = float(self.values.get(key, 0.0)) + amount
        return self.values[key]


class FakeDB:
    """No-op ORM session: refresh() leaves row.id unset so the guard's
    finalize path (which opens a real SessionLocal) stays inert in tests."""

    def add(self, row):
        pass

    def commit(self):
        pass

    def refresh(self, row):
        pass

    def rollback(self):
        pass


def full_limits_config(**overrides):
    limits = {
        "session_max_seconds": 300,
        "per_ip_concurrent": 2,
        "ecosystem_daily_minutes": 60,
        "anonymous": {
            "enabled": True,
            "session_max_seconds": 120,
            "per_ip_concurrent": 1,
            "sessions_per_hour_per_ip": 4,
        },
        "authenticated": {"sessions_per_hour": 12},
    }
    limits.update(overrides)
    return {"limits": limits}


def managers_with(tenant_config, admin_config=None):
    return StubConfigManager(
        {
            TENANT_ECO: tenant_config,
            ADMIN_ECOSYSTEM_ID: admin_config
            or {"limits": {"platform_daily_minutes": 240}},
        }
    )


def resolved(anonymous=True, tenant=None, admin=None):
    manager = managers_with(tenant or full_limits_config(), admin)
    return resolve_voice_limits(
        None, TENANT_ECO, anonymous=anonymous, config_manager=manager
    )


def admit(limits, counters=None, user_id=None, db=None):
    return VoiceSessionGuard.admit(
        db or FakeDB(),
        ecosystem_id=TENANT_ECO,
        agent_id=7,
        conversation_id=11,
        user_id=user_id,
        client_ip="203.0.113.9",
        limits=limits,
        session_key="voice_test",
        counters=counters or FakeCounters(),
    )


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

class TestResolveVoiceLimits:
    def test_absent_block_is_unconfigured(self):
        manager = StubConfigManager({TENANT_ECO: {"enabled": True}})
        limits = resolve_voice_limits(
            None, TENANT_ECO, anonymous=True, config_manager=manager
        )
        assert limits.configured is False
        assert limits.session_max_seconds is None

    def test_anonymous_tier_overrides_top_level(self):
        limits = resolved(anonymous=True)
        assert limits.configured is True
        assert limits.anonymous_enabled is True
        assert limits.session_max_seconds == 120  # tier override
        assert limits.per_ip_concurrent == 1      # tier override
        assert limits.sessions_per_hour == 4
        assert limits.ecosystem_daily_minutes == 60
        assert limits.platform_daily_minutes == 240  # from admin ecosystem

    def test_authenticated_falls_back_to_top_level(self):
        limits = resolved(anonymous=False)
        assert limits.session_max_seconds == 300
        assert limits.per_ip_concurrent == 2
        assert limits.sessions_per_hour == 12

    def test_platform_cap_comes_only_from_admin_ecosystem(self):
        tenant = full_limits_config(platform_daily_minutes=999)
        limits = resolved(anonymous=True, tenant=tenant, admin={"limits": {}})
        assert limits.platform_daily_minutes is None  # tenant value ignored

    def test_non_positive_and_garbage_values_resolve_to_none(self):
        tenant = full_limits_config(
            session_max_seconds=0, ecosystem_daily_minutes="abc"
        )
        tenant["limits"]["anonymous"]["session_max_seconds"] = -5
        limits = resolved(anonymous=True, tenant=tenant)
        assert limits.session_max_seconds is None
        assert limits.ecosystem_daily_minutes is None

    def test_missing_anonymous_caps_names_each_gap(self):
        limits = ResolvedVoiceLimits(anonymous=True, configured=True)
        missing = limits.missing_anonymous_caps()
        assert "anonymous.enabled" in missing
        assert "ecosystem_daily_minutes" in missing
        assert "platform_daily_minutes (admin ecosystem)" in missing
        assert not resolved(anonymous=True).missing_anonymous_caps()


# ---------------------------------------------------------------------------
# Admission (fail-closed contract)
# ---------------------------------------------------------------------------

class TestAdmission:
    def test_anonymous_denied_when_unconfigured(self):
        limits = ResolvedVoiceLimits(anonymous=True, configured=False)
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(limits)
        assert exc.value.code == CLOSE_POLICY

    def test_anonymous_denied_when_tier_disabled(self):
        tenant = full_limits_config()
        tenant["limits"]["anonymous"]["enabled"] = False
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(resolved(anonymous=True, tenant=tenant))
        assert exc.value.code == CLOSE_POLICY

    def test_anonymous_denied_when_any_cap_missing(self):
        tenant = full_limits_config()
        del tenant["limits"]["ecosystem_daily_minutes"]
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(resolved(anonymous=True, tenant=tenant))
        assert exc.value.code == CLOSE_POLICY

    def test_authenticated_unconfigured_admits_without_enforcement(self):
        limits = ResolvedVoiceLimits(anonymous=False, configured=False)
        guard = admit(limits, user_id=3)
        assert guard._holds_concurrency_slot is False
        guard.release()  # must be a no-op-safe teardown

    def test_concurrency_cap_enforced_per_ip(self, monkeypatch):
        self._patch_hourly_ok(monkeypatch)
        counters = FakeCounters()
        limits = resolved(anonymous=True)
        guard1 = admit(limits, counters=counters)
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(limits, counters=counters)
        assert exc.value.code == CLOSE_LIMIT
        # The denied attempt must not leak a slot.
        assert counters.values[guard1._conc_key] == 1
        guard1.release()
        assert counters.values[guard1._conc_key] == 0

    def test_exhausted_daily_budget_blocks_admission(self, monkeypatch):
        self._patch_hourly_ok(monkeypatch)
        counters = FakeCounters()
        limits = resolved(anonymous=True)
        guard_probe = VoiceSessionGuard(
            ecosystem_id=TENANT_ECO,
            agent_id=7,
            conversation_id=11,
            user_id=None,
            client_ip="203.0.113.9",
            limits=limits,
            session_key="probe",
            counters=counters,
        )
        counters.values[guard_probe._eco_minutes_key()] = 60.0
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(limits, counters=counters)
        assert exc.value.code == CLOSE_LIMIT
        # Concurrency slot taken for the check must have been returned.
        assert counters.values.get(guard_probe._conc_key, 0) == 0

    def test_hourly_window_denial_propagates(self, monkeypatch):
        import modules.middleware as middleware

        monkeypatch.setattr(
            middleware, "check_rate_limit", lambda *a, **k: (False, None)
        )
        with pytest.raises(VoiceLimitDenied) as exc:
            admit(resolved(anonymous=True))
        assert exc.value.code == CLOSE_LIMIT

    def test_production_without_redis_fails_closed(self, monkeypatch):
        self._patch_hourly_ok(monkeypatch)
        import modules.cache_manager as cache_manager
        import modules.mcp_environment_profiles as profiles

        monkeypatch.setattr(cache_manager, "get_redis_client", lambda: None)
        monkeypatch.setattr(profiles, "get_current_environment", lambda: "prod")
        limits = resolved(anonymous=True)
        with pytest.raises(VoiceLimitDenied) as exc:
            VoiceSessionGuard.admit(
                FakeDB(),
                ecosystem_id=TENANT_ECO,
                agent_id=7,
                conversation_id=11,
                user_id=None,
                client_ip="203.0.113.9",
                limits=limits,
                session_key="voice_test",
                counters=None,  # forces backend discovery
            )
        assert exc.value.code == CLOSE_UNAVAILABLE

    @staticmethod
    def _patch_hourly_ok(monkeypatch):
        import modules.middleware as middleware

        monkeypatch.setattr(
            middleware, "check_rate_limit", lambda *a, **k: (True, None)
        )
        monkeypatch.setattr(
            middleware, "increment_rate_limit", lambda *a, **k: None
        )


# ---------------------------------------------------------------------------
# In-session enforcement
# ---------------------------------------------------------------------------

class TestEnforcement:
    def _guard(self, limits, counters):
        guard = VoiceSessionGuard(
            ecosystem_id=TENANT_ECO,
            agent_id=7,
            conversation_id=11,
            user_id=None,
            client_ip="203.0.113.9",
            limits=limits,
            session_key="voice_test",
            counters=counters,
        )
        guard._started_monotonic = time.monotonic()
        guard._last_tick_monotonic = guard._started_monotonic
        return guard

    def test_limit_breach_on_session_max(self):
        guard = self._guard(resolved(anonymous=True), FakeCounters())
        guard._started_monotonic = time.monotonic() - 121  # cap is 120s
        breach = guard._limit_breach(0.0, 0.0)
        assert breach is not None and breach[0] == CLOSE_LIMIT

    def test_limit_breach_on_budgets(self):
        guard = self._guard(resolved(anonymous=True), FakeCounters())
        assert guard._limit_breach(60.0, 0.0)[0] == CLOSE_LIMIT   # ecosystem
        assert guard._limit_breach(0.0, 240.0)[0] == CLOSE_LIMIT  # platform
        assert guard._limit_breach(1.0, 1.0) is None

    def test_record_elapsed_minutes_accumulates_both_counters(self):
        counters = FakeCounters()
        guard = self._guard(resolved(anonymous=True), counters)
        guard._last_tick_monotonic = time.monotonic() - 30  # 0.5 min ago
        eco_total, platform_total = guard._record_elapsed_minutes()
        assert 0.4 < eco_total < 0.6
        assert 0.4 < platform_total < 0.6

    def test_metering_loop_calls_on_limit_once(self, monkeypatch):
        monkeypatch.setattr(voice_limits, "METERING_TICK_SECONDS", 0.01)
        counters = FakeCounters()
        guard = self._guard(resolved(anonymous=True), counters)
        guard._started_monotonic = time.monotonic() - 9999  # already over cap
        calls = []

        async def on_limit(code, reason):
            calls.append((code, reason))

        asyncio.run(guard.metering_loop(on_limit))
        assert len(calls) == 1
        assert calls[0][0] == CLOSE_LIMIT

    def test_metering_loop_noop_when_unconfigured(self):
        guard = self._guard(
            ResolvedVoiceLimits(anonymous=False, configured=False), FakeCounters()
        )

        async def on_limit(code, reason):  # pragma: no cover - must not run
            raise AssertionError("on_limit must not fire")

        asyncio.run(guard.metering_loop(on_limit))

    def test_release_is_idempotent(self):
        counters = FakeCounters()
        guard = self._guard(resolved(anonymous=True), counters)
        guard._holds_concurrency_slot = True
        counters.values[guard._conc_key] = 1
        guard.release()
        guard.release()
        assert counters.values[guard._conc_key] == 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class TestWsClientIp:
    def test_prefers_first_forwarded_hop(self):
        ws = SimpleNamespace(
            headers={"x-forwarded-for": "203.0.113.9, 172.18.0.4"},
            client=SimpleNamespace(host="172.18.0.4"),
        )
        assert ws_client_ip(ws) == "203.0.113.9"

    def test_falls_back_to_socket_peer(self):
        ws = SimpleNamespace(headers={}, client=SimpleNamespace(host="10.1.2.3"))
        assert ws_client_ip(ws) == "10.1.2.3"


def test_voice_websocket_rate_limit_call_uses_real_signature():
    """Source sentinel (same style as test_voice_websocket_vad): the broken
    limit=/window= kwargs raised TypeError on every call and made the limit a
    silent no-op. They must not reappear."""
    import modules.api.voice_websocket as voice_websocket

    source = open(voice_websocket.__file__, "r", encoding="utf-8").read()
    tree = ast.parse(source)
    rate_limit_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", None))
        in ("check_rate_limit", "increment_rate_limit")
    ]
    assert rate_limit_calls, "expected rate limit calls in voice_websocket"
    for call in rate_limit_calls:
        keywords = {kw.arg for kw in call.keywords}
        assert "limit" not in keywords and "window" not in keywords, (
            "voice_websocket is calling the rate limiter with kwargs it "
            "does not accept (limit=/window=) — that combination raised "
            "TypeError and silently disabled the limit"
        )
