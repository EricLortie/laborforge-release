from __future__ import annotations

import json
import os
from modules.redis_url import resolve_redis_url
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, text

from modules.ops.actions import PendingActionStore
from modules.ops.audit import write_ops_audit_event
from modules.ops.auth import require_ops_api_key
from modules.ops.targets.factory import OpsTargetFactory
from modules.ops.cicd.factory import CiCdTriggerFactory
from modules.database import SessionLocal


router = APIRouter(prefix="/ops", tags=["ops"])

_pending = PendingActionStore(ttl_seconds=300)


def _require_ops_enabled() -> None:
    if (os.getenv("CLOUD_OPS_ENABLE") or "").strip().lower() not in ("1", "true", "yes", "on"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ops API disabled")


def _destructive_enabled() -> bool:
    return (os.getenv("CLOUD_OPS_ENABLE_DESTRUCTIVE") or "").strip().lower() in ("1", "true", "yes", "on")

def _git_deploy_enabled() -> bool:
    return (os.getenv("CLOUD_OPS_ENABLE_GIT_DEPLOY") or "").strip().lower() in ("1", "true", "yes", "on")

def _shell_exec_enabled() -> bool:
    return (os.getenv("CLOUD_OPS_ENABLE_SHELL") or "").strip().lower() in ("1", "true", "yes", "on")


class StatusResponse(BaseModel):
    ok: bool = True
    environment: str
    target_type: str
    uptime_seconds: float


_START_TIME = time.time()


@router.get("/status", response_model=StatusResponse, dependencies=[Depends(require_ops_api_key)])
def ops_status():
    _require_ops_enabled()
    env = (os.getenv("ENVIRONMENT") or "").strip().lower() or "unknown"
    target = OpsTargetFactory.get_target(project_root=Path.cwd())
    return StatusResponse(
        environment=env,
        target_type=target.target_type(),
        uptime_seconds=time.time() - _START_TIME,
    )


class ActionRequest(BaseModel):
    action_type: str = Field(..., description="Action type (e.g., reset_seed)")
    payload: Dict[str, Any] = Field(default_factory=dict)


class ActionRequestResponse(BaseModel):
    action_id: str
    requires_confirmation: bool
    confirmation_token: Optional[str] = None


@router.post("/actions/request", response_model=ActionRequestResponse, dependencies=[Depends(require_ops_api_key)])
def request_action(req: ActionRequest):
    _require_ops_enabled()

    action_type = (req.action_type or "").strip()
    if not action_type:
        raise HTTPException(status_code=400, detail="Missing action_type")

    requires_confirmation = True
    if action_type in ("triage", "logs_tail", "diagnostics", "error_summary", "task_status", "model_sync", "conversation_diagnostics", "mcp_diagnostics", "scheduler_diagnostics", "memory_extraction_diagnostics", "celery_diagnostics"):
        requires_confirmation = False
    if action_type == "reset_seed" and not _destructive_enabled():
        raise HTTPException(status_code=403, detail="Destructive ops disabled")
    if action_type == "git_deploy" and not _git_deploy_enabled():
        raise HTTPException(status_code=403, detail="Git deploy disabled")
    if action_type == "shell_exec" and not _shell_exec_enabled():
        raise HTTPException(status_code=403, detail="Shell exec disabled (set CLOUD_OPS_ENABLE_SHELL=true)")

    action = _pending.create(
        action_type=action_type,
        payload=req.payload or {},
        requires_confirmation=requires_confirmation,
    )

    write_ops_audit_event(
        {
            "event": "ops_action_requested",
            "action_id": action.action_id,
            "action_type": action.action_type,
            "requires_confirmation": action.requires_confirmation,
        }
    )

    return ActionRequestResponse(
        action_id=action.action_id,
        requires_confirmation=action.requires_confirmation,
        confirmation_token=action.confirmation_token if action.requires_confirmation else None,
    )


class ActionConfirmRequest(BaseModel):
    action_id: str
    confirmation_token: Optional[str] = None


class ActionConfirmResponse(BaseModel):
    ok: bool
    exit_code: int
    stdout: str = ""
    stderr: str = ""


@router.post("/actions/confirm", response_model=ActionConfirmResponse, dependencies=[Depends(require_ops_api_key)])
def confirm_action(req: ActionConfirmRequest):
    _require_ops_enabled()

    action_id = (req.action_id or "").strip()
    token = (req.confirmation_token or "").strip()
    if not action_id:
        raise HTTPException(status_code=400, detail="Missing action_id")

    action = _pending.consume(action_id)
    if not action:
        raise HTTPException(status_code=404, detail="Action not found or expired")

    if action.requires_confirmation:
        if not token:
            raise HTTPException(status_code=400, detail="Missing confirmation_token")
        if token != action.confirmation_token:
            raise HTTPException(status_code=403, detail="Invalid confirmation token")

    target = OpsTargetFactory.get_target(project_root=Path.cwd())

    # Execute known action types
    if action.action_type == "reset_seed":
        profile = str((action.payload or {}).get("profile") or "").strip()
        result = target.run_reset_seed_profile(profile=profile)
        write_ops_audit_event(
            {
                "event": "ops_action_executed",
                "action_id": action.action_id,
                "action_type": action.action_type,
                "profile": profile,
                "ok": result.ok,
                "exit_code": result.exit_code,
            }
        )
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "triage":
        tail_lines = int((action.payload or {}).get("tail_lines") or 200)
        result = target.run_triage(tail_lines=tail_lines)
        write_ops_audit_event(
            {
                "event": "ops_action_executed",
                "action_id": action.action_id,
                "action_type": action.action_type,
                "tail_lines": tail_lines,
                "ok": result.ok,
                "exit_code": result.exit_code,
            }
        )
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "logs_tail":
        service = str((action.payload or {}).get("service") or "").strip()
        tail_lines = int((action.payload or {}).get("tail_lines") or 200)
        if not service:
            raise HTTPException(status_code=400, detail="Missing payload.service")
        result = target.run_logs_tail(service=service, tail_lines=tail_lines)
        write_ops_audit_event(
            {
                "event": "ops_action_executed",
                "action_id": action.action_id,
                "action_type": action.action_type,
                "service": service,
                "tail_lines": tail_lines,
                "ok": result.ok,
                "exit_code": result.exit_code,
            }
        )
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "git_deploy":
        if not _git_deploy_enabled():
            raise HTTPException(status_code=403, detail="Git deploy disabled")
        repo_url = str((action.payload or {}).get("repo_url") or "").strip()
        repo_ref = str((action.payload or {}).get("repo_ref") or "main").strip() or "main"
        timeout_seconds = int((action.payload or {}).get("timeout_seconds") or 1800)
        if not repo_url:
            raise HTTPException(status_code=400, detail="Missing payload.repo_url")
        result = target.run_git_deploy(repo_url=repo_url, repo_ref=repo_ref, timeout_seconds=timeout_seconds)
        write_ops_audit_event(
            {
                "event": "ops_action_executed",
                "action_id": action.action_id,
                "action_type": action.action_type,
                "repo_ref": repo_ref,
                "ok": result.ok,
                "exit_code": result.exit_code,
            }
        )
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    # In-process diagnostics (no sidecar needed)
    if action.action_type == "diagnostics":
        result = _run_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "error_summary":
        hours = int((action.payload or {}).get("hours") or 24)
        result = _run_error_summary(hours)
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "error_summary", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "task_status":
        result = _run_task_status(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "task_status", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "model_sync":
        provider = str((action.payload or {}).get("provider") or "openrouter").strip()
        result = _run_model_sync(provider)
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "model_sync", "ok": result.ok, "provider": provider})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "conversation_diagnostics":
        result = _run_conversation_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "conversation_diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "mcp_diagnostics":
        result = _run_mcp_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "mcp_diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "scheduler_diagnostics":
        result = _run_scheduler_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "scheduler_diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "memory_extraction_diagnostics":
        result = _run_memory_extraction_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "memory_extraction_diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "celery_diagnostics":
        result = _run_celery_diagnostics(action.payload or {})
        write_ops_audit_event({"event": "ops_action_executed", "action_id": action.action_id, "action_type": "celery_diagnostics", "ok": result.ok})
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    if action.action_type == "shell_exec":
        if not _shell_exec_enabled():
            raise HTTPException(status_code=403, detail="Shell exec disabled")
        command = str((action.payload or {}).get("command") or "").strip()
        timeout_seconds = int((action.payload or {}).get("timeout_seconds") or 60)
        working_dir = str((action.payload or {}).get("working_dir") or "").strip()
        if not command:
            raise HTTPException(status_code=400, detail="Missing payload.command")
        result = target.run_shell_exec(command=command, timeout_seconds=timeout_seconds, working_dir=working_dir)
        write_ops_audit_event({
            "event": "ops_action_executed",
            "action_id": action.action_id,
            "action_type": "shell_exec",
            "command": command[:200],  # Truncate for audit log
            "ok": result.ok,
            "exit_code": result.exit_code,
        })
        return ActionConfirmResponse(ok=result.ok, exit_code=result.exit_code, stdout=result.stdout, stderr=result.stderr)

    raise HTTPException(status_code=400, detail=f"Unknown action_type: {action.action_type}")


class _DiagnosticResult:
    """Simple result holder for in-process diagnostics."""
    def __init__(self, ok: bool, exit_code: int, stdout: str, stderr: str = ""):
        self.ok = ok
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


