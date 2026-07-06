"""Unit tests for routing config parser + the three router patterns."""

from __future__ import annotations

import pytest

from modules.comms.reliability.circuit_breaker import (
    BreakerConfig,
    ProviderCircuitBreaker,
    _reset_state_for_tests,
)
from modules.comms.reliability import circuit_breaker as cb_mod
from modules.comms.routing import (
    NoProviderAvailable,
    RoutePattern,
    TenantCommsPreferences,
    build_router,
)
from modules.comms.routing.config import CommsPreferencesError


# =============================================================================
# Config parser
# =============================================================================


def test_parse_empty_returns_empty_prefs():
    p = TenantCommsPreferences.parse(None)
    assert p.by_channel == {}
    assert p.budgets.daily_usd is None


def test_parse_primary_fallback():
    p = TenantCommsPreferences.parse(
        {
            "email": {
                "pattern": "primary_fallback",
                "primary": "sendgrid",
                "fallback": "smtp",
            }
        }
    )
    spec = p.by_channel["email"]
    assert spec.pattern == RoutePattern.PRIMARY_FALLBACK
    assert spec.primary == "sendgrid"
    assert spec.fallback == "smtp"


def test_parse_purpose_routed():
    p = TenantCommsPreferences.parse(
        {
            "email": {
                "pattern": "purpose_routed",
                "by_purpose": {
                    "transactional": "postmark",
                    "bulk": "mailgun",
                },
                "default": "postmark",
            }
        }
    )
    spec = p.by_channel["email"]
    assert spec.pattern == RoutePattern.PURPOSE_ROUTED
    assert spec.by_purpose["transactional"] == "postmark"
    assert spec.default == "postmark"


def test_parse_fanout():
    p = TenantCommsPreferences.parse(
        {
            "social_post": {
                "pattern": "fanout",
                "providers": ["mastodon", "bluesky", "x"],
                "options": {"truncation": "per_provider"},
            }
        }
    )
    spec = p.by_channel["social_post"]
    assert spec.pattern == RoutePattern.FANOUT
    assert spec.providers == ["mastodon", "bluesky", "x"]
    assert spec.fanout_options["truncation"] == "per_provider"


def test_parse_unknown_pattern_raises():
    with pytest.raises(CommsPreferencesError, match="must be one of"):
        TenantCommsPreferences.parse({"email": {"pattern": "round_robin"}})


def test_parse_primary_fallback_missing_primary_raises():
    with pytest.raises(CommsPreferencesError, match="primary"):
        TenantCommsPreferences.parse({"email": {"pattern": "primary_fallback"}})


def test_parse_purpose_routed_empty_map_raises():
    with pytest.raises(CommsPreferencesError, match="by_purpose"):
        TenantCommsPreferences.parse(
            {"email": {"pattern": "purpose_routed", "by_purpose": {}}}
        )


def test_parse_fanout_empty_providers_raises():
    with pytest.raises(CommsPreferencesError, match="providers"):
        TenantCommsPreferences.parse(
            {"social": {"pattern": "fanout", "providers": []}}
        )


def test_parse_invalid_anomaly_action_mode_raises():
    with pytest.raises(CommsPreferencesError, match="anomaly_action_mode"):
        TenantCommsPreferences.parse({"anomaly_action_mode": "drop"})


# =============================================================================
# Routers
# =============================================================================


@pytest.fixture(autouse=True)
def _isolate_breaker(monkeypatch):
    _reset_state_for_tests()
    monkeypatch.setattr(cb_mod, "_get_redis", lambda: None)
    yield
    _reset_state_for_tests()


def _prefs(**by_channel):
    return TenantCommsPreferences.parse(by_channel)


def test_primary_fallback_returns_both_in_order():
    prefs = _prefs(
        email={"pattern": "primary_fallback", "primary": "sendgrid", "fallback": "smtp"}
    )
    router = build_router(channel="email", ecosystem_id=1, prefs=prefs)
    candidates = router.resolve()
    assert [c.name for c in candidates] == ["sendgrid", "smtp"]
    assert [c.rank for c in candidates] == [0, 1]


def test_primary_fallback_excludes_open_breaker():
    prefs = _prefs(
        email={"pattern": "primary_fallback", "primary": "sendgrid", "fallback": "smtp"}
    )
    breaker = ProviderCircuitBreaker(default_config=BreakerConfig(failure_threshold=1))
    breaker.record_failure(
        ecosystem_id=1, channel="email", provider_name="sendgrid", error="x"
    )
    router = build_router(
        channel="email", ecosystem_id=1, prefs=prefs, breaker=breaker
    )
    candidates = router.resolve()
    assert [c.name for c in candidates] == ["smtp"]


