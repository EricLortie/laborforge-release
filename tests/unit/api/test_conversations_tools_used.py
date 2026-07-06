"""Tests for tools_used backfill in conversation API."""

from __future__ import annotations

import pytest

from modules.api.conversations import _resolve_tools_used


@pytest.mark.unit
def test_resolve_tools_used_backfills_from_details() -> None:
    details = [
        {"tool_name": "mcp__content__rag_search_content", "status": "completed"},
        {"tool_name": "mcp__search__web_search", "status": "completed"},
    ]
    assert _resolve_tools_used([], details) == [
        "mcp__content__rag_search_content",
        "mcp__search__web_search",
    ]


@pytest.mark.unit
def test_resolve_tools_used_preserves_existing() -> None:
    existing = ["legacy_tool"]
    assert _resolve_tools_used(existing, [{"tool_name": "other"}]) == existing


@pytest.mark.unit
def test_resolve_tools_used_empty_details() -> None:
    assert _resolve_tools_used(None, None) is None
    assert _resolve_tools_used([], None) == []
