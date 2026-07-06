"""Tests for provider credit-exhaustion message detection (avoid false positives)."""

import pytest

from modules.providers.credit_exhaustion_signals import (
    compute_budget_clamp,
    error_message_indicates_provider_credit_exhaustion,
    parse_affordable_max_tokens,
)


# ---------------------------------------------------------------------------
# parse_affordable_max_tokens — extract the "can only afford N tokens" hint
# ---------------------------------------------------------------------------
#
# The $10 OpenRouter reset observed:
#   "This request requires more credits, or fewer max_tokens. You requested
#    up to 4096 tokens, but can only afford 1580."
#
# Parsing the 1580 lets the LLM wrapper retry the call with a clamped
# max_tokens instead of bouncing to LLMBudgetError. These tests pin the
# parser's contract.


class TestParseAffordableMaxTokens:
    def test_parses_openrouter_can_only_afford_phrasing(self):
        msg = (
            "litellm.APIError: APIError: OpenrouterException - "
            "{\"error\":{\"message\":\"This request requires more credits, "
            "or fewer max_tokens. You requested up to 4096 tokens, but "
            "can only afford 1580. To increase, visit https://...\"}}"
        )
        assert parse_affordable_max_tokens(msg) == 1580

    def test_parses_reduce_max_tokens_to_N_alternate(self):
        msg = "Quota tight — reduce max_tokens to 2048 and retry."
        assert parse_affordable_max_tokens(msg) == 2048

    def test_parses_budget_allows_up_to_N_alternate(self):
        msg = "Provider budget allows up to 1024 tokens."
        assert parse_affordable_max_tokens(msg) == 1024

    def test_case_insensitive(self):
        assert parse_affordable_max_tokens("CAN ONLY AFFORD 999 TOKENS") == 999

    @pytest.mark.parametrize("msg", [
        "",
        None,
        "Generic openrouter exception with no hint",
        "rate limited",
        "402 payment required",
    ])
    def test_returns_none_when_no_hint(self, msg):
        assert parse_affordable_max_tokens(msg) is None

    def test_returns_none_for_zero(self):
        """Zero affordable tokens is the same as 'no headroom' — caller
        should fall through to LLMBudgetError, not retry with 0."""
        assert parse_affordable_max_tokens("can only afford 0 tokens") is None

    def test_picks_first_match_in_multi_hint_message(self):
        # Defensive: providers sometimes echo the same number twice.
        # The parser uses the first ordered pattern's first capture.
        msg = "can only afford 500 tokens — reduce max_tokens to 500"
        assert parse_affordable_max_tokens(msg) == 500


def test_detects_openrouter_style_insufficient_credits():
    assert error_message_indicates_provider_credit_exhaustion(
        "OpenRouterException: insufficient credits - payment required"
    )


def test_detects_standalone_http_402():
    assert error_message_indicates_provider_credit_exhaustion(
        "litellm.APIError: APIError: OpenrouterException - Request failed with status 402"
    )


def test_does_not_match_402_inside_model_slug_date():
    # Regression: substring "402" matched inside claude-3-opus-20240229
    assert not error_message_indicates_provider_credit_exhaustion(
        "Model claude-3-opus-20240229 is not available for your account"
    )


def test_does_not_match_bare_billing_substring():
    assert not error_message_indicates_provider_credit_exhaustion(
        "Reauthorization required for downstream billing API callback"
    )


def test_billing_error_phrase_still_matches():
    assert error_message_indicates_provider_credit_exhaustion(
        "Upstream returned billing error: contact support"
    )


def test_does_not_match_bare_credit_balance_help_text():
    # Regression: substring "credit balance" alone tripped circuits while OR credits > 0
    assert not error_message_indicates_provider_credit_exhaustion(
        "For billing see https://openrouter.ai/settings/credits (credit balance)"
    )


