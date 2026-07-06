"""Unit tests for the dynamic sitemap builders (modules/api/sitemap.py)."""

from __future__ import annotations

import types

from modules.api.sitemap import (
    _SECTIONS,
    paths_for_section,
    render_sitemap_index,
    render_urlset,
)


def test_index_lists_all_sections():
    xml = render_sitemap_index("https://laborforge.io", _SECTIONS)
    assert xml.startswith("<?xml")
    assert "<sitemapindex" in xml
    for s in _SECTIONS:
        assert f"https://laborforge.io/sitemap-{s}.xml" in xml


def test_urlset_escapes_and_builds_locs():
    xml = render_urlset(
        "https://laborforge.io", ["/discover/agent/a&b", "/discover/x"], changefreq="weekly"
    )
    assert "<urlset" in xml
    assert "https://laborforge.io/discover/agent/a&amp;b" in xml  # XML-escaped
    assert "<changefreq>weekly</changefreq>" in xml


def test_static_section_needs_no_db():
    paths = paths_for_section(None, "static")
    assert "/" in paths
    assert "/discover/agents" in paths


def test_unknown_section_returns_empty():
    assert paths_for_section(None, "nonsense") == []


def test_agents_section_skips_slugless(monkeypatch):
    import modules.api.sitemap as sm

    class _Q:
        def __init__(self, rows):
            self._rows = rows

        def filter(self, *a, **k):
            return self

        def limit(self, n):
            return self

        def all(self):
            return self._rows

    rows = [
        types.SimpleNamespace(slug="alpha"),
        types.SimpleNamespace(slug="beta"),
        types.SimpleNamespace(slug=None),
    ]
    monkeypatch.setattr(sm, "_public_agent_query", lambda db: _Q(rows))
    assert paths_for_section(object(), "agents") == [
        "/discover/agent/alpha",
        "/discover/agent/beta",
    ]
