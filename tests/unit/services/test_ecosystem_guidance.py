"""
Ecosystem guidance statement: visibility gating + the seeded admin value.

The admin ecosystem's guidance is the platform-level art-project framing
(the data-driven home for the hardcoded public-alpha banner). The seed test
pins both the visibility and the mandated phrase so neither silently drifts.
"""

from pathlib import Path

import yaml

from modules.services.ecosystem_guidance import (
    extract_guidance,
    resolve_guidance_for_viewer,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
ADMIN_ECOSYSTEM_YAML = (
    REPO_ROOT / "imports/packages/platform/ecosystems/admin/ecosystem.yaml"
)


def _settings(visibility: str = "public", statement: str = "hi"):
    return {"guidance": {"visibility": visibility, "statement": statement}}


class TestResolveGuidanceForViewer:
    def test_public_visible_to_anonymous(self):
        s = _settings("public", "public note")
        assert (
            resolve_guidance_for_viewer(s, is_authenticated=False, is_member=False)
            == "public note"
        )

    def test_authenticated_hidden_from_anonymous_shown_when_signed_in(self):
        s = _settings("authenticated", "members welcome")
        assert resolve_guidance_for_viewer(s, is_authenticated=False, is_member=False) is None
        assert (
            resolve_guidance_for_viewer(s, is_authenticated=True, is_member=False)
            == "members welcome"
        )

    def test_internal_only_for_members(self):
        s = _settings("internal", "ops only")
        # signed-in non-member must NOT see an internal note
        assert resolve_guidance_for_viewer(s, is_authenticated=True, is_member=False) is None
        assert (
            resolve_guidance_for_viewer(s, is_authenticated=True, is_member=True)
            == "ops only"
        )

    def test_unknown_visibility_fails_closed_to_internal(self):
        s = _settings("everyone", "oops")
        assert resolve_guidance_for_viewer(s, is_authenticated=True, is_member=False) is None
        assert (
            resolve_guidance_for_viewer(s, is_authenticated=True, is_member=True) == "oops"
        )

    def test_missing_or_blank_returns_none(self):
        assert resolve_guidance_for_viewer(None, is_authenticated=True, is_member=True) is None
        assert resolve_guidance_for_viewer({}, is_authenticated=True, is_member=True) is None
        assert (
            resolve_guidance_for_viewer(
                {"guidance": {"visibility": "public", "statement": "   "}},
                is_authenticated=False,
                is_member=False,
            )
            is None
        )
        assert (
            resolve_guidance_for_viewer(
                {"guidance": "not-a-dict"}, is_authenticated=True, is_member=True
            )
            is None
        )


class TestExtractGuidance:
    def test_strips_statement_and_defaults_unknown_visibility(self):
        g = extract_guidance({"guidance": {"visibility": "weird", "statement": "  spaced  "}})
        assert g == {"statement": "spaced", "visibility": "internal"}


class TestAdminSeedValue:
    def test_admin_ecosystem_seeds_public_art_project_guidance(self):
        data = yaml.safe_load(ADMIN_ECOSYSTEM_YAML.read_text(encoding="utf-8"))
        guidance = data["settings"]["guidance"]

        assert guidance["visibility"] == "public"
        statement = guidance["statement"]
        # The mandated phrase + the art-project framing.
        assert "megacorp performance on a mom's-basement budget" in statement
        assert "art project" in statement.lower()

        # And the real resolver shows it to an anonymous visitor.
        assert (
            resolve_guidance_for_viewer(
                data["settings"], is_authenticated=False, is_member=False
            )
            is not None
        )
