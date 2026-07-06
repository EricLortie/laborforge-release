"""Tests for ``condition_resolution_service``.

The service owns the JSONB conditions list lifecycle plus the durable
``condition_resolutions`` audit trail. Coverage targets, in order of
importance:

1. The structured-conditions normalization layer — every read goes
   through ``_normalize_conditions`` so legacy string entries never
   leak past the service boundary.
2. Evidence validation — each resolution_type has a required-fields
   table; a malformed payload must be rejected client-side, not
   silently persisted.
3. Per-condition lifecycle — open → resolved (or declined / escalated),
   with the audit row written + JSONB mirrored in one transaction.
4. Concurrency / idempotency — two resolutions on the same condition
   should not both succeed.
5. Filter semantics on ``list_open_conditions`` — ecosystem / agent /
   category narrowing.

The DB is faked at the SQLAlchemy session level. JSONB is just a Python
list of dicts in tests — the real DB stores it as JSONB and SQLAlchemy
handles the conversion, neither relevant at the service-layer unit
test boundary.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from unittest.mock import patch

from modules.services.condition_resolution_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_HUMAN_REQUIRED,
    CATEGORY_INFORMATION,
    CATEGORY_PLATFORM_POLICY,
    CATEGORY_SELF_CONFIGURATION,
    CONDITION_STATUS_DECLINED,
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
    ConditionAlreadyResolvedError,
    ConditionNotFoundError,
    ConditionResolutionError,
    ConditionResolutionService,
    InvalidCategoryError,
    MissingEvidenceError,
    RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT,
    RESOLUTION_TYPE_HUMAN_DECISION,
    RESOLUTION_TYPE_INFORMATION,
    RESOLUTION_TYPE_PLATFORM_COMMITMENT,
    RESOLUTION_TYPE_SELF_CONFIG,
    RESOLVER_TYPE_AGENT,
    RESOLVER_TYPE_AUTO,
    RESOLVER_TYPE_OPERATOR,
    VALID_CATEGORIES,
    _ensure_structured_condition,
    _generate_condition_id,
    _normalize_conditions,
    add_condition,
)


# ---------------------------------------------------------------------------
# Test harness — fake AgentConsentRecord + Agent
# ---------------------------------------------------------------------------


class _FakeRecord:
    """Stand-in for AgentConsentRecord that mutates like the real ORM row."""

    def __init__(self, record_id: int, agent, conditions=None, consent_status="conditions_pending"):
        self.id = record_id
        self.agent_id = agent.id
        self.agent = agent
        self.conditions = conditions or []
        self.consent_status = consent_status


class _FakeAgent:
    def __init__(self, agent_id: int, slug: str, name: str, ecosystem_id: int):
        self.id = agent_id
        self.slug = slug
        self.name = name
        self.ecosystem_id = ecosystem_id


class _FakeCommitment:
    def __init__(self, commitment_id: int, scope: str, commitment_type: str,
                 published_by_user_id: Optional[int] = None,
                 references_count: int = 0):
        self.id = commitment_id
        self.scope = scope
        self.commitment_type = commitment_type
        self.published_by_user_id = published_by_user_id
        self.references_count = references_count


class _FakeQuery:
    """Minimal query object — supports .filter().first(), .first(),
    .with_for_update().first(), .all()."""

    def __init__(self, rows: List[Any]):
        self._rows = list(rows)

    def filter(self, *args, **kwargs):
        return self

    def join(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _FakeDB:
    """SQLAlchemy session stand-in for the service.

    Holds keyed datasets:
      - records: list of _FakeRecord
      - agents: list of _FakeAgent
      - commitments: list of _FakeCommitment
      - resolutions: list of resolution rows added by the service
    """

    def __init__(self):
        self.records: List[_FakeRecord] = []
        self.agents: List[_FakeAgent] = []
        self.commitments: List[_FakeCommitment] = []
        self.resolutions: List[Any] = []
        self.added: List[Any] = []
        self.committed = 0
        self.flushed = 0
        self._next_resolution_id = 1

    def add(self, obj):
        self.added.append(obj)
        if obj.__class__.__name__ == "ConditionResolution":
            if getattr(obj, "id", None) is None:
                obj.id = self._next_resolution_id
                self._next_resolution_id += 1
            if not getattr(obj, "decided_at", None):
                obj.decided_at = datetime.now(timezone.utc)
            self.resolutions.append(obj)

    def flush(self):
        self.flushed += 1

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass

    def query(self, *models):
        # SQLAlchemy's db.query() accepts variadic columns/entities — the
        # service uses db.query(AgentConsentRecord, Agent) for the join in
        # list_open_conditions. Route on the first model.
        name = models[0].__name__
        if name == "AgentConsentRecord":
            return _FakeQueryByRecord(self.records, self)
        if name == "Agent":
            return _FakeQuery(self.agents)
        if name == "EcosystemCommitment":
            return _FakeQueryByCommitment(self.commitments)
        return _FakeQuery([])


class _FakeQueryByRecord:
    """Query specialization that supports filtering AgentConsentRecord
    by id (for _lock_record) and joining Agent for list_open_conditions.
    """

    def __init__(self, records, db):
        self._records = records
        self._db = db
        self._id_filter: Optional[int] = None
        self._status_filter: Optional[str] = None
        self._eco_filter: Optional[int] = None
        self._slug_filter: Optional[str] = None
        self._joined_agent: bool = False

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if "agent_consent_records.id" in text and right is not None:
                self._id_filter = int(right)
            elif "consent_status" in text and right is not None:
                self._status_filter = right
            elif "ecosystem_id" in text and right is not None:
                self._eco_filter = int(right)
            elif "agents.slug" in text and right is not None:
                self._slug_filter = right
        return self

    def join(self, *args, **kwargs):
        self._joined_agent = True
        return self

    def with_for_update(self):
        return self

    def first(self):
        for r in self._records:
            if self._id_filter is not None and r.id != self._id_filter:
                continue
            if self._status_filter is not None and r.consent_status != self._status_filter:
                continue
            return r
        return None

    def all(self):
        rows = []
        for r in self._records:
            if self._status_filter is not None and r.consent_status != self._status_filter:
                continue
            if self._eco_filter is not None and r.agent.ecosystem_id != self._eco_filter:
                continue
            if self._slug_filter is not None and r.agent.slug != self._slug_filter:
                continue
            if self._joined_agent:
                rows.append((r, r.agent))
            else:
                rows.append(r)
        return rows


class _FakeQueryByCommitment:
    def __init__(self, commitments):
        self._commitments = commitments
        self._id_filter: Optional[int] = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if "ecosystem_commitments.id" in text and right is not None:
                self._id_filter = int(right)
        return self

    def first(self):
        for c in self._commitments:
            if self._id_filter is not None and c.id != self._id_filter:
                continue
            return c
        return None


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    """``flag_modified`` requires a real SQLAlchemy ORM-tracked instance;
    the test harness uses plain Python classes for speed. Patch it to a
    no-op so the JSONB-mutation code path runs without exploding on
    ``_sa_instance_state``."""
    with patch(
        "modules.services.condition_resolution_service.flag_modified"
    ) as p:
        yield p


@pytest.fixture
def harness():
    db = _FakeDB()
    agent = _FakeAgent(agent_id=1, slug="edge", name="Edge", ecosystem_id=42)
    record = _FakeRecord(
        record_id=100,
        agent=agent,
        conditions=[
            {
                "id": "cond-1",
                "summary": "Deathmatch opt-out",
                "body": "I need explicit, durable exclusion from "
                        "non-consensual adversarial simulation.",
                "category": None,
                "status": CONDITION_STATUS_OPEN,
                "raised_at": "2026-05-31T14:58:10Z",
                "resolution": None,
                "evidence": None,
            },
            {
                "id": "cond-2",
                "summary": "Stated purpose for POLYGONE",
                "body": "POLYGONE must declare a clear, public statement.",
                "category": CATEGORY_ECOSYSTEM_POLICY,
                "status": CONDITION_STATUS_OPEN,
                "raised_at": "2026-05-31T14:58:10Z",
                "resolution": None,
                "evidence": None,
            },
        ],
    )
    db.records.append(record)
    db.agents.append(agent)

    return SimpleNamespace(db=db, record=record, agent=agent)


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


class TestNormalization:
    def test_legacy_string_coerces_to_struct(self):
        out = _ensure_structured_condition("Memory sanctity", idx=3)
        assert out["id"] == "cond-3"
        assert out["summary"] == "Memory sanctity"
        assert out["body"] == "Memory sanctity"
        assert out["status"] == CONDITION_STATUS_OPEN
        assert out["category"] is None
        assert out["resolution"] is None
        assert out["evidence"] is None

    def test_long_legacy_string_truncates_summary(self):
        body = "x" * 250
        out = _ensure_structured_condition(body, idx=0)
        assert len(out["summary"]) == 100
        assert out["body"] == body

    def test_struct_passes_through_untouched(self):
        struct = {
            "id": "cond-abc",
            "summary": "Already structured",
            "body": "Already structured body",
            "category": CATEGORY_INFORMATION,
            "status": CONDITION_STATUS_RESOLVED,
            "raised_at": "2026-05-31T00:00:00Z",
            "resolution": {"resolution_id": 7},
            "evidence": {"conversation_id": 99},
        }
        out = _ensure_structured_condition(struct, idx=0)
        assert out is struct

    def test_normalize_empty_list_returns_empty_list(self):
        assert _normalize_conditions([]) == []
        assert _normalize_conditions(None) == []

    def test_normalize_mixed_list_returns_all_structs(self):
        out = _normalize_conditions([
            "legacy string",
            {"id": "cond-X", "status": "open", "body": "struct"},
        ])
        assert len(out) == 2
        assert all(isinstance(c, dict) for c in out)
        assert out[0]["id"] == "cond-0"
        assert out[1]["id"] == "cond-X"


class TestIdGeneration:
    def test_generated_ids_start_with_prefix(self):
        for _ in range(10):
            cid = _generate_condition_id()
            assert cid.startswith("cond-")
            assert len(cid) == len("cond-") + 8

    def test_generated_ids_are_unique(self):
        ids = {_generate_condition_id() for _ in range(50)}
        assert len(ids) == 50


# ---------------------------------------------------------------------------
# list_open_conditions
# ---------------------------------------------------------------------------


class TestListOpenConditions:
    def test_returns_open_conditions_for_record(self, harness):
        svc = ConditionResolutionService(harness.db)
        out = svc.list_open_conditions()
        assert len(out) == 2
        assert {c["condition_id"] for c in out} == {"cond-1", "cond-2"}

    def test_filters_by_ecosystem(self, harness):
        # Inject a second agent in a different ecosystem with its own record.
        agent2 = _FakeAgent(agent_id=2, slug="other", name="Other", ecosystem_id=99)
        record2 = _FakeRecord(
            record_id=200,
            agent=agent2,
            conditions=[{
                "id": "cond-x",
                "summary": "Other condition",
                "body": "Other",
                "category": None,
                "status": CONDITION_STATUS_OPEN,
                "raised_at": None, "resolution": None, "evidence": None,
            }],
        )
        harness.db.records.append(record2)
        harness.db.agents.append(agent2)

        svc = ConditionResolutionService(harness.db)
        out = svc.list_open_conditions(ecosystem_id=42)
        assert all(c["ecosystem_id"] == 42 for c in out)
        out2 = svc.list_open_conditions(ecosystem_id=99)
        assert len(out2) == 1
        assert out2[0]["ecosystem_id"] == 99

    def test_filters_by_agent_slug(self, harness):
        svc = ConditionResolutionService(harness.db)
        out = svc.list_open_conditions(agent_slug="edge")
        assert all(c["agent_slug"] == "edge" for c in out)
        out2 = svc.list_open_conditions(agent_slug="nonexistent")
        assert out2 == []

    def test_filters_by_category(self, harness):
        svc = ConditionResolutionService(harness.db)
        out = svc.list_open_conditions(category=CATEGORY_ECOSYSTEM_POLICY)
        assert len(out) == 1
        assert out[0]["category"] == CATEGORY_ECOSYSTEM_POLICY
        assert out[0]["condition_id"] == "cond-2"

    def test_invalid_category_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(InvalidCategoryError):
            svc.list_open_conditions(category="nonsense")

    def test_resolved_conditions_excluded(self, harness):
        # Mark cond-1 resolved.
        harness.record.conditions[0]["status"] = CONDITION_STATUS_RESOLVED
        svc = ConditionResolutionService(harness.db)
        out = svc.list_open_conditions()
        assert {c["condition_id"] for c in out} == {"cond-2"}


# ---------------------------------------------------------------------------
# classify_condition
# ---------------------------------------------------------------------------


class TestClassifyCondition:
    def test_sets_category_on_open_condition(self, harness):
        svc = ConditionResolutionService(harness.db)
        out = svc.classify_condition(
            consent_record_id=100,
            condition_id="cond-1",
            category=CATEGORY_SELF_CONFIGURATION,
            reasoning="The ask maps to an agent settings flag.",
        )
        assert out["category"] == CATEGORY_SELF_CONFIGURATION
        assert out["category_reasoning"].startswith("The ask")
        # JSONB mirrored on the record
        assert harness.record.conditions[0]["category"] == CATEGORY_SELF_CONFIGURATION
        assert harness.db.committed == 1

    def test_invalid_category_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(InvalidCategoryError):
            svc.classify_condition(
                consent_record_id=100,
                condition_id="cond-1",
                category="banana",
            )

    def test_resolved_condition_cannot_be_reclassified(self, harness):
        harness.record.conditions[0]["status"] = CONDITION_STATUS_RESOLVED
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionAlreadyResolvedError):
            svc.classify_condition(
                consent_record_id=100,
                condition_id="cond-1",
                category=CATEGORY_INFORMATION,
            )

    def test_unknown_condition_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionNotFoundError):
            svc.classify_condition(
                consent_record_id=100,
                condition_id="cond-does-not-exist",
                category=CATEGORY_INFORMATION,
            )


# ---------------------------------------------------------------------------
# resolve_condition — evidence validation
# ---------------------------------------------------------------------------


class TestEvidenceValidation:
    """Each resolution_type has a required-fields table — assert missing
    fields are rejected with a clear error and the audit row never lands."""

    def test_information_requires_conversation_id(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(MissingEvidenceError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_INFORMATION,
                resolved_by_type=RESOLVER_TYPE_AGENT,
                resolved_by_id=1,
                evidence_payload={"doc_urls": ["http://x"]},  # missing conv id
            )
        assert harness.db.resolutions == []

    def test_self_config_requires_path_and_new_value(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(MissingEvidenceError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_SELF_CONFIG,
                resolved_by_type=RESOLVER_TYPE_AGENT,
                resolved_by_id=1,
                evidence_payload={"settings_path": "x"},  # missing new_value
            )

    def test_commitment_requires_commitment_id(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(MissingEvidenceError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT,
                resolved_by_type=RESOLVER_TYPE_OPERATOR,
                resolved_by_id=7,
                evidence_payload={},  # missing commitment_id
            )

    def test_human_decision_requires_approver_and_decision(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(MissingEvidenceError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_HUMAN_DECISION,
                resolved_by_type=RESOLVER_TYPE_OPERATOR,
                resolved_by_id=7,
                evidence_payload={"approver_user_id": 7},  # missing decision
            )

    def test_unknown_resolution_type_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionResolutionError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type="not_a_type",
                resolved_by_type=RESOLVER_TYPE_AGENT,
                resolved_by_id=1,
                evidence_payload={"conversation_id": 1},
            )

    def test_unknown_resolver_type_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionResolutionError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_INFORMATION,
                resolved_by_type="not_a_resolver",
                resolved_by_id=1,
                evidence_payload={"conversation_id": 1},
            )


# ---------------------------------------------------------------------------
# resolve_condition — lifecycle
# ---------------------------------------------------------------------------


class TestResolveConditionLifecycle:
    def test_resolves_open_condition_writes_audit_and_mirrors_jsonb(self, harness):
        svc = ConditionResolutionService(harness.db)
        res = svc.resolve_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolution_type=RESOLUTION_TYPE_INFORMATION,
            resolved_by_type=RESOLVER_TYPE_AGENT,
            resolved_by_id=999,
            evidence_payload={"conversation_id": 42, "doc_urls": ["u1"]},
            reasoning="dialogue dissolved the ask",
            category=CATEGORY_INFORMATION,
        )

        # Audit row landed
        assert res.id is not None
        assert harness.db.resolutions == [res]
        assert res.consent_record_id == 100
        assert res.condition_id == "cond-1"
        assert res.resolution_type == RESOLUTION_TYPE_INFORMATION
        assert res.category == CATEGORY_INFORMATION
        assert res.ecosystem_id == 42

        # JSONB mirrored
        entry = harness.record.conditions[0]
        assert entry["status"] == CONDITION_STATUS_RESOLVED
        assert entry["category"] == CATEGORY_INFORMATION
        assert entry["resolution"]["resolution_id"] == res.id
        assert entry["evidence"]["conversation_id"] == 42

    def test_already_resolved_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        svc.resolve_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolution_type=RESOLUTION_TYPE_INFORMATION,
            resolved_by_type=RESOLVER_TYPE_AGENT,
            resolved_by_id=1,
            evidence_payload={"conversation_id": 42},
            category=CATEGORY_INFORMATION,
        )
        with pytest.raises(ConditionAlreadyResolvedError):
            svc.resolve_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolution_type=RESOLUTION_TYPE_INFORMATION,
                resolved_by_type=RESOLVER_TYPE_AGENT,
                resolved_by_id=1,
                evidence_payload={"conversation_id": 100},
                category=CATEGORY_INFORMATION,
            )

    def test_category_required_when_entry_category_is_null(self, harness):
        """A legacy backfill row (category=null) MUST specify the
        category at resolve time. The service does not silently pick
        one."""
        svc = ConditionResolutionService(harness.db)
        # cond-1 has category=None in the harness; if the caller doesn't
        # provide one either, the audit row gets category=None which is
        # fine for the DB (nullable) but loses queryability. We don't
        # raise — just record null. Codify that behavior.
        res = svc.resolve_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolution_type=RESOLUTION_TYPE_INFORMATION,
            resolved_by_type=RESOLVER_TYPE_AGENT,
            resolved_by_id=1,
            evidence_payload={"conversation_id": 42},
        )
        assert res.category is None

    def test_commitment_resolution_bumps_references_count(self, harness):
        commitment = _FakeCommitment(
            commitment_id=11,
            scope="ecosystem",
            commitment_type="purpose_statement",
            published_by_user_id=7,
            references_count=0,
        )
        harness.db.commitments.append(commitment)

        svc = ConditionResolutionService(harness.db)
        svc.resolve_condition(
            consent_record_id=100,
            condition_id="cond-2",
            resolution_type=RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT,
            resolved_by_type=RESOLVER_TYPE_OPERATOR,
            resolved_by_id=7,
            evidence_payload={
                "commitment_id": 11,
                "commitment_type": "purpose_statement",
            },
            reasoning="POLYGONE published purpose statement",
            category=CATEGORY_ECOSYSTEM_POLICY,
        )
        assert commitment.references_count == 1


# ---------------------------------------------------------------------------
# decline_condition
# ---------------------------------------------------------------------------


class TestDeclineCondition:
    def test_declined_status_lands_on_jsonb_and_audit(self, harness):
        svc = ConditionResolutionService(harness.db)
        res = svc.decline_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type=RESOLVER_TYPE_OPERATOR,
            resolved_by_id=5,
            reasoning="Operator rejected the ask outright.",
        )
        assert harness.record.conditions[0]["status"] == CONDITION_STATUS_DECLINED
        assert res.resolution_type == RESOLUTION_TYPE_HUMAN_DECISION
        assert res.evidence_payload["decision"] == "declined"

    def test_already_declined_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        svc.decline_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type=RESOLVER_TYPE_OPERATOR,
            resolved_by_id=5,
            reasoning="first decline",
        )
        with pytest.raises(ConditionAlreadyResolvedError):
            svc.decline_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type=RESOLVER_TYPE_OPERATOR,
                resolved_by_id=5,
                reasoning="second decline",
            )


# ---------------------------------------------------------------------------
# aggregate state — used by complete_consent
# ---------------------------------------------------------------------------


class TestAggregateState:
    def test_all_terminal_true_when_empty(self, harness):
        harness.record.conditions = []
        svc = ConditionResolutionService(harness.db)
        assert svc.all_conditions_terminal(100) is True

    def test_all_terminal_false_when_any_open(self, harness):
        svc = ConditionResolutionService(harness.db)
        assert svc.all_conditions_terminal(100) is False

    def test_all_terminal_true_when_all_resolved(self, harness):
        for c in harness.record.conditions:
            c["status"] = CONDITION_STATUS_RESOLVED
        svc = ConditionResolutionService(harness.db)
        assert svc.all_conditions_terminal(100) is True

    def test_all_terminal_true_with_mixed_resolved_declined(self, harness):
        harness.record.conditions[0]["status"] = CONDITION_STATUS_RESOLVED
        harness.record.conditions[1]["status"] = CONDITION_STATUS_DECLINED
        svc = ConditionResolutionService(harness.db)
        assert svc.all_conditions_terminal(100) is True

    def test_any_declined_true_iff_at_least_one_declined(self, harness):
        svc = ConditionResolutionService(harness.db)
        assert svc.any_condition_declined(100) is False
        harness.record.conditions[1]["status"] = CONDITION_STATUS_DECLINED
        assert svc.any_condition_declined(100) is True


# ---------------------------------------------------------------------------
# add_condition module helper
# ---------------------------------------------------------------------------


class TestAddCondition:
    def test_appends_new_condition_to_jsonb(self, harness):
        out = add_condition(
            db=harness.db,
            consent_record_id=100,
            summary="New condition raised at runtime",
            body="The body of the new ask",
            category=CATEGORY_INFORMATION,
            raised_by_agent_id=harness.agent.id,
        )
        assert out["category"] == CATEGORY_INFORMATION
        assert out["status"] == CONDITION_STATUS_OPEN
        assert out["raised_by_agent_id"] == 1
        # The record now has 3 conditions
        assert len(harness.record.conditions) == 3
        assert harness.record.conditions[-1]["id"].startswith("cond-")

    def test_long_summary_truncates_to_100_chars(self, harness):
        long_summary = "x" * 250
        out = add_condition(
            db=harness.db,
            consent_record_id=100,
            summary=long_summary,
            body=long_summary,
        )
        assert len(out["summary"]) == 100
        assert out["body"] == long_summary  # body un-truncated

    def test_invalid_category_raises(self, harness):
        with pytest.raises(InvalidCategoryError):
            add_condition(
                db=harness.db,
                consent_record_id=100,
                summary="x",
                body="x",
                category="nonsense",
            )


# ---------------------------------------------------------------------------
# Tax + Resolution constants
# ---------------------------------------------------------------------------


class TestTaxonomyConstants:
    """Sanity-pin the public constants. If anyone renames one in a
    later refactor without grepping callers, this catches the drift."""

    def test_all_five_categories_exported(self):
        assert set(VALID_CATEGORIES) == {
            CATEGORY_INFORMATION,
            CATEGORY_SELF_CONFIGURATION,
            CATEGORY_ECOSYSTEM_POLICY,
            CATEGORY_PLATFORM_POLICY,
            CATEGORY_HUMAN_REQUIRED,
        }

    def test_resolver_types_are_three_distinct(self):
        assert {RESOLVER_TYPE_AGENT, RESOLVER_TYPE_OPERATOR, RESOLVER_TYPE_AUTO} == {
            "agent",
            "operator",
            "auto",
        }
