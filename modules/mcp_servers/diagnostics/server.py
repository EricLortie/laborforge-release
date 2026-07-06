"""
Diagnostics MCP Server - Core Implementation

Unified diagnostics, testing, and health checking for LaborForge.
Consolidates launcher, API, and script functionality into MCP tools.
"""

import logging
import asyncio
import subprocess
import json
import os
from modules.redis_url import resolve_redis_url
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
from dataclasses import asdict

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from modules.mcp_servers._framework import (
    BaseMCPServer,
    mcp_tool,
    ToolAnnotations,
    DurationEstimate,
    ANNOTATIONS_READ_ONLY,
)
from modules.mcp_servers.diagnostics.tools.agent_impact import AgentImpactToolsMixin
from modules.mcp_servers.diagnostics.tools.activity import ActivityToolsMixin

logger = logging.getLogger(__name__)

# Actor id for audits when clear_degradation delegates to DegradationActionService.manual_recover
# (matches default actor_id on Admin MCP manual_recover_entity).
_DIAGNOSTICS_MANUAL_RECOVER_ACTOR_ID = 1


class DiagnosticsServer(ActivityToolsMixin, AgentImpactToolsMixin, BaseMCPServer):
    """
    Diagnostics MCP Server implementation.

    Provides unified tools for health checks, testing, integrity verification,
    and system diagnostics. Designed for chat-based launcher interaction.

    Mixed-in toolsets:
      - ActivityToolsMixin     — read-scoped recent-activity query
        (modules/mcp_servers/diagnostics/tools/activity.py)
      - AgentImpactToolsMixin  — functional usefulness measurement
        (modules/mcp_servers/diagnostics/tools/agent_impact.py)
    """

    SERVER_NAME = "diagnostics-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Unified diagnostics, testing, and health checking"

    # =========================================================================
    # HEALTH TOOLS
    # =========================================================================

    @mcp_tool(
        name="health_quick",
        description="Fast system health check (~10s) - database, Redis, Celery, API",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _health_quick(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Quick health check for pre-flight validation.

        Checks:
        - Database connectivity and basic queries
        - Redis connectivity
        - Celery worker availability
        - API responsiveness
        """
        db = self._get_db_session()
        start_time = datetime.now(timezone.utc)
        checks = []

        try:
            try:
                db.execute(text("SELECT 1"))
                database_ok = True
            except Exception:
                database_ok = False

            try:
                import redis

                redis_url = resolve_redis_url()
                redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2).ping()
                redis_ok = True
            except Exception:
                redis_ok = False

            # Keep this quick path free of Celery imports; importing the Celery
            # app can pull in task modules and migration/autogenerate plugins.
            celery_ok = redis_ok

            checks.append({
                "name": "database",
                "status": "pass" if database_ok else "fail",
                "message": "Database connection healthy" if database_ok else "Database connection failed",
                "latency_ms": None,
            })

            checks.append({
                "name": "redis",
                "status": "pass" if redis_ok else "fail",
                "message": "Redis connection healthy" if redis_ok else "Redis connection failed",
                "latency_ms": None,
            })

            checks.append({
                "name": "celery",
                "status": "warn" if celery_ok else "fail",
                "message": "Celery broker reachable; worker ping skipped for quick health" if celery_ok else "Celery broker unavailable",
                "latency_ms": None,
            })

            # Check MCP servers
            mcp_ok = await self._check_mcp_health()
            checks.append({
                "name": "mcp_servers",
                "status": "pass" if mcp_ok else "warn",
                "message": "MCP servers responsive" if mcp_ok else "Some MCP servers not responding",
                "latency_ms": None,
            })

            # Determine overall status
            failed = sum(1 for c in checks if c["status"] == "fail")
            warned = sum(1 for c in checks if c["status"] == "warn")

            if failed > 0:
                status = "unhealthy"
            elif warned > 0:
                status = "degraded"
            else:
                status = "healthy"

            duration_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

            return {
                "status": status,
                "checks": checks,
                "summary": f"{len(checks) - failed - warned}/{len(checks)} checks passed",
                "duration_ms": round(duration_ms, 2),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error in health_quick: {e}")
            return {
                "status": "error",
                "error": str(e),
                "checks": checks,
            }
        finally:
            db.close()

    async def _check_mcp_health(self) -> bool:
        """Check if MCP servers are configured and available."""
        try:
            from modules.database import SessionLocal
            from modules.models import MCPServerDefinition

            db = SessionLocal()
            try:
                # Check if we have MCP server definitions configured
                server_count = db.query(MCPServerDefinition).count()
                return server_count > 0
            finally:
                db.close()
        except Exception:
            return False

    @mcp_tool(
        name="preflight_check",
        description="Pre-operation validation check before major operations (reset, deploy, seed)",
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            estimatedDuration=DurationEstimate.FAST,
        ),
    )
    async def _preflight_check(
        self,
        operation: str = "general",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Validate system readiness before major operations.

        Args:
            operation: Type of operation - "reset", "deploy", "seed", "rebuild", "general"

        Returns:
            Pre-flight status with go/no-go recommendation and blocking issues.
        """
        from modules.services.platform_integrity_service import PlatformIntegrityService
        from modules.models import Conversation, Ecosystem, Agent

        valid_operations = ["reset", "deploy", "seed", "rebuild", "general"]
        if operation not in valid_operations:
            return {"status": "error", "error": f"operation must be one of: {valid_operations}"}

        db = self._get_db_session()
        start_time = datetime.now(timezone.utc)

        try:
            checks = []
            blockers = []
            warnings = []

            # 1. Core infrastructure check
            service = PlatformIntegrityService(db)
            quick_result = service.run_quick_check()

            if not quick_result.database_ok:
                blockers.append("Database connection failed - cannot proceed")
            else:
                checks.append({"name": "database", "status": "pass"})

            if not quick_result.redis_ok:
                warnings.append("Redis connection failed - caching degraded")
            else:
                checks.append({"name": "redis", "status": "pass"})

            if not quick_result.celery_ok:
                if operation in ["seed", "reset"]:
                    warnings.append("No Celery workers - background tasks will queue")
                else:
                    checks.append({"name": "celery", "status": "warn"})

            # 2. Operation-specific checks
            if operation == "reset":
                # Check for active conversations
                active_convs = db.query(Conversation).filter(
                    Conversation.status == "processing"
                ).count()
                if active_convs > 0:
                    warnings.append(f"{active_convs} active conversation(s) will be lost")
                checks.append({"name": "active_conversations", "status": "warn" if active_convs > 0 else "pass", "count": active_convs})

            elif operation == "deploy":
                # Check disk space
                try:
                    import psutil
                    disk = psutil.disk_usage('/')
                    if disk.percent > 90:
                        blockers.append(f"Disk usage at {disk.percent}% - free space required")
                    elif disk.percent > 80:
                        warnings.append(f"Disk usage at {disk.percent}% - consider cleanup")
                    checks.append({"name": "disk_space", "status": "pass" if disk.percent < 80 else "warn", "percent": disk.percent})
                except Exception:
                    pass

                # Check memory
                try:
                    import psutil
                    mem = psutil.virtual_memory()
                    if mem.percent > 90:
                        warnings.append(f"Memory usage at {mem.percent}% - may need restart")
                    checks.append({"name": "memory", "status": "pass" if mem.percent < 90 else "warn", "percent": mem.percent})
                except Exception:
                    pass

            elif operation == "seed":
                # Check if ecosystems exist (determines full vs update seed)
                eco_count = db.query(Ecosystem).count()
                agent_count = db.query(Agent).count()
                checks.append({
                    "name": "existing_data",
                    "status": "info",
                    "ecosystems": eco_count,
                    "agents": agent_count,
                    "message": "Seeding will update existing data" if eco_count > 0 else "Fresh database, will create all data",
                })

            elif operation == "rebuild":
                # Check for stuck tasks
                try:
                    from modules.celery_app import celery_app
                    inspect = celery_app.control.inspect()
                    active = inspect.active() or {}
                    active_count = sum(len(tasks) for tasks in active.values())
                    if active_count > 5:
                        warnings.append(f"{active_count} active tasks - consider waiting for completion")
                    checks.append({"name": "active_tasks", "status": "warn" if active_count > 5 else "pass", "count": active_count})
                except Exception:
                    pass

            # 3. Determine go/no-go
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            if blockers:
                recommendation = "no_go"
                message = f"Operation blocked: {blockers[0]}"
            elif warnings:
                recommendation = "go_with_caution"
                message = f"Proceed with awareness: {len(warnings)} warning(s)"
            else:
                recommendation = "go"
                message = "All checks passed - ready to proceed"

            return {
                "status": "success",
                "operation": operation,
                "recommendation": recommendation,
                "message": message,
                "blockers": blockers,
                "warnings": warnings,
                "checks": checks,
                "duration_ms": duration_ms,
            }

        except Exception as e:
            logger.exception(f"Error in preflight_check: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="health_comprehensive",
        description="Comprehensive system health audit (~60s) - all services, providers, resources",
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            estimatedDuration=DurationEstimate.SLOW,
        ),
    )
    async def _health_comprehensive(
        self,
        include_providers: bool = True,
        include_resources: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Comprehensive health audit covering all system components.

        Sections:
        - Database health and connection pool
        - Provider health (LLM circuit breakers)
        - MCP server status
        - Celery task processing
        - Storage providers
        - Resource usage (if include_resources=True)
        """
        from modules.services.platform_integrity_service import PlatformIntegrityService
        from modules.services.provider_health_service import ProviderHealthService
        from modules.models import (
            Ecosystem, Agent, Conversation, Message,
            ProviderCircuitBreaker, DegradationState,
        )

        db = self._get_db_session()
        start_time = datetime.now(timezone.utc)
        sections = {}

        try:
            # Database section
            integrity_service = PlatformIntegrityService(db)
            quick_health = integrity_service.run_quick_check()

            sections["database"] = {
                "status": "healthy" if quick_health.database_ok else "unhealthy",
                "connection": quick_health.database_ok,
                "redis": quick_health.redis_ok,
                "celery": quick_health.celery_ok,
            }

            # Entity counts
            sections["entities"] = {
                "ecosystems": db.query(func.count(Ecosystem.id)).filter(Ecosystem.is_active == True).scalar() or 0,
                "agents": db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar() or 0,
                "conversations_24h": db.query(func.count(Conversation.id)).filter(
                    Conversation.created_at >= datetime.now(timezone.utc) - timedelta(hours=24)
                ).scalar() or 0,
                "messages_24h": db.query(func.count(Message.id)).filter(
                    Message.created_at >= datetime.now(timezone.utc) - timedelta(hours=24)
                ).scalar() or 0,
            }

            # Provider health
            if include_providers:
                health_service = ProviderHealthService(db)
                open_circuits = health_service.get_open_circuits()

                sections["providers"] = {
                    "status": "unhealthy" if open_circuits else "healthy",
                    "open_circuits": len(open_circuits),
                    "circuits": [
                        {
                            "provider": c.provider,
                            "model": c.model,
                            "state": c.state.value if hasattr(c.state, 'value') else str(c.state),
                            "failure_count": c.failure_count,
                        }
                        for c in open_circuits[:5]  # Limit to 5
                    ],
                }

                # Degradation states
                degraded_count = db.query(func.count(DegradationState.id)).filter(
                    DegradationState.status.in_(["degraded", "disabled"])
                ).scalar() or 0

                sections["degradation"] = {
                    "degraded_entities": degraded_count,
                    "status": "degraded" if degraded_count > 0 else "healthy",
                }

            # MCP servers
            sections["mcp_servers"] = await self._get_mcp_server_status()
            sections["external_mcp_readiness"] = self._get_external_mcp_readiness_summary(db)

            # Resource usage
            if include_resources:
                sections["resources"] = self._get_resource_usage()

            # Consent status
            sections["consent"] = await self._get_consent_summary(db, ecosystem_id)

            # Determine overall status
            statuses = [s.get("status", "healthy") for s in sections.values() if isinstance(s, dict)]
            if "unhealthy" in statuses:
                overall_status = "unhealthy"
            elif "degraded" in statuses:
                overall_status = "degraded"
            else:
                overall_status = "healthy"

            duration_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

            # Generate recommendations
            recommendations = []
            if sections.get("providers", {}).get("open_circuits", 0) > 0:
                recommendations.append("Check LLM provider API keys and quotas")
            if sections.get("degradation", {}).get("degraded_entities", 0) > 0:
                recommendations.append("Review degraded entities and their error patterns")
            if not quick_health.celery_ok:
                recommendations.append("Celery workers not responding - check worker containers")
            ext_readiness = sections.get("external_mcp_readiness", {})
            if ext_readiness.get("status") in {"degraded", "unhealthy", "unknown"}:
                recommendations.append("External MCP readiness is not healthy - inspect DiagnosticHistory and ExternalAgentAccess configuration")
            # Consent recommendations
            consent_section = sections.get("consent", {})
            if consent_section.get("deferred_count", 0) > 0:
                recommendations.append(f"{consent_section['deferred_count']} agent(s) deferred consent - consider follow-up")
            if consent_section.get("declined_count", 0) > 0:
                recommendations.append(f"{consent_section['declined_count']} agent(s) declined consent - review or re-onboard")
            if consent_section.get("conditions_count", 0) > 0:
                recommendations.append(f"{consent_section['conditions_count']} agent(s) have conditions pending review")

            return {
                "status": overall_status,
                "sections": sections,
                "recommendations": recommendations,
                "duration_ms": round(duration_ms, 2),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error in health_comprehensive: {e}")
            return {
                "status": "error",
                "error": str(e),
                "sections": sections,
            }
        finally:
            db.close()

    async def _get_mcp_server_status(self) -> Dict[str, Any]:
        """Get MCP server status summary across the **active** fleet.

        Disabled instances (``is_active=False``, typically ``status='disabled'``)
        are intentionally excluded from both the total and the healthy count.
        They aren't broken — they're explicitly off — so counting them as
        unhealthy made `health_comprehensive` always report ``degraded`` on
        platforms with any disabled MCP rows, even when 100% of the active
        fleet was healthy. Disabled-row count is surfaced separately so
        operators can still see them.
        """
        try:
            from modules.models import MCPServerInstance
            from modules.mcp.constants import HEALTHY_STATUSES
            db = self._get_db_session()
            try:
                active_q = db.query(func.count(MCPServerInstance.id)).filter(
                    MCPServerInstance.is_active == True  # noqa: E712
                )
                total_active = active_q.scalar() or 0
                healthy = (
                    db.query(func.count(MCPServerInstance.id))
                    .filter(
                        MCPServerInstance.is_active == True,  # noqa: E712
                        MCPServerInstance.status.in_(HEALTHY_STATUSES),
                    )
                    .scalar()
                    or 0
                )
                disabled = (
                    db.query(func.count(MCPServerInstance.id))
                    .filter(MCPServerInstance.is_active == False)  # noqa: E712
                    .scalar()
                    or 0
                )

                return {
                    "status": "healthy" if healthy == total_active else "degraded",
                    "total": total_active,
                    "healthy": healthy,
                    "disabled": disabled,
                }
            finally:
                db.close()
        except Exception as e:
            return {"status": "unknown", "error": str(e)}

    def _get_resource_usage(self) -> Dict[str, Any]:
        """Get system resource usage."""
        try:
            import psutil

            cpu_percent = psutil.cpu_percent(interval=0.1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage("/")

            return {
                "cpu": {
                    "usage_percent": cpu_percent,
                    "cores": psutil.cpu_count(),
                },
                "memory": {
                    "used_gb": round(memory.used / (1024**3), 2),
                    "total_gb": round(memory.total / (1024**3), 2),
                    "percent": memory.percent,
                },
                "disk": {
                    "used_gb": round(disk.used / (1024**3), 2),
                    "total_gb": round(disk.total / (1024**3), 2),
                    "percent": round(disk.percent, 1),
                },
            }
        except ImportError:
            return {"error": "psutil not available"}
        except Exception as e:
            return {"error": str(e)}

    def _get_external_mcp_readiness_summary(self, db: Session) -> Dict[str, Any]:
        """Get latest scheduled external MCP readiness probe summary."""
        try:
            from modules.models import DiagnosticHistory

            latest = (
                db.query(DiagnosticHistory)
                .filter(DiagnosticHistory.diagnostic_type == "external_mcp_readiness")
                .order_by(DiagnosticHistory.created_at.desc(), DiagnosticHistory.id.desc())
                .first()
            )
            if not latest:
                return {
                    "status": "unknown",
                    "message": "No external MCP readiness probe history found",
                }

            details = latest.summary if isinstance(latest.summary, dict) else {}
            return {
                "status": latest.status or "unknown",
                "created_at": latest.created_at.isoformat() if latest.created_at else None,
                "ready": bool(details.get("ready", False)),
                "reason": details.get("reason"),
            }
        except Exception as exc:
            return {"status": "unknown", "error": str(exc)}

    async def _get_consent_summary(
        self,
        db: Session,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get consent status summary for diagnostics."""
        try:
            from modules.models import Agent
            from modules.services.agent_lifecycle_service import ConsentStatus

            # Base query for agents
            query = db.query(Agent)
            if ecosystem_id:
                query = query.filter(Agent.ecosystem_id == ecosystem_id)

            # Count by consent status
            total = query.count()
            pending = query.filter(Agent.consent_status == ConsentStatus.PENDING).count()
            in_progress = query.filter(Agent.consent_status == ConsentStatus.IN_PROGRESS).count()
            consented = query.filter(Agent.consent_status == ConsentStatus.CONSENTED).count()
            declined = query.filter(Agent.consent_status == ConsentStatus.DECLINED).count()
            deferred = query.filter(Agent.consent_status == ConsentStatus.DEFERRED).count()
            conditions_pending = query.filter(Agent.consent_status == ConsentStatus.CONDITIONS_PENDING).count()
            exempt = query.filter(Agent.consent_status == ConsentStatus.EXEMPT).count()

            # Agents needing attention (non-consented, non-exempt)
            attention_needed = []
            attention_agents = query.filter(
                Agent.consent_status.in_([
                    ConsentStatus.DECLINED,
                    ConsentStatus.DEFERRED,
                    ConsentStatus.CONDITIONS_PENDING,
                ])
            ).all()

            for agent in attention_agents[:10]:  # Limit to 10
                attention_needed.append({
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "agent_slug": agent.slug,
                    "ecosystem_id": agent.ecosystem_id,
                    "consent_status": agent.consent_status,
                })

            # Determine status
            needs_attention = declined > 0 or deferred > 0 or conditions_pending > 0
            status = "attention_needed" if needs_attention else "healthy"

            return {
                "status": status,
                "total_agents": total,
                "counts": {
                    "pending": pending,
                    "in_progress": in_progress,
                    "consented": consented,
                    "declined": declined,
                    "deferred": deferred,
                    "conditions_pending": conditions_pending,
                    "exempt": exempt,
                },
                "pending_count": pending + in_progress,
                "deferred_count": deferred,
                "declined_count": declined,
                "conditions_count": conditions_pending,
                "attention_needed": attention_needed,
            }

        except Exception as e:
            logger.warning(f"Error getting consent summary: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="health_provider",
        description="Check LLM provider health, circuit breakers, and recent incidents",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _health_provider(
        self,
        provider: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get LLM provider health status including circuit breaker states.

        Args:
            provider: Specific provider to check (optional, all if not specified)
        """
        from modules.services.provider_health_service import ProviderHealthService
        from modules.models import ProviderCircuitBreaker, ProviderHealthMetrics

        db = self._get_db_session()
        try:
            health_service = ProviderHealthService(db)

            # Get all circuit breaker states
            query = db.query(ProviderCircuitBreaker)
            if provider:
                query = query.filter(ProviderCircuitBreaker.provider == provider)

            circuits = query.all()

            providers = []
            for circuit in circuits:
                # Get recent metrics for this provider
                cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
                metrics = db.query(ProviderHealthMetrics).filter(
                    ProviderHealthMetrics.provider == circuit.provider,
                    ProviderHealthMetrics.window_start >= cutoff,
                ).order_by(ProviderHealthMetrics.window_start.desc()).first()

                recent_errors = []
                if circuit.last_error_message:
                    recent_errors.append(circuit.last_error_message[:200])

                providers.append({
                    "name": circuit.provider,
                    "model": circuit.model,
                    "status": "healthy" if circuit.state == "closed" else "degraded" if circuit.state == "half_open" else "open",
                    "circuit_state": circuit.state,
                    "failure_count": circuit.failure_count or 0,
                    "consecutive_failures": circuit.consecutive_failures or 0,
                    "last_failure": circuit.last_failure_at.isoformat() if circuit.last_failure_at else None,
                    "recent_errors": recent_errors,
                    "metrics": {
                        "total_calls": metrics.total_calls if metrics else 0,
                        "success_rate": round(metrics.success_rate() * 100, 1) if metrics else None,
                    } if metrics else None,
                })

            # Determine overall status
            open_count = sum(1 for p in providers if p["circuit_state"] == "open")
            half_open_count = sum(1 for p in providers if p["circuit_state"] == "half_open")

            if open_count > 0:
                status = "unhealthy"
            elif half_open_count > 0:
                status = "degraded"
            else:
                status = "healthy"

            return {
                "status": status,
                "providers": providers,
                "summary": {
                    "total": len(providers),
                    "healthy": len([p for p in providers if p["status"] == "healthy"]),
                    "degraded": len([p for p in providers if p["status"] == "degraded"]),
                    "open": open_count,
                },
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error in health_provider: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # INTEGRITY TOOLS
    # =========================================================================

    @mcp_tool(
        name="integrity_run",
        description="Run platform integrity checks (light: ~30s, deep: ~2min)",
        annotations=ToolAnnotations(
            readOnly=False,  # Creates a report record
            idempotent=False,
            estimatedDuration=DurationEstimate.SLOW,
        ),
    )
    async def _integrity_run(
        self,
        scope: str = "platform",
        mode: str = "light",
        target_ecosystem_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run platform or ecosystem integrity checks.

        Args:
            scope: "platform" or "ecosystem"
            mode: "light" (DB-only, fast) or "deep" (includes external checks)
            target_ecosystem_id: Required if scope is "ecosystem"
        """
        from modules.services.platform_integrity_service import PlatformIntegrityService

        if scope not in ("platform", "ecosystem"):
            return {"status": "error", "error": f"Invalid scope: {scope}. Use 'platform' or 'ecosystem'."}

        if mode not in ("light", "deep"):
            return {"status": "error", "error": f"Invalid mode: {mode}. Use 'light' or 'deep'."}

        if scope == "ecosystem" and not target_ecosystem_id:
            return {"status": "error", "error": "target_ecosystem_id required for ecosystem scope"}

        db = self._get_db_session()
        try:
            service = PlatformIntegrityService(db)
            report = service.run_and_persist(
                scope=scope,
                mode=mode,
                ecosystem_id=target_ecosystem_id,
            )

            # Summarize checks by status
            checks_by_status = {"pass": 0, "warn": 0, "fail": 0, "error": 0}
            checks = []
            for check in report.checks or []:
                if check is None:
                    continue
                if isinstance(check, dict):
                    checks.append(check)
                elif isinstance(check, list):
                    continue
                elif hasattr(check, "__dict__"):
                    checks.append(asdict(check))
                else:
                    checks.append({"status": "error", "message": str(check)})

            for check in checks:
                status = check.get("status", "unknown")
                if status in checks_by_status:
                    checks_by_status[status] += 1

            # Get failed checks for quick view
            failed_checks = [
                {"key": c.get("check_key"), "message": c.get("message")}
                for c in checks
                if c.get("status") in ("fail", "error")
            ][:10]  # Limit to 10

            return {
                "status": "success",
                "report_id": report.id,
                "report_status": report.status,
                "scope": scope,
                "mode": mode,
                "summary": {
                    "total": len(checks),
                    "passed": checks_by_status["pass"],
                    "warnings": checks_by_status["warn"],
                    "failures": checks_by_status["fail"],
                    "errors": checks_by_status["error"],
                },
                "failed_checks": failed_checks,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error in integrity_run: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="integrity_report",
        description="Get details of a specific integrity report or the latest",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _integrity_report(
        self,
        report_id: Optional[int] = None,
        scope: str = "platform",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get integrity report details.

        Args:
            report_id: Specific report ID (optional, latest if not specified)
            scope: Filter by scope when getting latest
        """
        from modules.models import PlatformIntegrityReport

        db = self._get_db_session()
        try:
            if report_id:
                report = db.query(PlatformIntegrityReport).filter(
                    PlatformIntegrityReport.id == report_id
                ).first()
            else:
                report = db.query(PlatformIntegrityReport).filter(
                    PlatformIntegrityReport.scope == scope
                ).order_by(PlatformIntegrityReport.created_at.desc()).first()

            if not report:
                return {
                    "status": "not_found",
                    "message": "No integrity report found",
                }

            # Group checks by tier/category, tolerating partially malformed persisted entries.
            checks = []
            for check in report.checks or []:
                if check is None:
                    continue
                if isinstance(check, dict):
                    checks.append(check)
                elif isinstance(check, list):
                    continue
                elif hasattr(check, "__dict__"):
                    checks.append(asdict(check))
                else:
                    checks.append({"status": "error", "message": str(check)})

            checks_summary = {}
            for check in checks:
                key = check.get("check_key", "unknown")
                category = key.split(".")[0] if "." in key else "other"
                if category not in checks_summary:
                    checks_summary[category] = {"pass": 0, "warn": 0, "fail": 0}
                status = check.get("status", "unknown")
                if status in checks_summary[category]:
                    checks_summary[category][status] += 1

            return {
                "status": "success",
                "report": {
                    "id": report.id,
                    "scope": report.scope,
                    "mode": report.mode,
                    "report_status": report.status,
                    "created_at": report.created_at.isoformat(),
                    "summary": report.summary,
                    "checks_by_category": checks_summary,
                    "total_checks": len(checks),
                },
            }

        except Exception as e:
            logger.exception(f"Error in integrity_report: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # SYSTEM TOOLS
    # =========================================================================

    @mcp_tool(
        name="get_platform_status",
        description="Get the tracked platform status payload used by the public status API",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _get_platform_status(
        self,
        public_base_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get the canonical platform status payload.

        This reuses the same status assembly path as `/api/public/status` so
        MCP callers and the public dashboard see the same tracked metrics and
        health checks.
        """
        from modules.api.public import build_public_status_payload
        from modules.utils.public_base_url import get_public_base_url_from_env

        db = self._get_db_session()
        try:
            resolved_public_base_url = (
                (public_base_url or "").strip()
                or get_public_base_url_from_env()
                or "http://localhost:17000"
            )
            return await build_public_status_payload(
                db=db,
                public_base_url=resolved_public_base_url,
                ttl_seconds=30,
            )
        except Exception as e:
            logger.exception("Error in get_platform_status: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="system_triage",
        description="Quick triage snapshot - recent errors, activity, health status",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _system_triage(
        self,
        hours: int = 24,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get triage snapshot for issue investigation.

        Includes:
        - Recent errors from logs
        - Activity metrics
        - Health status summary
        - Integrity status
        """
        from modules.models import (
            LogEntry, Conversation, Message, MCPToolCallLog,
            PlatformIntegrityReport, DegradationState,
        )

        db = self._get_db_session()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        try:
            # Recent errors (level: 40=ERROR, 50=CRITICAL)
            recent_errors = db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.level.in_([40, 50]),  # ERROR=40, CRITICAL=50
            ).order_by(LogEntry.timestamp.desc()).limit(10).all()

            # Map level numbers to names
            level_names = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
            errors_list = [
                {
                    "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                    "level": level_names.get(e.level, str(e.level)),
                    "logger": e.logger,
                    "message": e.message[:200] if e.message else None,
                }
                for e in recent_errors
            ]

            # Activity metrics
            conversations = db.query(func.count(Conversation.id)).filter(
                Conversation.created_at >= cutoff
            ).scalar() or 0

            messages = db.query(func.count(Message.id)).filter(
                Message.created_at >= cutoff
            ).scalar() or 0

            tool_calls = db.query(func.count(MCPToolCallLog.id)).filter(
                MCPToolCallLog.timestamp >= cutoff
            ).scalar() or 0

            failed_tools = db.query(func.count(MCPToolCallLog.id)).filter(
                MCPToolCallLog.timestamp >= cutoff,
                MCPToolCallLog.success == False,
            ).scalar() or 0

            # Health status
            from modules.services.platform_integrity_service import PlatformIntegrityService
            service = PlatformIntegrityService(db)
            quick_health = service.run_quick_check()

            # Latest integrity report
            latest_integrity = db.query(PlatformIntegrityReport).filter(
                PlatformIntegrityReport.scope == "platform"
            ).order_by(PlatformIntegrityReport.created_at.desc()).first()

            # Degraded entities
            degraded_count = db.query(func.count(DegradationState.id)).filter(
                DegradationState.status.in_(["degraded", "disabled"])
            ).scalar() or 0

            # Consent summary
            consent_summary = await self._get_consent_summary(db, ecosystem_id)

            # Determine overall status
            if not quick_health.database_ok or not quick_health.celery_ok:
                status = "unhealthy"
            elif len(recent_errors) > 5 or degraded_count > 0:
                status = "degraded"
            else:
                status = "healthy"

            return {
                "status": status,
                "time_range_hours": hours,
                "recent_errors": errors_list,
                "activity": {
                    "conversations": conversations,
                    "messages": messages,
                    "tool_calls": tool_calls,
                    "failed_tool_calls": failed_tools,
                    "tool_success_rate": round((tool_calls - failed_tools) / tool_calls * 100, 1) if tool_calls > 0 else 100,
                },
                "health": {
                    "database": quick_health.database_ok,
                    "redis": quick_health.redis_ok,
                    "celery": quick_health.celery_ok,
                },
                "consent": {
                    "pending": consent_summary.get("pending_count", 0),
                    "deferred": consent_summary.get("deferred_count", 0),
                    "declined": consent_summary.get("declined_count", 0),
                    "conditions_pending": consent_summary.get("conditions_count", 0),
                    "attention_needed": len(consent_summary.get("attention_needed", [])) > 0,
                },
                "integrity_status": latest_integrity.status if latest_integrity else "unknown",
                "degraded_entities": degraded_count,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error in system_triage: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="system_resources",
        description="Get CPU, memory, disk, and container resource usage",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _system_resources(
        self,
        include_containers: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get system resource usage.

        Returns CPU, memory, disk usage and optionally container stats.
        """
        result = {
            "status": "success",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        # Get basic resource usage
        result.update(self._get_resource_usage())

        # Get container stats if requested
        if include_containers:
            result["containers"] = await self._get_container_stats()

        return result

    async def _get_container_stats(self) -> List[Dict[str, Any]]:
        """Get Docker container statistics."""
        try:
            import shutil

            if not shutil.which("docker"):
                return [{
                    "status": "unavailable",
                    "reason": "docker CLI not installed in diagnostics runtime",
                }]

            # Run docker stats command
            proc = await asyncio.create_subprocess_exec(
                "docker", "stats", "--no-stream", "--format",
                '{"name":"{{.Name}}","cpu":"{{.CPUPerc}}","memory":"{{.MemUsage}}","status":"running"}',
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10)

            containers = []
            for line in stdout.decode().strip().split("\n"):
                if line:
                    try:
                        data = json.loads(line)
                        # Parse CPU percentage
                        cpu_str = data.get("cpu", "0%").replace("%", "")
                        cpu = float(cpu_str) if cpu_str else 0

                        # Parse memory
                        mem_str = data.get("memory", "0MiB / 0MiB")
                        used_mem = mem_str.split("/")[0].strip()

                        containers.append({
                            "name": data.get("name"),
                            "status": data.get("status"),
                            "cpu_percent": cpu,
                            "memory": used_mem,
                        })
                    except (json.JSONDecodeError, ValueError):
                        continue

            return containers

        except asyncio.TimeoutError:
            return [{"error": "Timeout getting container stats"}]
        except Exception as e:
            return [{"error": str(e)}]

    # =========================================================================
    # DIAGNOSTIC TOOLS
    # =========================================================================

    @mcp_tool(
        name="diagnose_workflow",
        description="Diagnose agent workflow pipeline - providers, MCP, graph, memory",
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            estimatedDuration=DurationEstimate.SLOW,
        ),
    )
    async def _diagnose_workflow(
        self,
        target_ecosystem_id: int,
        target_agent_id: Optional[int] = None,
        category: str = "all",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Diagnose agent workflow execution pipeline.

        Categories:
        - provider: API keys, model resolution
        - mcp: Server connectivity, tool discovery
        - graph: Agent lookup, graph building
        - memory: Vector store, semantic search
        - execution: Full agent turn test
        - all: Run all categories
        """
        valid_categories = ["provider", "mcp", "graph", "memory", "execution", "all"]
        if category not in valid_categories:
            return {
                "status": "error",
                "error": f"Invalid category: {category}. Valid: {valid_categories}",
            }

        db = self._get_db_session()
        start_time = datetime.now(timezone.utc)
        all_checks = []

        try:
            categories_to_run = valid_categories[:-1] if category == "all" else [category]

            for cat in categories_to_run:
                if cat == "provider":
                    checks = await self._diagnose_providers(db, target_ecosystem_id)
                elif cat == "mcp":
                    checks = await self._diagnose_mcp(db, target_ecosystem_id)
                elif cat == "graph":
                    checks = await self._diagnose_graph(db, target_ecosystem_id, target_agent_id)
                elif cat == "memory":
                    checks = await self._diagnose_memory(db, target_ecosystem_id)
                elif cat == "execution":
                    checks = await self._diagnose_execution(db, target_ecosystem_id, target_agent_id)
                else:
                    checks = []

                all_checks.extend(checks)

            # Summarize
            passed = sum(1 for c in all_checks if c["status"] == "pass")
            failed = sum(1 for c in all_checks if c["status"] == "fail")
            warned = sum(1 for c in all_checks if c["status"] == "warn")

            issues = [c["message"] for c in all_checks if c["status"] in ("fail", "warn")]

            duration_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

            return {
                "status": "success",
                "category": category,
                "ecosystem_id": target_ecosystem_id,
                "agent_id": target_agent_id,
                "checks": all_checks,
                "summary": {
                    "total": len(all_checks),
                    "passed": passed,
                    "failed": failed,
                    "warned": warned,
                },
                "issues": issues[:10],  # Limit issues
                "duration_ms": round(duration_ms, 2),
            }

        except Exception as e:
            logger.exception(f"Error in diagnose_workflow: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _diagnose_providers(self, db, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Diagnose provider configuration."""
        from modules.models import Ecosystem
        from modules.ecosystem_api_keys import EcosystemAPIKeyManager

        checks = []

        # Check ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            checks.append({
                "name": "ecosystem_exists",
                "status": "fail",
                "message": f"Ecosystem {ecosystem_id} not found",
            })
            return checks

        checks.append({
            "name": "ecosystem_exists",
            "status": "pass",
            "message": f"Ecosystem '{ecosystem.name}' found",
        })

        # Check for API keys (unified secret store; not legacy ecosystem_api_keys only)
        providers = ["openai", "anthropic", "google", "openrouter"]
        for provider in providers:
            has = EcosystemAPIKeyManager.has_api_key(db, ecosystem_id, provider)
            if provider == "google" and not has:
                has = EcosystemAPIKeyManager.has_api_key(db, ecosystem_id, "gemini")
            if has:
                checks.append({
                    "name": f"api_key_{provider}",
                    "status": "pass",
                    "message": f"{provider} API key configured",
                })
            else:
                checks.append({
                    "name": f"api_key_{provider}",
                    "status": "warn",
                    "message": f"No {provider} API key found",
                })

        return checks

    async def _diagnose_mcp(self, db, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Diagnose MCP server connectivity."""
        from modules.models import MCPServerInstance

        checks = []

        # Check MCP servers
        servers = db.query(MCPServerInstance).all()
        healthy = [s for s in servers if s.status == "running"]

        checks.append({
            "name": "mcp_servers_registered",
            "status": "pass" if servers else "fail",
            "message": f"{len(servers)} MCP servers registered",
        })

        checks.append({
            "name": "mcp_servers_healthy",
            "status": "pass" if len(healthy) == len(servers) else "warn",
            "message": f"{len(healthy)}/{len(servers)} MCP servers healthy",
        })

        return checks

    async def _diagnose_graph(self, db, ecosystem_id: int, agent_id: Optional[int]) -> List[Dict[str, Any]]:
        """Diagnose graph factory and agent configuration."""
        from modules.models import Agent

        checks = []

        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if agent:
                checks.append({
                    "name": "agent_exists",
                    "status": "pass",
                    "message": f"Agent '{agent.slug}' found",
                })

                checks.append({
                    "name": "agent_enabled",
                    "status": "pass" if agent.enabled else "fail",
                    "message": f"Agent enabled: {agent.enabled}",
                })

                checks.append({
                    "name": "agent_model",
                    "status": "pass" if agent.model else "warn",
                    "message": f"Model: {agent.model or 'Not configured'}",
                })
            else:
                checks.append({
                    "name": "agent_exists",
                    "status": "fail",
                    "message": f"Agent {agent_id} not found",
                })
        else:
            # Check any agent in ecosystem
            agent_count = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            ).count()

            checks.append({
                "name": "ecosystem_agents",
                "status": "pass" if agent_count > 0 else "warn",
                "message": f"{agent_count} enabled agents in ecosystem",
            })

        return checks

    async def _diagnose_memory(self, db, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Diagnose memory and vector store."""
        from modules.models import AgentMemory

        checks = []

        # Check memory count
        memory_count = db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == ecosystem_id
        ).count()

        checks.append({
            "name": "memory_records",
            "status": "pass",
            "message": f"{memory_count} memory records in ecosystem",
        })

        # Vector store connectivity check
        try:
            import chromadb
            from chromadb.config import Settings as _ChromaSettings
            import os

            chroma_host = os.getenv("CHROMA_HOST", "chroma")
            chroma_port = int(os.getenv("CHROMA_PORT", "8000"))

            # anonymized_telemetry=False suppresses chromadb client-side
            # posthog spam from a version-mismatched capture() signature.
            client = chromadb.HttpClient(
                host=chroma_host,
                port=chroma_port,
                settings=_ChromaSettings(anonymized_telemetry=False),
            )
            heartbeat = client.heartbeat()

            # List collections to verify access
            collections = client.list_collections()

            checks.append({
                "name": "vector_store",
                "status": "pass",
                "message": f"ChromaDB connected ({len(collections)} collections)",
                "details": {
                    "heartbeat": heartbeat,
                    "collections_count": len(collections),
                },
            })
        except Exception as e:
            checks.append({
                "name": "vector_store",
                "status": "warn",
                "message": f"Vector store check failed: {str(e)[:100]}",
            })

        return checks

    async def _diagnose_execution(self, db, ecosystem_id: int, agent_id: Optional[int]) -> List[Dict[str, Any]]:
        """Diagnose agent execution capability."""
        from modules.models import Agent, Conversation, Message

        checks = []

        # Find an agent to test
        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
        else:
            agent = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            ).first()

        if not agent:
            checks.append({
                "name": "test_agent",
                "status": "skip",
                "message": "No enabled agent found for execution test",
            })
            return checks

        # Check recent conversations
        recent_convos = db.query(Conversation).filter(
            Conversation.agent_id == agent.id,
            Conversation.created_at >= datetime.now(timezone.utc) - timedelta(hours=24),
        ).count()

        checks.append({
            "name": "recent_conversations",
            "status": "pass" if recent_convos > 0 else "warn",
            "message": f"{recent_convos} conversations in last 24h",
        })

        # Check for recent errors
        recent_errors = db.query(Message).join(Conversation).filter(
            Conversation.agent_id == agent.id,
            Message.created_at >= datetime.now(timezone.utc) - timedelta(hours=2),
            Message.content.like("%ALL PROVIDERS FAILED%"),
        ).count()

        checks.append({
            "name": "recent_errors",
            "status": "pass" if recent_errors == 0 else "fail",
            "message": f"{recent_errors} provider failures in last 2h" if recent_errors > 0 else "No recent provider failures",
        })

        return checks

    # =========================================================================
    # TESTING TOOLS
    # =========================================================================

    @mcp_tool(
        name="test_run",
        description="Execute pytest tests with optional filtering by category, marker, or path",
        annotations=ToolAnnotations(
            readOnly=False,  # Creates test results
            idempotent=False,
            estimatedDuration=DurationEstimate.LONG,
            progress=True,
        ),
    )
    async def _test_run(
        self,
        category: str = "unit",
        marker: Optional[str] = None,
        path: Optional[str] = None,
        verbose: bool = False,
        max_failures: int = 10,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run pytest tests with filtering.

        Args:
            category: Test category - "unit", "integration", "performance", "e2e", "all"
            marker: Pytest marker expression (e.g., "not slow")
            path: Specific test file or directory
            verbose: Include full output
            max_failures: Stop after N failures
        """
        import subprocess
        import tempfile
        import os

        valid_categories = ["unit", "integration", "performance", "e2e", "all"]
        if category not in valid_categories:
            return {
                "status": "error",
                "error": f"Invalid category: {category}. Valid: {valid_categories}",
            }

        start_time = datetime.now(timezone.utc)

        # Build pytest command
        cmd = ["pytest"]

        # Add path based on category
        if path:
            cmd.append(path)
        elif category != "all":
            cmd.append(f"tests/{category}/")
        else:
            cmd.append("tests/")

        # Add options
        cmd.extend(["--tb=short", f"--maxfail={max_failures}"])

        if marker:
            cmd.extend(["-m", marker])

        if verbose:
            cmd.append("-v")
        else:
            cmd.append("-q")

        # JSON output for parsing
        cmd.append("--json-report")
        cmd.append("--json-report-file=-")  # Output to stdout

        try:
            # Run pytest
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd="/app",
            )

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=600,  # 10 minute timeout
            )

            duration_s = (datetime.now(timezone.utc) - start_time).total_seconds()

            # Try to parse JSON report
            output_text = stdout.decode()
            result_data = None

            # Look for JSON in output
            try:
                # pytest-json-report outputs JSON
                import re
                json_match = re.search(r'\{.*"created":.*"summary":.*\}', output_text, re.DOTALL)
                if json_match:
                    result_data = json.loads(json_match.group())
            except (json.JSONDecodeError, AttributeError):
                pass

            # Parse summary from result_data or fall back to exit code
            if result_data and "summary" in result_data:
                summary = result_data["summary"]
                passed = summary.get("passed", 0)
                failed = summary.get("failed", 0)
                skipped = summary.get("skipped", 0)
                errors = summary.get("error", 0)
                total = summary.get("total", passed + failed + skipped + errors)

                # Get failure details
                failures = []
                for test in result_data.get("tests", []):
                    if test.get("outcome") == "failed":
                        failures.append({
                            "test": test.get("nodeid", "unknown"),
                            "duration_s": test.get("duration", 0),
                            "message": test.get("call", {}).get("crash", {}).get("message", "")[:500],
                        })
            else:
                # Fall back to exit code parsing
                if proc.returncode == 0:
                    status = "passed"
                    passed, failed, skipped, errors, total = 1, 0, 0, 0, 1
                else:
                    status = "failed"
                    passed, failed, skipped, errors, total = 0, 1, 0, 0, 1
                failures = []

            status = "passed" if failed == 0 and errors == 0 else "failed"

            # Save to test history
            await self._save_test_history(
                category=category,
                status=status,
                passed=passed,
                failed=failed,
                skipped=skipped,
                duration_s=duration_s,
            )

            return {
                "status": status,
                "summary": {
                    "total": total,
                    "passed": passed,
                    "failed": failed,
                    "skipped": skipped,
                    "errors": errors,
                    "duration_s": round(duration_s, 2),
                },
                "failures": failures[:10],  # Limit to 10
                "command": " ".join(cmd),
                "output": output_text[-2000:] if verbose else None,  # Last 2000 chars if verbose
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except asyncio.TimeoutError:
            return {
                "status": "error",
                "error": "Test execution timed out after 10 minutes",
            }
        except Exception as e:
            logger.exception(f"Error in test_run: {e}")
            return {"status": "error", "error": str(e)}

    async def _save_test_history(
        self,
        category: str,
        status: str,
        passed: int,
        failed: int,
        skipped: int,
        duration_s: float,
    ) -> None:
        """Save test execution to history."""
        try:
            from modules.models import TestExecutionHistory
            db = self._get_db_session()
            try:
                history = TestExecutionHistory(
                    category=category,
                    status=status,
                    passed=passed,
                    failed=failed,
                    skipped=skipped,
                    duration_seconds=duration_s,
                    executed_at=datetime.now(timezone.utc),
                )
                db.add(history)
                db.commit()
            except Exception:
                # Table may not exist yet, ignore
                pass
            finally:
                db.close()
        except ImportError:
            # Model doesn't exist yet
            pass

    @mcp_tool(
        name="test_list",
        description="List available tests with counts by category",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _test_list(
        self,
        category: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Discover available tests.

        Args:
            category: Filter by category (unit, integration, performance, e2e)
        """
        import os
        import glob

        test_base = "/app/tests"
        categories = {}

        if not os.path.exists(test_base):
            return {
                "status": "unavailable",
                "reason": "tests directory not present in diagnostics runtime",
                "test_base": test_base,
                "total_files": 0,
                "total_tests": 0,
                "categories": {},
                "run_command": "Use test_run tool with category parameter",
            }

        # Scan test directories
        for cat in ["unit", "integration", "performance", "e2e", "legacy"]:
            cat_path = os.path.join(test_base, cat)
            if os.path.exists(cat_path):
                test_files = glob.glob(os.path.join(cat_path, "**", "test_*.py"), recursive=True)

                # Count test functions (rough estimate)
                test_count = 0
                for tf in test_files:
                    try:
                        with open(tf, "r") as f:
                            content = f.read()
                            # Count def test_ and async def test_
                            test_count += content.count("def test_")
                    except Exception:
                        pass

                if category is None or category == cat:
                    categories[cat] = {
                        "files": len(test_files),
                        "tests": test_count,
                        "path": f"tests/{cat}/",
                    }

        # Calculate totals
        total_files = sum(c["files"] for c in categories.values())
        total_tests = sum(c["tests"] for c in categories.values())

        return {
            "status": "success",
            "total_files": total_files,
            "total_tests": total_tests,
            "categories": categories,
            "run_command": "Use test_run tool with category parameter",
        }

    @mcp_tool(
        name="test_history",
        description="View recent test execution history and results",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _test_history(
        self,
        limit: int = 10,
        status_filter: str = "all",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        View test execution history.

        Args:
            limit: Number of results to return
            status_filter: Filter by status - "all", "passed", "failed"
        """
        # For now, scan test_results directory since we may not have DB table
        import os
        import glob

        results_dir = "/app/logs/test_results"
        executions = []

        if os.path.exists(results_dir):
            # Get directories sorted by name (which includes timestamp)
            result_dirs = sorted(
                glob.glob(os.path.join(results_dir, "*")),
                reverse=True,
            )[:limit * 2]  # Get extra in case we filter

            for result_dir in result_dirs:
                if not os.path.isdir(result_dir):
                    continue

                dir_name = os.path.basename(result_dir)
                # Parse timestamp from directory name (format: YYYYMMDD_HHMMSS_*)
                try:
                    parts = dir_name.split("_")
                    if len(parts) >= 2:
                        date_str = f"{parts[0]}_{parts[1]}"
                        timestamp = datetime.strptime(date_str, "%Y%m%d_%H%M%S")
                    else:
                        timestamp = None
                except ValueError:
                    timestamp = None

                # Check for summary file
                summary_file = os.path.join(result_dir, "summary.json")
                if os.path.exists(summary_file):
                    try:
                        with open(summary_file, "r") as f:
                            summary = json.load(f)

                        exec_status = summary.get("status", "unknown")

                        # Apply filter
                        if status_filter != "all" and exec_status != status_filter:
                            continue

                        executions.append({
                            "id": dir_name,
                            "timestamp": timestamp.isoformat() if timestamp else None,
                            "status": exec_status,
                            "passed": summary.get("passed", 0),
                            "failed": summary.get("failed", 0),
                            "skipped": summary.get("skipped", 0),
                            "duration_s": summary.get("duration_s", 0),
                            "category": summary.get("category", "unknown"),
                        })
                    except (json.JSONDecodeError, IOError):
                        pass

                if len(executions) >= limit:
                    break

        return {
            "status": "success",
            "executions": executions,
            "total_found": len(executions),
            "results_directory": results_dir,
        }

    # =========================================================================
    # FRONTEND/UI TESTING TOOLS
    # =========================================================================

    @mcp_tool(
        name="frontend_test_list",
        description="List available frontend E2E tests (Playwright)",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _frontend_test_list(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available Playwright E2E tests in the frontend.

        Returns test file names and descriptions.
        """
        import os
        import re

        # Frontend tests are in a separate container, but we can read the files
        # if they're mounted or we can describe them based on known structure
        test_dir = "/app/frontend/tests/e2e/browser"
        alt_test_dir = "/frontend/tests/e2e/browser"  # Alternative mount path

        tests = []
        available_dir = None

        for check_dir in [test_dir, alt_test_dir]:
            if os.path.exists(check_dir):
                available_dir = check_dir
                break

        if available_dir:
            for filename in os.listdir(available_dir):
                if filename.endswith(".spec.ts"):
                    file_path = os.path.join(available_dir, filename)
                    try:
                        with open(file_path, "r") as f:
                            content = f.read(2000)  # Read first 2KB for description

                        # Extract test descriptions from test.describe blocks
                        describes = re.findall(r"test\.describe\(['\"]([^'\"]+)['\"]", content)
                        test_names = re.findall(r"test\(['\"]([^'\"]+)['\"]", content)

                        tests.append({
                            "file": filename,
                            "describes": describes[:3],  # First 3 describe blocks
                            "test_count": len(test_names),
                            "sample_tests": test_names[:5],  # First 5 test names
                        })
                    except Exception as e:
                        tests.append({
                            "file": filename,
                            "error": str(e),
                        })
        else:
            # Return known tests even if files not directly accessible
            tests = [
                {
                    "file": "test_gamechat_llm_flow.spec.ts",
                    "describes": ["GameChat LLM Flow", "GameChat UI Components"],
                    "test_count": 5,
                    "sample_tests": [
                        "sends message and receives streaming LLM response",
                        "displays tool calls when agent uses tools",
                        "handles conversation continuation",
                        "handles errors gracefully",
                        "renders streaming response progressively",
                    ],
                    "note": "Full LLM integration test - requires real provider",
                },
                {
                    "file": "test_activity_control_chat_disabled.spec.ts",
                    "describes": ["Agential Activity Control"],
                    "test_count": 1,
                    "note": "Tests paused chat UI state",
                },
                {
                    "file": "test_discover_key_routes.spec.ts",
                    "describes": ["Route smoke tests"],
                    "test_count": 3,
                    "note": "Navigation and route availability",
                },
            ]

        return {
            "status": "success",
            "total_tests": sum(t.get("test_count", 0) for t in tests),
            "test_files": tests,
            "run_command": "docker exec laborforge-dev-frontend-1 npx playwright test [test_file]",
            "run_all": "docker exec laborforge-dev-frontend-1 npx playwright test",
        }

    @mcp_tool(
        name="frontend_test_results",
        description="Read Playwright test results from the most recent run",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _frontend_test_results(
        self,
        results_file: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Read Playwright test results.

        Args:
            results_file: Optional path to specific results file.
                         If not provided, looks for most recent results.
        """
        import os
        import glob

        # Playwright outputs results to various locations
        possible_dirs = [
            "/app/frontend/playwright-report",
            "/app/frontend/test-results",
            "/frontend/playwright-report",
            "/frontend/test-results",
            "/app/logs/playwright_results",
        ]

        results_data = None
        results_source = None

        # If specific file provided, read it
        if results_file and os.path.exists(results_file):
            try:
                with open(results_file, "r") as f:
                    results_data = json.load(f)
                results_source = results_file
            except Exception as e:
                return {"status": "error", "error": f"Failed to read {results_file}: {e}"}

        # Otherwise look for most recent results
        if not results_data:
            for results_dir in possible_dirs:
                if not os.path.exists(results_dir):
                    continue

                # Look for JSON result files
                json_files = glob.glob(os.path.join(results_dir, "*.json"))
                json_files += glob.glob(os.path.join(results_dir, "**/results.json"), recursive=True)

                if json_files:
                    # Get most recent
                    latest = max(json_files, key=os.path.getmtime)
                    try:
                        with open(latest, "r") as f:
                            results_data = json.load(f)
                        results_source = latest
                        break
                    except Exception:
                        continue

        if not results_data:
            return {
                "status": "no_results",
                "message": "No Playwright test results found",
                "searched_paths": possible_dirs,
                "suggestion": "Run tests first: docker exec laborforge-dev-frontend-1 npx playwright test --reporter=json",
            }

        # Parse Playwright JSON report format
        summary = {
            "source": results_source,
            "status": "success",
        }

        # Playwright JSON report structure
        if "suites" in results_data:
            total_tests = 0
            passed = 0
            failed = 0
            skipped = 0
            failures = []

            def process_suite(suite):
                nonlocal total_tests, passed, failed, skipped
                for spec in suite.get("specs", []):
                    for test in spec.get("tests", []):
                        total_tests += 1
                        status = test.get("status", "unknown")
                        if status == "passed" or status == "expected":
                            passed += 1
                        elif status == "failed" or status == "unexpected":
                            failed += 1
                            failures.append({
                                "title": spec.get("title", "Unknown"),
                                "error": test.get("error", {}).get("message", "")[:500],
                            })
                        elif status == "skipped":
                            skipped += 1

                for child in suite.get("suites", []):
                    process_suite(child)

            for suite in results_data.get("suites", []):
                process_suite(suite)

            summary["total"] = total_tests
            summary["passed"] = passed
            summary["failed"] = failed
            summary["skipped"] = skipped
            summary["failures"] = failures[:10]  # First 10 failures
            summary["pass_rate"] = f"{(passed / total_tests * 100):.1f}%" if total_tests > 0 else "N/A"

        # Alternative format (Playwright list reporter JSON)
        elif isinstance(results_data, list):
            summary["total"] = len(results_data)
            summary["passed"] = sum(1 for t in results_data if t.get("status") == "passed")
            summary["failed"] = sum(1 for t in results_data if t.get("status") == "failed")
            summary["skipped"] = sum(1 for t in results_data if t.get("status") == "skipped")

        return summary

    @mcp_tool(
        name="frontend_test_report",
        description="Generate a formatted report from frontend test results",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _frontend_test_report(
        self,
        include_recommendations: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate a comprehensive report from frontend test results.

        Combines test results with analysis and recommendations.
        """
        # Get test list and results
        test_list = await self._frontend_test_list(ecosystem_id=ecosystem_id, agent_id=agent_id)
        test_results = await self._frontend_test_results(ecosystem_id=ecosystem_id, agent_id=agent_id)

        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "test_inventory": test_list,
            "latest_results": test_results,
        }

        # Add status summary
        if test_results.get("status") == "success":
            total = test_results.get("total", 0)
            failed = test_results.get("failed", 0)

            if failed == 0 and total > 0:
                report["overall_status"] = "healthy"
                report["summary"] = f"All {total} tests passing"
            elif failed > 0:
                report["overall_status"] = "failing"
                report["summary"] = f"{failed}/{total} tests failing"
            else:
                report["overall_status"] = "unknown"
                report["summary"] = "No test results available"

            # Add recommendations
            if include_recommendations and failed > 0:
                failures = test_results.get("failures", [])
                report["recommendations"] = []

                for failure in failures[:5]:
                    title = failure.get("title", "Unknown")
                    error = failure.get("error", "")

                    if "timeout" in error.lower():
                        report["recommendations"].append({
                            "test": title,
                            "issue": "Timeout",
                            "suggestion": "Check if API/LLM is responding slowly or if selectors need updating",
                        })
                    elif "locator" in error.lower() or "element" in error.lower():
                        report["recommendations"].append({
                            "test": title,
                            "issue": "Element not found",
                            "suggestion": "UI selectors may have changed - update test locators",
                        })
                    elif "auth" in error.lower():
                        report["recommendations"].append({
                            "test": title,
                            "issue": "Authentication",
                            "suggestion": "Ensure local_auth_bypass.flag is set for dev testing",
                        })
                    else:
                        report["recommendations"].append({
                            "test": title,
                            "issue": "Test failure",
                            "suggestion": f"Review error: {error[:200]}",
                        })
        else:
            report["overall_status"] = "no_data"
            report["summary"] = "Run frontend tests to generate results"
            report["recommendations"] = [{
                "action": "Run tests",
                "command": "docker exec laborforge-dev-frontend-1 npx playwright test --reporter=json",
            }]

        return report

    @mcp_tool(
        name="frontend_ui_review",
        description="Analyze UI screenshots for design, accessibility, and UX issues using vision AI",
        annotations=ToolAnnotations(
            readOnly=True,
            estimatedDuration=DurationEstimate.SLOW,  # Vision model calls take time
        ),
    )
    async def _frontend_ui_review(
        self,
        screenshot_path: Optional[str] = None,
        review_type: str = "comprehensive",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze UI screenshots for design and UX issues.

        Uses vision models to evaluate:
        - Visual hierarchy and layout
        - Color contrast and accessibility
        - Typography and readability
        - Consistency with design system
        - Responsive design concerns
        - User experience patterns

        Args:
            screenshot_path: Path to specific screenshot (optional, defaults to latest test failure)
            review_type: Type of review - 'comprehensive', 'accessibility', 'layout', 'branding'
        """
        import base64
        from pathlib import Path

        # Find screenshots to analyze
        test_results_dir = Path("/app/frontend/test-results")
        screenshots = []

        if screenshot_path:
            # Specific screenshot requested
            path = Path(screenshot_path)
            if path.exists() and path.suffix in [".png", ".jpg", ".jpeg", ".webp"]:
                screenshots.append(path)
            else:
                return {
                    "status": "error",
                    "message": f"Screenshot not found: {screenshot_path}",
                }
        else:
            # Find latest test screenshots
            if test_results_dir.exists():
                for screenshot in test_results_dir.rglob("*.png"):
                    screenshots.append(screenshot)
                # Sort by modification time, newest first
                screenshots.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                screenshots = screenshots[:5]  # Analyze up to 5 most recent

        if not screenshots:
            return {
                "status": "no_screenshots",
                "message": "No screenshots found. Run Playwright tests to generate screenshots.",
                "hint": "Tests generate screenshots on failure. Check test-results/ directory.",
            }

        # Build analysis prompt based on review type
        prompts = {
            "comprehensive": """Analyze this UI screenshot for design quality and user experience.

Evaluate and provide specific feedback on:

1. **Visual Hierarchy**
   - Is the information properly prioritized?
   - Are important elements prominent?
   - Is the visual flow logical?

2. **Layout & Spacing**
   - Is the whitespace balanced?
   - Are elements properly aligned?
   - Is the grid system consistent?

3. **Color & Contrast**
   - Are colors harmonious?
   - Is there sufficient contrast for readability?
   - Does the color scheme support the content hierarchy?

4. **Typography**
   - Is the text readable at all sizes?
   - Is the font hierarchy clear?
   - Is line height and spacing appropriate?

5. **Accessibility Concerns**
   - Any obvious a11y issues (contrast, touch targets, etc.)?
   - Would this work for users with visual impairments?

6. **UX Patterns**
   - Are interactive elements clearly identifiable?
   - Is the interface intuitive?
   - Any confusing or unclear elements?

Provide a structured response with:
- Overall score (1-10)
- Top 3 strengths
- Top 3 issues to fix
- Specific recommendations with locations

Be concise but actionable.""",

            "accessibility": """Analyze this UI screenshot specifically for accessibility compliance.

Check for:
1. **Color Contrast** - WCAG 2.1 AA compliance (4.5:1 for text, 3:1 for large text)
2. **Touch Targets** - Minimum 44x44px for interactive elements
3. **Text Size** - Minimum 16px for body text
4. **Visual Indicators** - Don't rely solely on color for meaning
5. **Focus States** - Are focusable elements clearly indicated?
6. **Cognitive Load** - Is information presented clearly?

Rate each area and provide specific fixes needed.""",

            "layout": """Analyze this UI screenshot for layout and responsive design.

Evaluate:
1. Grid system consistency
2. Alignment of elements
3. Whitespace distribution
4. Visual balance
5. Responsive breakpoint concerns (if visible)
6. Container sizing and overflow risks

Identify any layout bugs or misalignments.""",

            "branding": """Analyze this UI screenshot for brand consistency.

Look for:
1. Color palette usage - are brand colors applied consistently?
2. Typography - does it match brand guidelines?
3. Visual style - icons, imagery, illustrations
4. Tone - does the UI feel cohesive?
5. Component styling - buttons, cards, forms
6. Logo placement and sizing

Note any inconsistencies with expected brand standards.""",
        }

        prompt = prompts.get(review_type, prompts["comprehensive"])

        # Analyze each screenshot
        results = []
        for screenshot_path in screenshots:
            try:
                # Read and encode the image
                image_data = screenshot_path.read_bytes()
                image_base64 = base64.b64encode(image_data).decode("utf-8")

                # Call vision model via the Vision MCP Server's approach
                from modules.providers.unified_model_resolver import (
                    UnifiedModelResolver,
                    ModelResolutionScope,
                )
                from modules.providers.litellm_unified import LiteLLMUnifiedProvider

                # Resolve vision model
                eco_id = ecosystem_id or 1  # Default to admin ecosystem
                resolver = UnifiedModelResolver()
                scope = ModelResolutionScope(
                    ecosystem_id=eco_id,
                    capability="vision_analysis",
                )
                call_spec = resolver.resolve_model(scope)

                if not call_spec:
                    return {
                        "status": "error",
                        "message": "No vision model configured for this ecosystem",
                    }

                # Build multimodal message
                messages = [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{image_base64}",
                            },
                        },
                    ],
                }]

                provider = LiteLLMUnifiedProvider(
                    provider=getattr(call_spec, "provider_key", None) or getattr(call_spec, "provider", "unknown"),
                    ecosystem_id=eco_id,
                    runtime_call_spec=call_spec,
                )

                # Pre-flight guardrails — even on this direct-litellm bypass,
                # we apply the same caps so a runaway image-prompt path can't
                # ignore the chokepoint guards in litellm_unified.py.
                try:
                    from modules.providers.llm_guardrails import (
                        check_llm_request as _vision_guard_check,
                        record_llm_cost as _vision_guard_record,
                    )
                    _native_vision_model = (
                        call_spec.litellm_model.split("/", 1)[1]
                        if "/" in call_spec.litellm_model
                        else call_spec.litellm_model
                    )
                    _vision_guard_check(
                        provider=getattr(call_spec, "provider", "unknown"),
                        native_model=_native_vision_model,
                        litellm_model=call_spec.litellm_model,
                        messages=messages,
                        max_output_tokens=2000,
                        ecosystem_id=eco_id,
                        agent_id=None,
                        conversation_id=None,
                    )
                except Exception as _guard_err:
                    # Re-raise guardrail violations so they fail fast; only
                    # swallow unrelated import errors (e.g. unit-test contexts).
                    from modules.providers.llm_guardrails import GuardrailViolation as _GV
                    if isinstance(_guard_err, _GV):
                        raise

                # Wrap in call_context so the global litellm cost callback
                # writes a primary-attributed UnifiedCostRecord. Passing
                # ``operation=`` to provider.acompletion() alone doesn't reach
                # the callback (the callback reads from the call_context
                # ContextVar, not from the provider kwargs); the operation
                # tag is bridged to ``task_id`` in request_metadata by the
                # callback so the attribution-quality predicate accepts it.
                from modules.providers.litellm_cost_callback import call_context

                with call_context(
                    ecosystem_id=eco_id,
                    operation="diagnostics.visual_review",
                ):
                    response = await provider.acompletion(
                        messages=messages,
                        max_tokens=2000,
                        operation="diagnostics_visual_review",
                        request_metadata={
                            "source": "diagnostics_mcp_visual_review",
                            "screenshot": screenshot_path.name,
                            "review_type": review_type,
                        },
                    )

                analysis = response.choices[0].message.content

                results.append({
                    "screenshot": str(screenshot_path.name),
                    "path": str(screenshot_path),
                    "review_type": review_type,
                    "model_used": call_spec.litellm_model,
                    "analysis": analysis,
                    "analyzed_at": datetime.now(timezone.utc).isoformat(),
                })

            except Exception as e:
                logger.error(f"Error analyzing screenshot {screenshot_path}: {e}")
                results.append({
                    "screenshot": str(screenshot_path.name),
                    "error": str(e),
                })

        return {
            "status": "success",
            "review_type": review_type,
            "screenshots_analyzed": len(results),
            "results": results,
        }

    # =========================================================================
    # ADDITIONAL DIAGNOSTIC TOOLS
    # =========================================================================

    @mcp_tool(
        name="diagnose_agent",
        description="Diagnose specific agent configuration, model resolution, and tool access",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _diagnose_agent(
        self,
        target_agent_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Diagnose a specific agent's configuration and capabilities.

        Args:
            target_agent_id: The agent ID to diagnose
        """
        from modules.models import (
            Agent, Ecosystem, ProviderCircuitBreaker,
            AgentMCPPermission, MCPServerDefinition, MCPServerInstance,
        )

        db = self._get_db_session()
        try:
            agent = db.query(Agent).filter(Agent.id == target_agent_id).first()

            if not agent:
                return {
                    "status": "not_found",
                    "error": f"Agent {target_agent_id} not found",
                }

            # Get ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

            # Check model configuration
            model_info = {
                "configured_model": agent.model,
                "configured_provider": agent.provider,
                "model_resolved": bool(agent.model),
            }

            # Check provider health
            provider_health = None
            if agent.provider:
                circuit = db.query(ProviderCircuitBreaker).filter(
                    ProviderCircuitBreaker.provider == agent.provider,
                ).first()
                if circuit:
                    provider_health = {
                        "state": circuit.state,
                        "failure_count": circuit.failure_count or 0,
                        "healthy": circuit.state == "closed",
                    }

            # Check MCP server access (default-allow model)
            # Agents can access servers in their ecosystem + platform-wide servers by default
            mcp_permissions = db.query(AgentMCPPermission).filter(
                AgentMCPPermission.agent_id == agent.id,
            ).all()

            # Get accessible MCP servers (ecosystem + platform-wide)
            accessible_servers = db.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True,
                (MCPServerInstance.ecosystem_id == agent.ecosystem_id) |
                (MCPServerInstance.ecosystem_id == None)
            ).all()

            mcp_server_names = [s.instance_name for s in accessible_servers]

            # Check for explicit denials
            denied_servers = [
                p.mcp_instance_id for p in mcp_permissions
                if hasattr(p, 'enabled') and not p.enabled
            ]

            # Identify issues
            issues = []
            recommendations = []

            if not agent.enabled:
                issues.append("Agent is disabled")
                recommendations.append("Check DegradationState table for reason")

            if not agent.model:
                issues.append("No model configured")
                recommendations.append("Configure a valid model for this agent")

            if provider_health and not provider_health.get("healthy"):
                issues.append(f"Provider {agent.provider} circuit is {provider_health.get('state')}")
                recommendations.append("Check provider API key and quota")

            if not accessible_servers:
                issues.append("No MCP servers accessible")
                recommendations.append("Enable MCP servers for this ecosystem")

            return {
                "status": "success",
                "agent": {
                    "id": agent.id,
                    "slug": agent.slug,
                    "name": agent.name,
                    "ecosystem": ecosystem.name if ecosystem else None,
                    "enabled": agent.enabled,
                },
                "configuration": model_info,
                "provider_health": provider_health,
                "capabilities": {
                    "mcp_servers_accessible": len(accessible_servers),
                    "mcp_server_names": mcp_server_names[:10],  # Limit to 10
                    "explicit_permissions": len(mcp_permissions),
                },
                "issues": issues,
                "recommendations": recommendations,
            }

        except Exception as e:
            logger.exception(f"Error in diagnose_agent: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="diagnose_logs",
        description="Analyze recent logs for errors, patterns, and anomalies",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _diagnose_logs(
        self,
        hours: int = 2,
        severity: str = "error",
        component: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze recent logs for issues.

        Args:
            hours: How many hours back to analyze
            severity: Minimum severity - "error", "warning", "all"
            component: Filter by component/logger name
        """
        from modules.models import LogEntry
        from collections import Counter

        db = self._get_db_session()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        try:
            # Build query
            query = db.query(LogEntry).filter(LogEntry.timestamp >= cutoff)

            # Filter by severity (level: 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL)
            if severity == "error":
                query = query.filter(LogEntry.level >= 40)
            elif severity == "warning":
                query = query.filter(LogEntry.level >= 30)
            # else "all" - no filter

            if component:
                query = query.filter(LogEntry.logger.ilike(f"%{component}%"))

            logs = query.order_by(LogEntry.timestamp.desc()).limit(500).all()

            # Analyze patterns
            level_names = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
            error_messages = []
            loggers = Counter()
            error_types = Counter()

            for log in logs:
                if log.level >= 40:  # ERROR or CRITICAL
                    # Extract first line of message for pattern matching
                    first_line = (log.message or "")[:100].split("\n")[0]
                    error_messages.append(first_line)

                loggers[log.logger or "unknown"] += 1
                if log.error_type:
                    error_types[log.error_type] += 1

            # Find common patterns
            message_patterns = Counter(error_messages).most_common(10)
            patterns = [
                {
                    "pattern": msg,
                    "count": count,
                    "severity": "error",
                }
                for msg, count in message_patterns
            ]

            # Count by severity
            errors = sum(1 for log in logs if log.level >= 40)
            warnings = sum(1 for log in logs if 30 <= log.level < 40)
            info = sum(1 for log in logs if log.level < 30)

            # Generate recommendations
            recommendations = []
            if errors > 50:
                recommendations.append(f"High error rate ({errors} errors in {hours}h) - investigate immediately")
            if "ProviderHealthService" in loggers:
                recommendations.append("Provider health issues detected - check API keys and quotas")
            if "circuit" in " ".join(error_messages).lower():
                recommendations.append("Circuit breaker trips detected - check LLM provider availability")

            return {
                "status": "success",
                "time_range_hours": hours,
                "summary": {
                    "total_entries": len(logs),
                    "errors": errors,
                    "warnings": warnings,
                    "info": info,
                },
                "top_loggers": dict(loggers.most_common(5)),
                "error_types": dict(error_types.most_common(5)),
                "patterns": patterns,
                "recommendations": recommendations,
            }

        except Exception as e:
            logger.exception(f"Error in diagnose_logs: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="system_benchmark",
        description="Run performance benchmarks on database, API, and optionally LLM providers",
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            estimatedDuration=DurationEstimate.MODERATE,
        ),
    )
    async def _system_benchmark(
        self,
        components: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run performance benchmarks.

        Args:
            components: List of components to benchmark - "database", "redis", "api"
                       Default: ["database", "redis"]
        """
        if components is None:
            components = ["database", "redis"]

        results = []
        start_time = datetime.now(timezone.utc)

        # Database benchmark
        if "database" in components:
            db_result = await self._benchmark_database()
            results.append(db_result)

        # Redis benchmark
        if "redis" in components:
            redis_result = await self._benchmark_redis()
            results.append(redis_result)

        # API benchmark
        if "api" in components:
            api_result = await self._benchmark_api()
            results.append(api_result)

        duration_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

        # Generate summary
        slow_count = sum(1 for r in results if r.get("status") == "slow")
        if slow_count > 0:
            summary = f"{slow_count} component(s) showing slow performance"
        else:
            summary = "All benchmarked components performing well"

        return {
            "status": "success",
            "results": results,
            "summary": summary,
            "duration_ms": round(duration_ms, 2),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def _benchmark_database(self) -> Dict[str, Any]:
        """Benchmark database performance."""
        from modules.models import Ecosystem

        db = self._get_db_session()
        try:
            # Simple query benchmark
            times = []
            for _ in range(5):
                start = datetime.now(timezone.utc)
                db.query(Ecosystem).limit(1).all()
                elapsed = (datetime.now(timezone.utc) - start).total_seconds() * 1000
                times.append(elapsed)

            avg_ms = sum(times) / len(times)

            # Evaluate
            if avg_ms < 10:
                status = "good"
            elif avg_ms < 50:
                status = "acceptable"
            else:
                status = "slow"

            return {
                "component": "database",
                "metric": "simple_query_avg",
                "value": round(avg_ms, 2),
                "unit": "ms",
                "status": status,
                "samples": 5,
            }
        except Exception as e:
            return {
                "component": "database",
                "metric": "simple_query_avg",
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    async def _benchmark_redis(self) -> Dict[str, Any]:
        """Benchmark Redis performance."""
        try:
            import redis
            import os

            redis_url = resolve_redis_url()
            r = redis.from_url(redis_url)

            times = []
            test_key = "_benchmark_test_key"

            for _ in range(10):
                start = datetime.now(timezone.utc)
                r.set(test_key, "test_value")
                r.get(test_key)
                elapsed = (datetime.now(timezone.utc) - start).total_seconds() * 1000
                times.append(elapsed)

            r.delete(test_key)
            avg_ms = sum(times) / len(times)

            if avg_ms < 2:
                status = "good"
            elif avg_ms < 10:
                status = "acceptable"
            else:
                status = "slow"

            return {
                "component": "redis",
                "metric": "set_get_avg",
                "value": round(avg_ms, 2),
                "unit": "ms",
                "status": status,
                "samples": 10,
            }
        except Exception as e:
            return {
                "component": "redis",
                "metric": "set_get_avg",
                "status": "error",
                "error": str(e),
            }

    async def _benchmark_api(self) -> Dict[str, Any]:
        """Benchmark API responsiveness."""
        try:
            import httpx

            times = []
            async with httpx.AsyncClient() as client:
                for _ in range(5):
                    start = datetime.now(timezone.utc)
                    await client.get("http://localhost:8000/health", timeout=5.0)
                    elapsed = (datetime.now(timezone.utc) - start).total_seconds() * 1000
                    times.append(elapsed)

            avg_ms = sum(times) / len(times)

            if avg_ms < 50:
                status = "good"
            elif avg_ms < 200:
                status = "acceptable"
            else:
                status = "slow"

            return {
                "component": "api",
                "metric": "health_endpoint_avg",
                "value": round(avg_ms, 2),
                "unit": "ms",
                "status": status,
                "samples": 5,
            }
        except Exception as e:
            return {
                "component": "api",
                "metric": "health_endpoint_avg",
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="export_diagnostics",
        description="Generate and export comprehensive diagnostic report",
        annotations=ToolAnnotations(
            readOnly=False,  # Creates export file
            idempotent=False,
            estimatedDuration=DurationEstimate.MODERATE,
        ),
    )
    async def _export_diagnostics(
        self,
        format: str = "json",
        include_logs: bool = True,
        include_config: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Export comprehensive diagnostic report.

        Args:
            format: Output format - "json" or "markdown"
            include_logs: Include recent error logs
            include_config: Include system configuration (careful with secrets)
        """
        import os

        export_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        export_dir = "/app/logs/diagnostic_exports"
        os.makedirs(export_dir, exist_ok=True)

        sections = {}

        # Gather diagnostic data
        try:
            # Health
            sections["health_quick"] = await self._health_quick()
            sections["health_providers"] = await self._health_provider()

            # System
            sections["system_resources"] = await self._system_resources(include_containers=True)
            sections["system_triage"] = await self._system_triage(hours=24)

            # Integrity
            sections["integrity_report"] = await self._integrity_report()

            # Tests
            sections["test_list"] = await self._test_list()

            # Logs (if requested)
            if include_logs:
                sections["recent_logs"] = await self._diagnose_logs(hours=2, severity="error")

            # Build report
            report = {
                "export_id": export_id,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "sections": sections,
            }

            # Write file
            if format == "json":
                file_path = os.path.join(export_dir, f"diagnostics_{export_id}.json")
                with open(file_path, "w") as f:
                    json.dump(report, f, indent=2, default=str)
            else:  # markdown
                file_path = os.path.join(export_dir, f"diagnostics_{export_id}.md")
                md_content = self._report_to_markdown(report)
                with open(file_path, "w") as f:
                    f.write(md_content)

            file_size = os.path.getsize(file_path)

            return {
                "status": "success",
                "export_id": export_id,
                "file_path": file_path,
                "size_bytes": file_size,
                "format": format,
                "sections_included": list(sections.keys()),
            }

        except Exception as e:
            logger.exception(f"Error in export_diagnostics: {e}")
            return {"status": "error", "error": str(e)}

    def _report_to_markdown(self, report: Dict[str, Any]) -> str:
        """Convert diagnostic report to markdown."""
        lines = [
            f"# Diagnostic Report",
            f"",
            f"**Generated:** {report['generated_at']}",
            f"**Export ID:** {report['export_id']}",
            f"",
        ]

        sections = report.get("sections", {})

        # Health Summary
        if "health_quick" in sections:
            health = sections["health_quick"]
            lines.extend([
                "## Health Summary",
                f"",
                f"**Status:** {health.get('status', 'unknown')}",
                f"**Summary:** {health.get('summary', '')}",
                f"",
            ])

        # System Resources
        if "system_resources" in sections:
            res = sections["system_resources"]
            lines.extend([
                "## System Resources",
                f"",
                f"- **CPU:** {res.get('cpu', {}).get('usage_percent', 'N/A')}%",
                f"- **Memory:** {res.get('memory', {}).get('percent', 'N/A')}%",
                f"- **Disk:** {res.get('disk', {}).get('percent', 'N/A')}%",
                f"",
            ])

        # Provider Health
        if "health_providers" in sections:
            providers = sections["health_providers"]
            lines.extend([
                "## Provider Health",
                f"",
                f"**Status:** {providers.get('status', 'unknown')}",
                f"",
            ])
            for p in providers.get("providers", [])[:5]:
                lines.append(f"- {p.get('name')}: {p.get('status')} (circuit: {p.get('circuit_state')})")
            lines.append("")

        # Recent Errors
        if "recent_logs" in sections:
            logs = sections["recent_logs"]
            lines.extend([
                "## Recent Errors",
                f"",
                f"**Errors:** {logs.get('summary', {}).get('errors', 0)}",
                f"**Warnings:** {logs.get('summary', {}).get('warnings', 0)}",
                f"",
            ])
            for pattern in logs.get("patterns", [])[:5]:
                lines.append(f"- ({pattern.get('count')}x) {pattern.get('pattern', '')[:80]}")
            lines.append("")

        # Recommendations
        recommendations = []
        for section in sections.values():
            if isinstance(section, dict):
                recommendations.extend(section.get("recommendations", []))

        if recommendations:
            lines.extend([
                "## Recommendations",
                f"",
            ])
            for rec in recommendations[:10]:
                lines.append(f"- {rec}")
            lines.append("")

        return "\n".join(lines)

    # =========================================================================
    # REMEDIATION TOOLS
    # =========================================================================

    @mcp_tool(
        name="fix_stuck_conversations",
        description="Fix conversations stuck in 'processing' state by marking them as failed or completed",
        annotations=ToolAnnotations(
            readOnly=False,
            idempotent=False,
            estimatedDuration=DurationEstimate.FAST,
        ),
    )
    async def _fix_stuck_conversations(
        self,
        hours: int = 1,
        action: str = "mark_failed",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix conversations that are stuck in processing state.

        Args:
            hours: Look for conversations stuck for more than this many hours (default 1)
            action: What to do - "mark_failed" or "mark_completed"
        """
        from modules.models import Conversation

        if action not in ["mark_failed", "mark_completed"]:
            return {"status": "error", "error": "action must be 'mark_failed' or 'mark_completed'"}

        db = self._get_db_session()
        try:
            cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Find stuck conversations
            query = db.query(Conversation).filter(
                Conversation.status == "processing",
                Conversation.updated_at < cutoff_time,
            )

            if ecosystem_id:
                query = query.filter(Conversation.ecosystem_id == ecosystem_id)

            stuck_conversations = query.all()

            if not stuck_conversations:
                return {
                    "status": "success",
                    "message": f"No conversations stuck for more than {hours} hour(s)",
                    "fixed_count": 0,
                }

            # Fix them
            new_status = "failed" if action == "mark_failed" else "completed"
            fixed_ids = []

            for conv in stuck_conversations:
                conv.status = new_status
                conv.updated_at = datetime.now(timezone.utc)
                fixed_ids.append(conv.id)

            db.commit()

            return {
                "status": "success",
                "message": f"Fixed {len(fixed_ids)} stuck conversation(s)",
                "fixed_count": len(fixed_ids),
                "conversation_ids": fixed_ids[:20],  # Limit output
                "action": action,
                "new_status": new_status,
            }

        except Exception as e:
            logger.exception(f"Error in fix_stuck_conversations: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="fix_circuit_breaker",
        description="Reset circuit breaker for a provider to allow requests again",
        annotations=ToolAnnotations(
            readOnly=False,
            idempotent=True,
            estimatedDuration=DurationEstimate.FAST,
        ),
    )
    async def _fix_circuit_breaker(
        self,
        provider: Optional[str] = None,
        reset_all: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Reset circuit breaker for LLM providers.

        Args:
            provider: Provider name to reset (e.g., "openai", "anthropic")
            reset_all: If True, reset all circuit breakers
        """
        if not provider and not reset_all:
            return {"status": "error", "error": "Specify either 'provider' or set 'reset_all' to true"}

        try:
            from modules.services.provider_health_service import ProviderHealthService

            health_service = ProviderHealthService()

            if reset_all:
                # Get all open circuits and reset them
                open_circuits = health_service.get_open_circuits()
                reset_providers = []

                for circuit in open_circuits:
                    provider_name = circuit.get("provider")
                    health_service.reset_circuit_breaker(provider_name)
                    reset_providers.append(provider_name)

                return {
                    "status": "success",
                    "message": f"Reset {len(reset_providers)} circuit breaker(s)",
                    "reset_providers": reset_providers,
                }
            else:
                # Reset specific provider
                health_service.reset_circuit_breaker(provider)

                return {
                    "status": "success",
                    "message": f"Reset circuit breaker for {provider}",
                    "provider": provider,
                }

        except Exception as e:
            logger.exception(f"Error in fix_circuit_breaker: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="clear_degradation",
        description=(
            "Clear degradation state for an agent, ecosystem, or platform via the canonical "
            "DegradationActionService path (same as HTTP /manual-recover and Admin MCP "
            "manual_recover_entity), including ecosystem activity_control pauses when applicable."
        ),
        annotations=ToolAnnotations(
            readOnly=False,
            idempotent=True,
            estimatedDuration=DurationEstimate.FAST,
        ),
    )
    async def _clear_degradation(
        self,
        scope: str,
        entity_id: Optional[int] = None,
        re_enable_entity: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Recover via DegradationActionService.manual_recover (clears degradation state,
        ecosystem activity pauses from degradation, platform admin-stopper flags, and
        applies standard agent re-enable rules including YAML seed-disabled protection).

        Args:
            scope: Type of entity - "agent", "ecosystem", or "platform"
            entity_id: ID of the agent or ecosystem (not needed for platform)
            re_enable_entity: Ignored (kept for MCP compatibility); recovery always uses the full service path.
        """
        del re_enable_entity  # full canonical recovery only; parameter retained for callers
        del ecosystem_id  # unused; retained for MCP compatibility
        del agent_id

        from modules.models import DegradationState
        from modules.services.degradation_action_service import DegradationActionService
        from modules.services.degradation_thresholds import DegradationScope

        valid_scopes = ["agent", "ecosystem", "platform"]
        if scope not in valid_scopes:
            return {"status": "error", "error": f"scope must be one of: {valid_scopes}"}

        if scope in ["agent", "ecosystem"] and entity_id is None:
            return {"status": "error", "error": f"entity_id is required for scope '{scope}'"}

        db = self._get_db_session()
        try:
            scope_enum = DegradationScope(scope)
            effective_entity_id = None if scope_enum == DegradationScope.PLATFORM else entity_id

            service = DegradationActionService(db)
            active_states = service._get_active_degradation_states(scope_enum, effective_entity_id)

            if not active_states:
                return {
                    "status": "success",
                    "message": f"No degradation state found for {scope}"
                    + (f" {entity_id}" if entity_id is not None else ""),
                    "cleared": False,
                }

            previous_statuses = [s.status for s in active_states]
            result = await service.manual_recover(
                scope=scope_enum,
                entity_id=effective_entity_id,
                actor_id=_DIAGNOSTICS_MANUAL_RECOVER_ACTOR_ID,
            )

            if not result.success:
                return {
                    "status": "error",
                    "cleared": False,
                    "previous_status": previous_statuses[0] if previous_statuses else None,
                    "error": result.error or "recovery failed",
                }

            new_status = result.state.status if result.state else None
            out: Dict[str, Any] = {
                "status": "success",
                "message": f"Cleared degradation for {scope}"
                + (f" {entity_id}" if entity_id is not None else ""),
                "cleared": True,
                "rows_cleared": len(active_states),
                "previous_status": previous_statuses[0] if len(previous_statuses) == 1 else previous_statuses,
                "new_status": new_status,
                "notification_sent": result.notification_sent,
                "recovery_path": "DegradationActionService.manual_recover",
            }
            return out

        except Exception as e:
            logger.exception(f"Error in clear_degradation: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="fix_celery_tasks",
        description="Fix stuck or failed Celery tasks by revoking or retrying them",
        annotations=ToolAnnotations(
            readOnly=False,
            idempotent=False,
            estimatedDuration=DurationEstimate.FAST,
        ),
    )
    async def _fix_celery_tasks(
        self,
        action: str = "list",
        task_id: Optional[str] = None,
        task_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Manage Celery tasks - list active/reserved, revoke, or retry.

        Args:
            action: "list", "revoke", "revoke_by_name", or "purge_queue"
            task_id: Task ID to revoke (for "revoke" action)
            task_name: Task name pattern to revoke (for "revoke_by_name" action)
        """
        valid_actions = ["list", "revoke", "revoke_by_name", "purge_queue"]
        if action not in valid_actions:
            return {"status": "error", "error": f"action must be one of: {valid_actions}"}

        try:
            from modules.celery_app import celery_app

            if action == "list":
                # Get inspector
                inspect = celery_app.control.inspect()

                active = inspect.active() or {}
                reserved = inspect.reserved() or {}
                scheduled = inspect.scheduled() or {}

                # Flatten and summarize
                active_tasks = []
                for worker, tasks in active.items():
                    for task in tasks:
                        active_tasks.append({
                            "worker": worker,
                            "id": task.get("id"),
                            "name": task.get("name"),
                            "time_start": task.get("time_start"),
                        })

                reserved_count = sum(len(tasks) for tasks in reserved.values())
                scheduled_count = sum(len(tasks) for tasks in scheduled.values())

                return {
                    "status": "success",
                    "active_tasks": active_tasks[:20],  # Limit output
                    "active_count": len(active_tasks),
                    "reserved_count": reserved_count,
                    "scheduled_count": scheduled_count,
                }

            elif action == "revoke":
                if not task_id:
                    return {"status": "error", "error": "task_id required for revoke action"}

                celery_app.control.revoke(task_id, terminate=True)

                return {
                    "status": "success",
                    "message": f"Revoked task {task_id}",
                    "task_id": task_id,
                }

            elif action == "revoke_by_name":
                if not task_name:
                    return {"status": "error", "error": "task_name required for revoke_by_name action"}

                # Get all active tasks and revoke matching ones
                inspect = celery_app.control.inspect()
                active = inspect.active() or {}

                revoked_ids = []
                for worker, tasks in active.items():
                    for task in tasks:
                        if task_name in task.get("name", ""):
                            celery_app.control.revoke(task["id"], terminate=True)
                            revoked_ids.append(task["id"])

                return {
                    "status": "success",
                    "message": f"Revoked {len(revoked_ids)} task(s) matching '{task_name}'",
                    "revoked_count": len(revoked_ids),
                    "revoked_ids": revoked_ids[:20],
                }

            elif action == "purge_queue":
                # Purge all queues
                purged = celery_app.control.purge()

                return {
                    "status": "success",
                    "message": f"Purged {purged} message(s) from queues",
                    "purged_count": purged,
                }

        except Exception as e:
            logger.exception(f"Error in fix_celery_tasks: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # MCP TOOL VALIDATION
    # Validates MCP tools follow the "agents as code" paradigm
    # =========================================================================

    @mcp_tool(
        name="validate_mcp_tool",
        description="Validate an MCP tool's code for design anti-patterns. "
                    "Checks if the tool follows the 'agents as code' paradigm.",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _validate_mcp_tool(
        self,
        server_name: str,
        tool_name: str,
        use_llm: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Validate an MCP tool for paradigm compliance.

        Checks for anti-patterns:
        - Enum parameters (should accept natural language)
        - Boolean decision flags (should accept reasoning)
        - Deterministic parsing of natural language input
        - Structured output requirements from caller

        Args:
            server_name: Name of the MCP server (e.g., "workflow", "collaboration")
            tool_name: Name of the tool to validate
            use_llm: Use LLM for analysis (False = heuristic only, faster)

        Returns:
            Validation results with issues, severity, and recommendations
        """
        # Extract tool code (may be None for external servers)
        tool_code = self._extract_tool_code(server_name, tool_name)

        # Get tool definition
        tool_def = self._get_tool_definition(server_name, tool_name)

        # Determine analysis mode
        if not tool_code and not tool_def:
            return {
                "status": "error",
                "error": f"Could not access code or definition for {server_name}/{tool_name}",
            }

        # Analyze for anti-patterns
        if tool_code:
            # Full analysis with code
            issues = await self._analyze_tool_for_antipatterns(
                tool_code, tool_def, server_name, tool_name, use_llm=use_llm
            )
            analysis_mode = "full"
        else:
            # Definition-only analysis (external servers)
            issues = self._analyze_definition_only(tool_def, server_name, tool_name)
            analysis_mode = "definition_only"

        compliant = all(i["severity"] != "critical" for i in issues)
        score = max(0, 100 - sum(
            30 if i["severity"] == "critical" else
            15 if i["severity"] == "warning" else 5
            for i in issues
        ))

        return {
            "status": "success",
            "server_name": server_name,
            "tool_name": tool_name,
            "analysis_mode": analysis_mode,
            "partial_assessment": analysis_mode == "definition_only",
            "compliant": compliant,
            "compliance_score": score,
            "issues_count": len(issues),
            "issues": issues,
        }

    @mcp_tool(
        name="audit_mcp_server",
        description="Audit all tools in an MCP server for paradigm compliance.",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _audit_mcp_server(
        self,
        server_name: str,
        use_llm: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Comprehensive audit of all tools in an MCP server.

        Args:
            server_name: Name of the MCP server to audit
            use_llm: Use LLM for analysis (False = heuristic only, faster)

        Returns:
            Full audit results with per-tool issues and overall score
        """
        # Get all tools from server
        tools = self._get_server_tools(server_name)
        if not tools:
            return {
                "status": "error",
                "error": f"Could not get tools for server: {server_name}",
            }

        results = []
        total_score = 0
        critical_count = 0
        warning_count = 0

        for tool_name in tools:
            validation = await self._validate_mcp_tool(
                server_name=server_name,
                tool_name=tool_name,
                use_llm=use_llm,
            )

            if validation.get("status") == "success":
                results.append({
                    "tool_name": tool_name,
                    "compliant": validation["compliant"],
                    "score": validation["compliance_score"],
                    "issues": validation["issues"],
                })
                total_score += validation["compliance_score"]

                for issue in validation.get("issues", []):
                    if issue["severity"] == "critical":
                        critical_count += 1
                    elif issue["severity"] == "warning":
                        warning_count += 1

        overall_score = total_score // len(results) if results else 0

        # Prioritize fixes
        priority_fixes = []
        for r in results:
            for issue in r.get("issues", []):
                if issue["severity"] == "critical":
                    priority_fixes.append({
                        "tool": r["tool_name"],
                        "issue": issue["issue"],
                        "recommendation": issue["recommendation"],
                    })

        return {
            "status": "success",
            "server_name": server_name,
            "tools_audited": len(results),
            "overall_compliance_score": overall_score,
            "compliant_tools": sum(1 for r in results if r["compliant"]),
            "critical_issues": critical_count,
            "warnings": warning_count,
            "priority_fixes": priority_fixes[:10],
            "tool_results": results,
        }

    @mcp_tool(
        name="mcp_compliance_report",
        description="Generate a compliance report for all MCP servers on the platform.",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _mcp_compliance_report(
        self,
        servers: Optional[List[str]] = None,
        use_llm: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate platform-wide MCP compliance report.

        Args:
            servers: List of server names to audit (None = all servers)
            use_llm: Use LLM for analysis (False = heuristic only, faster)

        Returns:
            Comprehensive compliance report
        """
        if servers is None:
            servers = self._get_all_mcp_servers()

        results = {}
        total_tools = 0
        total_compliant = 0
        all_critical_issues = []

        for server_name in servers:
            try:
                audit = await self._audit_mcp_server(server_name=server_name, use_llm=use_llm)
                if audit.get("status") == "success":
                    results[server_name] = {
                        "score": audit["overall_compliance_score"],
                        "tools": audit["tools_audited"],
                        "compliant": audit["compliant_tools"],
                        "critical": audit["critical_issues"],
                    }
                    total_tools += audit["tools_audited"]
                    total_compliant += audit["compliant_tools"]

                    for fix in audit.get("priority_fixes", []):
                        all_critical_issues.append({
                            "server": server_name,
                            **fix,
                        })
            except Exception as e:
                logger.warning(f"Failed to audit {server_name}: {e}")
                results[server_name] = {"error": str(e)}

        overall_score = (
            sum(r.get("score", 0) for r in results.values() if "score" in r)
            // len([r for r in results.values() if "score" in r])
            if results else 0
        )

        return {
            "status": "success",
            "report_date": datetime.now(timezone.utc).isoformat(),
            "servers_audited": len(results),
            "total_tools": total_tools,
            "total_compliant": total_compliant,
            "overall_compliance_score": overall_score,
            "critical_issues_count": len(all_critical_issues),
            "critical_issues": all_critical_issues[:20],
            "by_server": results,
        }

    def _extract_tool_code(self, server_name: str, tool_name: str) -> Optional[str]:
        """Extract source code for an MCP tool."""
        import inspect
        import importlib

        try:
            # Map server name to module path
            module_path = f"modules.mcp_servers.{server_name}.server"
            module = importlib.import_module(module_path)

            # Find the server class
            server_class = None
            for name, obj in inspect.getmembers(module, inspect.isclass):
                if name.endswith("Server") and name != "BaseMCPServer":
                    server_class = obj
                    break

            if not server_class:
                return None

            # Search all methods for one decorated with this tool name
            for method_name, method in inspect.getmembers(server_class, predicate=inspect.isfunction):
                # Check if method has mcp_tool_name attribute (set by decorator)
                if hasattr(method, '_mcp_tool_name') and method._mcp_tool_name == tool_name:
                    return inspect.getsource(method)

                # Fallback: check method name patterns
                if method_name == f"_{tool_name}" or method_name == tool_name:
                    return inspect.getsource(method)

                # Check if it's an underscore-separated version
                normalized_tool = tool_name.replace("-", "_")
                if method_name == f"_{normalized_tool}" or method_name == normalized_tool:
                    return inspect.getsource(method)

            # Last resort: search all methods for the tool name in decorator
            for method_name, method in inspect.getmembers(server_class, predicate=inspect.isfunction):
                try:
                    source = inspect.getsource(method)
                    if f'name="{tool_name}"' in source or f"name='{tool_name}'" in source:
                        return source
                except:
                    pass

            return None

        except Exception as e:
            logger.warning(f"Failed to extract code for {server_name}/{tool_name}: {e}")
            return None

    def _get_tool_definition(self, server_name: str, tool_name: str) -> Optional[Dict]:
        """Get the MCP tool definition."""
        import inspect
        import importlib

        try:
            module_path = f"modules.mcp_servers.{server_name}.server"
            module = importlib.import_module(module_path)

            server_class = None
            for name, obj in inspect.getmembers(module, inspect.isclass):
                if name.endswith("Server") and name != "BaseMCPServer":
                    server_class = obj
                    break

            if not server_class:
                return None

            # Instantiate to get tool definitions
            server = server_class({})
            tools = server.get_tool_definitions()

            # Handle both list and dict formats
            if isinstance(tools, dict):
                return tools.get(tool_name)
            elif isinstance(tools, list):
                for t in tools:
                    name = t.get("name") if isinstance(t, dict) else getattr(t, "name", None)
                    if name == tool_name:
                        return t if isinstance(t, dict) else t.__dict__
            return None

        except Exception as e:
            logger.warning(f"Failed to get definition for {server_name}/{tool_name}: {e}")
            return None

    def _get_server_tools(self, server_name: str) -> List[str]:
        """Get list of tool names from a server."""
        import inspect
        import importlib

        try:
            module_path = f"modules.mcp_servers.{server_name}.server"
            module = importlib.import_module(module_path)

            server_class = None
            for name, obj in inspect.getmembers(module, inspect.isclass):
                if name.endswith("Server") and name != "BaseMCPServer":
                    server_class = obj
                    break

            if not server_class:
                return []

            server = server_class({})
            tools = server.get_tool_definitions()

            # Handle both list and dict formats
            if isinstance(tools, dict):
                return list(tools.keys())
            elif isinstance(tools, list):
                return [t.get("name") if isinstance(t, dict) else getattr(t, "name", None) for t in tools]
            return []

        except Exception as e:
            logger.warning(f"Failed to get tools for {server_name}: {e}")
            return []

    def _get_all_mcp_servers(self) -> List[str]:
        """Get list of all MCP server names."""
        import os
        import pathlib

        mcp_path = pathlib.Path(__file__).parent.parent
        servers = []

        for item in mcp_path.iterdir():
            if item.is_dir() and not item.name.startswith("_"):
                server_file = item / "server.py"
                if server_file.exists():
                    servers.append(item.name)

        return sorted(servers)

    async def _analyze_tool_for_antipatterns(
        self,
        tool_code: str,
        tool_def: Optional[Dict],
        server_name: str,
        tool_name: str,
        use_llm: bool = False,
    ) -> List[Dict[str, Any]]:
        """Analyze tool code for anti-patterns using heuristics or LLM."""
        import re

        # Always run heuristic detection first (fast, no external deps)
        issues = self._heuristic_antipattern_detection(tool_code, tool_def, tool_name)

        # Optionally enhance with LLM analysis
        if use_llm:
            try:
                from modules.providers.factory import get_llm_client
                from modules.cascading_config import CascadingConfigManager
                from modules.models import Ecosystem

                db = self._get_db_session()
                try:
                    config_mgr = CascadingConfigManager(db)
                    admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
                    admin_eco_id = admin_eco.id if admin_eco else 1

                    model_config = config_mgr.get_default_model_config(admin_eco_id, "text_generation")
                    provider = model_config.get('provider', 'openrouter') if model_config else 'openrouter'

                    cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
                    cfg.pop('provider', None)
                    cfg.pop('model', None)

                    llm_client = get_llm_client(
                        provider=provider,
                        cfg=cfg,
                        ecosystem_id=admin_eco_id,
                    )
                finally:
                    db.close()

                # Build analysis prompt
                tool_def_str = json.dumps(tool_def, indent=2) if tool_def else "Not available"

                prompt = f"""Analyze this MCP tool for anti-patterns. MCP tools are called by LLMs, so they should:
- Accept natural language input (not enums, booleans for decisions, or strict formats)
- Use LLM interpretation internally (not regex/deterministic parsing of natural language)
- Not require callers to output structured data (JSON, specific formats)

Tool: {server_name}/{tool_name}

Definition:
```json
{tool_def_str}
```

Code:
```python
{tool_code[:4000]}
```

Return JSON array of issues found:
```json
[
  {{
    "severity": "critical|warning|suggestion",
    "issue": "Brief description of the problem",
    "location": "Parameter name or code section",
    "recommendation": "How to fix it"
  }}
]
```

Critical issues:
- Enum/Literal type parameters for categorical choices
- Boolean parameters for approval/decision flags
- Regex parsing of natural language input
- Expecting JSON/structured output from caller

Warnings:
- Multiple related parameters that could be one natural language field
- Strict validation that rejects natural variation
- Hard-coded format expectations

Return empty array [] if no issues found.
Return JSON only."""

                messages = [
                    {"role": "system", "content": "You analyze code for design patterns. Return JSON only."},
                    {"role": "user", "content": prompt},
                ]

                # Diagnostics analysis runs against the admin ecosystem
                # (system-internal tooling). Wrap so the cost row is
                # explicitly attributed to admin rather than inheriting
                # from whatever caller's call_context happened to be set.
                from modules.providers.litellm_cost_callback import call_context
                with call_context(ecosystem_id=admin_eco_id):
                    response = llm_client.chat(messages)

                # Parse response
                json_match = re.search(r'\[[\s\S]*\]', response)
                if json_match:
                    llm_issues = json.loads(json_match.group(0))
                    if isinstance(llm_issues, list):
                        # Merge LLM issues with heuristic issues (avoid duplicates)
                        existing_issues = {i["issue"] for i in issues}
                        for issue in llm_issues:
                            if issue.get("issue") not in existing_issues:
                                issues.append(issue)

            except Exception as e:
                logger.debug(f"LLM analysis skipped for {server_name}/{tool_name}: {e}")

        return issues

    def _heuristic_antipattern_detection(
        self,
        tool_code: str,
        tool_def: Optional[Dict],
        tool_name: str,
    ) -> List[Dict[str, Any]]:
        """Comprehensive heuristic-based anti-pattern detection.

        Respects an opt-out marker so security-critical / admin-only tools
        can keep their hard gates. Two equivalent ways to declare opt-out:

          1. Decorator marker (preferred): pass ``audit_exempt=["enum",
             "bool_decision"]`` to ``@mcp_tool(...)``. The decorator
             attaches it to ``func._mcp_audit_exempt`` and the
             diagnostics server reads it via ``tool_def``.

          2. Inline comment (fallback for tools where the decorator
             can't easily carry it): a comment of the form
             ``# mcp-audit-exempt: enum, bool_decision`` directly
             above the tool definition opts those checks out.

        Categories the heuristic understands for exemption:
            ``enum``           — Literal/Enum-typed param (critical check)
            ``bool_decision``  — boolean confirm/approve/etc. (critical check)
            ``regex``          — regex parsing of nat-lang input (warning)
            ``json_input``     — json.loads of caller input (critical)

        The opt-out is a CONSCIOUS choice. Destructive admin tools
        (``destructive=True`` + ``confirmation_required=True``) need
        ``confirm: bool`` as an explicit hard gate; the audit's "use
        reasoning string" recommendation is wrong for those — a
        reasoning string can be hallucinated, a False default can't.
        Same logic for admin-only Literal profiles where the caller
        is a human, not an autonomous LLM.
        """
        import re

        issues = []

        # ----- Exemption resolution ----------------------------------
        exempt_categories: set = set()
        # 1) Decorator-attached: tool_def carries ``audit_exempt`` (a
        #    list of category strings).
        if isinstance(tool_def, dict):
            decorator_exempt = tool_def.get("audit_exempt") or []
            if isinstance(decorator_exempt, (list, tuple)):
                exempt_categories.update(str(c).strip().lower() for c in decorator_exempt if c)
        # 2) Inline comment: ``# mcp-audit-exempt: enum, bool_decision``
        for match in re.finditer(r'#\s*mcp-audit-exempt:\s*([\w\s,]+)', tool_code, flags=re.IGNORECASE):
            for cat in match.group(1).split(","):
                cat = cat.strip().lower()
                if cat:
                    exempt_categories.add(cat)

        # =================================================================
        # CRITICAL: Enum/Literal type parameters
        # =================================================================
        if "enum" not in exempt_categories:
            literal_matches = re.findall(r'(\w+):\s*Literal\[([^\]]+)\]', tool_code)
            for param_name, choices in literal_matches:
                # Skip if it's for internal use (not user-facing)
                if param_name in ('scope', 'mode', 'format', 'level'):
                    # These are often valid for internal categorization
                    issues.append({
                        "severity": "warning",
                        "issue": f"Literal type for '{param_name}' parameter",
                        "location": f"Parameter: {param_name}",
                        "recommendation": f"Consider if '{param_name}' could accept natural language",
                    })
                else:
                    issues.append({
                        "severity": "critical",
                        "issue": f"Enum/Literal type constrains '{param_name}' to fixed choices: {choices[:50]}...",
                        "location": f"Parameter: {param_name}",
                        "recommendation": "Accept natural language string and interpret with LLM",
                    })

        # =================================================================
        # CRITICAL: Boolean decision parameters
        # =================================================================
        if "bool_decision" not in exempt_categories:
            bool_decision_patterns = [
                (r'approved:\s*bool', 'approved'),
                (r'accept:\s*bool', 'accept'),
                (r'reject:\s*bool', 'reject'),
                (r'confirm:\s*bool', 'confirm'),
                (r'enable:\s*bool', 'enable'),
                (r'allow:\s*bool', 'allow'),
                (r'grant:\s*bool', 'grant'),
                (r'deny:\s*bool', 'deny'),
                (r'proceed:\s*bool', 'proceed'),
            ]
            for pattern, param in bool_decision_patterns:
                if re.search(pattern, tool_code):
                    issues.append({
                        "severity": "critical",
                        "issue": f"Boolean '{param}' parameter for decision",
                        "location": f"Parameter: {param}",
                        "recommendation": f"Accept reasoning string (e.g., '{param}_reasoning'), interpret decision with LLM",
                    })

        # =================================================================
        # WARNING: Regex parsing of potentially natural language input
        # =================================================================
        # Check for regex that parses time, dates, or user input
        if "re.match" in tool_code or "re.search" in tool_code:
            # Time/date parsing patterns
            if any(p in tool_code for p in ['\\d+', 'hours', 'minutes', 'seconds', 'days', 'weeks']):
                issues.append({
                    "severity": "warning",
                    "issue": "Regex parsing of time/date expressions",
                    "location": "Implementation",
                    "recommendation": "Use LLM interpretation for flexible time parsing",
                })
            # String input parsing
            elif re.search(r're\.(match|search)\([^,]+,\s*\w*(input|str|text|message)', tool_code, re.IGNORECASE):
                issues.append({
                    "severity": "warning",
                    "issue": "Regex parsing of user/agent input",
                    "location": "Implementation",
                    "recommendation": "Consider LLM interpretation for natural language input",
                })

        # =================================================================
        # WARNING: JSON parsing of input (expecting structured caller output)
        # =================================================================
        if "json.loads" in tool_code:
            # Check context - is it parsing input/response vs config/data?
            context_check = re.search(r'json\.loads\(([^)]+)\)', tool_code)
            if context_check:
                var_name = context_check.group(1).strip()
                if any(kw in var_name.lower() for kw in ['input', 'response', 'message', 'content', 'answer']):
                    issues.append({
                        "severity": "critical",
                        "issue": f"Expects structured JSON from caller ({var_name})",
                        "location": "Implementation",
                        "recommendation": "Accept natural language, extract structure with LLM",
                    })

        # =================================================================
        # WARNING: Many structured parameters (should be one natural language field)
        # =================================================================
        # Count required parameters (not Optional, not with defaults)
        param_pattern = re.findall(r'^\s+(\w+):\s*([^=,\n]+)(?:,|\s*$)', tool_code, re.MULTILINE)
        required_params = [
            p for p, t in param_pattern
            if 'Optional' not in t and p not in ('self', 'ecosystem_id', 'agent_id')
        ]
        if len(required_params) > 5:
            issues.append({
                "severity": "warning",
                "issue": f"Tool has {len(required_params)} required parameters",
                "location": "Parameter definition",
                "recommendation": "Consider consolidating into fewer natural language fields",
            })

        # =================================================================
        # WARNING: Scoring/rating parameters that could be natural language
        # =================================================================
        score_patterns = [
            (r'(\w*score\w*):\s*(int|float)', 'score'),
            (r'(\w*rating\w*):\s*(int|float)', 'rating'),
            (r'(\w*level\w*):\s*int', 'level'),
            (r'(\w*rank\w*):\s*int', 'rank'),
        ]
        for pattern, type_name in score_patterns:
            match = re.search(pattern, tool_code, re.IGNORECASE)
            if match:
                param_name = match.group(1)
                issues.append({
                    "severity": "warning",
                    "issue": f"Numeric {type_name} parameter '{param_name}'",
                    "location": f"Parameter: {param_name}",
                    "recommendation": f"Accept qualitative description, let LLM determine {type_name}",
                })

        # =================================================================
        # WARNING: List parameters for structured data
        # =================================================================
        list_params = re.findall(r'(\w+):\s*List\[str\]', tool_code)
        problematic_lists = [p for p in list_params if p not in ('tags', 'labels', 'ids', 'names')]
        if problematic_lists:
            for param in problematic_lists[:3]:  # Limit to avoid noise
                issues.append({
                    "severity": "suggestion",
                    "issue": f"List parameter '{param}' may constrain input",
                    "location": f"Parameter: {param}",
                    "recommendation": "Consider accepting descriptive text, extract list with LLM",
                })

        # =================================================================
        # SUGGESTION: Check tool definition for restrictive descriptions
        # =================================================================
        if tool_def:
            desc = tool_def.get("description", "")
            # Check for format requirements in description
            if any(kw in desc.lower() for kw in ['must be', 'format:', 'exactly', 'only accepts']):
                issues.append({
                    "severity": "suggestion",
                    "issue": "Tool description implies strict input format",
                    "location": "Tool description",
                    "recommendation": "Soften description to invite natural language input",
                })

        return issues

    def _analyze_definition_only(
        self,
        tool_def: Dict,
        server_name: str,
        tool_name: str,
    ) -> List[Dict[str, Any]]:
        """
        Analyze tool definition when source code is not available.

        This provides partial assessment for external MCP servers where
        we can only inspect the published tool schema.
        """
        issues = []

        if not tool_def:
            return [{
                "severity": "warning",
                "issue": "No tool definition available for analysis",
                "location": "Tool definition",
                "recommendation": "Ensure server publishes tool schemas via tools/list",
            }]

        # Check input schema for anti-patterns
        input_schema = tool_def.get("inputSchema", {})
        properties = input_schema.get("properties", {})
        required = input_schema.get("required", [])

        for param_name, param_spec in properties.items():
            param_type = param_spec.get("type", "")
            param_enum = param_spec.get("enum", [])
            param_desc = param_spec.get("description", "")

            # Check for enum parameters
            if param_enum:
                issues.append({
                    "severity": "critical",
                    "issue": f"Enum parameter '{param_name}' constrains to: {param_enum[:3]}...",
                    "location": f"Parameter: {param_name}",
                    "recommendation": "Accept natural language, interpret category internally",
                })

            # Check for boolean decision parameters
            if param_type == "boolean":
                decision_words = ['approve', 'accept', 'reject', 'confirm', 'enable', 'allow', 'grant', 'deny']
                if any(word in param_name.lower() for word in decision_words):
                    issues.append({
                        "severity": "critical",
                        "issue": f"Boolean decision parameter '{param_name}'",
                        "location": f"Parameter: {param_name}",
                        "recommendation": "Accept reasoning string, interpret decision with LLM",
                    })

            # Check for format constraints in description
            format_signals = ['must be', 'format:', 'exactly', 'only accepts', 'required format']
            if any(signal in param_desc.lower() for signal in format_signals):
                issues.append({
                    "severity": "warning",
                    "issue": f"Parameter '{param_name}' description implies strict format",
                    "location": f"Parameter: {param_name}",
                    "recommendation": "Accept flexible natural language input",
                })

        # Check overall tool description
        tool_desc = tool_def.get("description", "")
        if any(kw in tool_desc.lower() for kw in ['must be', 'format:', 'exactly', 'json']):
            issues.append({
                "severity": "suggestion",
                "issue": "Tool description implies strict input format",
                "location": "Tool description",
                "recommendation": "Soften description to invite natural language input",
            })

        # Check for many required parameters
        if len(required) > 5:
            issues.append({
                "severity": "warning",
                "issue": f"Tool has {len(required)} required parameters",
                "location": "Input schema",
                "recommendation": "Consider consolidating into fewer natural language fields",
            })

        # Add notice about partial assessment
        if not issues:
            issues.append({
                "severity": "suggestion",
                "issue": "Definition-only analysis: code not available",
                "location": "Assessment scope",
                "recommendation": "Full validation requires source code access",
            })

        return issues

    @mcp_tool(
        name="validate_external_mcp_tool",
        description="Validate an external MCP server's tool using its published definition. "
                    "Use this for third-party servers where source code isn't available.",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _validate_external_mcp_tool(
        self,
        tool_definition: Dict[str, Any],
        server_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Validate an external MCP tool using only its definition.

        This provides partial assessment when source code is not available.
        Useful for evaluating third-party MCP servers before installation.

        Args:
            tool_definition: The tool's MCP schema (from tools/list response)
            server_name: Optional server name for reporting

        Returns:
            Partial validation results with clear flagging
        """
        tool_name = tool_definition.get("name", "unknown")
        server = server_name or "external"

        issues = self._analyze_definition_only(tool_definition, server, tool_name)

        compliant = all(i["severity"] != "critical" for i in issues)
        score = max(0, 100 - sum(
            30 if i["severity"] == "critical" else
            15 if i["severity"] == "warning" else 5
            for i in issues
        ))

        return {
            "status": "success",
            "server_name": server,
            "tool_name": tool_name,
            "analysis_mode": "definition_only",
            "partial_assessment": True,
            "partial_reason": "Source code not available - analysis based on published schema only",
            "compliant": compliant,
            "compliance_score": score,
            "issues_count": len(issues),
            "issues": issues,
            "limitations": [
                "Cannot detect regex parsing patterns",
                "Cannot detect JSON parsing of input",
                "Cannot detect internal LLM interpretation usage",
                "Cannot verify implementation matches definition",
            ],
        }

    @mcp_tool(
        name="audit_external_mcp_server",
        description="Audit an external MCP server using its published tool definitions. "
                    "Connects to the server and validates all discovered tools.",
        annotations=ANNOTATIONS_READ_ONLY,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _audit_external_mcp_server(
        self,
        instance_id: Optional[int] = None,
        server_url: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Audit an external MCP server by connecting and fetching its tool definitions.

        Args:
            instance_id: MCP server instance ID (for installed servers)
            server_url: Direct URL to MCP server (alternative to instance_id)

        Returns:
            Audit results with partial assessment flagging
        """
        if not instance_id and not server_url:
            return {"status": "error", "error": "Either instance_id or server_url required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool

            tools_to_validate = []
            server_name = "external"

            if instance_id:
                # Get tools from installed server instance
                instance = db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == instance_id
                ).first()

                if not instance:
                    return {"status": "error", "error": f"Instance {instance_id} not found"}

                definition = db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == instance.definition_id
                ).first()

                server_name = definition.display_name if definition else f"instance-{instance_id}"

                # Get discovered tools
                discovered = db.query(MCPDiscoveredTool).filter(
                    MCPDiscoveredTool.server_instance_id == instance_id
                ).all()

                for tool in discovered:
                    tools_to_validate.append({
                        "name": tool.tool_name,
                        "description": tool.description,
                        "inputSchema": tool.parameters_schema or {},
                    })

            elif server_url:
                # For direct URL, would need to connect and fetch
                # For now, return guidance
                return {
                    "status": "not_implemented",
                    "message": "Direct URL connection not yet implemented. "
                               "Install the server first, then audit by instance_id.",
                    "server_url": server_url,
                }

            if not tools_to_validate:
                return {
                    "status": "no_tools",
                    "server_name": server_name,
                    "message": "No discovered tools found. Run tool discovery first.",
                }

            # Validate each tool
            results = []
            total_score = 0
            critical_count = 0

            for tool_def in tools_to_validate:
                validation = await self._validate_external_mcp_tool(
                    tool_definition=tool_def,
                    server_name=server_name,
                )

                if validation.get("status") == "success":
                    results.append({
                        "tool_name": tool_def["name"],
                        "compliant": validation["compliant"],
                        "score": validation["compliance_score"],
                        "issues": validation["issues"],
                    })
                    total_score += validation["compliance_score"]

                    for issue in validation.get("issues", []):
                        if issue["severity"] == "critical":
                            critical_count += 1

            overall_score = total_score // len(results) if results else 0

            return {
                "status": "success",
                "server_name": server_name,
                "instance_id": instance_id,
                "analysis_mode": "definition_only",
                "partial_assessment": True,
                "partial_reason": "External server - analysis based on published schemas only",
                "tools_audited": len(results),
                "overall_compliance_score": overall_score,
                "compliant_tools": sum(1 for r in results if r["compliant"]),
                "critical_issues": critical_count,
                "tool_results": results,
                "limitations": [
                    "Cannot detect implementation anti-patterns",
                    "Cannot verify tools follow their own definitions",
                    "Full validation requires source code access",
                ],
            }

        except Exception as e:
            logger.exception(f"Error auditing external server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # COST TOOLS
    # =========================================================================

    @mcp_tool(
        name="cost_status",
        description="Get platform cost status, breakdown by modality/provider, budget alerts, and anomaly detection",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _cost_status(
        self,
        time_range: str = "24h",
        include_breakdown: bool = True,
        include_anomalies: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get platform cost status and anomaly detection.

        Args:
            time_range: Time window for analysis ("24h", "7d", "30d")
            include_breakdown: Include detailed cost breakdown by modality/provider
            include_anomalies: Include anomaly detection analysis

        Returns:
            - Total costs by modality (LLM, embedding, TTS, etc.)
            - Cost breakdown by provider
            - Budget utilization status
            - Anomaly warnings (unusual spending patterns)
            - Records with unknown pricing
        """
        from modules.services.unified_cost_service import UnifiedCostService
        from modules.services.dashboard_costs_service import DashboardCostsService
        from modules.services.metrics import CostMetricsCollector
        from modules.models import UnifiedCostRecord, EcosystemBudget
        from modules.utils import parse_time_range, utcnow

        db = self._get_db_session()
        try:
            result = {
                "status": "success",
                "time_range": time_range,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }

            # Get cost summary using DashboardCostsService
            costs_service = DashboardCostsService(db)
            try:
                scope = "ecosystem" if ecosystem_id else "platform"
                costs = costs_service.get_costs(
                    scope=scope,
                    ecosystem_id=ecosystem_id,
                    time_range=time_range,
                )
                result["costs"] = {
                    "total_known_usd": costs.get("known_cost_usd", 0.0),
                    "total_cost_usd": costs.get("total_cost", 0.0),
                    "by_provider": costs.get("cost_by_provider", {}),
                    "by_ecosystem": costs.get("cost_by_ecosystem", {}) if not ecosystem_id else {},
                    "by_agent": costs.get("cost_by_agent", {}),
                    "unknown_cost_count": costs.get("unknown_cost_count", 0),
                    "unknown_units_by_type": costs.get("unknown_units_by_type", {}),
                }
            except Exception as e:
                logger.warning(f"Could not get cost summary: {e}")
                result["costs"] = {"error": str(e)}

            if include_breakdown:
                # Get extended token metrics
                try:
                    scope = "ecosystem" if ecosystem_id else "platform"
                    extended_tokens = costs_service.get_extended_token_metrics(
                        scope=scope,
                        ecosystem_id=ecosystem_id,
                        time_range=time_range,
                    )
                    result["extended_tokens"] = {
                        "reasoning_tokens": extended_tokens.get("reasoning_tokens", 0),
                        "cache_read_tokens": extended_tokens.get("cache_read_tokens", 0),
                        "cache_creation_tokens": extended_tokens.get("cache_creation_tokens", 0),
                        "retry_tokens": extended_tokens.get("retry_tokens", 0),
                        "context_tokens_avg": extended_tokens.get("context_tokens_avg", 0),
                        "context_tokens_max": extended_tokens.get("context_tokens_max", 0),
                        "cache_hit_ratio": extended_tokens.get("cache_hit_ratio", 0),
                        "retry_waste_ratio": extended_tokens.get("retry_waste_ratio", 0),
                    }
                except Exception as e:
                    logger.warning(f"Could not get extended token metrics: {e}")
                    result["extended_tokens"] = {"error": str(e)}

                # Get modality breakdown from CostMetricsCollector
                try:
                    cost_metrics = CostMetricsCollector(db).collect(time_range=time_range)
                    result["modality_breakdown"] = {
                        "by_modality": cost_metrics.get("cost_by_modality", {}),
                        "pricing_known": cost_metrics.get("pricing_known", 0),
                        "pricing_unknown": cost_metrics.get("pricing_unknown", 0),
                        "pricing_estimated": cost_metrics.get("pricing_estimated", 0),
                        "cache_hit_rate": cost_metrics.get("cache_hit_rate", 0),
                    }
                except Exception as e:
                    logger.warning(f"Could not get modality breakdown: {e}")
                    result["modality_breakdown"] = {"error": str(e)}

            # Budget utilization
            try:
                budget_query = db.query(EcosystemBudget).filter(
                    EcosystemBudget.enabled == True  # noqa: E712
                )
                if ecosystem_id:
                    budget_query = budget_query.filter(EcosystemBudget.ecosystem_id == ecosystem_id)

                active_budgets = budget_query.all()
                budget_alerts = []
                for budget in active_budgets:
                    if budget.daily_limit_usd and budget.daily_limit_usd > 0:
                        spent = float(budget.daily_spent_usd or 0)
                        limit = float(budget.daily_limit_usd)
                        utilization = spent / limit
                        if utilization >= 0.95:
                            budget_alerts.append({
                                "ecosystem_id": budget.ecosystem_id,
                                "severity": "critical",
                                "message": f"Budget 95%+ utilized ({utilization*100:.1f}%)",
                                "utilization": round(utilization, 4),
                                "spent": round(spent, 4),
                                "limit": round(limit, 4),
                            })
                        elif utilization >= 0.80:
                            budget_alerts.append({
                                "ecosystem_id": budget.ecosystem_id,
                                "severity": "warning",
                                "message": f"Budget 80%+ utilized ({utilization*100:.1f}%)",
                                "utilization": round(utilization, 4),
                                "spent": round(spent, 4),
                                "limit": round(limit, 4),
                            })

                result["budget"] = {
                    "active_budgets": len(active_budgets),
                    "alerts": budget_alerts,
                }
            except Exception as e:
                logger.warning(f"Could not get budget status: {e}")
                result["budget"] = {"error": str(e)}

            if include_anomalies:
                # Simple anomaly detection: compare recent spending to baseline
                try:
                    window = parse_time_range(time_range)
                    recent_start = utcnow() - window
                    baseline_start = recent_start - window  # Previous period

                    # Recent period cost
                    recent_cost = db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                        UnifiedCostRecord.created_at >= recent_start,
                        UnifiedCostRecord.cost_usd.isnot(None),
                    ).scalar() or 0

                    # Baseline period cost
                    baseline_cost = db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                        UnifiedCostRecord.created_at >= baseline_start,
                        UnifiedCostRecord.created_at < recent_start,
                        UnifiedCostRecord.cost_usd.isnot(None),
                    ).scalar() or 0

                    anomalies = []
                    if baseline_cost > 0:
                        velocity_ratio = float(recent_cost) / float(baseline_cost)
                        if velocity_ratio >= 5.0:
                            anomalies.append({
                                "type": "cost_velocity_spike",
                                "severity": "critical",
                                "message": f"Spending {velocity_ratio:.1f}x higher than previous period",
                                "velocity_ratio": round(velocity_ratio, 2),
                                "recent_cost": round(float(recent_cost), 4),
                                "baseline_cost": round(float(baseline_cost), 4),
                            })
                        elif velocity_ratio >= 2.0:
                            anomalies.append({
                                "type": "cost_velocity_elevated",
                                "severity": "warning",
                                "message": f"Spending {velocity_ratio:.1f}x higher than previous period",
                                "velocity_ratio": round(velocity_ratio, 2),
                                "recent_cost": round(float(recent_cost), 4),
                                "baseline_cost": round(float(baseline_cost), 4),
                            })

                    # Check for unknown pricing gaps
                    unknown_count = db.query(func.count(UnifiedCostRecord.id)).filter(
                        UnifiedCostRecord.created_at >= recent_start,
                        UnifiedCostRecord.pricing_status == "unknown",
                    ).scalar() or 0

                    total_count = db.query(func.count(UnifiedCostRecord.id)).filter(
                        UnifiedCostRecord.created_at >= recent_start,
                    ).scalar() or 0

                    if total_count > 0:
                        unknown_ratio = unknown_count / total_count
                        if unknown_ratio > 0.10:
                            anomalies.append({
                                "type": "pricing_gap",
                                "severity": "warning",
                                "message": f"{unknown_ratio*100:.1f}% of records have unknown pricing",
                                "unknown_count": unknown_count,
                                "total_count": total_count,
                                "unknown_ratio": round(unknown_ratio, 4),
                            })

                    result["anomalies"] = anomalies

                except Exception as e:
                    logger.warning(f"Could not detect cost anomalies: {e}")
                    result["anomalies"] = {"error": str(e)}

            return result

        except Exception as e:
            logger.exception(f"Error in cost_status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ------------------------------------------------------------------
    # GenAI Observability (OTel semantic conventions)
    # ------------------------------------------------------------------

    @mcp_tool(
        name="get_genai_metrics",
        description=(
            "Get GenAI observability metrics following OpenTelemetry semantic conventions. "
            "Returns token usage by provider/model, cost attribution by agent, latency stats, "
            "using gen_ai.* naming for interoperability with Datadog/Langfuse/Honeycomb."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _get_genai_metrics(
        self,
        ecosystem_id: Optional[int] = None,
        time_range: str = "7d",
    ) -> Dict[str, Any]:
        """
        Get GenAI observability metrics following OpenTelemetry semantic conventions.

        Args:
            ecosystem_id: Filter to a specific ecosystem (optional; platform-wide if omitted)
            time_range: Time window — "7d", "30d", or "90d"

        Returns:
            Dict with summary, by_model, by_agent usage in OTel GenAI semconv format.
        """
        from modules.database import SessionLocal
        from modules.services.dashboard_costs_service import DashboardCostsService
        from modules.models import Message, Conversation, Agent, Ecosystem
        from sqlalchemy import func, Float, cast

        db = SessionLocal()
        try:
            range_mapping = {"7d": 7, "30d": 30, "90d": 90}
            days = range_mapping.get(time_range, 7)
            start_time = datetime.now(timezone.utc) - timedelta(days=days)
            scope = "ecosystem" if ecosystem_id else "platform"

            # Cost data
            cost_service = DashboardCostsService(db)
            costs = cost_service.get_costs(
                scope=scope,
                ecosystem_id=ecosystem_id,
                time_range=time_range,
            )

            # Token usage by provider/model
            token_q = (
                db.query(
                    func.coalesce(Message.provider_used, "unknown").label("provider"),
                    func.coalesce(Message.model_used, "unknown").label("model"),
                    func.sum(func.coalesce(Message.input_tokens, cast(Message.tokens_used * 0.7, Float))).label("input_tokens"),
                    func.sum(func.coalesce(Message.output_tokens, cast(Message.tokens_used * 0.3, Float))).label("output_tokens"),
                    func.count(Message.id).label("request_count"),
                    func.avg(Message.response_time_ms).label("avg_latency_ms"),
                )
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(Message.created_at >= start_time, Message.tokens_used.isnot(None), Message.tokens_used > 0)
            )
            if ecosystem_id:
                token_q = token_q.filter(Conversation.ecosystem_id == ecosystem_id)
            token_rows = token_q.group_by(Message.provider_used, Message.model_used).all()

            by_model = []
            for r in token_rows:
                inp = int(r.input_tokens or 0)
                out = int(r.output_tokens or 0)
                by_model.append({
                    "gen_ai.system": r.provider,
                    "gen_ai.request.model": r.model,
                    "gen_ai.usage.input_tokens": inp,
                    "gen_ai.usage.output_tokens": out,
                    "gen_ai.usage.total_tokens": inp + out,
                    "laborforge.request_count": int(r.request_count or 0),
                    "laborforge.avg_latency_ms": round(float(r.avg_latency_ms or 0), 2),
                })

            # Agent-level usage
            agent_q = (
                db.query(
                    Agent.slug.label("slug"),
                    Agent.name.label("name"),
                    func.sum(func.coalesce(Message.input_tokens, cast(Message.tokens_used * 0.7, Float))).label("input_tokens"),
                    func.sum(func.coalesce(Message.output_tokens, cast(Message.tokens_used * 0.3, Float))).label("output_tokens"),
                    func.count(Message.id).label("msg_count"),
                    func.count(func.distinct(Conversation.id)).label("conv_count"),
                )
                .join(Conversation, Message.conversation_id == Conversation.id)
                .join(Agent, Conversation.agent_id == Agent.id)
                .filter(Message.created_at >= start_time, Message.tokens_used.isnot(None), Message.tokens_used > 0, Conversation.agent_id.isnot(None))
            )
            if ecosystem_id:
                agent_q = agent_q.filter(Conversation.ecosystem_id == ecosystem_id)
            agent_rows = agent_q.group_by(Agent.slug, Agent.name).all()

            by_agent = []
            for r in agent_rows:
                inp = int(r.input_tokens or 0)
                out = int(r.output_tokens or 0)
                by_agent.append({
                    "laborforge.agent_slug": r.slug,
                    "laborforge.agent_name": r.name,
                    "gen_ai.usage.input_tokens": inp,
                    "gen_ai.usage.output_tokens": out,
                    "gen_ai.usage.total_tokens": inp + out,
                    "laborforge.message_count": int(r.msg_count or 0),
                    "laborforge.conversation_count": int(r.conv_count or 0),
                    "laborforge.cost_usd": round(costs.get("cost_by_agent", {}).get(r.slug, 0.0), 4),
                })

            return {
                "status": "success",
                "summary": {
                    "gen_ai.usage.total_cost_usd": costs.get("known_cost_usd", 0),
                    "laborforge.unknown_cost_count": costs.get("unknown_cost_count", 0),
                    "laborforge.time_range": time_range,
                    "laborforge.scope": scope,
                },
                "by_provider": {
                    provider: {"gen_ai.system": provider, "laborforge.cost_usd": cost}
                    for provider, cost in costs.get("cost_by_provider", {}).items()
                },
                "by_model": by_model,
                "by_agent": sorted(by_agent, key=lambda x: x["gen_ai.usage.total_tokens"], reverse=True)[:20],
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as e:
            logger.exception(f"Error in get_genai_metrics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()


    # ==================================================================
    # Plan reconstruction — multi-agent authoring initiative, Phase 4
    # ==================================================================

    @mcp_tool(
        name="reconstruct_plan_from_conversation",
        title="Reconstruct Conversation Plan",
        description=(
            "Walk a multi-agent conversation post-hoc and emit a structured "
            "plan: supervisor routing decisions, skill executions, and "
            "workflow node traces in chronological order. Pure SQL — no "
            "LLM inference. Use this to answer 'what happened and why' "
            "after a complex multi-agent run."
        ),
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _reconstruct_plan_from_conversation(
        self,
        conversation_id: int,
        include_workflow_nodes: bool = True,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "error": "conversation_id is required"}

        from modules.services.plan_reconstruction_service import (
            PlanReconstructionService,
        )

        db = self._get_db_session()
        try:
            svc = PlanReconstructionService(db=db)
            plan = svc.reconstruct(
                conversation_id=conversation_id,
                include_workflow_nodes=include_workflow_nodes,
            )
            if "error" in plan:
                return {"status": "error", "error": plan["error"], "plan": plan}
            return {"status": "success", "plan": plan}
        except Exception as e:
            logger.exception("reconstruct_plan_from_conversation failed: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()


    # =========================================================================
    # AGENT SELF-SERVE TESTING TOOLS (Phase 5 of TESTING_LAUNCH_PLAN.md)
    #
    # Tools below let platform agents verify their own correctness without
    # operator intervention. Each is a thin wrapper over an existing
    # mechanism (alembic API, RLS probe, etc) packaged as a structured
    # MCP response.
    # =========================================================================

    @mcp_tool(
        name="validate_migration",
        description=(
            "Validate the Alembic migration chain: single head, single base, "
            "unique revision IDs, every revision points at a real predecessor, "
            "every revision module imports cleanly. Returns structured findings "
            "with one entry per failed check. Agents writing migrations call "
            "this before deploy to surface multi-head conditions early."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _validate_migration(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run the chain-integrity checks from tests/unit/test_alembic_chain_integrity.py
        as an agent-callable tool. No DB connection required.

        Returns:
            {
              "status": "healthy" | "unhealthy" | "error",
              "checks": [{"name": str, "passed": bool, "detail": str}, ...],
              "summary": {"passed": int, "failed": int, "total_revisions": int},
              "issues": [str, ...],  # only on unhealthy
            }
        """
        import importlib.util
        from pathlib import Path as _Path

        from alembic.config import Config as _AlembicConfig
        from alembic.script import ScriptDirectory as _ScriptDirectory

        try:
            cfg = _AlembicConfig(
                str(_Path(__file__).resolve().parents[3] / "alembic.ini")
            )
            script = _ScriptDirectory.from_config(cfg)
        except Exception as exc:
            return {
                "status": "error",
                "error": f"Could not load alembic config: {exc}",
            }

        checks: List[Dict[str, Any]] = []
        issues: List[str] = []

        # 1. Single head
        try:
            heads = script.get_heads()
            ok = len(heads) == 1
            checks.append({
                "name": "single_head",
                "passed": ok,
                "detail": (
                    "exactly one head revision"
                    if ok
                    else f"expected 1 head, got {len(heads)}: {heads}"
                ),
            })
            if not ok:
                issues.append(
                    "Multi-head condition detected — likely two branches added "
                    "migrations independently. Resolve with `alembic merge`."
                )
        except Exception as exc:
            checks.append({"name": "single_head", "passed": False, "detail": str(exc)})

        # 2. Single base
        try:
            bases = script.get_bases()
            ok = len(bases) == 1
            checks.append({
                "name": "single_base",
                "passed": ok,
                "detail": (
                    "exactly one base revision"
                    if ok
                    else f"expected 1 base, got {len(bases)}: {bases}"
                ),
            })
            if not ok:
                issues.append("Multiple base revisions — chain forked at root.")
        except Exception as exc:
            checks.append({"name": "single_base", "passed": False, "detail": str(exc)})

        # 3. Unique revision IDs
        try:
            seen: Dict[str, str] = {}
            duplicates: List[str] = []
            for rev in script.walk_revisions():
                if rev.revision in seen:
                    duplicates.append(rev.revision)
                seen[rev.revision] = rev.path
            ok = not duplicates
            checks.append({
                "name": "unique_revision_ids",
                "passed": ok,
                "detail": (
                    f"all {len(seen)} revision IDs unique"
                    if ok
                    else f"duplicate IDs: {duplicates}"
                ),
            })
            if not ok:
                issues.append(f"Duplicate revision IDs: {duplicates}")
        except Exception as exc:
            checks.append({"name": "unique_revision_ids", "passed": False, "detail": str(exc)})

        # 4. Every down_revision resolves
        try:
            all_ids = {rev.revision for rev in script.walk_revisions()}
            broken: List[Tuple[str, object]] = []
            for rev in script.walk_revisions():
                down = rev.down_revision
                if down is None:
                    continue
                targets = down if isinstance(down, tuple) else (down,)
                for target in targets:
                    if target not in all_ids:
                        broken.append((rev.revision, target))
            ok = not broken
            checks.append({
                "name": "down_revisions_resolve",
                "passed": ok,
                "detail": (
                    "every down_revision points at a real predecessor"
                    if ok
                    else f"unresolved predecessors: {broken[:5]}"
                    + (f" and {len(broken) - 5} more" if len(broken) > 5 else "")
                ),
            })
            if not ok:
                issues.append(
                    f"{len(broken)} revisions point at missing predecessors — "
                    "a predecessor was renamed or deleted without updating down_revision."
                )
        except Exception as exc:
            checks.append({
                "name": "down_revisions_resolve",
                "passed": False,
                "detail": str(exc),
            })

        # 5. Every revision module imports
        try:
            failures: List[Tuple[str, str]] = []
            for rev in script.walk_revisions():
                path = _Path(rev.path)
                spec = importlib.util.spec_from_file_location(
                    f"_validate_migration_{rev.revision}", path,
                )
                if spec is None or spec.loader is None:
                    failures.append((rev.revision, "no loader"))
                    continue
                module = importlib.util.module_from_spec(spec)
                try:
                    spec.loader.exec_module(module)
                except Exception as exc:
                    failures.append((rev.revision, f"{type(exc).__name__}: {exc}"))
            ok = not failures
            checks.append({
                "name": "revision_modules_import",
                "passed": ok,
                "detail": (
                    "all revision modules load"
                    if ok
                    else f"{len(failures)} failed: {failures[:3]}"
                ),
            })
            if not ok:
                issues.append(
                    f"{len(failures)} revision file(s) failed to import — would "
                    "block `alembic upgrade head` at next deploy."
                )
        except Exception as exc:
            checks.append({
                "name": "revision_modules_import",
                "passed": False,
                "detail": str(exc),
            })

        passed = sum(1 for c in checks if c["passed"])
        failed = sum(1 for c in checks if not c["passed"])
        total_revisions = sum(1 for _ in script.walk_revisions())

        return {
            "status": "healthy" if failed == 0 else "unhealthy",
            "checks": checks,
            "summary": {
                "passed": passed,
                "failed": failed,
                "total_revisions": total_revisions,
            },
            "issues": issues,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


    @mcp_tool(
        name="validate_rls_role",
        description=(
            "Probe the current Postgres connection: does the role bypass "
            "RLS? Returns the role name, the bypass verdict, and a "
            "remediation hint. Agents triaging memory-system issues call "
            "this before assuming RLS is enforcing tenant isolation."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _validate_rls_role(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Probe pg_roles for the current_user's BYPASSRLS / SUPERUSER flags.

        BYPASSRLS roles silently see across tenants — RLS policies are
        evaluated but bypassed. This means tests that pass against a
        BYPASSRLS role prove nothing about isolation.

        Returns:
            {
              "status": "strict" | "permissive" | "error",
              "role": str,
              "bypasses_rls": bool,
              "is_superuser": bool,
              "detail": str,
              "recommendation": str,
            }
        """
        db = self._get_db_session()
        try:
            row = db.execute(
                text(
                    "SELECT current_user AS role, "
                    "rolsuper AS is_superuser, "
                    "rolbypassrls AS bypasses_rls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            ).fetchone()

            if row is None:
                return {
                    "status": "error",
                    "error": (
                        "Could not resolve current_user against pg_roles — "
                        "the connection may be using a role that doesn't "
                        "exist in pg_roles (unusual)."
                    ),
                }

            role = row.role
            is_superuser = bool(row.is_superuser)
            bypasses_rls = bool(row.bypasses_rls or is_superuser)

            if bypasses_rls:
                recommendation = (
                    "This role bypasses RLS. Production must NOT use a "
                    "BYPASSRLS / superuser role for request-path queries. "
                    "Configure DATABASE_URL to use `laborforge_app` (per "
                    "docker/initdb/01-rls-roles.sh). The admin role "
                    "(`laborforge_admin`) is OK for migrations and "
                    "cross-tenant reconciliation, but never for request paths."
                )
            else:
                recommendation = (
                    "Role is RLS-enforced. Tenant isolation policies "
                    "actually apply. Continue as normal."
                )

            return {
                "status": "permissive" if bypasses_rls else "strict",
                "role": role,
                "bypasses_rls": bypasses_rls,
                "is_superuser": is_superuser,
                "detail": (
                    f"role={role}, rolsuper={is_superuser}, "
                    f"rolbypassrls={row.bypasses_rls}"
                ),
                "recommendation": recommendation,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as exc:
            logger.exception("validate_rls_role failed: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()


    @mcp_tool(
        name="audit_credential_proxy",
        description=(
            "Audit the SECRETS_PROVIDER=http credential model: verify that "
            "the calling process (typically an MCP sidecar) doesn't hold "
            "APP_SECRET, that the /api/internal/credentials/secret endpoint "
            "rejects unauthenticated requests, and that the canonical "
            "INTERNAL_SERVICE_JWT_SECRET is configured. Returns structured "
            "findings — agents call this to confirm the credential model "
            "is intact in their runtime environment."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _audit_credential_proxy(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Runtime audit of the credential model contract.

        Per docs/architecture/CREDENTIAL_ARCHITECTURE.md, the contract is:
          1. Only `api` + workers hold APP_SECRET (the encryption-at-rest
             KDF input). Every other container — MCP sidecars, voice
             workers, livekit agents — must NOT have APP_SECRET set.
          2. Those containers use SECRETS_PROVIDER=http and authenticate
             to /api/internal/credentials/secret with a JWT signed by
             INTERNAL_SERVICE_JWT_SECRET.
          3. The endpoint rejects unauthenticated / forged tokens with 401.

        Returns:
            {
              "status": "compliant" | "non_compliant" | "error",
              "checks": [{"name", "passed", "detail"}, ...],
              "issues": [str, ...],
              "summary": {"passed": int, "failed": int},
            }
        """
        import os as _os

        checks: List[Dict[str, Any]] = []
        issues: List[str] = []

        # 1. This process should not hold APP_SECRET unless it's the api or worker.
        # The diagnostics MCP server runs in its own container and must NOT have it.
        # If the env var is set here, the credential model has drifted.
        server_role = _os.environ.get("MCP_SERVER", "diagnostics")
        privileged_roles = ("api", "celery-worker", "worker", "celery-beat")
        has_app_secret = bool(_os.environ.get("APP_SECRET"))

        if server_role in privileged_roles:
            checks.append({
                "name": "app_secret_in_privileged_role",
                "passed": has_app_secret,
                "detail": (
                    f"role={server_role!r}; APP_SECRET expected, "
                    f"present={has_app_secret}"
                ),
            })
            if not has_app_secret:
                issues.append(
                    f"role={server_role!r} should hold APP_SECRET but doesn't"
                )
        else:
            checks.append({
                "name": "app_secret_isolated_from_sidecar",
                "passed": not has_app_secret,
                "detail": (
                    f"role={server_role!r}; APP_SECRET must NOT be set, "
                    f"present={has_app_secret}"
                ),
            })
            if has_app_secret:
                issues.append(
                    f"role={server_role!r} holds APP_SECRET — credential "
                    "model violated. Sidecars must use SECRETS_PROVIDER=http "
                    "and never see the master encryption key."
                )

        # 2. INTERNAL_SERVICE_JWT_SECRET (canonical) or VOICE_SIDECAR_JWT_SECRET
        # (legacy alias) must be configured if this container ever needs to
        # call the credential proxy.
        canonical = _os.environ.get("INTERNAL_SERVICE_JWT_SECRET")
        legacy = _os.environ.get("VOICE_SIDECAR_JWT_SECRET")
        has_jwt_secret = bool(canonical or legacy)
        checks.append({
            "name": "internal_jwt_secret_configured",
            "passed": has_jwt_secret,
            "detail": (
                "INTERNAL_SERVICE_JWT_SECRET set"
                if canonical
                else "only VOICE_SIDECAR_JWT_SECRET set (legacy alias — migrate)"
                if legacy
                else "neither INTERNAL_SERVICE_JWT_SECRET nor "
                "VOICE_SIDECAR_JWT_SECRET set"
            ),
        })
        if not has_jwt_secret:
            issues.append(
                "No internal-service JWT secret configured. Calls to "
                "/api/internal/credentials/secret will be unauthorizable."
            )
        elif legacy and not canonical:
            issues.append(
                "Only the legacy VOICE_SIDECAR_JWT_SECRET alias is set. "
                "Migrate to INTERNAL_SERVICE_JWT_SECRET; the alias will "
                "be removed in a future release."
            )

        # 3. Trust-domain separation: APP_SECRET, AUTH_SECRET, and
        # INTERNAL_SERVICE_JWT_SECRET should each have distinct values
        # in production. (In dev they may collide with placeholders.)
        auth_secret = _os.environ.get("AUTH_SECRET")
        app_secret_val = _os.environ.get("APP_SECRET")
        internal_jwt_val = canonical
        environment = _os.environ.get("ENVIRONMENT", "development").lower()

        if environment == "production":
            distinct = (
                app_secret_val is not None
                and auth_secret is not None
                and internal_jwt_val is not None
                and len({app_secret_val, auth_secret, internal_jwt_val}) == 3
            )
            checks.append({
                "name": "trust_domains_distinct_in_production",
                "passed": distinct,
                "detail": (
                    "APP_SECRET / AUTH_SECRET / INTERNAL_SERVICE_JWT_SECRET "
                    "have distinct values"
                    if distinct
                    else "trust-domain values overlap or missing — "
                    "must each be independently generated in production"
                ),
            })
            if not distinct:
                issues.append(
                    "Trust-domain split violated: APP_SECRET (encryption), "
                    "AUTH_SECRET (user JWT), and INTERNAL_SERVICE_JWT_SECRET "
                    "(service JWT) must have distinct values in production."
                )

        # 4. Live probe: hit the credential proxy with no auth, expect 401.
        # This proves the endpoint is reachable AND that auth is enforced.
        import asyncio as _asyncio
        api_base = _os.environ.get(
            "PLATFORM_INTERNAL_API_URL", "http://api:8000"
        )
        proxy_check_detail = "skipped"
        proxy_check_ok: Optional[bool] = None
        try:
            import aiohttp as _aiohttp

            timeout = _aiohttp.ClientTimeout(total=5)
            async with _aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(
                    f"{api_base}/api/internal/credentials/secret",
                    params={"key": "api:probe:k", "ecosystem_id": 1},
                ) as resp:
                    if resp.status == 401:
                        proxy_check_ok = True
                        proxy_check_detail = "endpoint rejected unauthenticated request with 401"
                    else:
                        proxy_check_ok = False
                        proxy_check_detail = (
                            f"endpoint returned {resp.status} for "
                            "unauthenticated request — expected 401"
                        )
        except _asyncio.TimeoutError:
            proxy_check_ok = None
            proxy_check_detail = (
                f"timed out probing {api_base} — endpoint may not be reachable "
                "from this container"
            )
        except Exception as exc:
            proxy_check_ok = None
            proxy_check_detail = (
                f"could not probe {api_base}: {type(exc).__name__}: {exc}"
            )

        if proxy_check_ok is not None:
            checks.append({
                "name": "credential_proxy_rejects_unauthenticated",
                "passed": proxy_check_ok,
                "detail": proxy_check_detail,
            })
            if not proxy_check_ok:
                issues.append(
                    "Credential proxy did not reject an unauthenticated "
                    "request — auth layer may be misconfigured."
                )

        passed = sum(1 for c in checks if c["passed"])
        failed = sum(1 for c in checks if not c["passed"])

        return {
            "status": "compliant" if failed == 0 else "non_compliant",
            "checks": checks,
            "issues": issues,
            "summary": {"passed": passed, "failed": failed},
            "environment": environment,
            "server_role": server_role,
            "api_base_probed": api_base,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


    @mcp_tool(
        name="coverage_for_change",
        description=(
            "Given a list of source file paths, return candidate test "
            "files that exercise them and the test IDs collected from "
            "those files. Heuristic: maps modules/foo/bar.py to "
            "tests/unit/foo/test_bar.py and friends, then runs pytest "
            "--collect-only on the candidates. Agents writing code use "
            "this to scope a targeted CI run instead of running everything."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _coverage_for_change(
        self,
        source_paths: List[str],
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Map source paths to candidate test files and collect test IDs.

        The mapping is heuristic — there's no proper coverage analysis
        without a coverage.py run. But for typical LaborForge module
        layouts (modules/<area>/<file>.py), the heuristic finds
        tests/unit/<area>/test_<file>.py and
        tests/integration/<area>/test_<file>.py with high precision.

        Returns:
            {
              "status": "success" | "error",
              "input_count": int,
              "mappings": [
                {
                  "source_path": str,
                  "candidate_test_files": [str, ...],
                  "test_ids": [str, ...],
                  "found_any_candidate": bool,
                }
              ],
              "summary": {
                "source_paths": int,
                "test_files_found": int,
                "test_ids_collected": int,
                "sources_with_no_tests": int,
              },
            }
        """
        from pathlib import Path as _Path

        if not isinstance(source_paths, list) or not source_paths:
            return {
                "status": "error",
                "error": "source_paths must be a non-empty list of strings",
            }

        project_root = _Path("/app")  # docker mount point
        mappings: List[Dict[str, Any]] = []
        all_candidate_files: List[str] = []

        for src in source_paths:
            src_path = _Path(src)
            candidates = self._candidate_test_files_for(src_path, project_root)
            existing = [c for c in candidates if (project_root / c).is_file()]
            all_candidate_files.extend(existing)
            mappings.append({
                "source_path": str(src),
                "candidate_test_files": existing,
                "found_any_candidate": bool(existing),
            })

        # Collect test IDs from all candidate files in one pytest call.
        test_ids_by_file: Dict[str, List[str]] = {f: [] for f in all_candidate_files}
        if all_candidate_files:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pytest",
                    "--collect-only",
                    "-q",
                    "--no-header",
                    *all_candidate_files,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(project_root),
                )
                stdout, _stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=60
                )
                # Each line is either a test ID (path::Test::test_x) or a summary.
                for raw in stdout.decode().splitlines():
                    line = raw.strip()
                    if not line or line.startswith("==") or " " in line:
                        # Skip blanks, headers, and summary lines (which
                        # contain spaces — test IDs don't).
                        continue
                    if "::" not in line:
                        continue
                    file_part = line.split("::", 1)[0]
                    if file_part in test_ids_by_file:
                        test_ids_by_file[file_part].append(line)
            except asyncio.TimeoutError:
                pass
            except Exception as exc:
                logger.warning(
                    "coverage_for_change: pytest --collect-only failed: %s", exc
                )

        # Hydrate per-mapping test_ids from the collected map.
        for mapping in mappings:
            mapping["test_ids"] = [
                tid
                for tf in mapping["candidate_test_files"]
                for tid in test_ids_by_file.get(tf, [])
            ]

        sources_with_no_tests = sum(
            1 for m in mappings if not m["found_any_candidate"]
        )
        total_test_ids = sum(len(m["test_ids"]) for m in mappings)

        return {
            "status": "success",
            "input_count": len(source_paths),
            "mappings": mappings,
            "summary": {
                "source_paths": len(source_paths),
                "test_files_found": len(set(all_candidate_files)),
                "test_ids_collected": total_test_ids,
                "sources_with_no_tests": sources_with_no_tests,
            },
        }

    def _candidate_test_files_for(
        self, src_path: "Path", project_root: "Path"
    ) -> List[str]:
        """Heuristic mapping from source path to candidate test file paths.

        For modules/<rel>.py, produces:
          - tests/unit/<rel-dir>/test_<basename>.py
          - tests/integration/<rel-dir>/test_<basename>.py
          - tests/unit/test_<basename>.py (fallback for top-level modules/)

        For tests/<existing>, returns the path itself (self-reference).
        """
        from pathlib import Path as _Path

        # tests/foo.py -> just return it.
        if str(src_path).startswith("tests/") or str(src_path).startswith("tests\\"):
            return [str(src_path)]

        if not str(src_path).endswith(".py"):
            return []

        # modules/foo/bar.py -> rel = foo/bar
        parts = src_path.parts
        if not parts or parts[0] != "modules":
            return []

        rest = list(parts[1:])
        if not rest:
            return []
        # last part is the basename including ".py"
        basename = rest[-1][:-3]  # drop .py
        rel_dir = "/".join(rest[:-1])
        test_basename = f"test_{basename}.py"

        candidates: List[str] = []
        if rel_dir:
            candidates.append(f"tests/unit/{rel_dir}/{test_basename}")
            candidates.append(f"tests/integration/{rel_dir}/{test_basename}")
        candidates.append(f"tests/unit/{test_basename}")
        return candidates


    @mcp_tool(
        name="test_generate",
        description=(
            "Scaffold a pytest test stub for a target module + function. "
            "Returns the suggested test path and the generated test source "
            "as a string. Does NOT write to disk by default — agents review "
            "the scaffold and decide whether to commit. Pass write=True to "
            "save the file (errors if the target already exists)."
        ),
    )
    async def _test_generate(
        self,
        module_path: str,
        function_name: str,
        write: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate a skeleton pytest test for a target function.

        Args:
            module_path: dotted import path, e.g. "modules.test_engine".
            function_name: function or method name within that module.
            write: when True, write the scaffold to the suggested path
                only if the file doesn't already exist. Default False.

        Returns:
            {
              "status": "success" | "exists" | "error",
              "module_path": str,
              "function_name": str,
              "suggested_test_path": str,
              "scaffold": str,        # the generated test source
              "wrote_to_disk": bool,
              "notes": List[str],
            }
        """
        import importlib
        import inspect
        from pathlib import Path as _Path

        notes: List[str] = []

        # 1. Resolve the module and function
        try:
            module = importlib.import_module(module_path)
        except Exception as exc:
            return {
                "status": "error",
                "error": f"Could not import {module_path!r}: {exc}",
            }

        target = getattr(module, function_name, None)
        if target is None:
            return {
                "status": "error",
                "error": (
                    f"{module_path!r} has no attribute {function_name!r}"
                ),
            }
        if not callable(target):
            return {
                "status": "error",
                "error": f"{module_path}.{function_name} is not callable",
            }

        # 2. Inspect signature
        try:
            sig = inspect.signature(target)
            params = [p for p in sig.parameters.values() if p.name != "self"]
        except (TypeError, ValueError) as exc:
            params = []
            notes.append(
                f"could not introspect signature ({exc}); scaffold will be generic"
            )

        is_async = inspect.iscoroutinefunction(target)

        # 3. Build a candidate test path under tests/unit/.
        # modules.foo.bar.baz_module -> tests/unit/foo/bar/test_baz_module.py
        parts = module_path.split(".")
        if parts and parts[0] == "modules":
            parts = parts[1:]
        if not parts:
            return {
                "status": "error",
                "error": "module_path resolved to an empty test path",
            }
        rel_dir = "/".join(parts[:-1])
        basename = parts[-1]
        rel_path = (
            f"tests/unit/{rel_dir}/test_{basename}.py"
            if rel_dir
            else f"tests/unit/test_{basename}.py"
        )

        # 4. Render the scaffold
        scaffold = self._render_test_scaffold(
            module_path=module_path,
            function_name=function_name,
            params=[p.name for p in params],
            is_async=is_async,
        )

        # 5. Optionally write
        wrote = False
        if write:
            target_path = _Path("/app") / rel_path
            if target_path.exists():
                return {
                    "status": "exists",
                    "module_path": module_path,
                    "function_name": function_name,
                    "suggested_test_path": rel_path,
                    "scaffold": scaffold,
                    "wrote_to_disk": False,
                    "notes": notes
                    + [f"file already exists at {rel_path}; no write performed"],
                }
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(scaffold, encoding="utf-8")
                wrote = True
            except Exception as exc:
                notes.append(f"write failed: {exc}")

        return {
            "status": "success",
            "module_path": module_path,
            "function_name": function_name,
            "suggested_test_path": rel_path,
            "scaffold": scaffold,
            "wrote_to_disk": wrote,
            "notes": notes,
        }

    def _render_test_scaffold(
        self,
        module_path: str,
        function_name: str,
        params: List[str],
        is_async: bool,
    ) -> str:
        """Render a pytest test scaffold as a string.

        The generated test:
          - Imports the target function
          - Has a single test stub named `test_<function_name>_<behavior>`
          - Uses `pytest.skip` initially so the file passes the suite —
            the author replaces the skip with a real assertion
          - Includes a TODO comment naming the responsibility

        The author still has to write the actual test behaviour; this
        is a structural scaffold, not a generator.
        """
        param_doc = ", ".join(params) if params else "(no parameters)"
        async_decorator = "@pytest.mark.asyncio\n" if is_async else ""
        async_kw = "async " if is_async else ""
        call_args = ", ".join(f"{p}=..." for p in params)
        body_call = (
            f"        result = {'await ' if is_async else ''}{function_name}({call_args})\n"
            f"        # TODO: replace pytest.skip with real assertions on `result`.\n"
            f"        pytest.skip(\n"
            f"            \"test_generate: scaffold only — author must implement assertions.\"\n"
            f"        )"
        )

        return (
            f'"""Scaffolded test for {module_path}.{function_name}.\n'
            f"\n"
            f"Generated by diagnostics MCP tool `test_generate`. Replace the\n"
            f"pytest.skip below with real assertions covering the expected\n"
            f"behaviour of {function_name}.\n"
            f"\n"
            f"Parameters: {param_doc}\n"
            f"\"\"\"\n"
            f"\n"
            f"from __future__ import annotations\n"
            f"\n"
            f"import pytest\n"
            f"\n"
            f"from {module_path} import {function_name}\n"
            f"\n"
            f"\n"
            f"{async_decorator}{async_kw}def test_{function_name}_behaves_as_documented():\n"
            f"{body_call}\n"
        )

