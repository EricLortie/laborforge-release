"""
Enhanced Logging API endpoints for retrieving detailed log context
with system vs agent error distinction and multi-tenant support

Security Features (OWASP Best Practices):
- Path traversal prevention
- Input validation
- Sensitive data sanitization
- Rate limiting ready
- Audit logging
"""

from fastapi import APIRouter, HTTPException, Depends, Query, Path as PathParam
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session, joinedload
import json
import re
from datetime import datetime, timedelta
import logging

from modules.database import get_db
from modules.api.auth import current_active_user, get_current_superuser
from modules.models import User, LogEntry, DetailedLogContext, LogAggregation, Ecosystem, UserEcosystemMembership
from modules.error_handler import ErrorHandler
from modules.log_handlers_utils import ErrorCategory, ErrorSeverity, EventCategory
from modules.utils.resource_reference import create_resource_reference
from modules.security import (
    validate_ecosystem_id,
    validate_path_safe,
    validate_enum_value,
    validate_date_param,
    validate_integer_range,
    sanitize_dict,
    sanitize_for_logging,
    SanitizationContext,
)
from sqlalchemy import func, and_, or_, desc, case, text

router = APIRouter(prefix="/logging", tags=["logging"])
error_handler = ErrorHandler()
logger = logging.getLogger(__name__)

# Define allowed values for enum parameters (OWASP whitelist validation)
ALLOWED_ERROR_CATEGORIES = [
    'database_error', 'external_api_error', 'configuration_error',
    'llm_error', 'tool_error', 'validation_error', 'auth_error',
    'permission_error', 'resource_error', 'provider_error',
    'rate_limit_error', 'quota_error', 'unknown_error'
]

ALLOWED_SEVERITIES = ['low', 'medium', 'high', 'critical']

class LogDetailRequest(BaseModel):
    log_id: str

class TenantLogRequest(BaseModel):
    ecosystem_id: int
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    error_category: Optional[str] = None
    severity: Optional[str] = None
    limit: int = 100
    offset: int = 0

class ErrorSummary(BaseModel):
    total_errors: int
    errors_by_category: Dict[str, int]
    errors_by_severity: Dict[str, int]
    errors_by_hour: Dict[str, int]
    most_common_errors: List[Dict[str, Any]]
    retryable_errors: int
    critical_errors: int

class TenantLogResponse(BaseModel):
    logs: List[Dict[str, Any]]
    summary: ErrorSummary
    ecosystem_name: str
    total_count: int

class LogDetailResponse(BaseModel):
    log_id: str
    timestamp: str
    message: str
    category: str
    detailed_context: Dict[str, Any]
    context_summary: Dict[str, Any] = {}
    traceback: Optional[str] = None  # Full Python traceback for errors
    error_type: Optional[str] = None  # Error class name
    logger: Optional[str] = None  # Logger name (e.g., modules.api.celery_monitoring)
    level: Optional[str] = None  # Log level (ERROR, WARNING, INFO, etc.)
    pathname: Optional[str] = None  # Source file path
    lineno: Optional[int] = None  # Line number in source file
    funcName: Optional[str] = None  # Function name where log originated
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = {}
    display_name: str  # Always present (aliased from message)

