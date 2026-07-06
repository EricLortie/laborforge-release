"""Unit tests for the Phase 0 instrumented_send wrapper.

Covers both the async (instrumented_send) and sync (instrumented_send_sync)
variants. Uses an in-memory fake DB session so we can exercise the DLQ
enqueue path without spinning up Postgres.
"""

from __future__ import annotations

from typing import Iterator
from unittest.mock import MagicMock

import pytest

from modules.comms import instrumented_send as wrapper_mod
from modules.comms.instrumented_send import (
    CircuitBreakerOpen,
    InstrumentedSendOutcome,
    instrumented_send,
    instrumented_send_sync,
)
from modules.comms.reliability import circuit_breaker as cb_mod
from modules.comms.reliability import anomaly_detector as ad_mod
from modules.comms.reliability.circuit_breaker import (
    BreakerConfig,
    ProviderCircuitBreaker,
    _reset_state_for_tests as _reset_breaker,
)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch) -> Iterator[None]:
    _reset_breaker()
    monkeypatch.setattr(cb_mod, "_get_redis", lambda: None)
    monkeypatch.setattr(ad_mod, "_get_redis", lambda: None)
    # Force the wrapper's module-level breaker into a fresh in-memory state
    # with a low threshold so tests can exercise transitions quickly.
    wrapper_mod._breaker = ProviderCircuitBreaker(
        default_config=BreakerConfig(failure_threshold=2, cooldown_s=60)
    )
    yield


@pytest.fixture
def fake_db():
    """Mock SQLAlchemy session with the call surface DLQ.enqueue +
    OptOutService.is_opted_out use.

    Default: no existing DLQ rows (so each enqueue creates fresh) AND
    no opt-out row (so .first() returns None). Tests that need a
    different opt-out shape patch the .first() return.
    """
    session = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.one_or_none.return_value = None
    chain.first.return_value = None
    session.query.return_value = chain
    return session


@pytest.fixture
def fake_db_opted_out():
    """fake_db variant that says "this recipient has an active opt-out"."""
    from unittest.mock import MagicMock
    session = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.one_or_none.return_value = None
    # Non-None .first() means OptOutService.is_opted_out returns True.
    chain.first.return_value = MagicMock(revoked_at=None)
    session.query.return_value = chain
    return session


# =============================================================================
# Async wrapper
# =============================================================================


class _FakeResult:
    def __init__(self, success: bool, error_message: str = "") -> None:
        self.success = success
        self.error_message = error_message


@pytest.mark.asyncio
async def test_success_returns_result_unchanged(fake_db):
    expected = _FakeResult(success=True)

    async def send():
        return expected

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="x", payload={"a": 1},
        send_coro=send,
    )
    assert outcome.status == "sent"
    assert outcome.result is expected
    assert not outcome.enqueued_to_dlq


@pytest.mark.asyncio
async def test_open_breaker_short_circuits(fake_db):
    # Trip the breaker before the call.
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="email", provider_name="sendgrid", error="x",
    )
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="email", provider_name="sendgrid", error="x",
    )

    called = {"v": False}

    async def send():
        called["v"] = True
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="x", payload={},
        send_coro=send,
    )
    assert outcome.status == "breaker_open"
    assert called["v"] is False


@pytest.mark.asyncio
async def test_breaker_open_raises_when_requested(fake_db):
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="sms", provider_name="twilio", error="x",
    )
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="sms", provider_name="twilio", error="x",
    )

    async def send():
        return _FakeResult(success=True)

    with pytest.raises(CircuitBreakerOpen):
        await instrumented_send(
            db=fake_db,
            ecosystem_id=1, channel="sms", provider_name="twilio",
            idempotency_key="x", payload={},
            send_coro=send,
            raise_on_breaker_open=True,
        )


@pytest.mark.asyncio
async def test_transient_exception_enqueues_dlq(fake_db):
    async def send():
        raise ConnectionError("simulated network blip")

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="x", payload={"a": 1},
        send_coro=send,
    )
    assert outcome.status == "failed_retried"
    assert outcome.enqueued_to_dlq is True
    fake_db.add.assert_called()  # DLQ wrote a row
    fake_db.commit.assert_called()


@pytest.mark.asyncio
async def test_permanent_exception_skips_dlq(fake_db):
    async def send():
        raise PermissionError("not allowed")

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="x", payload={},
        send_coro=send,
    )
    assert outcome.status == "failed_permanent"
    assert outcome.enqueued_to_dlq is False
    fake_db.add.assert_not_called()


@pytest.mark.asyncio
async def test_failure_result_with_rate_limit_enqueues(fake_db):
    async def send():
        return _FakeResult(success=False, error_message="429 too many requests")

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="x", payload={},
        send_coro=send,
    )
    assert outcome.status == "failed_retried"
    assert outcome.enqueued_to_dlq is True


@pytest.mark.asyncio
async def test_breaker_trips_after_threshold_failures(fake_db):
    async def send():
        raise ConnectionError("oops")

    # Threshold is 2 (set in fixture); two failures should trip the breaker.
    for _ in range(2):
        await instrumented_send(
            db=fake_db,
            ecosystem_id=1, channel="email", provider_name="sendgrid",
            idempotency_key="x", payload={},
            send_coro=send,
        )
    assert wrapper_mod._breaker.is_open(
        ecosystem_id=1, channel="email", provider_name="sendgrid",
    )


# =============================================================================
# Sync wrapper
# =============================================================================


