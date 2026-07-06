"""
Reset-time agent exercise and audit reporting.

This service turns a reset into a bounded, observable exercise for seeded
agents. It deliberately uses existing task, conversation, MCP log, and report
tables so the harness can be enabled without schema churn.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, ReportGeneration, Task
from modules.services.task_service import DedupeStrategy, TaskService
from modules.tools.effective_tool_policy import (
    compute_effective_tool_policy,
    get_effective_job_assignments,
)

logger = logging.getLogger(__name__)

DEFAULT_MANIFEST_PATH = Path("imports/packages/platform/system/reset_agent_exercises.yaml")
RESET_EXERCISE_TASK_CATEGORY = "reset_agent_exercise"
RESET_EXERCISE_TASK_TYPE = "reset_agent_tool_exercise"
ACTIVE_TASK_STATUSES = {"pending", "scheduled", "queued", "running"}


@dataclass
class ScenarioResult:
    """Serializable result for one reset exercise scenario."""

    scenario_id: str
    title: str
    status: str
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None
    task_db_id: Optional[int] = None
    task_id: Optional[str] = None
    skip_reason: Optional[str] = None
    tool_policy: Optional[Dict[str, Any]] = None
    evidence: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "status": self.status,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "task_db_id": self.task_db_id,
            "task_id": self.task_id,
            "skip_reason": self.skip_reason,
            "tool_policy": self.tool_policy or {},
            "evidence": self.evidence or {},
            "error": self.error,
        }


def _env_enabled(name: str, default: str = "0") -> bool:
    return (os.getenv(name, default) or "").strip().lower() in {"1", "true", "yes", "on"}


def load_reset_agent_exercise_manifest(
    manifest_path: Path | str = DEFAULT_MANIFEST_PATH,
) -> Dict[str, Any]:
    """Load the reset exercise manifest from imports."""

    path = Path(manifest_path)
    if not path.exists():
        return {"version": 1, "defaults": {}, "scenarios": []}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Reset exercise manifest must be a mapping: {path}")
    scenarios = data.get("scenarios") or []
    if not isinstance(scenarios, list):
        raise ValueError(f"Reset exercise manifest scenarios must be a list: {path}")
    return data


def _find_ecosystem(db: Session, slug: str) -> Optional[Ecosystem]:
    return db.query(Ecosystem).filter(Ecosystem.slug == slug).first()


def _find_agent(db: Session, *, slug: str, ecosystem_id: int) -> Optional[Agent]:
    return (
        db.query(Agent)
        .filter(Agent.slug == slug, Agent.ecosystem_id == ecosystem_id)
        .first()
        or db.query(Agent).filter(Agent.slug == slug).first()
    )


def _job_assignment_summary(db: Session, agent: Agent) -> List[Dict[str, Any]]:
    from modules.models import JobInstall, JobRelease, JobTemplate

    out: List[Dict[str, Any]] = []
    for assignment in get_effective_job_assignments(db, agent):
        install = db.query(JobInstall).filter(JobInstall.id == assignment.job_install_id).first()
        release = db.query(JobRelease).filter(JobRelease.id == install.release_id).first() if install else None
        template = db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first() if release else None
        out.append(
            {
                "assignment_id": int(assignment.id),
                "assignee_type": assignment.assignee_type,
                "stack_order": int(assignment.stack_order or 0),
                "job_install_id": int(assignment.job_install_id),
                "job_slug": getattr(template, "slug", None),
                "job_name": getattr(template, "name", None),
            }
        )
    return out


def build_tool_policy_snapshot(
    db: Session,
    *,
    agent: Agent,
    target_ecosystem_id: int,
    scenario: Dict[str, Any],
) -> Dict[str, Any]:
    """Capture why an agent should see its reset exercise tools."""

    transient_conversation = type(
        "ResetAuditConversationContext",
        (),
        {
            "ecosystem_id": target_ecosystem_id,
            "conversation_metadata": {"source": "reset_agent_exercise"},
            "conversation_rules": {
                "tool_allowlist": list(scenario.get("required_tools") or []),
                "disable_native_tools": True,
            },
        },
    )()
    effective_tools, fallback_to_all = compute_effective_tool_policy(
        db,
        agent=agent,
        conversation=transient_conversation,
    )
    required_tools = [str(t).strip() for t in (scenario.get("required_tools") or []) if str(t).strip()]
    effective_set = set(effective_tools or [])
    missing_required = [tool for tool in required_tools if tool not in effective_set and "*" not in effective_set]
    return {
        "agent_id": int(agent.id),
        "agent_slug": agent.slug,
        "agent_home_ecosystem_id": int(agent.ecosystem_id),
        "target_ecosystem_id": int(target_ecosystem_id),
        "agent_is_platform_agent": bool(agent.is_platform_agent),
        "required_tools": required_tools,
        "effective_tool_count": len(effective_tools or []),
        "effective_tools_sample": list(effective_tools or [])[:80],
        "fallback_to_all": bool(fallback_to_all),
        "missing_required_tools": missing_required,
        "job_assignments": _job_assignment_summary(db, agent),
    }


def _scenario_message(scenario: Dict[str, Any], run_id: str) -> str:
    return f"""Use your available tools to complete this reset-time platform exercise.

