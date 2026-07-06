"""Unit tests for the platform self-description resolver + llms.txt projector.

Covers the core of the surfacing mechanism: the resolver assembles a scope-aware
Profile, and the projector renders an instance-correct llms.txt — fixing the bug
that the old static file hardcoded every URL to laborforge.io.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.database import SessionLocal
from modules.services.self_description import (
    Profile,
    SelfDescriptionNotFound,
    _DEFAULT_THESIS,
    _ecosystem_sections,
    _ecosystem_thesis_and_summary,
    _platform_thesis,
    build_self_description,
    render_llms_txt,
    render_self_description_json,
)


@pytest.fixture
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


def test_platform_profile_shape(db):
    p = build_self_description(db, "platform", base_url="https://example.test")
    assert isinstance(p, Profile)
    assert p.scope == "platform"
    assert p.base_url == "https://example.test"
    assert p.name == "LaborForge"
    assert p.thesis and isinstance(p.thesis, str)
    assert p.sections and p.notes


def test_base_url_trailing_slash_normalized(db):
    p = build_self_description(db, "platform", base_url="https://example.test/")
    assert p.base_url == "https://example.test"


def test_render_is_spec_shaped(db):
    body = render_llms_txt(build_self_description(db, "platform", base_url="https://example.test"))
    assert body.startswith("# LaborForge\n")
    assert "\n> " in body  # blockquote thesis (llms.txt convention)
    assert "## Public JSON API" in body
    assert "## Agent-to-agent interop" in body  # richer than the old static file
    assert "## Notes" in body
    assert body.endswith("\n")


def test_links_use_base_url_and_never_leak_a_hardcoded_host(db):
    base = "https://fed.example.test"
    body = render_llms_txt(build_self_description(db, "platform", base_url=base))
    assert "laborforge.io" not in body  # the bug this fixes
    assert f"{base}/api/public/agents" in body
    assert f"{base}/api/public/status" in body
    assert f"{base}/.well-known/ai-plugin.json" in body
    assert f"{base}/a2a/v1/skills" in body
    assert f"{base}/sitemap.xml" in body


def test_instance_correctness_two_hosts_diverge(db):
    a = render_llms_txt(build_self_description(db, "platform", base_url="https://a.test"))
    b = render_llms_txt(build_self_description(db, "platform", base_url="https://b.test"))
    assert a != b
    assert "https://a.test/discover" in a and "https://a.test" not in b
    assert "https://b.test/discover" in b


def test_real_platform_thesis_nonempty(db):
    # Exercises the real DB path (admin-ecosystem public guidance, else default).
    t = _platform_thesis(db)
    assert isinstance(t, str) and len(t) > 10


def test_thesis_default_fallback(db, monkeypatch):
    import modules.services.self_description as sd

    monkeypatch.setattr(sd, "_platform_thesis", lambda _db: _DEFAULT_THESIS)
    p = build_self_description(db, "platform", base_url="https://x.test")
    assert p.thesis == _DEFAULT_THESIS
    assert f"> {_DEFAULT_THESIS}" in render_llms_txt(p)


def test_thesis_override_from_guidance(db, monkeypatch):
    import modules.services.self_description as sd

    monkeypatch.setattr(sd, "_platform_thesis", lambda _db: "Custom platform positioning.")
    body = render_llms_txt(build_self_description(db, "platform", base_url="https://x.test"))
    assert "> Custom platform positioning." in body


def test_unsupported_scope_raises(db):
    with pytest.raises(ValueError):
        build_self_description(db, "entity:agent:1", base_url="https://x.test")


# --- ecosystem scope (slice 2) ---------------------------------------------


def test_ecosystem_unknown_slug_fails_closed(db):
    with pytest.raises(SelfDescriptionNotFound):
        build_self_description(db, "ecosystem:no-such-eco-xyz123", base_url="https://x.test")


def test_ecosystem_thesis_uses_public_guidance():
    eco = SimpleNamespace(
        name="Demo",
        description="A demo ecosystem.",
        settings={"guidance": {"statement": "We study AI safety in public.", "visibility": "public"}},
    )
    thesis, summary = _ecosystem_thesis_and_summary(eco)
    assert thesis == "We study AI safety in public."
    assert summary == "A demo ecosystem."


def test_ecosystem_thesis_hides_internal_guidance():
    eco = SimpleNamespace(
        name="Demo",
        description="A demo ecosystem.",
        settings={"guidance": {"statement": "SECRET ROADMAP", "visibility": "internal"}},
    )
    thesis, _ = _ecosystem_thesis_and_summary(eco)
    assert "SECRET ROADMAP" not in thesis  # anonymous surface must not leak internal guidance
    assert thesis == "A demo ecosystem."


def test_ecosystem_thesis_generic_fallback():
    eco = SimpleNamespace(name="Demo", description=None, settings=None)
    thesis, summary = _ecosystem_thesis_and_summary(eco)
    assert "Demo" in thesis and "LaborForge" in thesis
    assert "Demo" in summary


def test_ecosystem_sections_are_slug_scoped():
    flat = " ".join(link[1] for s in _ecosystem_sections("Demo", "demo-eco") for link in s.links)
    assert "/api/public/ecosystems/demo-eco/content" in flat
    assert "/api/public/ecosystems/demo-eco/jobs" in flat
    assert "/discover/ecosystem/demo-eco" in flat
    assert "/llms.txt" in flat  # points back to the platform front door


def test_ecosystem_render_is_instance_correct():
    p = Profile(
        scope="ecosystem:demo",
        base_url="https://fed.test",
        name="Demo",
        thesis="t",
        summary="s",
        sections=_ecosystem_sections("Demo", "demo"),
        notes=["Part of LaborForge: https://fed.test/llms.txt"],
    )
    body = render_llms_txt(p)
    assert body.startswith("# Demo\n")
    assert "https://fed.test/api/public/ecosystems/demo/content" in body
    assert "https://fed.test/discover/ecosystem/demo" in body
    assert "laborforge.io" not in body


# --- JSON projector (slice 3): same Profile, structured surface ------------


def test_json_projection_platform_shape(db):
    j = render_self_description_json(build_self_description(db, "platform", base_url="https://x.test"))
    assert j["scope"] == "platform"
    assert j["name"] == "LaborForge"
    assert j["base_url"] == "https://x.test"
    assert j["thesis"] and j["summary"]
    assert isinstance(j["sections"], list) and j["sections"]
    assert j["llms_txt"] == "https://x.test/llms.txt"


def test_json_projection_links_absolute_base_url(db):
    j = render_self_description_json(build_self_description(db, "platform", base_url="https://fed.test"))
    urls = [link["url"] for s in j["sections"] for link in s["links"]]
    assert "https://fed.test/api/public/agents" in urls
    assert "https://fed.test/.well-known/ai-plugin.json" in urls
    assert all(u.startswith("http") for u in urls)
    assert "laborforge.io" not in str(j)


def test_json_projection_ecosystem_scope():
    p = Profile(
        scope="ecosystem:demo",
        base_url="https://x.test",
        name="Demo",
        thesis="t",
        summary="s",
        sections=_ecosystem_sections("Demo", "demo"),
        notes=[],
    )
    j = render_self_description_json(p)
    assert j["scope"] == "ecosystem:demo"
    assert j["llms_txt"] == "https://x.test/api/public/ecosystems/demo/llms.txt"
    urls = [link["url"] for s in j["sections"] for link in s["links"]]
    assert "https://x.test/api/public/ecosystems/demo/content" in urls
