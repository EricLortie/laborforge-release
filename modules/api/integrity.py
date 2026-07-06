from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.internal_auth import verify_internal_jwt_with_scope
from modules.database import get_db
from modules.models import Agent, PlatformIntegrityReport, Task, User, MCPServerDefinition, MCPServerInstance, MCPDiscoveredTool, Conversation, Message, AgentMCPPermission, Ecosystem
from modules.services.platform_integrity_service import PlatformIntegrityService
from modules.utils.api_base_url import get_api_base_url

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrity", tags=["integrity"])


class IntegrityRunRequest(BaseModel):
    scope: str = Field("platform", description="platform|ecosystem")
    mode: str = Field("light", description="light|deep")
    ecosystem_id: Optional[int] = Field(None, description="Required when scope='ecosystem'")


def _require_platform_superuser(user: User) -> None:
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform integrity requires superuser privileges")


def _require_dev_superadmin(user: User, ecosystem_id: int) -> None:
    """
    Dev-only diagnostics are powerful (filesystem + migrations). Keep them behind:
    - ENVIRONMENT=development
    - superuser
    - ecosystem_id == 1 (admin ecosystem)
    """
    if (os.getenv("ENVIRONMENT") or "").strip().lower() != "development":
        # Don't advertise in non-dev environments.
        raise HTTPException(status_code=404, detail="Not found")
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")
    if int(ecosystem_id) != 1:
        raise HTTPException(status_code=403, detail="Dev diagnostics must be run from the admin ecosystem (ID 1)")


class DevDiagnosticRunRequest(BaseModel):
    kind: str = Field(..., pattern="^(migration_integrity|python_syntax_integrity|python_symbol_index)$")


