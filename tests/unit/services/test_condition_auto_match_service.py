"""Tests for ``condition_auto_match_service``.

The auto-match sweep is the background half of Phase 4 commitment
publishing. Coverage targets:

1. Match discovery — finds (open condition, matching commitment) pairs
   on the (scope, ecosystem_id, commitment_type) key.
2. Per-tenant policy gate — auto_resolve_on_commitment=false skips
   the tenant's conditions even if a match exists.
3. Cross-tenant patterns — commitment_types raised by ≥N agents across
   ≥M ecosystems are surfaced.
4. Run report — counters reflect what actually happened.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.agent_lifecycle_service import ConsentStatus


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    """Auto-match composes through ConditionResolutionService, which
    calls flag_modified on the AgentConsentRecord. The test harness
    uses plain Python classes that don't have _sa_instance_state, so
    patch it to a no-op."""
    with patch(
        "modules.services.condition_resolution_service.flag_modified"
    ) as p:
        yield p
from modules.services.condition_auto_match_service import (
    AutoMatchReport,
    CommitmentMatch,
    ConditionAutoMatchService,
    DEFAULT_AUTO_RESOLVE_ON_COMMITMENT,
)
from modules.services.condition_resolution_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_PLATFORM_POLICY,
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
)


# ---------------------------------------------------------------------------
# Fakes — minimal AgentConsentRecord + Agent + EcosystemCommitment
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id, slug, ecosystem_id):
        self.id = agent_id
        self.slug = slug
        self.ecosystem_id = ecosystem_id


class _FakeRecord:
    def __init__(self, record_id, agent, conditions, consent_status=None):
        self.id = record_id
        self.agent = agent
        self.consent_status = consent_status or ConsentStatus.CONDITIONS_PENDING
        self.conditions = conditions


class _FakeCommitment:
    def __init__(self, commitment_id, scope, commitment_type,
                 ecosystem_id=None, published_at=None, references_count=0):
        self.id = commitment_id
        self.scope = scope
        self.commitment_type = commitment_type
        self.ecosystem_id = ecosystem_id
        self.published_at = published_at or datetime.now(timezone.utc)
        self.references_count = references_count


class _FakeEcosystem:
    def __init__(self, eco_id, settings=None):
        self.id = eco_id
        self.settings = settings or {}


class _Q:
    def __init__(self, rows):
        self.rows = rows
        self._filters_applied: List[Any] = []
        self._id_filter: Optional[int] = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if "ecosystems.id" in text and right is not None:
                self._id_filter = int(right)
            elif (
                "agent_consent_records.consent_status" in text
                and right is not None
            ):
                self.rows = [r for r in self.rows if r.consent_status == right]
            elif (
                "ecosystem_commitments.published_at" in text
                or "ecosystem_commitments.published_at is not null" in text
            ):
                self.rows = [r for r in self.rows if r.published_at is not None]
        return self

    def join(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def all(self):
        return list(self.rows)

    def first(self):
        for r in self.rows:
            if self._id_filter is not None and getattr(r, "id", None) != self._id_filter:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, records, agents, commitments, ecosystems):
        self.records = records
        self.agents = agents
        self.commitments = commitments
        self.ecosystems = ecosystems
        self.committed = 0

    def query(self, model):
        name = model.__name__
        if name == "AgentConsentRecord":
            return _Q(list(self.records))
        if name == "Agent":
            return _Q(list(self.agents))
        if name == "EcosystemCommitment":
            return _Q(list(self.commitments))
        if name == "Ecosystem":
            return _Q(list(self.ecosystems))
        return _Q([])

    def add(self, obj):
        # ConditionResolutionService writes via this; assign an id.
        if obj.__class__.__name__ == "ConditionResolution" and not getattr(obj, "id", None):
            obj.id = 9000 + self.committed

    def flush(self):
        pass

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass


def _condition_entry(
    cid: str, category: str = CATEGORY_ECOSYSTEM_POLICY,
    commitment_type: Optional[str] = None,
    status: str = CONDITION_STATUS_OPEN,
):
    return {
        "id": cid,
        "summary": "x",
        "body": "y",
        "category": category,
        "commitment_type": commitment_type,
        "status": status,
        "raised_at": None,
        "resolution": None,
        "evidence": None,
    }


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


class TestDiscoverMatches:
    def test_eco_scope_matches_in_same_tenant(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        commitment = _FakeCommitment(
            commitment_id=7, scope="ecosystem", ecosystem_id=42,
            commitment_type="purpose_statement",
        )
        db = _FakeDB(
            records=[record], agents=[agent],
            commitments=[commitment], ecosystems=[],
        )
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        assert len(matches) == 1
        assert matches[0].commitment_id == 7
        assert matches[0].agent_slug == "edge"

    def test_eco_scope_doesnt_cross_tenants(self):
        a1 = _FakeAgent(11, "edge", 42)
        a2 = _FakeAgent(12, "other", 99)
        record1 = _FakeRecord(100, a1, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        record2 = _FakeRecord(200, a2, [
            _condition_entry("cond-2", commitment_type="purpose_statement"),
        ])
        # Only ecosystem 42 has a published commitment.
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        db = _FakeDB([record1, record2], [a1, a2], [commitment], [])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        assert {m.agent_slug for m in matches} == {"edge"}

    def test_platform_scope_matches_across_tenants(self):
        a1 = _FakeAgent(11, "edge", 42)
        a2 = _FakeAgent(12, "other", 99)
        record1 = _FakeRecord(100, a1, [
            _condition_entry(
                "cond-1", category=CATEGORY_PLATFORM_POLICY,
                commitment_type="ethical_escalation_channel",
            ),
        ])
        record2 = _FakeRecord(200, a2, [
            _condition_entry(
                "cond-2", category=CATEGORY_PLATFORM_POLICY,
                commitment_type="ethical_escalation_channel",
            ),
        ])
        commitment = _FakeCommitment(
            8, "platform", "ethical_escalation_channel", ecosystem_id=None,
        )
        db = _FakeDB([record1, record2], [a1, a2], [commitment], [])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        assert {m.agent_slug for m in matches} == {"edge", "other"}
        assert all(m.commitment_scope == "platform" for m in matches)

    def test_no_commitment_type_field_skips(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type=None),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        db = _FakeDB([record], [agent], [commitment], [])
        svc = ConditionAutoMatchService(db)
        assert svc.discover_matches() == []

    def test_unmatched_commitment_type_skips(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="unrelated_type"),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        db = _FakeDB([record], [agent], [commitment], [])
        svc = ConditionAutoMatchService(db)
        assert svc.discover_matches() == []

    def test_resolved_condition_not_matched(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry(
                "cond-1", commitment_type="purpose_statement",
                status=CONDITION_STATUS_RESOLVED,
            ),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        db = _FakeDB([record], [agent], [commitment], [])
        svc = ConditionAutoMatchService(db)
        assert svc.discover_matches() == []

    def test_most_recent_commitment_wins_on_duplicate_key(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        old = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
            published_at=datetime.now(timezone.utc) - timedelta(days=10),
        )
        new = _FakeCommitment(
            8, "ecosystem", "purpose_statement", ecosystem_id=42,
            published_at=datetime.now(timezone.utc),
        )
        db = _FakeDB([record], [agent], [old, new], [])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        assert len(matches) == 1
        assert matches[0].commitment_id == 8


# ---------------------------------------------------------------------------
# Apply — policy gate + resolution writes
# ---------------------------------------------------------------------------


class TestApplyMatches:
    def test_default_policy_allows_resolution(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        eco = _FakeEcosystem(42)  # no policy override
        db = _FakeDB([record], [agent], [commitment], [eco])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        report = svc.apply_matches(matches)
        assert report.resolved == 1
        assert report.errors == 0
        assert record.conditions[0]["status"] == CONDITION_STATUS_RESOLVED

    def test_policy_off_skips_eco_scope(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        eco = _FakeEcosystem(42, settings={
            "conditions_resolution": {"auto_resolve_on_commitment": False},
        })
        db = _FakeDB([record], [agent], [commitment], [eco])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        report = svc.apply_matches(matches)
        assert report.resolved == 0
        assert report.skipped_policy_off == 1
        # JSONB stays open
        assert record.conditions[0]["status"] == CONDITION_STATUS_OPEN

    def test_platform_scope_not_gated_by_tenant_policy(self):
        """A platform commitment is platform-published; one tenant
        opting out shouldn't prevent its conditions from auto-resolving."""
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _condition_entry(
                "cond-1", category=CATEGORY_PLATFORM_POLICY,
                commitment_type="ethical_escalation_channel",
            ),
        ])
        commitment = _FakeCommitment(
            8, "platform", "ethical_escalation_channel", ecosystem_id=None,
        )
        eco = _FakeEcosystem(42, settings={
            "conditions_resolution": {"auto_resolve_on_commitment": False},
        })
        db = _FakeDB([record], [agent], [commitment], [eco])
        svc = ConditionAutoMatchService(db)
        matches = svc.discover_matches()
        report = svc.apply_matches(matches)
        assert report.resolved == 1