def test_purpose_routed_uses_purpose_then_default():
    prefs = _prefs(
        email={
            "pattern": "purpose_routed",
            "by_purpose": {"transactional": "postmark", "bulk": "mailgun"},
            "default": "postmark",
        }
    )
    router = build_router(channel="email", ecosystem_id=1, prefs=prefs)
    assert router.resolve(purpose="transactional")[0].name == "postmark"
    assert router.resolve(purpose="bulk")[0].name == "mailgun"
    # Unknown purpose → default.
    assert router.resolve(purpose="unknown")[0].name == "postmark"


def test_purpose_routed_no_default_unknown_purpose_raises():
    prefs = _prefs(
        email={
            "pattern": "purpose_routed",
            "by_purpose": {"transactional": "postmark"},
        }
    )
    router = build_router(channel="email", ecosystem_id=1, prefs=prefs)
    with pytest.raises(NoProviderAvailable) as exc:
        router.resolve(purpose="bulk")
    assert exc.value.reason == "no_candidates"


def test_fanout_returns_all_in_order():
    prefs = _prefs(
        social_post={
            "pattern": "fanout",
            "providers": ["mastodon", "bluesky", "x"],
        }
    )
    router = build_router(channel="social_post", ecosystem_id=1, prefs=prefs)
    candidates = router.resolve()
    assert [c.name for c in candidates] == ["mastodon", "bluesky", "x"]
    assert [c.rank for c in candidates] == [0, 1, 2]


def test_fanout_filters_open_breakers_silently():
    prefs = _prefs(
        social_post={"pattern": "fanout", "providers": ["mastodon", "bluesky", "x"]}
    )
    breaker = ProviderCircuitBreaker(default_config=BreakerConfig(failure_threshold=1))
    breaker.record_failure(
        ecosystem_id=1, channel="social_post", provider_name="bluesky", error="x"
    )
    router = build_router(
        channel="social_post", ecosystem_id=1, prefs=prefs, breaker=breaker
    )
    candidates = router.resolve()
    assert [c.name for c in candidates] == ["mastodon", "x"]


def test_fanout_all_breakers_open_raises():
    prefs = _prefs(
        social_post={"pattern": "fanout", "providers": ["mastodon", "bluesky"]}
    )
    breaker = ProviderCircuitBreaker(default_config=BreakerConfig(failure_threshold=1))
    for p in ("mastodon", "bluesky"):
        breaker.record_failure(
            ecosystem_id=1, channel="social_post", provider_name=p, error="x"
        )
    router = build_router(
        channel="social_post", ecosystem_id=1, prefs=prefs, breaker=breaker
    )
    with pytest.raises(NoProviderAvailable) as exc:
        router.resolve()
    assert exc.value.reason == "all_breakers_open"


def test_explicit_override_skips_routing():
    prefs = _prefs(
        email={"pattern": "primary_fallback", "primary": "sendgrid", "fallback": "smtp"}
    )
    router = build_router(channel="email", ecosystem_id=1, prefs=prefs)
    candidates = router.resolve(provider_override="postmark")
    assert [c.name for c in candidates] == ["postmark"]


def test_explicit_override_blocked_by_open_breaker():
    prefs = _prefs(
        email={"pattern": "primary_fallback", "primary": "sendgrid", "fallback": "smtp"}
    )
    breaker = ProviderCircuitBreaker(default_config=BreakerConfig(failure_threshold=1))
    breaker.record_failure(
        ecosystem_id=1, channel="email", provider_name="postmark", error="x"
    )
    router = build_router(
        channel="email", ecosystem_id=1, prefs=prefs, breaker=breaker
    )
    with pytest.raises(NoProviderAvailable) as exc:
        router.resolve(provider_override="postmark")
    assert exc.value.reason == "override_breaker_open"


def test_unconfigured_channel_raises():
    prefs = _prefs(email={"pattern": "primary_fallback", "primary": "sendgrid"})
    with pytest.raises(NoProviderAvailable) as exc:
        build_router(channel="sms", ecosystem_id=1, prefs=prefs)
    assert exc.value.reason == "channel_unconfigured"
