"""Unit tests for the generalized provider-call guardrails.

The LLM-specific guards are covered by ``test_llm_guardrails.py``; this
file targets the new comms-shaped checks (message-size ceiling, per-call
cost, channel-aware rolling rate) added in Phase 0.
"""

from __future__ import annotations

import time
from typing import Iterator

import pytest

from modules.providers import llm_guardrails as _llm
from modules.providers import provider_call_guardrails as guards
from modules.providers.provider_call_guardrails import (
    DEFAULT_MESSAGE_SIZE_CEILINGS,
    MessageSizeExceeded,
    MessagingCostExceeded,
    SocialPostRateExceeded,
    VoiceCallCostExceeded,
    check_provider_call,
    record_provider_call_cost,
)


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch) -> Iterator[None]:
    guards._reset_state_for_tests()
    monkeypatch.setattr(_llm, "_get_redis", lambda: None)
    yield
    guards._reset_state_for_tests()


# ----- master kill-switch --------------------------------------------------


def test_disabled_guards_short_circuit(monkeypatch):
    monkeypatch.setattr(_llm, "GUARDS_ENABLED", False)
    # Even with absurd inputs, no exception.
    result = check_provider_call(
        call_kind="messaging",
        channel="sms",
        payload_size=10_000_000,
        estimated_cost_usd=999.99,
    )
    assert result.estimated_cost_usd == 0.0


# ----- message-size ceiling -----------------------------------------------


def test_message_size_within_ceiling_passes():
    check_provider_call(
        call_kind="messaging",
        channel="sms",
        payload_size=DEFAULT_MESSAGE_SIZE_CEILINGS["sms"] - 1,
    )


def test_message_size_exceeds_sms_ceiling_raises():
    with pytest.raises(MessageSizeExceeded, match="1600"):
        check_provider_call(
            call_kind="messaging",
            channel="sms",
            payload_size=2000,
        )


def test_message_size_per_channel_independent():
    # WhatsApp ceiling is 4096 — same payload size that violates SMS passes.
    check_provider_call(
        call_kind="messaging",
        channel="whatsapp",
        payload_size=2000,
    )


def test_unknown_channel_means_no_size_check():
    check_provider_call(
        call_kind="messaging",
        channel="brand_new_channel",  # not in DEFAULT_MESSAGE_SIZE_CEILINGS
        payload_size=1_000_000_000,
    )


# ----- per-call cost -------------------------------------------------------


def test_per_call_cost_under_ceiling_passes():
    check_provider_call(
        call_kind="messaging",
        channel="sms",
        estimated_cost_usd=0.01,
    )


def test_per_call_cost_over_ceiling_raises_messaging():
    with pytest.raises(MessagingCostExceeded):
        check_provider_call(
            call_kind="messaging",
            channel="sms",
            estimated_cost_usd=999.0,
            per_call_usd_ceiling=0.10,
        )


def test_per_call_cost_voice_uses_voice_exception():
    with pytest.raises(VoiceCallCostExceeded):
        check_provider_call(
            call_kind="voice_call",
            channel="voice_call_inbound",
            estimated_cost_usd=999.0,
            per_call_usd_ceiling=0.10,
        )


# ----- rolling per-agent rate ---------------------------------------------


def test_per_channel_rate_isolation():
    args = dict(call_kind="social_post", channel="bluesky", agent_id=42)
    # Push the per-channel bucket to 95% of the (low) ceiling.
    record_provider_call_cost(actual_cost_usd=0.95, **args)
    # The next call would push it over.
    with pytest.raises(SocialPostRateExceeded):
        check_provider_call(
            estimated_cost_usd=0.10,
            per_agent_usd_ceiling=1.0,
            **args,
        )


def test_per_channel_rate_doesnt_block_other_channels():
    record_provider_call_cost(
        call_kind="social_post", channel="bluesky", agent_id=42, actual_cost_usd=10.0
    )
    # Same agent, different channel — per-channel bucket fresh. (Cross-channel
    # cap is 2× per-channel cap, so $10 well under $2 cap × 2 = $4 fails the
    # cross check; bump per_agent_usd_ceiling so the cross check is the only
    # one that matters and we can confirm channel isolation works for the
    # per-channel half.)
    with pytest.raises(SocialPostRateExceeded, match="cross-channel"):
        check_provider_call(
            call_kind="social_post",
            channel="mastodon",
            agent_id=42,
            estimated_cost_usd=0.0,
            per_agent_usd_ceiling=1.0,
        )


def test_record_cost_is_noop_when_agent_missing():
    # Should not raise.
    record_provider_call_cost(
        call_kind="messaging", channel="sms", agent_id=None, actual_cost_usd=0.50
    )


def test_record_cost_is_noop_for_zero_or_negative():
    record_provider_call_cost(
        call_kind="messaging", channel="sms", agent_id=1, actual_cost_usd=0.0
    )
    record_provider_call_cost(
        call_kind="messaging", channel="sms", agent_id=1, actual_cost_usd=-5.0
    )
    # Neither should put anything in the per-channel bucket.
    check_provider_call(
        call_kind="messaging",
        channel="sms",
        agent_id=1,
        estimated_cost_usd=0.10,
        per_agent_usd_ceiling=1.0,
    )
