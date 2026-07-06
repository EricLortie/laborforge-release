"""Unit tests for context-reset trigger math (no DB, no providers)."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from modules.conversations.context_reset import should_trigger_context_reset, ContextResetConfig
from modules.models import Agent, Conversation


class _FakePBM:
    """Minimal stand-in for PromptBudgetManager."""

    def __init__(self, context_window: int, total_budget: int, config_total: int):
        self.context_window = int(context_window)
        self.total_budget = int(total_budget)

        class _Cfg:
            total = int(config_total)

        self.config = _Cfg()


@pytest.fixture
def minimal_agent() -> Agent:
    return Agent(
        id=1,
        slug="test-agent",
        name="Test",
        ecosystem_id=1,
        provider="openrouter",
        model="openrouter/google/gemma-2-9b-it",
    )


@pytest.fixture
def minimal_conversation() -> Conversation:
    return Conversation(id=1, ecosystem_id=1, agent_id=1)


def test_large_context_empty_history_does_not_force_reset(
    monkeypatch, minimal_agent: Agent, minimal_conversation: Conversation
):
    """Regression: large context_window + empty history must not always trigger reset."""

    def _fake_pbm(*args, **kwargs):
        return _FakePBM(context_window=262144, total_budget=258048, config_total=42000)

    monkeypatch.setattr(
        "modules.conversations.context_reset.PromptBudgetManager",
        _fake_pbm,
    )

    decision = should_trigger_context_reset(
        db=None,  # type: ignore[arg-type]
        conversation=minimal_conversation,
        agent=minimal_agent,
        history=[],
        incoming_user_message="Hi",
        cfg=ContextResetConfig(enabled=True, threshold_pct=0.85),
    )
    assert decision["should_reset"] is False
    assert decision["dialogue_tokens"] < decision["dialogue_budget_threshold"]


def test_large_context_fat_history_triggers_reset(
    monkeypatch, minimal_agent: Agent, minimal_conversation: Conversation
):
    """When dialogue alone exceeds headroom, we still request a reset."""

    def _fake_pbm(*args, **kwargs):
        return _FakePBM(context_window=262144, total_budget=258048, config_total=42000)

    monkeypatch.setattr(
        "modules.conversations.context_reset.PromptBudgetManager",
        _fake_pbm,
    )
    class _HeavyTC:
        def __init__(self, *_a, **_k):
            pass

        def count_tokens(self, text: str) -> int:
            return len(text or "") * 400

    monkeypatch.setattr("modules.conversations.context_reset.TokenCounter", _HeavyTC)

    long_msg = "x" * 600
    history = [HumanMessage(content=long_msg), AIMessage(content=long_msg)]
    decision = should_trigger_context_reset(
        db=None,  # type: ignore[arg-type]
        conversation=minimal_conversation,
        agent=minimal_agent,
        history=history,
        incoming_user_message="More",
        cfg=ContextResetConfig(enabled=True, threshold_pct=0.85),
    )
    assert decision["should_reset"] is True


def test_small_context_fallback_budget(monkeypatch, minimal_agent: Agent, minimal_conversation: Conversation):
    """When raw headroom underflows, use fraction-of-window fallback (integration-style PBM)."""

    def _fake_pbm(*args, **kwargs):
        return _FakePBM(context_window=200, total_budget=100, config_total=100)

    monkeypatch.setattr(
        "modules.conversations.context_reset.PromptBudgetManager",
        _fake_pbm,
    )

    class _LenTC:
        def __init__(self, *_a, **_k):
            pass

        def count_tokens(self, text: str) -> int:
            return len(text or "")

    monkeypatch.setattr("modules.conversations.context_reset.TokenCounter", _LenTC)

    decision = should_trigger_context_reset(
        db=None,  # type: ignore[arg-type]
        conversation=minimal_conversation,
        agent=minimal_agent,
        history=[],
        incoming_user_message="x" * 200,
        cfg=ContextResetConfig(enabled=True, threshold_pct=0.85),
    )
    assert decision["dialogue_budget_threshold"] >= 128
    assert decision["should_reset"] is True