def _run_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """Run in-process diagnostics without needing sidecar."""
    import psutil
    from modules.models import (
        Agent, Conversation, Message, Task, Ecosystem, User, Content,
        ProviderModel, Summary, WorkflowExecution
    )

    diagnostics = {}

    try:
        # System resources
        process = psutil.Process()
        mem_info = process.memory_info()
        diagnostics["process"] = {
            "memory_rss_mb": round(mem_info.rss / 1024 / 1024, 2),
            "memory_vms_mb": round(mem_info.vms / 1024 / 1024, 2),
            "cpu_percent": process.cpu_percent(interval=0.1),
            "threads": process.num_threads(),
            "open_files": len(process.open_files()),
        }

        # System-wide memory
        sys_mem = psutil.virtual_memory()
        diagnostics["system_memory"] = {
            "total_gb": round(sys_mem.total / 1024 / 1024 / 1024, 2),
            "available_gb": round(sys_mem.available / 1024 / 1024 / 1024, 2),
            "percent_used": sys_mem.percent,
        }

    except Exception as e:
        diagnostics["process_error"] = str(e)

    # Database stats
    try:
        db = SessionLocal()
        try:
            # Entity counts
            diagnostics["counts"] = {
                "ecosystems": db.query(func.count(Ecosystem.id)).scalar(),
                "users": db.query(func.count(User.id)).scalar(),
                "agents": db.query(func.count(Agent.id)).scalar(),
                "conversations": db.query(func.count(Conversation.id)).scalar(),
                "messages": db.query(func.count(Message.id)).scalar(),
                "tasks": db.query(func.count(Task.id)).scalar(),
                "content": db.query(func.count(Content.id)).scalar(),
                "provider_models": db.query(func.count(ProviderModel.id)).scalar(),
                "summaries": db.query(func.count(Summary.id)).scalar(),
                "workflow_executions": db.query(func.count(WorkflowExecution.id)).scalar(),
            }

            # Summary breakdown by subject_type
            summary_types = db.query(
                Summary.subject_type,
                func.count(Summary.id)
            ).group_by(Summary.subject_type).all()
            diagnostics["summary_breakdown"] = {
                stype or "unknown": count for stype, count in summary_types
            }

            # Recent workflow executions (last hour)
            wf_cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
            recent_workflows = db.query(
                WorkflowExecution.status,
                func.count(WorkflowExecution.id)
            ).filter(
                WorkflowExecution.started_at >= wf_cutoff
            ).group_by(WorkflowExecution.status).all()
            diagnostics["recent_workflow_executions"] = {
                status or "unknown": count for status, count in recent_workflows
            }

            # Task status breakdown
            task_statuses = db.query(
                Task.status,
                func.count(Task.id)
            ).group_by(Task.status).all()
            diagnostics["task_status_breakdown"] = {
                status: count for status, count in task_statuses
            }

            # Task type breakdown
            task_types = db.query(
                Task.task_type,
                func.count(Task.id)
            ).group_by(Task.task_type).all()
            diagnostics["task_type_breakdown"] = {
                task_type or "unknown": count for task_type, count in task_types
            }

            # Recent failed tasks (last 24h)
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
            failed_recent = db.query(func.count(Task.id)).filter(
                Task.status == "failed",
                Task.updated_at >= cutoff
            ).scalar()
            diagnostics["failed_tasks_24h"] = failed_recent

            # Connection pool status (if available)
            try:
                from modules.database import engine
                pool = engine.pool
                diagnostics["connection_pool"] = {
                    "size": pool.size(),
                    "checkedin": pool.checkedin(),
                    "checkedout": pool.checkedout(),
                    "overflow": pool.overflow(),
                }
            except Exception:
                pass

        finally:
            db.close()

    except Exception as e:
        diagnostics["database_error"] = str(e)

    # Environment info
    diagnostics["environment"] = {
        "ENVIRONMENT": os.getenv("ENVIRONMENT", "unknown"),
        "LOG_LEVEL": os.getenv("LOG_LEVEL", "INFO"),
        "CELERY_ENABLED": os.getenv("CELERY_ENABLED", "false"),
    }

    output = json.dumps(diagnostics, indent=2, default=str)
    return _DiagnosticResult(ok=True, exit_code=0, stdout=output)


def _run_error_summary(hours: int) -> _DiagnosticResult:
    """Summarize errors from the last N hours."""
    from modules.models import Task

    summary = {"hours": hours, "errors": []}

    try:
        db = SessionLocal()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Failed tasks
            failed_tasks = db.query(Task).filter(
                Task.status == "failed",
                Task.updated_at >= cutoff
            ).order_by(Task.updated_at.desc()).limit(50).all()

            task_errors = []
            for t in failed_tasks:
                error_msg = None
                if t.result and isinstance(t.result, dict):
                    error_msg = t.result.get("error") or t.result.get("message")
                task_errors.append({
                    "id": t.id,
                    "task_type": t.task_type,
                    "error": error_msg or "Unknown error",
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                })
            summary["failed_tasks"] = task_errors
            summary["failed_task_count"] = len(failed_tasks)

            # Error type grouping
            error_types: Dict[str, int] = {}
            for te in task_errors:
                err = te.get("error", "Unknown")[:100]
                error_types[err] = error_types.get(err, 0) + 1
            summary["error_type_counts"] = dict(sorted(
                error_types.items(),
                key=lambda x: x[1],
                reverse=True
            )[:10])

            # Tasks by type that failed
            failed_by_type = db.query(
                Task.task_type,
                func.count(Task.id)
            ).filter(
                Task.status == "failed",
                Task.updated_at >= cutoff
            ).group_by(Task.task_type).all()
            summary["failed_by_type"] = {
                task_type or "unknown": count for task_type, count in failed_by_type
            }

        finally:
            db.close()

    except Exception as e:
        summary["database_error"] = str(e)

    output = json.dumps(summary, indent=2, default=str)
    return _DiagnosticResult(ok=True, exit_code=0, stdout=output)


def _run_task_status(payload: Dict[str, Any]) -> _DiagnosticResult:
    """Get detailed task queue and execution status."""
    from modules.models import Task

    limit = int(payload.get("limit", 20))
    status_info: Dict[str, Any] = {}

    try:
        db = SessionLocal()
        try:
            # Task status summary
            task_summary = db.query(
                Task.status,
                Task.task_type,
                func.count(Task.id)
            ).group_by(Task.status, Task.task_type).all()

            by_status: Dict[str, Dict[str, int]] = {}
            for status, task_type, count in task_summary:
                if status not in by_status:
                    by_status[status] = {}
                by_status[status][task_type or "unknown"] = count
            status_info["tasks_by_status_and_type"] = by_status

            # Recent tasks
            recent_tasks = db.query(Task).order_by(
                Task.updated_at.desc()
            ).limit(limit).all()

            status_info["recent_tasks"] = [
                {
                    "id": t.id,
                    "task_type": t.task_type,
                    "status": t.status,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                }
                for t in recent_tasks
            ]

            # Pending/running counts
            status_info["queue_status"] = {
                "pending_tasks": db.query(func.count(Task.id)).filter(
                    Task.status == "pending"
                ).scalar(),
                "running_tasks": db.query(func.count(Task.id)).filter(
                    Task.status == "running"
                ).scalar(),
                "completed_tasks": db.query(func.count(Task.id)).filter(
                    Task.status == "completed"
                ).scalar(),
                "failed_tasks": db.query(func.count(Task.id)).filter(
                    Task.status == "failed"
                ).scalar(),
            }

        finally:
            db.close()

    except Exception as e:
        status_info["database_error"] = str(e)

    output = json.dumps(status_info, indent=2, default=str)
    return _DiagnosticResult(ok=True, exit_code=0, stdout=output)


def _run_model_sync(provider: str) -> _DiagnosticResult:
    """Sync models from a provider API (e.g., openrouter) to populate ProviderModel table."""
    from modules.providers.model_metadata import sync_models_from_provider_api

    result_info: Dict[str, Any] = {"provider": provider}

    try:
        db = SessionLocal()
        try:
            sync_result = sync_models_from_provider_api(db, provider, ecosystem_id=1)

            if sync_result.get("success", False):
                result_info["success"] = True
                result_info["synced_count"] = sync_result.get("synced_count", 0)
                result_info["updated_count"] = sync_result.get("updated_count", 0)
                result_info["message"] = f"Synced {result_info['synced_count']} models from {provider}"
            else:
                result_info["success"] = False
                result_info["error"] = sync_result.get("error", "Unknown error during sync")
        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(
            ok=result_info.get("success", False),
            exit_code=0 if result_info.get("success", False) else 1,
            stdout=output
        )

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


