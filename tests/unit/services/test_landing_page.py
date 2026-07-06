"""Unit tests for the landing-page composition resolver."""

from modules.services.landing_page import (
    DEFAULT_ACTIVE_LANDING_SLUG,
    DEFAULT_VIEW_MODE,
    extract_landing,
    known_section_types,
    resolve_active_landing_slug,
    resolve_view_mode,
)


class TestExtractLanding:
    def test_none_settings(self):
        assert extract_landing(None) is None

    def test_non_dict_settings(self):
        assert extract_landing("nope") is None  # type: ignore[arg-type]

    def test_missing_landing_key(self):
        assert extract_landing({"guidance": {"statement": "x"}}) is None

    def test_landing_not_a_dict(self):
        assert extract_landing({"landing": ["not", "a", "dict"]}) is None

    def test_landing_without_sections_list(self):
        assert extract_landing({"landing": {"version": 1}}) is None
        assert extract_landing({"landing": {"version": 1, "sections": {}}}) is None

    def test_valid_composition_returned_as_is(self):
        comp = {"version": 1, "sections": [{"type": "hero", "props": {}}]}
        assert extract_landing({"landing": comp}) == comp

    def test_empty_sections_is_valid_envelope(self):
        comp = {"version": 1, "sections": []}
        assert extract_landing({"landing": comp}) == comp


class TestResolveActiveLandingSlug:
    def test_default_when_none(self):
        assert resolve_active_landing_slug(None) == DEFAULT_ACTIVE_LANDING_SLUG == "brand"

    def test_default_when_missing(self):
        assert resolve_active_landing_slug({"other": 1}) == "brand"

    def test_default_when_blank_or_wrong_type(self):
        assert resolve_active_landing_slug({"active_landing_ecosystem": "  "}) == "brand"
        assert resolve_active_landing_slug({"active_landing_ecosystem": 5}) == "brand"

    def test_explicit_slug(self):
        assert resolve_active_landing_slug({"active_landing_ecosystem": "admin"}) == "admin"

    def test_custom_default(self):
        assert resolve_active_landing_slug(None, default="social") == "social"


class TestResolveViewMode:
    def test_default_standard(self):
        assert resolve_view_mode(None) == DEFAULT_VIEW_MODE == "standard"
        assert resolve_view_mode({}) == "standard"

    def test_explicit_landing(self):
        assert resolve_view_mode({"view_mode": "landing"}) == "landing"

    def test_explicit_standard(self):
        assert resolve_view_mode({"view_mode": "standard"}) == "standard"

    def test_invalid_falls_back(self):
        assert resolve_view_mode({"view_mode": "fancy"}) == "standard"
        assert resolve_view_mode({"view_mode": 3}) == "standard"


class TestKnownSectionTypes:
    def test_extracts_types_in_order(self):
        comp = {
            "version": 1,
            "sections": [
                {"type": "hero", "props": {}},
                {"type": "cta", "props": {}},
                {"no_type": True},
            ],
        }
        assert known_section_types(comp) == ["hero", "cta"]

    def test_empty_for_garbage(self):
        assert known_section_types(None) == []
        assert known_section_types({"sections": "x"}) == []
