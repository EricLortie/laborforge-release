"""Explicitly-pinned tools must survive per-turn semantic tool selection.

The per-turn relevance selector narrows an agent's full tool set to a small
"selected surface" (~14 tools) keyed off the agent's PERSONA, not the current
task. A tool a job pins via ``tool_policy.always_include`` (or an ecosystem via
``dynamic_tools.always_include``) is an explicit operator grant and must survive
that narrowing.

Prod failure 2026-06-20 (the original, web-specific case): agent "Uncertain Eric"
held the `baseline-search` job (web_search/brave_search in always_include), the
Brave key resolved, and the search MCP exposed the tools — but selection narrowed
156 available tools to 14 and dropped EVERY web tool, so the agent told the user
it "can't reach the internet."

Prod failure 2026-06-25 (the generalization): the same narrowing dropped the
content-authoring tools (`publish_content`, `author_document_workflow`) when the
agent was asked to write and publish an article, so it never published.
``_reinject_pinned_tools`` re-adds ANY dropped tool that a job/ecosystem pinned
via always_include — not just web primitives.
"""
from modules.conversations.graph_factory import _reinject_pinned_tools


class _T:
    def __init__(self, name, tool_name=None):
        self.name = name
        if tool_name is not None:
            self.tool_name = tool_name


def _names(ts):
    return [t.name for t in ts]


def test_reinjects_dropped_pinned_web_tool_namespaced():
    # Original web case still holds under the generalized function.
    full = [_T("mcp__search__web_search", "web_search"), _T("mcp__memory__recall", "recall")]
    selected = [_T("mcp__memory__recall", "recall")]
    out = _reinject_pinned_tools(selected, full, {"web_search", "recall"})
    assert "mcp__search__web_search" in _names(out)


def test_reinjects_dropped_pinned_content_tool():
    # The generalization: a pinned content-authoring tool dropped by selection
    # must be re-added (the 2026-06-25 author-to-chat failure).
    full = [
        _T("mcp__content__publish_content", "publish_content"),
        _T("mcp__content__author_document_workflow", "author_document_workflow"),
        _T("mcp__memory__recall", "recall"),
    ]
    selected = [_T("mcp__memory__recall", "recall")]
    out = _reinject_pinned_tools(selected, full, {"publish_content", "author_document_workflow"})
    assert "mcp__content__publish_content" in _names(out)
    assert "mcp__content__author_document_workflow" in _names(out)


def test_unpinned_available_tool_stays_dropped():
    # Scope guard: a tool that is available but NOT pinned stays dropped — only
    # explicit always_include pins are force-kept; the rest stay subject to
    # semantic narrowing.
    full = [
        _T("mcp__content__publish_content", "publish_content"),
        _T("mcp__content__delete_content", "delete_content"),
    ]
    out = _reinject_pinned_tools([], full, {"publish_content"})
    assert "mcp__content__publish_content" in _names(out)
    assert "mcp__content__delete_content" not in _names(out)


def test_no_pins_leaves_selection_untouched():
    full = [_T("mcp__content__publish_content", "publish_content")]
    selected = [_T("mcp__memory__recall", "recall")]
    out = _reinject_pinned_tools(selected, full, {"recall"})
    assert _names(out) == ["mcp__memory__recall"]


def test_idempotent_when_already_selected():
    full = [_T("mcp__content__publish_content", "publish_content")]
    selected = [_T("mcp__content__publish_content", "publish_content")]
    out = _reinject_pinned_tools(selected, full, {"publish_content"})
    assert _names(out).count("mcp__content__publish_content") == 1


def test_bare_unnamespaced_name_matches():
    out = _reinject_pinned_tools([], [_T("publish_content", "publish_content")], {"publish_content"})
    assert _names(out) == ["publish_content"]


def test_pin_absent_from_full_tools_is_noop():
    # A pin with no matching tool in the (already-capped) full set does nothing,
    # so re-injection can never grow the surface beyond the full tool list.
    full = [_T("mcp__memory__recall", "recall")]
    out = _reinject_pinned_tools([], full, {"publish_content"})
    assert out == []


def test_multiple_pins_all_reinjected_once():
    full = [
        _T("mcp__search__web_search", "web_search"),
        _T("mcp__content__publish_content", "publish_content"),
        _T("mcp__content__create_document_draft", "create_document_draft"),
    ]
    out = _reinject_pinned_tools([], full, {"web_search", "publish_content", "create_document_draft"})
    assert sorted(_names(out)) == [
        "mcp__content__create_document_draft",
        "mcp__content__publish_content",
        "mcp__search__web_search",
    ]
