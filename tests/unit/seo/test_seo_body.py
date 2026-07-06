"""Unit tests for the public SEO <body> builder (modules/seo/body.py).

These are DB-free: the no-enrichment paths (apex pages) need no session, and the
agent enricher is exercised with monkeypatched visibility queries. Real-DB
coverage (and the no-leak invariant) lives in
tests/integration/test_discover_seo_html.py.
"""

from __future__ import annotations

import types

from modules.seo.body import (
    build_public_body_html,
    _entity_ul,
    _h,
    _link,
)
from modules.seo.schema import SeoMetadataEffective


def _effective(**kw) -> SeoMetadataEffective:
    base = dict(
        title="Test Title",
        description="Test description.",
        image_url=None,
        page_type="website",
        canonical_path="/discover",
        canonical_url="https://laborforge.io/discover",
        twitter_card="summary",
    )
    base.update(kw)
    return SeoMetadataEffective(**base)


def test_h_escapes_html():
    assert _h('<script>"&') == "&lt;script&gt;&quot;&amp;"
    assert _h(None) == ""


def test_link_escapes_label_and_path():
    assert _link("/discover/agent/x", "<b>N</b>") == '<a href="/discover/agent/x">&lt;b&gt;N&lt;/b&gt;</a>'


def test_entity_ul_skips_empty_and_renders_blurb():
    html = _entity_ul(
        [
            ("/a", "Alpha", "blurb a"),
            ("", "Skip", "x"),
            ("/b", "Beta", None),
        ]
    )
    assert '<a href="/a">Alpha</a> — blurb a' in html
    assert "Skip" not in html
    assert '<a href="/b">Beta</a>' in html
    assert html.startswith("<ul>") and html.endswith("</ul>")


def test_entity_ul_empty_is_blank():
    assert _entity_ul([]) == ""


def test_build_body_lead_and_footer_no_db():
    # apex_page is not enriched -> no DB access; db can be None.
    eff = _effective(title="Platform Status", description="Live health signals.")
    html = build_public_body_html(
        None,
        subject_type="apex_page",
        subject_id=0,
        effective=eff,
        base_url="https://laborforge.io",
    )
    assert 'data-seo-prerender="1"' in html
    assert "<h1>Platform Status</h1>" in html
    assert "Live health signals." in html
    # Agent-facing pointers in the footer
    assert "/llms.txt" in html
    assert "/sitemap.xml" in html
    assert "https://laborforge.io/api/public/ecosystems" in html


def test_build_body_escapes_effective_fields_no_db():
    eff = _effective(title="<script>x</script>", description='a & b "c"')
    html = build_public_body_html(None, subject_type="apex_page", subject_id=0, effective=eff)
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html
    assert "a &amp; b &quot;c&quot;" in html


def test_build_body_never_raises_on_enrich_failure(monkeypatch):
    """A broken enricher must degrade to lead+footer, not propagate."""
    import modules.seo.body as body

    def _boom(_db):
        raise RuntimeError("db exploded")

    monkeypatch.setattr(body, "_public_agent_query", _boom)
    eff = _effective(title="Agent X", description="Blurb.")
    html = build_public_body_html(object(), subject_type="agent", subject_id=1, effective=eff)
    assert "<h1>Agent X</h1>" in html  # lead still rendered
    assert "/llms.txt" in html  # footer still rendered


def test_agent_enricher_escapes_persona_and_links(monkeypatch):
    import modules.seo.body as body

    fake_agent = types.SimpleNamespace(
        id=1,
        slug="agent-x",
        name="Agent X",
        public_description="Public blurb.",
        persona="PERSONA_MARKER with <script>alert(1)</script> tail",
        ecosystem_id=2,
    )
    fake_eco = types.SimpleNamespace(id=2, slug="eco-x", name="Eco X")

    class _Q:
        def __init__(self, obj):
            self._obj = obj

        def filter(self, *a, **k):
            return self

        def first(self):
            return self._obj

    monkeypatch.setattr(body, "_public_agent_query", lambda db: _Q(fake_agent))
    monkeypatch.setattr(body, "_public_ecosystem_query", lambda db: _Q(fake_eco))

    eff = _effective(title="Agent X", description="Public blurb.", page_type="profile")
    html = build_public_body_html(object(), subject_type="agent", subject_id=1, effective=eff)

    # XSS-safe: the raw tag never survives (stripped by plain-text + escaping),
    # but the persona prose still renders.
    assert "<script>" not in html
    assert "PERSONA_MARKER" in html
    assert "/discover/chat/agent-x" in html
    assert "/discover/ecosystem/eco-x" in html


def test_inject_root_body_replaces_empty_root():
    from modules.api.public_seo_html import _inject_root_body

    shell = '<html><body><div id="root"></div></body></html>'
    out = _inject_root_body(shell, "<main>HI</main>")
    assert '<div id="root"><main>HI</main></div>' in out


def test_inject_root_body_replaces_apex_fallback():
    """The static apex fallback inside #root must be swapped out, not duplicated,
    on proxied /discover routes (the renderer fetches the same index.html shell)."""
    from modules.api.public_seo_html import _inject_root_body

    shell = (
        '<html><body><div id="root">'
        '<main>STATIC APEX HERO</main>'
        '</div><script src="/x.js"></script></body></html>'
    )
    out = _inject_root_body(shell, "<main>PER ROUTE</main>")
    assert "STATIC APEX HERO" not in out
    assert '<div id="root"><main>PER ROUTE</main></div>' in out
    assert '<script src="/x.js"></script>' in out  # rest of shell intact


def test_inject_root_body_fallback_before_body():
    from modules.api.public_seo_html import _inject_root_body

    shell = "<html><body><p>no root here</p></body></html>"
    out = _inject_root_body(shell, "<main>HI</main>")
    assert "<main>HI</main>\n</body>" in out


def test_inject_root_body_noop_on_empty_body():
    from modules.api.public_seo_html import _inject_root_body

    shell = '<div id="root"></div>'
    assert _inject_root_body(shell, "") == shell