@router.get("/details/{log_id}", response_model=LogDetailResponse)
async def get_log_details(
    log_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Get detailed context for a specific log entry"""
    # Query the log entry
    log_entry = db.query(LogEntry).filter(LogEntry.log_id == log_id).first()
    if not log_entry:
        raise HTTPException(status_code=404, detail="Log entry not found")
    
    # Check access - user must have access to the ecosystem
    if log_entry.ecosystem_id:
        is_member = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == log_entry.ecosystem_id
        ).first()
        if not is_member and not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this ecosystem")
    
    # Get detailed context
    detailed_context_data = {}
    traceback_data = None
    if log_entry.detailed_context_rel:
        detailed_context_data = log_entry.detailed_context_rel.detailed_context or {}
        traceback_data = log_entry.detailed_context_rel.traceback

    # Merge lightweight context stored on LogEntry (often where Celery/background tasks put useful IDs).
    # Keep DetailedLogContext as the authoritative "details blob", but don't drop LogEntry.context.
    try:
        if isinstance(getattr(log_entry, "context", None), dict) and log_entry.context:
            merged = {}
            if isinstance(detailed_context_data, dict):
                merged.update(detailed_context_data)
            # Nest under "context" to avoid clobbering top-level keys like event_type.
            merged["context"] = sanitize_dict(
                log_entry.context,
                context=SanitizationContext.LOGGING,
            )
            detailed_context_data = merged
    except Exception:
        # Never fail the details endpoint due to context merging.
        pass
    
    # Get ecosystem slug for enrichment
    ecosystem_slug = None
    if log_entry.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == log_entry.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Create resource references
    resource_refs = {}
    
    if log_entry.agent_id:
        agent_ref = create_resource_reference(
            "agent",
            log_entry.agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if agent_ref:
            resource_refs["agent"] = agent_ref.to_dict()
    
    if log_entry.conversation_id:
        conversation_ref = create_resource_reference(
            "conversation",
            log_entry.conversation_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if conversation_ref:
            resource_refs["conversation"] = conversation_ref.to_dict()
    
    if log_entry.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            log_entry.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if ecosystem_ref:
            resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    # Get display name
    display_name = log_entry.message[:80] + "..." if len(log_entry.message) > 80 else log_entry.message

    # Convert integer level to string name
    level_names = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
    level_str = level_names.get(log_entry.level, f'LEVEL_{log_entry.level}') if log_entry.level else None

    return LogDetailResponse(
        log_id=log_id,
        timestamp=log_entry.timestamp.isoformat() if log_entry.timestamp else "",
        message=log_entry.message,
        category=log_entry.category or "system",
        traceback=traceback_data,  # Add traceback
        error_type=log_entry.error_type,  # Add error type
        logger=log_entry.logger,  # Add logger name
        level=level_str,  # Add log level as string
        detailed_context=detailed_context_data if detailed_context_data else {
            "event_type": log_entry.event_type or "system",
            "original_message": log_entry.message,
            "conversation_context": {
                "conversation_id": str(log_entry.conversation_id) if log_entry.conversation_id else None,
                "agent_id": str(log_entry.agent_id) if log_entry.agent_id else None,
                "user_id": str(log_entry.user_id) if log_entry.user_id else None,
                "ecosystem_id": str(log_entry.ecosystem_id) if log_entry.ecosystem_id else None
            },
            "request_context": {
                "request_id": log_entry.request_id if hasattr(log_entry, 'request_id') else None
            },
        },
        context_summary={
            "has_traceback": traceback_data is not None,
            "has_conversation": log_entry.conversation_id is not None,
            "has_agent": log_entry.agent_id is not None,
            "error_type": log_entry.error_type,
            "category": log_entry.category,
            "level": level_str
        },
        resource_refs=resource_refs,
        display_name=display_name
    )

@router.get("/categories")
async def get_log_categories():
    """Get available log categories for filtering"""
    return {
        "categories": [
            "conversation",
            "agent", 
            "tool",
            "llm",
            "performance",
            "system",
            "container",
            "mcp",
            "model",
        ]
    }

# NOTE: The fabricated-placeholder endpoints that used to live here
# (GET /stats, /errors/system, /errors/agent, /errors/summary) were removed.
# They returned hardcoded zeros and a fake "Database connection failed" event,
# misrepresenting platform health to anyone — operator or agent — who hit them.
# Real, queryable equivalents are the live endpoints below and the tenant routes:
#   - GET /logging/global/logs                  (superuser; full level/category/search filters)
#   - GET /logging/tenant/{id}/errors           (per-tenant error rows)
#   - GET /logging/tenant/{id}/errors/summary   (system-vs-agent breakdowns, real counts)

@router.get("/global/logs")
async def get_global_logs(
    min_level: int = Query(0, description="Minimum log level (0=all, 20=info, 30=warning, 40=error)"),
    log_scope: Optional[str] = Query(None, description="Filter by log scope (global, multi_ecosystem, or all)"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger: Optional[str] = Query(None, description="Filter by logger name"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    search_term: Optional[str] = Query(None, description="Search term for message/logger/context"),
    workflow_id: Optional[str] = Query(None, description="Filter by workflow ID"),
    task_id: Optional[str] = Query(None, description="Filter by task/execution ID"),
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    limit: int = Query(100, description="Number of logs to return"),
    offset: int = Query(0, description="Offset for pagination"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser)  # Superuser only!
) -> Dict[str, Any]:
    """
    Get all logs across all ecosystems (superusers only).
    
    This endpoint provides access to:
    - Global system logs (startup, migrations, health checks)
    - Multi-ecosystem logs (scheduler, email polling)
    - All ecosystem-specific logs
    
    Security: Restricted to superusers only.
    """
    
    # 🔒 SECURITY: Validate parameters
    limit = validate_integer_range(limit, min_value=1, max_value=1000, param_name="limit")
    offset = validate_integer_range(offset, min_value=0, max_value=1000000, param_name="offset")
    start_date = validate_date_param(start_date, "start_date")
    end_date = validate_date_param(end_date, "end_date")
    
    # Build query
    query = db.query(LogEntry).filter(LogEntry.level >= min_level)
    
    # Filter by log_scope if specified
    if log_scope:
        if log_scope == 'global':
            query = query.filter(LogEntry.log_scope == 'global')
        elif log_scope == 'multi_ecosystem':
            query = query.filter(LogEntry.log_scope == 'multi_ecosystem')
        elif log_scope == 'system':
            # Both global and multi_ecosystem
            query = query.filter(LogEntry.log_scope.in_(['global', 'multi_ecosystem']))
    
    # Apply date filters
    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    
    # Apply additional filters
    if category:
        query = query.filter(LogEntry.category == category)
    if logger:
        query = query.filter(LogEntry.logger == logger)
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if severity:
        query = query.filter(LogEntry.severity == severity)
    if search_term:
        # Search across message, logger, and request_id
        search_pattern = f"%{search_term}%"
        query = query.filter(
            or_(
                LogEntry.message.ilike(search_pattern),
                LogEntry.logger.ilike(search_pattern),
                LogEntry.request_id.ilike(search_pattern)
            )
        )
    if workflow_id:
        query = query.filter(LogEntry.workflow_id == workflow_id)
    if task_id:
        query = query.filter(LogEntry.task_id == task_id)

    # Get total count
    total_count = query.count()

    # Paginate
    log_entries = query.order_by(LogEntry.timestamp.desc()).offset(offset).limit(limit).all()

    # Transform to dict
    logs = []
    for log in log_entries:
        log_dict = {
            "log_id": log.log_id,
            "id": log.id,
            "timestamp": log.timestamp.isoformat() if log.timestamp else "",
            "level": log.level,
            "message": log.message,
            "logger": log.logger,
            "category": log.category,
            "severity": log.severity,
            "error_type": log.error_type,
            "ecosystem_id": log.ecosystem_id,
            "log_scope": log.log_scope,
            "trace_id": log.trace_id,
            "span_id": log.span_id,
            "request_id": log.request_id,
            "user_id": log.user_id,
            "agent_id": log.agent_id,
            "conversation_id": log.conversation_id,
            "workflow_id": log.workflow_id,
            "task_id": log.task_id,
            "context": log.context,
        }
        logs.append(sanitize_dict(log_dict, SanitizationContext.LOGGING))

    return {
        "logs": logs,
        "total_count": total_count,
        "limit": limit,
        "offset": offset,
        "scope": log_scope or "all"
    }


@router.get("/global/export")
async def export_global_logs(
    format: str = Query("markdown", pattern="^(markdown|json)$", description="Export format"),
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    log_scope: Optional[str] = Query("system", description="Filter by log scope (global, multi_ecosystem, system=both, or all)"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger_name: Optional[str] = Query(None, alias="logger", description="Filter by logger name"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    min_level: int = Query(0, description="Minimum log level (0=all, 20=info, 30=warning, 40=error)"),
    limit: int = Query(500, description="Maximum logs to export (default 500)"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser)  # Superuser only!
):
    """
    Export global/system logs in markdown or JSON format for AI assistant analysis.

    This exports logs that are NOT ecosystem-specific:
    - Global system logs (startup, migrations, health checks)
    - Multi-ecosystem logs (scheduler, background tasks)

    Security: Restricted to superusers only.
    """
    from fastapi.responses import Response

    # Validate parameters
    limit = validate_integer_range(limit, min_value=1, max_value=2000, param_name="limit")
    start_date = validate_date_param(start_date, "start_date")
    end_date = validate_date_param(end_date, "end_date")

    if error_category:
        error_category = validate_enum_value(
            error_category, ALLOWED_ERROR_CATEGORIES, "error_category"
        )
    if severity:
        severity = validate_enum_value(severity, ALLOWED_SEVERITIES, "severity")

    # Build query for system logs
    query = db.query(LogEntry).filter(LogEntry.level >= min_level)

    # Filter by log_scope
    if log_scope:
        if log_scope == 'global':
            query = query.filter(LogEntry.log_scope == 'global')
        elif log_scope == 'multi_ecosystem':
            query = query.filter(LogEntry.log_scope == 'multi_ecosystem')
        elif log_scope == 'system':
            # Both global and multi_ecosystem (default for system logs)
            query = query.filter(LogEntry.log_scope.in_(['global', 'multi_ecosystem']))
        # 'all' means no scope filter

    # Apply filters
    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    if category:
        query = query.filter(LogEntry.category == category)
    if logger_name:
        query = query.filter(LogEntry.logger == logger_name)
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if severity:
        query = query.filter(LogEntry.severity == severity)

    # Get total count
    total_count = query.count()

    # Get logs
    # Eager load detailed_context_rel to avoid N+1 queries when accessing tracebacks
    log_entries = query.options(
        joinedload(LogEntry.detailed_context_rel)
    ).order_by(LogEntry.timestamp.desc()).limit(limit).all()

    # Build aggregations
    level_map = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
    by_level = {}
    by_error_type = {}
    by_category = {}
    by_logger = {}
    errors_with_traceback = []

    for log in log_entries:
        level_name = level_map.get(log.level, f'LEVEL_{log.level}')
        by_level[level_name] = by_level.get(level_name, 0) + 1

        if log.error_type:
            by_error_type[log.error_type] = by_error_type.get(log.error_type, 0) + 1

        if log.category:
            by_category[log.category] = by_category.get(log.category, 0) + 1

        if log.logger:
            by_logger[log.logger] = by_logger.get(log.logger, 0) + 1

        # Collect errors with traceback
        if log.level >= 40 and log.detailed_context_rel and log.detailed_context_rel.traceback:
            errors_with_traceback.append({
                "timestamp": log.timestamp.isoformat() if log.timestamp else "",
                "message": log.message,
                "error_type": log.error_type,
                "logger": log.logger,
                "traceback": log.detailed_context_rel.traceback[:2000]
            })

    filters_applied = {
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "log_scope": log_scope,
        "error_category": error_category,
        "category": category,
        "logger": logger_name,
        "severity": severity,
        "min_level": min_level,
        "limit": limit
    }

    if format == "markdown":
        content = _generate_system_log_export_markdown(
            logs=log_entries,
            total_count=total_count,
            by_level=by_level,
            by_error_type=by_error_type,
            by_category=by_category,
            by_logger=by_logger,
            errors_with_traceback=errors_with_traceback[:20],
            filters=filters_applied
        )

        filename = f"logs_system_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        return Response(
            content=content,
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"'
            }
        )
    else:
        # JSON format
        export_data = {
            "metadata": {
                "scope": "system",
                "exported_at": datetime.now().isoformat(),
                "total_logs_in_range": total_count,
                "logs_exported": len(log_entries),
                "filters_applied": filters_applied
            },
            "summary": {
                "by_level": by_level,
                "by_error_type": by_error_type,
                "by_category": by_category,
                "top_loggers": dict(sorted(by_logger.items(), key=lambda x: x[1], reverse=True)[:15])
            },
            "errors_with_traceback": errors_with_traceback[:20],
            "logs": [
                sanitize_dict({
                    "log_id": log.log_id,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else "",
                    "level": level_map.get(log.level, f'LEVEL_{log.level}'),
                    "message": log.message,
                    "logger": log.logger,
                    "category": log.category,
                    "error_type": log.error_type,
                    "severity": log.severity,
                    "log_scope": log.log_scope,
                    "duration_ms": log.duration_ms,
                    "context": log.context
                }, SanitizationContext.LOGGING)
                for log in log_entries
            ]
        }

        filename = f"logs_system_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=json.dumps(export_data, indent=2, default=str),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"'
            }
        )


def _generate_system_log_export_markdown(
    logs: list,
    total_count: int,
    by_level: dict,
    by_error_type: dict,
    by_category: dict,
    by_logger: dict,
    errors_with_traceback: list,
    filters: dict
) -> str:
    """Generate markdown export content for system logs."""
    level_map = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}

    lines = [
        "# Log Export: System Logs",
        "",
        f"**Scope:** Platform-wide (global & multi-ecosystem)",
        f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"**Total Logs in Range:** {total_count}",
        f"**Logs Exported:** {len(logs)}",
        "",
        "---",
        "",
        "## Filters Applied",
        "",
    ]

    # Show active filters
    active_filters = []
    if filters.get("start_date"):
        active_filters.append(f"- Start Date: {filters['start_date']}")
    if filters.get("end_date"):
        active_filters.append(f"- End Date: {filters['end_date']}")
    if filters.get("log_scope"):
        active_filters.append(f"- Log Scope: {filters['log_scope']}")
    if filters.get("error_category"):
        active_filters.append(f"- Error Category: {filters['error_category']}")
    if filters.get("category"):
        active_filters.append(f"- Log Category: {filters['category']}")
    if filters.get("logger"):
        active_filters.append(f"- Logger: {filters['logger']}")
    if filters.get("severity"):
        active_filters.append(f"- Severity: {filters['severity']}")
    if filters.get("min_level", 0) > 0:
        active_filters.append(f"- Min Level: {filters['min_level']}")

    if active_filters:
        lines.extend(active_filters)
    else:
        lines.append("- None (showing all system logs)")

    lines.extend([
        "",
        "---",
        "",
        "## Summary Statistics",
        "",
        "### By Log Level",
        "",
    ])

    level_order = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    for level, count in sorted(by_level.items(), key=lambda x: level_order.index(x[0]) if x[0] in level_order else 99):
        lines.append(f"- **{level}:** {count}")

    if by_error_type:
        lines.extend([
            "",
            "### By Error Type",
            "",
        ])
        for error_type, count in sorted(by_error_type.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"- **{error_type}:** {count}")

    if by_category:
        lines.extend([
            "",
            "### By Category",
            "",
        ])
        for cat, count in sorted(by_category.items(), key=lambda x: x[1], reverse=True)[:10]:
            lines.append(f"- **{cat}:** {count}")

    if by_logger:
        lines.extend([
            "",
            "### Top Loggers",
            "",
        ])
        for lgr, count in sorted(by_logger.items(), key=lambda x: x[1], reverse=True)[:10]:
            lines.append(f"- **{lgr}:** {count}")

    lines.extend([
        "",
        "---",
        "",
        "## Errors with Tracebacks",
        "",
    ])

    if errors_with_traceback:
        for i, err in enumerate(errors_with_traceback, 1):
            lines.extend([
                f"### Error {i}: {err.get('error_type', 'Unknown')}",
                "",
                f"**Time:** {err.get('timestamp', 'N/A')}",
                f"**Logger:** {err.get('logger', 'N/A')}",
                f"**Message:** {err.get('message', 'N/A')}",
                "",
                "```",
                err.get('traceback', 'No traceback available'),
                "```",
                "",
            ])
    else:
        lines.append("No errors with tracebacks in this export.")

    lines.extend([
        "",
        "---",
        "",
        "## Recent Logs",
        "",
        "Most recent logs (newest first):",
        "",
    ])

    for log in logs[:50]:  # Limit to 50 for readability
        ts = log.timestamp.strftime('%Y-%m-%d %H:%M:%S') if log.timestamp else 'N/A'
        level = level_map.get(log.level, f'LEVEL_{log.level}')
        msg = (log.message or '')[:200]
        lines.append(f"- **[{ts}] [{level}]** {msg}")

    if len(logs) > 50:
        lines.append(f"")
        lines.append(f"*... and {len(logs) - 50} more logs (truncated for readability)*")

    lines.extend([
        "",
        "---",
        "",
        "## Analysis Tips",
        "",
        "When analyzing these logs, consider:",
        "",
        "1. **Error Patterns:** Look for repeated errors or error types that cluster together",
        "2. **Timing:** Check if errors correlate with specific times or events",
        "3. **Logger Sources:** High-volume loggers may indicate problem areas",
        "4. **Tracebacks:** The detailed tracebacks above show the exact code paths",
        "5. **Log Scope:** System logs cover platform-wide operations, not specific ecosystems",
        "",
        "---",
        "",
        "*This report was generated by LaborForge System Diagnostics.*",
        ""
    ])

    return "\n".join(lines)


@router.get("/my-ecosystems/logs")
async def get_my_ecosystems_logs(
    min_level: int = Query(0, description="Minimum log level"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger: Optional[str] = Query(None, description="Filter by logger name"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    search_term: Optional[str] = Query(None, description="Search term for message/logger/context"),
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    limit: int = Query(100, description="Number of logs to return"),
    offset: int = Query(0, description="Offset for pagination"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser)  # Superuser only!
) -> Dict[str, Any]:
    """
    Get logs from all ecosystems (superusers only).

    Note: This endpoint is intentionally superuser-only to prevent cross-ecosystem
    log access for regular users, even if they are members/admins of multiple ecosystems.
    """
    
    # 🔒 SECURITY: Validate parameters
    limit = validate_integer_range(limit, min_value=1, max_value=1000, param_name="limit")
    offset = validate_integer_range(offset, min_value=0, max_value=1000000, param_name="offset")
    start_date = validate_date_param(start_date, "start_date")
    end_date = validate_date_param(end_date, "end_date")
    
    # Superusers see all active ecosystems
    ecosystem_ids = [e.id for e in db.query(Ecosystem.id).filter(Ecosystem.is_active == True).all()]
    
    if not ecosystem_ids:
        return {
            "logs": [],
            "total_count": 0,
            "ecosystems": [],
            "limit": limit,
            "offset": offset
        }
    
    # Build query for logs from user's ecosystems
    # Only ecosystem and request-scoped logs (not global/multi_ecosystem)
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id.in_(ecosystem_ids),
        LogEntry.log_scope.in_(['ecosystem', 'request']),
        LogEntry.level >= min_level
    )
    
    # Apply date filters
    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    
    # Apply additional filters
    if category:
        query = query.filter(LogEntry.category == category)
    if logger:
        query = query.filter(LogEntry.logger == logger)
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if severity:
        query = query.filter(LogEntry.severity == severity)
    if search_term:
        # Search across message, logger, and request_id
        search_pattern = f"%{search_term}%"
        query = query.filter(
            or_(
                LogEntry.message.ilike(search_pattern),
                LogEntry.logger.ilike(search_pattern),
                LogEntry.request_id.ilike(search_pattern)
            )
        )
    
    # Get total count
    total_count = query.count()
    
    # Paginate
    log_entries = query.order_by(LogEntry.timestamp.desc()).offset(offset).limit(limit).all()
    
    # Transform to dict
    logs = []
    for log in log_entries:
        log_dict = {
            "log_id": log.log_id,
            "id": log.id,
            "timestamp": log.timestamp.isoformat() if log.timestamp else "",
            "level": log.level,
            "message": log.message,
            "logger": log.logger,
            "category": log.category,
            "severity": log.severity,
            "error_type": log.error_type,
            "ecosystem_id": log.ecosystem_id,
            "log_scope": log.log_scope,
            "trace_id": log.trace_id,
            "span_id": log.span_id,
            "request_id": log.request_id,
            "user_id": log.user_id,
            "agent_id": log.agent_id,
            "conversation_id": log.conversation_id,
            "context": log.context,
        }
        logs.append(sanitize_dict(log_dict, SanitizationContext.LOGGING))
    
    return {
        "logs": logs,
        "total_count": total_count,
        "ecosystems": ecosystem_ids,
        "limit": limit,
        "offset": offset
    } 

@router.get("/tenant/{ecosystem_id}/errors")
async def get_tenant_errors(
    ecosystem_id: int,
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger_name: Optional[str] = Query(None, alias="logger", description="Filter by logger name"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    search_term: Optional[str] = Query(None, description="Search term for message/logger/context"),
    workflow_id: Optional[str] = Query(None, description="Filter by workflow ID"),
    task_id: Optional[str] = Query(None, description="Filter by task/execution ID"),
    min_level: int = Query(0, description="Minimum log level (0=all, 20=info, 30=warning, 40=error)"),
    limit: int = Query(100, description="Number of logs to return"),
    offset: int = Query(0, description="Offset for pagination"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> TenantLogResponse:
    """
    Get tenant-specific error logs with filtering and aggregation.

    Security Features:
    - Path traversal prevention via ID validation
    - Input validation for all parameters
    - Sensitive data sanitization in responses
    - Access control via ecosystem membership

    LOGICAL SECTIONS (~254 lines):
    1. ACCESS VALIDATION (lines 1-62): Security validations and ecosystem access
    2. BASE QUERY BUILDING (lines 64-97): Build query with filters
    3. PAGINATED RESULTS (lines 99-129): Order, paginate, transform, sanitize
    4. ERROR AGGREGATION QUERIES (lines 131-179): Aggregate by error_type and severity
    5. TIME-SERIES AGGREGATION (lines 181-202): Aggregate by hour
    6. ERROR COUNTS (lines 204-236): Retryable, critical, most common errors
    7. RESPONSE BUILDING (lines 238-254): Create summary and response
    """
    # =============================================================
    # SECTION 1: ACCESS VALIDATION
    # Security validations, parameter checks, and ecosystem access
    # =============================================================
    # 🔒 SECURITY: Validate ecosystem_id to prevent path traversal
    ecosystem_id = validate_ecosystem_id(ecosystem_id)
    
    # 🔒 SECURITY: Validate query parameters
    if error_category:
        error_category = validate_enum_value(
            error_category, ALLOWED_ERROR_CATEGORIES, "error_category"
        )
    if severity:
        severity = validate_enum_value(severity, ALLOWED_SEVERITIES, "severity")
    
    # 🔒 SECURITY: Validate date parameters
    start_date = validate_date_param(start_date, "start_date")
    end_date = validate_date_param(end_date, "end_date")
    
    # 🔒 SECURITY: Validate pagination parameters
    limit = validate_integer_range(limit, min_value=1, max_value=1000, param_name="limit")
    offset = validate_integer_range(offset, min_value=0, max_value=1000000, param_name="offset")
    
    # Verify user has access to this ecosystem (query memberships to avoid DetachedInstanceError)
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership and not user.is_superuser:
        # 📝 AUDIT: Log unauthorized access attempt
        logger.warning(
            f"Unauthorized log access attempt: user_id={user.id}, ecosystem_id={ecosystem_id}"
        )
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")
    
    # Get ecosystem name
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # =============================================================
    # SECTION 2: BASE QUERY BUILDING
    # Build query with filters for tenant-scoped logs
    # =============================================================
    # 🗄️ DATABASE: Build query for logs
    # Multi-tenant isolation: STRICTLY show logs scoped to this ecosystem only.
    # We do NOT include logs with ecosystem_id=NULL here to avoid cross-ecosystem leakage.
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= min_level
    )
    
    # Apply filters
    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if category:
        query = query.filter(LogEntry.category == category)
    if logger_name:
        query = query.filter(LogEntry.logger == logger_name)
    if severity:
        query = query.filter(LogEntry.severity == severity)
    if search_term:
        # Search across message, logger, and request_id
        search_pattern = f"%{search_term}%"
        query = query.filter(
            or_(
                LogEntry.message.ilike(search_pattern),
                LogEntry.logger.ilike(search_pattern),
                LogEntry.request_id.ilike(search_pattern)
            )
        )
    if workflow_id:
        query = query.filter(LogEntry.workflow_id == workflow_id)
    if task_id:
        query = query.filter(LogEntry.task_id == task_id)

    # Get total count before pagination
    total_count = query.count()

    # =============================================================
    # SECTION 3: PAGINATED RESULTS
    # Order, paginate, transform to dict format, and sanitize
    # =============================================================
    # Order by timestamp (newest first) and paginate
    log_entries = query.order_by(LogEntry.timestamp.desc()).offset(offset).limit(limit).all()
    
    # Transform to dict format and sanitize
    logs = []
    for log in log_entries:
        log_dict = {
            "log_id": log.log_id,
            "id": log.id,
            "timestamp": log.timestamp.isoformat() if log.timestamp else "",
            "level": log.level,
            "message": log.message,
            "logger": log.logger,
            "category": log.category,
            "severity": log.severity,
            "error_type": log.error_type,
            "request_id": log.request_id,
            "user_id": log.user_id,
            "agent_id": log.agent_id,
            "conversation_id": log.conversation_id,
            "session_id": log.session_id,
            "provider": log.provider,
            "model": log.model,
            "duration_ms": log.duration_ms,
            "status_code": log.status_code,
            "context": log.context,
            "has_details": log.has_details,
            "is_retryable": log.is_retryable,
            "workflow_id": log.workflow_id,
            "task_id": log.task_id,
        }
        # 🔒 SECURITY: Sanitize log entry
        logs.append(sanitize_dict(log_dict, SanitizationContext.LOGGING))

    # =============================================================
    # SECTION 4: ERROR AGGREGATION QUERIES
    # Aggregate by error_type and severity
    # =============================================================
    # Calculate aggregations for summary
    # Get all matching logs for aggregation (not just paginated)
    all_logs_query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40
    )
    if start_date:
        all_logs_query = all_logs_query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        all_logs_query = all_logs_query.filter(LogEntry.timestamp <= end_date)
    
    # Aggregate by error_type
    errors_by_category = {}
    error_type_counts = db.query(
        LogEntry.error_type,
        func.count(LogEntry.id)
    ).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40,
        LogEntry.error_type.isnot(None)
    )
    if start_date:
        error_type_counts = error_type_counts.filter(LogEntry.timestamp >= start_date)
    if end_date:
        error_type_counts = error_type_counts.filter(LogEntry.timestamp <= end_date)
    
    for error_type, count in error_type_counts.group_by(LogEntry.error_type).all():
        errors_by_category[error_type] = count
    
    # Aggregate by severity
    errors_by_severity = {}
    severity_counts = db.query(
        LogEntry.severity,
        func.count(LogEntry.id)
    ).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40,
        LogEntry.severity.isnot(None)
    )
    if start_date:
        severity_counts = severity_counts.filter(LogEntry.timestamp >= start_date)
    if end_date:
        severity_counts = severity_counts.filter(LogEntry.timestamp <= end_date)
    
    for sev, count in severity_counts.group_by(LogEntry.severity).all():
        errors_by_severity[sev] = count

    # =============================================================
    # SECTION 5: TIME-SERIES AGGREGATION
    # Aggregate by hour for timeline charts
    # =============================================================
    # Aggregate by hour
    errors_by_hour = {}
    hour_expr = func.date_trunc('hour', LogEntry.timestamp)
    hour_counts = db.query(
        hour_expr.label('hour'),
        func.count(LogEntry.id)
    ).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40
    )
    if start_date:
        hour_counts = hour_counts.filter(LogEntry.timestamp >= start_date)
    if end_date:
        hour_counts = hour_counts.filter(LogEntry.timestamp <= end_date)
    
    for hour, count in hour_counts.group_by(hour_expr).all():
        # Be defensive: some legacy rows may have NULL timestamps
        if not hour:
            continue
        hour_key = hour.strftime('%Y-%m-%d %H:00')
        errors_by_hour[hour_key] = count

    # =============================================================
    # SECTION 6: ERROR COUNTS
    # Retryable, critical, and most common errors
    # =============================================================
    # Count retryable and critical errors
    retryable_count = db.query(func.count(LogEntry.id)).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40,
        LogEntry.is_retryable == True
    )
    if start_date:
        retryable_count = retryable_count.filter(LogEntry.timestamp >= start_date)
    if end_date:
        retryable_count = retryable_count.filter(LogEntry.timestamp <= end_date)
    retryable_count = retryable_count.scalar() or 0
    
    critical_count = db.query(func.count(LogEntry.id)).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= 40,
        LogEntry.severity == 'critical'
    )
    if start_date:
        critical_count = critical_count.filter(LogEntry.timestamp >= start_date)
    if end_date:
        critical_count = critical_count.filter(LogEntry.timestamp <= end_date)
    critical_count = critical_count.scalar() or 0
    
    # Get most common errors
    most_common_errors = []
    for error_type, count in sorted(errors_by_category.items(), key=lambda x: x[1], reverse=True)[:10]:
        most_common_errors.append({
            "error_type": error_type,
            "count": count,
            "percentage": round((count / total_count) * 100, 2) if total_count > 0 else 0
        })

    # =============================================================
    # SECTION 7: RESPONSE BUILDING
    # Create summary and return response
    # =============================================================
    # Create summary
    summary = ErrorSummary(
        total_errors=total_count,
        errors_by_category=errors_by_category,
        errors_by_severity=errors_by_severity,
        errors_by_hour=errors_by_hour,
        most_common_errors=most_common_errors,
        retryable_errors=retryable_count,
        critical_errors=critical_count
    )
    
    return TenantLogResponse(
        logs=logs,
        summary=summary,
        ecosystem_name=ecosystem.name,
        total_count=total_count
    )

@router.get("/tenant/{ecosystem_id}/errors/summary")
async def get_tenant_error_summary(
    ecosystem_id: int,
    days: int = Query(7, description="Number of days to analyze"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> ErrorSummary:
    """Get error summary for tenant with trend analysis (database-backed)"""

    # Verify user has access to this ecosystem (query memberships to avoid DetachedInstanceError)
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    # Query error logs from database (level >= 40 is ERROR)
    error_logs = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.level >= 40,
        LogEntry.timestamp >= start_date,
        LogEntry.timestamp <= end_date
    ).all()

    if not error_logs:
        return ErrorSummary(
            total_errors=0,
            errors_by_category={},
            errors_by_severity={},
            errors_by_hour={},
            most_common_errors=[],
            retryable_errors=0,
            critical_errors=0
        )

    # Analyze logs
    error_counts = {}
    severity_counts = {}
    hour_counts = {}
    retryable_count = 0
    critical_count = 0

    for log in error_logs:
        error_type = log.error_type or 'unknown'
        error_counts[error_type] = error_counts.get(error_type, 0) + 1

        severity = log.severity or 'medium'
        severity_counts[severity] = severity_counts.get(severity, 0) + 1

        if log.timestamp:
            hour_key = log.timestamp.strftime('%Y-%m-%d %H:00')
            hour_counts[hour_key] = hour_counts.get(hour_key, 0) + 1

        if log.is_retryable:
            retryable_count += 1
        if severity == 'critical':
            critical_count += 1

    total_count = len(error_logs)

    # Get most common errors
    most_common_errors = []
    for error_type, count in sorted(error_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
        most_common_errors.append({
            "error_type": error_type,
            "count": count,
            "percentage": round((count / total_count) * 100, 2) if total_count > 0 else 0
        })

    return ErrorSummary(
        total_errors=total_count,
        errors_by_category=error_counts,
        errors_by_severity=severity_counts,
        errors_by_hour=hour_counts,
        most_common_errors=most_common_errors,
        retryable_errors=retryable_count,
        critical_errors=critical_count
    )

@router.get("/tenant/{ecosystem_id}/errors/{log_id}/details")
async def get_error_details(
    ecosystem_id: int,
    log_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Get detailed context for a specific error log (database-backed)"""

    # Verify user has access to this ecosystem (query memberships to avoid DetachedInstanceError)
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")

    # Query log entry from database
    log_entry = db.query(LogEntry).filter(
        LogEntry.log_id == log_id,
        LogEntry.ecosystem_id == ecosystem_id
    ).first()

    if not log_entry:
        raise HTTPException(status_code=404, detail="Log entry not found")

    # Get detailed context from related table
    detailed_context = {}
    traceback_str = None
    if log_entry.detailed_context_rel:
        detailed_context = log_entry.detailed_context_rel.detailed_context or {}
        traceback_str = log_entry.detailed_context_rel.traceback

    # Merge base context from LogEntry
    if log_entry.context:
        detailed_context["context"] = log_entry.context

    return {
        "timestamp": log_entry.timestamp.isoformat() if log_entry.timestamp else None,
        "ecosystem_id": log_entry.ecosystem_id,
        "log_id": log_entry.log_id,
        "message": log_entry.message,
        "level": log_entry.level,
        "category": log_entry.category,
        "severity": log_entry.severity,
        "error_type": log_entry.error_type,
        "traceback": traceback_str,
        "detailed_context": detailed_context
    }

@router.get("/tenant/{ecosystem_id}/errors/trends")
async def get_error_trends(
    ecosystem_id: int,
    days: int = Query(30, description="Number of days to analyze"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Get error trends and patterns for tenant (database-backed)"""

    # Verify user has access to this ecosystem (query memberships to avoid DetachedInstanceError)
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    # Query error logs from database (level >= 40 is ERROR)
    error_logs = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.level >= 40,
        LogEntry.timestamp >= start_date,
        LogEntry.timestamp <= end_date
    ).all()

    # Analyze trends
    daily_counts = {}
    hourly_patterns = {}
    error_type_trends = {}

    for log in error_logs:
        if log.timestamp:
            # Daily counts
            day_key = log.timestamp.strftime('%Y-%m-%d')
            daily_counts[day_key] = daily_counts.get(day_key, 0) + 1

            # Hourly patterns
            hour_key = log.timestamp.strftime('%H:00')
            hourly_patterns[hour_key] = hourly_patterns.get(hour_key, 0) + 1

            # Error type trends
            error_type = log.error_type or 'unknown'
            if error_type not in error_type_trends:
                error_type_trends[error_type] = {}
            error_type_trends[error_type][day_key] = error_type_trends[error_type].get(day_key, 0) + 1

    return {
        "daily_counts": daily_counts,
        "hourly_patterns": hourly_patterns,
        "error_type_trends": error_type_trends,
        "analysis_period": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "days": days
        }
    }

@router.get("/tenant/{ecosystem_id}/errors/actionable")
async def get_actionable_errors(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> List[Dict[str, Any]]:
    """Get actionable errors that require attention (database-backed)"""

    # Verify user has access to this ecosystem (query memberships to avoid DetachedInstanceError)
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")

    # Query actionable errors from database (level >= 40 is ERROR)
    # Actionable = critical/high severity OR specific error types
    actionable_types = ['database_error', 'external_api_error', 'configuration_error']

    error_logs = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.level >= 40,
        or_(
            LogEntry.severity.in_(['critical', 'high']),
            LogEntry.error_type.in_(actionable_types)
        )
    ).order_by(
        # Sort by severity priority then timestamp
        case(
            (LogEntry.severity == 'critical', 0),
            (LogEntry.severity == 'high', 1),
            (LogEntry.severity == 'medium', 2),
            (LogEntry.severity == 'low', 3),
            else_=4
        ),
        LogEntry.timestamp.desc()
    ).limit(50).all()

    actionable_errors = []
    for log in error_logs:
        # Get suggested action from context if available
        suggested_action = None
        if log.context and isinstance(log.context, dict):
            suggested_action = log.context.get('suggested_action')

        actionable_errors.append({
            "log_id": log.log_id,
            "timestamp": log.timestamp.isoformat() if log.timestamp else None,
            "error_type": log.error_type,
            "severity": log.severity,
            "message": log.message,
            "suggested_action": suggested_action,
            "is_retryable": log.is_retryable or False
        })

    return actionable_errors


@router.get("/tenant/{ecosystem_id}/export")
async def export_tenant_logs(
    ecosystem_id: int,
    format: str = Query("markdown", pattern="^(markdown|json)$", description="Export format"),
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger_name: Optional[str] = Query(None, alias="logger", description="Filter by logger name"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    min_level: int = Query(0, description="Minimum log level (0=all, 20=info, 30=warning, 40=error)"),
    limit: int = Query(500, description="Maximum logs to export (default 500)"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Export tenant logs in markdown or JSON format for AI assistant analysis.

    The markdown format is optimized for sharing with AI assistants to help
    diagnose issues, understand patterns, and provide recommendations.

    Security Features:
    - Access control via ecosystem membership
    - Sensitive data sanitization
    - Rate limiting ready

    LOGICAL SECTIONS (~204 lines):
    1. ACCESS VALIDATION (lines 1-47): Ecosystem access and membership check
    2. PARAMETER VALIDATION (lines 49-59): Validate limit, dates, categories
    3. QUERY BUILDING (lines 61-84): Build query with filters
    4. AGGREGATION BUILDING (lines 86-118): Count by level, error type, category, logger
    5. RESPONSE GENERATION (lines 120-204): Generate markdown or JSON response
    """
    from fastapi.responses import Response

    # =============================================================
    # SECTION 1: ACCESS VALIDATION
    # Ecosystem access and membership check
    # =============================================================
    # Validate ecosystem access
    ecosystem_id = validate_ecosystem_id(ecosystem_id)

    # Verify user has access to this ecosystem
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()

    if not membership and not user.is_superuser:
        logger.warning(
            f"Unauthorized log export attempt: user_id={user.id}, ecosystem_id={ecosystem_id}"
        )
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")

    # Get ecosystem name
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # =============================================================
    # SECTION 2: PARAMETER VALIDATION
    # Validate limit, dates, and category parameters
    # =============================================================
    # Validate parameters
    limit = validate_integer_range(limit, min_value=1, max_value=2000, param_name="limit")
    start_date = validate_date_param(start_date, "start_date")
    end_date = validate_date_param(end_date, "end_date")

    if error_category:
        error_category = validate_enum_value(
            error_category, ALLOWED_ERROR_CATEGORIES, "error_category"
        )
    if severity:
        severity = validate_enum_value(severity, ALLOWED_SEVERITIES, "severity")

    # =============================================================
    # SECTION 3: QUERY BUILDING
    # Build query with filters
    # =============================================================
    # Build query
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= min_level
    )

    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if category:
        query = query.filter(LogEntry.category == category)
    if logger_name:
        query = query.filter(LogEntry.logger == logger_name)
    if severity:
        query = query.filter(LogEntry.severity == severity)

    # Get total count
    total_count = query.count()

    # Get logs with eager loading to avoid N+1 queries when accessing tracebacks
    log_entries = query.options(
        joinedload(LogEntry.detailed_context_rel)
    ).order_by(LogEntry.timestamp.desc()).limit(limit).all()

    # =============================================================
    # SECTION 4: AGGREGATION BUILDING
    # Count by level, error type, category, logger, collect tracebacks
    # =============================================================
    # Build aggregations for summary
    level_map = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}

    # Count by level
    by_level = {}
    by_error_type = {}
    by_category = {}
    by_logger = {}
    errors_with_traceback = []

    for log in log_entries:
        level_name = level_map.get(log.level, f'LEVEL_{log.level}')
        by_level[level_name] = by_level.get(level_name, 0) + 1

        if log.error_type:
            by_error_type[log.error_type] = by_error_type.get(log.error_type, 0) + 1

        if log.category:
            by_category[log.category] = by_category.get(log.category, 0) + 1

        if log.logger:
            by_logger[log.logger] = by_logger.get(log.logger, 0) + 1

        # Collect errors with traceback for detailed analysis
        if log.level >= 40 and log.detailed_context_rel and log.detailed_context_rel.traceback:
            errors_with_traceback.append({
                "timestamp": log.timestamp.isoformat() if log.timestamp else "",
                "message": log.message,
                "error_type": log.error_type,
                "logger": log.logger,
                "traceback": log.detailed_context_rel.traceback[:2000]  # Limit traceback size
            })

    # =============================================================
    # SECTION 5: RESPONSE GENERATION
    # Generate markdown or JSON response
    # =============================================================
    # Generate export content
    if format == "markdown":
        content = _generate_log_export_markdown(
            ecosystem_name=ecosystem.name,
            ecosystem_id=ecosystem_id,
            logs=log_entries,
            total_count=total_count,
            by_level=by_level,
            by_error_type=by_error_type,
            by_category=by_category,
            by_logger=by_logger,
            errors_with_traceback=errors_with_traceback[:20],  # Limit to 20 detailed errors
            filters={
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
                "error_category": error_category,
                "category": category,
                "logger": logger_name,
                "severity": severity,
                "min_level": min_level,
                "limit": limit
            }
        )

        filename = f"logs_{ecosystem.slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        return Response(
            content=content,
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"'
            }
        )
    else:
        # JSON format
        export_data = {
            "metadata": {
                "ecosystem_name": ecosystem.name,
                "ecosystem_id": ecosystem_id,
                "exported_at": datetime.now().isoformat(),
                "total_logs_in_range": total_count,
                "logs_exported": len(log_entries),
                "filters_applied": {
                    "start_date": start_date.isoformat() if start_date else None,
                    "end_date": end_date.isoformat() if end_date else None,
                    "error_category": error_category,
                    "category": category,
                    "logger": logger_name,
                    "severity": severity,
                    "min_level": min_level,
                    "limit": limit
                }
            },
            "summary": {
                "by_level": by_level,
                "by_error_type": by_error_type,
                "by_category": by_category,
                "top_loggers": dict(sorted(by_logger.items(), key=lambda x: x[1], reverse=True)[:15])
            },
            "errors_with_traceback": errors_with_traceback[:20],
            "logs": [
                sanitize_dict({
                    "log_id": log.log_id,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else "",
                    "level": level_map.get(log.level, f'LEVEL_{log.level}'),
                    "message": log.message,
                    "logger": log.logger,
                    "category": log.category,
                    "error_type": log.error_type,
                    "severity": log.severity,
                    "agent_id": log.agent_id,
                    "conversation_id": log.conversation_id,
                    "duration_ms": log.duration_ms,
                    "context": log.context
                }, SanitizationContext.LOGGING)
                for log in log_entries
            ]
        }

        filename = f"logs_{ecosystem.slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=json.dumps(export_data, indent=2, default=str),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"'
            }
        )


