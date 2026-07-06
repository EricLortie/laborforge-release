"""Unit tests for the spotlight navigation index (``search_nav_index``).

Pure, DB-free. Guards the matching/scoring/role/surface logic and the index's
internal invariants (the bounded-drift contract versus the frontend menu).
"""
import re

import pytest

from modules.api.search_nav_index import (
    NAV_INDEX,
    SURFACE_BOTH,
    SURFACE_DISCOVER,
    SURFACE_WORKSPACE,
    search_nav,
)


# ---------------------------------------------------------------------------
# Index invariants
# ---------------------------------------------------------------------------
def test_keys_are_unique():
    keys = [e.key for e in NAV_INDEX]
    assert len(keys) == len(set(keys)), "duplicate nav keys"


def test_keys_match_frontend_itemkey_derivation():
    # Frontend derives itemKey as label.toLowerCase().replace(/[^a-z]/g, '-').
    for entry in NAV_INDEX:
        expected = re.sub(r"[^a-z]", "-", entry.label.lower())
        assert entry.key == expected, f"{entry.label!r} -> key {entry.key!r} != {expected!r}"


def test_path_templates_are_renderable():
    for entry in NAV_INDEX:
        # Only {slug} is a supported field; rendering must not raise.
        entry.path_template.format(slug="example")


def test_surfaces_are_valid():
    valid = {SURFACE_WORKSPACE, SURFACE_DISCOVER, SURFACE_BOTH}
    for entry in NAV_INDEX:
        assert entry.surface in valid


# ---------------------------------------------------------------------------
# Matching & scoring
# ---------------------------------------------------------------------------
def test_exact_label_outranks_substring():
    results = search_nav("agents", slug="admin")
    assert results, "expected a match for 'agents'"
    assert results[0]["title"] == "Agents"
    assert results[0]["score"] == 1.0


def test_prefix_beats_plain_substring():
    # "mem" is a prefix of "Memory" (0.85) and a substring of "Memory Metrics".
    results = search_nav("mem", slug="admin", is_admin=True)
    titles = [r["title"] for r in results]
    assert titles[0] == "Memory"


def test_keyword_match_finds_module_by_synonym():
    # "tracing" is only in the Logs entry's keywords, not its label.
    results = search_nav("tracing", slug="admin")
    assert any(r["title"] == "Logs" for r in results)


def test_no_match_returns_empty():
    assert search_nav("zzzznotathing", slug="admin") == []


@pytest.mark.parametrize("term", ["", "   ", None])
def test_blank_term_returns_empty(term):
    assert search_nav(term, slug="admin") == []


def test_url_is_fully_qualified_with_slug():
    results = search_nav("dashboard", slug="acme")
    assert results[0]["url"] == "/ecosystem/acme/dashboard"


def test_result_shape_matches_search_item_contract():
    item = search_nav("settings", slug="admin", is_superuser=True)[0]
    assert set(item) >= {"type", "id", "title", "url", "group", "source", "score"}
    assert item["type"] == "nav"
    assert item["source"] == "nav"
    assert item["group"] == "Navigation"


def test_limit_is_respected():
    results = search_nav("a", slug="admin", is_admin=True, is_superuser=True, limit=3)
    assert len(results) <= 3


# ---------------------------------------------------------------------------
# Role gating
# ---------------------------------------------------------------------------
def test_admin_only_hidden_from_plain_member():
    # "Integrity" is admin_only.
    member = search_nav("integrity", slug="admin", is_admin=False, is_superuser=False)
    assert member == []
    admin = search_nav("integrity", slug="admin", is_admin=True)
    assert any(r["title"] == "Integrity" for r in admin)


def test_superadmin_only_hidden_from_admin():
    # "Platform Settings" is superadmin_only.
    admin = search_nav("platform", slug="admin", is_admin=True, is_superuser=False)
    assert admin == []
    superuser = search_nav("platform", slug="admin", is_superuser=True)
    assert any(r["title"] == "Platform Settings" for r in superuser)


# ---------------------------------------------------------------------------
# Surface / scope gating
# ---------------------------------------------------------------------------
def test_workspace_entry_needs_slug():
    # Dashboard is workspace-only and needs a slug; without one it is skipped.
    assert search_nav("dashboard", slug=None) == []


def test_discover_entry_visible_without_slug_on_discover_scope():
    # "Discover" has surface=both and a slugless path, so it works anonymously.
    results = search_nav("discover", slug=None, scope=SURFACE_DISCOVER)
    assert any(r["title"] == "Discover" and r["url"] == "/discover" for r in results)


def test_workspace_only_entry_excluded_from_discover_scope():
    # Dashboard is workspace surface; a discover-scope search must not surface it.
    results = search_nav("dashboard", slug="admin", scope=SURFACE_DISCOVER)
    assert all(r["title"] != "Dashboard" for r in results)