def _run_conversation_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """
    Fetch and analyze conversations for remote diagnostics.

    Payload options:
        limit: int (default 25, max 100)
        ecosystem_id: int (optional, filter by ecosystem)
        ecosystem_slug: str (optional, filter by ecosystem slug)
        agent_id: int (optional, filter by agent)
        agent_name: str (optional, filter by agent name pattern)
        conversation_type: str (optional, e.g., "user-agent", "agent-agent", "autonomy")
        status: str (optional, e.g., "active", "completed", "failed")
        search: str (optional, search in title/content)
        hours: int (optional, only conversations from last N hours)
        include_messages: bool (default True)
        include_mcp_logs: bool (default True)
        include_empty_only: bool (default False, show only conversations with 0 messages)
        include_errors_only: bool (default False, show only conversations with errors)
        format: str (default "summary", options: "summary", "full", "json")
    """
    from sqlalchemy import or_
    from modules.models import (
        Agent, Conversation, Message, Ecosystem, Summary, MCPToolCallLog, LogEntry
    )
    from modules.conversations.diagnostics_export import (
        build_conversation_export,
        fetch_mcp_tool_call_logs,
        fetch_diagnostic_logs,
    )

    result_info: Dict[str, Any] = {"success": True, "filters_applied": {}}

    try:
        db = SessionLocal()
        try:
            # Parse payload options
            limit = min(int(payload.get("limit", 25)), 100)
            ecosystem_id = payload.get("ecosystem_id")
            ecosystem_slug = payload.get("ecosystem_slug")
            agent_id = payload.get("agent_id")
            agent_name = payload.get("agent_name")
            conversation_type = payload.get("conversation_type")
            conv_status = payload.get("status")
            search = payload.get("search")
            hours = payload.get("hours")
            include_messages = payload.get("include_messages", True)
            include_mcp_logs = payload.get("include_mcp_logs", True)
            include_empty_only = payload.get("include_empty_only", False)
            include_errors_only = payload.get("include_errors_only", False)
            output_format = payload.get("format", "summary")

            # Build query
            query = db.query(Conversation)

            # Ecosystem filter (by ID or slug)
            if ecosystem_id:
                query = query.filter(Conversation.ecosystem_id == int(ecosystem_id))
                result_info["filters_applied"]["ecosystem_id"] = ecosystem_id
            elif ecosystem_slug:
                eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
                if eco:
                    query = query.filter(Conversation.ecosystem_id == eco.id)
                    result_info["filters_applied"]["ecosystem_slug"] = ecosystem_slug
                    result_info["filters_applied"]["ecosystem_id_resolved"] = eco.id
                else:
                    result_info["warning"] = f"Ecosystem slug '{ecosystem_slug}' not found"

            # Agent filter (by ID or name pattern)
            if agent_id:
                query = query.filter(Conversation.agent_id == int(agent_id))
                result_info["filters_applied"]["agent_id"] = agent_id
            elif agent_name:
                # Find agents matching name pattern
                matching_agents = db.query(Agent.id).filter(
                    Agent.name.ilike(f"%{agent_name}%")
                ).all()
                if matching_agents:
                    agent_ids = [a.id for a in matching_agents]
                    query = query.filter(Conversation.agent_id.in_(agent_ids))
                    result_info["filters_applied"]["agent_name"] = agent_name
                    result_info["filters_applied"]["agent_ids_matched"] = agent_ids
                else:
                    result_info["warning"] = f"No agents matching name '{agent_name}'"

            # Conversation type filter
            if conversation_type:
                type_variants = [
                    conversation_type,
                    conversation_type.replace("-", "_"),
                    conversation_type.replace("_", "-")
                ]
                query = query.filter(Conversation.conversation_type.in_(type_variants))
                result_info["filters_applied"]["conversation_type"] = conversation_type

            # Status filter
            if conv_status:
                query = query.filter(Conversation.status == conv_status)
                result_info["filters_applied"]["status"] = conv_status

            # Time filter
            if hours:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=int(hours))
                query = query.filter(Conversation.created_at >= cutoff)
                result_info["filters_applied"]["hours"] = hours

            # Search filter
            if search:
                search_pattern = f"%{search}%"
                query = query.filter(
                    or_(
                        Conversation.title.ilike(search_pattern),
                        Conversation.id.in_(
                            db.query(Message.conversation_id).filter(
                                Message.content.ilike(search_pattern)
                            ).distinct()
                        )
                    )
                )
                result_info["filters_applied"]["search"] = search

            # Order by most recent
            query = query.order_by(Conversation.created_at.desc())

            # Get conversations
            conversations = query.limit(limit * 2 if include_empty_only or include_errors_only else limit).all()

            # Build export data
            export_data = []
            for conv in conversations:
                # Get message count
                message_count = db.query(func.count(Message.id)).filter(
                    Message.conversation_id == conv.id
                ).scalar() or 0

                # Apply post-query filters
                if include_empty_only and message_count > 0:
                    continue
                if len(export_data) >= limit:
                    break

                # Check for errors if filtering
                has_errors = False
                if include_errors_only:
                    error_count = db.query(func.count(LogEntry.id)).filter(
                        LogEntry.conversation_id == conv.id,
                        LogEntry.level >= 40  # ERROR or higher
                    ).scalar() or 0
                    has_errors = error_count > 0
                    if not has_errors:
                        continue

                agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()

                # Get messages if requested
                messages = []
                if include_messages:
                    messages = db.query(Message).filter(
                        Message.conversation_id == conv.id
                    ).order_by(Message.created_at.asc()).all()

                # Get summary if available
                summary = db.query(Summary).filter(
                    Summary.subject_type == "conversation",
                    Summary.subject_id == conv.id
                ).first()

                # Get MCP logs if requested
                mcp_logs = []
                if include_mcp_logs:
                    mcp_logs = fetch_mcp_tool_call_logs(db=db, conversation_id=conv.id, limit=50)

                # Get diagnostic logs
                diagnostic_logs = fetch_diagnostic_logs(db=db, conversation_id=conv.id, diagnostic_log_limit=50)

                # Build conversation data
                conv_data = build_conversation_export(
                    conv=conv,
                    agent=agent,
                    messages=messages,
                    summary=summary,
                    include_mcp_tool_call_logs=include_mcp_logs,
                    include_message_debug_fields=False,  # Keep output size manageable
                    include_diagnostic_logs=True,
                    diagnostic_log_limit=50,
                    mcp_tool_call_logs=mcp_logs,
                    diagnostic_logs=diagnostic_logs,
                    actual_message_count=message_count,
                )

                # Add ecosystem info
                conv_data["ecosystem"] = {
                    "id": ecosystem.id if ecosystem else None,
                    "slug": ecosystem.slug if ecosystem else None,
                    "name": ecosystem.name if ecosystem else None,
                }

                # Add error indicators
                if include_errors_only or output_format == "summary":
                    error_logs = [l for l in diagnostic_logs if l.get("level", 0) >= 40]
                    conv_data["error_count"] = len(error_logs)
                    if error_logs:
                        conv_data["error_preview"] = [
                            {"message": l.get("message", "")[:200], "error_type": l.get("error_type")}
                            for l in error_logs[:3]
                        ]

                export_data.append(conv_data)

            result_info["conversation_count"] = len(export_data)
            result_info["total_messages"] = sum(c.get("message_count", 0) for c in export_data)

            # Format output based on requested format
            if output_format == "json":
                result_info["conversations"] = export_data
            elif output_format == "full":
                result_info["conversations"] = export_data
            else:  # summary format
                # Provide a compact summary view
                summary_data = []
                for conv in export_data:
                    summary_item = {
                        "id": conv.get("id"),
                        "title": conv.get("title", "")[:60],
                        "type": conv.get("conversation_type"),
                        "status": conv.get("status"),
                        "ecosystem": conv.get("ecosystem", {}).get("slug"),
                        "agent": conv.get("agent", {}).get("name"),
                        "messages": conv.get("message_count", 0),
                        "created_at": conv.get("created_at"),
                        "mcp_tools_used": len(conv.get("mcp_tool_call_logs", [])),
                        "error_count": conv.get("error_count", 0),
                    }
                    if conv.get("error_preview"):
                        summary_item["errors"] = conv["error_preview"]
                    if conv.get("summary") and conv["summary"].get("content"):
                        summary_item["summary_preview"] = conv["summary"]["content"][:150]
                    summary_data.append(summary_item)
                result_info["conversations"] = summary_data

            # Add aggregate stats
            if export_data:
                result_info["stats"] = {
                    "conversations_with_messages": sum(1 for c in export_data if c.get("message_count", 0) > 0),
                    "conversations_without_messages": sum(1 for c in export_data if c.get("message_count", 0) == 0),
                    "conversations_with_errors": sum(1 for c in export_data if c.get("error_count", 0) > 0),
                    "total_mcp_tool_calls": sum(len(c.get("mcp_tool_call_logs", [])) for c in export_data),
                    "unique_agents": len(set(c.get("agent", {}).get("id") for c in export_data if c.get("agent"))),
                    "unique_ecosystems": len(set(c.get("ecosystem", {}).get("id") for c in export_data if c.get("ecosystem"))),
                }

                # By conversation type breakdown
                type_counts: Dict[str, int] = {}
                for c in export_data:
                    ct = c.get("conversation_type", "unknown")
                    type_counts[ct] = type_counts.get(ct, 0) + 1
                result_info["stats"]["by_type"] = type_counts

        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=True, exit_code=0, stdout=output)

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        import traceback
        result_info["traceback"] = traceback.format_exc()
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


