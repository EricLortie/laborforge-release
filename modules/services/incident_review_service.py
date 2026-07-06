# pylint: disable=broad-exception-caught
"""
Incident review signal service.

Turns recovery/degradation/integrity/bug-report signals into deduped Auditor
review work while reusing existing task, notification, bug-report, and timeline
correlation primitives.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Ecosystem, Task, User
from modules.services.task_service import DedupeStrategy, TaskService

logger = logging.getLogger(__name__)

INCIDENT_REVIEW_TASK_TYPE = "incident_audit_review"
ACTIVE_INCIDENT_TASK_TYPE = "active_incident_evidence_capture"
INCIDENT_REVIEW_TASK_CATEGORY = "incident_review"
DEFAULT_REVIEW_COOLDOWN_MINUTES = 12 * 60
INCIDENT_PROJECT_TRACKING_TOOL_ALLOWLIST = [
    "list_projects",
    "list_issues",
    "create_issue",
    "update_issue",
    "transition_issue",
    "add_issue_comment",
]
INCIDENT_CAMPAIGN_TRACKING_TOOL_ALLOWLIST = [
    "list_campaigns",
    "get_campaign",
    "create_campaign",
    "log_progress",
    "create_artifact",
]
INCIDENT_REVIEW_TOOL_ALLOWLIST = [
    "create_document_file",
    "save_report",
    "author_document_workflow",
    "save_agent_memory",
    "create_agent_task",
    *INCIDENT_PROJECT_TRACKING_TOOL_ALLOWLIST,
    *INCIDENT_CAMPAIGN_TRACKING_TOOL_ALLOWLIST,
]
ACTIVE_INCIDENT_TOOL_ALLOWLIST = [
    "platform_debug_snapshot",
    "platform_debug_triage",
    "platform_logs_query",
    "platform_integrity_latest",
    "get_recent_logs",
    "integrity_report",
    "get_degradation_status",
    "get_degradation_history",
    "get_degradation_events",
    "list_agent_tasks",
    "get_task_status",
    *INCIDENT_REVIEW_TOOL_ALLOWLIST,
]


@dataclass
class IncidentReviewSignal:
    """Normalized input used to create or dedupe Auditor incident-review work."""

    incident_type: str
    affected_subsystem: str
    scope: str = "platform"
    entity_id: Optional[int] = None
    recovery_state: str = "recovered"
    severity: str = "medium"
    title: Optional[str] = None
    summary: Optional[str] = None
    source_type: Optional[str] = None
    source_id: Optional[int] = None
    root_trace_id: Optional[str] = None
    root_event_id: Optional[str] = None
    bug_report_reference: Optional[str] = None
    evidence: Dict[str, Any] = field(default_factory=dict)
    created_by: str = "incident_review_service"
    cooldown_minutes: int = DEFAULT_REVIEW_COOLDOWN_MINUTES
    notify: bool = True
    force: bool = False


def build_incident_fingerprint(
    *,
    incident_type: str,
    affected_subsystem: str,
    scope: str = "platform",
    entity_id: Optional[int] = None,
    recovery_state: str = "recovered",
    root_trace_id: Optional[str] = None,
    root_event_id: Optional[str] = None,
    bug_report_reference: Optional[str] = None,
    time_bucket: Optional[str] = None,
) -> str:
    """Build a stable incident fingerprint from existing correlation keys."""

    anchor = root_trace_id or root_event_id or bug_report_reference or ""
    if not time_bucket:
        time_bucket = datetime.now(timezone.utc).strftime("%Y%m%d")

    parts = {
        "incident_type": (incident_type or "unknown").strip().lower(),
        "affected_subsystem": (affected_subsystem or "unknown").strip().lower(),
        "scope": (scope or "platform").strip().lower(),
        "entity_id": str(entity_id) if entity_id is not None else "",
        "recovery_state": (recovery_state or "unknown").strip().lower(),
        "anchor": anchor.strip().lower(),
        "time_bucket": time_bucket,
    }
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"incident:{parts['incident_type']}:{parts['affected_subsystem']}:{digest}"


def _find_admin_ecosystem(db: Session) -> Optional[Ecosystem]:
    return (
        db.query(Ecosystem)
        .filter(Ecosystem.slug == "admin")
        .first()
        or db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    )


def _find_auditor_agent(db: Session, admin_ecosystem_id: int) -> Optional[Agent]:
    # admin auditor -> admin system cascade -> primary-agent fallback (solo
    # installs review incidents on the one agent that exists).
    from modules.services.entity_management.agent_service import AgentService

    return AgentService(db, ecosystem_id=admin_ecosystem_id).resolve_role_agent("auditor")


def _resolve_signal_target_ecosystem_id(
    db: Session,
    signal: IncidentReviewSignal,
    admin_ecosystem_id: int,
) -> int:
    """Resolve where tenant-scoped incident tools should execute.

    Auditor is an admin/system agent, but project and campaign tools are
    tenant-scoped. Keep platform-wide incidents in admin; route ecosystem,
    agent, and MCP-instance incidents to the affected tenant when that tenant
    can be resolved.
    """

    candidates = []
    evidence = signal.evidence or {}
    for key in ("target_ecosystem_id", "ecosystem_id"):
        value = evidence.get(key)
        if value is not None:
            candidates.append(value)

    if (signal.scope or "").lower() == "ecosystem" and signal.entity_id is not None:
        candidates.append(signal.entity_id)

    if (signal.scope or "").lower() == "agent" and signal.entity_id is not None:
        try:
            agent = db.query(Agent).filter(Agent.id == int(signal.entity_id)).first()
            if agent and agent.ecosystem_id:
                candidates.append(agent.ecosystem_id)
        except Exception:
            pass

    if (signal.scope or "").lower() == "mcp_instance" and signal.entity_id is not None:
        try:
            from modules.models import MCPServerInstance

            instance = (
                db.query(MCPServerInstance)
                .filter(MCPServerInstance.id == int(signal.entity_id))
                .first()
            )
            if instance and instance.ecosystem_id:
                candidates.append(instance.ecosystem_id)
        except Exception:
            pass

    for candidate in candidates:
        try:
            ecosystem_id = int(candidate)
        except (TypeError, ValueError):
            continue
        if db.query(Ecosystem.id).filter(Ecosystem.id == ecosystem_id).first():
            return ecosystem_id

    return int(admin_ecosystem_id)


def _severity_to_priority(severity: str, recovery_state: str) -> str:
    severity = (severity or "").lower()
    recovery_state = (recovery_state or "").lower()
    if recovery_state == "active" or severity in {"critical", "high"}:
        return "high"
    if severity in {"low", "info"}:
        return "low"
    return "normal"


def _task_message(signal: IncidentReviewSignal, incident_fingerprint: str) -> str:
    skill_slug = (
        "active-incident-evidence-capture"
        if signal.recovery_state == "active"
        else "post-incident-audit-review"
    )
    report_title = signal.title or f"Incident Review: {signal.affected_subsystem}"
    return f"""Use the `{skill_slug}` skill to review this incident signal.

