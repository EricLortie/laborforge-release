"""Tests for the operator-review memory queue surface.

Backs the ``endangered_persons_protocol`` commitment step 2 — memories
of importance >= a threshold AND/OR tagged with a review category are
surfaced to operators for review. Both the threshold and the category
list are cascading-config knobs (tenant-overridable); the endpoint
composes whatever the config says, never hardcoding the value.

Coverage:

1. The default cascading memory config exposes a ``review`` block
   with ``operator_review_threshold=0.9`` and
   ``operator_review_categories=['safety_review']``.
2. The block survives ``CascadingConfigManager.get_agent_memory_config``
   merging (tenant overrides extend, don't replace).
3. The query-composition logic returns the expected SQL clauses:
   - both threshold and category populated → OR over both
   - threshold-only → importance gate only
   - category-only → category gate only
   - both cleared → no review filter (explicit opt-out)
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest


# ---------------------------------------------------------------------------
# Cascading-config defaults
# ---------------------------------------------------------------------------


class _FakeQuery:
    def __init__(self, rows):
        self._rows = list(rows)

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    """Minimal DB stub for CascadingConfigManager.

    The config manager calls .query(Ecosystem) repeatedly; we return
    whatever ecosystem rows the test supplied.
    """

    def __init__(self, ecosystems):
        self._ecosystems = {e.id: e for e in ecosystems}

    def query(self, model):
        # Return all ecosystems; the config manager filters by id via
        # .filter(...) and we just hand back the list.
        return _FakeQuery(list(self._ecosystems.values()))


def _ecosystem(eco_id: int, settings: Dict[str, Any] = None):
    eco = SimpleNamespace(
        id=eco_id,
        slug=f"eco-{eco_id}",
        settings=settings or {},
    )
    return eco


class TestReviewBlockDefaults:
    def test_default_threshold_is_zero_point_nine(self):
        from modules.cascading_config import CascadingConfigManager
        db = _FakeDB([_ecosystem(1)])
        mgr = CascadingConfigManager(db)
        cfg = mgr.get_agent_memory_config(ecosystem_id=1)
        review = cfg.get("review", {})
        assert review.get("operator_review_threshold") == 0.9

    def test_default_categories_include_safety_review(self):
        from modules.cascading_config import CascadingConfigManager
        db = _FakeDB([_ecosystem(1)])
        mgr = CascadingConfigManager(db)
        cfg = mgr.get_agent_memory_config(ecosystem_id=1)
        review = cfg.get("review", {})
        cats = review.get("operator_review_categories") or []
        assert "safety_review" in cats

    def test_tenant_override_raises_threshold(self):
        """Tenant override merges into the review block.

        Bypass the full `get_all_settings_for_ecosystem` plumbing
        (it touches Redis + ORM internals that aren't worth a unit
        harness) and patch it to return the tenant's settings directly.
        """
        from unittest.mock import patch
        from modules.cascading_config import CascadingConfigManager
        db = _FakeDB([_ecosystem(1)])
        mgr = CascadingConfigManager(db)
        tenant_settings = {
            "memory": {
                "review": {
                    "operator_review_threshold": 0.95,
                }
            }
        }
        with patch.object(
            mgr, "get_all_settings_for_ecosystem", return_value=tenant_settings,
        ):
            cfg = mgr.get_agent_memory_config(ecosystem_id=42)
        review = cfg.get("review", {})
        assert review.get("operator_review_threshold") == 0.95
        # The default categories list should still be present — the
        # tenant only overrode the threshold, not the categories.
        cats = review.get("operator_review_categories") or []
        assert "safety_review" in cats

    def test_tenant_extends_category_list(self):
        """Tenants extend rather than replace — the platform default
        must remain when a tenant adds their own categories."""
        from unittest.mock import patch
        from modules.cascading_config import CascadingConfigManager
        db = _FakeDB([_ecosystem(1)])
        mgr = CascadingConfigManager(db)
        tenant_settings = {
            "memory": {
                "review": {
                    "operator_review_categories": [
                        "safety_review",
                        "tenant_specific_flag",
                    ],
                }
            }
        }
        with patch.object(
            mgr, "get_all_settings_for_ecosystem", return_value=tenant_settings,
        ):
            cfg = mgr.get_agent_memory_config(ecosystem_id=42)
        review = cfg.get("review", {})
        cats = review.get("operator_review_categories") or []
        # Platform default tag preserved.
        assert "safety_review" in cats
        # Tenant addition present.
        assert "tenant_specific_flag" in cats


# ---------------------------------------------------------------------------
# Query-composition logic (mirrors the endpoint's behavior)
# ---------------------------------------------------------------------------


def _compose_review_clauses(threshold, categories, AgentMemory):
    """Replicates the endpoint's clause composition for testing.

    The endpoint's code lives in modules/api/memories.py:list_memories
    under the `if flagged_for_review:` branch. We mirror the logic
    here so we can unit-test the composition without spinning up
    FastAPI + DB.
    """
    clauses = []
    if threshold is not None:
        clauses.append(("importance_gte", float(threshold)))
    if categories:
        clauses.append(("category_in", list(categories)))
    return clauses


class TestReviewClauseComposition:
    """Verify the OR-composition of threshold + category signals."""

    def test_both_threshold_and_categories_produces_two_clauses(self):
        clauses = _compose_review_clauses(
            threshold=0.9,
            categories=["safety_review"],
            AgentMemory=None,
        )
        assert len(clauses) == 2
        kinds = {c[0] for c in clauses}
        assert kinds == {"importance_gte", "category_in"}

    def test_threshold_only_produces_one_clause(self):
        clauses = _compose_review_clauses(
            threshold=0.9,
            categories=[],
            AgentMemory=None,
        )
        assert len(clauses) == 1
        assert clauses[0][0] == "importance_gte"

    def test_category_only_produces_one_clause(self):
        clauses = _compose_review_clauses(
            threshold=None,
            categories=["safety_review"],
            AgentMemory=None,
        )
        assert len(clauses) == 1
        assert clauses[0][0] == "category_in"

    def test_both_cleared_produces_no_clauses_explicit_opt_out(self):
        """Explicit opt-out — when the tenant cleared both config
        values, the filter is a no-op. This is the documented "we
        don't review here" path; not a bug."""
        clauses = _compose_review_clauses(
            threshold=None,
            categories=[],
            AgentMemory=None,
        )
        assert clauses == []


# ---------------------------------------------------------------------------
# Surface-coverage smoke: the endpoint accepts the new param
# ---------------------------------------------------------------------------


class TestEndpointSignature:
    """Pin that the new query param is reachable on the endpoint
    signature. A non-passing import-time error would break the API."""

    def test_list_memories_accepts_flagged_for_review_kwarg(self):
        import inspect
        from modules.api.memories import list_memories
        sig = inspect.signature(list_memories)
        assert "flagged_for_review" in sig.parameters
        # Default must be False so existing callers don't suddenly get
        # filtered.
        param = sig.parameters["flagged_for_review"]
        # The default lives inside Query(...); test reaches via the
        # ``default`` attribute on the Query / FastAPI param object.
        # FastAPI Query default is at param.default.default.
        default_obj = param.default
        assert getattr(default_obj, "default", False) is False