def _run_mcp_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """
    Diagnose MCP tool availability issues for agents.

    Payload options:
        agent_id: int (optional, check specific agent)
        agent_name: str (optional, find agent by name pattern)
        tool_name: str (optional, check specific tool availability)
        ecosystem_id: int (optional, filter by ecosystem)
        include_all_tools: bool (default False, list all discovered tools)
        include_permissions: bool (default True, include permission details)
        check_discovery: bool (default False, attempt fresh discovery)
    """
    from modules.models import (
        Agent, MCPServerInstance, MCPDiscoveredTool, AgentMCPPermission, Ecosystem
    )
    from sqlalchemy import or_

    result_info: Dict[str, Any] = {"success": True, "filters_applied": {}}

    try:
        db = SessionLocal()
        try:
            # Parse payload
            agent_id = payload.get("agent_id")
            agent_name = payload.get("agent_name")
            tool_name = payload.get("tool_name")
            ecosystem_id = payload.get("ecosystem_id")
            include_all_tools = payload.get("include_all_tools", False)
            include_permissions = payload.get("include_permissions", True)
            check_discovery = payload.get("check_discovery", False)

            # ----- MCP Server Overview -----
            servers = db.query(MCPServerInstance).all()
            server_info = []
            for s in servers:
                tool_count = db.query(func.count(MCPDiscoveredTool.id)).filter(
                    MCPDiscoveredTool.server_instance_id == s.id
                ).scalar() or 0
                eco = db.query(Ecosystem).filter(Ecosystem.id == s.ecosystem_id).first() if s.ecosystem_id else None
                server_info.append({
                    "id": s.id,
                    "instance_name": s.instance_name,
                    "definition_slug": getattr(s, "definition_slug", None),
                    "ecosystem_id": s.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else "platform-wide",
                    "enabled": s.enabled,
                    "status": getattr(s, "status", None),
                    "discovered_tool_count": tool_count,
                    "last_seen": s.last_seen.isoformat() if getattr(s, "last_seen", None) else None,
                })
            result_info["mcp_servers"] = server_info
            result_info["mcp_servers_summary"] = {
                "total": len(servers),
                "enabled": sum(1 for s in servers if s.enabled),
                "with_tools": sum(1 for si in server_info if si["discovered_tool_count"] > 0),
                "without_tools": sum(1 for si in server_info if si["discovered_tool_count"] == 0),
            }

            # ----- Discovered Tools Overview -----
            total_tools = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
            result_info["total_discovered_tools"] = total_tools

            if include_all_tools:
                all_tools = db.query(MCPDiscoveredTool).order_by(
                    MCPDiscoveredTool.server_instance_id,
                    MCPDiscoveredTool.tool_name
                ).all()
                result_info["all_tools"] = [
                    {
                        "id": t.id,
                        "tool_name": t.tool_name,
                        "server_instance_id": t.server_instance_id,
                        "description": (t.description or "")[:200],
                    }
                    for t in all_tools
                ]

            # ----- Check Specific Tool -----
            if tool_name:
                result_info["filters_applied"]["tool_name"] = tool_name
                matching_tools = db.query(MCPDiscoveredTool).filter(
                    MCPDiscoveredTool.tool_name.ilike(f"%{tool_name}%")
                ).all()
                result_info["tool_search"] = {
                    "query": tool_name,
                    "found_count": len(matching_tools),
                    "matches": [
                        {
                            "id": t.id,
                            "tool_name": t.tool_name,
                            "server_instance_id": t.server_instance_id,
                            "server_name": next(
                                (s["instance_name"] for s in server_info if s["id"] == t.server_instance_id),
                                "unknown"
                            ),
                            "description": (t.description or "")[:200],
                        }
                        for t in matching_tools
                    ],
                }

            # ----- Agent-Specific Analysis -----
            target_agent = None
            if agent_id:
                target_agent = db.query(Agent).filter(Agent.id == int(agent_id)).first()
                result_info["filters_applied"]["agent_id"] = agent_id
            elif agent_name:
                target_agent = db.query(Agent).filter(
                    Agent.name.ilike(f"%{agent_name}%")
                ).first()
                result_info["filters_applied"]["agent_name"] = agent_name

            if target_agent:
                eco = db.query(Ecosystem).filter(Ecosystem.id == target_agent.ecosystem_id).first()
                result_info["agent"] = {
                    "id": target_agent.id,
                    "name": target_agent.name,
                    "slug": getattr(target_agent, "slug", None),
                    "ecosystem_id": target_agent.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "is_platform_agent": getattr(target_agent, "is_platform_agent", False),
                    "enabled": target_agent.enabled,
                    "tools_configured": list(target_agent.tools) if target_agent.tools else [],
                    "tools_configured_count": len(target_agent.tools) if target_agent.tools else 0,
                }

                # Get accessible MCP tools using DEFAULT-ALLOW logic
                agent_ecosystem_id = target_agent.ecosystem_id
                is_system = getattr(target_agent, "is_platform_agent", False)

                if is_system and ecosystem_id and int(ecosystem_id) != agent_ecosystem_id:
                    # System agent in cross-ecosystem context
                    ecosystem_filter = or_(
                        MCPServerInstance.ecosystem_id == int(ecosystem_id),
                        MCPServerInstance.ecosystem_id == agent_ecosystem_id,
                        MCPServerInstance.ecosystem_id == None
                    )
                else:
                    ecosystem_filter = or_(
                        MCPServerInstance.ecosystem_id == agent_ecosystem_id,
                        MCPServerInstance.ecosystem_id == None
                    )

                accessible_tools = db.query(MCPDiscoveredTool).join(MCPServerInstance).filter(
                    MCPServerInstance.enabled == True,
                    ecosystem_filter
                ).all()

                result_info["agent"]["accessible_mcp_tools_count"] = len(accessible_tools)
                result_info["agent"]["accessible_mcp_tools"] = [
                    {
                        "tool_name": t.tool_name,
                        "server_instance_id": t.server_instance_id,
                        "server_name": next(
                            (s["instance_name"] for s in server_info if s["id"] == t.server_instance_id),
                            "unknown"
                        ),
                    }
                    for t in accessible_tools
                ]

                # Check which configured tools are missing from MCP
                if target_agent.tools:
                    accessible_names = {t.tool_name for t in accessible_tools}
                    configured_tools = list(target_agent.tools)
                    missing_tools = [t for t in configured_tools if t not in accessible_names]
                    found_tools = [t for t in configured_tools if t in accessible_names]

                    result_info["agent"]["tool_availability"] = {
                        "configured": configured_tools,
                        "found_in_mcp": found_tools,
                        "missing_from_mcp": missing_tools,
                        "mcp_coverage_percent": round(len(found_tools) / len(configured_tools) * 100, 1) if configured_tools else 100,
                    }

                # Check permissions (exceptions)
                if include_permissions:
                    permissions = db.query(AgentMCPPermission).filter(
                        AgentMCPPermission.agent_id == target_agent.id
                    ).all()
                    result_info["agent"]["mcp_permissions"] = [
                        {
                            "mcp_instance_id": p.mcp_instance_id,
                            "enabled": p.enabled,
                            "allowed_tools": p.allowed_tools,
                            "denied_tools": p.denied_tools,
                        }
                        for p in permissions
                    ]
                    result_info["agent"]["has_explicit_denials"] = any(not p.enabled for p in permissions)

            # ----- Fresh Discovery Check -----
            if check_discovery:
                from modules.mcp.tool_discovery import get_tool_discovery_service
                discovery_service = get_tool_discovery_service()

                # Find servers with no discovered tools
                servers_missing = [s for s in server_info if s["discovered_tool_count"] == 0 and s["enabled"]]
                result_info["discovery_check"] = {
                    "servers_checked": len(servers_missing),
                    "results": [],
                }

                import asyncio
                for srv in servers_missing[:3]:  # Limit to 3 servers
                    try:
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            discovery_result = loop.run_until_complete(
                                discovery_service.discover_and_sync_tools(srv["id"], force_refresh=True)
                            )
                        finally:
                            loop.close()
                        result_info["discovery_check"]["results"].append({
                            "server_id": srv["id"],
                            "server_name": srv["instance_name"],
                            "success": discovery_result.get("success", False),
                            "tools_discovered": discovery_result.get("tools_discovered", 0),
                            "error": discovery_result.get("error"),
                        })
                    except Exception as e:
                        result_info["discovery_check"]["results"].append({
                            "server_id": srv["id"],
                            "server_name": srv["instance_name"],
                            "success": False,
                            "error": str(e),
                        })

        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=True, exit_code=0, stdout=output)

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        import traceback
        result_info["traceback"] = traceback.format_exc()
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


