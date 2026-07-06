"""
Platform Diagnostics API

Goal: provide a single, RBAC-gated endpoint that surfaces "key stack element" health
without forcing humans to grep container logs.

This endpoint is intentionally:
- safe: no secrets / no raw credentials
- fast: lightweight DB queries + best-effort checks
- actionable: points to the exact invariant that is failing
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
import sqlalchemy as sa

from modules.api.auth import get_current_superuser
from modules.database import get_db
from modules.models import Ecosystem, User, UserEcosystemMembership

router = APIRouter(prefix="/platform", tags=["platform"])


def _norm_email(email: str) -> str:
    return (email or "").strip().lower()


@router.get("/diagnostics")
def platform_diagnostics(
    request: Request,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Superuser-only diagnostics snapshot.

    Includes:
    - Auth/session truth
    - Admin ecosystem presence + membership truth
    - Seed invariants (legacy email existence, bootstrap email status)
    - DB health (sanitized)
    - Periodic Celery task health (best-effort)
    """

    now = datetime.now(timezone.utc)

    # --- basic session context ---
    ecosystem_header = request.headers.get("X-Ecosystem-ID")
    out: Dict[str, Any] = {
        "success": True,
        "server_time_utc": now.isoformat(),
        "viewer": {
            "user_id": getattr(user, "id", None),
            "email": getattr(user, "email", None),
            "is_superuser": bool(getattr(user, "is_superuser", False)),
        },
        "request_context": {
            "ecosystem_header": ecosystem_header,
        },
        "seed_invariants": {},
        "database_health": {},
        "celery_periodic_health": {},
        "sso": {},
        "summaries": {},
    }

    # --- ecosystems/users/memberships ---
    admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    admin_eco_id = getattr(admin_eco, "id", None) if admin_eco else None
    out["seed_invariants"]["admin_ecosystem_exists"] = bool(admin_eco)
    out["seed_invariants"]["admin_ecosystem_id"] = int(admin_eco_id) if admin_eco_id is not None else None

    # Membership truth for viewer (useful when debugging 403s)
    viewer_memberships = (
        db.query(UserEcosystemMembership)
        .filter(UserEcosystemMembership.user_id == user.id)
        .all()
    )
    out["viewer"]["membership_count"] = len(viewer_memberships)
    out["viewer"]["ecosystem_ids"] = [int(m.ecosystem_id) for m in viewer_memberships]
    if admin_eco_id is not None:
        viewer_admin_role = (
            db.query(UserEcosystemMembership.role)
            .filter(UserEcosystemMembership.user_id == user.id, UserEcosystemMembership.ecosystem_id == admin_eco_id)
            .scalar()
        )
        out["viewer"]["admin_role"] = viewer_admin_role

    # --- seed invariants / legacy user presence ---
    legacy_email = "webstravaganza@gmail.com"
    legacy_user = (
        db.query(User)
        .filter(sa.func.lower(sa.func.trim(User.email)) == _norm_email(legacy_email))
        .first()
    )
    out["seed_invariants"]["legacy_user_present"] = bool(legacy_user)
    out["seed_invariants"]["legacy_user"] = (
        {
            "user_id": int(getattr(legacy_user, "id", 0)),
            "email": getattr(legacy_user, "email", None),
            "username": getattr(legacy_user, "username", None),
            "is_superuser": bool(getattr(legacy_user, "is_superuser", False)),
            "is_active": bool(getattr(legacy_user, "is_active", True)),
        }
        if legacy_user
        else None
    )

    # Bootstrap superadmin status (optional but recommended)
    bootstrap_emails_raw = (os.getenv("BOOTSTRAP_SUPERADMIN_EMAILS") or "").strip()
    bootstrap_emails = sorted({_norm_email(e) for e in bootstrap_emails_raw.split(",") if _norm_email(e)})
    out["seed_invariants"]["bootstrap_superadmin_emails"] = bootstrap_emails
    bootstrap_status: List[Dict[str, Any]] = []
    for e in bootstrap_emails:
        u = db.query(User).filter(sa.func.lower(sa.func.trim(User.email)) == e).first()
        if not u:
            bootstrap_status.append({"email": e, "present": False})
            continue
        mem_admin = None
        if admin_eco_id is not None:
            mem_admin = (
                db.query(UserEcosystemMembership.role)
                .filter(UserEcosystemMembership.user_id == u.id, UserEcosystemMembership.ecosystem_id == admin_eco_id)
                .scalar()
            )
        bootstrap_status.append(
            {
                "email": e,
                "present": True,
                "user_id": int(getattr(u, "id", 0)),
                "is_superuser": bool(getattr(u, "is_superuser", False)),
                "admin_role": mem_admin,
                "membership_count": int(
                    db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == u.id).count()
                ),
            }
        )
    out["seed_invariants"]["bootstrap_status"] = bootstrap_status

    # --- database health (sanitized) ---
    try:
        from modules.database_health import DatabaseHealthCheck

        engine = db.get_bind()
        checker = DatabaseHealthCheck(engine)
        raw = checker.perform_full_health_check(strict_mode=False)
        if isinstance(raw, dict):
            # Ensure we don't leak connection strings
            out["database_health"] = {
                "healthy": bool(raw.get("healthy", False)),
                "summary": raw.get("summary"),
                "checks": raw.get("checks", {}),
            }
        else:
            out["database_health"] = {"healthy": False, "summary": "Unexpected health output", "checks": {}}
    except Exception as e:
        out["database_health"] = {"healthy": False, "summary": f"Database health check failed: {e}", "checks": {}}

    # --- celery periodic health (best-effort) ---
    try:
        from modules.models import PeriodicTaskHealth
        from modules.celery_app import celery_app

        schedule = dict(getattr(celery_app.conf, "beat_schedule", {}) or {})
        beat_task_names: List[str] = []
        for v in schedule.values():
            try:
                task_name = str((v or {}).get("task") or "").strip()
                if task_name:
                    beat_task_names.append(task_name)
            except Exception:
                continue
        beat_task_names = sorted(set(beat_task_names))

        table_available = True
        rows_by_name: Dict[str, Any] = {}
        try:
            q = db.query(PeriodicTaskHealth)
            if beat_task_names:
                q = q.filter(PeriodicTaskHealth.task_name.in_(beat_task_names))
            rows = q.all()
            rows_by_name = {r.task_name: r for r in rows}
        except Exception:
            table_available = False
            rows_by_name = {}

        tasks_out: List[Dict[str, Any]] = []
        for name in beat_task_names:
            r = rows_by_name.get(name)
            tasks_out.append(
                {
                    "task_name": name,
                    "last_status": getattr(r, "last_status", None) if r else None,
                    "last_task_id": getattr(r, "last_task_id", None) if r else None,
                    "last_runtime_ms": getattr(r, "last_runtime_ms", None) if r else None,
                    "last_success_at": getattr(r, "last_success_at", None).isoformat() if (r and getattr(r, "last_success_at", None)) else None,
                    "last_failure_at": getattr(r, "last_failure_at", None).isoformat() if (r and getattr(r, "last_failure_at", None)) else None,
                    "last_exception_type": getattr(r, "last_exception_type", None) if r else None,
                    "last_error": (getattr(r, "last_error", None) or None)[:500] if (r and getattr(r, "last_error", None)) else None,
                }
            )

        out["celery_periodic_health"] = {
            "success": True,
            "table_available": table_available,
            "beat_task_count": len(beat_task_names),
            "tasks": tasks_out,
        }
    except Exception as e:
        out["celery_periodic_health"] = {"success": False, "error": str(e)}

    # --- summarization health (best-effort) ---
    try:
        from modules.models import Content, Summary

        # Documents: vector-complete content without a non-draft summary.
        vector_complete_q = (
            db.query(Content)
            .filter(
                Content.ecosystem_id == int(admin_eco_id) if admin_eco_id is not None else Content.ecosystem_id.isnot(None),  # noqa: E711
                Content.vector_processing_status.in_(["completed", "ready_for_chat"]),
            )
        )
        # Count missing summaries without doing expensive joins.
        # (We keep this approximate and lightweight; exact drilldowns belong in the Content UI.)
        doc_missing = 0
        sample_missing: List[Dict[str, Any]] = []
        rows = vector_complete_q.order_by(Content.uploaded_at.desc()).limit(200).all()
        for c in rows:
            has_summary = (
                db.query(Summary.id)
                .filter(
                    Summary.ecosystem_id == int(getattr(c, "ecosystem_id", 0) or 0),
                    Summary.subject_type == "document",
                    Summary.subject_id == int(c.id),
                    Summary.status.notin_(["draft", "archived"]),
                )
                .first()
                is not None
            )
            if not has_summary:
                doc_missing += 1
                if len(sample_missing) < 10:
                    sample_missing.append(
                        {
                            "content_id": int(c.id),
                            "filename": getattr(c, "filename", None),
                            "vector_processing_status": getattr(c, "vector_processing_status", None),
                            "vector_collection_id": getattr(c, "vector_collection_id", None),
                            "uploaded_at": getattr(c, "uploaded_at", None).isoformat() if getattr(c, "uploaded_at", None) else None,
                        }
                    )

        out["summaries"] = {
            "success": True,
            "vector_complete_documents_scanned": int(len(rows)),
            "vector_complete_documents_missing_summary_in_sample": int(doc_missing),
            "missing_summary_examples": sample_missing,
            "notes": [
                "Document summaries are created by the summarization workflow after RAG vectorization.",
                "If missing summaries persist, verify Celery worker/beat health and queues, then run the backfill trigger endpoint.",
            ],
        }
    except Exception as e:
        out["summaries"] = {"success": False, "error": str(e)}

    # --- SSO config status (sanitized) ---
    try:
        from modules.models import OAuthProviderConfig

        google_cfg = (
            db.query(OAuthProviderConfig)
            .filter(OAuthProviderConfig.provider_name == "google", OAuthProviderConfig.is_active == True)
            .order_by(OAuthProviderConfig.id.asc())
            .first()
        )
        out["sso"]["google_active"] = bool(google_cfg)
        out["sso"]["google_redirect_uri_template"] = getattr(google_cfg, "redirect_uri_template", None) if google_cfg else None
        out["sso"]["google_client_id_present"] = bool(getattr(google_cfg, "client_id", None)) if google_cfg else False
    except Exception as e:
        out["sso"] = {"error": str(e)}

    # --- Voice infrastructure health ---
    out["voice_infrastructure"] = {}
    try:
        from modules.voice.resilience import VoiceCircuitBreaker
        from modules.services.voice_sidecar_client import SidecarMetrics

        # Circuit breaker states
        circuit_states = VoiceCircuitBreaker.get_all_states()
        out["voice_infrastructure"]["circuit_breakers"] = {
            name: {
                "state": state.get("state", "unknown"),
                "failure_count": state.get("failure_count", 0),
                "last_error": (state.get("last_error") or "")[:200] if state.get("last_error") else None,
                "healthy": state.get("state") == "closed",
            }
            for name, state in circuit_states.items()
        }

        # Overall circuit health
        all_closed = all(
            s.get("state") == "closed"
            for s in circuit_states.values()
        ) if circuit_states else True
        out["voice_infrastructure"]["all_circuits_healthy"] = all_closed

        # Sidecar metrics (if available)
        try:
            sidecar_metrics = SidecarMetrics.get_instance().get_all_metrics()
            out["voice_infrastructure"]["sidecar_metrics"] = {
                "uptime_seconds": sidecar_metrics.get("uptime_seconds", 0),
                "operations": {
                    op: {
                        "total_calls": data.get("total_calls", 0),
                        "success_rate": round(data.get("success_rate", 0), 1),
                        "avg_latency_ms": data.get("latency", {}).get("avg_ms"),
                        "p95_latency_ms": data.get("latency", {}).get("p95_ms"),
                    }
                    for op, data in sidecar_metrics.get("operations", {}).items()
                }
            }
        except Exception:
            out["voice_infrastructure"]["sidecar_metrics"] = None

        # Environment variable checks (presence only, not values)
        voice_env_status = {
            "VOICE_SIDECAR_JWT_SECRET": bool(os.getenv("VOICE_SIDECAR_JWT_SECRET")),
            "VOICE_SIDECAR_URL": bool(os.getenv("VOICE_SIDECAR_URL")),
            "LIVEKIT_API_KEY": bool(os.getenv("LIVEKIT_API_KEY")),
            "LIVEKIT_API_SECRET": bool(os.getenv("LIVEKIT_API_SECRET")),
            "ELEVENLABS_API_KEY": bool(os.getenv("ELEVENLABS_API_KEY")),
            "DEEPGRAM_API_KEY": bool(os.getenv("DEEPGRAM_API_KEY")),
        }
        out["voice_infrastructure"]["env_vars_configured"] = voice_env_status
        out["voice_infrastructure"]["all_required_env_vars"] = all([
            voice_env_status["VOICE_SIDECAR_JWT_SECRET"],
            voice_env_status["LIVEKIT_API_KEY"],
            voice_env_status["LIVEKIT_API_SECRET"],
        ])

    except Exception as e:
        out["voice_infrastructure"] = {"error": str(e)}

    return out


