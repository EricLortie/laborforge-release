"""Secure Platform Debug MCP server.

This server is a narrow, agent-friendly facade over existing LaborForge
diagnostics surfaces. It intentionally favors bounded, redacted, structured
responses over raw operational dumps.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.mcp_servers._framework import (
    ANNOTATIONS_READ_ONLY,
    BaseMCPServer,
    DurationEstimate,
    ToolAnnotations,
    mcp_tool,
)

logger = logging.getLogger(__name__)

_LEVEL_NAMES = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
_SEVERITY_LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}
_SAFE_TEST_SUITES = {
    "mcp_contract": ["python", "-m", "pytest", "tests/smoke_test_mcp_contract.py", "-q", "--tb=short"],
    "external_mcp_smoke": ["python", "scripts/smoke/external_mcp_smoke.py"],
    # Voice sidecar health + auth contract. No LLM, no paid provider calls;
    # SKIPs (exit 0) when the optional voice profile isn't running.
    "voice_sidecar": ["python", "tests/smoke_test_voice_sidecar.py"],
    # Agent-to-agent voice round-trip (the podcast-mode primitive): one agent
    # voice-chats another through the shipped voice_chat_with_agent service.
    # Opt-in — SKIPs unless LF_VOICE_ROUNDTRIP_LIVE=1 (reaches paid TTS/STT and
    # runs one LLM turn); also SKIPs when the voice profile is off.
    "voice_roundtrip": ["python", "tests/smoke_test_agent_voice_chat.py"],
}
_SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|token|secret|password|authorization|cookie|credential|private[_-]?key)",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)\b(bearer\s+[a-z0-9._\-]+|lf_ext_[a-z0-9_\-]+|sk-[a-z0-9_\-]+)\b"
)
_TRACE_ID_RE = re.compile(r"^[a-fA-F0-9]{16,64}$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _redact(value: Any, *, max_string: int = 500) -> Any:
    """Redact common secret shapes while preserving useful debugging context."""
    if value is None:
        return None
    if isinstance(value, dict):
        redacted: Dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if _SECRET_KEY_RE.search(key_str):
                redacted[key_str] = "[REDACTED]"
            else:
                redacted[key_str] = _redact(item, max_string=max_string)
        return redacted
    if isinstance(value, list):
        return [_redact(item, max_string=max_string) for item in value[:50]]
    if isinstance(value, tuple):
        return [_redact(item, max_string=max_string) for item in list(value)[:50]]
    if isinstance(value, str):
        text = _SECRET_VALUE_RE.sub("[REDACTED]", value)
        if len(text) > max_string:
            return text[:max_string] + "...[truncated]"
        return text
    return value


def _quality_envelope(
    *,
    sources: List[str],
    elapsed_ms: int,
    confidence: str = "medium",
    truncated: bool = False,
    scope: str = "platform",
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    return {
        "sources": sources,
        "elapsed_ms": elapsed_ms,
        "confidence": confidence,
        "truncated": truncated,
        "scope": scope,
        "ecosystem_id": ecosystem_id,
        "generated_at": _utcnow().isoformat(),
    }


from modules.services.platform_chat.mcp_tools import PlatformChatToolsMixin


class PlatformDebugServer(PlatformChatToolsMixin, BaseMCPServer):
    """Secure, bounded platform debugging tools for agents and local coding agents.

    Mixes in PlatformChatToolsMixin so the local coding agent (and any
    other external integration with platform-debug access) can read +
    post on the platform chat rooms — see ``modules/services/platform_chat``.
    """

    SERVER_NAME = "platform-debug-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Secure platform debugging and triage tools"

    def _context_ecosystem_id(self) -> Optional[int]:
        value = (self.context or {}).get("ecosystem_id")
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _context_agent_id(self) -> Optional[int]:
        value = (self.context or {}).get("agent_id")
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    async def _health_check(self, **kwargs) -> Dict[str, Any]:
        db = self._get_db_session()
        started = _utcnow()
        try:
            db.execute(text("SELECT 1"))
            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "tools_count": len(self._tool_definitions),
                "quality": _quality_envelope(
                    sources=["database"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("Platform debug health check failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_debug_snapshot",
        description="One-call secure platform status snapshot with health, integrity, MCP, and degradation signals",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_debug_snapshot(self, include_public_status: bool = True) -> Dict[str, Any]:
        started = _utcnow()
        db = self._get_db_session()
        sources = ["PlatformIntegrityService.run_quick_check", "mcp_server_instances", "degradation_states"]
        try:
            from modules.models import DegradationState, MCPServerInstance, PlatformIntegrityReport
            from modules.services.platform_integrity_service import PlatformIntegrityService

            quick = PlatformIntegrityService(db).run_quick_check()
            latest_integrity = (
                db.query(PlatformIntegrityReport)
                .filter(PlatformIntegrityReport.scope == "platform")
                .order_by(PlatformIntegrityReport.created_at.desc())
                .first()
            )
            mcp_total = db.query(func.count(MCPServerInstance.id)).scalar() or 0
            mcp_enabled = (
                db.query(func.count(MCPServerInstance.id))
                .filter(MCPServerInstance.enabled == True)  # noqa: E712
                .scalar()
                or 0
            )
            degraded = (
                db.query(DegradationState)
                .filter(
                    DegradationState.status.in_(["degraded", "disabled", "maintenance"]),
                    DegradationState.recovered_at.is_(None),
                )
                .order_by(DegradationState.updated_at.desc())
                .limit(10)
                .all()
            )

            public_status: Optional[Dict[str, Any]] = None
            if include_public_status:
                try:
                    from modules.api.public import build_public_status_payload
                    from modules.utils.public_base_url import get_public_base_url_from_env

                    public_status = await build_public_status_payload(
                        db=db,
                        public_base_url=get_public_base_url_from_env() or "http://localhost:17000",
                        ttl_seconds=30,
                    )
                    sources.append("build_public_status_payload")
                except Exception as exc:  # pylint: disable=broad-except
                    public_status = {"status": "unavailable", "error": str(exc)}

            blocking = []
            if not quick.database_ok:
                blocking.append("database")
            if not quick.celery_ok:
                blocking.append("celery")
            public_platform_status = (
                str(public_status.get("platform_status") or "").lower()
                if isinstance(public_status, dict)
                else ""
            )
            if public_platform_status in ("degraded", "unhealthy") or (
                degraded and not public_platform_status
            ):
                blocking.append("degradation")

            status = "healthy"
            if blocking:
                status = "unhealthy" if "database" in blocking else "degraded"

            return {
                "status": status,
                "blocking_subsystems": blocking,
                "health": {
                    "database": bool(quick.database_ok),
                    "redis": bool(quick.redis_ok),
                    "celery": bool(quick.celery_ok),
                },
                "integrity": {
                    "latest_report_id": latest_integrity.id if latest_integrity else None,
                    "latest_status": latest_integrity.status if latest_integrity else "unknown",
                    "created_at": _iso(latest_integrity.created_at) if latest_integrity else None,
                },
                "mcp": {
                    "instances_total": mcp_total,
                    "instances_enabled": mcp_enabled,
                    "instances_disabled": max(0, mcp_total - mcp_enabled),
                },
                "degradation": [
                    {
                        "scope": item.scope,
                        "entity_id": item.entity_id,
                        "status": item.status,
                        "reason": _redact(item.reason, max_string=240),
                        "updated_at": _iso(item.updated_at),
                    }
                    for item in degraded
                ],
                "public_status": _redact(public_status, max_string=1000) if public_status else None,
                "quality": _quality_envelope(
                    sources=sources,
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high" if not blocking else "medium",
                    truncated=len(degraded) >= 10,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_debug_snapshot failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_debug_triage",
        description="Prioritized triage snapshot with recent errors, failed tool calls, degradation, and next diagnostic steps",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_debug_triage(self, hours: int = 6, limit: int = 20) -> Dict[str, Any]:
        started = _utcnow()
        hours = _clamp_int(hours, 6, 1, 72)
        limit = _clamp_int(limit, 20, 1, 100)
        ecosystem_id = self._context_ecosystem_id()
        db = self._get_db_session()
        try:
            from modules.models import DegradationState, LogEntry, MCPToolCallLog

            cutoff = _utcnow() - timedelta(hours=hours)
            log_query = db.query(LogEntry).filter(LogEntry.timestamp >= cutoff, LogEntry.level >= 30)
            if ecosystem_id is not None:
                log_query = log_query.filter(LogEntry.ecosystem_id == ecosystem_id)
            else:
                log_query = log_query.filter(LogEntry.tenant_isolated == False)  # noqa: E712
            logs = log_query.order_by(LogEntry.timestamp.desc()).limit(limit).all()

            failed_tool_query = db.query(MCPToolCallLog).filter(
                MCPToolCallLog.timestamp >= cutoff,
                MCPToolCallLog.success == False,  # noqa: E712
            )
            if ecosystem_id is not None:
                failed_tool_query = failed_tool_query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
            failed_tools = failed_tool_query.order_by(MCPToolCallLog.timestamp.desc()).limit(limit).all()

            degraded = (
                db.query(DegradationState)
                .filter(DegradationState.status.in_(["degraded", "disabled", "maintenance"]))
                .order_by(DegradationState.updated_at.desc())
                .limit(10)
                .all()
            )

            components = Counter(log.logger or "unknown" for log in logs)
            error_types = Counter(log.error_type or "unknown" for log in logs if log.level >= 40)
            failed_tool_names = Counter(call.tool_name for call in failed_tools)
            findings = []
            if logs:
                findings.append({
                    "kind": "logs",
                    "severity": "error" if any(log.level >= 40 for log in logs) else "warning",
                    "summary": f"{len(logs)} warning/error log entries in {hours}h",
                    "top_components": dict(components.most_common(5)),
                })
            if failed_tools:
                findings.append({
                    "kind": "mcp_tools",
                    "severity": "warning",
                    "summary": f"{len(failed_tools)} failed MCP tool calls in {hours}h",
                    "top_tools": dict(failed_tool_names.most_common(5)),
                })
            if degraded:
                findings.append({
                    "kind": "degradation",
                    "severity": "error",
                    "summary": f"{len(degraded)} degraded/disabled entities currently tracked",
                })

            next_steps = ["platform_logs_query", "platform_mcp_audit"]
            if degraded:
                next_steps.insert(0, "platform_recovery_plan")
            if error_types:
                next_steps.append("platform_trace_lookup")

            return {
                "status": "success",
                "time_range_hours": hours,
                "scope": "ecosystem" if ecosystem_id else "platform",
                "ecosystem_id": ecosystem_id,
                "findings": findings,
                "recent_errors": [
                    {
                        "timestamp": _iso(log.timestamp),
                        "level": _LEVEL_NAMES.get(log.level, str(log.level)),
                        "logger": log.logger,
                        "message": _redact(log.message, max_string=280),
                        "trace_id": log.trace_id,
                        "request_id": log.request_id,
                    }
                    for log in logs[:10]
                ],
                "failed_tools": [
                    {
                        "timestamp": _iso(call.timestamp),
                        "tool_name": call.tool_name,
                        "error_type": call.error_type,
                        "error_message": _redact(call.error_message, max_string=240),
                        "duration_ms": call.duration_ms,
                    }
                    for call in failed_tools[:10]
                ],
                "next_diagnostic_tools": next_steps,
                "quality": _quality_envelope(
                    sources=["log_entries", "mcp_tool_call_logs", "degradation_states"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="medium",
                    truncated=len(logs) >= limit or len(failed_tools) >= limit,
                    scope="ecosystem" if ecosystem_id else "platform",
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_debug_triage failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_logs_query",
        description="Structured, redacted log query with bounded time range, tenant scoping, and trace hints",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
        input_constraints={
            "component": {"maxLength": 120},
            "trace_id": {"maxLength": 64},
            "request_id": {"maxLength": 80},
        },
    )
    async def _platform_logs_query(
        self,
        hours: int = 2,
        severity: str = "error",
        component: Optional[str] = None,
        trace_id: Optional[str] = None,
        request_id: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        started = _utcnow()
        hours = _clamp_int(hours, 2, 1, 168)
        limit = _clamp_int(limit, 50, 1, 200)
        severity = (severity or "error").lower()
        min_level = _SEVERITY_LEVELS.get(severity, 40)
        ecosystem_id = self._context_ecosystem_id()
        db = self._get_db_session()
        try:
            from modules.models import LogEntry

            query = db.query(LogEntry).filter(LogEntry.timestamp >= _utcnow() - timedelta(hours=hours))
            query = query.filter(LogEntry.level >= min_level)
            if ecosystem_id is not None:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
            else:
                query = query.filter(LogEntry.tenant_isolated == False)  # noqa: E712
            if component:
                query = query.filter(LogEntry.logger.ilike(f"%{component[:120]}%"))
            if trace_id:
                if not _TRACE_ID_RE.match(trace_id):
                    return {"status": "error", "error": "trace_id must be hex and 16-64 characters"}
                query = query.filter(LogEntry.trace_id == trace_id)
            if request_id:
                query = query.filter(LogEntry.request_id == request_id[:80])

            rows = query.order_by(LogEntry.timestamp.desc()).limit(limit + 1).all()
            truncated = len(rows) > limit
            rows = rows[:limit]
            by_logger = Counter(row.logger or "unknown" for row in rows)
            by_error = Counter(row.error_type or "unknown" for row in rows if row.error_type)
            return {
                "status": "success",
                "filters": {
                    "hours": hours,
                    "severity": severity,
                    "component": component,
                    "trace_id": trace_id,
                    "request_id": request_id,
                    "limit": limit,
                },
                "summary": {
                    "returned": len(rows),
                    "top_loggers": dict(by_logger.most_common(8)),
                    "error_types": dict(by_error.most_common(8)),
                },
                "entries": [
                    {
                        "log_id": row.log_id,
                        "timestamp": _iso(row.timestamp),
                        "level": _LEVEL_NAMES.get(row.level, str(row.level)),
                        "logger": row.logger,
                        "category": row.category,
                        "error_type": row.error_type,
                        "message": _redact(row.message, max_string=500),
                        "trace_id": row.trace_id,
                        "span_id": row.span_id,
                        "request_id": row.request_id,
                        "operation_name": row.operation_name,
                        "duration_ms": row.duration_ms,
                    }
                    for row in rows
                ],
                "quality": _quality_envelope(
                    sources=["log_entries"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                    truncated=truncated,
                    scope="ecosystem" if ecosystem_id else "platform",
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_logs_query failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_trace_lookup",
        description="Lookup trace-related log entries and summarize related operations",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
        input_constraints={"trace_id": {"minLength": 16, "maxLength": 64}},
    )
    async def _platform_trace_lookup(self, trace_id: str, limit: int = 100) -> Dict[str, Any]:
        started = _utcnow()
        if not _TRACE_ID_RE.match(trace_id or ""):
            return {"status": "error", "error": "trace_id must be hex and 16-64 characters"}
        limit = _clamp_int(limit, 100, 1, 300)
        ecosystem_id = self._context_ecosystem_id()
        db = self._get_db_session()
        try:
            from modules.models import LogEntry

            query = db.query(LogEntry).filter(LogEntry.trace_id == trace_id)
            if ecosystem_id is not None:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
            else:
                query = query.filter(LogEntry.tenant_isolated == False)  # noqa: E712
            rows = query.order_by(LogEntry.timestamp.asc()).limit(limit + 1).all()
            truncated = len(rows) > limit
            rows = rows[:limit]
            operations = Counter(row.operation_name or row.logger or "unknown" for row in rows)
            return {
                "status": "success" if rows else "not_found",
                "trace_id": trace_id,
                "summary": {
                    "entries": len(rows),
                    "errors": sum(1 for row in rows if row.level >= 40),
                    "operations": dict(operations.most_common(10)),
                    "first_seen": _iso(rows[0].timestamp) if rows else None,
                    "last_seen": _iso(rows[-1].timestamp) if rows else None,
                },
                "entries": [
                    {
                        "timestamp": _iso(row.timestamp),
                        "level": _LEVEL_NAMES.get(row.level, str(row.level)),
                        "logger": row.logger,
                        "span_id": row.span_id,
                        "parent_span_id": row.parent_span_id,
                        "operation_name": row.operation_name,
                        "message": _redact(row.message, max_string=420),
                        "duration_ms": row.duration_ms,
                        "status_code": row.status_code,
                    }
                    for row in rows
                ],
                "quality": _quality_envelope(
                    sources=["log_entries.trace_id"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high" if rows else "low",
                    truncated=truncated,
                    scope="ecosystem" if ecosystem_id else "platform",
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_trace_lookup failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_integrity_latest",
        description="Read the latest bounded platform or ecosystem integrity report",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_integrity_latest(self, scope: str = "platform", report_id: Optional[int] = None) -> Dict[str, Any]:
        started = _utcnow()
        if scope not in {"platform", "ecosystem"}:
            return {"status": "error", "error": "scope must be platform or ecosystem"}
        ecosystem_id = self._context_ecosystem_id() if scope == "ecosystem" else None
        db = self._get_db_session()
        try:
            from modules.models import PlatformIntegrityReport

            query = db.query(PlatformIntegrityReport)
            if report_id:
                query = query.filter(PlatformIntegrityReport.id == report_id)
            else:
                query = query.filter(PlatformIntegrityReport.scope == scope)
                if ecosystem_id is not None:
                    query = query.filter(PlatformIntegrityReport.ecosystem_id == ecosystem_id)
                query = query.order_by(PlatformIntegrityReport.created_at.desc())
            report = query.first()
            if not report:
                return {"status": "not_found", "message": "No integrity report found"}

            checks = report.checks or []
            failed = [
                {
                    "check_key": check.get("check_key") or check.get("key"),
                    "status": check.get("status"),
                    "message": _redact(check.get("message"), max_string=300),
                }
                for check in checks
                if isinstance(check, dict) and check.get("status") in {"fail", "error", "warn"}
            ][:25]
            return {
                "status": "success",
                "report": {
                    "id": report.id,
                    "scope": report.scope,
                    "ecosystem_id": report.ecosystem_id,
                    "mode": report.mode,
                    "status": report.status,
                    "summary": _redact(report.summary, max_string=500),
                    "created_at": _iso(report.created_at),
                },
                "attention_checks": failed,
                "quality": _quality_envelope(
                    sources=["platform_integrity_reports"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                    truncated=len(failed) >= 25,
                    scope=scope,
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_integrity_latest failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_integrity_run",
        description="Run bounded integrity checks; light mode by default, deep mode requires explicit allow_deep",
        annotations=ToolAnnotations(readOnly=False, idempotent=False, estimatedDuration=DurationEstimate.SLOW),
        progress=True,
    )
    async def _platform_integrity_run(
        self,
        scope: str = "platform",
        mode: str = "light",
        allow_deep: bool = False,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        started = _utcnow()
        if scope not in {"platform", "ecosystem"}:
            return {"status": "error", "error": "scope must be platform or ecosystem"}
        if mode not in {"light", "deep"}:
            return {"status": "error", "error": "mode must be light or deep"}
        if mode == "deep" and not allow_deep:
            return {"status": "denied", "error": "deep integrity checks require allow_deep=true"}
        if not reason or len(reason.strip()) < 12:
            return {"status": "denied", "error": "reason of at least 12 characters is required"}
        ecosystem_id = self._context_ecosystem_id() if scope == "ecosystem" else None
        db = self._get_db_session()
        try:
            from modules.services.platform_integrity_service import PlatformIntegrityService

            report = PlatformIntegrityService(db).run_and_persist(
                scope=scope,
                mode=mode,
                ecosystem_id=ecosystem_id,
            )
            checks = [check for check in (report.checks or []) if isinstance(check, dict)]
            counts = Counter(check.get("status", "unknown") for check in checks)
            return {
                "status": "success",
                "report_id": report.id,
                "report_status": report.status,
                "summary": {
                    "total": len(checks),
                    "pass": counts.get("pass", 0),
                    "warn": counts.get("warn", 0),
                    "fail": counts.get("fail", 0),
                    "error": counts.get("error", 0),
                },
                "attention_checks": [
                    {
                        "check_key": check.get("check_key") or check.get("key"),
                        "status": check.get("status"),
                        "message": _redact(check.get("message"), max_string=280),
                    }
                    for check in checks
                    if check.get("status") in {"warn", "fail", "error"}
                ][:20],
                "quality": _quality_envelope(
                    sources=["PlatformIntegrityService.run_and_persist"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                    truncated=len(checks) > 20,
                    scope=scope,
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_integrity_run failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_agent_diagnose",
        description="Diagnose an agent's enablement, provider circuit, degradation, and MCP permissions",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_agent_diagnose(self, target_agent_id: int) -> Dict[str, Any]:
        started = _utcnow()
        ecosystem_id = self._context_ecosystem_id()
        db = self._get_db_session()
        try:
            from modules.models import Agent, AgentMCPPermission, DegradationState, MCPServerInstance, ProviderCircuitBreaker

            agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
            if not agent:
                return {"status": "not_found", "error": f"Agent {target_agent_id} not found"}
            if ecosystem_id is not None and agent.ecosystem_id != ecosystem_id and not getattr(agent, "is_platform_agent", False):
                return {"status": "denied", "error": "Agent is outside the current ecosystem context"}

            circuit = None
            if agent.provider:
                circuit = (
                    db.query(ProviderCircuitBreaker)
                    .filter(ProviderCircuitBreaker.provider == agent.provider)
                    .order_by(ProviderCircuitBreaker.updated_at.desc())
                    .first()
                )
            degradation = (
                db.query(DegradationState)
                .filter(DegradationState.scope == "agent", DegradationState.entity_id == agent.id)
                .first()
            )
            permissions = db.query(AgentMCPPermission).filter(AgentMCPPermission.agent_id == agent.id).all()
            platform_debug_instance = (
                db.query(MCPServerInstance)
                .filter(MCPServerInstance.instance_name == "platform-debug-mcp-server")
                .first()
            )

            issues = []
            if not agent.enabled:
                issues.append("agent_disabled")
            if not agent.model or not agent.provider:
                issues.append("model_or_provider_missing")
            if circuit and circuit.state != "closed":
                issues.append("provider_circuit_not_closed")
            if degradation and degradation.status != "healthy":
                issues.append("agent_degraded")

            platform_debug_permission = None
            if platform_debug_instance:
                for permission in permissions:
                    if permission.mcp_instance_id == platform_debug_instance.id:
                        platform_debug_permission = {
                            "enabled": permission.enabled,
                            "allowed_tools": permission.allowed_tools,
                            "denied_tools": permission.denied_tools,
                            "permission_level": permission.permission_level,
                        }
                        break

            return {
                "status": "success",
                "agent": {
                    "id": agent.id,
                    "slug": agent.slug,
                    "name": agent.name,
                    "ecosystem_id": agent.ecosystem_id,
                    "enabled": agent.enabled,
                    "is_platform_agent": bool(getattr(agent, "is_platform_agent", False)),
                },
                "configuration": {
                    "provider": agent.provider,
                    "model_configured": bool(agent.model),
                    "tool_names_configured": len(agent.tools or []),
                },
                "provider_circuit": {
                    "state": circuit.state,
                    "failure_count": circuit.failure_count,
                    "last_error_type": circuit.last_error_type,
                    "last_error_message": _redact(circuit.last_error_message, max_string=240),
                } if circuit else None,
                "degradation": {
                    "status": degradation.status,
                    "reason": _redact(degradation.reason, max_string=240),
                    "updated_at": _iso(degradation.updated_at),
                } if degradation else None,
                "mcp": {
                    "explicit_permission_count": len(permissions),
                    "platform_debug_permission": platform_debug_permission,
                },
                "issues": issues,
                "recommendations": self._agent_recommendations(issues),
                "quality": _quality_envelope(
                    sources=["agents", "provider_circuit_breakers", "degradation_states", "agent_mcp_permissions"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="medium",
                    scope="ecosystem" if ecosystem_id else "platform",
                    ecosystem_id=ecosystem_id,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_agent_diagnose failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_mcp_audit",
        description="Audit MCP server health, tool discovery, context-risk indicators, and external-agent grants",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_mcp_audit(self, include_external_agents: bool = True, limit: int = 100) -> Dict[str, Any]:
        started = _utcnow()
        limit = _clamp_int(limit, 100, 1, 300)
        db = self._get_db_session()
        try:
            from modules.models import ExternalAgentAccess, MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance

            instances = (
                db.query(MCPServerInstance)
                .order_by(MCPServerInstance.enabled.desc(), MCPServerInstance.instance_name.asc())
                .limit(limit)
                .all()
            )
            definition_count = db.query(func.count(MCPServerDefinition.id)).scalar() or 0
            discovered_count = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
            no_tool_instances = []
            for instance in instances:
                tool_count = (
                    db.query(func.count(MCPDiscoveredTool.id))
                    .filter(MCPDiscoveredTool.server_instance_id == instance.id)
                    .scalar()
                    or 0
                )
                if tool_count == 0 and instance.enabled:
                    no_tool_instances.append(instance.instance_name)

            external_grants = []
            if include_external_agents:
                accesses = db.query(ExternalAgentAccess).filter(ExternalAgentAccess.enabled == True).limit(50).all()  # noqa: E712
                for access in accesses:
                    allowed = access.allowed_mcp_servers or []
                    policy = access.tool_policy or {}
                    external_grants.append({
                        "agent_id": access.agent_id,
                        "agent_slug": access.agent.slug if access.agent else None,
                        "allowed_mcp_servers": allowed,
                        "allowed_categories": access.allowed_tool_categories or [],
                        "tool_policy_mode": policy.get("mode", "inherit") if isinstance(policy, dict) else "inherit",
                        "has_wildcard_server_access": "*" in allowed,
                    })

            risks = []
            if any(grant.get("has_wildcard_server_access") for grant in external_grants):
                risks.append("external_agent_wildcard_mcp_access")
            if no_tool_instances:
                risks.append("enabled_mcp_instances_without_discovered_tools")

            return {
                "status": "success",
                "summary": {
                    "definitions": definition_count,
                    "instances_sampled": len(instances),
                    "instances_enabled": sum(1 for instance in instances if instance.enabled),
                    "discovered_tools": discovered_count,
                    "risks": risks,
                },
                "instances": [
                    {
                        "id": instance.id,
                        "name": instance.instance_name,
                        "definition": instance.definition.name if instance.definition else None,
                        "enabled": instance.enabled,
                        "status": instance.status,
                        "ecosystem_id": instance.ecosystem_id,
                        "last_tool_sync": _iso(instance.last_tool_sync),
                        "last_error": _redact(instance.last_error, max_string=240),
                    }
                    for instance in instances
                ],
                "enabled_instances_without_tools": no_tool_instances[:25],
                "external_agent_grants": external_grants,
                "quality": _quality_envelope(
                    sources=["mcp_server_definitions", "mcp_server_instances", "mcp_discovered_tools", "external_agent_access"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="medium",
                    truncated=len(instances) >= limit,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_mcp_audit failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_test_status",
        description="Read recent test suite and execution status without running tests",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_test_status(self, limit: int = 20) -> Dict[str, Any]:
        started = _utcnow()
        limit = _clamp_int(limit, 20, 1, 100)
        db = self._get_db_session()
        try:
            from modules.models.testing import TestExecution, TestSuite

            suites = db.query(TestSuite).order_by(TestSuite.updated_at.desc()).limit(limit).all()
            executions = db.query(TestExecution).order_by(TestExecution.created_at.desc()).limit(limit).all()
            return {
                "status": "success",
                "safe_runtime_suites": sorted(_SAFE_TEST_SUITES.keys()),
                "suites": [
                    {
                        "id": suite.id,
                        "slug": suite.slug,
                        "name": suite.name,
                        "category": suite.category,
                        "test_type": suite.test_type,
                        "active": suite.is_active,
                    }
                    for suite in suites
                ],
                "recent_executions": [
                    {
                        "execution_id": execution.execution_id,
                        "suite_id": execution.test_suite_id,
                        "status": execution.status,
                        "success_count": execution.success_count,
                        "failure_count": execution.failure_count,
                        "total_count": execution.total_count,
                        "created_at": _iso(execution.created_at),
                    }
                    for execution in executions
                ],
                "quality": _quality_envelope(
                    sources=["test_suites", "test_executions"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                    truncated=len(suites) >= limit or len(executions) >= limit,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_test_status failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_test_run",
        description="Run a constrained no-LLM platform smoke test suite; dry-run by default",
        annotations=ToolAnnotations(readOnly=False, idempotent=False, estimatedDuration=DurationEstimate.LONG),
        progress=True,
    )
    async def _platform_test_run(
        self,
        suite: str = "mcp_contract",
        execute: bool = False,
        reason: Optional[str] = None,
        timeout_seconds: int = 180,
    ) -> Dict[str, Any]:
        started = _utcnow()
        timeout_seconds = _clamp_int(timeout_seconds, 180, 30, 600)
        if suite not in _SAFE_TEST_SUITES:
            return {"status": "denied", "error": f"suite must be one of {sorted(_SAFE_TEST_SUITES)}"}
        command = _SAFE_TEST_SUITES[suite]
        if not execute:
            return {
                "status": "planned",
                "suite": suite,
                "command": command,
                "execute_hint": "Call again with execute=true and a reason to run this bounded suite.",
                "quality": _quality_envelope(
                    sources=["platform_debug.safe_test_suite_registry"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high",
                ),
            }
        if not reason or len(reason.strip()) < 12:
            return {"status": "denied", "error": "reason of at least 12 characters is required to execute tests"}
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                cwd="/app",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
            out_text = stdout.decode(errors="replace")
            err_text = stderr.decode(errors="replace")
            return {
                "status": "passed" if proc.returncode == 0 else "failed",
                "suite": suite,
                "exit_code": proc.returncode,
                "duration_ms": int((_utcnow() - started).total_seconds() * 1000),
                "stdout_tail": _redact(out_text[-6000:], max_string=6000),
                "stderr_tail": _redact(err_text[-4000:], max_string=4000),
                "quality": _quality_envelope(
                    sources=["pytest" if command[0] == "python" and "pytest" in command else "smoke_script"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="medium",
                    truncated=len(out_text) > 6000 or len(err_text) > 4000,
                ),
            }
        except asyncio.TimeoutError:
            return {"status": "error", "error": f"Test run timed out after {timeout_seconds}s"}
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_test_run failed: %s", exc)
            return {"status": "error", "error": str(exc)}

    @mcp_tool(
        name="platform_recovery_plan",
        description="Read-only recovery recommendations for degradation and circuit-breaker issues",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _platform_recovery_plan(self, scope: str = "platform", entity_id: Optional[int] = None) -> Dict[str, Any]:
        started = _utcnow()
        if scope not in {"platform", "ecosystem", "agent", "provider"}:
            return {"status": "error", "error": "scope must be platform, ecosystem, agent, or provider"}
        db = self._get_db_session()
        try:
            from modules.models import DegradationState, ProviderCircuitBreaker

            recommendations = []
            states_query = db.query(DegradationState).filter(DegradationState.status.in_(["degraded", "disabled", "maintenance"]))
            if scope != "provider":
                states_query = states_query.filter(DegradationState.scope == scope)
                if entity_id is not None:
                    states_query = states_query.filter(DegradationState.entity_id == entity_id)
            states = states_query.order_by(DegradationState.updated_at.desc()).limit(20).all()
            for state in states:
                recommendations.append({
                    "action": "clear_degradation",
                    "scope": state.scope,
                    "entity_id": state.entity_id,
                    "current_status": state.status,
                    "reason": _redact(state.reason, max_string=260),
                    "requires": ["platform_recovery_execute", "reason", "correlation_id", "confirm=true", "explicit tool allowlist"],
                    "risk": "mutates degradation state and may re-enable activity",
                })

            circuits = []
            if scope in {"platform", "provider"}:
                circuits = (
                    db.query(ProviderCircuitBreaker)
                    .filter(ProviderCircuitBreaker.state.in_(["open", "half_open"]))
                    .order_by(ProviderCircuitBreaker.updated_at.desc())
                    .limit(20)
                    .all()
                )
                for circuit in circuits:
                    recommendations.append({
                        "action": "review_provider_circuit",
                        "provider": circuit.provider,
                        "model": circuit.model,
                        "state": circuit.state,
                        "last_error_type": circuit.last_error_type,
                        "reason": _redact(circuit.last_error_message or circuit.trip_reason, max_string=260),
                        "requires": ["check api_keys.yaml provider configuration", "manual approval before reset"],
                        "risk": "resetting circuits without fixing credentials or quota causes repeated failures",
                    })

            return {
                "status": "success",
                "scope": scope,
                "entity_id": entity_id,
                "recommendations": recommendations,
                "safe_next_steps": ["platform_logs_query", "platform_integrity_latest", "platform_agent_diagnose"],
                "quality": _quality_envelope(
                    sources=["degradation_states", "provider_circuit_breakers"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="medium",
                    truncated=len(states) >= 20 or len(circuits) >= 20,
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_recovery_plan failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="platform_recovery_execute",
        description="Execute narrow, audited recovery actions after explicit confirmation and allowlist grant",
        annotations=ToolAnnotations(readOnly=False, destructive=True, idempotent=False, estimatedDuration=DurationEstimate.MODERATE),
        confirmation_required=True,
    )
    async def _platform_recovery_execute(
        self,
        action: str,
        reason: str,
        correlation_id: str,
        confirm: bool = False,
        scope: str = "platform",
        entity_id: Optional[int] = None,
        re_enable_entity: bool = False,
    ) -> Dict[str, Any]:
        # mcp-audit-exempt: bool_decision
        # The ``confirm: bool`` above is an intentional hard gate on a
        # destructive admin operation (clear_degradation). The audit's
        # default recommendation is to replace it with a reasoning
        # string — but a reasoning string can be hallucinated by an
        # LLM caller while a ``confirm=False`` default cannot. Paired
        # with the >=20-char reason, the >=8-char correlation_id, and
        # the explicit action allowlist, this is the platform's
        # deepest "are you sure" gate; it stays boolean by design.
        started = _utcnow()
        if action != "clear_degradation":
            return {"status": "denied", "error": "Only clear_degradation is supported by this guarded tool"}
        if scope not in {"platform", "ecosystem", "agent"}:
            return {"status": "error", "error": "scope must be platform, ecosystem, or agent"}
        if not confirm:
            return {"status": "denied", "error": "confirm=true is required"}
        if not reason or len(reason.strip()) < 20:
            return {"status": "denied", "error": "reason of at least 20 characters is required"}
        if not correlation_id or len(correlation_id.strip()) < 8:
            return {"status": "denied", "error": "correlation_id is required for audit"}

        db = self._get_db_session()
        try:
            from modules.services.degradation_action_service import DegradationActionService
            from modules.services.degradation_thresholds import DegradationScope

            scope_enum = {
                "platform": DegradationScope.PLATFORM,
                "ecosystem": DegradationScope.ECOSYSTEM,
                "agent": DegradationScope.AGENT,
            }[scope]
            actor_id = self._context_agent_id() or 1
            result = await DegradationActionService(db).manual_recover(
                scope=scope_enum,
                entity_id=entity_id,
                actor_id=actor_id,
            )
            return {
                "status": "success" if result.success else "error",
                "action": action,
                "scope": scope,
                "entity_id": entity_id,
                "correlation_id": correlation_id,
                "re_enable_entity": re_enable_entity,
                "error": result.error,
                "state": {
                    "status": result.state.status,
                    "updated_at": _iso(result.state.updated_at),
                } if result.state else None,
                "quality": _quality_envelope(
                    sources=["DegradationActionService.manual_recover"],
                    elapsed_ms=int((_utcnow() - started).total_seconds() * 1000),
                    confidence="high" if result.success else "medium",
                ),
            }
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("platform_recovery_execute failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @staticmethod
    def _agent_recommendations(issues: List[str]) -> List[str]:
        recommendations = []
        if "agent_disabled" in issues or "agent_degraded" in issues:
            recommendations.append("Run platform_recovery_plan for the agent before attempting recovery.")
        if "provider_circuit_not_closed" in issues:
            recommendations.append("Inspect provider health and configured API keys before resetting circuits.")
        if "model_or_provider_missing" in issues:
            recommendations.append("Review dynamic agent provider/model configuration; do not hardcode model names.")
        if not recommendations:
            recommendations.append("No immediate agent-level blockers detected; inspect recent logs if behavior is still failing.")
        return recommendations
