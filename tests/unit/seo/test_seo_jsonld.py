"""Unit tests for per-entity JSON-LD (modules/api/public_seo_html.py)."""

from __future__ import annotations

import json
import re

from modules.api.public_seo_html import (
    _build_jsonld,
    _jsonld_html_safe,
    _jsonld_schema_type,
)
from modules.seo.schema import SeoMetadataEffective


def _eff(**kw) -> SeoMetadataEffective:
    base = dict(
        title="T",
        description="D",
        image_url=None,
        page_type="website",
        canonical_path="/discover/agent/x",
        canonical_url="https://laborforge.io/discover/agent/x",
        site_name="LaborForge",
        twitter_card="summary",
    )
    base.update(kw)
    return SeoMetadataEffective(**base)


def _inner(script_html: str) -> dict:
    """Parse the JSON payload out of a <script type=ld+json> tag.

    json.loads decodes the \\uXXXX escaping back to the original characters.
    """
    m = re.search(r">(.*)</script>", script_html, re.DOTALL)
    assert m, script_html
    return json.loads(m.group(1))


def test_schema_type_mapping():
    assert _jsonld_schema_type("agent", "profile") == "Person"
    assert _jsonld_schema_type("ecosystem", "profile") == "Organization"
    assert _jsonld_schema_type("content", "article") == "Article"
    assert _jsonld_schema_type("social_post", "article") == "SocialMediaPosting"
    assert _jsonld_schema_type("discover_page", "website") == "CollectionPage"
    # fallback by page_type when subject_type is unknown
    assert _jsonld_schema_type("", "article") == "Article"
    assert _jsonld_schema_type("", "profile") == "Person"
    assert _jsonld_schema_type("", "website") == "WebPage"


def test_html_safe_neutralizes_script_and_entities():
    out = _jsonld_html_safe('{"x":"</script><b>&"}')
    assert "</script>" not in out
    assert "<" not in out and ">" not in out and "&" not in out


def test_build_jsonld_agent_node():
    eff = _eff(title="Agent X", description="a bio", page_type="profile")
    html = _build_jsonld(None, subject_type="agent", subject_id=1, effective=eff, base_url="https://laborforge.io")
    assert html.startswith('<script type="application/ld+json">')
    data = _inner(html)
    assert data["@context"] == "https://schema.org"
    assert data["@type"] == "Person"
    assert data["name"] == "Agent X"
    assert data["description"] == "a bio"
    assert data["url"] == "https://laborforge.io/discover/agent/x"
    assert data["isPartOf"]["@type"] == "WebSite"
    assert data["isPartOf"]["url"] == "https://laborforge.io"


def test_build_jsonld_article_has_headline():
    eff = _eff(title="An Essay", description="d", page_type="article")
    data = _inner(_build_jsonld(None, subject_type="content", subject_id=1, effective=eff, base_url="https://laborforge.io"))
    assert data["@type"] == "Article"
    assert data["headline"] == "An Essay"


def test_build_jsonld_escapes_script_breakout():
    eff = _eff(title="</script><script>alert(1)</script>", description="d", page_type="profile")
    html = _build_jsonld(None, subject_type="agent", subject_id=1, effective=eff, base_url="https://laborforge.io")
    # No raw breakout: only the single legitimate closing tag survives.
    assert "<script>alert(1)</script>" not in html
    assert html.count("</script>") == 1
    # …yet the value round-trips correctly when parsed.
    assert _inner(html)["name"] == "</script><script>alert(1)</script>"


def test_jsonld_re_strips_static_multiline_block():
    from modules.api.public_seo_html import _JSONLD_RE

    shell = (
        "<head><title>x</title>\n"
        '<script type="application/ld+json">\n'
        '    {\n      "@type": "WebSite"\n    }\n'
        "    </script>\n"
        "</head>"
    )
    assert len(_JSONLD_RE.findall(shell)) == 1
    assert "ld+json" not in _JSONLD_RE.sub("", shell)


def test_build_jsonld_hub_itemlist(monkeypatch):
    import modules.api.public_seo_html as psh

    monkeypatch.setattr(
        psh,
        "hub_items",
        lambda db, sid: [("/discover/agent/a", "Alpha", "x"), ("/discover/agent/b", "Beta", None)],
    )
    eff = _eff(
        title="Public AI Agents",
        description="hub",
        page_type="website",
        canonical_path="/discover/agents",
        canonical_url="https://laborforge.io/discover/agents",
    )
    data = _inner(
        _build_jsonld(object(), subject_type="discover_page", subject_id=5, effective=eff, base_url="https://laborforge.io")
    )
    assert data["@type"] == "CollectionPage"
    ml = data["mainEntity"]
    assert ml["@type"] == "ItemList"
    assert ml["numberOfItems"] == 2
    first = ml["itemListElement"][0]
    assert first["position"] == 1
    assert first["url"] == "https://laborforge.io/discover/agent/a"
    assert first["name"] == "Alpha"
