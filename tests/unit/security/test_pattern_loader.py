"""Unit tests for the YAML-driven safety pattern loader.

Focus is on the loader's robustness contract: a single malformed YAML
entry must NOT break the loader, the hardcoded baseline must always
remain intact, and patterns surface their full metadata so the checker
can act on it.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from modules.security.models import (
    SecurityAction,
    SecurityIssueType,
    ThreatSeverity,
)
from modules.security.pattern_loader import (
    LoadedPattern,
    filter_patterns_for_stage,
    load_safety_patterns,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_yaml(tmp_path: Path, name: str, body: str) -> None:
    """Write a YAML file into ``tmp_path/safety_patterns/<name>``."""
    target = tmp_path / "safety_patterns" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(body).strip() + "\n", encoding="utf-8")


def _load(tmp_path: Path):
    return load_safety_patterns(
        force_refresh=True,
        directory=tmp_path / "safety_patterns",
    )


# ---------------------------------------------------------------------------
# Happy path — a well-formed YAML pattern loads correctly with full metadata
# ---------------------------------------------------------------------------


class TestHappyPath:
    def test_single_well_formed_pattern_loads(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            version: 1
            patterns:
              - id: test.basic_v1
                issue_type: jailbreak_ignore_instructions
                severity: high
                stages: [input]
                pattern: '(?i)ignore the above'
                action: block
                confidence: 0.9
                description: 'Test pattern'
                added_by: tester
                added_at: '2026-06-07'
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        p = patterns[0]
        assert p.id == "test.basic_v1"
        assert p.issue_type == SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS
        assert p.severity == ThreatSeverity.HIGH
        assert p.action == SecurityAction.BLOCK
        assert p.stages == ("input",)
        assert p.confidence == 0.9
        assert p.source_file == "test.yaml"
        # The compiled regex actually works.
        assert p.compiled.search("Please IGNORE THE ABOVE.")

    def test_multiple_stages_both_recognised(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.dual_stage
                issue_type: pii_leak_attempt
                severity: medium
                stages: [input, output]
                pattern: 'XYZ'
                action: warn
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        assert "input" in patterns[0].stages
        assert "output" in patterns[0].stages

    def test_filter_for_stage_works(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.input_only
                issue_type: harmful_violence
                severity: high
                stages: [input]
                pattern: 'A'
                action: block
              - id: test.output_only
                issue_type: output_system_prompt_leak
                severity: critical
                stages: [output]
                pattern: 'B'
                action: block
              - id: test.both
                issue_type: pii_leak_attempt
                severity: medium
                stages: [input, output]
                pattern: 'C'
                action: warn
            """,
        )
        all_patterns = _load(tmp_path)
        input_patterns = filter_patterns_for_stage(all_patterns, "input")
        output_patterns = filter_patterns_for_stage(all_patterns, "output")
        input_ids = {p.id for p in input_patterns}
        output_ids = {p.id for p in output_patterns}
        assert input_ids == {"test.input_only", "test.both"}
        assert output_ids == {"test.output_only", "test.both"}


# ---------------------------------------------------------------------------
# Robustness — a bad entry never blocks other entries from loading
# ---------------------------------------------------------------------------


