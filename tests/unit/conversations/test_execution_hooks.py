"""Tests for the execution hook registry, focused on the BEFORE_LLM_CALL
contribution-collecting path.
"""

from __future__ import annotations

import asyncio
from typing import List

import pytest

from modules.conversations.execution_hooks import (
    ContextContribution,
    ExecutionHookContext,
    ExecutionHookRegistry,
    HookStage,
)


def _ctx(stage: str = HookStage.BEFORE_LLM_CALL) -> ExecutionHookContext:
    return ExecutionHookContext(
        stage=stage,
        ecosystem_id=1,
        conversation_id=42,
        agent_id=7,
    )


@pytest.mark.asyncio
async def test_collect_contributions_empty_when_no_hooks():
    registry = ExecutionHookRegistry()
    contributions = await registry.collect_contributions(_ctx())
    assert contributions == []


@pytest.mark.asyncio
async def test_collect_contributions_returns_single_contribution():
    registry = ExecutionHookRegistry()

    def hook(_ctx: ExecutionHookContext) -> ContextContribution:
        return ContextContribution(source="curator", content="hello world")

    registry.register(HookStage.BEFORE_LLM_CALL, hook)
    contributions = await registry.collect_contributions(_ctx())
    assert len(contributions) == 1
    assert contributions[0].source == "curator"
    assert contributions[0].content == "hello world"
    assert contributions[0].priority == 100  # default


@pytest.mark.asyncio
async def test_collect_contributions_accepts_list_return():
    registry = ExecutionHookRegistry()

    def hook(_ctx: ExecutionHookContext) -> List[ContextContribution]:
        return [
            ContextContribution(source="a", content="x"),
            ContextContribution(source="b", content="y", priority=200),
        ]

    registry.register(HookStage.BEFORE_LLM_CALL, hook)
    contributions = await registry.collect_contributions(_ctx())
    assert [c.source for c in contributions] == ["a", "b"]
    assert contributions[1].priority == 200


@pytest.mark.asyncio
async def test_collect_contributions_ignores_non_contribution_returns():
    registry = ExecutionHookRegistry()

    def telemetry_only(_ctx: ExecutionHookContext) -> None:
        return None  # classic side-effect hook

    def junk(_ctx: ExecutionHookContext) -> str:
        return "not a contribution"  # should be discarded

    def real(_ctx: ExecutionHookContext) -> ContextContribution:
        return ContextContribution(source="real", content="kept")

    registry.register(HookStage.BEFORE_LLM_CALL, telemetry_only)
    registry.register(HookStage.BEFORE_LLM_CALL, junk)
    registry.register(HookStage.BEFORE_LLM_CALL, real)

    contributions = await registry.collect_contributions(_ctx())
    assert [c.source for c in contributions] == ["real"]


@pytest.mark.asyncio
async def test_collect_contributions_filters_mixed_lists():
    """A hook returning a list of mixed types keeps only contributions."""
    registry = ExecutionHookRegistry()

    def hook(_ctx: ExecutionHookContext):
        return [
            ContextContribution(source="ok", content="kept"),
            "garbage",
            None,
            42,
            ContextContribution(source="also_ok", content="also kept"),
        ]

    registry.register(HookStage.BEFORE_LLM_CALL, hook)
    contributions = await registry.collect_contributions(_ctx())
    assert [c.source for c in contributions] == ["ok", "also_ok"]


@pytest.mark.asyncio
async def test_collect_contributions_survives_raising_hook():
    registry = ExecutionHookRegistry()

    def broken(_ctx: ExecutionHookContext) -> ContextContribution:
        raise RuntimeError("kaboom")

    def good(_ctx: ExecutionHookContext) -> ContextContribution:
        return ContextContribution(source="good", content="still here")

    registry.register(HookStage.BEFORE_LLM_CALL, broken)
    registry.register(HookStage.BEFORE_LLM_CALL, good)

    contributions = await registry.collect_contributions(_ctx())
    assert len(contributions) == 1
    assert contributions[0].source == "good"


@pytest.mark.asyncio
async def test_collect_contributions_supports_async_hooks():
    registry = ExecutionHookRegistry()

    async def async_hook(_ctx: ExecutionHookContext) -> ContextContribution:
        await asyncio.sleep(0)
        return ContextContribution(source="async", content="from coroutine")

    registry.register(HookStage.BEFORE_LLM_CALL, async_hook)
    contributions = await registry.collect_contributions(_ctx())
    assert len(contributions) == 1
    assert contributions[0].source == "async"


@pytest.mark.asyncio
async def test_emit_hook_still_returns_only_results():
    """Backwards-compat: existing telemetry callers ignore return values; the
    signature of emit_hook remains a list of HookResult."""
    registry = ExecutionHookRegistry()

    def hook(_ctx: ExecutionHookContext) -> ContextContribution:
        return ContextContribution(source="x", content="y")

    registry.register(HookStage.BEFORE_LLM_CALL, hook)
    results = await registry.emit_hook(_ctx())
    assert len(results) == 1
    assert results[0].ok is True
    # And no leakage of ContextContribution into HookResult shape
    assert not hasattr(results[0], "content")


@pytest.mark.asyncio
async def test_unregister_removes_hook():
    registry = ExecutionHookRegistry()

    def hook(_ctx: ExecutionHookContext) -> ContextContribution:
        return ContextContribution(source="x", content="y")

    registry.register(HookStage.BEFORE_LLM_CALL, hook)
    assert (await registry.collect_contributions(_ctx())) != []
    registry.unregister(HookStage.BEFORE_LLM_CALL, hook)
    assert (await registry.collect_contributions(_ctx())) == []