@router.get("/triage")
def system_triage(
    request: Request,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    hours_back: int = 24,
    error_limit: int = 50,
    activity_limit: int = 20,
    include_stats: bool = True,
    include_errors: bool = True,
    include_activity: bool = True,
    include_health: bool = True,
    include_integrity: bool = True,
) -> Dict[str, Any]:
    """
    Comprehensive system triage snapshot.

    Collects recent activity, errors, and health status across all components.
    Designed for quick diagnosis of system issues.

    Args:
        ecosystem_id: Optional filter to single ecosystem (None = platform-wide)
        hours_back: How far back to look for recent activity (default: 24)
        error_limit: Maximum errors to include (default: 50)
        activity_limit: Maximum items per activity category (default: 20)
        include_*: Toggle individual sections

    Returns:
        Comprehensive triage snapshot with:
        - System stats (entity counts)
        - Recent errors (grouped by category, type, logger)
        - Recent activity (conversations, content, workflows, tool calls)
        - Health status (Celery, MCP servers, vector providers)
        - Integrity summary (latest check results)
    """
    from modules.services.triage_service import TriageService

    service = TriageService(db, ecosystem_id=ecosystem_id)
    snapshot = service.generate_snapshot(
        include_stats=include_stats,
        include_errors=include_errors,
        include_activity=include_activity,
        include_health=include_health,
        include_integrity=include_integrity,
        error_limit=error_limit,
        activity_limit=activity_limit,
        hours_back=hours_back,
    )

    return snapshot