def _run_scheduler_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """Get detailed scheduler and task executor diagnostics."""
    from modules.models import Task
    from modules.scheduler import get_unified_task_scheduler

    result_info: Dict[str, Any] = {
        "success": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        db = SessionLocal()
        try:
            unified_scheduler = get_unified_task_scheduler()
            scheduler_running = getattr(unified_scheduler, "is_running", False)

            result_info["scheduler"] = {
                "running": scheduler_running,
                "executor_loop_active": getattr(unified_scheduler, "_executor_task", None) is not None,
                "scheduler_type": "unified",
            }

            # APScheduler jobs - try to get from unified scheduler
            apscheduler_jobs = []
            underlying_scheduler = None
            if unified_scheduler:
                underlying_scheduler = getattr(unified_scheduler, "scheduler", None)
            if underlying_scheduler and hasattr(underlying_scheduler, "get_jobs"):
                try:
                    for job in underlying_scheduler.get_jobs():
                        apscheduler_jobs.append({
                            "id": job.id,
                            "name": job.name,
                            "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
                            "trigger": str(job.trigger),
                        })
                except Exception as e:
                    result_info["apscheduler_error"] = str(e)
            result_info["apscheduler_jobs"] = apscheduler_jobs
            result_info["apscheduler_job_count"] = len(apscheduler_jobs)

            # Task queue breakdown by status
            status_counts = db.query(
                Task.status,
                func.count(Task.id)
            ).group_by(Task.status).all()
            result_info["task_status_counts"] = {
                status or "null": count for status, count in status_counts
            }

            # Queued tasks waiting to execute (status = queued or pending)
            queued_tasks = db.query(Task).filter(
                Task.status.in_(["queued", "pending"])
            ).order_by(Task.created_at.asc()).limit(20).all()

            result_info["queued_tasks"] = [
                {
                    "id": t.id,
                    "task_type": t.task_type,
                    "function_name": t.function_name,
                    "status": t.status,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                    "scheduled_for": t.scheduled_for.isoformat() if t.scheduled_for else None,
                    "ecosystem_id": t.ecosystem_id,
                }
                for t in queued_tasks
            ]
            result_info["queued_count"] = len(queued_tasks)

            # Running tasks
            running_tasks = db.query(Task).filter(
                Task.status.in_(["running", "started"])
            ).all()
            result_info["running_tasks"] = [
                {
                    "id": t.id,
                    "task_type": t.task_type,
                    "function_name": t.function_name,
                    "started_at": t.updated_at.isoformat() if t.updated_at else None,
                }
                for t in running_tasks
            ]
            result_info["running_count"] = len(running_tasks)

            # Scheduled tasks (future execution)
            scheduled_tasks = db.query(Task).filter(
                Task.status == "scheduled"
            ).order_by(Task.scheduled_for.asc().nullsfirst()).limit(30).all()

            result_info["scheduled_tasks_sample"] = [
                {
                    "id": t.id,
                    "task_type": t.task_type,
                    "function_name": t.function_name,
                    "scheduled_for": t.scheduled_for.isoformat() if t.scheduled_for else None,
                    "ecosystem_id": t.ecosystem_id,
                }
                for t in scheduled_tasks[:10]
            ]
            result_info["scheduled_count"] = len(scheduled_tasks)

            # Recent completed tasks (last hour)
            cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
            recent_completed = db.query(Task).filter(
                Task.status == "completed",
                Task.updated_at >= cutoff
            ).count()
            result_info["completed_last_hour"] = recent_completed

            # Recent failed tasks
            recent_failed = db.query(Task).filter(
                Task.status == "failed",
                Task.updated_at >= cutoff
            ).all()
            result_info["failed_last_hour"] = len(recent_failed)
            result_info["failed_tasks"] = [
                {
                    "id": t.id,
                    "task_type": t.task_type,
                    "function_name": t.function_name,
                    "error": (t.result.get("error") if t.result and isinstance(t.result, dict) else None) or "Unknown",
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                }
                for t in recent_failed[:10]
            ]

            # Task type breakdown for scheduled
            scheduled_by_type = db.query(
                Task.task_type,
                func.count(Task.id)
            ).filter(
                Task.status == "scheduled"
            ).group_by(Task.task_type).all()
            result_info["scheduled_by_type"] = {
                task_type or "unknown": count for task_type, count in scheduled_by_type
            }

            # Social task status specifically
            social_tasks = db.query(Task).filter(
                Task.task_type.in_(["agent_check_in", "agent_autonomy_moment", "social"])
            ).all()
            social_by_status = {}
            for t in social_tasks:
                status = t.status or "unknown"
                social_by_status[status] = social_by_status.get(status, 0) + 1
            result_info["social_tasks"] = {
                "total": len(social_tasks),
                "by_status": social_by_status,
            }

            # Memory/summary task status
            memory_tasks = db.query(Task).filter(
                Task.task_type.in_(["memory_extraction", "summary", "summarization"])
            ).all()
            memory_by_status = {}
            for t in memory_tasks:
                status = t.status or "unknown"
                memory_by_status[status] = memory_by_status.get(status, 0) + 1
            result_info["memory_tasks"] = {
                "total": len(memory_tasks),
                "by_status": memory_by_status,
            }

        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=True, exit_code=0, stdout=output)

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        import traceback
        result_info["traceback"] = traceback.format_exc()
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


def _run_memory_extraction_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """Get memory extraction system diagnostics."""
    from modules.models import MemoryExtractionTracking, AgentMemory, Ecosystem
    from modules.cascading_config import CascadingConfigManager

    result_info: Dict[str, Any] = {
        "success": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        db = SessionLocal()
        try:
            # Extraction status breakdown
            status_counts = db.query(
                MemoryExtractionTracking.extraction_status,
                func.count(MemoryExtractionTracking.id)
            ).group_by(MemoryExtractionTracking.extraction_status).all()

            result_info["extraction_status"] = {
                status or "unknown": count for status, count in status_counts
            }
            result_info["total_extractions"] = sum(c for _, c in status_counts)

            # Total memories
            result_info["total_memories"] = db.query(func.count(AgentMemory.id)).scalar() or 0

            # Memories by ecosystem
            memories_by_eco = db.query(
                AgentMemory.ecosystem_id,
                func.count(AgentMemory.id)
            ).group_by(AgentMemory.ecosystem_id).all()
            result_info["memories_by_ecosystem"] = {
                eco_id: count for eco_id, count in memories_by_eco
            }

            # Check model config for each ecosystem
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
            config_manager = CascadingConfigManager(db)

            ecosystem_configs = []
            missing_config = []

            for eco in ecosystems:
                try:
                    model_config = config_manager.get_default_model_config(
                        ecosystem_id=eco.id,
                        capability="text_generation"
                    )
                    has_config = model_config is not None and model_config.get("provider") and model_config.get("model")

                    eco_info = {
                        "id": eco.id,
                        "name": eco.name,
                        "has_text_generation": has_config,
                        "provider": model_config.get("provider") if model_config else None,
                        "model": model_config.get("model") if model_config else None,
                    }
                    ecosystem_configs.append(eco_info)

                    if not has_config:
                        missing_config.append(eco.name)
                except Exception as e:
                    missing_config.append(f"{eco.name} (error)")
                    ecosystem_configs.append({
                        "id": eco.id,
                        "name": eco.name,
                        "has_text_generation": False,
                        "error": str(e)[:100],
                    })

            result_info["ecosystem_configs"] = ecosystem_configs
            result_info["ecosystems_missing_config"] = missing_config

            # Message count distribution for pending extractions
            # (extractions only run when messages_since_extraction >= 3)
            pending_counts = db.query(
                MemoryExtractionTracking.messages_since_extraction,
                func.count(MemoryExtractionTracking.id)
            ).filter(
                MemoryExtractionTracking.extraction_status == "pending"
            ).group_by(MemoryExtractionTracking.messages_since_extraction).all()

            result_info["pending_message_distribution"] = {
                msg_count: count for msg_count, count in sorted(pending_counts)
            }

            # Count how many are actually eligible (>= 3 messages)
            eligible_count = sum(
                count for msg_count, count in pending_counts if msg_count >= 3
            )
            result_info["eligible_for_extraction"] = eligible_count

            # Recent failed extractions
            failed = db.query(MemoryExtractionTracking).filter(
                MemoryExtractionTracking.extraction_status == "failed"
            ).order_by(MemoryExtractionTracking.updated_at.desc()).limit(5).all()

            result_info["recent_failures"] = [
                {
                    "ecosystem_id": f.ecosystem_id,
                    "conversation_id": f.conversation_id,
                    "error_count": f.error_count,
                    "last_error": (f.last_error[:200] if f.last_error else None),
                }
                for f in failed
            ]

            # Stale pending extractions (lots of messages waiting)
            stale = db.query(MemoryExtractionTracking).filter(
                MemoryExtractionTracking.extraction_status == "pending",
                MemoryExtractionTracking.messages_since_extraction >= 5
            ).order_by(MemoryExtractionTracking.messages_since_extraction.desc()).limit(5).all()

            result_info["stale_pending"] = [
                {
                    "ecosystem_id": s.ecosystem_id,
                    "conversation_id": s.conversation_id,
                    "messages_waiting": s.messages_since_extraction,
                }
                for s in stale
            ]

        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=True, exit_code=0, stdout=output)

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        import traceback
        result_info["traceback"] = traceback.format_exc()
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


def _run_celery_diagnostics(payload: Dict[str, Any]) -> _DiagnosticResult:
    """Get Celery worker and beat diagnostics."""
    from modules.models import Summary, WorkflowExecution, LangGraphWorkflow

    result_info: Dict[str, Any] = {
        "success": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        db = SessionLocal()
        try:
            # Check if celery app is accessible
            try:
                from modules.celery_app import celery_app
                result_info["celery_app_loaded"] = True

                # Get registered tasks
                registered_tasks = list(celery_app.tasks.keys())
                summary_tasks = [t for t in registered_tasks if 'summary' in t.lower()]
                result_info["summary_related_tasks"] = summary_tasks
                result_info["total_registered_tasks"] = len(registered_tasks)

                # Get beat schedule
                beat_schedule = getattr(celery_app.conf, 'beat_schedule', {})
                result_info["beat_schedule_count"] = len(beat_schedule)
                result_info["beat_schedule_tasks"] = list(beat_schedule.keys())

                # Try to inspect active workers
                try:
                    inspect = celery_app.control.inspect(timeout=2.0)
                    active = inspect.active()
                    scheduled = inspect.scheduled()
                    reserved = inspect.reserved()

                    # Get worker names
                    worker_names = list((active or {}).keys())
                    workers_running = len(worker_names) > 0

                    # Top-level celery status (matches scheduler diagnostics pattern)
                    result_info["celery"] = {
                        "running": workers_running,
                        "worker_count": len(worker_names),
                        "worker_names": worker_names,
                        "beat_schedule_loaded": len(beat_schedule) > 0,
                    }

                    result_info["workers"] = {
                        "active_tasks": {k: len(v) for k, v in (active or {}).items()},
                        "scheduled_tasks": {k: len(v) for k, v in (scheduled or {}).items()},
                        "reserved_tasks": {k: len(v) for k, v in (reserved or {}).items()},
                    }
                except Exception as e:
                    result_info["celery"] = {
                        "running": False,
                        "worker_count": 0,
                        "worker_names": [],
                        "inspection_error": str(e),
                    }
                    result_info["worker_inspection_error"] = str(e)

            except Exception as e:
                result_info["celery_app_loaded"] = False
                result_info["celery_app_error"] = str(e)

            # Summary statistics
            result_info["summary_stats"] = {
                "total_summaries": db.query(func.count(Summary.id)).scalar() or 0,
            }

            # Summary breakdown by subject_type
            summary_types = db.query(
                Summary.subject_type,
                func.count(Summary.id)
            ).group_by(Summary.subject_type).all()
            result_info["summary_stats"]["by_type"] = {
                stype or "unknown": count for stype, count in summary_types
            }

            # Check for conversation-analysis and document-summarization workflows
            workflows = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug.in_(['conversation-analysis', 'document-summarization'])
            ).all()
            result_info["summary_workflows"] = [
                {
                    "slug": wf.slug,
                    "is_active": wf.is_active,
                    "ecosystem_id": wf.ecosystem_id,
                    "version": wf.version,
                }
                for wf in workflows
            ]
            result_info["summary_workflows_found"] = len(workflows)

            # Recent workflow executions for summary workflows
            recent_cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
            recent_wf_execs = db.query(WorkflowExecution).join(
                LangGraphWorkflow
            ).filter(
                LangGraphWorkflow.slug.in_(['conversation-analysis', 'document-summarization']),
                WorkflowExecution.started_at >= recent_cutoff
            ).order_by(WorkflowExecution.started_at.desc()).limit(10).all()

            result_info["recent_summary_workflow_executions"] = [
                {
                    "id": ex.id,
                    "workflow_id": ex.workflow_id,
                    "status": ex.status,
                    "started_at": ex.started_at.isoformat() if ex.started_at else None,
                    "error": (ex.error_message[:100] if ex.error_message else None),
                }
                for ex in recent_wf_execs
            ]
            result_info["recent_summary_executions_count"] = len(recent_wf_execs)

            # Check conversations without summaries (sample)
            from modules.models import Conversation
            convos_without_summary = db.query(Conversation).outerjoin(
                Summary,
                (Summary.subject_type == 'conversation') & (Summary.subject_id == Conversation.id)
            ).filter(
                Summary.id == None  # noqa: E711
            ).limit(100).count()
            result_info["conversations_without_summary"] = convos_without_summary

        finally:
            db.close()

        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=True, exit_code=0, stdout=output)

    except Exception as e:
        result_info["success"] = False
        result_info["error"] = str(e)
        import traceback
        result_info["traceback"] = traceback.format_exc()
        output = json.dumps(result_info, indent=2, default=str)
        return _DiagnosticResult(ok=False, exit_code=1, stdout=output, stderr=str(e))