def test_before_llm_call_stage_exists():
    assert HookStage.BEFORE_LLM_CALL == "before_llm_call"
    assert HookStage.AFTER_LLM_CALL == "after_llm_call"


def test_format_ambient_contributions_renders_with_attribution():
    from modules.conversations.graph_factory import _format_ambient_contributions

    rendered = _format_ambient_contributions(
        [
            ContextContribution(source="curator", content="A relevant fact."),
            ContextContribution(source="supervisor", content="Be concise."),
        ]
    )
    assert "## Ambient context from curator" in rendered
    assert "A relevant fact." in rendered
    assert "## Ambient context from supervisor" in rendered
    assert "Be concise." in rendered
    # Separated by horizontal rule
    assert "---" in rendered


def test_format_ambient_contributions_skips_empty_bodies():
    from modules.conversations.graph_factory import _format_ambient_contributions

    rendered = _format_ambient_contributions(
        [
            ContextContribution(source="empty", content=""),
            ContextContribution(source="whitespace", content="   \n  "),
            ContextContribution(source="real", content="kept"),
        ]
    )
    assert "Ambient context from empty" not in rendered
    assert "Ambient context from whitespace" not in rendered
    assert "Ambient context from real" in rendered
    assert "kept" in rendered


def test_format_ambient_contributions_empty_list_renders_empty():
    from modules.conversations.graph_factory import _format_ambient_contributions

    assert _format_ambient_contributions([]) == ""


# ============================================================================
# AMBIENT BUDGET EVICTION TESTS
# ============================================================================


class _StubCounter:
    """Deterministic char/4 counter so test math is exact regardless of tiktoken."""

    def count_tokens(self, text: str) -> int:
        return max(1, len(text or "") // 4)


def _contrib(source: str, body: str, priority: int = 100) -> "ContextContribution":
    return ContextContribution(source=source, content=body, priority=priority)


def test_apply_ambient_budget_keeps_all_under_cap():
    from modules.conversations.graph_factory import _apply_ambient_budget

    contribs = [_contrib("a", "x" * 40), _contrib("b", "y" * 40)]
    kept, dropped = _apply_ambient_budget(
        contribs, cap_tokens=10_000, counter=_StubCounter()
    )
    assert dropped == 0
    assert [c.source for c in kept] == ["a", "b"]


def test_apply_ambient_budget_drops_lower_priority_when_over():
    """Cap forces eviction; highest-priority kept whole, lowest dropped."""
    from modules.conversations.graph_factory import _apply_ambient_budget

    body = "x" * 600  # ~150 tokens each at char/4
    contribs = [
        _contrib("high", body, priority=200),
        _contrib("mid", body, priority=150),
        _contrib("low", body, priority=100),
    ]
    contribs.sort(key=lambda c: c.priority, reverse=True)
    kept, dropped = _apply_ambient_budget(
        contribs, cap_tokens=200, counter=_StubCounter()
    )
    assert [c.source for c in kept] == ["high"]
    assert dropped == 2


def test_apply_ambient_budget_keeps_top_priority_even_if_oversized():
    """Single highest-priority contribution that alone busts the cap is kept
    anyway — silently dropping the top signal is worse than going over by one
    block."""
    from modules.conversations.graph_factory import _apply_ambient_budget

    huge = _contrib("high", "x" * 4000, priority=200)
    small = _contrib("low", "y" * 40, priority=100)
    kept, dropped = _apply_ambient_budget(
        [huge, small], cap_tokens=300, counter=_StubCounter()
    )
    assert kept[0].source == "high"
    assert dropped == 1


def test_apply_ambient_budget_cap_zero_drops_everything():
    from modules.conversations.graph_factory import _apply_ambient_budget

    contribs = [_contrib("a", "x" * 100), _contrib("b", "y" * 100)]
    kept, dropped = _apply_ambient_budget(
        contribs, cap_tokens=0, counter=_StubCounter()
    )
    assert kept == []
    assert dropped == len(contribs)


def test_apply_ambient_budget_skips_empty_bodies():
    """Empty/whitespace contributions are skipped silently and don't count
    against ``dropped`` — they were never real."""
    from modules.conversations.graph_factory import _apply_ambient_budget

    contribs = [
        _contrib("empty", "", priority=200),
        _contrib("ws", "   ", priority=180),
        _contrib("real", "kept here", priority=100),
    ]
    kept, dropped = _apply_ambient_budget(
        contribs, cap_tokens=10_000, counter=_StubCounter()
    )
    assert [c.source for c in kept] == ["real"]
    assert dropped == 0


def test_apply_ambient_budget_preserves_input_order_within_kept():
    """Eviction never reorders kept contributions — caller's priority sort
    is preserved end-to-end."""
    from modules.conversations.graph_factory import _apply_ambient_budget

    contribs = [
        _contrib("a", "x" * 100, priority=300),
        _contrib("b", "y" * 100, priority=200),
        _contrib("c", "z" * 100, priority=100),
    ]
    kept, _ = _apply_ambient_budget(
        contribs, cap_tokens=10_000, counter=_StubCounter()
    )
    assert [c.source for c in kept] == ["a", "b", "c"]


def test_render_single_contribution_renders_heading_and_body():
    from modules.conversations.graph_factory import _render_single_contribution

    rendered = _render_single_contribution(_contrib("curator", "facts go here"))
    assert rendered.startswith("## Ambient context from curator")
    assert "facts go here" in rendered


def test_render_single_contribution_empty_for_blank_body():
    from modules.conversations.graph_factory import _render_single_contribution

    assert _render_single_contribution(_contrib("x", "")) == ""
    assert _render_single_contribution(_contrib("x", "  \n  ")) == ""
