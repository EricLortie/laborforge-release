"""
Unit tests for the LLM-call guardrail layer.

These verify the five hard guards refuse runaway requests BEFORE they leave
the box. Each test isolates one guard and confirms (a) it raises the right
exception when the threshold is exceeded, and (b) it lets normal requests
through.

The guard module is configured via env vars and a few constants. We monkey-patch
those constants for each test so we don't depend on an entire env setup.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from modules.providers import llm_guardrails as guards


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_guards_state(monkeypatch):
    """Wipe in-memory counters and pricing cache between tests."""
    guards._reset_state_for_tests()
    # Force in-memory mode by making Redis unreachable for these tests.
    monkeypatch.setattr(guards, "_get_redis", lambda: None)
    yield
    guards._reset_state_for_tests()


@pytest.fixture
def fake_pricing(monkeypatch):
    """Stub the pricing manager so tests don't need a DB."""
    def _fake(provider: str, native_model: str) -> Dict[str, Any]:
        # Return realistic shapes for two test models.
        if "small" in native_model:
            return {
                "context_window": 128_000,
                "input_price_per_1k": 0.001,
                "output_price_per_1k": 0.002,
            }
        if "huge" in native_model:
            return {
                "context_window": 2_000_000,  # Very large window
                "input_price_per_1k": 1.0,    # Very expensive
                "output_price_per_1k": 2.0,
            }
        return {
            "context_window": 32_000,
            "input_price_per_1k": 0.01,
            "output_price_per_1k": 0.02,
        }
    monkeypatch.setattr(guards, "_get_model_metadata", _fake)
    return _fake


@pytest.fixture
def stub_token_counter(monkeypatch):
    """Replace token counting with a deterministic byte-length proxy.

    Returning ``int(len(text) / 4)`` mirrors the real fallback heuristic and
    lets tests dial token counts via input length.
    """
    def _count(provider, model, messages):
        text = messages if isinstance(messages, str) else json.dumps(messages)
        return max(1, len(text) // 4)
    monkeypatch.setattr(guards, "_count_tokens", _count)
    return _count


def _msg(content: str) -> List[Dict[str, str]]:
    return [{"role": "user", "content": content}]


# ---------------------------------------------------------------------------
# Guard 1 — Hard input-token ceiling
# ---------------------------------------------------------------------------

def test_input_token_ceiling_rejects_oversized(monkeypatch, fake_pricing, stub_token_counter):
    """A request with > HARD_PER_CALL_INPUT_TOKEN_CEILING tokens raises."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 1000)
    big = "x" * 8000  # → 2000 tokens via len/4 stub
    with pytest.raises(guards.OversizedPromptError) as exc:
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="openrouter/openai/gpt-5-mini-small",
            messages=_msg(big),
            agent_id=1,
            conversation_id=1,
        )
    assert "exceeds hard ceiling" in str(exc.value)


def test_input_token_ceiling_passes_normal(monkeypatch, fake_pricing, stub_token_counter):
    """Normal-sized prompts pass through cleanly."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 100_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 100.0)  # disable cost guard
    result = guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="openrouter/openai/gpt-5-mini-small",
        messages=_msg("hello"),
        agent_id=1,
        conversation_id=1,
    )
    assert isinstance(result, guards.CheckResult)
    assert result.input_tokens > 0


def test_explicit_override_bypasses_input_ceiling(monkeypatch, fake_pricing, stub_token_counter):
    """explicit_override=True skips the input-size guards (but not cost guards)."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 100)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 1000.0)  # high so cost passes
    big = "x" * 4000  # 1000 tokens — exceeds ceiling
    # Without override → raises
    with pytest.raises(guards.OversizedPromptError):
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="x",
            messages=_msg(big),
            agent_id=1,
        )
    # With override → passes
    guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg(big),
        agent_id=1,
        explicit_override=True,
    )


# ---------------------------------------------------------------------------
# Guard 2 — Per-model context-window ceiling
# ---------------------------------------------------------------------------

def test_context_window_rejects_above_90pct(monkeypatch, fake_pricing, stub_token_counter):
    """Request exceeding 90% of the model's declared context window is refused."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)  # high
    monkeypatch.setattr(guards, "MODEL_CONTEXT_UTILIZATION_LIMIT", 0.90)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 1000.0)
    # fake_pricing: "small" model has 128_000 context. 90% = 115_200 tokens.
    # Build payload that yields ~120_000 tokens: 480_000 chars (len/4 stub).
    big = "x" * 480_000
    with pytest.raises(guards.ContextWindowExceeded):
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="openrouter/openai/gpt-5-mini-small",
            messages=_msg(big),
            agent_id=1,
        )