def test_credit_balance_zero_still_matches():
    assert error_message_indicates_provider_credit_exhaustion(
        'Error: {"error":{"message":"Credit balance is $0.00"}}'
    )


def test_credit_balance_insufficient_phrase_matches():
    assert error_message_indicates_provider_credit_exhaustion(
        "Your credit balance is insufficient to complete this request"
    )


# ---------------------------------------------------------------------------
# compute_budget_clamp — central decision used by chat() + acompletion() +
# the LangChain chat wrapper. Returns the max_tokens to retry with, or None
# when no retry is warranted.
# ---------------------------------------------------------------------------


_OPENROUTER_BUDGET_ERROR = (
    "litellm.APIError: APIError: OpenrouterException - "
    "{\"error\":{\"message\":\"This request requires more credits, "
    "or fewer max_tokens. You requested up to 4096 tokens, but "
    "can only afford 1580. To increase, visit https://...\"}}"
)


class TestComputeBudgetClamp:
    def test_returns_clamped_value_with_safety_margin(self):
        # 1580 * 0.9 = 1422
        assert compute_budget_clamp(_OPENROUTER_BUDGET_ERROR, current_max_tokens=4096) == 1422

    def test_returns_none_when_message_is_not_budget_shaped(self):
        assert compute_budget_clamp(
            "litellm.APIError: rate limit exceeded",
            current_max_tokens=4096,
        ) is None

    def test_returns_none_when_hint_is_missing(self):
        # Credit-exhaustion-shaped but with no parseable "afford N" hint —
        # without a number we can't clamp, so no retry.
        assert compute_budget_clamp(
            "Insufficient credits — please top up your account",
            current_max_tokens=4096,
        ) is None

    def test_returns_clamped_value_when_only_hint_is_present(self):
        # The presence of a real affordable-tokens hint is itself the
        # signal; we don't gate on the broader credit-exhaustion matcher
        # because the truncated OpenRouter messages some paths see don't
        # match it. The hint parser is narrow enough to avoid false positives.
        msg = (
            "OpenrouterException: requires more credits, or fewer max_tokens. "
            "You requested up to 4096 tokens, but can only afford 800."
        )
        # 800 * 0.9 = 720
        assert compute_budget_clamp(msg, current_max_tokens=4096) == 720

    def test_returns_none_when_current_max_unknown(self):
        # Without a known requested ceiling we can't tell if the clamp
        # would actually be meaningful; refuse the retry.
        assert compute_budget_clamp(_OPENROUTER_BUDGET_ERROR, current_max_tokens=None) is None

    def test_returns_none_when_clamp_would_not_reduce(self):
        # current_max=1000, affordable=1580 → clamped=1422 → not < 1000
        assert compute_budget_clamp(_OPENROUTER_BUDGET_ERROR, current_max_tokens=1000) is None

    def test_returns_none_below_min_threshold(self):
        msg = (
            "litellm.APIError: insufficient credits - "
            "can only afford 100 tokens"
        )
        # 100 * 0.9 = 90 which is below the 200 min threshold
        assert compute_budget_clamp(msg, current_max_tokens=4096) is None

    def test_clamp_strictly_less_than_requested(self):
        # current_max=1422, clamped=1422 → not strictly less, refuse
        assert compute_budget_clamp(_OPENROUTER_BUDGET_ERROR, current_max_tokens=1422) is None

    def test_real_log_message_from_2026_05_21_reset(self):
        # The exact OpenRouter message the post-rebuild stack reported
        # at 18:22:09 (1309-token affordable hint).
        msg = (
            'litellm.APIError: APIError: OpenrouterException - '
            '{"error":{"message":"This request requires more credits, '
            'or fewer max_tokens. You requested up to 4096 tokens, but '
            'can only afford 1309. To increase, visit '
            'https://openrouter.ai/settings/..."}}'
        )
        # 1309 * 0.9 = 1178
        assert compute_budget_clamp(msg, current_max_tokens=4096) == 1178
