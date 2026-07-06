"""Unit tests for the telemetry-pass binding + evidence helpers (mock session; no DB)."""
from datetime import datetime, timezone
from unittest.mock import MagicMock

from modules.capability_expression.contract import DynamicEvidence, StaticEvidence
from modules.capability_expression.telemetry import (
    _augment_static_with_tools,
    _discovered_tool_capabilities,
    _dynamic_for_tools,
    _tools_for_capability,
)

_WINDOW_START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _db_with_tool_rows(rows):
    db = MagicMock()
    db.query.return_value.all.return_value = rows
    return db


def test_discovered_caps_split_exact_vs_wildcard():
    db = _db_with_tool_rows([
        ("rag_search", ["content.search"]),
        ("save_mem", ["memory.persist", "memory.*"]),
        ("admin_tool", ["admin"]),   # category token -> wildcard
        ("bad_row", None),           # tolerated
    ])
    exact, wildcards = _discovered_tool_capabilities(db)
    assert exact["content.search"] == {"rag_search"}
    assert exact["memory.persist"] == {"save_mem"}
    assert ("memory.*", "save_mem") in wildcards
    assert ("admin", "admin_tool") in wildcards


def test_tools_for_capability_resolves_exact_and_wildcard():
    exact = {"content.search": {"rag_search"}, "memory.persist": {"save_mem"}}
    wildcards = [("memory.*", "mem_tool"), ("admin", "admin_tool")]
    assert _tools_for_capability("content.search", exact, wildcards) == {"rag_search"}
    assert _tools_for_capability("memory.persist", exact, wildcards) == {"save_mem", "mem_tool"}
    assert _tools_for_capability("admin.diagnostics", exact, wildcards) == {"admin_tool"}
    assert _tools_for_capability("nothing.here", exact, wildcards) == set()


def test_dynamic_for_no_tools_is_empty():
    assert _dynamic_for_tools(MagicMock(), set(), _WINDOW_START) == DynamicEvidence()


def _db_with_day_rows(rows):
    db = MagicMock()
    db.query.return_value.filter.return_value.group_by.return_value.all.return_value = rows
    return db


def test_dynamic_aggregates_days_and_computes_consistency():
    d1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    d2 = datetime(2026, 1, 5, tzinfo=timezone.utc)
    d3 = datetime(2026, 1, 9, tzinfo=timezone.utc)
    # (day, total, successes): day2 had a failure -> 2 of 3 days perfect.
    db = _db_with_day_rows([(d1, 10, 10), (d2, 10, 8), (d3, 12, 12)])
    ev = _dynamic_for_tools(db, {"t"}, _WINDOW_START)
    assert ev.executions == 32
    assert ev.successes == 30
    assert ev.window_days == 9          # 2026-01-01 .. 2026-01-09 inclusive
    assert ev.consistency == 2 / 3      # pass^k by day: 2/3 perfect days


def test_dynamic_single_active_day_has_no_consistency():
    d1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ev = _dynamic_for_tools(_db_with_day_rows([(d1, 5, 5)]), {"t"}, _WINDOW_START)
    assert ev.window_days == 1
    assert ev.consistency is None       # one day is not a consistency claim -> caps at proven_once


def test_dynamic_no_rows_is_empty():
    assert _dynamic_for_tools(_db_with_day_rows([]), {"t"}, _WINDOW_START) == DynamicEvidence()


def test_augment_static_with_discovered_tools_unorphans_a_file_orphan():
    # A file-only-orphan (taxonomy-declared, no code site) that has discovered tools bound is
    # actually built — the augmentation must reflect that so it isn't mislabeled an orphan.
    file_orphan = StaticEvidence(declared=True, implementing_tools=0, code_sites=0)
    assert not file_orphan.is_built

    augmented = _augment_static_with_tools(file_orphan, {"tool_a", "tool_b"})
    assert augmented.is_built
    assert augmented.implementing_tools == 2

    # No discovered tools -> unchanged (stays a true orphan).
    assert _augment_static_with_tools(file_orphan, set()) is file_orphan


def test_augment_does_not_shrink_existing_implementing_tools():
    rich = StaticEvidence(declared=True, implementing_tools=5, code_sites=3)
    assert _augment_static_with_tools(rich, {"one"}).implementing_tools == 5  # max, never lower
