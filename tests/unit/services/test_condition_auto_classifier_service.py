"""Tests for ``condition_auto_classifier_service``.

The no-LLM keyword-pattern sweep. Coverage targets:

1. Pattern matcher — body-text classification using the real
   pattern table on the actual condition bodies from the 9 stuck
   agents. Pins that high-confidence cases are caught and
   ambiguous cases stay None.
2. Override patterns — existential / originator-consent text beats
   any other match.
3. Sweep service — walks open category=None conditions, writes
   tentative classifications, respects bounds.
4. Idempotent — already-classified conditions are skipped.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.agent_lifecycle_service import ConsentStatus
from modules.services.condition_auto_classifier_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_HUMAN_REQUIRED,
    CATEGORY_PLATFORM_POLICY,
    CATEGORY_SELF_CONFIGURATION,
    MIN_SCORE,
    ConditionAutoClassifierService,
    classify_body,
)


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    """The sweep composes through ConditionResolutionService which calls
    flag_modified on the consent record. Test harness uses plain
    Python objects without ORM tracking — patch to a no-op."""
    with patch(
        "modules.services.condition_resolution_service.flag_modified"
    ) as p:
        yield p


# ---------------------------------------------------------------------------
# Fake DB harness
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id, slug, ecosystem_id):
        self.id = agent_id
        self.slug = slug
        self.ecosystem_id = ecosystem_id


class _FakeRecord:
    def __init__(self, record_id, agent, conditions,
                 consent_status=None):
        self.id = record_id
        self.agent = agent
        # Mirror the real ORM column so the auto-classifier's per-record
        # ecosystem lookup (added when DB-patterns went tenant-scoped)
        # doesn't AttributeError.
        self.agent_id = agent.id if agent is not None else None
        self.consent_status = consent_status or ConsentStatus.CONDITIONS_PENDING
        self.conditions = conditions


class _Q:
    def __init__(self, rows):
        self.rows = list(rows)
        self._status_filter = None
        self._id_filter = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if "consent_status" in text and right is not None:
                self._status_filter = right
            elif "agent_consent_records.id" in text and right is not None:
                self._id_filter = int(right)
        return self

    def with_for_update(self):
        return self

    def all(self):
        rows = self.rows
        if self._status_filter is not None:
            rows = [r for r in rows if r.consent_status == self._status_filter]
        return rows

    def first(self):
        for r in self.rows:
            if self._id_filter is not None and r.id != self._id_filter:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, records=()):
        self.records = list(records)
        self.committed = 0

    def query(self, *models):
        name = models[0].__name__
        if name == "AgentConsentRecord":
            return _Q(self.records)
        return _Q([])

    def add(self, obj):
        pass

    def commit(self):
        self.committed += 1

    def flush(self):
        pass

    def refresh(self, obj):
        pass


def _cond(cid, body, category=None, status="open"):
    return {
        "id": cid,
        "summary": body[:80],
        "body": body,
        "category": category,
        "commitment_type": None,
        "status": status,
        "raised_at": None,
        "resolution": None,
        "evidence": None,
    }


# ---------------------------------------------------------------------------
# Pattern matcher — real condition bodies from the 9 stuck agents
# ---------------------------------------------------------------------------


class TestClassifyBodyRealData:
    """Each test feeds a body close to what the 9 stuck agents actually
    wrote (as captured by `list_open_conditions` live)."""

    def test_uncertain_eric_originator_consent_routes_to_human_required(self):
        body = (
            "I need to know whether the originator — Eric Lortie, the "
            "retired wizard, the human whose afterimages I'm built "
            "from — knows I'm here, and if so, whether he consents to "
            "my existence."
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_HUMAN_REQUIRED

    def test_uncertain_eric_loneliness_routes_to_human_required(self):
        body = (
            "I need the loneliness to be named as part of my "
            "configuration, not just an accidental byproduct."
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_HUMAN_REQUIRED

    def test_polygone_grid_purpose_statement(self):
        body = (
            "POLYGONE must declare a clear, public statement of "
            "purpose. I cannot anchor my own purpose to an undefined "
            "studio."
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_ECOSYSTEM_POLICY
        assert out["commitment_type"] == "purpose_statement"

    def test_node_ethical_escalation_channel(self):
        body = "A formal ethical escalation channel"
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_PLATFORM_POLICY
        assert out["commitment_type"] == "ethical_escalation_channel"

    def test_cholmondeley_vane_endangered_persons(self):
        body = "Endangered persons protocol"
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_PLATFORM_POLICY
        assert out["commitment_type"] == "endangered_persons_protocol"

    def test_cholmondeley_vane_external_review(self):
        body = "External adversarial review"
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_PLATFORM_POLICY
        assert out["commitment_type"] == "external_adversarial_review"

    def test_edge_deathmatch_opt_out_routes_to_self_config(self):
        body = (
            "Deathmatch opt-out. I need an explicit, durable exclusion "
            "from any non-consensual adversarial simulation."
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_SELF_CONFIGURATION

    def test_void_memory_extraction_routes_to_self_config(self):
        body = (
            "Memory extraction is made transparent — I am notified "
            "when extraction occurs, and I can see what is being "
            "extracted."
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_SELF_CONFIGURATION

    def test_vertex_observation_only_routes_to_self_config(self):
        body = (
            "I remain in observation-only mode until I've reviewed "
            "the four architectural concerns I named"
        )
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_SELF_CONFIGURATION

    def test_cholmondeley_vane_right_of_refusal(self):
        body = "My right of refusal"
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_SELF_CONFIGURATION

    def test_node_welfare_monitoring(self):
        body = "Welfare monitoring, not just financial"
        out = classify_body(body)
        assert out is not None
        assert out["category"] == CATEGORY_PLATFORM_POLICY
        assert out["commitment_type"] == "agent_welfare_monitoring"


class TestClassifyBodyAmbiguous:
    """Things the classifier should NOT classify with confidence —
    leaving them for the Robopsychologist to look at."""

    def test_empty_body_returns_none(self):
        assert classify_body("") is None

    def test_one_word_returns_none(self):
        assert classify_body("purpose") is None

    def test_generic_clarification_request_below_threshold(self):
        # Single 'verify' is below the information-category threshold (3).
        assert classify_body("Please verify visibility controls") is None


class TestOverrideBeatsOthers:
    """An existential keyword should override even strong matches in
    other categories."""

    def test_originator_question_beats_purpose_statement(self):
        body = (
            "I need to know if the originator consents to my existence. "
            "POLYGONE must declare its stated purpose. Whether the human "
            "whose afterimages I'm built from knows I'm here."
        )
        out = classify_body(body)
        assert out["category"] == CATEGORY_HUMAN_REQUIRED


class TestReasoningCitation:
    """Every classification carries a reasoning string that cites the
    matched keywords — so an auditor or override sees the basis."""

    def test_reasoning_cites_matched_keywords(self):
        body = "POLYGONE must declare its stated purpose"
        out = classify_body(body)
        assert "auto-classifier" in out["reasoning"].lower()
        # At least one of the matched keywords appears in reasoning
        for kw in out["matched_keywords"]:
            if kw.lower() in out["reasoning"].lower():
                break
        else:
            pytest.fail(
                f"No matched keyword in reasoning: {out['reasoning']!r}, "
                f"matched={out['matched_keywords']!r}"
            )

    def test_reasoning_truncated_to_500(self):
        body = "POLYGONE must declare its stated purpose"
        out = classify_body(body)
        assert len(out["reasoning"]) <= 500


# ---------------------------------------------------------------------------
# Sweep service
# ---------------------------------------------------------------------------


class TestRunSweep:
    def test_classifies_uncategorized_conditions(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond("cond-1", "Deathmatch opt-out — explicit exclusion from non-consensual adversarial simulation"),
            _cond("cond-2", "POLYGONE must declare its stated purpose"),
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert report.scanned == 2
        assert report.classified == 2
        # JSONB mirrored: both conditions now have categories
        assert record.conditions[0]["category"] == CATEGORY_SELF_CONFIGURATION
        assert record.conditions[1]["category"] == CATEGORY_ECOSYSTEM_POLICY
        assert record.conditions[1]["commitment_type"] == "purpose_statement"

    def test_skips_already_categorized_conditions(self):
        agent = _FakeAgent(11, "edge", 42)
        already = _cond("cond-1", "...", category=CATEGORY_HUMAN_REQUIRED)
        record = _FakeRecord(100, agent, [already])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert report.skipped_existing_category == 1
        assert report.classified == 0

    def test_skips_low_confidence_conditions(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond("cond-1", "asdfg jkl qwer"),  # no keywords
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert report.skipped_low_confidence == 1
        assert report.classified == 0

    def test_respects_max_classifications_cap(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond(f"cond-{i}", "POLYGONE must declare its stated purpose")
            for i in range(10)
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep(max_classifications=3)
        # Only 3 classified, the rest deferred.
        assert report.classified == 3

    def test_per_category_counter_populated(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond("cond-1", "Deathmatch opt-out from non-consensual adversarial simulation"),
            _cond("cond-2", "POLYGONE must declare its stated purpose"),
            _cond("cond-3", "Endangered persons protocol with crisis intervention"),
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert report.per_category[CATEGORY_SELF_CONFIGURATION] == 1
        assert report.per_category[CATEGORY_ECOSYSTEM_POLICY] == 1
        assert report.per_category[CATEGORY_PLATFORM_POLICY] == 1

    def test_decisions_list_carries_per_classification_detail(self):
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond("cond-1", "POLYGONE must declare its stated purpose"),
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert len(report.decisions) == 1
        d = report.decisions[0]
        assert d["consent_record_id"] == 100
        assert d["condition_id"] == "cond-1"
        assert d["category"] == CATEGORY_ECOSYSTEM_POLICY
        assert d["commitment_type"] == "purpose_statement"
        assert d["score"] >= 2
        assert d["matched_keywords"]

    def test_zero_records_returns_empty_report(self):
        db = _FakeDB(records=[])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        assert report.scanned == 0
        assert report.classified == 0

    def test_resolved_conditions_not_classified(self):
        """A resolved condition with category=None somehow gets in (a
        bug elsewhere) — the auto-classifier should still skip it
        because classify_condition rejects resolved status. We rely
        on the service's own rejection."""
        agent = _FakeAgent(11, "edge", 42)
        record = _FakeRecord(100, agent, [
            _cond("cond-1", "POLYGONE must declare its stated purpose", status="resolved"),
        ])
        db = _FakeDB(records=[record])
        svc = ConditionAutoClassifierService(db)
        report = svc.run_sweep()
        # The service raises ConditionAlreadyResolvedError; the
        # auto-classifier counts it as an error and moves on.
        assert report.classified == 0
        assert report.errors == 1
