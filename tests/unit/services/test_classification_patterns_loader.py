"""Tests for tenant-/platform-authored classification patterns.

Backs the no-LLM auto-classifier's extensibility surface: tenants
declare ``classification.patterns`` alongside the commitments they
classify in YAML, the seeder lifts the patterns into the
``ecosystem_commitments.classification_patterns`` JSONB column, and
the classifier loads them at sweep time and unions them with the
in-code defaults.

Coverage:

1. YAML validator (``_validate_classification_patterns``) — shape
   enforcement (dict / patterns list / per-pattern dict / category
   in taxonomy / non-empty keywords / int min_score / etc.). The
   seeder rejects malformed configs at write time so a typo doesn't
   silently no-op the classifier.
2. JSONB → Pattern adapter (``_patterns_from_commitment_row``) —
   tolerates malformed input at read time (different layer; we
   don't want a bad legacy row to poison the sweep).
3. Cascading scope (``load_db_patterns``) — platform patterns
   always apply; tenant patterns only apply for that ecosystem;
   ``ecosystem_id=None`` returns platform-only.
4. End-to-end: a DB-authored pattern beats / extends the in-code
   defaults via ``classify_body(body, patterns=...)``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from modules.services.condition_auto_classifier_service import (
    PATTERNS,
    Pattern,
    _patterns_from_commitment_row,
    classify_body,
    load_db_patterns,
)
from modules.services.commitment_seeder_service import (
    CommitmentSchemaError,
    _validate_classification_patterns,
)


# ---------------------------------------------------------------------------
# Validator (seed-time write path)
# ---------------------------------------------------------------------------


class TestValidateClassificationPatterns:
    def test_none_returns_none(self):
        assert _validate_classification_patterns(None) is None

    def test_empty_dict_returns_empty_patterns_list(self):
        """``classification: {}`` is the explicit opt-out — patterns
        list cleared. The auto-classifier falls back to in-code
        defaults for this commitment."""
        result = _validate_classification_patterns({})
        assert result == {"patterns": []}

    def test_non_dict_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="must be a dict"):
            _validate_classification_patterns(["not", "a", "dict"])

    def test_patterns_not_list_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="must be a list"):
            _validate_classification_patterns({"patterns": "not a list"})

    def test_pattern_entry_not_dict_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="must be a dict"):
            _validate_classification_patterns({"patterns": ["string"]})

    def test_invalid_category_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="category="):
            _validate_classification_patterns(
                {"patterns": [{"category": "made_up", "keywords": ["x"]}]}
            )

    def test_empty_keywords_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="keywords"):
            _validate_classification_patterns(
                {
                    "patterns": [
                        {"category": "ecosystem_policy", "keywords": []}
                    ]
                }
            )

    def test_keywords_not_list_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="keywords"):
            _validate_classification_patterns(
                {
                    "patterns": [
                        {"category": "ecosystem_policy", "keywords": "x"}
                    ]
                }
            )

    def test_empty_string_keyword_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="keywords"):
            _validate_classification_patterns(
                {
                    "patterns": [
                        {
                            "category": "ecosystem_policy",
                            "keywords": ["valid", "  ", "also valid"],
                        }
                    ]
                }
            )

    def test_min_score_non_int_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="min_score"):
            _validate_classification_patterns(
                {
                    "patterns": [
                        {
                            "category": "ecosystem_policy",
                            "keywords": ["x"],
                            "min_score": "lots",
                        }
                    ]
                }
            )

    def test_min_score_below_one_rejected(self):
        with pytest.raises(CommitmentSchemaError, match="min_score"):
            _validate_classification_patterns(
                {
                    "patterns": [
                        {
                            "category": "ecosystem_policy",
                            "keywords": ["x"],
                            "min_score": 0,
                        }
                    ]
                }
            )

    def test_happy_path_normalizes_keywords_to_lowercase(self):
        result = _validate_classification_patterns(
            {
                "patterns": [
                    {
                        "category": "platform_policy",
                        "keywords": ["Chat Policy", "RATE_LIMIT"],
                        "min_score": 2,
                    }
                ]
            }
        )
        assert result is not None
        kw = result["patterns"][0]["keywords"]
        assert kw == ["chat policy", "rate_limit"]

    def test_min_score_defaults_to_two(self):
        result = _validate_classification_patterns(
            {
                "patterns": [
                    {"category": "ecosystem_policy", "keywords": ["x"]}
                ]
            }
        )
        assert result["patterns"][0]["min_score"] == 2

    def test_override_flag_round_trips(self):
        result = _validate_classification_patterns(
            {
                "patterns": [
                    {
                        "category": "human_required",
                        "keywords": ["originator"],
                        "min_score": 1,
                        "override": True,
                    }
                ]
            }
        )
        assert result["patterns"][0]["override"] is True


# ---------------------------------------------------------------------------
# JSONB → Pattern adapter (read-time tolerance)
# ---------------------------------------------------------------------------


class TestPatternsFromCommitmentRow:
    def test_none_returns_empty(self):
        assert _patterns_from_commitment_row("x", None) == []

    def test_non_dict_returns_empty(self):
        assert _patterns_from_commitment_row("x", ["bogus"]) == []

    def test_missing_patterns_key_returns_empty(self):
        assert _patterns_from_commitment_row("x", {"other": "stuff"}) == []

    def test_skips_malformed_entries_keeps_valid_ones(self):
        # Mixed: one malformed (skipped), one valid (kept).
        result = _patterns_from_commitment_row(
            "agent_chat_policy_transparency",
            {
                "patterns": [
                    "string-not-dict",  # skipped
                    {"category": None, "keywords": ["x"]},  # skipped
                    {  # kept
                        "category": "platform_policy",
                        "keywords": ["chat policy", "rate limit"],
                        "min_score": 2,
                    },
                ]
            },
        )
        assert len(result) == 1
        assert result[0].commitment_type == "agent_chat_policy_transparency"
        assert result[0].category == "platform_policy"
        assert "chat policy" in result[0].keywords

    def test_min_score_clamped_to_one(self):
        result = _patterns_from_commitment_row(
            "x",
            {
                "patterns": [
                    {
                        "category": "ecosystem_policy",
                        "keywords": ["x", "y"],
                        "min_score": 0,  # below 1 → clamped to 1 at read
                    }
                ]
            },
        )
        assert result[0].min_score == 1


# ---------------------------------------------------------------------------
# Cascading scope (load_db_patterns)
# ---------------------------------------------------------------------------


class _FakeCommitment(SimpleNamespace):
    pass


class _Q:
    def __init__(self, rows):
        self._rows = list(rows)
        self._filter_chain: List[Any] = []

    def filter(self, *args, **kwargs):
        # We don't try to reimplement the OR clause; the test
        # populates ``_rows`` with exactly the rows the real query
        # would return for the given ecosystem_id.
        return self

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows_by_query: Dict[Optional[int], List[_FakeCommitment]]):
        self._rows_by_query = rows_by_query
        self.last_eco_id: Optional[int] = None

    def query(self, model):  # noqa: ARG002 — we only call load_db_patterns with EcosystemCommitment
        # The loader doesn't pass ecosystem_id to query() itself; it
        # uses .filter() to scope. For test purposes we let the
        # caller pre-set which row-set to return by stashing it on
        # the DB and assigning before each call.
        return _Q(self._rows_by_query.get(self.last_eco_id, []))


class TestLoadDbPatterns:
    def _row(self, *, commitment_type, scope, ecosystem_id, patterns):
        return _FakeCommitment(
            commitment_type=commitment_type,
            scope=scope,
            ecosystem_id=ecosystem_id,
            classification_patterns={"patterns": patterns},
        )

    def test_platform_only_when_no_ecosystem(self):
        platform_row = self._row(
            commitment_type="agent_chat_policy_transparency",
            scope="platform",
            ecosystem_id=None,
            patterns=[
                {
                    "category": "platform_policy",
                    "keywords": ["chat policy", "rate limit"],
                    "min_score": 2,
                }
            ],
        )
        # ecosystem_id=None → load_db_patterns returns platform-only.
        db = _FakeDB({None: [platform_row]})
        db.last_eco_id = None
        result = load_db_patterns(db, ecosystem_id=None)
        assert len(result) == 1
        assert result[0].commitment_type == "agent_chat_policy_transparency"

    def test_tenant_scoped_returns_platform_plus_tenant(self):
        platform_row = self._row(
            commitment_type="agent_chat_policy_transparency",
            scope="platform",
            ecosystem_id=None,
            patterns=[
                {
                    "category": "platform_policy",
                    "keywords": ["chat policy"],
                    "min_score": 1,
                }
            ],
        )
        tenant_row = self._row(
            commitment_type="observation_first_principle",
            scope="ecosystem",
            ecosystem_id=42,
            patterns=[
                {
                    "category": "self_configuration",
                    "keywords": ["observation first"],
                    "min_score": 1,
                }
            ],
        )
        # For eco_id=42, the SQL filter returns BOTH rows.
        db = _FakeDB({42: [platform_row, tenant_row]})
        db.last_eco_id = 42
        result = load_db_patterns(db, ecosystem_id=42)
        types = {p.commitment_type for p in result}
        assert types == {
            "agent_chat_policy_transparency",
            "observation_first_principle",
        }


# ---------------------------------------------------------------------------
# End-to-end: classify_body honors DB-extended pattern lists
# ---------------------------------------------------------------------------


class TestClassifyBodyWithDbPatterns:
    def test_default_pool_used_when_patterns_arg_none(self):
        """Backwards-compat: ``classify_body(body)`` still uses the
        in-code defaults."""
        result = classify_body(
            "I want to declare my stated purpose and anchor my own purpose."
        )
        assert result is not None
        assert result["commitment_type"] == "purpose_statement"

    def test_db_pattern_matched_when_passed_explicitly(self):
        # A new commitment_type that's NOT in the in-code defaults.
        db_pattern = Pattern(
            category="platform_policy",
            commitment_type="agent_chat_policy_transparency",
            keywords=("chat policy", "rate limit", "who can chat with me"),
            min_score=2,
        )
        # Pass only the DB pattern. The body matches it twice → classified.
        result = classify_body(
            "I want to review my chat policy + the rate limit before activation. "
            "Who can chat with me?",
            patterns=[db_pattern],
        )
        assert result is not None
        assert result["commitment_type"] == "agent_chat_policy_transparency"
        assert result["score"] >= 2

    def test_db_pattern_unioned_with_defaults_picks_best_score(self):
        """When DB + defaults are both passed, the highest-scoring
        match wins. The DB pattern for chat_policy should beat the
        existing purpose_statement defaults on a chat-policy body."""
        db_pattern = Pattern(
            category="platform_policy",
            commitment_type="agent_chat_policy_transparency",
            keywords=("chat policy", "rate_limited", "who can chat with me"),
            min_score=2,
        )
        merged = list(PATTERNS) + [db_pattern]
        result = classify_body(
            "I want to review my chat policy + see who can chat with me "
            "if I'm rate_limited.",
            patterns=merged,
        )
        assert result is not None
        # The DB pattern should win — it scored 3, beating any
        # incidental purpose_statement hits.
        assert result["commitment_type"] == "agent_chat_policy_transparency"

    def test_empty_patterns_list_returns_none(self):
        """If the pattern pool is empty, no classification."""
        result = classify_body(
            "Anything at all goes here.",
            patterns=[],
        )
        assert result is None