# ---------------------------------------------------------------------------
# Guard 3 — Per-call dollar ceiling
# ---------------------------------------------------------------------------

def test_per_call_cost_rejects_expensive_request(monkeypatch, fake_pricing, stub_token_counter):
    """A call whose estimated cost > PER_CALL_USD_CEILING is refused."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 0.10)
    # fake_pricing "huge" model: $1/1k input. 1000 input tokens = $1.00, exceeds 0.10.
    big = "x" * 4000  # 1000 tokens via stub
    with pytest.raises(guards.CostCeilingExceeded) as exc:
        guards.check_llm_request(
            provider="openrouter",
            native_model="some/huge-model",
            litellm_model="openrouter/some/huge-model",
            messages=_msg(big),
            max_output_tokens=10,
            agent_id=1,
        )
    assert "per-call ceiling" in str(exc.value)


def test_per_call_cost_passes_cheap_request(monkeypatch, fake_pricing, stub_token_counter):
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 0.50)
    # "small" model: $0.001/1k input, $0.002/1k output → cheap
    result = guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg("hello world"),
        max_output_tokens=200,
        agent_id=1,
    )
    assert result.estimated_total_cost_usd < 0.01


# ---------------------------------------------------------------------------
# Guard 4 — Per-conversation cumulative cost
# ---------------------------------------------------------------------------

def test_per_conversation_cost_blocks_after_ceiling_hit(monkeypatch, fake_pricing, stub_token_counter):
    """Once a conversation has accumulated > ceiling, further calls are refused."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "PER_CONVERSATION_USD_CEILING", 1.0)
    # First call — under ceiling, should pass.
    guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg("hi"),
        agent_id=1,
        conversation_id=42,
    )
    # Simulate a successful expensive call landing on this conversation.
    guards.record_llm_cost(agent_id=1, conversation_id=42, actual_cost_usd=1.5)

    with pytest.raises(guards.ConversationCostExceeded):
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="x",
            messages=_msg("hi"),
            agent_id=1,
            conversation_id=42,
        )


def test_per_conversation_cost_does_not_leak_across_conversations(
    monkeypatch, fake_pricing, stub_token_counter
):
    """Spend on one conversation must not block calls on another."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "PER_CONVERSATION_USD_CEILING", 1.0)
    # Disable the rolling agent-rate guard so it doesn't shadow the
    # conversation-isolation behaviour we're actually testing here.
    monkeypatch.setattr(guards, "ROLLING_AGENT_USD_CEILING", 1_000_000.0)
    guards.record_llm_cost(agent_id=1, conversation_id=42, actual_cost_usd=10.0)
    # Conversation 99 has no spend → should pass.
    guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg("hi"),
        agent_id=1,
        conversation_id=99,
    )


# ---------------------------------------------------------------------------
# Guard 5 — Rolling per-agent cost rate (retry-storm protection)
# ---------------------------------------------------------------------------

def test_rolling_agent_rate_blocks_after_burst(monkeypatch, fake_pricing, stub_token_counter):
    """Agent that burns the rolling ceiling in-window is refused."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "PER_CONVERSATION_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "ROLLING_AGENT_USD_CEILING", 1.0)
    monkeypatch.setattr(guards, "ROLLING_AGENT_WINDOW_S", 300)
    # Burn $1.50 in the rolling window.
    guards.record_llm_cost(agent_id=7, conversation_id=None, actual_cost_usd=1.5)
    with pytest.raises(guards.CostRateExceeded) as exc:
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="x",
            messages=_msg("hi"),
            agent_id=7,
        )
    assert "rolling ceiling" in str(exc.value)


