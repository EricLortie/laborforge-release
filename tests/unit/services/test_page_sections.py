"""Unit tests for the backend page-section catalog (shape mirror)."""

import os

import yaml

from modules.services.page_sections import (
    SECTION_TYPES,
    catalog_summary,
    validate_composition,
)
from modules.services.landing_page import extract_landing

# Mirror invariant: these are the section types the frontend registry renders
# (frontend/src/lib/pages/sectionRegistry.tsx). Keep in lockstep.
EXPECTED_TYPES = {
    "hero",
    "ecosystems",
    "agents-content",
    "use-cases",
    "statement",
    "architecture",
    "jobs-skills",
    "alignment",
    "cta",
    "rich",
}

_BRAND_YAML = os.path.join(
    "imports", "packages", "platform", "ecosystems", "brand", "ecosystem.yaml"
)


class TestCatalog:
    def test_section_types_match_frontend(self):
        assert SECTION_TYPES == EXPECTED_TYPES

    def test_catalog_summary_lists_every_type(self):
        summary = catalog_summary()
        for t in EXPECTED_TYPES:
            assert f"[{t}]" in summary

    def test_catalog_summary_marks_rich_gated_when_authoring(self):
        assert "gated" in catalog_summary(authoring=True).lower()


class TestValidateComposition:
    def test_valid_minimal(self):
        comp = {"version": 1, "sections": [{"type": "cta", "props": {"heading": "h", "body": "b", "cta": {"label": "x", "to": "/"}}}]}
        assert validate_composition(comp).ok

    def test_not_a_dict(self):
        assert not validate_composition("nope").ok

    def test_bad_version(self):
        r = validate_composition({"version": 2, "sections": []})
        assert not r.ok and any("version" in e for e in r.errors)

    def test_sections_not_list(self):
        assert not validate_composition({"version": 1, "sections": {}}).ok

    def test_unknown_type(self):
        r = validate_composition({"version": 1, "sections": [{"type": "nope", "props": {}}]})
        assert not r.ok and any("not a known section type" in e for e in r.errors)

    def test_missing_required_prop(self):
        # hero requires headline + subheadline + primaryCta
        r = validate_composition({"version": 1, "sections": [{"type": "hero", "props": {"badge": "x"}}]})
        assert not r.ok and any("headline" in e for e in r.errors)

    def test_authoring_rejects_rich(self):
        comp = {"version": 1, "sections": [{"type": "rich", "props": {"markdown": "# hi"}}]}
        assert validate_composition(comp).ok  # trusted seed path
        r = validate_composition(comp, authoring=True)
        assert not r.ok and any("gated" in e for e in r.errors)


class TestSeededBrandComposition:
    def test_brand_landing_passes_validation(self):
        if not os.path.exists(_BRAND_YAML):
            return  # seed not present in this checkout layout
        settings = yaml.safe_load(open(_BRAND_YAML)).get("settings", {})
        comp = extract_landing(settings)
        assert comp is not None
        result = validate_composition(comp)
        assert result.ok, result.errors