@router.post("/triage/export")
def export_triage(
    request: Request,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    hours_back: int = 24,
    format: str = "json",
) -> Dict[str, Any]:
    """
    Export triage snapshot to diagnostic exports storage.

    Saves the triage snapshot to logs/diagnostic_exports/ for later retrieval.
    Useful for capturing system state at a specific point in time.
    """
    from modules.services.triage_service import TriageService
    from modules.services.diagnostic_export_service import DiagnosticExportService

    # Generate snapshot
    service = TriageService(db, ecosystem_id=ecosystem_id)
    snapshot = service.generate_snapshot(hours_back=hours_back)

    # Save to diagnostic exports
    export_service = DiagnosticExportService(db)

    if format == "markdown":
        content = _triage_to_markdown(snapshot)
        export_format = "markdown"
    else:
        import json
        content = json.dumps(snapshot, indent=2, default=str)
        export_format = "json"

    export_record = export_service.save_export(
        export_type="triage",
        format=export_format,
        content=content,
        scope="ecosystem" if ecosystem_id else "platform",
        ecosystem_id=ecosystem_id,
        user_id=user.id if user else None,
        filters_applied={
            "hours_back": hours_back,
            "generated_at": snapshot["metadata"]["generated_at"],
        },
        summary=snapshot.get("summary"),
    )

    return {
        "success": True,
        "export_id": export_record.id,
        "file_path": export_record.file_path,
        "format": export_format,
    }