@router.post("/dev-diagnostics/run")
def run_dev_diagnostic(
    body: DevDiagnosticRunRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Dev-only: enqueue a background diagnostic run and return a Task id for polling.
    """
    _require_dev_superadmin(user, ecosystem_id)

    from datetime import datetime, timezone
    from modules.tasks.dev_diagnostics_tasks import (
        run_migration_integrity,
        run_python_syntax_integrity,
        export_python_symbol_index,
    )
    from modules.services.task_service import TaskService, DedupeStrategy

    now = datetime.now(timezone.utc)

    service = TaskService(db)
    result = service.create_task(
        task_type="system",
        dedupe_strategy=DedupeStrategy.NONE,  # Allow concurrent diagnostics
        ecosystem_id=int(ecosystem_id),
        created_by="user",
        created_by_user_id=user.id,
        provider="system",
        action_type="dev_diagnostic",
        description=f"Dev diagnostic: {body.kind}",
        input_data={"kind": body.kind},
        scheduled_for=now,
        # Externally executed by dedicated Celery tasks below (not scheduler-routed).
        status="running",
        priority="normal",
        task_category="maintenance",
        function_name=None,
        function_params={},
        max_retries=0,
        retry_delay=0,
        execution_timeout=1800,
    )

    if not result.created or not result.task:
        raise HTTPException(status_code=500, detail=f"Failed to create task: {result.skip_reason}")

    task = result.task

    # Dispatch a dedicated Celery task for this diagnostic.
    if body.kind == "migration_integrity":
        async_res = run_migration_integrity.apply_async(args=[task.task_id], queue="low_priority")
    elif body.kind == "python_syntax_integrity":
        async_res = run_python_syntax_integrity.apply_async(args=[task.task_id], queue="low_priority")
    elif body.kind == "python_symbol_index":
        async_res = export_python_symbol_index.apply_async(args=[task.task_id], queue="low_priority")
    else:
        raise HTTPException(status_code=400, detail="Unknown diagnostic kind")

    task.celery_task_id = async_res.id
    db.commit()

    return {"success": True, "task_id": task.task_id, "celery_task_id": task.celery_task_id, "status": task.status}


@router.get("/dev-diagnostics/tasks/{task_id}")
def get_dev_diagnostic_task(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_dev_superadmin(user, ecosystem_id)
    t = db.query(Task).filter(Task.task_id == task_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    if int(t.ecosystem_id or 0) != int(ecosystem_id):
        raise HTTPException(status_code=403, detail="Task ecosystem mismatch")
    return {
        "task_id": t.task_id,
        "status": t.status,
        "description": t.description,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        "error": t.error,
        "result": t.result,
        "tool_results": t.tool_results or {},
    }


@router.get("/dev-diagnostics/history")
def list_dev_diagnostic_tasks(
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Dev-only: list recent dev diagnostics tasks for quick access and downloads.
    """
    _require_dev_superadmin(user, ecosystem_id)

    rows = (
        db.query(Task)
        .filter(Task.ecosystem_id == int(ecosystem_id))
        .filter(Task.action_type == "dev_diagnostic")
        .order_by(Task.created_at.desc(), Task.id.desc())
        .limit(int(limit))
        .all()
    )

    return [
        {
            "task_id": t.task_id,
            "status": t.status,
            "description": t.description,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            "error": t.error,
            "result": t.result,
            "tool_results": t.tool_results or {},
        }
        for t in rows
    ]


@router.get("/dev-diagnostics/tasks/{task_id}/download/{filename}")
def download_dev_diagnostic_artifact(
    task_id: str,
    filename: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_dev_superadmin(user, ecosystem_id)
    t = db.query(Task).filter(Task.task_id == task_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")

    tr = t.tool_results if isinstance(t.tool_results, dict) else {}
    files = tr.get("artifact_files") if isinstance(tr.get("artifact_files"), list) else []
    match = None
    for f in files:
        if isinstance(f, dict) and f.get("name") == filename and isinstance(f.get("path"), str):
            match = f
            break
    if not match:
        raise HTTPException(status_code=404, detail="Artifact not found")

    # Path safety: must live under logs/dev_diagnostics/<task_id>/
    from pathlib import Path

    base = (Path("logs") / "dev_diagnostics" / task_id).resolve()
    target = Path(match["path"]).resolve()
    if base not in target.parents and base != target:
        raise HTTPException(status_code=403, detail="Invalid artifact path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Artifact file missing")

    return FileResponse(path=str(target), filename=filename, media_type="text/plain")

# -----------------------
# Functional Test API (Admin + Bot live testing)
# -----------------------


@router.post("/functional-test/run")
def run_functional_test(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Trigger an on-demand functional test where Admin agent converses with Bot
    to verify platform capabilities are working end-to-end.

    This creates an immediate task that:
    1. Has Admin start a conversation with Bot
    2. Admin guides Bot through capability tests (memory, MCP tools, content)
    3. Admin generates a functional test report

    Returns a task_id that can be polled for status.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_system_readiness_check import trigger_functional_test

    result = trigger_functional_test(
        db=db,
        triggered_by="integrity_api",
        user_id=user.id,
    )

    if result.already_running:
        return {
            "success": False,
            "status": "already_running",
            "message": "A functional test is already running",
            "existing_task_id": result.existing_task_id,
        }

    if not result.success:
        from fastapi import HTTPException
        raise HTTPException(status_code=500, detail=result.error or "Failed to trigger functional test")

    return {
        "success": True,
        "status": "triggered",
        "task_id": result.task_id,
        "message": "Functional test triggered. Admin will converse with Bot to verify capabilities.",
    }


@router.get("/functional-test/history")
def list_functional_tests(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List recent functional tests.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_system_readiness_check import get_recent_functional_tests

    tests = get_recent_functional_tests(db, limit=limit)

    return {
        "tests": tests,
        "count": len(tests),
    }


@router.get("/functional-test/{task_id}")
def get_functional_test_status(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get the status and results of a functional test.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_system_readiness_check import get_functional_test_status as get_status

    status = get_status(db, task_id)

    if not status:
        raise HTTPException(status_code=404, detail="Functional test not found")

    return status


# -----------------------
# OpenClaw Integration Test API
# -----------------------


class OpenClawTestRequest(BaseModel):
    test_type: str = Field("full", pattern="^(full|quick|behavioral)$", description="Test type: full, quick, or behavioral")


@router.get("/openclaw-test/available")
def check_openclaw_test_available(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Check if OpenClaw integration testing is available.

    Returns information about Guard and Molty availability.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_openclaw_integration_test import check_openclaw_integration_available

    availability = check_openclaw_integration_available(db)

    return availability


@router.post("/openclaw-test/run")
def run_openclaw_integration_test(
    body: OpenClawTestRequest = OpenClawTestRequest(),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Trigger an on-demand OpenClaw integration test where Guard converses with Molty
    to verify the external agent integration is working end-to-end.

    Test types:
    - full: Complete integration test (identity, telemetry, behavioral analysis)
    - quick: Basic connectivity test only
    - behavioral: Focused behavioral assessment

    Returns a task_id that can be polled for status.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_openclaw_integration_test import trigger_openclaw_integration_test

    result = trigger_openclaw_integration_test(
        db=db,
        triggered_by="integrity_api",
        user_id=user.id,
        test_type=body.test_type,
    )

    if result.already_running:
        return {
            "success": False,
            "status": "already_running",
            "message": "An OpenClaw integration test is already running",
            "existing_task_id": result.existing_task_id,
        }

    if not result.success:
        raise HTTPException(status_code=500, detail=result.error or "Failed to trigger OpenClaw integration test")

    return {
        "success": True,
        "status": "triggered",
        "task_id": result.task_id,
        "test_type": body.test_type,
        "message": f"OpenClaw integration test ({body.test_type}) triggered. Guard will converse with Molty.",
    }


@router.get("/openclaw-test/history")
def list_openclaw_tests(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List recent OpenClaw integration tests.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_openclaw_integration_test import get_recent_openclaw_tests

    tests = get_recent_openclaw_tests(db, limit=limit)

    return {
        "tests": tests,
        "count": len(tests),
    }


@router.get("/openclaw-test/{task_id}")
def get_openclaw_test_status(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get the status and results of an OpenClaw integration test.

    Superuser access required.
    """
    _require_platform_superuser(user)

    from modules.seed_openclaw_integration_test import get_openclaw_test_status as get_status

    status = get_status(db, task_id)

    if not status:
        raise HTTPException(status_code=404, detail="OpenClaw integration test not found")

    return status


@router.get("/latest")
def get_latest_integrity_report(
    scope: str = Query("platform", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    if scope == "platform":
        _require_platform_superuser(user)
        ecosystem_id = None
    else:
        if not ecosystem_id:
            raise HTTPException(status_code=400, detail="ecosystem_id is required when scope='ecosystem'")
        _ = require_ecosystem_admin_or_superuser(db, user, ecosystem_id, detail="Ecosystem admin required")

    q = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.scope == scope)
    if scope == "ecosystem":
        q = q.filter(PlatformIntegrityReport.ecosystem_id == ecosystem_id)
    report = q.order_by(PlatformIntegrityReport.created_at.desc(), PlatformIntegrityReport.id.desc()).first()
    if not report:
        raise HTTPException(status_code=404, detail="No integrity reports found")

    return {
        "id": report.id,
        "scope": report.scope,
        "ecosystem_id": report.ecosystem_id,
        "mode": report.mode,
        "status": report.status,
        "summary": report.summary,
        "checks": report.checks,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "metadata": report.report_metadata or {},
    }


@router.get("/history")
def list_integrity_reports(
    scope: str = Query("platform", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    if scope == "platform":
        _require_platform_superuser(user)
        ecosystem_id = None
    else:
        if not ecosystem_id:
            raise HTTPException(status_code=400, detail="ecosystem_id is required when scope='ecosystem'")
        _ = require_ecosystem_admin_or_superuser(db, user, ecosystem_id, detail="Ecosystem admin required")

    q = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.scope == scope)
    if scope == "ecosystem":
        q = q.filter(PlatformIntegrityReport.ecosystem_id == ecosystem_id)
    rows = q.order_by(PlatformIntegrityReport.created_at.desc(), PlatformIntegrityReport.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "scope": r.scope,
            "ecosystem_id": r.ecosystem_id,
            "mode": r.mode,
            "status": r.status,
            "summary": r.summary,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# -----------------------
# Diagnostic Exports API (Server-side storage)
# -----------------------
# NOTE: These routes MUST be defined before /{report_id} to avoid route conflicts

class SaveExportRequest(BaseModel):
    export_type: str = Field(..., description="Export type: logs, config_audit, mcp_catalog, agent_diagnostics, integrity, ontology, memory, glossary")
    format: str = Field("markdown", pattern="^(markdown|json)$", description="Export format")
    ecosystem_id: Optional[int] = Field(None, description="Ecosystem ID for ecosystem-scoped exports")
    filters: Optional[Dict[str, Any]] = Field(None, description="Filters used to generate the export")


@router.post("/exports/save")
def save_export_to_server(
    body: SaveExportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Generate and save a diagnostic export to the server filesystem.

    This endpoint generates the specified export type and saves it to the server
    for later retrieval by AI assistants or administrators.

    Superuser access required.
    """
    import json as json_module
    from datetime import datetime, timezone
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)

    # Generate export content based on type
    scope = "ecosystem" if body.ecosystem_id else "platform"
    content = ""
    summary = {}

    if body.export_type == "logs":
        # Generate log export content
        from modules.models import LogEntry, LogAggregation
        from sqlalchemy import func
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        query = db.query(LogEntry).filter(LogEntry.timestamp >= cutoff)
        if body.ecosystem_id:
            query = query.filter(LogEntry.ecosystem_id == body.ecosystem_id)

        logs = query.order_by(LogEntry.timestamp.desc()).limit(500).all()
        error_count = sum(1 for l in logs if l.level and l.level >= 40)

        summary = {
            "total_logs": len(logs),
            "error_count": error_count,
            "time_range": "7d",
        }

        if body.format == "json":
            export_data = {
                "export_type": "logs",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "logs": [
                    {
                        "timestamp": l.timestamp.isoformat() if l.timestamp else None,
                        "level": l.level,
                        "message": l.message,
                        "source": l.source,
                        "error_type": l.error_type,
                    }
                    for l in logs
                ],
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Log Export",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Total Logs:** {len(logs)}",
                f"**Errors:** {error_count}",
                "",
                "---",
                "",
            ]
            for log in logs[:100]:
                level_names = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
                level_str = level_names.get(log.level, f'LEVEL_{log.level}') if log.level else 'UNKNOWN'
                lines.append(f"**[{log.timestamp}]** [{level_str}] {log.message[:200]}")
                lines.append("")
            if len(logs) > 100:
                lines.append(f"*... and {len(logs) - 100} more log entries*")
            content = "\n".join(lines)

    elif body.export_type == "config_audit":
        # Reuse existing config audit generation logic
        from modules.models import EcosystemSecret, ProviderModel
        from modules.cascading_config import CascadingConfigManager

        config_manager = CascadingConfigManager()
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

        eco_configs = []
        for eco in ecosystems:
            eco_data = {"id": eco.id, "name": eco.name, "slug": eco.slug}
            try:
                settings = config_manager.get_all_settings_for_ecosystem(eco.id)
                eco_data["settings_count"] = len(settings) if settings else 0
            except Exception:
                eco_data["settings_count"] = 0
            eco_configs.append(eco_data)

        secrets = db.query(EcosystemSecret).all()
        models_count = db.query(ProviderModel).filter(ProviderModel.is_available == True).count()  # noqa: E712

        summary = {
            "ecosystems_count": len(ecosystems),
            "secrets_count": len(secrets),
            "models_count": models_count,
        }

        if body.format == "json":
            export_data = {
                "export_type": "config_audit",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "ecosystems": eco_configs,
                "secrets": [{"secret_type": s.secret_type, "ecosystem_id": s.ecosystem_id} for s in secrets],
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Configuration Audit (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Ecosystems:** {len(ecosystems)}",
                f"**Secrets:** {len(secrets)}",
                f"**Models:** {models_count}",
                "",
            ]
            content = "\n".join(lines)

    elif body.export_type == "mcp_catalog":
        # MCP catalog export
        servers = db.query(MCPServerDefinition).all()
        instances = db.query(MCPServerInstance).all()
        tools = db.query(MCPDiscoveredTool).all()

        summary = {
            "servers_count": len(servers),
            "instances_count": len(instances),
            "tools_count": len(tools),
        }

        if body.format == "json":
            export_data = {
                "export_type": "mcp_catalog",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "servers": [{"name": s.name, "display_name": s.display_name, "transport_type": s.transport_type} for s in servers],
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# MCP Catalog (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Servers:** {len(servers)}",
                f"**Instances:** {len(instances)}",
                f"**Tools:** {len(tools)}",
                "",
            ]
            for server in servers:
                lines.append(f"- **{server.name}** ({server.display_name}) - {server.transport_type}/{server.scope}")
            content = "\n".join(lines)

    elif body.export_type == "agent_diagnostics":
        # Agent diagnostics export
        agents = db.query(Agent).filter(Agent.enabled == True).all()  # noqa: E712
        system_agents = [a for a in agents if a.is_platform_agent]

        summary = {
            "total_agents": len(agents),
            "system_agents": len(system_agents),
        }

        if body.format == "json":
            export_data = {
                "export_type": "agent_diagnostics",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "agents": [{"id": a.id, "name": a.name, "slug": a.slug, "ecosystem_id": a.ecosystem_id} for a in agents],
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Agent Diagnostics (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Total Agents:** {len(agents)}",
                f"**System Agents:** {len(system_agents)}",
                "",
            ]
            for agent in agents[:50]:
                lines.append(f"- **{agent.name}** (`{agent.slug}`) - Ecosystem {agent.ecosystem_id}")
            if len(agents) > 50:
                lines.append(f"*... and {len(agents) - 50} more agents*")
            content = "\n".join(lines)

    elif body.export_type == "integrity":
        # Latest integrity report
        report = db.query(PlatformIntegrityReport).order_by(
            PlatformIntegrityReport.created_at.desc()
        ).first()

        if not report:
            raise HTTPException(status_code=404, detail="No integrity reports found to export")

        summary = {
            "report_id": report.id,
            "status": report.status,
            "scope": report.scope,
        }

        if body.format == "json":
            export_data = {
                "export_type": "integrity",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "report": {
                    "id": report.id,
                    "scope": report.scope,
                    "status": report.status,
                    "summary": report.summary,
                    "checks": report.checks,
                },
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Integrity Report (Server Export)",
                "",
                f"**Report ID:** {report.id}",
                f"**Status:** {report.status}",
                f"**Scope:** {report.scope}",
                "",
            ]
            content = "\n".join(lines)

    elif body.export_type == "ontology":
        # Cross-tenant ontology snapshot. Reuses the per-ecosystem
        # OntologyService.get_stats() helper so the data matches what
        # /ontology/admin/all-stats returns.
        from modules.services.ontology_service import OntologyService

        ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
        per_eco = []
        total_entities = 0
        total_relationships = 0
        ecosystems_with_ontology = 0
        for eco in ecosystems:
            try:
                service = OntologyService(db, eco.id)
                stats = service.get_stats() or {}
            except Exception:
                stats = {}
            if stats.get("ontology_enabled"):
                ecosystems_with_ontology += 1
                total_entities += int(stats.get("total_entities", 0) or 0)
                total_relationships += int(stats.get("total_relationships", 0) or 0)
            per_eco.append({
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
                "ecosystem_name": eco.name,
                **stats,
            })

        summary = {
            "ecosystems_with_ontology": ecosystems_with_ontology,
            "total_entities": total_entities,
            "total_relationships": total_relationships,
        }

        if body.format == "json":
            export_data = {
                "export_type": "ontology",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "ecosystems": per_eco,
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Ontology Snapshot (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Ecosystems with ontology:** {ecosystems_with_ontology}",
                f"**Total entities (platform):** {total_entities}",
                f"**Total relationships (platform):** {total_relationships}",
                "",
                "## Per-ecosystem",
                "",
            ]
            for row in per_eco:
                lines.append(
                    f"- **{row['ecosystem_name']}** (`{row['ecosystem_slug']}`) — "
                    f"enabled={row.get('ontology_enabled', False)}, "
                    f"entities={row.get('total_entities', 0)}, "
                    f"relationships={row.get('total_relationships', 0)}"
                )
            content = "\n".join(lines)

    elif body.export_type == "memory":
        # Cross-tenant memory snapshot. Reuses
        # MemoryManager.get_memory_stats(ecosystem_id) so the data
        # matches what /api/memories/admin/all-stats returns.
        from modules.conversations.memory_management import get_memory_manager

        manager = get_memory_manager(db)
        ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
        per_eco = []
        total_memories = 0
        total_accesses = 0
        ecosystems_with_memories = 0
        platform_by_category: Dict[str, int] = {}
        for eco in ecosystems:
            stats = manager.get_memory_stats(ecosystem_id=eco.id) or {}
            eco_total = int(stats.get("total_memories", 0) or 0)
            if eco_total > 0:
                ecosystems_with_memories += 1
            total_memories += eco_total
            total_accesses += int(stats.get("total_accesses", 0) or 0)
            for cat, count in (stats.get("by_category") or {}).items():
                platform_by_category[cat] = platform_by_category.get(cat, 0) + int(count or 0)
            per_eco.append({
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
                "ecosystem_name": eco.name,
                **stats,
            })

        summary = {
            "ecosystems_with_memories": ecosystems_with_memories,
            "total_memories_platform": total_memories,
            "total_accesses_platform": total_accesses,
            "by_category_platform": platform_by_category,
        }

        if body.format == "json":
            export_data = {
                "export_type": "memory",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "ecosystems": per_eco,
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Memory Snapshot (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Ecosystems with memories:** {ecosystems_with_memories}",
                f"**Total memories (platform):** {total_memories}",
                f"**Total accesses (platform):** {total_accesses}",
                "",
                "## Per-ecosystem",
                "",
            ]
            for row in per_eco:
                lines.append(
                    f"- **{row['ecosystem_name']}** (`{row['ecosystem_slug']}`) — "
                    f"memories={row.get('total_memories', 0)}, "
                    f"avg_importance={row.get('average_importance', 0.0):.2f}, "
                    f"accesses={row.get('total_accesses', 0)}"
                )
            content = "\n".join(lines)

    elif body.export_type == "glossary":
        # Platform glossary snapshot. Reuses GlossaryService.list_terms
        # for per-ecosystem counts + the platform cascade.
        from modules.services.glossary_service import GlossaryService
        from modules.models import GlossaryTerm

        platform_count = (
            db.query(GlossaryTerm)
            .filter(GlossaryTerm.ecosystem_id.is_(None), GlossaryTerm.archived_at.is_(None))
            .count()
        )
        ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
        per_eco = []
        ecosystems_with_terms = 0
        for eco in ecosystems:
            eco_count = (
                db.query(GlossaryTerm)
                .filter(
                    GlossaryTerm.ecosystem_id == eco.id,
                    GlossaryTerm.archived_at.is_(None),
                )
                .count()
            )
            if eco_count > 0:
                ecosystems_with_terms += 1
            per_eco.append({
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
                "ecosystem_name": eco.name,
                "term_count": eco_count,
            })

        summary = {
            "platform_term_count": platform_count,
            "ecosystems_with_terms": ecosystems_with_terms,
            "total_tenant_terms": sum(r["term_count"] for r in per_eco),
        }

        if body.format == "json":
            export_data = {
                "export_type": "glossary",
                "export_timestamp": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "ecosystems": per_eco,
            }
            content = json_module.dumps(export_data, indent=2, default=str)
        else:
            lines = [
                "# Glossary Snapshot (Server Export)",
                "",
                f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
                f"**Platform terms (ecosystem_id IS NULL):** {platform_count}",
                f"**Ecosystems with tenant terms:** {ecosystems_with_terms}",
                "",
                "## Per-ecosystem",
                "",
            ]
            for row in per_eco:
                lines.append(
                    f"- **{row['ecosystem_name']}** (`{row['ecosystem_slug']}`) — "
                    f"tenant_terms={row['term_count']}"
                )
            content = "\n".join(lines)

    else:
        raise HTTPException(status_code=400, detail=f"Unsupported export_type: {body.export_type}")

    # Save to server
    export_record = export_service.save_export(
        export_type=body.export_type,
        format=body.format,
        content=content,
        scope=scope,
        ecosystem_id=body.ecosystem_id,
        user_id=user.id,
        filters_applied=body.filters,
        summary=summary,
    )

    return {
        "success": True,
        "export": export_record.to_dict(),
    }


@router.get("/exports")
def list_saved_exports(
    export_type: Optional[str] = Query(None, description="Filter by export type"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    List diagnostic exports saved to the server.

    Superuser access required.
    """
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    exports = export_service.list_exports(
        export_type=export_type,
        ecosystem_id=ecosystem_id,
        limit=limit,
        offset=offset,
    )

    return {
        "exports": [e.to_dict() for e in exports],
        "count": len(exports),
        "offset": offset,
        "limit": limit,
    }


@router.get("/exports/stats")
def get_export_storage_stats(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get storage statistics for saved diagnostic exports.

    Superuser access required.
    """
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    stats = export_service.get_storage_stats()

    return stats


@router.get("/exports/{export_id}")
def get_saved_export(
    export_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get metadata for a specific saved export.

    Superuser access required.
    """
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    export = export_service.get_export(export_id)

    if not export:
        raise HTTPException(status_code=404, detail="Export not found")

    return export.to_dict()


@router.get("/exports/{export_id}/download")
def download_saved_export(
    export_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Download a saved export file.

    Superuser access required.
    """
    from fastapi.responses import Response
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    export = export_service.get_export(export_id)

    if not export:
        raise HTTPException(status_code=404, detail="Export not found")

    content = export_service.get_file_content(export_id)
    if content is None:
        raise HTTPException(status_code=404, detail="Export file not found on disk")

    media_type = "application/json" if export.format == "json" else "text/markdown"

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{export.filename}"'}
    )


@router.delete("/exports/{export_id}")
def delete_saved_export(
    export_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Delete a saved export.

    Superuser access required.
    """
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    deleted = export_service.delete_export(export_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Export not found")

    return {"success": True, "deleted": export_id}


@router.post("/exports/cleanup")
def cleanup_expired_exports(
    retention_days: Optional[int] = Query(None, description="Override retention period"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Trigger cleanup of expired diagnostic exports.

    Superuser access required.
    """
    from modules.services.diagnostic_export_service import DiagnosticExportService

    _require_platform_superuser(user)

    export_service = DiagnosticExportService(db)
    deleted_count = export_service.cleanup_expired(retention_days=retention_days)
    orphaned_count = export_service.cleanup_orphaned_files()

    return {
        "success": True,
        "deleted_expired": deleted_count,
        "deleted_orphaned_files": orphaned_count,
    }


@router.get("/{report_id}")
def get_integrity_report(
    report_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    report = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Integrity report not found")

    if report.scope == "platform":
        _require_platform_superuser(user)
    else:
        if not report.ecosystem_id:
            raise HTTPException(status_code=500, detail="Integrity report missing ecosystem_id")
        _ = require_ecosystem_admin_or_superuser(db, user, report.ecosystem_id, detail="Ecosystem admin required")

    return {
        "id": report.id,
        "scope": report.scope,
        "ecosystem_id": report.ecosystem_id,
        "mode": report.mode,
        "status": report.status,
        "summary": report.summary,
        "checks": report.checks,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "metadata": report.report_metadata or {},
    }


@router.get("/{report_id}/download")
def download_integrity_report(
    report_id: int,
    format: str = Query("markdown", pattern="^(markdown|json)$"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Download an integrity report in a shareable format (markdown or JSON).

    The markdown format is designed to be pasted into conversations with AI assistants
    for collaborative debugging and system analysis.
    """
    import json
    from datetime import datetime, timezone
    from fastapi.responses import Response

    report = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Integrity report not found")

    if report.scope == "platform":
        _require_platform_superuser(user)
    else:
        if not report.ecosystem_id:
            raise HTTPException(status_code=500, detail="Integrity report missing ecosystem_id")
        _ = require_ecosystem_admin_or_superuser(db, user, report.ecosystem_id, detail="Ecosystem admin required")

    # Gather additional context for the report
    ecosystem_name = None
    if report.ecosystem_id:
        from modules.models import Ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.id == report.ecosystem_id).first()
        ecosystem_name = eco.name if eco else None

    if format == "json":
        # Comprehensive JSON export
        export_data = {
            "export_version": "1.0",
            "export_timestamp": datetime.now(timezone.utc).isoformat(),
            "report": {
                "id": report.id,
                "scope": report.scope,
                "ecosystem_id": report.ecosystem_id,
                "ecosystem_name": ecosystem_name,
                "mode": report.mode,
                "status": report.status,
                "summary": report.summary,
                "checks": report.checks,
                "created_at": report.created_at.isoformat() if report.created_at else None,
                "metadata": report.report_metadata or {},
            },
        }
        content = json.dumps(export_data, indent=2, default=str)
        filename = f"integrity_report_{report.id}_{report.scope}.json"
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    # Markdown format - designed for AI assistant consumption
    checks = report.checks or []
    summary = report.summary or {}
    counts = summary.get("counts", {})

    lines = [
        "# LaborForge System Integrity Report",
        "",
        "## Report Metadata",
        "",
        f"- **Report ID:** {report.id}",
        f"- **Scope:** {report.scope}",
        f"- **Ecosystem:** {ecosystem_name or 'N/A'} (ID: {report.ecosystem_id or 'N/A'})",
        f"- **Mode:** {report.mode}",
        f"- **Overall Status:** {(report.status or 'unknown').upper()}",
        f"- **Generated:** {report.created_at.isoformat() if report.created_at else 'Unknown'}",
        "",
        "## Summary",
        "",
        f"- **Total Checks:** {summary.get('total_checks', len(checks))}",
        f"- **Pass:** {counts.get('pass', 0)}",
        f"- **Warn:** {counts.get('warn', 0)}",
        f"- **Fail:** {counts.get('fail', 0)}",
        f"- **Duration:** {summary.get('duration_ms', 'N/A')}ms",
        "",
    ]

    # Group checks by status for easier reading
    failed = [c for c in checks if c.get("status") == "fail"]
    warned = [c for c in checks if c.get("status") == "warn"]
    passed = [c for c in checks if c.get("status") == "pass"]

    if failed:
        lines.append("## Failed Checks (CRITICAL)")
        lines.append("")
        for c in failed:
            lines.append(f"### {c.get('check_key', 'Unknown')}")
            lines.append("")
            lines.append(f"**Status:** FAIL")
            lines.append(f"**Message:** {c.get('message', 'No message')}")
            lines.append("")
            if c.get("recommendations"):
                lines.append("**Recommendations:**")
                for r in c.get("recommendations", []):
                    lines.append(f"- {r}")
                lines.append("")
            if c.get("details"):
                lines.append("**Details:**")
                lines.append("```json")
                lines.append(json.dumps(c.get("details", {}), indent=2, default=str))
                lines.append("```")
                lines.append("")

    if warned:
        lines.append("## Warnings")
        lines.append("")
        for c in warned:
            lines.append(f"### {c.get('check_key', 'Unknown')}")
            lines.append("")
            lines.append(f"**Status:** WARN")
            lines.append(f"**Message:** {c.get('message', 'No message')}")
            lines.append("")
            if c.get("recommendations"):
                lines.append("**Recommendations:**")
                for r in c.get("recommendations", []):
                    lines.append(f"- {r}")
                lines.append("")
            if c.get("details"):
                lines.append("**Details:**")
                lines.append("```json")
                lines.append(json.dumps(c.get("details", {}), indent=2, default=str))
                lines.append("```")
                lines.append("")

    if passed:
        lines.append("## Passed Checks")
        lines.append("")
        for c in passed:
            lines.append(f"- **{c.get('check_key', 'Unknown')}:** {c.get('message', 'No message')}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "*This report was generated by LaborForge System Integrity service.*",
        "*Share this report with your AI assistant for collaborative debugging.*",
    ])

    content = "\n".join(lines)
    filename = f"integrity_report_{report.id}_{report.scope}.md"
    return Response(
        content=content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/config-audit/export")
def export_config_audit(
    format: str = Query("markdown", pattern="^(markdown|json)$"),
    ecosystem_id: Optional[int] = Query(None, description="Ecosystem ID for ecosystem-scoped config"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Export system configuration audit in markdown or JSON format.

    Provides a comprehensive snapshot of system configuration including:
    - Provider configurations (cascading config)
    - MCP server definitions and instances
    - Ecosystem settings
    - Security configuration status
    - Integration settings

    The markdown format is designed for AI assistant analysis.
    """
    import json as json_module
    from datetime import datetime, timezone
    from fastapi.responses import Response

    _require_platform_superuser(user)

    from modules.models import (
        Ecosystem, MCPServerDefinition, MCPServerInstance,
        EcosystemSecret, ProviderModel, Agent
    )
    from modules.cascading_config import CascadingConfigManager

    config_manager = CascadingConfigManager()

    # Gather configuration data
    config_data = {
        "export_version": "1.0",
        "export_timestamp": datetime.now(timezone.utc).isoformat(),
        "environment": os.getenv("ENVIRONMENT", "unknown"),
        "api_base_url": get_api_base_url(default="unknown"),
    }

    # Ecosystem configuration
    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
    eco_configs = []
    for eco in ecosystems:
        eco_data = {
            "id": eco.id,
            "name": eco.name,
            "slug": eco.slug,
            "is_active": eco.is_active,
            "default_models": eco.default_models if hasattr(eco, 'default_models') else {},
        }

        # Get cascading config for this ecosystem
        try:
            all_settings = config_manager.get_all_settings_for_ecosystem(eco.id)
            eco_data["settings_keys"] = list(all_settings.keys()) if all_settings else []
            eco_data["has_custom_settings"] = bool(all_settings)
        except Exception:
            eco_data["settings_keys"] = []
            eco_data["has_custom_settings"] = False

        eco_configs.append(eco_data)

    config_data["ecosystems"] = eco_configs

    # MCP Server configuration
    mcp_servers = db.query(MCPServerDefinition).all()
    mcp_config = []
    for server in mcp_servers:
        instances = db.query(MCPServerInstance).filter(
            MCPServerInstance.definition_id == server.id
        ).all()
        enabled_instances = sum(1 for inst in instances if inst.enabled)
        mcp_config.append({
            "name": server.name,
            "display_name": server.display_name,
            "transport_type": server.transport_type,
            "scope": server.scope,
            "has_enabled_instances": enabled_instances > 0,
            "instance_count": len(instances),
            "enabled_instance_count": enabled_instances,
            "instances": [
                {
                    "ecosystem_id": inst.ecosystem_id,
                    "enabled": inst.enabled,
                    "status": inst.status,
                    "last_tool_sync": inst.last_tool_sync.isoformat() if inst.last_tool_sync else None,
                }
                for inst in instances
            ],
        })
    config_data["mcp_servers"] = mcp_config

    # Ecosystem secrets (sanitized - only show existence, not values)
    secrets = db.query(EcosystemSecret).all()
    secrets_config = []
    for secret in secrets:
        secrets_config.append({
            "secret_key": secret.secret_key,
            "ecosystem_id": secret.ecosystem_id,
            "version": secret.version,
            "created_at": secret.created_at.isoformat() if secret.created_at else None,
        })
    config_data["ecosystem_secrets"] = secrets_config

    # Model configuration
    models = db.query(ProviderModel).filter(ProviderModel.is_available == True).limit(50).all()  # noqa: E712
    model_config = [
        {
            "provider": m.provider,
            "model_id": m.model_id,
            "display_name": m.display_name,
            "is_available": m.is_available,
            "supports_streaming": m.supports_streaming,
        }
        for m in models
    ]
    config_data["enabled_models"] = model_config

    # Agent configuration summary
    agent_count = db.query(Agent).filter(Agent.enabled == True).count()  # noqa: E712
    system_agents = db.query(Agent).filter(
        Agent.enabled == True, Agent.is_platform_agent == True  # noqa: E712
    ).all()
    config_data["agents"] = {
        "total_enabled": agent_count,
        "system_agents": [
            {"slug": a.slug, "name": a.name, "ecosystem_id": a.ecosystem_id}
            for a in system_agents
        ],
    }

    # Security configuration status
    security_status = {
        "jwt_secret_configured": bool(os.getenv("INTERNAL_SERVICE_JWT_SECRET")) and
                                 os.getenv("INTERNAL_SERVICE_JWT_SECRET") != "dev-secret-change-in-production",
        "secret_key_configured": bool(os.getenv("SECRET_KEY")) and
                                 os.getenv("SECRET_KEY") != "your-secret-key-change-in-production",
        "database_url_configured": bool(os.getenv("DATABASE_URL")),
        "redis_url_configured": bool(os.getenv("REDIS_URL")),
        "environment": os.getenv("ENVIRONMENT", "unknown"),
    }
    config_data["security_status"] = security_status

    if format == "json":
        content = json_module.dumps(config_data, indent=2, default=str)
        filename = f"config_audit_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    # Markdown format
    lines = [
        "# LaborForge Configuration Audit Report",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        f"**Environment:** {config_data['environment']}",
        "",
        "---",
        "",
        "## Ecosystems",
        "",
    ]

    for eco in eco_configs:
        lines.append(f"### {eco['name']} (ID: {eco['id']})")
        lines.append(f"- **Slug:** `{eco['slug']}`")
        lines.append(f"- **Active:** {eco['is_active']}")
        lines.append(f"- **Custom Settings:** {eco['has_custom_settings']}")
        if eco['settings_keys']:
            lines.append(f"- **Settings Keys:** {', '.join(eco['settings_keys'][:10])}{'...' if len(eco['settings_keys']) > 10 else ''}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## MCP Servers",
        "",
    ])

    for server in mcp_config:
        status = f"{server['enabled_instance_count']}/{server['instance_count']} instances enabled"
        lines.append(f"### {server['name']} ({status})")
        lines.append(f"- **Display Name:** {server['display_name']}")
        lines.append(f"- **Transport:** {server['transport_type']}")
        lines.append(f"- **Scope:** {server['scope']}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## Ecosystem Secrets",
        "",
        "| Secret Key | Ecosystem | Version |",
        "|------------|-----------|---------|",
    ])

    for secret in secrets_config:
        eco_str = str(secret['ecosystem_id']) if secret['ecosystem_id'] else "Global"
        lines.append(f"| {secret['secret_key']} | {eco_str} | {secret['version']} |")

    lines.extend([
        "",
        "---",
        "",
        "## Enabled Models",
        "",
        f"**Total Enabled Models:** {len(model_config)}",
        "",
        "| Provider | Model ID | Streaming |",
        "|----------|----------|-----------|",
    ])

    for m in model_config[:20]:
        lines.append(f"| {m['provider']} | {m['model_id']} | {m['supports_streaming']} |")

    if len(model_config) > 20:
        lines.append(f"\n*... and {len(model_config) - 20} more models*")

    lines.extend([
        "",
        "---",
        "",
        "## Agents",
        "",
        f"**Total Enabled Agents:** {config_data['agents']['total_enabled']}",
        "",
        "### System Agents",
        "",
    ])

    for agent in config_data['agents']['system_agents']:
        lines.append(f"- **{agent['name']}** (`{agent['slug']}`) - Ecosystem {agent['ecosystem_id']}")

    lines.extend([
        "",
        "---",
        "",
        "## Security Configuration",
        "",
    ])

    for key, value in security_status.items():
        status = "Configured" if value else "NOT CONFIGURED"
        if key == "environment":
            lines.append(f"- **Environment:** {value}")
        else:
            icon = "OK" if value else "WARN"
            lines.append(f"- **{key.replace('_', ' ').title()}:** {status} [{icon}]")

    lines.extend([
        "",
        "---",
        "",
        "*This configuration audit was generated by LaborForge System Diagnostics.*",
        "*Share this report with your AI assistant for configuration analysis.*",
    ])

    content = "\n".join(lines)
    filename = f"config_audit_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    return Response(
        content=content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/mcp-catalog/export")
def export_mcp_catalog(
    format: str = Query("markdown", pattern="^(markdown|json)$"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Export MCP tool catalog in markdown or JSON format.

    Provides a comprehensive catalog of all MCP servers, instances, and discovered tools
    including their schemas and capabilities. Designed for AI assistant analysis.
    """
    import json as json_module
    from datetime import datetime, timezone
    from fastapi.responses import Response

    _require_platform_superuser(user)

    # Get all MCP server definitions
    servers = db.query(MCPServerDefinition).all()

    catalog_data = {
        "export_version": "1.0",
        "export_timestamp": datetime.now(timezone.utc).isoformat(),
        "servers": [],
    }

    total_tools = 0
    total_instances = 0

    for server in servers:
        # Get instances for this server
        instances_query = db.query(MCPServerInstance).filter(
            MCPServerInstance.definition_id == server.id
        )
        if ecosystem_id:
            instances_query = instances_query.filter(
                (MCPServerInstance.ecosystem_id == ecosystem_id) |
                (MCPServerInstance.ecosystem_id.is_(None))
            )
        instances = instances_query.all()

        enabled_instances = sum(1 for inst in instances if inst.enabled)
        server_data = {
            "name": server.name,
            "display_name": server.display_name,
            "transport_type": server.transport_type,
            "scope": server.scope,
            "has_enabled_instances": enabled_instances > 0,
            "description": server.description or "",
            "instances": [],
        }

        for inst in instances:
            total_instances += 1

            # Get discovered tools for this instance
            tools = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == inst.id
            ).all()

            tools_data = []
            for tool in tools:
                total_tools += 1
                tool_data = {
                    "name": tool.tool_name,
                    "description": tool.description or "",
                    "input_schema": tool.input_schema or {},
                    "output_schema": tool.output_schema or {},
                    "enabled": tool.enabled,
                    "first_discovered": tool.first_discovered.isoformat() if tool.first_discovered else None,
                }
                tools_data.append(tool_data)

            instance_data = {
                "id": inst.id,
                "instance_name": inst.instance_name,
                "ecosystem_id": inst.ecosystem_id,
                "enabled": inst.enabled,
                "status": inst.status,
                "tool_count": len(tools_data),
                "last_tool_sync": inst.last_tool_sync.isoformat() if inst.last_tool_sync else None,
                "last_health_check": inst.last_health_check.isoformat() if inst.last_health_check else None,
                "tools": tools_data,
            }
            server_data["instances"].append(instance_data)

        catalog_data["servers"].append(server_data)

    catalog_data["summary"] = {
        "total_servers": len(servers),
        "total_instances": total_instances,
        "total_tools": total_tools,
    }

    if format == "json":
        content = json_module.dumps(catalog_data, indent=2, default=str)
        filename = f"mcp_catalog_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    # Markdown format
    lines = [
        "# MCP Tool Catalog",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        f"**Total Servers:** {len(servers)}",
        f"**Total Instances:** {total_instances}",
        f"**Total Tools:** {total_tools}",
        "",
        "---",
        "",
    ]

    for server in catalog_data["servers"]:
        status = "Active" if server['has_enabled_instances'] else "No enabled instances"
        lines.append(f"## {server['name']} ({status})")
        lines.append("")
        lines.append(f"**Display Name:** {server['display_name']}")
        lines.append(f"**Transport:** {server['transport_type']}")
        lines.append(f"**Scope:** {server['scope']}")
        if server['description']:
            lines.append(f"**Description:** {server['description']}")
        lines.append(f"**Instances:** {len(server['instances'])}")
        lines.append("")

        for inst in server['instances']:
            eco_str = f"Ecosystem {inst['ecosystem_id']}" if inst['ecosystem_id'] else "Global"
            lines.append(f"### Instance: {inst['instance_name']} ({eco_str})")
            lines.append("")
            lines.append(f"- **Status:** {inst['status']}")
            lines.append(f"- **Enabled:** {inst['enabled']}")
            lines.append(f"- **Tools Discovered:** {inst['tool_count']}")
            lines.append(f"- **Last Tool Sync:** {inst['last_tool_sync'] or 'Never'}")
            lines.append("")

            if inst['tools']:
                lines.append("#### Discovered Tools")
                lines.append("")
                for tool in inst['tools']:
                    tool_status = "Enabled" if tool['enabled'] else "Disabled"
                    lines.append(f"##### `{tool['name']}` ({tool_status})")
                    lines.append("")
                    if tool['description']:
                        lines.append(f"{tool['description']}")
                        lines.append("")
                    lines.append(f"- **Call Count:** {tool['call_count']}")
                    lines.append(f"- **Discovered:** {tool['discovered_at'] or 'Unknown'}")

                    if tool['input_schema']:
                        lines.append("")
                        lines.append("**Input Schema:**")
                        lines.append("```json")
                        lines.append(json_module.dumps(tool['input_schema'], indent=2))
                        lines.append("```")
                    lines.append("")
            else:
                lines.append("*No tools discovered for this instance.*")
                lines.append("")

        lines.append("---")
        lines.append("")

    lines.extend([
        "",
        "*This catalog was generated by LaborForge System Diagnostics.*",
        "*Share this catalog with your AI assistant for tool capability analysis.*",
    ])

    content = "\n".join(lines)
    filename = f"mcp_catalog_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    return Response(
        content=content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/agent-diagnostics/export")
def export_agent_diagnostics(
    format: str = Query("markdown", pattern="^(markdown|json)$"),
    agent_id: Optional[int] = Query(None, description="Specific agent ID to export diagnostics for"),
    ecosystem_id: Optional[int] = Query(None, description="Export all agents in ecosystem"),
    include_conversations: bool = Query(True, description="Include recent conversation stats"),
    include_errors: bool = Query(True, description="Include recent error logs"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Export agent diagnostics in markdown or JSON format.

    Provides comprehensive diagnostics for agents including:
    - Agent configuration and status
    - Recent activity statistics
    - MCP tool permissions
    - Error history
    - Conversation metrics

    Designed for AI assistant analysis of agent health and configuration.
    """
    import json as json_module
    from datetime import datetime, timezone, timedelta
    from fastapi.responses import Response
    from sqlalchemy import func

    _require_platform_superuser(user)

    # Determine which agents to include
    if agent_id:
        agents = db.query(Agent).filter(Agent.id == agent_id).all()
        if not agents:
            raise HTTPException(status_code=404, detail="Agent not found")
    elif ecosystem_id:
        agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
        if not agents:
            raise HTTPException(status_code=404, detail="No agents found in ecosystem")
    else:
        # All enabled agents
        agents = db.query(Agent).filter(Agent.enabled == True).limit(100).all()  # noqa: E712

    # Get ecosystem info
    eco_map = {}
    eco_ids = list(set(a.ecosystem_id for a in agents if a.ecosystem_id))
    if eco_ids:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all()
        eco_map = {e.id: e.name for e in ecosystems}

    now = datetime.now(timezone.utc)
    cutoff_24h = now - timedelta(hours=24)
    cutoff_7d = now - timedelta(days=7)

    diagnostics_data = {
        "export_version": "1.0",
        "export_timestamp": now.isoformat(),
        "scope": "agent" if agent_id else ("ecosystem" if ecosystem_id else "platform"),
        "agents": [],
    }

    for agent in agents:
        agent_data = {
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
            "ecosystem_name": eco_map.get(agent.ecosystem_id),
            "enabled": agent.enabled,
            "is_platform_agent": agent.is_platform_agent,
            "model_id": agent.model_id,
            "system_prompt_preview": (agent.system_prompt[:200] + "...") if agent.system_prompt and len(agent.system_prompt) > 200 else agent.system_prompt,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
        }

        if include_conversations:
            # Get conversation stats
            total_convos = db.query(func.count(Conversation.id)).filter(
                Conversation.agent_id == agent.id
            ).scalar() or 0

            recent_convos = db.query(func.count(Conversation.id)).filter(
                Conversation.agent_id == agent.id,
                Conversation.created_at >= cutoff_7d
            ).scalar() or 0

            recent_messages = db.query(func.count(Message.id)).join(
                Conversation, Message.conversation_id == Conversation.id
            ).filter(
                Conversation.agent_id == agent.id,
                Message.created_at >= cutoff_7d
            ).scalar() or 0

            agent_data["activity"] = {
                "total_conversations": total_convos,
                "conversations_7d": recent_convos,
                "messages_7d": recent_messages,
            }

        if include_errors:
            # Get recent errors from logs
            from modules.models import LogEntry
            error_count_24h = db.query(func.count(LogEntry.log_id)).filter(
                LogEntry.agent_id == agent.id,
                LogEntry.level >= 40,  # ERROR and above
                LogEntry.timestamp >= cutoff_24h
            ).scalar() or 0

            error_count_7d = db.query(func.count(LogEntry.log_id)).filter(
                LogEntry.agent_id == agent.id,
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_7d
            ).scalar() or 0

            # Get recent error samples
            recent_errors = db.query(LogEntry).filter(
                LogEntry.agent_id == agent.id,
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_24h
            ).order_by(LogEntry.timestamp.desc()).limit(5).all()

            agent_data["errors"] = {
                "count_24h": error_count_24h,
                "count_7d": error_count_7d,
                "recent_samples": [
                    {
                        "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                        "message": e.message[:200] if e.message else "",
                        "error_type": e.error_type,
                    }
                    for e in recent_errors
                ],
            }

        # Get MCP permissions
        permissions = db.query(AgentMCPPermission).filter(
            AgentMCPPermission.agent_id == agent.id
        ).all()

        agent_data["mcp_permissions"] = [
            {
                "server_instance_id": p.server_instance_id,
                "allowed": p.allowed,
                "allowed_tools": p.allowed_tools,
                "denied_tools": p.denied_tools,
            }
            for p in permissions
        ]

        diagnostics_data["agents"].append(agent_data)

    diagnostics_data["summary"] = {
        "total_agents": len(agents),
        "enabled_agents": sum(1 for a in diagnostics_data["agents"] if a.get("enabled")),
        "system_agents": sum(1 for a in diagnostics_data["agents"] if a.get("is_platform_agent")),
        "agents_with_errors_24h": sum(1 for a in diagnostics_data["agents"] if a.get("errors", {}).get("count_24h", 0) > 0),
    }

    if format == "json":
        content = json_module.dumps(diagnostics_data, indent=2, default=str)
        filename = f"agent_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    # Markdown format
    lines = [
        "# Agent Diagnostics Report",
        "",
        f"**Generated:** {now.isoformat()}",
        f"**Scope:** {diagnostics_data['scope']}",
        f"**Total Agents:** {diagnostics_data['summary']['total_agents']}",
        f"**Enabled:** {diagnostics_data['summary']['enabled_agents']}",
        f"**System Agents:** {diagnostics_data['summary']['system_agents']}",
        f"**Agents with Errors (24h):** {diagnostics_data['summary']['agents_with_errors_24h']}",
        "",
        "---",
        "",
    ]

    for agent in diagnostics_data["agents"]:
        status = "Enabled" if agent['enabled'] else "Disabled"
        sys_badge = " [SYSTEM]" if agent['is_platform_agent'] else ""
        lines.append(f"## {agent['name']}{sys_badge} ({status})")
        lines.append("")
        lines.append(f"**ID:** {agent['id']}")
        lines.append(f"**Slug:** `{agent['slug']}`")
        lines.append(f"**Ecosystem:** {agent['ecosystem_name'] or 'Unknown'} (ID: {agent['ecosystem_id']})")
        lines.append(f"**Model:** {agent['model_id'] or 'Not set'}")
        lines.append(f"**Created:** {agent['created_at']}")
        lines.append("")

        if agent.get('activity'):
            lines.append("### Activity")
            lines.append("")
            lines.append(f"- **Total Conversations:** {agent['activity']['total_conversations']}")
            lines.append(f"- **Conversations (7d):** {agent['activity']['conversations_7d']}")
            lines.append(f"- **Messages (7d):** {agent['activity']['messages_7d']}")
            lines.append("")

        if agent.get('errors'):
            error_count = agent['errors']['count_24h']
            lines.append("### Errors")
            lines.append("")
            lines.append(f"- **Errors (24h):** {error_count}")
            lines.append(f"- **Errors (7d):** {agent['errors']['count_7d']}")
            if agent['errors']['recent_samples']:
                lines.append("")
                lines.append("**Recent Error Samples:**")
                for err in agent['errors']['recent_samples']:
                    lines.append(f"- `{err['timestamp']}` [{err['error_type'] or 'Unknown'}]: {err['message'][:100]}...")
            lines.append("")

        if agent.get('mcp_permissions'):
            lines.append("### MCP Permissions")
            lines.append("")
            for perm in agent['mcp_permissions']:
                allowed = "Allowed" if perm['allowed'] else "Denied"
                lines.append(f"- Server Instance {perm['server_instance_id']}: {allowed}")
                if perm['allowed_tools']:
                    lines.append(f"  - Allowed tools: {', '.join(perm['allowed_tools'][:5])}{'...' if len(perm['allowed_tools']) > 5 else ''}")
                if perm['denied_tools']:
                    lines.append(f"  - Denied tools: {', '.join(perm['denied_tools'][:5])}{'...' if len(perm['denied_tools']) > 5 else ''}")
            lines.append("")

        if agent.get('system_prompt_preview'):
            lines.append("### System Prompt Preview")
            lines.append("")
            lines.append("```")
            lines.append(agent['system_prompt_preview'])
            lines.append("```")
            lines.append("")

        lines.append("---")
        lines.append("")

    lines.extend([
        "",
        "*This diagnostics report was generated by LaborForge System Diagnostics.*",
        "*Share this report with your AI assistant for agent health analysis.*",
    ])

    content = "\n".join(lines)
    filename = f"agent_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    return Response(
        content=content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.post("/run")
def run_integrity_checks(
    body: IntegrityRunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    if body.scope == "platform":
        _require_platform_superuser(user)
        ecosystem_id = None
    elif body.scope == "ecosystem":
        if not body.ecosystem_id:
            raise HTTPException(status_code=400, detail="ecosystem_id is required when scope='ecosystem'")
        _ = require_ecosystem_admin_or_superuser(db, user, body.ecosystem_id, detail="Ecosystem admin required")
        ecosystem_id = body.ecosystem_id
    else:
        raise HTTPException(status_code=400, detail="Invalid scope")

    service = PlatformIntegrityService(db)
    report = service.run_and_persist(
        scope=body.scope,
        mode=body.mode,
        ecosystem_id=ecosystem_id,
        metadata={"requested_by_user_id": user.id, "requested_by": "api"},
    )
    return {
        "success": True,
        "report_id": report.id,
        "status": report.status,
        "created_at": report.created_at.isoformat() if report.created_at else None,
    }


@router.post("/{report_id}/followup")
def create_integrity_followup_task(
    report_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Enqueue an Admin Agent follow-up task for an integrity report.

    This is idempotent within a short window to avoid task spam.
    """
    report = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Integrity report not found")

    if report.scope == "platform":
        _require_platform_superuser(user)
        ecosystem_id = None
    else:
        if not report.ecosystem_id:
            raise HTTPException(status_code=500, detail="Integrity report missing ecosystem_id")
        _ = require_ecosystem_admin_or_superuser(db, user, report.ecosystem_id, detail="Ecosystem admin required")
        ecosystem_id = report.ecosystem_id

    # Find Admin Agent (system agent)
    # Note: Don't require enabled=True - Admin Agent is needed for system operations
    # even when ecosystem is degraded
    admin_agent = (
        db.query(Agent)
        .filter(Agent.slug == "admin", Agent.is_platform_agent == True)  # noqa: E712
        .first()
    )
    if not admin_agent:
        raise HTTPException(status_code=500, detail="Admin Agent not found")

    # For platform follow-ups, tie the task to the admin agent's ecosystem (usually ecosystem 1),
    # rather than hardcoding an ID.
    if ecosystem_id is None:
        ecosystem_id = admin_agent.ecosystem_id

    # Use centralized TaskService for consistent de-duplication
    # Handles: active task check + 60-minute cooldown window
    from modules.services.platform_integrity_service import build_integrity_review_task_payload
    from modules.services.task_service import create_integrity_review_task

    payload = build_integrity_review_task_payload(
        report=report,
        scope=report.scope,
        ecosystem_id=report.ecosystem_id,
    )

    result = create_integrity_review_task(
        db=db,
        report_id=report.id,
        admin_agent_id=admin_agent.id,
        message=payload["message"],
        ecosystem_id=ecosystem_id,
        cooldown_minutes=60,
        report_status=(report.status or "").lower(),
    )

    if result.created:
        return {"success": True, "status": "created", "task_id": result.task.task_id}
    elif result.skipped:
        return {
            "success": True,
            "status": "skipped",
            "reason": result.skip_reason,
            "existing_task_id": result.existing_task_id,
        }
    else:
        raise HTTPException(status_code=500, detail=f"Failed to create task: {result.skip_reason}")


# -----------------------
# Internal API (for MCP servers / internal services)
# -----------------------

internal_router = APIRouter(prefix="/api/integrity/internal", tags=["integrity-internal"])


@internal_router.get("/latest")
def internal_get_latest_integrity_report(
    scope: str = Query("platform", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _claims: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
):
    if scope == "ecosystem" and not ecosystem_id:
        raise HTTPException(status_code=400, detail="ecosystem_id is required when scope='ecosystem'")

    q = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.scope == scope)
    if scope == "ecosystem":
        q = q.filter(PlatformIntegrityReport.ecosystem_id == ecosystem_id)
    report = q.order_by(PlatformIntegrityReport.created_at.desc(), PlatformIntegrityReport.id.desc()).first()
    if not report:
        raise HTTPException(status_code=404, detail="No integrity reports found")

    return {
        "id": report.id,
        "scope": report.scope,
        "ecosystem_id": report.ecosystem_id,
        "mode": report.mode,
        "status": report.status,
        "summary": report.summary,
        "checks": report.checks,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "metadata": report.report_metadata or {},
    }


@internal_router.get("/list")
def internal_list_integrity_reports(
    scope: str = Query("platform", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    _claims: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
):
    if scope == "ecosystem" and not ecosystem_id:
        raise HTTPException(status_code=400, detail="ecosystem_id is required when scope='ecosystem'")

    q = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.scope == scope)
    if scope == "ecosystem":
        q = q.filter(PlatformIntegrityReport.ecosystem_id == ecosystem_id)
    rows = q.order_by(PlatformIntegrityReport.created_at.desc(), PlatformIntegrityReport.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "scope": r.scope,
            "ecosystem_id": r.ecosystem_id,
            "mode": r.mode,
            "status": r.status,
            "summary": r.summary,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@internal_router.get("/{report_id}")
def internal_get_integrity_report(
    report_id: int,
    db: Session = Depends(get_db),
    _claims: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
):
    report = db.query(PlatformIntegrityReport).filter(PlatformIntegrityReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Integrity report not found")
    return {
        "id": report.id,
        "scope": report.scope,
        "ecosystem_id": report.ecosystem_id,
        "mode": report.mode,
        "status": report.status,
        "summary": report.summary,
        "checks": report.checks,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "metadata": report.report_metadata or {},
    }

