"""
Regression coverage for the membership_roles.yaml loader.

Pins two properties established by the YAML extraction (commit 7b053510):

1. Shape parity with ``SYSTEM_ROLES`` — when the YAML and the hardcoded
   constant diverge, these tests fail so whoever edited one is nudged to
   update the other.
2. Graceful fallback — when the loader can't produce role data (missing
   file, malformed YAML, non-dict top-level) it returns ``None`` so the
   seeder's fallback path kicks in instead of raising.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from modules.membership_roles_config import (
    MEMBERSHIP_ROLES_YAML_CANDIDATES,
    get_membership_roles_yaml_path,
    load_membership_roles_config,
    load_system_membership_roles,
)
from modules.seed_membership_roles import SYSTEM_ROLES


_PARITY_FIELDS = (
    "display_name",
    "description",
    "access_tier",
    "badge_color",
    "badge_icon",
    "sort_order",
)


class TestYamlLoaderParity:
    """The YAML must match SYSTEM_ROLES field-for-field on every baseline role."""

    def test_yaml_is_available(self):
        assert get_membership_roles_yaml_path() is not None, (
            "Expected imports/packages/platform/system/membership_roles.yaml to "
            "exist. The seeder falls back to SYSTEM_ROLES when it's missing, but "
            "the fallback is a safety net, not an intended steady state."
        )

    def test_yaml_same_slug_set_as_constant(self):
        yaml_roles = load_system_membership_roles()
        assert yaml_roles is not None

        yaml_slugs = {r["slug"] for r in yaml_roles}
        const_slugs = {r["slug"] for r in SYSTEM_ROLES}

        assert yaml_slugs == const_slugs, (
            f"YAML slugs diverge from SYSTEM_ROLES. "
            f"Only in YAML: {yaml_slugs - const_slugs}; "
            f"only in constant: {const_slugs - yaml_slugs}. "
            f"Update whichever source is behind."
        )

    def test_yaml_and_constant_are_byte_equal_per_slug(self):
        """Every matching slug must have identical values across all PARITY_FIELDS."""
        yaml_roles = load_system_membership_roles()
        assert yaml_roles is not None

        yaml_by_slug = {r["slug"]: r for r in yaml_roles}
        const_by_slug = {r["slug"]: r for r in SYSTEM_ROLES}

        mismatches = []
        for slug in yaml_by_slug:
            for field in _PARITY_FIELDS:
                y = yaml_by_slug[slug].get(field)
                c = const_by_slug[slug].get(field)
                if y != c:
                    mismatches.append(f"{slug}.{field}: yaml={y!r} const={c!r}")
            # role_config is optional; default to empty dict on either side
            y_cfg = yaml_by_slug[slug].get("role_config") or {}
            c_cfg = const_by_slug[slug].get("role_config") or {}
            if y_cfg != c_cfg:
                mismatches.append(f"{slug}.role_config: yaml={y_cfg} const={c_cfg}")

        assert not mismatches, "YAML / SYSTEM_ROLES drift:\n  " + "\n  ".join(mismatches)


class TestYamlLoaderFallback:
    """Loader returns None (not raise) when inputs are unusable."""

    def test_missing_file_returns_none(self):
        # Point the loader at candidates that definitely don't exist so we
        # can assert the None branch without moving the real file.
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (
                Path("/nonexistent/a.yaml"),
                Path("/nonexistent/b.yaml"),
            ),
        ):
            assert get_membership_roles_yaml_path() is None
            assert load_membership_roles_config() is None
            assert load_system_membership_roles() is None

    def test_malformed_yaml_returns_none(self, tmp_path):
        bad = tmp_path / "membership_roles.yaml"
        bad.write_text("roles:\n  - slug: owner\n    : invalid : colon\n")
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (bad,),
        ):
            assert load_membership_roles_config() is None
            assert load_system_membership_roles() is None

    def test_empty_roles_list_returns_none(self, tmp_path):
        empty = tmp_path / "membership_roles.yaml"
        empty.write_text("roles: []\n")
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (empty,),
        ):
            # Config loads (dict with 'roles' key) but the normalized list is None
            # so the seeder falls back to SYSTEM_ROLES.
            assert load_membership_roles_config() == {"roles": []}
            assert load_system_membership_roles() is None

    def test_non_dict_top_level_returns_none(self, tmp_path):
        bad = tmp_path / "membership_roles.yaml"
        bad.write_text("- just a list\n- no top level mapping\n")
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (bad,),
        ):
            assert load_membership_roles_config() is None

    def test_entries_missing_required_fields_dropped(self, tmp_path):
        partial = tmp_path / "membership_roles.yaml"
        partial.write_text(
            "roles:\n"
            "  - slug: good\n"
            "    display_name: Good Role\n"
            "  - display_name: no slug\n"     # skipped
            "  - slug: no_display\n"           # skipped
        )
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (partial,),
        ):
            roles = load_system_membership_roles()
            assert roles is not None
            assert [r["slug"] for r in roles] == ["good"]

    def test_candidate_order_honored(self, tmp_path):
        first = tmp_path / "first.yaml"
        first.write_text("roles:\n  - slug: first\n    display_name: First\n")
        second = tmp_path / "second.yaml"
        second.write_text("roles:\n  - slug: second\n    display_name: Second\n")
        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (first, second),
        ):
            roles = load_system_membership_roles()
            assert roles is not None and roles[0]["slug"] == "first"

        with patch(
            "modules.membership_roles_config.MEMBERSHIP_ROLES_YAML_CANDIDATES",
            (
                Path("/nonexistent.yaml"),
                second,
            ),
        ):
            roles = load_system_membership_roles()
            assert roles is not None and roles[0]["slug"] == "second"


class TestCanonicalCandidates:
    def test_primary_candidate_is_platform_system_path(self):
        assert MEMBERSHIP_ROLES_YAML_CANDIDATES[0] == Path(
            "imports/packages/platform/system/membership_roles.yaml"
        )