def _triage_to_markdown(snapshot: Dict[str, Any]) -> str:
    """Convert triage snapshot to markdown format."""
    lines = [
        "# System Triage Report",
        "",
        f"**Generated:** {snapshot['metadata'].get('generated_at', 'Unknown')}",
        f"**Scope:** {snapshot['metadata'].get('scope', 'Unknown')}",
        f"**Hours Back:** {snapshot['metadata'].get('hours_back', 24)}",
        "",
        "---",
        "",
    ]

    # Summary
    summary = snapshot.get("summary", {})
    lines.extend([
        "## Summary",
        "",
        f"- **Error Count:** {summary.get('error_count', 0)}",
        f"- **Has Critical Errors:** {summary.get('has_critical_errors', False)}",
        f"- **Health Issues:** {len(summary.get('health_issues', []))}",
        "",
    ])

    if summary.get("health_issues"):
        lines.append("### Health Issues")
        for issue in summary["health_issues"]:
            lines.append(f"- {issue}")
        lines.append("")

    # Stats
    if "stats" in snapshot.get("sections", {}):
        stats = snapshot["sections"]["stats"]
        lines.extend([
            "## System Stats",
            "",
            "### Entities",
            f"- Ecosystems: {stats.get('entities', {}).get('ecosystems', 0)}",
            f"- Users: {stats.get('entities', {}).get('users', 0)}",
            f"- Agents: {stats.get('entities', {}).get('agents', 0)}",
            "",
            "### Engagement",
            f"- Conversations: {stats.get('engagement', {}).get('conversations', 0)}",
            f"- Messages: {stats.get('engagement', {}).get('messages', 0)}",
            "",
            "### Content",
            f"- Documents: {stats.get('content', {}).get('documents', 0)}",
            "",
            "### Automation",
            f"- Workflows: {stats.get('automation', {}).get('workflows', 0)}",
            f"- Workflow Runs: {stats.get('automation', {}).get('workflow_runs', 0)}",
            f"- Tool Calls: {stats.get('automation', {}).get('tool_calls', 0)}",
            "",
        ])

    # Errors
    if "errors" in snapshot.get("sections", {}):
        errors = snapshot["sections"]["errors"]
        lines.extend([
            "## Recent Errors",
            "",
            f"**Total Errors (last {snapshot['metadata'].get('hours_back', 24)}h):** {errors.get('total_count', 0)}",
            "",
        ])

        if errors.get("by_category"):
            lines.append("### By Category")
            for cat, count in errors["by_category"].items():
                lines.append(f"- {cat}: {count}")
            lines.append("")

        if errors.get("by_error_type"):
            lines.append("### By Error Type")
            for etype, count in errors["by_error_type"].items():
                lines.append(f"- {etype}: {count}")
            lines.append("")

        if errors.get("errors_with_traceback"):
            lines.append("### Errors with Tracebacks")
            for err in errors["errors_with_traceback"][:5]:
                lines.extend([
                    "",
                    f"#### {err.get('error_type', 'Unknown')} at {err.get('timestamp', 'Unknown')}",
                    f"**Logger:** {err.get('logger', 'Unknown')}",
                    f"**Message:** {err.get('message', 'No message')}",
                    "",
                    "```",
                    err.get("traceback", "No traceback")[:2000],
                    "```",
                    "",
                ])

    # Activity
    if "activity" in snapshot.get("sections", {}):
        activity = snapshot["sections"]["activity"]
        lines.extend([
            "## Recent Activity",
            "",
            f"### Conversations ({len(activity.get('conversations', []))})",
        ])
        for conv in activity.get("conversations", [])[:5]:
            lines.append(f"- ID {conv['id']}: Agent {conv.get('agent_id')}, {conv.get('message_count', 0)} messages")
        lines.append("")

        if activity.get("tool_call_summary"):
            tcs = activity["tool_call_summary"]
            lines.extend([
                "### Tool Calls",
                f"- Successful: {tcs.get('successful', 0)}",
                f"- Failed: {tcs.get('failed', 0)}",
                "",
            ])

    # Health
    if "health" in snapshot.get("sections", {}):
        health = snapshot["sections"]["health"]
        lines.extend([
            "## Health Status",
            "",
        ])

        if health.get("celery_tasks"):
            lines.append("### Celery Tasks")
            for task in health["celery_tasks"]:
                status = "OK" if task.get("last_status") == "success" else "FAIL"
                lines.append(f"- [{status}] {task['task_name']}")
            lines.append("")

    lines.append("---")
    lines.append(f"*Generated in {snapshot['metadata'].get('generation_time_ms', 0)}ms*")

    return "\n".join(lines)


