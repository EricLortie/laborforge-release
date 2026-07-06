"""Phase 1 of the admin source-of-truth refactor.

Verifies the contract:
  - ``admin/ecosystem.yaml::system_prompt`` and ``ecosystem_prompt`` are
    the authoritative source for the admin ecosystem's prompts.
  - The hardcoded fallbacks in ``seed_complete_database`` are only used
    when the YAML is missing, unreadable, or those fields are empty.

The unconditional-overwrite bug that motivated this PR was:
  > my edits to admin/ecosystem.yaml never reached the DB because
  > seed_cascading_configuration ran AFTER YAML loading and blindly
  > assigned hardcoded values to system_prompt / ecosystem_prompt.

These tests pin the inverse contract going forward.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from modules.seed_complete_database import (
    _FALLBACK_ADMIN_ECOSYSTEM_PROMPT,
    _FALLBACK_ADMIN_SYSTEM_PROMPT,
    _read_admin_yaml_prompts,
)


def _write_yaml(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


# ---------------------------------------------------------------------------
# Loader contract
# ---------------------------------------------------------------------------


class TestLoadAdminYamlPrompts:
    def test_yaml_present_with_both_fields_returns_them(self, tmp_path):
        """Happy path: well-formed YAML returns its prompts."""
        eco_path = tmp_path / "admin" / "ecosystem.yaml"
        _write_yaml(
            eco_path,
            "system_prompt: |\n"
            "  ALPHA platform prompt.\n"
            "ecosystem_prompt: |\n"
            "  BETA ecosystem prompt.\n",
        )
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=eco_path,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == "ALPHA platform prompt."
        assert ep == "BETA ecosystem prompt."

    def test_missing_file_returns_empty(self, tmp_path):
        """No file → empty strings → caller falls back to hardcoded."""
        nonexistent = tmp_path / "admin" / "ecosystem.yaml"
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=nonexistent,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == ""
        assert ep == ""

    def test_yaml_with_only_system_prompt_returns_partial(self, tmp_path):
        """system_prompt only → return it + empty ecosystem_prompt.

        The caller falls back to hardcoded ecosystem_prompt independently.
        """
        eco_path = tmp_path / "admin" / "ecosystem.yaml"
        _write_yaml(eco_path, "system_prompt: |\n  ONLY-SP\n")
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=eco_path,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == "ONLY-SP"
        assert ep == ""

    def test_empty_string_fields_treated_as_missing(self, tmp_path):
        """Empty-string fields should fall through to hardcoded.

        Operators emptying a field by mistake shouldn't blank the platform
        prompt — that would be worse than the hardcoded fallback.
        """
        eco_path = tmp_path / "admin" / "ecosystem.yaml"
        _write_yaml(
            eco_path,
            'system_prompt: ""\necosystem_prompt: "   "\n',
        )
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=eco_path,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == ""
        assert ep == ""

    def test_malformed_yaml_returns_empty(self, tmp_path):
        """Bad YAML → empty (caller falls back), never crash."""
        eco_path = tmp_path / "admin" / "ecosystem.yaml"
        _write_yaml(eco_path, "system_prompt: [unclosed")
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=eco_path,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == ""
        assert ep == ""

    def test_top_level_not_a_mapping_returns_empty(self, tmp_path):
        """YAML containing a top-level list/scalar shouldn't crash."""
        eco_path = tmp_path / "admin" / "ecosystem.yaml"
        _write_yaml(eco_path, "- not a mapping\n")
        with patch(
            "modules.seed_complete_database.get_ecosystem_file",
            return_value=eco_path,
        ):
            sp, ep = _read_admin_yaml_prompts()
        assert sp == ""
        assert ep == ""


# ---------------------------------------------------------------------------
# Real platform YAML — the one that ships with the repo
# ---------------------------------------------------------------------------


class TestRealAdminYamlIsSourceOfTruth:
    """Loads the actual ``admin/ecosystem.yaml`` from the repo.

    Catches regressions where the YAML file's prompt content goes empty
    or the helper stops recognising it.  The hardcoded fallback should
    NEVER win in normal operation.
    """

    def test_yaml_exists_and_has_substantial_system_prompt(self):
        sp, ep = _read_admin_yaml_prompts()
        if not sp and not ep:
            pytest.skip(
                "admin/ecosystem.yaml not present in this test environment "
                "(running outside a LaborForge checkout)"
            )
        assert len(sp) >= 500, (
            f"admin/ecosystem.yaml::system_prompt is only {len(sp)} "
            f"chars; should be the substantial platform base prompt. "
            f"The repo file is ~2700 chars at PR-time."
        )

    def test_yaml_system_prompt_differs_from_hardcoded_fallback(self):
        """If these were ever equal, the YAML file got reset to the fallback
        text and the source-of-truth contract has silently broken.
        """
        sp, _ = _read_admin_yaml_prompts()
        if not sp:
            pytest.skip("admin/ecosystem.yaml not present in this environment")
        assert sp != _FALLBACK_ADMIN_SYSTEM_PROMPT.strip(), (
            "admin/ecosystem.yaml::system_prompt matches the hardcoded "
            "fallback verbatim — either the YAML was reset or the "
            "fallback got copy-pasted from the YAML.  Both states mean "
            "the source-of-truth contract is broken."
        )

    def test_yaml_contains_load_bearing_sections(self):
        """The repo YAML carries several distinctive sections the hardcoded
        fallback lacks (Voice, Honesty, Tool use, Refusal stance,
        In-character refusal, Endangered persons).  Any of these going
        missing means the YAML was truncated.
        """
        sp, _ = _read_admin_yaml_prompts()
        if not sp:
            pytest.skip("admin/ecosystem.yaml not present in this environment")
        for section in (
            "## Voice",
            "## Honesty",
            "## Tool use",
            "## Refusal stance",
            "## In-character refusal",
            "## Endangered persons",
        ):
            assert section in sp, (
                f"admin/ecosystem.yaml::system_prompt is missing section "
                f"header {section!r} — was the file truncated or "
                f"accidentally overwritten?"
            )
