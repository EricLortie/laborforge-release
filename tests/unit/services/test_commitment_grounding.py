"""Tests for the commitment grounded_in field + groundedness audit.

Gap D-1 of the conditions-pending follow-up. Pins the validation of
the ``grounded_in:`` field on commitment YAML + the strength
classifier the audit tool uses.

Coverage:
1. Grounded-in entry validation — required type, required ref except
   for needs_authorship, recognized types only.
2. Strength classifier — strong / weak / stub / missing buckets.
3. Seeder threads grounded_in through to the commitment row.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from modules.services.commitment_seeder_service import (
    STRONG_GROUNDING_TYPES,
    VALID_GROUNDING_TYPES,
    CommitmentSchemaError,
    _validate_entry,
    _validate_grounded_in,
    grounding_strength,
)


# ---------------------------------------------------------------------------
# _validate_grounded_in
# ---------------------------------------------------------------------------


class TestValidateGroundedIn:
    def test_none_returns_none(self):
        assert _validate_grounded_in(None) is None

    def test_empty_list_returns_empty_list(self):
        assert _validate_grounded_in([]) == []

    def test_non_list_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_grounded_in("not a list")

    def test_non_dict_entry_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_grounded_in(["just a string"])

    def test_invalid_type_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_grounded_in([
                {"type": "magical_thinking", "ref": "x"},
            ])

    def test_missing_ref_for_non_stub_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_grounded_in([{"type": "platform_doc"}])

    def test_missing_ref_for_needs_authorship_is_ok(self):
        out = _validate_grounded_in([{"type": "needs_authorship"}])
        assert out == [{"type": "needs_authorship"}]

    def test_all_valid_types_pass(self):
        entries = [
            {"type": t, "ref": "x"} if t != "needs_authorship" else {"type": t}
            for t in VALID_GROUNDING_TYPES
        ]
        out = _validate_grounded_in(entries)
        assert len(out) == len(VALID_GROUNDING_TYPES)

    def test_optional_fields_carried_through(self):
        out = _validate_grounded_in([
            {
                "type": "platform_doc",
                "ref": "a-helpful-economic-system.md",
                "excerpt": "Helpful Economic System will prioritize...",
                "note": "real on-platform content",
            },
        ])
        assert out[0]["excerpt"].startswith("Helpful Economic")
        assert out[0]["note"] == "real on-platform content"


# ---------------------------------------------------------------------------
# grounding_strength classifier
# ---------------------------------------------------------------------------


class TestGroundingStrength:
    def test_none_is_missing(self):
        assert grounding_strength(None) == "missing"

    def test_empty_list_is_missing(self):
        assert grounding_strength([]) == "missing"

    def test_platform_doc_is_strong(self):
        out = grounding_strength([{"type": "platform_doc", "ref": "x"}])
        assert out == "strong"

    def test_agent_authored_is_strong(self):
        out = grounding_strength([{"type": "agent_authored", "ref": "x"}])
        assert out == "strong"

    def test_human_authored_is_strong(self):
        out = grounding_strength([{"type": "human_authored", "ref": "x"}])
        assert out == "strong"

    def test_external_url_is_strong(self):
        out = grounding_strength([{"type": "external_url", "ref": "x"}])
        assert out == "strong"

    def test_only_ecosystem_yaml_is_weak(self):
        out = grounding_strength([
            {"type": "ecosystem_yaml_description", "ref": "x"},
        ])
        assert out == "weak"

    def test_only_needs_authorship_is_stub(self):
        out = grounding_strength([{"type": "needs_authorship"}])
        assert out == "stub"

    def test_mixed_strong_and_weak_is_strong(self):
        """A commitment with a platform_doc anchor + an
        ecosystem_yaml_description note is still strong — one
        strong anchor suffices."""
        out = grounding_strength([
            {"type": "platform_doc", "ref": "x"},
            {"type": "ecosystem_yaml_description", "ref": "y"},
        ])
        assert out == "strong"

    def test_stub_with_yaml_is_stub(self):
        """An explicit needs_authorship flag wins over the weak
        yaml-description signal."""
        out = grounding_strength([
            {"type": "needs_authorship"},
            {"type": "ecosystem_yaml_description", "ref": "y"},
        ])
        assert out == "stub"


# ---------------------------------------------------------------------------
# _validate_entry threads grounded_in through
# ---------------------------------------------------------------------------


class TestValidateEntryThreadsGroundedIn:
    def test_grounded_in_included_in_normalized_entry(self):
        entry = _validate_entry(
            {
                "commitment_type": "purpose_statement",
                "title": "T",
                "body": "B",
                "grounded_in": [
                    {"type": "platform_doc", "ref": "essay.md"},
                ],
            },
            scope="ecosystem",
            ecosystem_id=42,
        )
        assert entry["grounded_in"] == [
            {"type": "platform_doc", "ref": "essay.md"},
        ]

    def test_missing_grounded_in_is_none_in_normalized_entry(self):
        entry = _validate_entry(
            {"commitment_type": "x", "title": "T", "body": "B"},
            scope="ecosystem", ecosystem_id=42,
        )
        assert entry["grounded_in"] is None

    def test_invalid_grounded_in_skips_entry(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry(
                {
                    "commitment_type": "x", "title": "T", "body": "B",
                    "grounded_in": "not a list",
                },
                scope="ecosystem", ecosystem_id=42,
            )


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstantsSanity:
    def test_strong_types_subset_of_valid(self):
        assert set(STRONG_GROUNDING_TYPES) < set(VALID_GROUNDING_TYPES)

    def test_needs_authorship_not_strong(self):
        assert "needs_authorship" not in STRONG_GROUNDING_TYPES

    def test_ecosystem_yaml_description_not_strong(self):
        assert "ecosystem_yaml_description" not in STRONG_GROUNDING_TYPES