Incident fingerprint: {incident_fingerprint}
Incident type: {signal.incident_type}
Affected subsystem: {signal.affected_subsystem}
Scope: {signal.scope}
Entity ID: {signal.entity_id}
Target ecosystem ID: {(signal.evidence or {}).get("target_ecosystem_id", "n/a")}
Recovery state: {signal.recovery_state}
Severity: {signal.severity}
Root trace ID: {signal.root_trace_id or "n/a"}
Root event ID: {signal.root_event_id or "n/a"}
Bug report reference: {signal.bug_report_reference or "n/a"}

Summary:
{signal.summary or "No summary provided."}

Evidence packet:
{json.dumps(signal.evidence or {}, indent=2, sort_keys=True, default=str)}

Primary evidence:
- If `evidence_packet` is present, treat it as the platform-collected source of truth.
- Use additional diagnostic tools only to fill a specific gap, not to repeat the whole collection pass.

Expected output:
- Capture cited evidence.
- Distinguish automated recovery from manual/operator intervention.
- Create follow-up tasks for unresolved or systemic gaps.
- Save durable audit memory.
- Save an authored report titled "{report_title}" when this is a recovered or recurring incident.
- When project or campaign tools are available, use them as the durable coordination layer:
  create project issues for concrete remediation work and log campaign progress or artifacts
  for incident-response workstreams that span phases, agents, or follow-up sessions.