class CiCdTriggerRequest(BaseModel):
    payload: Dict[str, Any] = Field(default_factory=dict)


class CiCdTriggerResponse(BaseModel):
    ok: bool
    status_code: int
    message: str


@router.post("/cicd/trigger", response_model=CiCdTriggerResponse, dependencies=[Depends(require_ops_api_key)])
def trigger_cicd(req: CiCdTriggerRequest):
    _require_ops_enabled()
    if (os.getenv("CLOUD_OPS_ENABLE_CICD") or "").strip().lower() not in ("1", "true", "yes", "on"):
        raise HTTPException(status_code=403, detail="CI/CD triggers disabled")

    provider = CiCdTriggerFactory.get_provider()
    result = provider.trigger(req.payload or {})
    write_ops_audit_event(
        {
            "event": "ops_cicd_trigger",
            "provider": provider.provider_name(),
            "ok": result.ok,
            "status_code": result.status_code,
        }
    )
    return CiCdTriggerResponse(ok=result.ok, status_code=result.status_code, message=result.message)


# ---------------------------------------------------------------------------
# Monitoring Data Helper (for ops analytics)
# ---------------------------------------------------------------------------

def _get_monitoring_data(db) -> Dict[str, Any]:
    """
    Gather real-time monitoring data equivalent to /monitoring page.

    Returns metrics for:
    - Celery task counts and states
    - Event counts (tasks, workflows, agents, errors)
    - Worker status
    - Periodic task health
    - Queue depths
    - Recent task activity
    """
    from datetime import timedelta
    import logging

    logger = logging.getLogger(__name__)
    monitoring: Dict[str, Any] = {}
    time_window = 3600  # Last hour
    cutoff_datetime = datetime.now(timezone.utc) - timedelta(seconds=time_window)

    try:
        from modules.models import (
            Task, Conversation, WorkflowExecution, LogEntry,
            PeriodicTaskHealth, SocialPost,
        )
        from sqlalchemy import case

        # ----- Task Metrics (from scheduler Task table) -----
        try:
            task_rows = db.query(Task).filter(Task.updated_at >= cutoff_datetime).all()

            total_tasks = len(task_rows)
            success_count = sum(1 for t in task_rows if str(getattr(t, "status", "") or "").lower() in ("completed", "success"))
            failure_count = sum(1 for t in task_rows if str(getattr(t, "status", "") or "").lower() == "failed")
            active_count = sum(1 for t in task_rows if str(getattr(t, "status", "") or "").lower() in ("running", "processing", "started"))
            pending_count = sum(1 for t in task_rows if str(getattr(t, "status", "") or "").lower() in ("scheduled", "queued", "pending"))

            # State breakdown
            state_breakdown = {
                "SUCCESS": success_count,
                "FAILURE": failure_count,
                "STARTED": active_count,
                "PENDING": pending_count,
            }

            # Task type breakdown
            task_type_counts = {}
            for t in task_rows:
                fn = str(getattr(t, "function_name", "") or getattr(t, "task_type", "") or "").lower()
                if "rag" in fn or "vector" in fn or "embed" in fn:
                    task_type = "RAG"
                elif "summary" in fn:
                    task_type = "Summary"
                elif "memory" in fn:
                    task_type = "Memory"
                elif "dashboard" in fn:
                    task_type = "Dashboard"
                elif "email" in fn:
                    task_type = "Email"
                elif "adp" in fn:
                    task_type = "A2A"
                elif "social" in fn:
                    task_type = "Social"
                else:
                    task_type = "Other"
                task_type_counts[task_type] = task_type_counts.get(task_type, 0) + 1

            # Calculate metrics
            success_rate = round((success_count / total_tasks * 100), 1) if total_tasks > 0 else 0
            throughput_per_minute = round(total_tasks / (time_window / 60), 2)

            monitoring["task_metrics"] = {
                "total_tasks": total_tasks,
                "success_count": success_count,
                "failure_count": failure_count,
                "active_count": active_count,
                "pending_count": pending_count,
                "success_rate": success_rate,
                "throughput_per_minute": throughput_per_minute,
                "state_breakdown": state_breakdown,
                "task_type_breakdown": task_type_counts,
            }
        except Exception as e:
            monitoring["task_metrics"] = {"error": str(e)}

        # ----- Event Counts -----
        try:
            # Workflow runs
            workflow_count = db.query(WorkflowExecution).filter(
                WorkflowExecution.started_at >= cutoff_datetime
            ).count()

            # Agent conversations
            agent_conv_count = db.query(Conversation).filter(
                Conversation.created_at >= cutoff_datetime
            ).count()

            # Log errors (ERROR=40, CRITICAL=50)
            log_error_count = db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff_datetime,
                LogEntry.level.in_([40, 50])
            ).count()

            # Log warnings (WARNING=30)
            log_warning_count = db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff_datetime,
                LogEntry.level == 30
            ).count()

            # Social posts
            social_count = 0
            try:
                social_count = db.query(SocialPost).filter(
                    SocialPost.created_at >= cutoff_datetime
                ).count()
            except Exception:
                pass

            monitoring["event_counts"] = {
                "all_events": (monitoring.get("task_metrics", {}).get("total_tasks", 0) or 0) + workflow_count + agent_conv_count,
                "tasks": monitoring.get("task_metrics", {}).get("total_tasks", 0) or 0,
                "task_errors": monitoring.get("task_metrics", {}).get("failure_count", 0) or 0,
                "workflows": workflow_count,
                "agents": agent_conv_count,
                "log_errors": log_error_count,
                "log_warnings": log_warning_count,
                "social": social_count,
            }
        except Exception as e:
            monitoring["event_counts"] = {"error": str(e)}

        # ----- Periodic Task Health -----
        try:
            periodic_tasks = db.query(PeriodicTaskHealth).all()
            failing_tasks = [
                {
                    "task_name": t.task_name,
                    "last_status": t.last_status,
                    "last_error": t.last_error[:200] if t.last_error else None,
                    "last_failure_at": t.last_failure_at.isoformat() if t.last_failure_at else None,
                }
                for t in periodic_tasks
                if t.last_status == "failure"
            ]
            monitoring["periodic_tasks"] = {
                "total": len(periodic_tasks),
                "failing": len(failing_tasks),
                "failing_tasks": failing_tasks[:5],  # Limit to 5
            }
        except Exception as e:
            monitoring["periodic_tasks"] = {"error": str(e), "table_available": False}

        # ----- Recent Task Activity (last 10 completed/failed) -----
        try:
            recent_tasks = (
                db.query(Task)
                .filter(Task.status.in_(["completed", "failed", "success"]))
                .order_by(Task.updated_at.desc())
                .limit(10)
                .all()
            )
            monitoring["recent_tasks"] = [
                {
                    "id": t.id,
                    "task_type": getattr(t, "task_type", None),
                    "function_name": getattr(t, "function_name", None),
                    "status": t.status,
                    "ecosystem_id": t.ecosystem_id,
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                    "error_message": (getattr(t, "error_message", None) or "")[:200] if t.status == "failed" else None,
                }
                for t in recent_tasks
            ]
        except Exception as e:
            monitoring["recent_tasks"] = []

        # ----- Summary Generation Status -----
        try:
            # Check recent summary tasks specifically
            summary_tasks = (
                db.query(Task)
                .filter(
                    Task.updated_at >= cutoff_datetime,
                    Task.function_name.ilike("%summary%")
                )
                .order_by(Task.updated_at.desc())
                .limit(20)
                .all()
            )
            summary_success = sum(1 for t in summary_tasks if t.status in ("completed", "success"))
            summary_failed = sum(1 for t in summary_tasks if t.status == "failed")
            summary_pending = sum(1 for t in summary_tasks if t.status in ("pending", "scheduled", "queued"))

            monitoring["summary_tasks"] = {
                "total": len(summary_tasks),
                "success": summary_success,
                "failed": summary_failed,
                "pending": summary_pending,
                "recent": [
                    {
                        "id": t.id,
                        "status": t.status,
                        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                        "error": (getattr(t, "error_message", None) or "")[:200] if t.status == "failed" else None,
                    }
                    for t in summary_tasks[:5]
                ],
            }
        except Exception as e:
            monitoring["summary_tasks"] = {"error": str(e)}

        # ----- Celery Worker Status (best-effort via Redis) -----
        try:
            import redis
            redis_url = resolve_redis_url()
            r = redis.from_url(redis_url, decode_responses=True)

            # Check for Celery worker heartbeats
            worker_keys = r.keys("celery-task-meta-*")
            monitoring["celery"] = {
                "redis_connected": True,
                "recent_task_results": len(worker_keys) if worker_keys else 0,
            }
        except Exception as e:
            monitoring["celery"] = {"redis_connected": False, "error": str(e)}

    except Exception as e:
        monitoring["_error"] = str(e)

    return monitoring