def _generate_log_export_markdown(
    ecosystem_name: str,
    ecosystem_id: int,
    logs: list,
    total_count: int,
    by_level: dict,
    by_error_type: dict,
    by_category: dict,
    by_logger: dict,
    errors_with_traceback: list,
    filters: dict
) -> str:
    """Generate markdown export content optimized for AI assistant analysis."""
    level_map = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}

    lines = [
        f"# Log Export: {ecosystem_name}",
        "",
        f"**Ecosystem ID:** {ecosystem_id}",
        f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"**Total Logs in Range:** {total_count}",
        f"**Logs Exported:** {len(logs)}",
        "",
        "---",
        "",
        "## Filters Applied",
        "",
    ]

    # Show active filters
    active_filters = []
    if filters.get("start_date"):
        active_filters.append(f"- Start Date: {filters['start_date']}")
    if filters.get("end_date"):
        active_filters.append(f"- End Date: {filters['end_date']}")
    if filters.get("error_category"):
        active_filters.append(f"- Error Category: {filters['error_category']}")
    if filters.get("category"):
        active_filters.append(f"- Log Category: {filters['category']}")
    if filters.get("logger"):
        active_filters.append(f"- Logger: {filters['logger']}")
    if filters.get("severity"):
        active_filters.append(f"- Severity: {filters['severity']}")
    if filters.get("min_level", 0) > 0:
        active_filters.append(f"- Min Level: {filters['min_level']}")

    if active_filters:
        lines.extend(active_filters)
    else:
        lines.append("- None (showing all logs)")

    lines.extend([
        "",
        "---",
        "",
        "## Summary Statistics",
        "",
        "### By Log Level",
        "",
    ])

    for level, count in sorted(by_level.items(), key=lambda x: ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'].index(x[0]) if x[0] in ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] else 99):
        lines.append(f"- **{level}:** {count}")

    if by_error_type:
        lines.extend([
            "",
            "### By Error Type",
            "",
        ])
        for error_type, count in sorted(by_error_type.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"- **{error_type}:** {count}")

    if by_category:
        lines.extend([
            "",
            "### By Category",
            "",
        ])
        for cat, count in sorted(by_category.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"- **{cat}:** {count}")

    # Top loggers (limit to 15)
    top_loggers = sorted(by_logger.items(), key=lambda x: x[1], reverse=True)[:15]
    if top_loggers:
        lines.extend([
            "",
            "### Top Loggers (by volume)",
            "",
        ])
        for logger_name, count in top_loggers:
            lines.append(f"- `{logger_name}`: {count}")

    # Errors with tracebacks section
    if errors_with_traceback:
        lines.extend([
            "",
            "---",
            "",
            "## Errors with Tracebacks",
            "",
            "These errors include full traceback information for debugging:",
            "",
        ])

        for i, error in enumerate(errors_with_traceback, 1):
            lines.extend([
                f"### Error {i}: {error.get('error_type', 'Unknown')}",
                "",
                f"**Timestamp:** {error.get('timestamp', 'N/A')}",
                f"**Logger:** `{error.get('logger', 'N/A')}`",
                f"**Message:** {error.get('message', 'N/A')}",
                "",
                "```",
                error.get('traceback', 'No traceback available'),
                "```",
                "",
            ])

    # Recent logs section
    lines.extend([
        "---",
        "",
        "## Recent Logs",
        "",
        "Most recent logs (newest first):",
        "",
    ])

    # Group logs by time window for readability
    current_date = None
    for log in logs[:100]:  # Limit to first 100 in markdown for readability
        log_date = log.timestamp.strftime('%Y-%m-%d') if log.timestamp else 'Unknown'

        if log_date != current_date:
            current_date = log_date
            lines.extend([
                "",
                f"### {log_date}",
                "",
            ])

        level_name = level_map.get(log.level, f'LEVEL_{log.level}')
        time_str = log.timestamp.strftime('%H:%M:%S') if log.timestamp else 'N/A'

        # Format log entry
        msg_preview = log.message[:150] + "..." if len(log.message) > 150 else log.message

        lines.append(f"- **{time_str}** [{level_name}] `{log.logger or 'N/A'}`: {msg_preview}")

        # Add context for errors
        if log.level >= 40:
            if log.error_type:
                lines.append(f"  - Error Type: {log.error_type}")
            if log.agent_id:
                lines.append(f"  - Agent ID: {log.agent_id}")
            if log.conversation_id:
                lines.append(f"  - Conversation ID: {log.conversation_id}")

    if len(logs) > 100:
        lines.extend([
            "",
            f"*... and {len(logs) - 100} more logs (use JSON export for complete data)*",
        ])

    lines.extend([
        "",
        "---",
        "",
        "## Analysis Tips",
        "",
        "When analyzing these logs, consider:",
        "",
        "1. **Error Patterns:** Look for repeated errors or error types that cluster together",
        "2. **Timing:** Check if errors correlate with specific times or events",
        "3. **Logger Sources:** High-volume loggers may indicate problem areas",
        "4. **Tracebacks:** The detailed tracebacks above show the exact code paths",
        "5. **Context:** Agent and conversation IDs help trace issues to specific interactions",
        "",
        "---",
        "",
        "*This report was generated by LaborForge System Diagnostics.*",
    ])

    return "\n".join(lines)


@router.get("/tenant/{ecosystem_id}/analytics")
async def get_log_analytics(
    ecosystem_id: int,
    start_date: Optional[datetime] = Query(None, description="Start date for filtering"),
    end_date: Optional[datetime] = Query(None, description="End date for filtering"),
    error_category: Optional[str] = Query(None, description="Filter by error category"),
    category: Optional[str] = Query(None, description="Filter by log category"),
    logger_name: Optional[str] = Query(None, alias="logger", description="Filter by logger name"),
    severity: Optional[str] = Query(None, description="Filter by error severity"),
    search_term: Optional[str] = Query(None, description="Search term for message/logger/context"),
    min_level: int = Query(0, description="Minimum log level (0=all, 20=info, 30=warning, 40=error)"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """
    Get aggregated analytics for ALL filtered logs (not paginated).
    Returns chart-ready aggregations without fetching individual log records.

    This endpoint provides efficient aggregations for data visualization:
    - Log counts by level, category, error type, logger
    - Time-series data (hourly/daily breakdown)
    - Performance metrics (duration percentiles)
    - Top error messages

    All aggregations respect the same filters as the main log endpoint.

    LOGICAL SECTIONS (~405 lines):
    1. ACCESS VALIDATION (lines 1-36): Ecosystem access check
    2. BASE QUERY BUILDING (lines 38-107): Filter construction and base query
    3. LEVEL AND CATEGORY AGGREGATIONS (lines 109-150): By level, category, error type, logger
    4. TIME-SERIES AGGREGATIONS (lines 152-183): By hour and by date
    5. DURATION STATISTICS (lines 185-206): Performance duration metrics
    6. TOP ERRORS AGGREGATION (lines 208-228): Most frequent error messages
    7. HTTP PERFORMANCE METRICS (lines 230-286): Request metrics and success rates
    8. CHAT AND TOOL STATISTICS (lines 288-317): Chat sessions, tool calls, token usage
    9. ERROR SUMMARY AGGREGATIONS (lines 319-353): Error counts and breakdowns
    10. RESPONSE BUILDING (lines 355-405): Construct analytics response
    """
    # =============================================================
    # SECTION 1: ACCESS VALIDATION
    # Ecosystem access check and user authorization
    # =============================================================
    # Validate ecosystem access
    validate_ecosystem_id(ecosystem_id)
    
    # Check if user has access to this ecosystem
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="You don't have access to this ecosystem")

    # =============================================================
    # SECTION 2: BASE QUERY BUILDING
    # Filter construction and base query setup
    # =============================================================
    # Build base query with filters (same pattern as get_tenant_errors)
    # Multi-tenant isolation: STRICTLY show logs scoped to this ecosystem only.
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
        LogEntry.level >= min_level
    )
    
    # Apply date filters
    if start_date:
        query = query.filter(LogEntry.timestamp >= start_date)
    if end_date:
        query = query.filter(LogEntry.timestamp <= end_date)
    
    # Apply category filters
    if error_category:
        query = query.filter(LogEntry.error_type == error_category)
    if category:
        query = query.filter(LogEntry.category == category)
    if logger_name:
        query = query.filter(LogEntry.logger == logger_name)
    if severity:
        query = query.filter(LogEntry.severity == severity)
    if search_term:
        search_pattern = f"%{search_term}%"
        query = query.filter(
            or_(
                LogEntry.message.ilike(search_pattern),
                LogEntry.logger.ilike(search_pattern),
                LogEntry.request_id.ilike(search_pattern)
            )
        )
    
    # 1. Total count
    total_count = query.count()
    
    # Helper function to build filter conditions (to reuse across all aggregations)
    def build_base_filters():
        """Build the list of filter conditions to apply to all aggregation queries"""
        filters = [
            LogEntry.ecosystem_id == ecosystem_id,
            LogEntry.log_scope.in_(['ecosystem', 'request', 'multi_ecosystem']),
            LogEntry.level >= min_level
        ]
        
        if start_date:
            filters.append(LogEntry.timestamp >= start_date)
        if end_date:
            filters.append(LogEntry.timestamp <= end_date)
        if error_category:
            filters.append(LogEntry.error_type == error_category)
        if category:
            filters.append(LogEntry.category == category)
        if logger_name:
            filters.append(LogEntry.logger == logger_name)
        if severity:
            filters.append(LogEntry.severity == severity)
        if search_term:
            search_pattern = f"%{search_term}%"
            filters.append(
                or_(
                    LogEntry.message.ilike(search_pattern),
                    LogEntry.logger.ilike(search_pattern),
                    LogEntry.request_id.ilike(search_pattern)
                )
            )
        
        return filters
    
    base_filters = build_base_filters()

    # =============================================================
    # SECTION 3: LEVEL AND CATEGORY AGGREGATIONS
    # Aggregate by level, category, error type, and logger
    # =============================================================
    # 2. By level (using integer levels: 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL)
    level_map = {10: 'DEBUG', 20: 'INFO', 30: 'WARNING', 40: 'ERROR', 50: 'CRITICAL'}
    by_level_raw = db.query(
        LogEntry.level,
        func.count(LogEntry.id).label('count')
    ).filter(*base_filters).group_by(LogEntry.level).all()
    
    by_level = {level_map.get(level, f'LEVEL_{level}'): count for level, count in by_level_raw}
    
    # 3. By category
    by_category_raw = db.query(
        LogEntry.category,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.category.isnot(None)
    ).group_by(LogEntry.category).all()
    
    by_category = {category: count for category, count in by_category_raw if category}
    
    # 4. By error type
    by_error_type_raw = db.query(
        LogEntry.error_type,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.error_type.isnot(None)
    ).group_by(LogEntry.error_type).all()
    
    by_error_type = {error_type: count for error_type, count in by_error_type_raw if error_type}
    
    # 5. By logger (top 15)
    by_logger_raw = db.query(
        LogEntry.logger,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters
    ).group_by(
        LogEntry.logger
    ).order_by(desc('count')).limit(15).all()
    
    by_logger = {logger: count for logger, count in by_logger_raw}

    # =============================================================
    # SECTION 4: TIME-SERIES AGGREGATIONS
    # Aggregate by hour and by date for timeline charts
    # =============================================================
    # 6. By hour (for timeline chart)
    hour_expr = func.date_trunc('hour', LogEntry.timestamp)
    by_hour_raw = db.query(
        hour_expr.label('hour'),
        func.count(LogEntry.id).label('total'),
        func.sum(case((LogEntry.level >= 40, 1), else_=0)).label('errors'),
        func.sum(case((LogEntry.level == 30, 1), else_=0)).label('warnings'),
        func.sum(case((LogEntry.level <= 20, 1), else_=0)).label('info')
    ).filter(
        *base_filters
    ).group_by(hour_expr).order_by(hour_expr).all()
    
    by_hour = {}
    for hour, total, errors, warnings, info in by_hour_raw:
        hour_str = hour.strftime('%Y-%m-%d %H:00') if hour else 'Unknown'
        by_hour[hour_str] = {
            'total': int(total),
            'errors': int(errors or 0),
            'warnings': int(warnings or 0),
            'info': int(info or 0)
        }
    
    # 7. By date (for daily trends)
    date_expr = func.date(LogEntry.timestamp)
    by_date_raw = db.query(
        date_expr.label('date'),
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters
    ).group_by(date_expr).order_by(date_expr).all()
    
    by_date = {date.strftime('%Y-%m-%d') if date else 'Unknown': count for date, count in by_date_raw}

    # =============================================================
    # SECTION 5: DURATION STATISTICS
    # Performance duration metrics (avg, min, max)
    # =============================================================
    # 8. Duration stats (for performance metrics)
    # Note: Percentiles removed due to SQLAlchemy complexity with within_group()
    # Can be added back later if needed for advanced performance charts
    duration_stats_raw = db.query(
        func.avg(LogEntry.duration_ms).label('avg'),
        func.min(LogEntry.duration_ms).label('min'),
        func.max(LogEntry.duration_ms).label('max'),
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.duration_ms.isnot(None),
        LogEntry.duration_ms > 0
    ).first()
    
    duration_stats = None
    if duration_stats_raw and duration_stats_raw[0] is not None:
        duration_stats = {
            'avg': float(duration_stats_raw[0] or 0),
            'min': float(duration_stats_raw[1] or 0),
            'max': float(duration_stats_raw[2] or 0),
            'count': int(duration_stats_raw[3] or 0)
        }

    # =============================================================
    # SECTION 6: TOP ERRORS AGGREGATION
    # Most frequent error messages
    # =============================================================
    # 9. Top error messages (most frequent)
    top_errors_raw = db.query(
        LogEntry.message,
        LogEntry.level,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.level >= 40  # ERROR and CRITICAL only
    ).group_by(
        LogEntry.message,
        LogEntry.level
    ).order_by(desc('count')).limit(10).all()
    
    top_errors = [
        {
            'message': message,
            'level': level_map.get(level, f'LEVEL_{level}'),
            'count': count
        }
        for message, level, count in top_errors_raw
    ]

    # =============================================================
    # SECTION 7: HTTP PERFORMANCE METRICS
    # Request metrics, success rates, and response times
    # =============================================================
    # 10. Performance metrics (HTTP requests)
    # Important: "requests" here means "HTTP request-shaped log entries", not "all log entries".
    # This is intentionally separate from overall error counts because many errors are background-task
    # errors and not tied to an HTTP request lifecycle.
    http_request_predicate = or_(
        LogEntry.operation_name.like('GET %'),
        LogEntry.operation_name.like('POST %'),
        LogEntry.operation_name.like('PUT %'),
        LogEntry.operation_name.like('DELETE %'),
        LogEntry.operation_name.like('PATCH %'),
        and_(
            LogEntry.category == 'performance',
            LogEntry.duration_ms.isnot(None),
            LogEntry.duration_ms > 0
        )
    )

    http_request_filters = [*base_filters, http_request_predicate]

    total_requests = db.query(func.count(LogEntry.id)).filter(*http_request_filters).scalar() or 0

    successful_requests = (
        db.query(func.count(LogEntry.id))
        .filter(*http_request_filters, LogEntry.level < 40)
        .scalar()
        or 0
    )

    request_error_count = (
        db.query(func.count(LogEntry.id))
        .filter(*http_request_filters, LogEntry.level >= 40)
        .scalar()
        or 0
    )
    if total_requests > 0:
        request_error_count = min(int(request_error_count), int(total_requests))

    # Avg response time should be computed from request-shaped logs with duration_ms.
    http_duration_avg = (
        db.query(func.avg(LogEntry.duration_ms))
        .filter(
            *http_request_filters,
            LogEntry.duration_ms.isnot(None),
            LogEntry.duration_ms > 0,
        )
        .scalar()
    )
    http_avg_response_time_ms = float(http_duration_avg or 0)
    
    # Calculate success rate (defensive: never exceed 100% even if upstream counters drift)
    if total_requests > 0:
        successful_requests = min(successful_requests, total_requests)
        success_rate = (successful_requests / total_requests) * 100
        # Clamp to [0, 100]
        success_rate = max(0.0, min(100.0, float(success_rate)))
    else:
        success_rate = 0.0

    # =============================================================
    # SECTION 8: CHAT AND TOOL STATISTICS
    # Chat sessions, tool calls, tool errors, and token usage
    # =============================================================
    # 11. Chat and tool stats
    chat_logs_query = db.query(func.count(LogEntry.id)).filter(
        *base_filters,
        LogEntry.category.in_(['chat', 'conversation'])
    )
    chat_sessions = chat_logs_query.scalar() or 0
    
    tool_logs_query = db.query(func.count(LogEntry.id)).filter(
        *base_filters,
        LogEntry.category == 'tool'
    )
    tool_calls = tool_logs_query.scalar() or 0
    
    tool_errors_query = db.query(func.count(LogEntry.id)).filter(
        *base_filters,
        LogEntry.category == 'tool',
        LogEntry.level >= 40
    )
    tool_errors = tool_errors_query.scalar() or 0
    
    tool_error_rate = (tool_errors / tool_calls * 100) if tool_calls > 0 else 0
    
    # Count logs with token usage (check if context contains total_tokens key)
    # Use PostgreSQL JSONB key exists operator (?) - context is already JSONB type
    # Alternative: Check if context->>'total_tokens' IS NOT NULL (safer for NULL handling)
    token_usage_query = db.query(func.count(LogEntry.id)).filter(
        *base_filters,
        text("context->>'total_tokens' IS NOT NULL")  # Check if key exists and is not null
    )
    token_usage_logs = token_usage_query.scalar() or 0

    # =============================================================
    # SECTION 9: ERROR SUMMARY AGGREGATIONS
    # Error counts by category and type, active conversations
    # =============================================================
    # 12. Error count (level >= 40)
    error_count_query = db.query(func.count(LogEntry.id)).filter(
        *base_filters,
        LogEntry.level >= 40
    )
    total_errors = error_count_query.scalar() or 0

    # 13. Error breakdowns (error logs only)
    error_by_category_raw = db.query(
        LogEntry.category,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.level >= 40,
        LogEntry.category.isnot(None)
    ).group_by(LogEntry.category).all()
    errors_by_category = {cat: cnt for cat, cnt in error_by_category_raw if cat}

    error_by_error_type_raw = db.query(
        LogEntry.error_type,
        func.count(LogEntry.id).label('count')
    ).filter(
        *base_filters,
        LogEntry.level >= 40,
        LogEntry.error_type.isnot(None)
    ).group_by(LogEntry.error_type).all()
    errors_by_error_type = {et: cnt for et, cnt in error_by_error_type_raw if et}

    # 14. Conversation activity (more intuitive than counting "chat" log entries)
    active_conversations = (
        db.query(func.count(func.distinct(LogEntry.conversation_id)))
        .filter(*base_filters, LogEntry.conversation_id.isnot(None))
        .scalar()
        or 0
    )

    # =============================================================
    # SECTION 10: RESPONSE BUILDING
    # Construct and return analytics response
    # =============================================================
    return {
        'total_count': total_count,
        'by_level': by_level,
        'by_category': by_category,
        'by_error_type': by_error_type,
        'by_logger': by_logger,
        'by_hour': by_hour,
        'by_date': by_date,
        'duration_stats': duration_stats,
        'top_errors': top_errors,
        # Performance metrics
        'performance': {
            'total_requests': total_requests,
            'successful_requests': successful_requests,
            'request_error_count': request_error_count,
            'success_rate': success_rate,
            'avg_response_time_ms': http_avg_response_time_ms,
            'total_with_duration': duration_stats['count'] if duration_stats else 0
        },
        # Chat and tool stats
        'chat': {
            # Backward-compatible (legacy) field:
            # Historically this represented "chat log entries", not distinct sessions.
            'total_sessions': chat_sessions,
            # New, more intuitive field:
            'active_conversations': active_conversations,
            'total_tool_calls': tool_calls,
            'tool_errors': tool_errors,
            'tool_error_rate': tool_error_rate,
            'token_usage_logs': token_usage_logs
        },
        # Error summary
        'errors': {
            'total': total_errors,
            # Backward-compatible: keep by_category populated, but make it truly category-based for error logs.
            'by_category': errors_by_category,
            # New: explicit error_type breakdown for error logs.
            'by_error_type': errors_by_error_type,
            'by_severity': {}  # Could be added if needed
        },
        'filters_applied': {
            'start_date': start_date.isoformat() if start_date else None,
            'end_date': end_date.isoformat() if end_date else None,
            'error_category': error_category,
            'category': category,
            'logger': logger_name,
            'severity': severity,
            'search_term': search_term,
            'min_level': min_level
        }
    }


# Legacy endpoints for backward compatibility
@router.get("/logs/stats")
async def get_log_statistics():
    """Get overall log statistics"""
    # Implementation for backward compatibility
    return {"message": "Use tenant-specific endpoints for detailed statistics"}

@router.get("/logs/debug")
async def debug_logs():
    """Debug log endpoint"""
    # Implementation for backward compatibility
    return {"message": "Use tenant-specific endpoints for detailed logs"}

@router.get("/logs/entries")
async def get_log_entries(limit: int = 100):
    """Get log entries"""
    # Implementation for backward compatibility
    return {"message": "Use tenant-specific endpoints for detailed logs"} 


# ============================================================================
# Distributed Tracing Endpoints
# ============================================================================

class SpanData(BaseModel):
    """Individual span in a distributed trace"""
    span_id: str
    parent_span_id: Optional[str]
    trace_id: str
    operation_name: str
    start_time: datetime
    end_time: Optional[datetime]
    duration_ms: Optional[float]
    success: bool
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    
    # Context
    ecosystem_id: Optional[int] = None
    user_id: Optional[int] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    
    # LLM context
    provider: Optional[str] = None
    model: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    cost: Optional[float] = None
    
    # Tool context
    tool_name: Optional[str] = None
    tool_success: Optional[bool] = None
    
    # HTTP context
    http_method: Optional[str] = None
    http_path: Optional[str] = None
    http_status_code: Optional[int] = None
    
    # Additional attributes
    attributes: Dict[str, Any] = {}
    
    # Hierarchy
    level: int = 0  # Depth in the span tree
    children: List['SpanData'] = []


class TraceData(BaseModel):
    """Complete distributed trace with all spans"""
    trace_id: str
    root_span: Optional[SpanData]
    all_spans: List[SpanData]
    total_duration_ms: float
    span_count: int
    error_count: int
    total_cost: float
    total_tokens: int
    
    # Summary
    operations: Dict[str, int]  # Count by operation type
    providers: Dict[str, int]  # Count by provider
    tools_used: List[str]
    
    # Metadata
    ecosystem_id: Optional[int] = None
    user_id: Optional[int] = None
    started_at: datetime
    ended_at: datetime


class TraceSummary(BaseModel):
    """Summary of a trace for listing"""
    traceId: str
    spans: List[Dict[str, Any]]
    processes: Dict[str, Any] = {}
    warnings: List[str] = []
    startTime: int  # Unix timestamp in microseconds
    duration: int  # Duration in microseconds
    operationName: str  # Root span operation name
    spanCount: int
    errorCount: int
    ecosystemId: Optional[int] = None
    agentId: Optional[int] = None
    conversationId: Optional[int] = None


class TracesListResponse(BaseModel):
    """Response containing list of traces"""
    traces: List[TraceSummary]
    total: int


@router.get("/traces", response_model=TracesListResponse)
async def list_traces(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    agent_id: Optional[int] = Query(None, description="Filter by agent ID"),
    conversation_id: Optional[int] = Query(None, description="Filter by conversation ID"),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of traces to return"),
    start_time: Optional[datetime] = Query(None, description="Start time for filtering"),
    end_time: Optional[datetime] = Query(None, description="End time for filtering"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    List all traces with summary information.
    
    Returns a list of traces grouped by trace_id with basic metadata.
    """
    # Build query for distinct trace_ids
    query = db.query(
        LogEntry.trace_id,
        func.min(LogEntry.timestamp).label('start_time'),
        func.max(LogEntry.timestamp).label('end_time'),
        func.count(LogEntry.id).label('span_count'),
        func.sum(case((LogEntry.level >= 40, 1), else_=0)).label('error_count'),
        func.min(LogEntry.ecosystem_id).label('ecosystem_id'),
        func.min(LogEntry.agent_id).label('agent_id'),
        func.min(LogEntry.conversation_id).label('conversation_id')
    ).filter(
        LogEntry.trace_id.isnot(None),
        LogEntry.trace_id != ''
    )
    
    # Apply filters
    if ecosystem_id:
        query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
    if agent_id:
        query = query.filter(LogEntry.agent_id == agent_id)
    if conversation_id:
        query = query.filter(LogEntry.conversation_id == conversation_id)
    if start_time:
        query = query.filter(LogEntry.timestamp >= start_time)
    if end_time:
        query = query.filter(LogEntry.timestamp <= end_time)
    
    # Check access: user must have access to the ecosystems
    if not current_user.is_superuser:
        user_ecosystem_ids = set(
            m.ecosystem_id for m in 
            db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == current_user.id
            ).all()
        )
        if ecosystem_id:
            if ecosystem_id not in user_ecosystem_ids:
                raise HTTPException(status_code=403, detail="Access denied to this ecosystem")
        else:
            # Filter to only ecosystems user has access to
            query = query.filter(LogEntry.ecosystem_id.in_(user_ecosystem_ids))
    
    # Group by trace_id and get summary
    trace_summaries = query.group_by(LogEntry.trace_id).order_by(desc('start_time')).limit(limit).all()
    
    # Build response
    traces = []
    for summary in trace_summaries:
        trace_id = summary.trace_id
        
        # Get all spans for this trace to build the response
        span_entries = db.query(LogEntry).filter(
            LogEntry.trace_id == trace_id
        ).order_by(LogEntry.timestamp).all()
        
        # Build spans list
        spans = []
        for entry in span_entries:
            if entry.span_id:
                # Convert timestamp to microseconds (Unix timestamp)
                start_time_us = int(entry.timestamp.timestamp() * 1_000_000) if entry.timestamp else 0
                
                # Calculate duration (use context duration_ms if available, else estimate)
                duration_us = 0
                if entry.context and 'duration_ms' in entry.context:
                    duration_us = int(entry.context['duration_ms'] * 1000)
                elif entry.duration_ms:
                    duration_us = int(entry.duration_ms * 1000)
                
                # Build tags from context
                tags: Dict[str, Any] = {}
                if entry.context:
                    tags.update(entry.context)
                if entry.operation_name:
                    tags['operation.name'] = entry.operation_name
                if entry.ecosystem_id:
                    tags['ecosystem.id'] = entry.ecosystem_id
                if entry.agent_id:
                    tags['agent.id'] = entry.agent_id
                if entry.conversation_id:
                    tags['conversation.id'] = entry.conversation_id
                
                spans.append({
                    'traceId': trace_id,
                    'spanId': entry.span_id,
                    'operationName': entry.operation_name or entry.logger or 'unknown',
                    'startTime': start_time_us,
                    'duration': duration_us,
                    'tags': tags,
                    'logs': [],
                    'references': []
                })
        
        # Get root span operation name
        root_span = spans[0] if spans else None
        operation_name = root_span['operationName'] if root_span else 'unknown'
        
        # Calculate total duration
        if spans:
            start_time_us = min(s['startTime'] for s in spans)
            end_time_us = max(s['startTime'] + s['duration'] for s in spans)
            total_duration = end_time_us - start_time_us
        else:
            start_time_us = int(summary.start_time.timestamp() * 1_000_000) if summary.start_time else 0
            end_time_us = int(summary.end_time.timestamp() * 1_000_000) if summary.end_time else start_time_us
            total_duration = end_time_us - start_time_us
        
        traces.append(TraceSummary(
            traceId=trace_id,
            spans=spans,
            processes={},
            warnings=[],
            startTime=start_time_us,
            duration=total_duration,
            operationName=operation_name,
            spanCount=summary.span_count or len(spans),
            errorCount=int(summary.error_count or 0),
            ecosystemId=summary.ecosystem_id,
            agentId=summary.agent_id,
            conversationId=summary.conversation_id
        ))
    
    return TracesListResponse(
        traces=traces,
        total=len(traces)
    )


@router.get("/traces/{trace_id}", response_model=TraceData)
async def get_trace(
    trace_id: str = PathParam(..., description="Trace ID to retrieve"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get complete distributed trace with all spans.

    Returns hierarchical span data for waterfall visualization.
    Includes timing, costs, errors, and relationships.

    LOGICAL SECTIONS (~168 lines):
    1. VALIDATION AND ACCESS CHECK (lines 1-42): Validate trace_id, query, access check
    2. SPAN DATA BUILDING (lines 44-98): Build span data from log entries
    3. SPAN HIERARCHY (lines 100-111): Build span tree structure
    4. SUMMARY STATISTICS (lines 113-146): Calculate statistics (errors, cost, tokens)
    5. RESPONSE BUILDING (lines 148-168): Create TraceData response
    """
    # =============================================================
    # SECTION 1: VALIDATION AND ACCESS CHECK
    # Validate trace_id format, query entries, access check
    # =============================================================
    # Validate trace_id format (32 hex chars)
    if not re.match(r'^[0-9a-f]{32}$', trace_id):
        raise HTTPException(status_code=400, detail="Invalid trace ID format")
    
    # Query all log entries for this trace
    log_entries = db.query(LogEntry).filter(
        LogEntry.trace_id == trace_id
    ).order_by(LogEntry.timestamp).all()
    
    if not log_entries:
        raise HTTPException(status_code=404, detail="Trace not found")
    
    # Check access: user must have access to the ecosystem
    ecosystem_ids = set(entry.ecosystem_id for entry in log_entries if entry.ecosystem_id)
    if ecosystem_ids:
        # Check if user is member of any of these ecosystems
        user_ecosystem_ids = set(
            m.ecosystem_id for m in 
            db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == current_user.id
            ).all()
        )
        
        if not ecosystem_ids.intersection(user_ecosystem_ids):
            # Audit log unauthorized access attempt
            logger.warning(
                f"Unauthorized trace access attempt: user {current_user.id} "
                f"tried to access trace {trace_id} in ecosystems {ecosystem_ids}"
            )
            raise HTTPException(status_code=403, detail="Access denied to this trace")

    # =============================================================
    # SECTION 2: SPAN DATA BUILDING
    # Build span data from log entries
    # =============================================================
    # Build span data from log entries
    spans_by_id: Dict[str, SpanData] = {}
    
    for entry in log_entries:
        # Skip entries without span_id
        if not entry.span_id:
            continue
        
        # Calculate end time and duration
        end_time = entry.timestamp
        if entry.duration_ms:
            start_time = entry.timestamp - timedelta(milliseconds=entry.duration_ms)
        else:
            start_time = entry.timestamp
            entry.duration_ms = 0
        
        # Extract HTTP attributes from context
        http_method = None
        http_path = None
        http_status_code = None
        if entry.context:
            http_method = entry.context.get('http.method') or entry.context.get('http_method')
            http_path = entry.context.get('http.path') or entry.context.get('http_path')
            http_status_code = entry.context.get('http.status_code') or entry.context.get('http_status_code')
        
        span = SpanData(
            span_id=entry.span_id,
            parent_span_id=entry.parent_span_id,
            trace_id=entry.trace_id,
            operation_name=entry.operation_name or entry.logger or "unknown",
            start_time=start_time,
            end_time=end_time,
            duration_ms=entry.duration_ms,
            success=entry.success if entry.success is not None else (entry.level < 40),
            error_type=entry.error_type,
            error_message=entry.message if entry.level >= 40 else None,
            ecosystem_id=entry.ecosystem_id,
            user_id=entry.user_id,
            agent_id=entry.agent_id,
            conversation_id=entry.conversation_id,
            provider=entry.provider,
            model=entry.model,
            input_tokens=entry.input_tokens,
            output_tokens=entry.output_tokens,
            total_tokens=entry.total_tokens,
            cost=float(entry.cost) if entry.cost else None,
            tool_name=entry.tool_name,
            tool_success=entry.tool_success,
            http_method=http_method,
            http_path=http_path,
            http_status_code=http_status_code,
            attributes=entry.context or {},
            children=[]
        )
        
        spans_by_id[entry.span_id] = span

    # =============================================================
    # SECTION 3: SPAN HIERARCHY
    # Build span tree structure from parent-child relationships
    # =============================================================
    # Build span hierarchy
    root_span = None
    for span in spans_by_id.values():
        if span.parent_span_id and span.parent_span_id in spans_by_id:
            parent = spans_by_id[span.parent_span_id]
            parent.children.append(span)
            span.level = parent.level + 1
        else:
            # This is a root span
            if root_span is None or span.start_time < root_span.start_time:
                root_span = span

    # =============================================================
    # SECTION 4: SUMMARY STATISTICS
    # Calculate error count, cost, tokens, operations, providers
    # =============================================================
    # Calculate summary statistics
    all_spans = list(spans_by_id.values())
    error_count = sum(1 for s in all_spans if not s.success)
    total_cost = sum(s.cost for s in all_spans if s.cost)
    total_tokens = sum(s.total_tokens for s in all_spans if s.total_tokens)
    
    # Count operations and providers
    operations: Dict[str, int] = {}
    providers: Dict[str, int] = {}
    tools_used: List[str] = []
    
    for span in all_spans:
        # Count operations
        op_type = span.operation_name.split()[0] if span.operation_name else "unknown"
        operations[op_type] = operations.get(op_type, 0) + 1
        
        # Count providers
        if span.provider:
            providers[span.provider] = providers.get(span.provider, 0) + 1
        
        # Track tools
        if span.tool_name and span.tool_name not in tools_used:
            tools_used.append(span.tool_name)
    
    # Calculate total duration
    if root_span and root_span.duration_ms:
        total_duration_ms = root_span.duration_ms
    else:
        # Fallback: calculate from start to end
        start_times = [s.start_time for s in all_spans if s.start_time]
        end_times = [s.end_time for s in all_spans if s.end_time]
        if start_times and end_times:
            total_duration_ms = (max(end_times) - min(start_times)).total_seconds() * 1000
        else:
            total_duration_ms = 0
    
    # =============================================================
    # SECTION 5: RESPONSE BUILDING
    # Create TraceData response with all computed data
    # =============================================================
    # Get trace metadata
    first_entry = log_entries[0]
    last_entry = log_entries[-1]

    return TraceData(
        trace_id=trace_id,
        root_span=root_span,
        all_spans=all_spans,
        total_duration_ms=total_duration_ms,
        span_count=len(all_spans),
        error_count=error_count,
        total_cost=total_cost,
        total_tokens=total_tokens,
        operations=operations,
        providers=providers,
        tools_used=tools_used,
        ecosystem_id=first_entry.ecosystem_id,
        user_id=first_entry.user_id,
        started_at=first_entry.timestamp,
        ended_at=last_entry.timestamp
    )


# ============================================================================
# Related Logs & Similar Issues Endpoints
# ============================================================================

class RelatedLogsQuery(BaseModel):
    """Query parameters for finding related logs"""
    user_id: Optional[int] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    trace_id: Optional[str] = None
    error_type: Optional[str] = None
    operation_name: Optional[str] = None
    logger: Optional[str] = None  # Logger name (e.g., "modules.api.notification_websocket")
    category: Optional[str] = None  # Log category (e.g., "system")
    time_window_hours: int = 24
    limit: int = 50


class SimilarIssue(BaseModel):
    """A similar issue found in logs"""
    log_id: str
    timestamp: datetime
    message: str
    error_type: Optional[str]
    operation_name: Optional[str]
    similarity_score: float
    similarity_reasons: List[str]
    
    # Context for navigation
    user_id: Optional[int] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    trace_id: Optional[str] = None


class RelatedLogsResponse(BaseModel):
    """Response containing related logs"""
    query: RelatedLogsQuery
    related_logs: List[SpanData]
    total_count: int
    grouped_by_trace: Dict[str, List[SpanData]]
    grouped_by_conversation: Dict[str, List[SpanData]]
    grouped_by_error_type: Dict[str, List[SpanData]]


@router.post("/logs/related", response_model=RelatedLogsResponse)
async def find_related_logs(
    query: RelatedLogsQuery,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Find logs related to a specific context (user, agent, conversation, trace, error, logger).
    
    Groups results by trace, conversation, and error type for easy navigation.
    """
    # Build query filters
    filters = []
    
    if query.user_id:
        filters.append(LogEntry.user_id == query.user_id)
    if query.agent_id:
        filters.append(LogEntry.agent_id == query.agent_id)
    if query.conversation_id:
        filters.append(LogEntry.conversation_id == query.conversation_id)
    if query.trace_id:
        filters.append(LogEntry.trace_id == query.trace_id)
    if query.error_type:
        filters.append(LogEntry.error_type == query.error_type)
    if query.operation_name:
        filters.append(LogEntry.operation_name.like(f"%{query.operation_name}%"))
    if query.logger:
        filters.append(LogEntry.logger == query.logger)
    if query.category:
        filters.append(LogEntry.category == query.category)
    
    # Time window filter
    time_cutoff = datetime.now() - timedelta(hours=query.time_window_hours)
    filters.append(LogEntry.timestamp >= time_cutoff)
    
    # Query logs
    log_entries = db.query(LogEntry).filter(
        and_(*filters)
    ).order_by(desc(LogEntry.timestamp)).limit(query.limit).all()
    
    # Check access: user must have access to all ecosystems in results
    ecosystem_ids = set(entry.ecosystem_id for entry in log_entries if entry.ecosystem_id)
    if ecosystem_ids:
        user_ecosystem_ids = set(
            m.ecosystem_id for m in 
            db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == current_user.id
            ).all()
        )
        
        if not ecosystem_ids.issubset(user_ecosystem_ids):
            raise HTTPException(status_code=403, detail="Access denied to some logs")
    
    # Convert to SpanData (generate span_id for logs without one)
    related_logs = []
    for entry in log_entries:
        # Generate a span_id from log_id if not present
        span_id = entry.span_id or entry.log_id[:16] if entry.log_id else f"log_{entry.id}"
        
        # Calculate start time
        if entry.duration_ms:
            start_time = entry.timestamp - timedelta(milliseconds=entry.duration_ms)
        else:
            start_time = entry.timestamp
        
        span = SpanData(
            span_id=span_id,
            parent_span_id=entry.parent_span_id,
            trace_id=entry.trace_id or "",
            operation_name=entry.operation_name or entry.logger or "unknown",
            start_time=start_time,
            end_time=entry.timestamp,
            duration_ms=entry.duration_ms,
            success=entry.success if entry.success is not None else (entry.level < 40),
            error_type=entry.error_type,
            error_message=entry.message if entry.level >= 40 else None,
            ecosystem_id=entry.ecosystem_id,
            user_id=entry.user_id,
            agent_id=entry.agent_id,
            conversation_id=entry.conversation_id,
            provider=entry.provider,
            model=entry.model,
            input_tokens=entry.input_tokens,
            output_tokens=entry.output_tokens,
            total_tokens=entry.total_tokens,
            cost=float(entry.cost) if entry.cost else None,
            tool_name=entry.tool_name,
            tool_success=entry.tool_success,
            attributes=entry.context or {},
            level=0,
            children=[]
        )
        related_logs.append(span)
    
    # Group by trace
    grouped_by_trace: Dict[str, List[SpanData]] = {}
    for log in related_logs:
        if log.trace_id:
            if log.trace_id not in grouped_by_trace:
                grouped_by_trace[log.trace_id] = []
            grouped_by_trace[log.trace_id].append(log)
    
    # Group by conversation
    grouped_by_conversation: Dict[str, List[SpanData]] = {}
    for log in related_logs:
        if log.conversation_id:
            conv_key = str(log.conversation_id)
            if conv_key not in grouped_by_conversation:
                grouped_by_conversation[conv_key] = []
            grouped_by_conversation[conv_key].append(log)
    
    # Group by error type
    grouped_by_error_type: Dict[str, List[SpanData]] = {}
    for log in related_logs:
        if log.error_type:
            if log.error_type not in grouped_by_error_type:
                grouped_by_error_type[log.error_type] = []
            grouped_by_error_type[log.error_type].append(log)
    
    return RelatedLogsResponse(
        query=query,
        related_logs=related_logs,
        total_count=len(related_logs),
        grouped_by_trace=grouped_by_trace,
        grouped_by_conversation=grouped_by_conversation,
        grouped_by_error_type=grouped_by_error_type
    )


@router.get("/logs/{log_id}/similar", response_model=List[SimilarIssue])
async def find_similar_issues(
    log_id: str = PathParam(..., description="Log ID to find similar issues for"),
    limit: int = Query(10, description="Maximum number of similar issues to return"),
    time_window_hours: int = Query(168, description="Time window in hours (default 7 days)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Find similar issues to a given log entry.
    
    Similarity is based on:
    - Same error type
    - Same operation name
    - Same agent
    - Similar timing
    - Same failure patterns
    
    Returns logs sorted by similarity score.
    """
    # Get the reference log
    ref_log = db.query(LogEntry).filter(LogEntry.log_id == log_id).first()
    if not ref_log:
        raise HTTPException(status_code=404, detail="Log not found")
    
    # Check access
    if ref_log.ecosystem_id:
        is_member = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ref_log.ecosystem_id
        ).first()
        
        if not is_member:
            raise HTTPException(status_code=403, detail="Access denied to this log")
    
    # Build similarity query
    time_cutoff = datetime.now() - timedelta(hours=time_window_hours)
    
    # Build OR conditions for similarity matching
    # Note: Use is_() for nullable fields since NULL == NULL returns NULL in SQL
    similarity_conditions = []
    
    # Same logger (strongest signal for logs without metadata)
    if ref_log.logger:
        similarity_conditions.append(LogEntry.logger == ref_log.logger)
    
    # Same error type (when not null)
    if ref_log.error_type:
        similarity_conditions.append(LogEntry.error_type == ref_log.error_type)
    
    # Same operation (when not null)
    if ref_log.operation_name:
        similarity_conditions.append(LogEntry.operation_name == ref_log.operation_name)
    
    # Same agent (when not null)
    if ref_log.agent_id:
        similarity_conditions.append(LogEntry.agent_id == ref_log.agent_id)
    
    # Same provider/model for errors
    if ref_log.provider and ref_log.model and ref_log.level >= 40:
        similarity_conditions.append(
            and_(
                LogEntry.level >= 40,
                LogEntry.provider == ref_log.provider,
                LogEntry.model == ref_log.model
            )
        )
    
    # Same message (fallback for logs with no metadata)
    similarity_conditions.append(
        and_(
            LogEntry.message == ref_log.message,
            LogEntry.level == ref_log.level
        )
    )
    
    # Same category + level (broad match)
    if ref_log.category:
        similarity_conditions.append(
            and_(
                LogEntry.category == ref_log.category,
                LogEntry.level == ref_log.level
            )
        )
    
    # Find logs with similar characteristics
    similar_logs = db.query(LogEntry).filter(
        LogEntry.log_id != log_id,  # Exclude the reference log
        LogEntry.timestamp >= time_cutoff,
        or_(*similarity_conditions) if similarity_conditions else True
    ).order_by(desc(LogEntry.timestamp)).limit(limit * 3).all()  # Get more for scoring
    
    # Check access to similar logs
    if similar_logs:
        ecosystem_ids = set(log.ecosystem_id for log in similar_logs if log.ecosystem_id)
        if ecosystem_ids:
            user_ecosystem_ids = set(
                m.ecosystem_id for m in 
                db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.user_id == current_user.id
                ).all()
            )
            
            # Filter out logs user doesn't have access to
            similar_logs = [
                log for log in similar_logs 
                if not log.ecosystem_id or log.ecosystem_id in user_ecosystem_ids
            ]
    
    # Calculate similarity scores
    scored_issues = []
    for log in similar_logs:
        score = 0.0
        reasons = []
        
        # Same logger (high weight - same code path)
        if log.logger and ref_log.logger and log.logger == ref_log.logger:
            score += 0.4
            # Show a short version of the logger
            logger_short = log.logger.split('.')[-1] if '.' in log.logger else log.logger
            reasons.append(f"Same logger: {logger_short}")
        
        # Same message (high weight - especially for logs with no metadata)
        if log.message == ref_log.message:
            score += 0.5
            msg_preview = log.message[:50] + "..." if len(log.message) > 50 else log.message
            reasons.append(f"Same message: {msg_preview}")
        
        # Same error type (high weight)
        if log.error_type and log.error_type == ref_log.error_type:
            score += 0.4
            reasons.append(f"Same error type: {log.error_type}")
        
        # Same operation (medium weight)
        if log.operation_name and log.operation_name == ref_log.operation_name:
            score += 0.25
            reasons.append(f"Same operation: {log.operation_name}")
        
        # Same agent (medium weight)
        if log.agent_id and log.agent_id == ref_log.agent_id:
            score += 0.2
            reasons.append(f"Same agent: {log.agent_id}")
        
        # Same category (low weight)
        if log.category == ref_log.category:
            score += 0.1
            reasons.append(f"Same category: {log.category}")
        
        # Same level (low weight for non-errors, helps group similar warnings/info)
        if log.level == ref_log.level:
            score += 0.05
            # Don't add as reason - too common
        
        # Same provider/model (low weight)
        if log.provider and log.provider == ref_log.provider:
            score += 0.1
            reasons.append(f"Same provider: {log.provider}")
        
        # Similar duration (low weight)
        if log.duration_ms and ref_log.duration_ms:
            duration_diff = abs(log.duration_ms - ref_log.duration_ms)
            if duration_diff < ref_log.duration_ms * 0.2:  # Within 20%
                score += 0.05
                reasons.append("Similar duration")
        
        # Only include if score is meaningful (lowered threshold for message-only matches)
        if score >= 0.15:
            scored_issues.append(SimilarIssue(
                log_id=log.log_id,
                timestamp=log.timestamp,
                message=log.message,
                error_type=log.error_type,
                operation_name=log.operation_name,
                similarity_score=score,
                similarity_reasons=reasons,
                user_id=log.user_id,
                agent_id=log.agent_id,
                conversation_id=log.conversation_id,
                trace_id=log.trace_id
            ))
    
    # Sort by similarity score (descending) and limit
    scored_issues.sort(key=lambda x: x.similarity_score, reverse=True)
    return scored_issues[:limit] 