Execution discipline:
- Perform one focused evidence pass before drafting. Do not loop on the same failed or empty tool result.
- If a diagnostic tool rejects a filter or returns no data, cite that limitation and continue with the remaining evidence.
- Keep the final report concise and operationally useful.
- Do not leave actionable remediation only in the report text when structured issue or campaign tracking is available.
"""


def _emit_incident_timeline_event(
    db: Session,
    *,
    signal: IncidentReviewSignal,
    incident_fingerprint: str,
    task: Optional[Task],
) -> None:
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        admin_ecosystem = _find_admin_ecosystem(db)
        ecosystem_id = int(
            getattr(task, "ecosystem_id", None)
            or (signal.evidence or {}).get("target_ecosystem_id")
            or (admin_ecosystem.id if admin_ecosystem else ADMIN_ECOSYSTEM_ID)
        )
        event_type = (
            "incident_review_task_created"
            if task is not None
            else "incident_review_signal_deduped"
        )
        emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=getattr(task, "target_agent_id", None) if task else None,
            title=signal.title or f"Incident review: {signal.affected_subsystem}",
            summary=signal.summary,
            source_type=signal.source_type or "incident_signal",
            source_id=signal.source_id,
            root_event_id=signal.root_event_id,
            metadata={
                "incident_fingerprint": incident_fingerprint,
                "incident_type": signal.incident_type,
                "affected_subsystem": signal.affected_subsystem,
                "scope": signal.scope,
                "entity_id": signal.entity_id,
                "recovery_state": signal.recovery_state,
                "severity": signal.severity,
                "root_trace_id": signal.root_trace_id,
                "bug_report_reference": signal.bug_report_reference,
                "task_id": getattr(task, "task_id", None) if task else None,
            },
            status="completed",
            db=db,
        )
    except Exception as exc:
        logger.debug("Failed to emit incident timeline event: %s", exc)


async def _notify_superusers_async(
    db: Session,
    *,
    ecosystem_id: int,
    signal: IncidentReviewSignal,
    incident_fingerprint: str,
    task: Optional[Task],
) -> None:
    from modules.services.notification_service import NotificationService

    service = NotificationService(db, ecosystem_id)
    users = db.query(User).filter(User.is_superuser == True, User.is_active == True).limit(10).all()
    for user in users:
        await service.create_notification(
            user_id=int(user.id),
            notification_type="incident_review",
            title=signal.title or f"Incident review: {signal.affected_subsystem}",
            message=signal.summary or f"Auditor review signal created for {signal.affected_subsystem}.",
            data={
                "incident_fingerprint": incident_fingerprint,
                "task_id": getattr(task, "task_id", None) if task else None,
                "task_db_id": getattr(task, "id", None) if task else None,
                "recovery_state": signal.recovery_state,
                "severity": signal.severity,
            },
            priority=_severity_to_priority(signal.severity, signal.recovery_state),
            group_key=f"incident_review:{signal.affected_subsystem}:{signal.scope}",
            dedupe_key=incident_fingerprint,
            collapse_window_s=max(300, signal.cooldown_minutes * 60),
        )


def _notify_superusers(
    db: Session,
    *,
    ecosystem_id: int,
    signal: IncidentReviewSignal,
    incident_fingerprint: str,
    task: Optional[Task],
) -> None:
    try:
        asyncio.run(
            _notify_superusers_async(
                db,
                ecosystem_id=ecosystem_id,
                signal=signal,
                incident_fingerprint=incident_fingerprint,
                task=task,
            )
        )
    except RuntimeError:
        logger.debug("Skipping incident notification because an event loop is already running")
    except Exception as exc:
        logger.debug("Failed to create incident review notification: %s", exc)


def create_incident_review_signal(db: Session, signal: IncidentReviewSignal) -> Dict[str, Any]:
    """Create or dedupe an Auditor task for a normalized incident signal."""

    admin_ecosystem = _find_admin_ecosystem(db)
    if not admin_ecosystem:
        return {"success": False, "error": "admin ecosystem not found"}

    auditor = _find_auditor_agent(db, int(admin_ecosystem.id))
    if not auditor:
        return {"success": False, "error": "auditor agent not found"}
    target_ecosystem_id = _resolve_signal_target_ecosystem_id(
        db,
        signal,
        int(admin_ecosystem.id),
    )

    incident_fingerprint = build_incident_fingerprint(
        incident_type=signal.incident_type,
        affected_subsystem=signal.affected_subsystem,
        scope=signal.scope,
        entity_id=signal.entity_id,
        recovery_state=signal.recovery_state,
        root_trace_id=signal.root_trace_id,
        root_event_id=signal.root_event_id,
        bug_report_reference=signal.bug_report_reference,
    )
    task_type = (
        ACTIVE_INCIDENT_TASK_TYPE
        if signal.recovery_state == "active"
        else INCIDENT_REVIEW_TASK_TYPE
    )
    priority = _severity_to_priority(signal.severity, signal.recovery_state)
    evidence = dict(signal.evidence or {})
    evidence["target_ecosystem_id"] = target_ecosystem_id
    evidence["auditor_ecosystem_id"] = int(admin_ecosystem.id)
    if "evidence_packet" not in evidence:
        try:
            from modules.workflows.helpers.incident_review import collect_incident_evidence_packet

            evidence["evidence_packet"] = collect_incident_evidence_packet(
                db=db,
                incident_fingerprint=incident_fingerprint,
                incident_type=signal.incident_type,
                affected_subsystem=signal.affected_subsystem,
                scope=signal.scope,
                entity_id=signal.entity_id,
                recovery_state=signal.recovery_state,
                root_trace_id=signal.root_trace_id,
                root_event_id=signal.root_event_id,
                bug_report_reference=signal.bug_report_reference,
                lookback_hours=24,
            )
        except Exception as exc:
            logger.warning("Failed to collect incident evidence packet: %s", exc)
            evidence["evidence_packet_error"] = str(exc)
    signal.evidence = evidence
    tool_allowlist = (
        ACTIVE_INCIDENT_TOOL_ALLOWLIST
        if signal.recovery_state == "active"
        else INCIDENT_REVIEW_TOOL_ALLOWLIST
    )
    task_input = {
        "agent_id": int(auditor.id),
        "target_agent_id": int(auditor.id),
        "message": _task_message(signal, incident_fingerprint),
        "conversation_type": "agent-task",
        "task_type": task_type,
        "incident_fingerprint": incident_fingerprint,
        "incident_type": signal.incident_type,
        "affected_subsystem": signal.affected_subsystem,
        "scope": signal.scope,
        "entity_id": signal.entity_id,
        "target_ecosystem_id": target_ecosystem_id,
        "auditor_ecosystem_id": int(admin_ecosystem.id),
        "recovery_state": signal.recovery_state,
        "severity": signal.severity,
        "root_trace_id": signal.root_trace_id,
        "root_event_id": signal.root_event_id,
        "bug_report_reference": signal.bug_report_reference,
        "source_type": signal.source_type,
        "source_id": signal.source_id,
        "evidence": evidence,
        # Keep incident review execution focused. Auditor has a very broad job
        # stack; this task-specific allowlist prevents schema overload while
        # preserving every tool required by the seeded audit skills.
        "tool_allowlist": tool_allowlist,
        "max_iterations": 4,
        "disable_native_tools": True,
    }
    task_result = TaskService(db).create_task(
        task_type=task_type,
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["incident_fingerprint", "recovery_state"],
        cooldown_minutes=max(0, int(signal.cooldown_minutes)),
        check_completed_in_window=True,
        ecosystem_id=target_ecosystem_id,
        created_by=signal.created_by,
        description=signal.title or f"Auditor review: {signal.affected_subsystem}",
        target_agent_id=int(auditor.id),
        function_name="execute_agent_task",
        function_params={"target_agent_id": int(auditor.id), "task_type": task_type},
        input_data=task_input,
        task_category=INCIDENT_REVIEW_TASK_CATEGORY,
        provider="internal",
        action_type="incident_review",
        priority=priority,
        max_retries=1,
        retry_delay=300,
        execution_timeout=1800,
        task_metadata={
            "incident_fingerprint": incident_fingerprint,
            "dedupe_key": incident_fingerprint,
            "source_type": signal.source_type,
            "source_id": signal.source_id,
            "target_ecosystem_id": target_ecosystem_id,
            "auditor_ecosystem_id": int(admin_ecosystem.id),
        },
        force=signal.force,
    )

    task = task_result.task
    _emit_incident_timeline_event(
        db,
        signal=signal,
        incident_fingerprint=incident_fingerprint,
        task=task if task_result.created else None,
    )
    if signal.notify:
        _notify_superusers(
            db,
            ecosystem_id=target_ecosystem_id,
            signal=signal,
            incident_fingerprint=incident_fingerprint,
            task=task,
        )

    return {
        "success": task_result.task is not None,
        "created": task_result.created,
        "skip_reason": task_result.skip_reason,
        "incident_fingerprint": incident_fingerprint,
        "task_id": task.task_id if task else None,
        "task_db_id": task.id if task else None,
        "auditor_agent_id": int(auditor.id),
    }


def create_bug_report_incident_review(db: Session, bug_report_id: int) -> Dict[str, Any]:
    """Correlate a bug report into the incident review signal path."""
    from modules.models import BugReport

    report = db.query(BugReport).filter(BugReport.id == bug_report_id).first()
    if not report:
        return {"success": False, "error": "bug report not found"}

    severity = report.severity or "medium"
    affected = report.affected_component or report.category or "bug-report"
    return create_incident_review_signal(
        db,
        IncidentReviewSignal(
            incident_type="bug_report_correlated",
            affected_subsystem=affected,
            scope="ecosystem" if report.ecosystem_id else "platform",
            entity_id=report.ecosystem_id,
            recovery_state="active" if report.status not in {"resolved", "closed"} else "recovered",
            severity=severity,
            title=f"Bug report review: {report.reference_code}",
            summary=report.agent_summary or report.what_happened,
            source_type="bug_report",
            source_id=int(report.id),
            root_trace_id=report.trace_id,
            bug_report_reference=report.reference_code,
            evidence={
                "bug_report_id": report.id,
                "reference_code": report.reference_code,
                "status": report.status,
                "url": report.url,
                "session_id": report.session_id,
                "conversation_id": report.conversation_id,
                "has_screenshot": bool(report.screenshot_path),
                "api_error_count": len(report.api_errors or []),
                "console_error_count": len(report.console_errors or []),
                "agent_action_items": report.agent_action_items or [],
            },
            created_by="bug_report_tasks",
        ),
    )