@router.get("/comprehensive-report")
def comprehensive_system_report(
    request: Request,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    hours_back: int = 24,
    integrity_mode: str = "light",
    sections: Optional[str] = None,
    compact: bool = False,
) -> Dict[str, Any]:
    """
    Generate comprehensive system health and operations report.

    This is the unified diagnostic endpoint that combines:
    - Infrastructure health (database, Redis, Celery, ChromaDB)
    - Entity counts and seeded data verification
    - Activity analysis and throughput metrics
    - Error analysis with trends and patterns
    - Task processing health and stuck detection
    - Workflow execution status and performance
    - MCP tool success rates and failure analysis
    - System integrity checks (30+ automated checks)
    - System capacity metrics (CPU, memory, disk)

    Use this for:
    - Production health diagnostics
    - Dashboard system status
    - Identifying performance bottlenecks
    - Comprehensive status reports

    Args:
        ecosystem_id: Filter to specific ecosystem (None = platform-wide)
        hours_back: Hours of history to analyze (default: 24)
        integrity_mode: "light" (fast, DB-only) or "deep" (includes external checks)
        sections: Comma-separated list of sections to include:
            summary,infrastructure,entities,activity,errors,tasks,
            workflows,mcp,content,integrity,logs,capacity
            If None, includes all sections.
        compact: If True, reduces detail level for faster response

    Returns:
        Comprehensive report with overall status, health score, detailed sections,
        critical issues, warnings, and recommendations.
    """
    from modules.services.comprehensive_system_report import (
        ComprehensiveSystemReportService,
        ReportSection,
    )

    service = ComprehensiveSystemReportService(db, ecosystem_id)

    # Parse section strings to enum values
    report_sections = None
    if sections:
        section_map = {s.value: s for s in ReportSection}
        section_list = [s.strip() for s in sections.split(",") if s.strip()]
        report_sections = [
            section_map[s] for s in section_list if s in section_map
        ]

    # Generate report
    report = service.generate_report(
        sections=report_sections,
        hours_back=hours_back,
        include_log_details=not compact,
        include_activity_details=not compact,
        integrity_mode=integrity_mode,
    )

    return report.to_dict()