# ---------------------------------------------------------------------------
# Authenticated Analytics Endpoint
# ---------------------------------------------------------------------------

@router.get("/analytics", dependencies=[Depends(require_ops_api_key)])
def get_ops_analytics():
    """
    Authenticated analytics endpoint for remote monitoring.

    Returns extended platform analytics beyond public status:
    - Detailed agent stats (models, providers, activity)
    - LLM cost breakdown
    - Recent errors and warnings
    - Provider health
    - Full integrity report (unsanitized)
    - Model usage breakdown
    """
    import traceback
    try:
        from modules.models import (
            Agent, Ecosystem, User, Conversation, Message, Content, Task,
            LangGraphWorkflow, WorkflowExecution, MCPServerInstance,
            SystemIntegrityReport, DashboardSnapshot, UnifiedCostRecord,
            ProviderModel, EcosystemAPIKey, MCPToolCallLog,
        )
        from sqlalchemy import desc, case
    except Exception as e:
        return {"_error": "Import error"}

    analytics: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": (os.getenv("ENVIRONMENT") or "unknown").strip().lower(),
    }

    db = SessionLocal()
    try:
        # ----- Platform Overview -----
        analytics["platform"] = {
            "ecosystems": db.query(func.count(Ecosystem.id)).scalar() or 0,
            "users": db.query(func.count(User.id)).scalar() or 0,
            "agents_total": db.query(func.count(Agent.id)).scalar() or 0,
            "agents_enabled": db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar() or 0,
            "conversations": db.query(func.count(Conversation.id)).scalar() or 0,
            "messages": db.query(func.count(Message.id)).scalar() or 0,
            "documents": db.query(func.count(Content.id)).scalar() or 0,
            "tasks_total": db.query(func.count(Task.id)).scalar() or 0,
            "tasks_pending": db.query(func.count(Task.id)).filter(Task.status == "pending").scalar() or 0,
            "tasks_failed": db.query(func.count(Task.id)).filter(Task.status == "failed").scalar() or 0,
            "workflows": db.query(func.count(LangGraphWorkflow.id)).scalar() or 0,
            "workflow_runs": db.query(func.count(WorkflowExecution.id)).scalar() or 0,
        }

        # ----- Agent Details -----
        agents = db.query(Agent).order_by(Agent.id).all()
        agent_details = []
        for a in agents:
            last_conv = (
                db.query(Conversation)
                .filter(Conversation.agent_id == a.id)
                .order_by(Conversation.created_at.desc())
                .first()
            )
            conv_count = db.query(func.count(Conversation.id)).filter(Conversation.agent_id == a.id).scalar() or 0
            msg_count = (
                db.query(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(Conversation.agent_id == a.id)
                .scalar() or 0
            )
            agent_details.append({
                "id": a.id,
                "name": a.name,
                "slug": getattr(a, "slug", None),
                "ecosystem_id": a.ecosystem_id,
                "provider": a.provider,
                "model": a.model,
                "enabled": a.enabled,
                "chat_enabled": getattr(a, "chat_enabled", None),
                "conversations": conv_count,
                "messages": msg_count,
                "last_activity": last_conv.created_at.isoformat() if last_conv and last_conv.created_at else None,
            })
        analytics["agents"] = agent_details

        # ----- Tool Call Analytics (last 24h) -----
        twenty_four_hours_ago = datetime.now(timezone.utc) - timedelta(hours=24)
        try:
            # Per-agent tool failure stats
            agent_tool_stats = (
                db.query(
                    MCPToolCallLog.agent_id,
                    Agent.name.label("agent_name"),
                    Agent.slug.label("agent_slug"),
                    func.count(MCPToolCallLog.id).label("total_calls"),
                    func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("success_count"),
                    func.sum(case((MCPToolCallLog.success == False, 1), else_=0)).label("failure_count"),
                )
                .join(Agent, MCPToolCallLog.agent_id == Agent.id)
                .filter(MCPToolCallLog.timestamp >= twenty_four_hours_ago)
                .group_by(MCPToolCallLog.agent_id, Agent.name, Agent.slug)
                .order_by(desc("failure_count"))
                .all()
            )
            analytics["tool_stats_24h"] = [
                {
                    "agent_id": s.agent_id,
                    "agent_name": s.agent_name,
                    "agent_slug": s.agent_slug,
                    "total_calls": int(s.total_calls or 0),
                    "success_count": int(s.success_count or 0),
                    "failure_count": int(s.failure_count or 0),
                    "failure_rate": round((s.failure_count or 0) / s.total_calls * 100, 1) if s.total_calls else 0,
                }
                for s in agent_tool_stats
            ]

            # Most failing tools (last 24h)
            failing_tools = (
                db.query(
                    MCPToolCallLog.tool_name,
                    MCPToolCallLog.agent_id,
                    Agent.slug.label("agent_slug"),
                    func.count(MCPToolCallLog.id).label("failure_count"),
                )
                .join(Agent, MCPToolCallLog.agent_id == Agent.id)
                .filter(MCPToolCallLog.timestamp >= twenty_four_hours_ago, MCPToolCallLog.success == False)
                .group_by(MCPToolCallLog.tool_name, MCPToolCallLog.agent_id, Agent.slug)
                .order_by(desc("failure_count"))
                .limit(15)
                .all()
            )
            analytics["failing_tools_24h"] = [
                {
                    "tool_name": t.tool_name,
                    "agent_id": t.agent_id,
                    "agent_slug": t.agent_slug,
                    "failure_count": int(t.failure_count or 0),
                }
                for t in failing_tools
            ]

            # Recent tool failures with error messages
            recent_failures = (
                db.query(MCPToolCallLog)
                .filter(MCPToolCallLog.success == False)
                .order_by(MCPToolCallLog.timestamp.desc())
                .limit(10)
                .all()
            )
            analytics["recent_tool_failures"] = [
                {
                    "tool_name": f.tool_name,
                    "agent_id": f.agent_id,
                    "error_message": (f.error_message or "")[:500],
                    "timestamp": f.timestamp.isoformat() if f.timestamp else None,
                    "duration_ms": f.duration_ms,
                }
                for f in recent_failures
            ]
        except Exception as e:
            analytics["tool_stats_24h"] = []
            analytics["failing_tools_24h"] = []
            analytics["recent_tool_failures"] = []
            analytics["tool_stats_error"] = str(e)

        # ----- LLM Costs (last 30 days) -----
        thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
        try:
            cost_entries = (
                db.query(
                    UnifiedCostRecord.provider,
                    UnifiedCostRecord.model_name,
                    func.sum(UnifiedCostRecord.cost_usd).label("total_cost"),
                    func.sum(UnifiedCostRecord.input_tokens).label("input_tokens"),
                    func.sum(UnifiedCostRecord.output_tokens).label("output_tokens"),
                    func.count(UnifiedCostRecord.id).label("call_count"),
                )
                .filter(
                    UnifiedCostRecord.created_at >= thirty_days_ago,
                    UnifiedCostRecord.modality == "llm",
                )
                .group_by(UnifiedCostRecord.provider, UnifiedCostRecord.model_name)
                .order_by(desc("total_cost"))
                .limit(20)
                .all()
            )
            analytics["llm_costs_30d"] = [
                {
                    "provider": e.provider,
                    "model": e.model_name,
                    "total_cost": float(e.total_cost or 0),
                    "input_tokens": int(e.input_tokens or 0),
                    "output_tokens": int(e.output_tokens or 0),
                    "call_count": int(e.call_count or 0),
                }
                for e in cost_entries
            ]
            analytics["llm_costs_30d_total"] = sum(e.total_cost or 0 for e in cost_entries)
        except Exception as e:
            analytics["llm_costs_30d"] = []
            analytics["llm_costs_30d_total"] = 0
            analytics["llm_costs_error"] = str(e)

        # ----- MCP Server Health -----
        # Canonical HEALTHY_STATUSES (modules.mcp.constants) — single source of
        # truth so dashboards agree with tool surfacing on which servers serve tools.
        from modules.mcp.constants import HEALTHY_STATUSES
        try:
            mcp_instances = db.query(MCPServerInstance).all()
            healthy_count = sum(1 for m in mcp_instances if getattr(m, "status", "") in HEALTHY_STATUSES)
            analytics["mcp_servers"] = {
                "total_instances": len(mcp_instances),
                "healthy": healthy_count,
                "unhealthy": len(mcp_instances) - healthy_count,
            }
        except Exception:
            analytics["mcp_servers"] = {"total_instances": 0, "healthy": 0, "unhealthy": 0}

        # ----- Configured API Keys (providers) -----
        try:
            api_keys = db.query(EcosystemAPIKey).filter(EcosystemAPIKey.is_active == True).all()
            analytics["providers"] = [
                {
                    "provider": ak.provider,
                    "ecosystem_id": ak.ecosystem_id,
                    "is_active": ak.is_active,
                }
                for ak in api_keys
            ]
        except Exception:
            analytics["providers"] = []

        # ----- Latest Integrity Report (full, not sanitized) -----
        try:
            integrity = (
                db.query(SystemIntegrityReport)
                .filter(SystemIntegrityReport.scope == "platform", SystemIntegrityReport.ecosystem_id.is_(None))
                .order_by(SystemIntegrityReport.created_at.desc())
                .first()
            )
            if integrity:
                summary = integrity.summary or {}
                analytics["integrity"] = {
                    "id": integrity.id,
                    "status": integrity.status,
                    "scope": integrity.scope,
                    "mode": integrity.mode,
                    "created_at": integrity.created_at.isoformat() if integrity.created_at else None,
                    "checks_passed": summary.get("passed", 0),
                    "checks_warned": summary.get("warned", 0),
                    "checks_failed": summary.get("failed", 0),
                    "checks": integrity.checks if isinstance(integrity.checks, list) else [],
                }
            else:
                analytics["integrity"] = None
        except Exception as e:
            analytics["integrity"] = {"error": str(e)}

        # ----- Recent Errors (from tasks) -----
        try:
            recent_failed = (
                db.query(Task)
                .filter(Task.status == "failed")
                .order_by(Task.updated_at.desc())
                .limit(10)
                .all()
            )
            analytics["recent_errors"] = [
                {
                    "task_id": t.id,
                    "task_type": t.task_type,
                    "error": getattr(t, "error_message", None) or getattr(t, "result", None),
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                }
                for t in recent_failed
            ]
        except Exception:
            analytics["recent_errors"] = []

        # ----- Model Usage Breakdown -----
        try:
            model_usage = (
                db.query(
                    Agent.provider,
                    Agent.model,
                    func.count(Agent.id).label("agent_count"),
                )
                .filter(Agent.enabled == True)
                .group_by(Agent.provider, Agent.model)
                .all()
            )
            analytics["model_usage"] = [
                {"provider": m.provider, "model": m.model, "agent_count": m.agent_count}
                for m in model_usage
            ]
        except Exception:
            analytics["model_usage"] = []

        # ----- Real-Time Monitoring Data (mirrors /monitoring page) -----
        analytics["monitoring"] = _get_monitoring_data(db)

    except Exception as e:
        analytics["_error"] = str(e)
        analytics["_traceback"] = traceback.format_exc()
    finally:
        db.close()

    write_ops_audit_event({"event": "ops_analytics_fetched"})
    return analytics


@router.get("/logs", dependencies=[Depends(require_ops_api_key)])
def get_ops_logs(
    min_level: int = Query(40, description="Minimum log level (10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL)"),
    hours: int = Query(24, description="Look back this many hours"),
    limit: int = Query(50, description="Maximum number of log entries to return"),
    category: Optional[str] = Query(None, description="Filter by category"),
    logger_filter: Optional[str] = Query(None, description="Filter by logger name (substring match)"),
):
    """
    Fetch recent log entries for remote diagnostics.

    Returns actual log messages from the LogEntry table, filtered by level and time.
    Use this endpoint to diagnose production issues without needing direct DB access.
    """
    import traceback
    from modules.models import LogEntry

    db = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        query = db.query(LogEntry).filter(
            LogEntry.level >= min_level,
            LogEntry.timestamp >= cutoff
        )

        if category:
            query = query.filter(LogEntry.category == category)

        if logger_filter:
            query = query.filter(LogEntry.logger.ilike(f"%{logger_filter}%"))

        logs = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()

        # Group by logger for summary
        logger_counts: Dict[str, int] = {}
        for log in logs:
            logger_name = log.logger or "unknown"
            logger_counts[logger_name] = logger_counts.get(logger_name, 0) + 1

        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "query": {
                "min_level": min_level,
                "hours": hours,
                "limit": limit,
                "category": category,
                "logger_filter": logger_filter,
            },
            "total_returned": len(logs),
            "by_logger": dict(sorted(logger_counts.items(), key=lambda x: -x[1])),
            "logs": [
                {
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                    "level": log.level,
                    "level_name": "CRITICAL" if log.level >= 50 else "ERROR" if log.level >= 40 else "WARNING" if log.level >= 30 else "INFO" if log.level >= 20 else "DEBUG",
                    "logger": log.logger,
                    "category": log.category,
                    "message": (log.message or "")[:500],
                    "error_type": log.error_type,
                    "ecosystem_id": log.ecosystem_id,
                    "agent_id": log.agent_id,
                    "conversation_id": log.conversation_id,
                }
                for log in logs
            ],
        }

        write_ops_audit_event({"event": "ops_logs_fetched", "count": len(logs)})
        return result

    except Exception as e:
        return {"error": "Failed to fetch logs"}
    finally:
        db.close()