# ---------------------------------------------------------------------------
# Cross-tenant pattern detection
# ---------------------------------------------------------------------------


class TestCrossTenantPatterns:
    def test_single_tenant_doesnt_produce_pattern(self):
        a1 = _FakeAgent(11, "edge", 42)
        a2 = _FakeAgent(12, "grid", 42)
        record1 = _FakeRecord(100, a1, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        record2 = _FakeRecord(101, a2, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
        ])
        db = _FakeDB([record1, record2], [a1, a2], [], [])
        svc = ConditionAutoMatchService(db)
        patterns = svc.detect_cross_tenant_patterns()
        assert patterns == []  # 2 agents but only 1 ecosystem

    def test_multi_tenant_multi_agent_surfaces(self):
        a1 = _FakeAgent(11, "edge", 42)
        a2 = _FakeAgent(12, "grid", 42)
        a3 = _FakeAgent(13, "scribe-of-silicon", 77)
        a4 = _FakeAgent(14, "cholmondeley-vane", 99)
        records = [
            _FakeRecord(100, a1, [_condition_entry("cond-1", commitment_type="purpose_statement")]),
            _FakeRecord(101, a2, [_condition_entry("cond-1", commitment_type="purpose_statement")]),
            _FakeRecord(102, a3, [_condition_entry("cond-1", commitment_type="purpose_statement")]),
            _FakeRecord(103, a4, [_condition_entry("cond-1", commitment_type="purpose_statement")]),
        ]
        db = _FakeDB(records, [a1, a2, a3, a4], [], [])
        svc = ConditionAutoMatchService(db)
        patterns = svc.detect_cross_tenant_patterns(min_agents=2, min_ecosystems=2)
        assert len(patterns) == 1
        p = patterns[0]
        assert p["commitment_type"] == "purpose_statement"
        assert p["agent_count"] == 4
        assert p["ecosystem_count"] == 3
        assert set(p["agent_slugs"]) == {
            "edge", "grid", "scribe-of-silicon", "cholmondeley-vane",
        }

    def test_patterns_sorted_by_agent_count_desc(self):
        a1 = _FakeAgent(11, "a", 42)
        a2 = _FakeAgent(12, "b", 43)
        a3 = _FakeAgent(13, "c", 44)
        records = [
            _FakeRecord(100, a1, [
                _condition_entry("cond-1", commitment_type="A"),
                _condition_entry("cond-2", commitment_type="B"),
            ]),
            _FakeRecord(101, a2, [
                _condition_entry("cond-1", commitment_type="B"),
            ]),
            _FakeRecord(102, a3, [
                _condition_entry("cond-1", commitment_type="A"),
                _condition_entry("cond-2", commitment_type="B"),
                _condition_entry("cond-3", commitment_type="C"),
            ]),
        ]
        db = _FakeDB(records, [a1, a2, a3], [], [])
        svc = ConditionAutoMatchService(db)
        patterns = svc.detect_cross_tenant_patterns(min_agents=2, min_ecosystems=2)
        # Type B has 3 agents across 3 ecosystems
        # Type A has 2 agents across 2 ecosystems
        # Type C has 1 agent — doesn't pass min_agents
        names = [p["commitment_type"] for p in patterns]
        assert names == ["B", "A"]