Reset audit run ID: {run_id}
Scenario ID: {scenario.get("id")}
Scenario title: {scenario.get("title")}

Instructions:
{scenario.get("prompt") or "Run the reset exercise and report the result."}

Execution rules:
- Use only tools visible in this conversation.
- Do not fabricate tool output or artifact identifiers.
- If a provider, budget, circuit breaker, or missing structure blocks execution, report that exact blocker.
- End with a concise summary of actions taken, durable artifacts created, and remaining gaps.
"""


def _task_result_summary(task: Optional[Task]) -> Dict[str, Any]:
    if task is None:
        return {}
    raw_result = task.result
    parsed_result: Any = raw_result
    if isinstance(raw_result, str):
        try:
            parsed_result = json.loads(raw_result)
        except Exception:
            parsed_result = raw_result[:1000]
    return {
        "status": task.status,
        "result": parsed_result,
        "retry_count": int(task.retry_count or 0),
        "last_error": getattr(task, "last_error", None),
    }


def _collect_scenario_evidence(
    db: Session,
    *,
    run_id: str,
    scenario_id: str,
    ecosystem_id: int,
    agent_id: int,
    started_at: datetime,
) -> Dict[str, Any]:
    from sqlalchemy import or_

    from modules.models import (
        Campaign,
        CampaignActivity,
        CampaignArtifact,
        Conversation,
        InternalIssue,
        InternalProject,
        MCPToolCallLog,
        Message,
    )

    logs = (
        db.query(MCPToolCallLog)
        .filter(MCPToolCallLog.agent_id == agent_id)
        .filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
        .filter(MCPToolCallLog.timestamp >= started_at)
        .order_by(MCPToolCallLog.timestamp.asc())
        .all()
    )
    run_logs = []
    for log in logs:
        args = log.arguments if isinstance(log.arguments, dict) else {}
        audit = args.get("_reset_tool_audit") if isinstance(args.get("_reset_tool_audit"), dict) else {}
        if audit.get("run_id") == run_id and audit.get("scenario_id") == scenario_id:
            run_logs.append(log)

    issues = (
        db.query(InternalIssue)
        .join(InternalProject, InternalProject.id == InternalIssue.project_id)
        .filter(InternalProject.ecosystem_id == ecosystem_id)
        .filter(InternalIssue.created_at >= started_at - timedelta(seconds=2))
        .filter(InternalIssue.reporter_agent_id == agent_id)
        .order_by(InternalIssue.created_at.desc())
        .limit(10)
        .all()
    )
    campaign_activities = (
        db.query(CampaignActivity)
        .join(Campaign, Campaign.id == CampaignActivity.campaign_id)
        .filter(Campaign.ecosystem_id == ecosystem_id)
        .filter(CampaignActivity.created_at >= started_at - timedelta(seconds=2))
        .order_by(CampaignActivity.created_at.desc())
        .limit(10)
        .all()
    )
    campaign_artifacts = (
        db.query(CampaignArtifact)
        .join(Campaign, Campaign.id == CampaignArtifact.campaign_id)
        .filter(Campaign.ecosystem_id == ecosystem_id)
        .filter(CampaignArtifact.created_at >= started_at - timedelta(seconds=2))
        .order_by(CampaignArtifact.created_at.desc())
        .limit(10)
        .all()
    )
    messages = (
        db.query(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .filter(
            Conversation.agent_id == agent_id,
            Conversation.ecosystem_id == ecosystem_id,
            Message.created_at >= started_at,
            or_(
                Message.has_tool_calls.is_(True),
                Message.tool_usage_details.isnot(None),
            ),
        )
        .order_by(Message.created_at.desc())
        .limit(10)
        .all()
    )

    return {
        "mcp_tool_call_count": len(run_logs),
        "mcp_tool_calls": [
            {
                "id": int(log.id),
                "tool_name": log.tool_name,
                "success": bool(log.success),
                "duration_ms": log.duration_ms,
                "error_message": log.error_message,
            }
            for log in run_logs
        ],
        "project_issues": [
            {
                "id": int(issue.id),
                "identifier": issue.identifier,
                "title": issue.title,
                "status": issue.status,
            }
            for issue in issues
        ],
        "campaign_activity_count": len(campaign_activities),
        "campaign_artifact_count": len(campaign_artifacts),
        "message_tool_usage_count": sum(
            len(message.tool_usage_details or [])
            for message in messages
            if isinstance(message.tool_usage_details, list)
        ),
    }


def _expected_artifact_gaps(expected: Dict[str, Any], evidence: Dict[str, Any]) -> List[str]:
    gaps: List[str] = []
    if expected.get("tool_call_log") and int(evidence.get("mcp_tool_call_count") or 0) <= 0:
        gaps.append("tool_call_log")
    if expected.get("project_issue") and not evidence.get("project_issues"):
        gaps.append("project_issue")
    if expected.get("campaign_progress_or_artifact") and (
        int(evidence.get("campaign_activity_count") or 0) <= 0
        and int(evidence.get("campaign_artifact_count") or 0) <= 0
    ):
        gaps.append("campaign_progress_or_artifact")
    return gaps


def _classify_task_outcome(
    task: Optional[Task],
    evidence: Dict[str, Any],
    expected_artifacts: Optional[Dict[str, Any]] = None,
) -> tuple[str, Optional[str]]:
    if task is None:
        return "failed", "task_missing"
    status = (task.status or "").lower()
    result = _task_result_summary(task).get("result")
    if isinstance(result, dict) and result.get("skipped"):
        reason = str(result.get("skip_reason") or "skipped")
        return "skipped", reason
    gaps = _expected_artifact_gaps(expected_artifacts or {}, evidence)
    if gaps:
        evidence["expected_artifact_gaps"] = gaps
    if status in {"completed", "success", "done"}:
        if gaps:
            return "partial", "missing_expected_artifacts"
        return "passed", None
    if status in {"failed", "error"}:
        return "failed", str(getattr(task, "last_error", None) or "task_failed")
    if evidence.get("mcp_tool_call_count", 0) > 0:
        return "partial", "task_not_completed_but_tools_ran"
    return "pending", f"task_status_{status or 'unknown'}"


def _format_markdown_report(report: Dict[str, Any]) -> str:
    lines = [
        "# Reset Agent Tool Audit",
        "",
        f"- Run ID: `{report.get('run_id')}`",
        f"- Status: `{report.get('status')}`",
        f"- Started: `{report.get('started_at')}`",
        f"- Finished: `{report.get('finished_at')}`",
        f"- Scenarios: {report.get('scenario_count', 0)}",
        f"- Passed: {report.get('passed_count', 0)}",
        f"- Partial: {report.get('partial_count', 0)}",
        f"- Skipped: {report.get('skipped_count', 0)}",
        f"- Failed: {report.get('failed_count', 0)}",
        "",
        "## Scenario Results",
        "",
    ]
    for scenario in report.get("scenarios", []):
        lines.extend(
            [
                f"### {scenario.get('scenario_id')}",
                "",
                f"- Status: `{scenario.get('status')}`",
                f"- Agent ID: `{scenario.get('agent_id')}`",
                f"- Ecosystem ID: `{scenario.get('ecosystem_id')}`",
                f"- Task: `{scenario.get('task_id') or scenario.get('task_db_id')}`",
            ]
        )
        if scenario.get("skip_reason"):
            lines.append(f"- Skip reason: `{scenario.get('skip_reason')}`")
        evidence = scenario.get("evidence") or {}
        lines.append(f"- MCP tool calls: {evidence.get('mcp_tool_call_count', 0)}")
        if evidence.get("project_issues"):
            issue_refs = ", ".join(
                str(issue.get("identifier") or issue.get("id"))
                for issue in evidence.get("project_issues", [])[:5]
            )
            lines.append(f"- Project issues: {issue_refs}")
        lines.append(f"- Campaign activities: {evidence.get('campaign_activity_count', 0)}")
        lines.append(f"- Campaign artifacts: {evidence.get('campaign_artifact_count', 0)}")
        policy = scenario.get("tool_policy") or {}
        missing = policy.get("missing_required_tools") or []
        if missing:
            lines.append(f"- Missing required tools: {', '.join(missing)}")
        lines.append("")
    return "\n".join(lines)


def _persist_report(db: Session, report: Dict[str, Any]) -> Optional[int]:
    from modules.constants import ADMIN_ECOSYSTEM_ID

    started = datetime.fromisoformat(report["started_at"])
    finished = datetime.fromisoformat(report["finished_at"])
    markdown = _format_markdown_report(report)
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    row = ReportGeneration(
        ecosystem_id=int(admin_ecosystem.id if admin_ecosystem else ADMIN_ECOSYSTEM_ID),
        report_type="reset_agent_tool_audit",
        report_slug=f"reset-agent-tool-audit-{report['run_id']}",
        period_start=started,
        period_end=finished,
        generation_trigger="seed_reset",
        config_snapshot={
            "manifest_version": report.get("manifest_version"),
            "run_id": report.get("run_id"),
        },
        metrics_summary={
            "status": report.get("status"),
            "scenario_count": report.get("scenario_count"),
            "passed_count": report.get("passed_count"),
            "partial_count": report.get("partial_count"),
            "skipped_count": report.get("skipped_count"),
            "failed_count": report.get("failed_count"),
        },
        status="completed",
        markdown_content=markdown,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return int(row.id)


def run_reset_agent_exercises(
    db: Session,
    *,
    manifest_path: Path | str = DEFAULT_MANIFEST_PATH,
    enabled: Optional[bool] = None,
    wait_timeout_seconds: Optional[int] = None,
    poll_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Run reset exercise scenarios and persist a compact audit report."""

    if enabled is None:
        enabled = _env_enabled("RESET_AGENT_EXERCISE_ENABLED", "0")
    if not enabled:
        return {"success": True, "enabled": False, "skipped": True, "reason": "RESET_AGENT_EXERCISE_ENABLED not set"}

    manifest = load_reset_agent_exercise_manifest(manifest_path)
    defaults = manifest.get("defaults") or {}
    scenarios = [
        scenario
        for scenario in (manifest.get("scenarios") or [])
        if isinstance(scenario, dict) and scenario.get("id") and scenario.get("enabled", defaults.get("enabled", True))
    ]
    run_id = f"reset-audit-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
    started_at = datetime.now(timezone.utc)
    wait_timeout_seconds = int(
        wait_timeout_seconds
        if wait_timeout_seconds is not None
        else os.getenv("RESET_AGENT_EXERCISE_TIMEOUT_SECONDS", defaults.get("timeout_seconds", 600))
    )
    poll_seconds = int(
        poll_seconds
        if poll_seconds is not None
        else os.getenv("RESET_AGENT_EXERCISE_POLL_SECONDS", "10")
    )

    results: List[ScenarioResult] = []
    task_ids: List[int] = []
    task_started_at: Dict[int, datetime] = {}

    for scenario in scenarios:
        scenario_id = str(scenario.get("id"))
        title = str(scenario.get("title") or scenario_id)
        ecosystem = _find_ecosystem(db, str(scenario.get("ecosystem_slug") or "admin"))
        if not ecosystem:
            results.append(ScenarioResult(scenario_id, title, "skipped", skip_reason="missing_ecosystem"))
            continue
        agent = _find_agent(db, slug=str(scenario.get("agent_slug")), ecosystem_id=int(ecosystem.id))
        if not agent:
            results.append(ScenarioResult(scenario_id, title, "skipped", ecosystem_id=int(ecosystem.id), skip_reason="missing_agent"))
            continue

        policy_snapshot = build_tool_policy_snapshot(
            db,
            agent=agent,
            target_ecosystem_id=int(ecosystem.id),
            scenario=scenario,
        )
        audit_context = {
            "run_id": run_id,
            "scenario_id": scenario_id,
            "scenario_title": title,
            "source": "reset_agent_exercise",
            "expected_artifacts": scenario.get("expected_artifacts") or {},
            "tool_policy": policy_snapshot,
        }
        task_input = {
            "agent_id": int(agent.id),
            "target_agent_id": int(agent.id),
            "message": _scenario_message(scenario, run_id),
            "conversation_type": "agent-task",
            "task_type": str(scenario.get("task_type") or RESET_EXERCISE_TASK_TYPE),
            "target_ecosystem_id": int(ecosystem.id),
            "tool_allowlist": list(scenario.get("required_tools") or []),
            "max_iterations": int(scenario.get("max_iterations", defaults.get("max_iterations", 3))),
            "disable_native_tools": bool(scenario.get("disable_native_tools", defaults.get("disable_native_tools", True))),
            "reset_tool_audit_context": audit_context,
        }
        task_result = TaskService(db).create_task(
            task_type=str(scenario.get("task_type") or RESET_EXERCISE_TASK_TYPE),
            dedupe_strategy=DedupeStrategy.NONE,
            ecosystem_id=int(ecosystem.id),
            created_by="reset_agent_exercise_service",
            description=title,
            target_agent_id=int(agent.id),
            function_name="execute_agent_task",
            function_params={"target_agent_id": int(agent.id), "task_type": str(scenario.get("task_type") or RESET_EXERCISE_TASK_TYPE)},
            input_data=task_input,
            task_category=RESET_EXERCISE_TASK_CATEGORY,
            provider="internal",
            action_type="reset_agent_exercise",
            priority=str(scenario.get("priority") or "normal"),
            max_retries=0,
            retry_delay=60,
            execution_timeout=int(scenario.get("execution_timeout", 900)),
            scheduled_for=datetime.now(timezone.utc),
            task_metadata={
                "run_id": run_id,
                "scenario_id": scenario_id,
                "reset_tool_audit": True,
                "target_ecosystem_id": int(ecosystem.id),
                "policy_snapshot": policy_snapshot,
            },
            force=True,
        )
        task = task_result.task
        if task is None:
            results.append(
                ScenarioResult(
                    scenario_id,
                    title,
                    "failed",
                    ecosystem_id=int(ecosystem.id),
                    agent_id=int(agent.id),
                    tool_policy=policy_snapshot,
                    error=task_result.skip_reason or "task_create_failed",
                )
            )
            continue
        task_ids.append(int(task.id))
        task_started_at[int(task.id)] = datetime.now(timezone.utc)
        results.append(
            ScenarioResult(
                scenario_id,
                title,
                "pending",
                ecosystem_id=int(ecosystem.id),
                agent_id=int(agent.id),
                task_db_id=int(task.id),
                task_id=task.task_id,
                tool_policy=policy_snapshot,
            )
        )

    deadline = time.monotonic() + max(0, wait_timeout_seconds)
    while task_ids and time.monotonic() < deadline:
        db.expire_all()
        active_count = (
            db.query(Task)
            .filter(Task.id.in_(task_ids))
            .filter(Task.status.in_(ACTIVE_TASK_STATUSES))
            .count()
        )
        if active_count == 0:
            break
        time.sleep(max(1, poll_seconds))

    result_by_task_id = {result.task_db_id: result for result in results if result.task_db_id}
    scenario_by_id = {str(scenario.get("id")): scenario for scenario in scenarios}
    for task_id in task_ids:
        task = db.query(Task).filter(Task.id == task_id).first()
        result = result_by_task_id.get(task_id)
        if not result:
            continue
        evidence = _collect_scenario_evidence(
            db,
            run_id=run_id,
            scenario_id=result.scenario_id,
            ecosystem_id=int(result.ecosystem_id or 1),
            agent_id=int(result.agent_id or 0),
            started_at=task_started_at.get(task_id, started_at),
        )
        evidence["task"] = _task_result_summary(task)
        scenario = scenario_by_id.get(result.scenario_id) or {}
        status, reason = _classify_task_outcome(
            task,
            evidence,
            scenario.get("expected_artifacts") or {},
        )
        result.status = status
        result.skip_reason = reason
        result.evidence = evidence

    scenario_dicts = [result.to_dict() for result in results]
    counts = {
        "passed_count": sum(1 for item in scenario_dicts if item["status"] == "passed"),
        "partial_count": sum(1 for item in scenario_dicts if item["status"] == "partial"),
        "skipped_count": sum(1 for item in scenario_dicts if item["status"] == "skipped"),
        "failed_count": sum(1 for item in scenario_dicts if item["status"] == "failed"),
    }
    status = "pass"
    if counts["failed_count"] > 0:
        status = "fail"
    elif counts["partial_count"] > 0 or counts["skipped_count"] > 0:
        status = "warn"

    report = {
        "success": status != "fail",
        "enabled": True,
        "run_id": run_id,
        "status": status,
        "manifest_version": manifest.get("version"),
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "scenario_count": len(scenario_dicts),
        **counts,
        "scenarios": scenario_dicts,
    }
    try:
        report["report_generation_id"] = _persist_report(db, report)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to persist reset agent exercise report: %s", exc, exc_info=True)
        report["report_persist_error"] = str(exc)
    return report
