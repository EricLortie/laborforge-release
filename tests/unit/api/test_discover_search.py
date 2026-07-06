"""Unit tests for the standardized discovery search helper.

Guards the Phase-0 extraction in `modules/api/discover_search.py`: the helper
must produce the same OR-of-ILIKE the inline chains did, over the declared
columns, and degrade cleanly on empty/unknown input.
"""
import pytest

from modules.api.discover_search import (
    SEARCH_FIELDS,
    build_discovery_search,
    search_columns,
)

ENTITIES = ["ecosystem", "agent", "content", "job", "skill", "workflow", "project"]


@pytest.mark.parametrize("entity", ENTITIES)
def test_every_entity_declares_columns(entity):
    assert search_columns(entity), f"{entity} declares no search columns"


def test_agent_columns_are_the_expected_set():
    assert [c.key for c in search_columns("agent")] == ["name", "slug", "public_description"]


def test_content_columns_include_slug_now_standardized():
    # Phase-0 standardization: content searches filename AND slug everywhere
    # (the global list previously matched filename only).
    assert [c.key for c in search_columns("content")] == ["filename", "slug"]


def test_unknown_entity_is_empty_and_yields_no_filter():
    assert search_columns("nope") == []
    assert build_discovery_search("nope", "anything") is None


@pytest.mark.parametrize("term", ["", None])
def test_empty_term_yields_no_filter(term):
    assert build_discovery_search("agent", term) is None


def test_filter_is_or_over_every_declared_column():
    clause = build_discovery_search("agent", "research")
    assert clause is not None
    # or_() builds a BooleanClauseList with one ILIKE clause per column.
    assert len(clause.clauses) == len(search_columns("agent"))


def test_filter_compiles_to_like_with_wrapped_pattern():
    clause = build_discovery_search("skill", "data")
    sql = str(clause.compile(compile_kwargs={"literal_binds": True}))
    assert "like" in sql.lower()          # ilike renders as (I)LIKE depending on dialect
    assert "%data%" in sql                # pattern wrapped exactly as before


def test_search_fields_weights_are_valid_tiers():
    for entity, fields in SEARCH_FIELDS.items():
        for _col, weight in fields:
            assert weight in {"A", "B", "C"}, f"{entity} has invalid weight {weight!r}"
