"""Unit tests for the static-first maturity seeding.

The pure parts run against the real committed files; the persist path is exercised with a mock
session so no database is needed.
"""
from unittest.mock import MagicMock

from modules.capability_expression.contract import StaticEvidence
from modules.capability_expression.seed import (
    build_static_maturity,
    seed_static_maturity,
    static_verdict,
)
from modules.capability_expression.tiers import CapabilityTier


# --- static verdict (pure) ---------------------------------------------------------------------

def test_built_evidence_is_wired():
    tier, rationale = static_verdict(StaticEvidence(declared=True, implementing_tools=1, code_sites=2))
    assert tier is CapabilityTier.WIRED
    assert "runtime evidence pending" in rationale


def test_orphan_evidence_is_floor_flagged_orphan():
    tier, rationale = static_verdict(StaticEvidence(declared=True, implementing_tools=0, code_sites=0))
    assert tier is CapabilityTier.WIRED  # floor == wired; there is nothing below it
    assert "orphan" in rationale


# --- build against the real repo ---------------------------------------------------------------

def test_build_static_maturity_covers_the_taxonomy():
    records = build_static_maturity()
    assert len(records) > 200
    # Static evidence can never exceed wired.
    assert all(r.tier is CapabilityTier.WIRED for r in records)
    # Every record carries its evidence snapshot for the audit trail.
    assert all(r.evidence.get("source") == "static" for r in records)
    # Both built and orphan rationales appear (the scan distinguishes them).
    rationales = {r.rationale for r in records}
    assert any("orphan" in r for r in rationales)
    assert any("runtime evidence pending" in r for r in rationales)


# --- persist path (mock session) ---------------------------------------------------------------

def test_seed_inserts_one_platform_wide_row_per_capability():
    db = MagicMock()
    # No existing rows -> every capability is an insert.
    db.query.return_value.filter.return_value.first.return_value = None

    summary = seed_static_maturity(db)

    assert summary["seeded"] == db.add.call_count
    assert summary["seeded"] > 200
    db.commit.assert_called_once()
    # by_tier accounts for every seeded record.
    assert sum(summary["by_tier"].values()) == summary["seeded"]
    assert summary["orphaned"] >= 0


def test_seed_updates_existing_rows_instead_of_duplicating():
    db = MagicMock()
    existing = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = existing

    summary = seed_static_maturity(db)

    # All updates -> no inserts.
    db.add.assert_not_called()
    assert summary["seeded"] > 200
    # The existing row was refreshed (tier + last_confirmed_at written).
    assert existing.source == "static"
