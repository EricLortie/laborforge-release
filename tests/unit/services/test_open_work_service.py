"""Unit tests for OpenWorkService — the unified "my open work" surface (C1).

Covers the normalization shape of each per-mechanism collector (so a renamed
field is caught), plus aggregation + urgency sort. The cross-model queries
themselves are exercised live; here the DB + EngagementService are mocked.
"""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.open_work_service import OpenWorkService, _iso

UTC = timezone.utc


def _svc(db=None):
    return OpenWorkService(db or MagicMock(), ecosystem_id=1)


class TestIso:
    def test_passthrough_str(self):
        assert _iso("2026-06-15T00:00:00+00:00") == "2026-06-15T00:00:00+00:00"

    def test_datetime(self):
        dt = datetime(2026, 6, 15, 9, 0, tzinfo=UTC)
        assert _iso(dt) == dt.isoformat()

    def test_date(self):
        assert _iso(date(2026, 6, 15)) == "2026-06-15"

    def test_none(self):
        assert _iso(None) is None


class TestSort:
    def test_dated_before_undated_soonest_first(self):
        items = [
            {"deadline_at": None, "title": "c"},
            {"deadline_at": "2026-06-20", "title": "b"},
            {"deadline_at": "2026-06-10", "title": "a"},
        ]
        out = OpenWorkService._sort(items)
        assert [i["title"] for i in out] == ["a", "b", "c"]


class TestAggregation:
    def test_list_for_agent_merges_all_mechanisms_and_sorts(self):
        svc = _svc()
        svc._engagements = lambda agent_id: [{"kind": "engagement", "deadline_at": "2026-06-12", "title": "eng"}]
        svc._self_followups = lambda agent_id: [{"kind": "self_followup", "deadline_at": "2026-06-10", "title": "task"}]
        svc._assigned_issues = lambda agent_id: [{"kind": "issue", "deadline_at": None, "title": "issue"}]
        svc._lead_campaigns = lambda agent_id: [{"kind": "campaign", "deadline_at": "2026-06-11", "title": "camp"}]

        out = svc.list_for_agent(agent_id=9)

        # all four mechanisms present, urgency-sorted, undated last
        assert [i["title"] for i in out] == ["task", "camp", "eng", "issue"]


class TestCollectorShapes:
    def test_self_followup_normalization(self):
        db = MagicMock()
        t = SimpleNamespace(
            task_id="t1", description="refresh the piece",
            scheduled_for=datetime(2026, 6, 15, 9, 0, tzinfo=UTC), next_run=None, status="scheduled",
        )
        db.query.return_value.filter.return_value.all.return_value = [t]

        assert _svc(db)._self_followups(9) == [{
            "kind": "self_followup", "mechanism": "task", "id": "t1",
            "title": "refresh the piece", "waiting_on": "schedule",
            "deadline_at": t.scheduled_for.isoformat(), "status": "scheduled",
            "tool": "schedule_self_followup",
        }]

    def test_assigned_issue_normalization(self):
        db = MagicMock()
        issue = SimpleNamespace(identifier="LF-3", id=3, title="Fix banner", due_date=date(2026, 6, 18), status="todo")
        db.query.return_value.join.return_value.join.return_value.filter.return_value.all.return_value = [issue]

        out = _svc(db)._assigned_issues(9)
        assert out[0]["kind"] == "issue"
        assert out[0]["id"] == "LF-3"
        assert out[0]["title"] == "Fix banner"
        assert out[0]["deadline_at"] == "2026-06-18"
        assert out[0]["tool"] == "update_issue"

    def test_lead_campaign_normalization(self):
        db = MagicMock()
        camp = SimpleNamespace(id=5, name="Launch", status="active", target_end_date=None)
        db.query.return_value.filter.return_value.all.return_value = [camp]

        assert _svc(db)._lead_campaigns(9) == [{
            "kind": "campaign", "mechanism": "campaign", "id": 5, "title": "Launch",
            "waiting_on": "phase", "deadline_at": None, "status": "active",
            "tool": "advance_campaign",
        }]

    def test_engagement_normalization(self):
        svc = _svc(MagicMock())
        with patch("modules.services.engagement_service.EngagementService") as ES:
            ES.return_value.list_open.return_value = [
                {"engagement_id": 7, "ask": {"title": "Approve About-Eric"}, "deadline_at": "2026-06-19", "status": "awaiting"}
            ]
            out = svc._engagements(9)

        assert out[0] == {
            "kind": "engagement", "mechanism": "engagement", "id": 7,
            "title": "Approve About-Eric", "waiting_on": "human",
            "deadline_at": "2026-06-19", "status": "awaiting", "tool": "resolve_engagement",
        }
        ES.return_value.list_open.assert_called_once_with(agent_id=9)
