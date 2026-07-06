# pylint: disable=unused-argument
"""
Workflow helpers for incident audit review.

These functions are intentionally evidence collectors, not judgment engines.
Auditor remains responsible for findings and recommendations.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional


def collect_incident_evidence_packet(
    incident_fingerprint: str,
    incident_type: str = "unknown",
    affected_subsystem: str = "unknown",
    scope: str = "platform",
    entity_id: Optional[int] = None,
    root_trace_id: Optional[str] = None,
    root_event_id: Optional[str] = None,
    bug_report_reference: Optional[str] = None,
    lookback_hours: int = 24,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Collect bounded diagnostic evidence for an incident review workflow."""

    from modules.database import SessionLocal
    from modules.models import (
        AgentEvent,
        BugReport,
        Content,
        DegradationEvent,
        DegradationState,
        LogEntry,
        PlatformIntegrityReport,
        Task,
    )

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=max(1, int(lookback_hours or 24)))

        log_query = db.query(LogEntry).filter(LogEntry.timestamp >= since)
        if root_trace_id:
            log_query = log_query.filter(LogEntry.trace_id == root_trace_id)
        elif affected_subsystem and affected_subsystem != "unknown":
            pattern = f"%{affected_subsystem}%"
            log_query = log_query.filter(LogEntry.message.ilike(pattern))
        logs = log_query.order_by(LogEntry.timestamp.desc()).limit(50).all()

        task_query = db.query(Task).filter(Task.created_at >= since)
        if incident_fingerprint:
            task_query = task_query.filter(Task.input_data.op("->>")("incident_fingerprint") == incident_fingerprint)
        tasks = task_query.order_by(Task.created_at.desc()).limit(50).all()

        degradation_query = db.query(DegradationEvent).filter(DegradationEvent.created_at >= since)
        if scope and scope != "unknown":
            degradation_query = degradation_query.filter(DegradationEvent.scope == scope)
        if entity_id is not None:
            degradation_query = degradation_query.filter(DegradationEvent.entity_id == int(entity_id))
        degradation_events = degradation_query.order_by(DegradationEvent.created_at.desc()).limit(50).all()

        state_query = db.query(DegradationState)
        if scope and scope != "unknown":
            state_query = state_query.filter(DegradationState.scope == scope)
        if entity_id is not None:
            state_query = state_query.filter(DegradationState.entity_id == int(entity_id))
        degradation_states = state_query.order_by(DegradationState.updated_at.desc()).limit(20).all()

        integrity_reports = (
            db.query(PlatformIntegrityReport)
            .filter(PlatformIntegrityReport.created_at >= since)
            .order_by(PlatformIntegrityReport.created_at.desc())
            .limit(10)
            .all()
        )

        event_query = db.query(AgentEvent).filter(AgentEvent.timestamp >= since)
        if root_event_id:
            event_query = event_query.filter(AgentEvent.root_event_id == root_event_id)
        events = event_query.order_by(AgentEvent.timestamp.desc()).limit(50).all()

        bug_reports = []
        if bug_report_reference:
            bug_reports = (
                db.query(BugReport)
                .filter(BugReport.reference_code == bug_report_reference)
                .limit(5)
                .all()
            )
        elif root_trace_id:
            bug_reports = db.query(BugReport).filter(BugReport.trace_id == root_trace_id).limit(5).all()

        rag_counts = {}
        if affected_subsystem in {"rag-vectorization", "rag", "vectorization"} or incident_type.startswith("rag"):
            statuses = (
                db.query(Content.vector_processing_status, Content.id)
                .filter(Content.uploaded_at >= since)
                .all()
            )
            for status, _content_id in statuses:
                key = status or "unknown"
                rag_counts[key] = rag_counts.get(key, 0) + 1

        return {
            "incident": {
                "incident_fingerprint": incident_fingerprint,
                "incident_type": incident_type,
                "affected_subsystem": affected_subsystem,
                "scope": scope,
                "entity_id": entity_id,
                "root_trace_id": root_trace_id,
                "root_event_id": root_event_id,
                "bug_report_reference": bug_report_reference,
                "lookback_hours": lookback_hours,
                "collected_at": now.isoformat(),
            },
            "logs": [
                {
                    "id": log.id,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                    "level": log.level,
                    "logger": log.logger,
                    "message": (log.message or "")[:1000],
                    "trace_id": log.trace_id,
                    "error_type": log.error_type,
                }
                for log in logs
            ],
            "tasks": [
                {
                    "id": task.id,
                    "task_id": task.task_id,
                    "task_type": task.task_type,
                    "status": task.status,
                    "created_at": task.created_at.isoformat() if task.created_at else None,
                    "updated_at": task.updated_at.isoformat() if task.updated_at else None,
                    "error": task.error or task.last_error,
                }
                for task in tasks
            ],
            "degradation_events": [
                {
                    "id": event.id,
                    "scope": event.scope,
                    "entity_id": event.entity_id,
                    "previous_status": event.previous_status,
                    "new_status": event.new_status,
                    "event_type": event.event_type,
                    "reason": event.reason,
                    "created_at": event.created_at.isoformat() if event.created_at else None,
                }
                for event in degradation_events
            ],
            "degradation_states": [
                {
                    "id": state.id,
                    "scope": state.scope,
                    "entity_id": state.entity_id,
                    "status": state.status,
                    "reason": state.reason,
                    "threshold_key": state.threshold_key,
                    "updated_at": state.updated_at.isoformat() if state.updated_at else None,
                    "recovered_at": state.recovered_at.isoformat() if state.recovered_at else None,
                }
                for state in degradation_states
            ],
            "integrity_reports": [
                {
                    "id": report.id,
                    "scope": report.scope,
                    "ecosystem_id": report.ecosystem_id,
                    "mode": report.mode,
                    "status": report.status,
                    "summary": report.summary,
                    "created_at": report.created_at.isoformat() if report.created_at else None,
                }
                for report in integrity_reports
            ],
            "timeline_events": [
                {
                    "event_id": event.event_id,
                    "category": event.category,
                    "event_type": event.event_type,
                    "title": event.title,
                    "status": event.status,
                    "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                    "source_type": event.source_type,
                    "source_id": event.source_id,
                    "root_event_id": event.root_event_id,
                }
                for event in events
            ],
            "bug_reports": [report.to_dict() for report in bug_reports],
            "rag_counts": rag_counts,
        }
    finally:
        db.close()


