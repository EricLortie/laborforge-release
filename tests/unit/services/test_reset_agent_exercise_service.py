from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from modules.services import reset_agent_exercise_service as service


def test_load_reset_agent_exercise_manifest(tmp_path: Path):
    manifest = tmp_path / "reset_agent_exercises.yaml"
    manifest.write_text(
        """
version: 1
defaults:
  enabled: true
scenarios:
  - id: example
    agent_slug: auditor
    ecosystem_slug: admin
    required_tools:
      - list_projects
""",
        encoding="utf-8",
    )

    loaded = service.load_reset_agent_exercise_manifest(manifest)

    assert loaded["version"] == 1
    assert loaded["scenarios"][0]["id"] == "example"
    assert loaded["scenarios"][0]["required_tools"] == ["list_projects"]


def test_build_tool_policy_snapshot_marks_missing_required_tools(monkeypatch):
    agent = SimpleNamespace(
        id=11,
        slug="auditor",
        ecosystem_id=1,
        is_platform_agent=True,
    )
    monkeypatch.setattr(
        service,
        "compute_effective_tool_policy",
        lambda _db, *, agent, conversation: (["list_projects", "create_issue"], False),
    )
    monkeypatch.setattr(service, "_job_assignment_summary", lambda _db, _agent: [])

    snapshot = service.build_tool_policy_snapshot(
        SimpleNamespace(),
        agent=agent,
        target_ecosystem_id=2,
        scenario={"required_tools": ["list_projects", "log_progress"]},
    )

    assert snapshot["target_ecosystem_id"] == 2
    assert snapshot["agent_is_platform_agent"] is True
    assert snapshot["missing_required_tools"] == ["log_progress"]


def test_expected_artifact_gaps_cover_pm_and_tool_logs():
    gaps = service._expected_artifact_gaps(  # pylint: disable=protected-access
        {
            "tool_call_log": True,
            "project_issue": True,
            "campaign_progress_or_artifact": True,
        },
        {
            "mcp_tool_call_count": 0,
            "project_issues": [],
            "campaign_activity_count": 0,
            "campaign_artifact_count": 0,
        },
    )

    assert gaps == ["tool_call_log", "project_issue", "campaign_progress_or_artifact"]


def test_classify_completed_task_with_missing_artifacts_as_partial():
    task = SimpleNamespace(status="completed", result=None, retry_count=0, last_error=None)
    evidence = {
        "mcp_tool_call_count": 1,
        "project_issues": [],
        "campaign_activity_count": 0,
        "campaign_artifact_count": 0,
    }

    status, reason = service._classify_task_outcome(  # pylint: disable=protected-access
        task,
        evidence,
        {"project_issue": True},
    )

    assert status == "partial"
    assert reason == "missing_expected_artifacts"
    assert evidence["expected_artifact_gaps"] == ["project_issue"]


def test_collect_scenario_evidence_joins_conversation_not_message_agent_id(monkeypatch):
    """Message has no agent_id; evidence must join through Conversation."""

    class _Query:
        def __init__(self):
            self.filters = []
            self.joins = []

        def join(self, model, onclause):
            self.joins.append((model, onclause))
            return self

        def filter(self, *args):
            self.filters.extend(args)
            return self

        def order_by(self, *_args):
            return self

        def limit(self, *_args):
            return self

        def all(self):
            return []

    message_query = _Query()

    class _DB:
        def query(self, model):
            from modules.models import Message

            if model is Message:
                return message_query
            return _Query()

    evidence = service._collect_scenario_evidence(  # pylint: disable=protected-access
        _DB(),
        run_id="reset-audit-test",
        scenario_id="pm",
        ecosystem_id=1,
        agent_id=11,
        started_at=datetime.now(timezone.utc),
    )

    assert evidence["mcp_tool_call_count"] == 0
    assert message_query.joins
    join_model, _onclause = message_query.joins[0]
    assert join_model.__name__ == "Conversation"

def test_format_report_contains_core_counts():
    now = datetime.now(timezone.utc).isoformat()
    report = {
        "run_id": "reset-audit-test",
        "status": "warn",
        "started_at": now,
        "finished_at": now,
        "scenario_count": 1,
        "passed_count": 0,
        "partial_count": 1,
        "skipped_count": 0,
        "failed_count": 0,
        "scenarios": [
            {
                "scenario_id": "pm",
                "status": "partial",
                "agent_id": 11,
                "ecosystem_id": 1,
                "task_id": "task",
                "evidence": {
                    "mcp_tool_call_count": 1,
                    "project_issues": [{"identifier": "LF-1"}],
                    "campaign_activity_count": 1,
                    "campaign_artifact_count": 0,
                },
                "tool_policy": {"missing_required_tools": []},
            }
        ],
    }

    markdown = service._format_markdown_report(report)  # pylint: disable=protected-access

    assert "Reset Agent Tool Audit" in markdown
    assert "reset-audit-test" in markdown
    assert "LF-1" in markdown
