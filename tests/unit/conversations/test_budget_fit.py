"""Unit tests for modules/conversations/budget_fit.fit_to_budget.

The shared fitter is the Phase-1 primitive of the budget-unification work
(docs/architecture/PROMPT_BUDGET_UNIFICATION.md). It must:
- pass small content through untouched,
- truncate large content to fit window − reserve − overhead, staying under the
  guardrail's 0.90 input ceiling,
- return a capability signal (fit=False) when the fixed overhead alone won't
  fit, and
- fail OPEN (text untouched) if window resolution errors — never a regression
  vs. the prior no-fitting behaviour.

PromptBudgetManager is monkeypatched so these are pure (no DB / no model sync).
"""

from __future__ import annotations

import pytest

import modules.conversations.budget_fit as bf
from modules.conversations.budget_fit import fit_to_budget


class _FakeCounter:
    """Deterministic char/4 token model (matches the real non-tiktoken fallback)."""

    def count_tokens(self, text: str) -> int:
        return (len(text) + 3) // 4

    def truncate_to_token_limit(self, text: str, max_tokens: int) -> str:
        return text[: max(0, max_tokens) * 4]


def _install_fake_mgr(monkeypatch, *, window: int, reserve: int = 4096, raises: bool = False):
    class _FakeMgr:
        def __init__(self, *, provider, model, ecosystem_id=None, db=None):
            if raises:
                raise RuntimeError("simulated window-resolution failure")
            self.token_counter = _FakeCounter()
            self.context_window = window
            self._runtime_tuning = {"completion_reserve_tokens": reserve}

    monkeypatch.setattr(
        "modules.conversations.prompt_budget.PromptBudgetManager", _FakeMgr
    )


def test_small_content_passes_through(monkeypatch):
    _install_fake_mgr(monkeypatch, window=16384, reserve=4096)
    text = "x" * 400  # ~100 tokens
    r = fit_to_budget(text, model="qwen3:8b", provider="ollama", operation="t")
    assert r.fit is True
    assert r.truncated is False
    assert r.text == text
    assert r.reason is None


def test_large_content_is_truncated_to_fit(monkeypatch):
    _install_fake_mgr(monkeypatch, window=16384, reserve=4096)
    text = "y" * (200_000)  # ~50k tokens — far over a 16k window
    r = fit_to_budget(text, model="qwen3:8b", provider="ollama", operation="t")
    assert r.fit is True
    assert r.truncated is True
    assert r.final_tokens <= r.available_tokens
    # Stays under BOTH the guardrail's 0.90 ceiling and the output reserve.
    assert r.final_tokens <= int(16384 * bf._GUARD_UTIL)
    assert r.final_tokens <= 16384 - 4096


def test_overhead_eats_into_available(monkeypatch):
    _install_fake_mgr(monkeypatch, window=16384, reserve=4096)
    overhead = "o" * 20_000  # ~5k tokens of fixed template
    text = "z" * 200_000
    r = fit_to_budget(
        text, model="qwen3:8b", provider="ollama",
        fixed_overhead_text=overhead, operation="t",
    )
    assert r.truncated is True
    # available ≈ min(0.9*16384, 16384-4096) - 5000 - buffer
    input_ceiling = min(int(16384 * bf._GUARD_UTIL), 16384 - 4096)
    assert r.available_tokens <= input_ceiling - 5000


def test_window_too_small_returns_capability_signal(monkeypatch):
    _install_fake_mgr(monkeypatch, window=4096, reserve=4096)  # reserve == window
    text = "anything"
    r = fit_to_budget(text, model="tiny", provider="ollama", operation="t")
    assert r.fit is False
    assert r.reason == "window_too_small"
    assert r.text == ""


def test_overhead_alone_exceeds_window_signals(monkeypatch):
    _install_fake_mgr(monkeypatch, window=8192, reserve=2048)
    overhead = "o" * 40_000  # ~10k tokens > 8k window
    r = fit_to_budget(
        "v", model="m", provider="ollama",
        fixed_overhead_text=overhead, operation="t",
    )
    assert r.fit is False
    assert r.reason == "window_too_small"


def test_fail_open_when_budget_unresolvable(monkeypatch):
    _install_fake_mgr(monkeypatch, window=0, raises=True)
    text = "u" * 100_000
    r = fit_to_budget(text, model="m", provider="p", operation="t")
    # Never worse than the prior no-fitting behaviour: text passes through.
    assert r.fit is True
    assert r.truncated is False
    assert r.text == text
    assert r.reason == "budget_unavailable"


def test_explicit_output_reserve_is_respected(monkeypatch):
    _install_fake_mgr(monkeypatch, window=16384, reserve=4096)
    text = "y" * 200_000
    r = fit_to_budget(
        text, model="m", provider="ollama", output_reserve=10000, operation="t",
    )
    # With a 10k reserve, input must stay under window-10k=6384 (tighter than 0.9*window).
    assert r.final_tokens <= 16384 - 10000


def test_precomputed_overhead_tokens(monkeypatch):
    _install_fake_mgr(monkeypatch, window=16384, reserve=4096)
    text = "y" * 200_000
    r_no = fit_to_budget(text, model="m", provider="ollama", operation="t")
    r_oh = fit_to_budget(
        text, model="m", provider="ollama",
        fixed_overhead_tokens=3000, operation="t",
    )
    # More overhead → less room for the variable text.
    assert r_oh.available_tokens == r_no.available_tokens - 3000