@router.get("/comprehensive-report/formatted")
def comprehensive_system_report_formatted(
    request: Request,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    hours_back: int = 24,
    integrity_mode: str = "light",
    compact: bool = False,
) -> Dict[str, Any]:
    """
    Generate comprehensive report and return both JSON and formatted text.

    Same as /comprehensive-report but also includes a pre-formatted text version
    suitable for display in logs or terminals.
    """
    from modules.services.comprehensive_system_report import (
        ComprehensiveSystemReportService,
        format_report_for_cli,
    )

    service = ComprehensiveSystemReportService(db, ecosystem_id)

    report = service.generate_report(
        hours_back=hours_back,
        include_log_details=not compact,
        include_activity_details=not compact,
        integrity_mode=integrity_mode,
    )

    return {
        "report": report.to_dict(),
        "formatted_text": format_report_for_cli(report),
    }


@router.post("/summaries/backfill")
def trigger_summary_backfill(
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    document_limit: int = 25,
    conversation_limit: int = 25,
) -> Dict[str, Any]:
    """
    Superuser-only: enqueue summary bootstrap tasks immediately.

    This is a manual accelerator for environments where summaries are lagging.
    """
    from modules.tasks.summary_bootstrap_tasks import (
        bootstrap_pending_document_summaries,
        bootstrap_pending_conversation_summaries,
    )

    eco = int(ecosystem_id) if ecosystem_id is not None else None
    doc_lim = max(1, min(int(document_limit or 0), 200))
    conv_lim = max(1, min(int(conversation_limit or 0), 200))

    doc_async = bootstrap_pending_document_summaries.delay(ecosystem_id=eco, limit=doc_lim)
    conv_async = bootstrap_pending_conversation_summaries.delay(ecosystem_id=eco, limit=conv_lim)

    return {
        "success": True,
        "ecosystem_id": eco,
        "document_task_id": doc_async.id,
        "conversation_task_id": conv_async.id,
        "document_limit": doc_lim,
        "conversation_limit": conv_lim,
    }