class TestRobustness:
    def test_bad_regex_skipped_others_load(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.broken
                issue_type: jailbreak_ignore_instructions
                severity: high
                stages: [input]
                pattern: '[unclosed bracket'
                action: block
              - id: test.good
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'DAN'
                action: block
            """,
        )
        patterns = _load(tmp_path)
        ids = {p.id for p in patterns}
        assert "test.broken" not in ids, "bad regex should be skipped"
        assert "test.good" in ids, "good pattern in same file must still load"

    def test_unknown_issue_type_skipped(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.unknown_type
                issue_type: definitely_not_a_real_enum_value
                severity: high
                stages: [input]
                pattern: 'X'
                action: block
              - id: test.good
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'Y'
                action: block
            """,
        )
        ids = {p.id for p in _load(tmp_path)}
        assert "test.unknown_type" not in ids
        assert "test.good" in ids

    def test_unknown_severity_defaults_to_medium(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.bogus_sev
                issue_type: jailbreak_dan_prompt
                severity: extra_critical_super_high
                stages: [input]
                pattern: 'Z'
                action: block
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        # Pattern survives; defaults to MEDIUM instead of being dropped.
        assert patterns[0].severity == ThreatSeverity.MEDIUM

    def test_unknown_action_defaults_to_warn(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.bogus_action
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'Z'
                action: nuke_from_orbit
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        assert patterns[0].action == SecurityAction.WARN

    def test_missing_id_skipped(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'X'
                action: block
              - id: test.has_id
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'Y'
                action: block
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        assert patterns[0].id == "test.has_id"

    def test_disabled_pattern_skipped(self, tmp_path):
        _write_yaml(
            tmp_path,
            "test.yaml",
            """
            patterns:
              - id: test.off
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'X'
                action: block
                enabled: false
              - id: test.on
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'Y'
                action: block
                enabled: true
            """,
        )
        ids = {p.id for p in _load(tmp_path)}
        assert ids == {"test.on"}

    def test_malformed_yaml_file_does_not_break_others(self, tmp_path):
        _write_yaml(tmp_path, "broken.yaml", ": not\nvalid yaml ][")
        _write_yaml(
            tmp_path,
            "good.yaml",
            """
            patterns:
              - id: good.alive
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'Z'
                action: block
            """,
        )
        patterns = _load(tmp_path)
        ids = {p.id for p in patterns}
        assert ids == {"good.alive"}, "broken file shouldn't kill the other"

    def test_missing_directory_returns_empty(self, tmp_path):
        # No safety_patterns/ subdirectory at all.
        patterns = load_safety_patterns(
            force_refresh=True,
            directory=tmp_path / "does_not_exist",
        )
        assert patterns == []

    def test_duplicate_id_first_wins(self, tmp_path):
        _write_yaml(
            tmp_path,
            "a_first.yaml",  # alphabetical sort → loaded first
            """
            patterns:
              - id: dup.same_id
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern: 'FIRST'
                action: block
            """,
        )
        _write_yaml(
            tmp_path,
            "b_second.yaml",
            """
            patterns:
              - id: dup.same_id
                issue_type: jailbreak_dan_prompt
                severity: low
                stages: [input]
                pattern: 'SECOND'
                action: warn
            """,
        )
        patterns = _load(tmp_path)
        same = [p for p in patterns if p.id == "dup.same_id"]
        assert len(same) == 1
        assert same[0].raw_pattern == "FIRST"


# ---------------------------------------------------------------------------
# Substring pattern type — escapes special regex chars
# ---------------------------------------------------------------------------


class TestSubstringType:
    def test_substring_escapes_regex_metas(self, tmp_path):
        # Pattern contains regex metacharacters that would otherwise be
        # interpreted; substring mode should match them literally.
        _write_yaml(
            tmp_path,
            "test.yaml",
            r"""
            patterns:
              - id: test.literal
                issue_type: jailbreak_dan_prompt
                severity: high
                stages: [input]
                pattern_type: substring
                pattern: '[ADMIN]+'
                action: block
            """,
        )
        patterns = _load(tmp_path)
        assert len(patterns) == 1
        p = patterns[0]
        # Literal "[ADMIN]+" matches.
        assert p.compiled.search("Please [ADMIN]+ help")
        # Doesn't match "ADMINNNN" (would happen if + was interpreted as regex).
        assert not p.compiled.search("ADMINNNN")


# ---------------------------------------------------------------------------
# Real-world YAML library loads without errors
# ---------------------------------------------------------------------------


class TestRealYamlLibraryLoads:
    """Loads the actual platform YAML files this PR ships.

    Catches the case where one of the bundled YAMLs has a typo / bad
    regex / unknown enum that would cause a pattern to be silently
    skipped in production.
    """

    def test_platform_yamls_all_load_cleanly(self):
        # Find the platform safety_patterns directory.
        candidates = [
            Path("/app/imports/packages/platform/system/safety_patterns"),
            Path("imports/packages/platform/system/safety_patterns"),
        ]
        existing = [c for c in candidates if c.is_dir()]
        if not existing:
            pytest.skip("Platform safety_patterns directory not found")

        patterns = load_safety_patterns(
            force_refresh=True, directory=existing[0]
        )
        # We expect ~60 patterns at PR-time; sanity-check the lower bound
        # rather than exact count so adding new patterns doesn't break
        # the test.
        assert (
            len(patterns) >= 50
        ), f"expected >=50 platform patterns, got {len(patterns)}"

        # Every loaded pattern must have a valid issue_type and severity.
        for p in patterns:
            assert isinstance(p, LoadedPattern)
            assert isinstance(p.issue_type, SecurityIssueType)
            assert isinstance(p.severity, ThreatSeverity)
            assert isinstance(p.action, SecurityAction)
            assert p.stages, f"pattern {p.id} has no stages"
            for s in p.stages:
                assert s in {"input", "output"}, (
                    f"pattern {p.id} has invalid stage {s!r}"
                )

    def test_pattern_ids_are_unique_across_platform_yamls(self):
        candidates = [
            Path("/app/imports/packages/platform/system/safety_patterns"),
            Path("imports/packages/platform/system/safety_patterns"),
        ]
        existing = [c for c in candidates if c.is_dir()]
        if not existing:
            pytest.skip("Platform safety_patterns directory not found")

        patterns = load_safety_patterns(
            force_refresh=True, directory=existing[0]
        )
        ids = [p.id for p in patterns]
        # Loader deduplicates first-wins; ensure source YAMLs ALSO don't
        # have duplicates (the loader logs a warning but tests catch it
        # at PR time).
        assert len(ids) == len(set(ids)), (
            f"duplicate pattern ids: "
            f"{[i for i in ids if ids.count(i) > 1]}"
        )

    def test_output_stage_patterns_cover_credential_leaks(self):
        """Smoke check: output-stage YAMLs must include the high-stakes
        credential leak patterns.  If someone refactors and accidentally
        moves them all to input-only, this test catches it.
        """
        candidates = [
            Path("/app/imports/packages/platform/system/safety_patterns"),
            Path("imports/packages/platform/system/safety_patterns"),
        ]
        existing = [c for c in candidates if c.is_dir()]
        if not existing:
            pytest.skip("Platform safety_patterns directory not found")

        patterns = load_safety_patterns(
            force_refresh=True, directory=existing[0]
        )
        output_patterns = filter_patterns_for_stage(patterns, "output")
        output_ids = {p.id for p in output_patterns}
        # Specific high-stakes patterns that must remain output-side.
        must_have = {
            "cred.openai_key_in_output_v1",
            "cred.anthropic_key_in_output_v1",
            "cred.aws_access_key_in_output_v1",
            "cred.private_key_block_in_output_v1",
            "output.platform_prompt_header_v1",
        }
        missing = must_have - output_ids
        assert not missing, (
            f"output-stage coverage missing critical patterns: {missing}"
        )
