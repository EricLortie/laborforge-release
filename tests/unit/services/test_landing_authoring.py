"""Unit tests for the landing-authoring validation contract.

These cover the paths that reject before any DB write (so they need no
database). The successful persist path goes through EcosystemService and is
exercised by the content MCP server integration / smoke.
"""

from modules.services.landing_authoring import author_ecosystem_landing

_VALID_CTA = {
    "type": "cta",
    "props": {"heading": "h", "body": "b", "cta": {"label": "x", "to": "/"}},
}


def test_sections_must_be_a_list():
    r = author_ecosystem_landing(None, ecosystem_id=1, sections="nope")  # type: ignore[arg-type]
    assert not r["success"] and any("list" in e for e in r["errors"])


def test_invalid_view_mode_rejected_before_write():
    r = author_ecosystem_landing(None, ecosystem_id=1, sections=[_VALID_CTA], view_mode="fancy")
    assert not r["success"] and any("view_mode" in e for e in r["errors"])


def test_unknown_section_type_rejected():
    r = author_ecosystem_landing(None, ecosystem_id=1, sections=[{"type": "nope", "props": {}}])
    assert not r["success"] and any("not a known section type" in e for e in r["errors"])


def test_missing_required_prop_rejected():
    r = author_ecosystem_landing(None, ecosystem_id=1, sections=[{"type": "hero", "props": {}}])
    assert not r["success"] and any("headline" in e for e in r["errors"])


def test_rich_section_is_authoring_gated():
    r = author_ecosystem_landing(
        None, ecosystem_id=1, sections=[{"type": "rich", "props": {"markdown": "# hi"}}]
    )
    assert not r["success"] and any("gated" in e for e in r["errors"])
