"""Unit tests for the operating-mode resolver (Capability A / A7)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.conversations.operating_mode_resolver import (
    is_mode_allowed_for_agent,
    resolve_operating_mode,
    mode_allowed_tool_patterns,
    scope_tools_to_mode,
)


def _tool(name):
    return SimpleNamespace(name=name)


def _agent(policy="__unset__", eco=1):
    settings = {} if policy == "__unset__" else {"mode_policy": policy}
    return SimpleNamespace(id=1, ecosystem_id=eco, settings=settings)


# --- mode_policy gate ------------------------------------------------------

def test_policy_allow_default():
    assert is_mode_allowed_for_agent(_agent(), "investigate") is True
    assert is_mode_allowed_for_agent(_agent("allow"), "investigate") is True


def test_policy_deny():
    assert is_mode_allowed_for_agent(_agent("deny"), "investigate") is False


def test_policy_allowlist():
    a = _agent({"allowlist": ["investigate", "audit"]})
    assert is_mode_allowed_for_agent(a, "investigate") is True
    assert is_mode_allowed_for_agent(a, "content_creation") is False


def test_policy_unknown_shape_fail_closed():
    assert is_mode_allowed_for_agent(_agent("weird"), "investigate") is False
    assert is_mode_allowed_for_agent(_agent(), "") is False


# --- resolve_operating_mode (gate paths, no DB import needed) ---------------

def test_resolve_none_without_slug():
    assert resolve_operating_mode(MagicMock(), _agent(), {}) is None
    assert resolve_operating_mode(MagicMock(), _agent(), None) is None


def test_resolve_deny_short_circuits_before_query():
    db = MagicMock()
    out = resolve_operating_mode(db, _agent("deny"), {"operating_mode": "investigate"})
    assert out is None
    db.query.assert_not_called()  # the gate fires before any DB query


def test_resolve_returns_row_when_allowed():
    db = MagicMock()
    sentinel = object()
    db.query.return_value.filter.return_value.first.return_value = sentinel
    out = resolve_operating_mode(db, _agent(eco=7), {"operating_mode": "investigate"})
    assert out is sentinel


# --- mode_allowed_tool_patterns -------------------------------------------

def test_tool_patterns_none_for_no_mode():
    assert mode_allowed_tool_patterns(None) is None


def test_tool_patterns_none_for_advisory():
    m = SimpleNamespace(enforcement="advisory", tool_policy={"allowed_tools": ["x"]})
    assert mode_allowed_tool_patterns(m) is None


def test_tool_patterns_for_strict():
    m = SimpleNamespace(enforcement="strict", tool_policy={"allowed_tools": ["mcp__content__*"]})
    assert mode_allowed_tool_patterns(m) == ["mcp__content__*"]


def test_tool_patterns_none_when_no_allowed_tools():
    assert mode_allowed_tool_patterns(SimpleNamespace(enforcement="strict", tool_policy={})) is None


# --- scope_tools_to_mode (the hot-path narrowing, in isolation) ------------

_SURFACE = [
    _tool("mcp__content__create_article"),
    _tool("mcp__content__publish"),
    _tool("mcp__search__web_search"),
    _tool("mcp__memory__save_agent_memory"),
]


def _names(tools):
    return [t.name for t in tools]


def test_scope_noop_for_no_mode():
    out, applied = scope_tools_to_mode(_SURFACE, None)
    assert applied is False
    assert out is _SURFACE  # unchanged identity — "do not filter"


def test_scope_noop_for_advisory():
    m = SimpleNamespace(enforcement="advisory", tool_policy={"allowed_tools": ["mcp__search__*"]})
    out, applied = scope_tools_to_mode(_SURFACE, m)
    assert applied is False
    assert _names(out) == _names(_SURFACE)


def test_scope_noop_when_no_allowed_tools():
    m = SimpleNamespace(enforcement="strict", tool_policy={})
    out, applied = scope_tools_to_mode(_SURFACE, m)
    assert applied is False


def test_scope_narrows_strict_mode():
    m = SimpleNamespace(
        enforcement="strict",
        tool_policy={"allowed_tools": ["mcp__search__*", "mcp__memory__*"]},
    )
    out, applied = scope_tools_to_mode(_SURFACE, m)
    assert applied is True
    assert _names(out) == ["mcp__search__web_search", "mcp__memory__save_agent_memory"]


def test_scope_is_always_a_subset_never_grants():
    # a pattern that matches nothing in the surface yields an empty set, never a superset
    m = SimpleNamespace(enforcement="strict", tool_policy={"allowed_tools": ["mcp__nonexistent__*"]})
    out, applied = scope_tools_to_mode(_SURFACE, m)
    assert applied is True
    assert out == []
    # and the result is always contained in the input surface
    full = SimpleNamespace(enforcement="strict", tool_policy={"allowed_tools": ["*"]})
    out2, _ = scope_tools_to_mode(_SURFACE, full)
    assert set(_names(out2)).issubset(set(_names(_SURFACE)))