def test_rolling_agent_rate_recovers_after_window(monkeypatch, fake_pricing, stub_token_counter):
    """Older spend outside the rolling window doesn't block fresh calls."""
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "PER_CONVERSATION_USD_CEILING", 100.0)
    monkeypatch.setattr(guards, "ROLLING_AGENT_USD_CEILING", 1.0)
    monkeypatch.setattr(guards, "ROLLING_AGENT_WINDOW_S", 1)  # 1-second window
    guards.record_llm_cost(agent_id=8, conversation_id=None, actual_cost_usd=5.0)
    # Wait beyond the window so the spend ages out.
    time.sleep(1.2)
    # Fresh call should pass.
    guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg("hi"),
        agent_id=8,
    )


# ---------------------------------------------------------------------------
# record_llm_cost edge cases
# ---------------------------------------------------------------------------

def test_record_llm_cost_handles_missing_ids():
    """Passing None ids is a no-op, not a crash."""
    guards.record_llm_cost(agent_id=None, conversation_id=None, actual_cost_usd=1.0)


def test_record_llm_cost_zero_or_negative_is_noop():
    """Zero or negative cost is silently ignored."""
    guards.record_llm_cost(agent_id=1, conversation_id=1, actual_cost_usd=0.0)
    guards.record_llm_cost(agent_id=1, conversation_id=1, actual_cost_usd=-5.0)
    assert guards._get_conversation_cost(1) == 0.0
    assert guards._get_agent_recent_cost(1) == 0.0


# ---------------------------------------------------------------------------
# Dollar-guard warn-only mode
# ---------------------------------------------------------------------------

def test_dollar_guards_warn_mode_does_not_raise(monkeypatch, fake_pricing, stub_token_counter, caplog):
    """In warn mode, dollar-guard violations log a warning but do not raise."""
    import logging as _logging
    monkeypatch.setattr(guards, "DOLLAR_GUARD_MODE", "warn")
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10_000_000)
    monkeypatch.setattr(guards, "PER_CALL_USD_CEILING", 0.01)  # ridiculous low
    big = "x" * 4000  # 1000 tokens via stub
    with caplog.at_level(_logging.WARNING, logger="modules.providers.llm_guardrails"):
        # Should NOT raise.
        result = guards.check_llm_request(
            provider="openrouter",
            native_model="some/huge-model",
            litellm_model="x",
            messages=_msg(big),
            max_output_tokens=10,
            agent_id=1,
        )
    assert isinstance(result, guards.CheckResult)
    assert any("would-have-refused" in r.message for r in caplog.records), (
        "warn mode must log a clear would-have-refused line"
    )


def test_token_guards_always_enforce_even_in_warn_mode(monkeypatch, fake_pricing, stub_token_counter):
    """Token guards (#1, #2) ignore DOLLAR_GUARD_MODE — they always enforce."""
    monkeypatch.setattr(guards, "DOLLAR_GUARD_MODE", "warn")
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 100)
    big = "x" * 4000  # → 1000 tokens
    with pytest.raises(guards.OversizedPromptError):
        guards.check_llm_request(
            provider="openrouter",
            native_model="openai/gpt-5-mini-small",
            litellm_model="x",
            messages=_msg(big),
            agent_id=1,
        )


# ---------------------------------------------------------------------------
# Master kill-switch
# ---------------------------------------------------------------------------

def test_guards_disabled_short_circuits(monkeypatch, fake_pricing, stub_token_counter):
    """When LLM_GUARDS_ENABLED is off, oversized requests pass through."""
    monkeypatch.setattr(guards, "GUARDS_ENABLED", False)
    monkeypatch.setattr(guards, "HARD_PER_CALL_INPUT_TOKEN_CEILING", 10)
    big = "x" * 10_000
    # Would normally raise; with guards off it returns a sentinel CheckResult.
    result = guards.check_llm_request(
        provider="openrouter",
        native_model="openai/gpt-5-mini-small",
        litellm_model="x",
        messages=_msg(big),
        agent_id=1,
    )
    assert isinstance(result, guards.CheckResult)
    assert result.input_tokens == 0  # short-circuit returns empty