def test_sync_wrapper_success(fake_db):
    outcome = instrumented_send_sync(
        db=fake_db,
        ecosystem_id=1, channel="chat", provider_name="slack",
        idempotency_key="x", payload={},
        send_callable=lambda: _FakeResult(success=True),
    )
    assert outcome.status == "sent"


def test_sync_wrapper_transient_failure(fake_db):
    outcome = instrumented_send_sync(
        db=fake_db,
        ecosystem_id=1, channel="chat", provider_name="slack",
        idempotency_key="x", payload={},
        send_callable=lambda: _FakeResult(success=False, error_message="503 unavailable"),
    )
    # 503 → transient classification → DLQ.
    assert outcome.status == "failed_retried"
    assert outcome.enqueued_to_dlq is True


@pytest.mark.asyncio
async def test_opt_out_short_circuits_before_breaker_check(fake_db_opted_out):
    """Opt-out check is the first gate — recipient that's STOP'd
    never even hits the provider, regardless of breaker state."""
    called = {"v": False}

    async def send():
        called["v"] = True
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db_opted_out,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="x", payload={},
        send_coro=send,
        recipient="+15551234567",
    )
    assert outcome.status == "failed_permanent"
    assert outcome.last_error and "opted out" in outcome.last_error.lower()
    assert called["v"] is False
    assert outcome.enqueued_to_dlq is False  # never DLQ a refused send


@pytest.mark.asyncio
async def test_opt_out_check_skipped_when_no_recipient(fake_db_opted_out):
    """When recipient is None (Slack-to-channel, etc.), the opt-out
    lookup is bypassed entirely — even with a "would match" fake DB."""
    async def send():
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db_opted_out,
        ecosystem_id=1, channel="chat", provider_name="slack",
        idempotency_key="x", payload={},
        send_coro=send,
        # recipient deliberately omitted
    )
    assert outcome.status == "sent"


@pytest.mark.asyncio
async def test_tcpa_defers_send_outside_window(fake_db, monkeypatch):
    """A send to a US number at 3am ET should be deferred to DLQ with
    next_retry_at set to 8am ET, not retried via the normal backoff."""
    from datetime import datetime, timezone as tz
    from modules.comms.compliance import tcpa as tcpa_mod

    # Pin "now" to 7am UTC = 3am ET (outside window).
    fake_now = datetime(2026, 4, 28, 7, 0, tzinfo=tz.utc)
    real_check = tcpa_mod.check_send_window

    def patched_check(*, recipient_e164, window=None, now_utc=None):
        # Force fake_now regardless of caller's now_utc.
        return real_check(
            recipient_e164=recipient_e164,
            window=window or tcpa_mod.TcpaWindow(),
            now_utc=fake_now,
        )

    monkeypatch.setattr(
        "modules.comms.instrumented_send.check_send_window",
        patched_check,
    )
    # Bypass cascading config — this test focuses on the wrapper's
    # window-check logic, not the platform-default lookup. The cascade
    # path is covered separately in test_tcpa_cascade.py.
    monkeypatch.setattr(
        "modules.comms.instrumented_send._load_tcpa_windows_from_cascade",
        lambda db, ecosystem_id: None,
    )

    called = {"v": False}

    async def send():
        called["v"] = True
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k1", payload={"body": "hi"},
        send_coro=send,
        recipient="+12125551234",
    )
    assert outcome.status == "failed_retried"
    assert outcome.enqueued_to_dlq is True
    assert "TCPA" in (outcome.last_error or "")
    assert called["v"] is False  # provider never called


@pytest.mark.asyncio
async def test_tcpa_skipped_for_non_phone_channels(fake_db):
    """Email / chat / Telegram are exempt — TCPA windows don't apply."""
    async def send():
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="email", provider_name="sendgrid",
        idempotency_key="k1", payload={},
        send_coro=send,
        recipient="user@example.com",  # not a phone — TCPA wouldn't even apply
    )
    assert outcome.status == "sent"


@pytest.mark.asyncio
async def test_opt_out_runs_before_tcpa(fake_db_opted_out):
    """Opt-out is permanent refusal. If a recipient is opted out AND
    outside their TCPA window, opt-out wins — no DLQ row should be
    created (deferring an opted-out send is a category error)."""
    async def send():
        return _FakeResult(success=True)

    outcome = await instrumented_send(
        db=fake_db_opted_out,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k1", payload={},
        send_coro=send,
        recipient="+12125551234",
    )
    assert outcome.status == "failed_permanent"
    assert outcome.enqueued_to_dlq is False  # never DLQ a refused send


def test_sync_wrapper_opt_out_short_circuits(fake_db_opted_out):
    called = {"v": False}

    def send():
        called["v"] = True
        return _FakeResult(success=True)

    outcome = instrumented_send_sync(
        db=fake_db_opted_out,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="x", payload={},
        send_callable=send,
        recipient="+15551234567",
    )
    assert outcome.status == "failed_permanent"
    assert called["v"] is False


def test_sync_wrapper_short_circuits_when_breaker_open(fake_db):
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="chat", provider_name="slack", error="x",
    )
    wrapper_mod._breaker.record_failure(
        ecosystem_id=1, channel="chat", provider_name="slack", error="x",
    )

    called = {"v": False}

    def send():
        called["v"] = True
        return _FakeResult(success=True)

    outcome = instrumented_send_sync(
        db=fake_db,
        ecosystem_id=1, channel="chat", provider_name="slack",
        idempotency_key="x", payload={},
        send_callable=send,
    )
    assert outcome.status == "breaker_open"
    assert called["v"] is False