# =============================================================================
# Rate Limiter Status
# =============================================================================


@router.get("/rate-limiters", dependencies=[Depends(require_ops_api_key)])
def get_rate_limiter_status():
    """
    Get comprehensive rate limiter status for debugging.

    Returns status for:
    - LLM rate limiter (per-provider limits, concurrent slots, cooldowns)
    - External service rate limiter (email, search, voice, etc.)
    - MCP rate limiter (per-agent tool call limits)
    - Circuit breaker status (auth failures, rate limit cooldowns)
    """
    _require_ops_enabled()

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "llm_rate_limiter": None,
        "external_service_rate_limiter": None,
        "mcp_rate_limiter": None,
        "circuit_breaker": None,
        "errors": [],
    }

    # LLM Rate Limiter
    try:
        from modules.providers.llm_rate_limiter import get_llm_rate_limiter
        llm_limiter = get_llm_rate_limiter()
        result["llm_rate_limiter"] = llm_limiter.get_status()
    except Exception as e:
        result["errors"].append(f"LLM rate limiter: {e}")

    # External Service Rate Limiter
    try:
        from modules.providers.external_service_rate_limiter import get_external_rate_limiter
        ext_limiter = get_external_rate_limiter()
        result["external_service_rate_limiter"] = ext_limiter.get_status()
    except Exception as e:
        result["errors"].append(f"External service rate limiter: {e}")

    # MCP Rate Limiter
    try:
        from modules.mcp.rate_limiter import get_rate_limiter as get_mcp_rate_limiter
        mcp_limiter = get_mcp_rate_limiter()
        # MCP limiter doesn't have a get_status method, so we'll provide basic info
        result["mcp_rate_limiter"] = {
            "tier_limits": {
                "internal": {"rpm": 1000, "rpd": 100000},
                "registered": {"rpm": 100, "rpd": 10000},
                "guest": {"rpm": 10, "rpd": 100},
            },
            "redis_available": mcp_limiter._get_redis() is not None,
        }
    except Exception as e:
        result["errors"].append(f"MCP rate limiter: {e}")

    # Circuit Breaker Status (from prefix guard)
    try:
        from modules.providers.litellm_prefix_guard import get_circuit_breaker_status
        result["circuit_breaker"] = get_circuit_breaker_status()
    except Exception as e:
        result["errors"].append(f"Circuit breaker: {e}")

    write_ops_audit_event({"event": "rate_limiter_status_fetched"})
    return result


@router.post("/rate-limiters/reset", dependencies=[Depends(require_ops_api_key)])
def reset_rate_limiter_state(
    provider: Optional[str] = Query(None, description="Specific provider to reset (e.g., 'openrouter'). If not specified, resets all."),
    limiter_type: str = Query("all", description="Which limiter to reset: 'llm', 'circuit_breaker', or 'all'"),
):
    """
    Reset rate limiter state for debugging/recovery.

    Use this when:
    - A provider is stuck in cooldown after a transient issue
    - Testing rate limiting behavior
    - Recovering from a rate limit storm

    Args:
        provider: Specific provider to reset (None = all providers)
        limiter_type: Which limiter to reset ('llm', 'circuit_breaker', 'all')
    """
    _require_ops_enabled()

    result = {
        "reset_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider,
        "limiter_type": limiter_type,
        "llm_reset": None,
        "circuit_breaker_reset": None,
        "errors": [],
    }

    # Reset LLM Rate Limiter
    if limiter_type in ("llm", "all"):
        try:
            from modules.providers.llm_rate_limiter import get_llm_rate_limiter
            llm_limiter = get_llm_rate_limiter()
            llm_limiter.reset_state(provider=provider)
            result["llm_reset"] = {"success": True, "provider": provider or "all"}
        except Exception as e:
            result["errors"].append(f"LLM rate limiter reset: {e}")
            result["llm_reset"] = {"success": False, "error": str(e)}

    # Reset Circuit Breaker
    if limiter_type in ("circuit_breaker", "all"):
        try:
            from modules.providers.litellm_prefix_guard import clear_circuit_breaker_state
            cleared = clear_circuit_breaker_state(provider_key=provider)
            result["circuit_breaker_reset"] = {"success": True, "cleared": cleared}
        except Exception as e:
            result["errors"].append(f"Circuit breaker reset: {e}")
            result["circuit_breaker_reset"] = {"success": False, "error": str(e)}

    write_ops_audit_event({
        "event": "rate_limiter_reset",
        "provider": provider,
        "limiter_type": limiter_type,
    })
    return result


