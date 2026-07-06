"""Unit tests for the global-search facade helpers (``modules.api.search``).

DB-free: exercises scoring, visibility predicates, snippet/title rendering, the
fail-closed membership resolution, and the camelCase envelope contract using
lightweight fakes and mocks.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.api import search as search_mod
from modules.api.search import (
    SearchEnvelope,
    SearchGroup,
    SearchItem,
    _membership,
    _merge_semantic_into_content,
    _score_row,
    _search_semantic,
    _snippet_for,
    _tenant_base_query,
    _title_for,
)
from modules.vector_search import SearchResponse, SearchResult


def _content_item(id, source="keyword", score=0.5):
    return SearchItem(type="content", id=id, title=f"c{id}", url=f"/u{id}",
                      group="Content", source=source, score=score)


# ---------------------------------------------------------------------------
# Scoring (reuses discover_search SEARCH_FIELDS columns/weights)
# ---------------------------------------------------------------------------
def _agent(name="", slug="", public_description=""):
    return SimpleNamespace(name=name, slug=slug, public_description=public_description, id=1)


def test_exact_title_match_scores_highest():
    score = _score_row("research", _agent(name="research"), "agent")
    assert score == pytest.approx(1.0)  # A-tier 0.9 + exact 0.1


def test_prefix_beats_substring_beats_description():
    prefix = _score_row("res", _agent(name="researcher"), "agent")          # 0.9 + 0.05
    substring = _score_row("arch", _agent(name="researcher"), "agent")      # 0.9
    prose = _score_row("helpful", _agent(public_description="a helpful bot"), "agent")  # C 0.4
    assert prefix > substring > prose
    assert prose == pytest.approx(0.4)


def test_no_match_scores_zero():
    assert _score_row("absent", _agent(name="researcher"), "agent") == 0.0


def test_best_field_wins_across_tiers():
    # Title prefix (0.95) should beat a description substring (0.4) on same row.
    row = _agent(name="researcher", public_description="researcher of things")
    assert _score_row("res", row, "agent") == pytest.approx(0.95)


# ---------------------------------------------------------------------------
# Title / snippet rendering
# ---------------------------------------------------------------------------
def test_content_title_uses_filename():
    row = SimpleNamespace(filename="notes.md", id=7)
    assert _title_for("content", row) == "notes.md"


def test_title_falls_back_when_unnamed():
    row = SimpleNamespace(name=None, id=9)
    assert _title_for("agent", row) == "Agent #9"


def test_snippet_truncates_long_prose():
    long_text = "x" * 300
    row = SimpleNamespace(public_description=long_text)
    snippet = _snippet_for("agent", row)
    assert snippet.endswith("…")
    assert len(snippet) <= 161


def test_snippet_none_when_no_prose_field():
    assert _snippet_for("content", SimpleNamespace(filename="a.md")) is None


# ---------------------------------------------------------------------------
# Tenant-scoped base query (fail-closed for non-members)
# ---------------------------------------------------------------------------
def test_workflow_hidden_from_nonmembers():
    # No public-visibility column -> None -> excluded for non-members (fail-closed).
    assert _tenant_base_query(MagicMock(), "workflow", 1, False, None) is None


def test_workflow_visible_to_members():
    assert _tenant_base_query(MagicMock(), "workflow", 1, True, SimpleNamespace(id=1)) is not None


def test_content_visible_to_nonmembers_via_public_subset():
    assert _tenant_base_query(MagicMock(), "content", 1, False, None) is not None


def test_catalog_types_build_a_query():
    for entity in ("skill", "job", "project"):
        assert _tenant_base_query(MagicMock(), entity, 1, True, SimpleNamespace(id=1)) is not None


def test_unknown_tenant_entity_returns_none():
    assert _tenant_base_query(MagicMock(), "nope", 1, True, None) is None


# ---------------------------------------------------------------------------
# Membership resolution
# ---------------------------------------------------------------------------
def test_anonymous_is_not_member():
    assert _membership(MagicMock(), None, 1) == (False, None)


def test_superuser_is_admin_member_everywhere():
    user = SimpleNamespace(id=1, is_superuser=True)
    assert _membership(MagicMock(), user, 99) == (True, "admin")


def test_no_ecosystem_context_is_not_member():
    user = SimpleNamespace(id=1, is_superuser=False)
    assert _membership(MagicMock(), user, None) == (False, None)


def test_member_role_is_returned():
    user = SimpleNamespace(id=1, is_superuser=False)
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(role="member")
    assert _membership(db, user, 5) == (True, "member")


def test_non_member_with_context_is_fail_closed():
    user = SimpleNamespace(id=1, is_superuser=False)
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    assert _membership(db, user, 5) == (False, None)


# ---------------------------------------------------------------------------
# Envelope contract
# ---------------------------------------------------------------------------
def test_envelope_serializes_camel_case():
    env = SearchEnvelope(
        query="hi",
        groups=[SearchGroup(group="Navigation", items=[SearchItem(
            type="nav", id="dashboard", title="Dashboard", url="/x",
            group="Navigation", source="nav", score=1.0,
        )])],
        total=1,
        degradation_reason="embeddings down",
        took_ms=12.3,
    )
    dumped = env.model_dump(by_alias=True)
    assert "degradationReason" in dumped
    assert "tookMs" in dumped
    assert dumped["groups"][0]["items"][0]["type"] == "nav"


def test_degraded_defaults_false():
    assert SearchEnvelope(query="x").degraded is False


# ---------------------------------------------------------------------------
# Semantic tier: fusion into the Content group
# ---------------------------------------------------------------------------
def test_merge_dedups_by_content_id_keyword_wins():
    groups = [SearchGroup(group="Content", items=[_content_item(1, "keyword", 0.9)])]
    sem = [_content_item(1, "semantic", 0.5), _content_item(2, "semantic", 0.6)]
    _merge_semantic_into_content(groups, sem, limit=8)
    content = next(g for g in groups if g.group == "Content")
    assert [it.id for it in content.items] == [1, 2]  # sorted by score 0.9, 0.6
    assert next(it for it in content.items if it.id == 1).source == "keyword"


def test_merge_creates_content_group_when_absent():
    groups = [SearchGroup(group="Agents", items=[])]
    _merge_semantic_into_content(groups, [_content_item(5, "semantic", 0.4)], limit=8)
    assert any(g.group == "Content" for g in groups)


def test_merge_caps_at_limit_keeping_top_scores():
    groups = [SearchGroup(group="Content", items=[])]
    sem = [_content_item(i, "semantic", i / 10) for i in range(10)]
    _merge_semantic_into_content(groups, sem, limit=3)
    content = next(g for g in groups if g.group == "Content")
    assert {it.id for it in content.items} == {9, 8, 7}


def test_merge_noop_on_empty():
    groups = [SearchGroup(group="Content", items=[])]
    _merge_semantic_into_content(groups, [], limit=8)
    assert groups[0].items == []


def _vector_resp(results, degraded=False, errors=None):
    return SearchResponse(
        query="x", results=results, total_results=len(results), search_time_ms=1.0,
        collection_name="c", filters_applied={}, degraded=degraded, errors=errors or [],
    )


def test_semantic_maps_and_dedups_chunks_to_content(monkeypatch):
    resp = _vector_resp([
        SearchResult(document_id=10, chunk_id=1, content="alignment notes", similarity_score=0.7, metadata={}),
        SearchResult(document_id=10, chunk_id=2, content="same doc again", similarity_score=0.6, metadata={}),
        SearchResult(document_id=99, chunk_id=3, content="unmapped doc", similarity_score=0.5, metadata={}),
    ])

    class FakeSvc:
        def __init__(self, *a):
            pass

        def search(self, term, top_k):
            return resp

    monkeypatch.setattr(search_mod, "VectorSearchService", FakeSvc)
    monkeypatch.setattr(search_mod, "_url_for", lambda e, row, db, slug: f"/ecosystem/{slug}/content/{row.id}")
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [
        SimpleNamespace(id=42, filename="doc.md", vector_document_id=10),
    ]
    items, degraded, reason = _search_semantic(db, 1, "admin", "alignment", 8, None)
    assert degraded is False
    assert len(items) == 1  # doc 10 mapped+deduped; doc 99 unmapped dropped
    assert items[0].id == 42 and items[0].source == "semantic"
    assert items[0].url == "/ecosystem/admin/content/42"


def test_semantic_propagates_degraded(monkeypatch):
    class FakeSvc:
        def __init__(self, *a):
            pass

        def search(self, term, top_k):
            return _vector_resp([], degraded=True, errors=["embeddings down"])

    monkeypatch.setattr(search_mod, "VectorSearchService", FakeSvc)
    items, degraded, reason = _search_semantic(MagicMock(), 1, "admin", "x", 8, None)
    assert items == [] and degraded is True and reason == "embeddings down"


def test_semantic_exception_degrades_not_raises(monkeypatch):
    class FakeSvc:
        def __init__(self, *a):
            pass

        def search(self, term, top_k):
            raise RuntimeError("boom")

    monkeypatch.setattr(search_mod, "VectorSearchService", FakeSvc)
    items, degraded, _ = _search_semantic(MagicMock(), 1, "admin", "x", 8, None)
    assert items == [] and degraded is True


def test_semantic_skipped_when_content_excluded(monkeypatch):
    calls = {"n": 0}

    class FakeSvc:
        def __init__(self, *a):
            pass

        def search(self, *a, **k):
            calls["n"] += 1
            return _vector_resp([])

    monkeypatch.setattr(search_mod, "VectorSearchService", FakeSvc)
    items, degraded, _ = _search_semantic(MagicMock(), 1, "admin", "x", 8, {"agent"})
    assert items == [] and calls["n"] == 0  # service never invoked


def test_semantic_noop_without_ecosystem_context():
    items, degraded, _ = _search_semantic(MagicMock(), None, None, "x", 8, None)
    assert items == [] and degraded is False


def test_group_order_is_stable():
    # Groups should sort into the canonical render order regardless of input order.
    groups = [
        SearchGroup(group="Ecosystems", items=[]),
        SearchGroup(group="Navigation", items=[]),
        SearchGroup(group="Agents", items=[]),
    ]
    order = search_mod._GROUP_ORDER
    groups.sort(key=lambda g: order.index(g.group) if g.group in order else 99)
    assert [g.group for g in groups] == ["Navigation", "Agents", "Ecosystems"]