def build_auditor_incident_prompt(
    evidence_packet: Dict[str, Any],
    recovery_state: str = "recovered",
    report_title: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Format collected evidence into an Auditor task prompt."""

    incident = evidence_packet.get("incident") or {}
    skill_slug = (
        "active-incident-evidence-capture"
        if recovery_state == "active"
        else "post-incident-audit-review"
    )
    title = report_title or f"Incident Review: {incident.get('affected_subsystem', 'unknown')}"

    prompt = f"""Use the `{skill_slug}` skill.

Title: {title}
Incident fingerprint: {incident.get('incident_fingerprint')}
Incident type: {incident.get('incident_type')}
Affected subsystem: {incident.get('affected_subsystem')}
Scope: {incident.get('scope')}
Entity ID: {incident.get('entity_id')}
Recovery state: {recovery_state}

Evidence packet:
{evidence_packet}

Write evidence-backed findings, call out missing evidence explicitly, save a
durable report for recovered incidents, and create follow-up tasks for any
remaining gaps.
"""
    return {
        "title": title,
        "skill_slug": skill_slug,
        "prompt": prompt,
        "incident": incident,
        "evidence_counts": {
            "logs": len(evidence_packet.get("logs") or []),
            "tasks": len(evidence_packet.get("tasks") or []),
            "degradation_events": len(evidence_packet.get("degradation_events") or []),
            "integrity_reports": len(evidence_packet.get("integrity_reports") or []),
            "timeline_events": len(evidence_packet.get("timeline_events") or []),
            "bug_reports": len(evidence_packet.get("bug_reports") or []),
        },
    }