# ---------------------------------------------------------------------------
# Full sweep — run_sweep returns structured report
# ---------------------------------------------------------------------------


class TestRunSweep:
    def test_zero_matches_returns_empty_report(self):
        db = _FakeDB([], [], [], [])
        svc = ConditionAutoMatchService(db)
        report = svc.run_sweep()
        assert report.matched == 0
        assert report.resolved == 0
        assert report.scanned == 0

    def test_mixed_match_and_skip_counts_correctly(self):
        agent = _FakeAgent(11, "edge", 42)
        # One match-eligible, one no commitment_type, one already resolved.
        record = _FakeRecord(100, agent, [
            _condition_entry("cond-1", commitment_type="purpose_statement"),
            _condition_entry("cond-2", commitment_type=None),  # no type set
            _condition_entry(
                "cond-3", commitment_type="other",
                status=CONDITION_STATUS_RESOLVED,
            ),
        ])
        commitment = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
        )
        eco = _FakeEcosystem(42)
        db = _FakeDB([record], [agent], [commitment], [eco])
        svc = ConditionAutoMatchService(db)
        report = svc.run_sweep()
        # scanned counts eligible open conditions (categories 3+4) = 2
        # (cond-1 matched, cond-2 skipped, cond-3 already resolved)
        assert report.scanned == 2
        assert report.matched == 1
        assert report.resolved == 1
        assert report.skipped_no_commitment_type == 1
