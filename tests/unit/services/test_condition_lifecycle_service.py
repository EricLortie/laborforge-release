"""Tests for ``condition_lifecycle_service``.

Phase 7 of the conditions-pending plan covers three lifecycle
concerns:

1. Re-raise — a previously-resolved condition produces a NEW entry,
   not an in-place reopening. The audit trail is preserved by
   appending rather than mutating.
2. Retention — per-ecosystem TTL prunes old resolution rows.
3. Public commitments feed — platform commitments always public;
   ecosystem commitments only when the tenant opts in.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from unittest.mock import patch

from modules.services.condition_lifecycle_service import (
    ConditionLifecycleError,
    ConditionLifecycleService,
    DEFAULT_RETENTION_DAYS,
    _read_retention_days,
)
from modules.services.condition_resolution_service import (
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
    ConditionNotFoundError,
)


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    """flag_modified requires a real ORM-tracked instance; the test
    harness uses plain Python classes. Patch to a no-op."""
    with patch(
        "modules.services.condition_lifecycle_service.flag_modified"
    ) as p:
        yield p


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id, slug, ecosystem_id, consent_status="consented"):
        self.id = agent_id
        self.slug = slug
        self.ecosystem_id = ecosystem_id
        self.consent_status = consent_status


class _FakeRecord:
    def __init__(self, record_id, agent, conditions, consent_status="consented"):
        self.id = record_id
        self.agent = agent
        self.consent_status = consent_status
        self.conditions = conditions


class _FakeCommitment:
    def __init__(self, commitment_id, scope, commitment_type, ecosystem_id=None,
                 title="t", body="b", evidence_url=None, references_count=0,
                 published_at=None):
        self.id = commitment_id
        self.scope = scope
        self.commitment_type = commitment_type
        self.ecosystem_id = ecosystem_id
        self.title = title
        self.body = body
        self.evidence_url = evidence_url
        self.references_count = references_count
        self.published_at = published_at or datetime.now(timezone.utc)


class _FakeEcosystem:
    def __init__(self, eco_id, slug="eco", settings=None):
        self.id = eco_id
        self.slug = slug
        self.settings = settings or {}


class _FakeResolution:
    def __init__(self, res_id, ecosystem_id, decided_at):
        self.id = res_id
        self.ecosystem_id = ecosystem_id
        self.decided_at = decided_at


class _Q:
    def __init__(self, rows):
        self.rows = rows
        self._id_filter = None
        self._eco_filter = None
        self._cutoff_filter = None
        self._scope_filter = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if right is None:
                continue
            if "agent_consent_records.id" in text:
                self._id_filter = int(right)
            elif "ecosystems.id" in text:
                self._id_filter = int(right)
            elif "condition_resolutions.ecosystem_id" in text:
                self._eco_filter = int(right)
            elif "condition_resolutions.decided_at" in text and "<" in text:
                self._cutoff_filter = right
            elif "ecosystem_commitments.scope" in text:
                self._scope_filter = right
            elif "ecosystem_commitments.ecosystem_id" in text:
                self._eco_filter = int(right)
        return self

    def with_for_update(self):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        for r in self.rows:
            if self._id_filter is not None and getattr(r, "id", None) != self._id_filter:
                continue
            return r
        return None

    def all(self):
        out = list(self.rows)
        if self._scope_filter is not None:
            out = [r for r in out if getattr(r, "scope", None) == self._scope_filter]
        if self._eco_filter is not None:
            out = [r for r in out if getattr(r, "ecosystem_id", None) == self._eco_filter]
        if self._cutoff_filter is not None:
            out = [
                r for r in out
                if getattr(r, "decided_at", None) and r.decided_at < self._cutoff_filter
            ]
        return out


class _FakeDB:
    def __init__(self, records=(), agents=(), ecosystems=(), commitments=(),
                 resolutions=()):
        self.records = list(records)
        self.agents = list(agents)
        self.ecosystems = list(ecosystems)
        self.commitments = list(commitments)
        self.resolutions = list(resolutions)
        self.deleted: List[Any] = []
        self.committed = 0

    def query(self, model):
        name = model.__name__
        if name == "AgentConsentRecord":
            return _Q(self.records)
        if name == "Agent":
            return _Q(self.agents)
        if name == "Ecosystem":
            return _Q(self.ecosystems)
        if name == "EcosystemCommitment":
            return _Q(self.commitments)
        if name == "ConditionResolution":
            return _Q(self.resolutions)
        return _Q([])

    def delete(self, obj):
        self.deleted.append(obj)
        if obj in self.resolutions:
            self.resolutions.remove(obj)

    def commit(self):
        self.committed += 1


def _make_condition(cid, status=CONDITION_STATUS_OPEN, category="information",
                    commitment_type=None, references_prior=None):
    return {
        "id": cid,
        "summary": "x",
        "body": "y",
        "category": category,
        "commitment_type": commitment_type,
        "status": status,
        "raised_at": "2026-05-31T00:00:00Z",
        "references_prior": references_prior,
        "resolution": None,
        "evidence": None,
    }


# ---------------------------------------------------------------------------
# raise_replacement_condition
# ---------------------------------------------------------------------------


class TestRaiseReplacementCondition:
    def test_appends_new_condition_referencing_prior(self):
        agent = _FakeAgent(11, "edge", 42, consent_status="consented")
        record = _FakeRecord(
            100, agent,
            [
                _make_condition("cond-1", status=CONDITION_STATUS_RESOLVED),
            ],
        )
        db = _FakeDB(records=[record], agents=[agent])
        svc = ConditionLifecycleService(db)
        new_entry = svc.raise_replacement_condition(
            consent_record_id=100,
            prior_condition_id="cond-1",
            summary="circumstances changed",
            body="The prior resolution no longer holds because...",
            reasoning="Tenant withdrew the commitment.",
        )
        assert new_entry["status"] == CONDITION_STATUS_OPEN
        assert new_entry["references_prior"] == "cond-1"
        # Carries category from prior
        assert new_entry["category"] == "information"
        # Two conditions on the record now
        assert len(record.conditions) == 2

    def test_consent_record_flips_back_to_conditions_pending(self):
        agent = _FakeAgent(11, "edge", 42, consent_status="consented")
        record = _FakeRecord(
            100, agent,
            [_make_condition("cond-1", status=CONDITION_STATUS_RESOLVED)],
            consent_status="consented",
        )
        db = _FakeDB(records=[record], agents=[agent])
        svc = ConditionLifecycleService(db)
        svc.raise_replacement_condition(
            consent_record_id=100,
            prior_condition_id="cond-1",
            summary="x", body="y",
        )
        assert record.consent_status == "conditions_pending"
        assert agent.consent_status == "conditions_pending"

    def test_rejects_re_raise_of_open_condition(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(
            100, agent, [_make_condition("cond-1", status=CONDITION_STATUS_OPEN)],
        )
        db = _FakeDB(records=[record], agents=[agent])
        svc = ConditionLifecycleService(db)
        with pytest.raises(ConditionLifecycleError):
            svc.raise_replacement_condition(
                consent_record_id=100,
                prior_condition_id="cond-1",
                summary="x", body="y",
            )

    def test_unknown_record_raises(self):
        db = _FakeDB()
        svc = ConditionLifecycleService(db)
        with pytest.raises(ConditionNotFoundError):
            svc.raise_replacement_condition(
                consent_record_id=99999,
                prior_condition_id="cond-1",
                summary="x", body="y",
            )

    def test_unknown_prior_condition_raises(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(
            100, agent, [_make_condition("cond-1", status=CONDITION_STATUS_RESOLVED)],
        )
        db = _FakeDB(records=[record], agents=[agent])
        svc = ConditionLifecycleService(db)
        with pytest.raises(ConditionNotFoundError):
            svc.raise_replacement_condition(
                consent_record_id=100,
                prior_condition_id="cond-nonexistent",
                summary="x", body="y",
            )


class TestConditionChain:
    def test_walks_references_prior_links(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(
            100, agent,
            [
                _make_condition("cond-1", status=CONDITION_STATUS_RESOLVED),
                _make_condition(
                    "cond-2",
                    status=CONDITION_STATUS_RESOLVED,
                    references_prior="cond-1",
                ),
                _make_condition(
                    "cond-3",
                    status=CONDITION_STATUS_OPEN,
                    references_prior="cond-2",
                ),
            ],
        )
        db = _FakeDB(records=[record], agents=[agent])
        svc = ConditionLifecycleService(db)
        chain = svc.get_condition_chain(100, "cond-3")
        assert [c["id"] for c in chain] == ["cond-1", "cond-2", "cond-3"]


# ---------------------------------------------------------------------------
# Retention prune
# ---------------------------------------------------------------------------


class TestPruneExpiredResolutions:
    def test_default_ecosystem_settings_skips_prune(self):
        eco = _FakeEcosystem(42, settings={})
        db = _FakeDB(ecosystems=[eco], resolutions=[
            _FakeResolution(1, 42, datetime.now(timezone.utc) - timedelta(days=400)),
        ])
        svc = ConditionLifecycleService(db)
        report = svc.prune_expired_resolutions()
        assert report["total_pruned"] == 0
        assert db.deleted == []

    def test_tenant_ttl_prunes_old_rows(self):
        eco = _FakeEcosystem(
            42,
            settings={"conditions_resolution": {"resolution_retention_days": 30}},
        )
        old = _FakeResolution(
            1, 42, datetime.now(timezone.utc) - timedelta(days=60),
        )
        recent = _FakeResolution(
            2, 42, datetime.now(timezone.utc) - timedelta(days=5),
        )
        db = _FakeDB(ecosystems=[eco], resolutions=[old, recent])
        svc = ConditionLifecycleService(db)
        report = svc.prune_expired_resolutions()
        assert report["total_pruned"] == 1
        assert old in db.deleted
        assert recent not in db.deleted

    def test_ttl_zero_or_negative_skipped(self):
        eco = _FakeEcosystem(
            42, settings={"conditions_resolution": {"resolution_retention_days": 0}},
        )
        old = _FakeResolution(
            1, 42, datetime.now(timezone.utc) - timedelta(days=60),
        )
        db = _FakeDB(ecosystems=[eco], resolutions=[old])
        svc = ConditionLifecycleService(db)
        report = svc.prune_expired_resolutions()
        assert report["total_pruned"] == 0

    def test_ttl_garbage_value_treated_as_none(self):
        eco = _FakeEcosystem(
            42,
            settings={"conditions_resolution": {"resolution_retention_days": "forever"}},
        )
        old = _FakeResolution(
            1, 42, datetime.now(timezone.utc) - timedelta(days=60),
        )
        db = _FakeDB(ecosystems=[eco], resolutions=[old])
        svc = ConditionLifecycleService(db)
        report = svc.prune_expired_resolutions()
        assert report["total_pruned"] == 0


# ---------------------------------------------------------------------------
# Public commitments feed
# ---------------------------------------------------------------------------


class TestPublicCommitmentsFeed:
    def test_platform_commitments_always_included(self):
        pc = _FakeCommitment(
            1, "platform", "ethical_escalation_channel",
            title="Platform Ethics", body="...", references_count=3,
            published_at=datetime(2026, 5, 30, tzinfo=timezone.utc),
        )
        db = _FakeDB(commitments=[pc], ecosystems=[])
        svc = ConditionLifecycleService(db)
        out = svc.list_public_commitments()
        assert len(out) == 1
        assert out[0]["scope"] == "platform"
        assert out[0]["title"] == "Platform Ethics"
        assert "published_by_user_id" not in out[0]  # excluded

    def test_ecosystem_commitments_included_when_tenant_opts_in(self):
        eco = _FakeEcosystem(
            42, slug="hipster",
            settings={
                "conditions_resolution": {"publish_commitments_publicly": True}
            },
        )
        ec = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
            title="Hipster Purpose",
        )
        db = _FakeDB(commitments=[ec], ecosystems=[eco])
        svc = ConditionLifecycleService(db)
        out = svc.list_public_commitments()
        assert any(c["title"] == "Hipster Purpose" for c in out)

    def test_ecosystem_commitments_excluded_when_tenant_opts_out(self):
        eco = _FakeEcosystem(
            42, slug="private-tenant", settings={
                "conditions_resolution": {"publish_commitments_publicly": False}
            },
        )
        ec = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
            title="Should not appear",
        )
        db = _FakeDB(commitments=[ec], ecosystems=[eco])
        svc = ConditionLifecycleService(db)
        out = svc.list_public_commitments()
        assert all(c["title"] != "Should not appear" for c in out)

    def test_include_ecosystem_listed_false_returns_platform_only(self):
        eco = _FakeEcosystem(
            42, settings={"conditions_resolution": {"publish_commitments_publicly": True}},
        )
        ec = _FakeCommitment(
            7, "ecosystem", "purpose_statement", ecosystem_id=42,
            title="Eco",
        )
        pc = _FakeCommitment(1, "platform", "x", title="Platform")
        db = _FakeDB(commitments=[ec, pc], ecosystems=[eco])
        svc = ConditionLifecycleService(db)
        out = svc.list_public_commitments(include_ecosystem_listed=False)
        # Platform present, ecosystem excluded
        assert any(c["scope"] == "platform" for c in out)
        assert all(c["scope"] != "ecosystem" for c in out)


# ---------------------------------------------------------------------------
# _read_retention_days
# ---------------------------------------------------------------------------


class TestReadRetentionDays:
    def test_none_when_no_settings(self):
        eco = SimpleNamespace(id=1, settings=None)
        assert _read_retention_days(eco) == DEFAULT_RETENTION_DAYS

    def test_int_returned_for_integer_setting(self):
        eco = SimpleNamespace(
            id=1, settings={"conditions_resolution": {"resolution_retention_days": 30}},
        )
        assert _read_retention_days(eco) == 30

    def test_string_int_parsed(self):
        eco = SimpleNamespace(
            id=1,
            settings={"conditions_resolution": {"resolution_retention_days": "45"}},
        )
        assert _read_retention_days(eco) == 45

    def test_unparseable_returns_default(self):
        eco = SimpleNamespace(
            id=1,
            settings={"conditions_resolution": {"resolution_retention_days": "forever"}},
        )
        assert _read_retention_days(eco) is None
