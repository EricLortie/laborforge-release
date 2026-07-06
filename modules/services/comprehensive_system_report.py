"""
Comprehensive System Report Service

Unified service for generating comprehensive system health, activity, and diagnostic reports.
This service combines and extends:
- TriageService (activity snapshots, errors)
- PlatformIntegrityService (30+ integrity checks)
- Admin MCP server stats (platform, RAG, tools, storage, workflows, email, MCP)
- Log analysis (error rates, patterns, trends)

Designed to be accessible from:
- Launcher CLI (remote production diagnostics)
- Admin MCP server (AI agent access)
- Dashboard API (UI access)

The report provides a complete technical readout of system state, capacity, and operations.
"""

from __future__ import annotations

import logging
import os
from modules.redis_url import resolve_redis_url
import platform
import socket
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, desc, and_, or_, text, case
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

class ReportSection(str, Enum):
    """Report sections that can be selectively included."""
    SUMMARY = "summary"
    INFRASTRUCTURE = "infrastructure"
    ENTITIES = "entities"
    ACTIVITY = "activity"
    ERRORS = "errors"
    TASKS = "tasks"
    WORKFLOWS = "workflows"
    MCP = "mcp"
    CONTENT = "content"
    INTEGRITY = "integrity"
    LOGS = "logs"
    CAPACITY = "capacity"
    RECOMMENDATIONS = "recommendations"


@dataclass
class HealthIndicator:
    """A single health indicator with status and details."""
    name: str
    status: str  # "healthy", "degraded", "critical", "unknown"
    value: Any = None
    threshold_warn: Any = None
    threshold_critical: Any = None
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ReportMetadata:
    """Metadata about the report generation."""
    generated_at: str
    generation_time_ms: int
    scope: str  # "platform" or "ecosystem"
    ecosystem_id: Optional[int]
    time_windows: Dict[str, str]  # e.g., {"1h": "...", "24h": "..."}
    hostname: str
    environment: str
    version: str


@dataclass
class SystemCapacity:
    """System capacity metrics."""
    database_connections: Dict[str, Any]
    redis_memory: Dict[str, Any]
    celery_workers: Dict[str, Any]
    storage_usage: Dict[str, Any]
    queue_depths: Dict[str, Any]


@dataclass
class ComprehensiveReport:
    """The complete comprehensive system report."""
    metadata: ReportMetadata
    overall_status: str  # "healthy", "degraded", "critical"
    health_score: float  # 0-100
    health_indicators: List[HealthIndicator]
    summary: Dict[str, Any]
    sections: Dict[str, Any]
    critical_issues: List[Dict[str, Any]]
    warnings: List[Dict[str, Any]]
    recommendations: List[str]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "metadata": asdict(self.metadata),
            "overall_status": self.overall_status,
            "health_score": self.health_score,
            "health_indicators": [asdict(h) for h in self.health_indicators],
            "summary": self.summary,
            "sections": self.sections,
            "critical_issues": self.critical_issues,
            "warnings": self.warnings,
            "recommendations": self.recommendations,
        }


# ---------------------------------------------------------------------------
# Thresholds Configuration
# ---------------------------------------------------------------------------

class Thresholds:
    """Configurable thresholds for health assessments."""
    # Error rates (per hour)
    ERROR_RATE_WARN = 10
    ERROR_RATE_CRITICAL = 50
    CRITICAL_ERRORS_PER_HOUR = 5

    # Task processing
    TASK_STUCK_MINUTES = 60
    TASK_OVERDUE_MINUTES = 15
    TASK_FAILURE_RATE_WARN = 0.1
    TASK_FAILURE_RATE_CRITICAL = 0.25

    # Workflow execution
    WORKFLOW_STUCK_MINUTES = 30
    WORKFLOW_FAILURE_RATE_WARN = 0.1
    WORKFLOW_FAILURE_RATE_CRITICAL = 0.25
    WORKFLOW_AVG_DURATION_WARN_MS = 60000

    # Response latency
    RESPONSE_LATENCY_WARN_MS = 30000
    RESPONSE_LATENCY_CRITICAL_MS = 60000

    # Activity gaps
    NO_ACTIVITY_HOURS = 2

    # MCP tools
    TOOL_SUCCESS_RATE_WARN = 0.9
    TOOL_SUCCESS_RATE_CRITICAL = 0.7
    TOOL_AVG_DURATION_WARN_MS = 10000

    # Queue depths
    CELERY_QUEUE_DEPTH_WARN = 100
    CELERY_QUEUE_DEPTH_CRITICAL = 500

    # Database
    DB_CONNECTION_POOL_WARN = 0.8
    DB_CONNECTION_POOL_CRITICAL = 0.95

    # Memory task freshness
    MEMORY_STALE_HOURS = 24


# ---------------------------------------------------------------------------
# Main Service
# ---------------------------------------------------------------------------

class ComprehensiveSystemReportService:
    """
    Service for generating comprehensive system reports.

    Usage:
        from modules.services.comprehensive_system_report import ComprehensiveSystemReportService
        from modules.database import SessionLocal

        db = SessionLocal()
        service = ComprehensiveSystemReportService(db)
        report = service.generate_report()

        # Or for a specific ecosystem
        report = service.generate_report(ecosystem_id=1)

        # Or with specific sections only
        report = service.generate_report(sections=[ReportSection.SUMMARY, ReportSection.ERRORS])
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Optional ecosystem filter (None = platform-wide)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.thresholds = Thresholds()
        self._start_time: Optional[datetime] = None

    def _safe_rollback(self):
        """Safely rollback the transaction to clear any failed state."""
        try:
            self.db.rollback()
        except Exception:
            pass

    def generate_report(
        self,
        sections: Optional[List[ReportSection]] = None,
        hours_back: int = 24,
        include_log_details: bool = True,
        include_activity_details: bool = True,
        integrity_mode: str = "light",  # "light" or "deep"
    ) -> ComprehensiveReport:
        """
        Generate a comprehensive system report.

        Args:
            sections: List of sections to include (None = all)
            hours_back: How far back to analyze for activity/errors
            include_log_details: Include detailed log breakdown
            include_activity_details: Include detailed activity lists
            integrity_mode: "light" (fast, DB-only) or "deep" (includes external checks)

        Returns:
            ComprehensiveReport with all requested sections
        """
        self._start_time = datetime.now(timezone.utc)
        cutoff_1h = self._start_time - timedelta(hours=1)
        cutoff_6h = self._start_time - timedelta(hours=6)
        cutoff_24h = self._start_time - timedelta(hours=hours_back)

        # Default to all sections if not specified
        if sections is None:
            sections = list(ReportSection)

        health_indicators: List[HealthIndicator] = []
        report_sections: Dict[str, Any] = {}
        critical_issues: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        recommendations: List[str] = []

        # ---------------------------------------------------------------------------
        # INFRASTRUCTURE HEALTH
        # ---------------------------------------------------------------------------
        if ReportSection.INFRASTRUCTURE in sections:
            infra = self._collect_infrastructure_health()
            report_sections["infrastructure"] = infra
            health_indicators.extend(infra.get("indicators", []))
            critical_issues.extend(infra.get("critical_issues", []))
            warnings.extend(infra.get("warnings", []))
            recommendations.extend(infra.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # ENTITY COUNTS
        # ---------------------------------------------------------------------------
        if ReportSection.ENTITIES in sections:
            entities = self._collect_entity_counts()
            report_sections["entities"] = entities

        # ---------------------------------------------------------------------------
        # ACTIVITY ANALYSIS
        # ---------------------------------------------------------------------------
        if ReportSection.ACTIVITY in sections:
            activity = self._collect_activity_analysis(
                cutoff_1h, cutoff_6h, cutoff_24h, include_activity_details
            )
            report_sections["activity"] = activity
            health_indicators.extend(activity.get("indicators", []))
            warnings.extend(activity.get("warnings", []))
            recommendations.extend(activity.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # ERROR ANALYSIS
        # ---------------------------------------------------------------------------
        if ReportSection.ERRORS in sections:
            errors = self._collect_error_analysis(
                cutoff_1h, cutoff_6h, cutoff_24h, include_log_details
            )
            report_sections["errors"] = errors
            health_indicators.extend(errors.get("indicators", []))
            critical_issues.extend(errors.get("critical_issues", []))
            warnings.extend(errors.get("warnings", []))
            recommendations.extend(errors.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # TASK PROCESSING
        # ---------------------------------------------------------------------------
        if ReportSection.TASKS in sections:
            tasks = self._collect_task_analysis(cutoff_24h)
            report_sections["tasks"] = tasks
            health_indicators.extend(tasks.get("indicators", []))
            warnings.extend(tasks.get("warnings", []))
            recommendations.extend(tasks.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # WORKFLOW EXECUTION
        # ---------------------------------------------------------------------------
        if ReportSection.WORKFLOWS in sections:
            workflows = self._collect_workflow_analysis(cutoff_24h)
            report_sections["workflows"] = workflows
            health_indicators.extend(workflows.get("indicators", []))
            warnings.extend(workflows.get("warnings", []))
            recommendations.extend(workflows.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # MCP TOOLS
        # ---------------------------------------------------------------------------
        if ReportSection.MCP in sections:
            mcp = self._collect_mcp_analysis(cutoff_24h)
            report_sections["mcp"] = mcp
            health_indicators.extend(mcp.get("indicators", []))
            warnings.extend(mcp.get("warnings", []))
            recommendations.extend(mcp.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # CONTENT / RAG
        # ---------------------------------------------------------------------------
        if ReportSection.CONTENT in sections:
            content = self._collect_content_analysis()
            report_sections["content"] = content

        # ---------------------------------------------------------------------------
        # INTEGRITY CHECKS
        # ---------------------------------------------------------------------------
        if ReportSection.INTEGRITY in sections:
            integrity = self._collect_integrity_results(integrity_mode)
            report_sections["integrity"] = integrity
            critical_issues.extend(integrity.get("critical_issues", []))
            warnings.extend(integrity.get("warnings", []))
            recommendations.extend(integrity.get("recommendations", []))

        # ---------------------------------------------------------------------------
        # LOG ANALYSIS
        # ---------------------------------------------------------------------------
        if ReportSection.LOGS in sections:
            logs = self._collect_log_analysis(cutoff_1h, cutoff_6h, cutoff_24h)
            report_sections["logs"] = logs

        # ---------------------------------------------------------------------------
        # CAPACITY METRICS
        # ---------------------------------------------------------------------------
        if ReportSection.CAPACITY in sections:
            capacity = self._collect_capacity_metrics()
            report_sections["capacity"] = capacity
            health_indicators.extend(capacity.get("indicators", []))
            warnings.extend(capacity.get("warnings", []))

        # ---------------------------------------------------------------------------
        # COMPUTE OVERALL STATUS
        # ---------------------------------------------------------------------------
        overall_status, health_score = self._compute_overall_status(
            health_indicators, critical_issues, warnings
        )

        # Generate summary
        summary = self._generate_summary(
            report_sections, health_indicators, critical_issues, warnings
        )

        # Calculate generation time
        end_time = datetime.now(timezone.utc)
        generation_time_ms = int((end_time - self._start_time).total_seconds() * 1000)

        # Build metadata
        metadata = ReportMetadata(
            generated_at=self._start_time.isoformat(),
            generation_time_ms=generation_time_ms,
            scope="ecosystem" if self.ecosystem_id else "platform",
            ecosystem_id=self.ecosystem_id,
            time_windows={
                "1h": cutoff_1h.isoformat(),
                "6h": cutoff_6h.isoformat(),
                "24h": cutoff_24h.isoformat(),
            },
            hostname=socket.gethostname(),
            environment=os.environ.get("ENVIRONMENT", "development"),
            version=self._get_app_version(),
        )

        # Deduplicate recommendations
        recommendations = list(dict.fromkeys(recommendations))

        return ComprehensiveReport(
            metadata=metadata,
            overall_status=overall_status,
            health_score=health_score,
            health_indicators=health_indicators,
            summary=summary,
            sections=report_sections,
            critical_issues=critical_issues,
            warnings=warnings,
            recommendations=recommendations[:20],  # Top 20
        )

    # ---------------------------------------------------------------------------
    # INFRASTRUCTURE HEALTH
    # ---------------------------------------------------------------------------

    def _collect_infrastructure_health(self) -> Dict[str, Any]:
        """Collect infrastructure health metrics."""
        indicators = []
        critical_issues = []
        warnings = []
        recommendations = []

        result = {
            "database": {},
            "redis": {},
            "celery": {},
            "vector_db": {},
            "rate_limiters": {},
            "indicators": indicators,
            "critical_issues": critical_issues,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        # Database health
        try:
            db_info = self._check_database_health()
            result["database"] = db_info

            status = "healthy"
            if not db_info.get("connected"):
                status = "critical"
                critical_issues.append({
                    "component": "database",
                    "issue": "Database connection failed",
                    "details": db_info,
                })
            elif db_info.get("pool_exhaustion_pct", 0) > 80:
                status = "degraded"
                warnings.append({
                    "component": "database",
                    "issue": f"Connection pool at {db_info.get('pool_exhaustion_pct')}%",
                })
                recommendations.append("Consider increasing database connection pool size")

            indicators.append(HealthIndicator(
                name="database",
                status=status,
                value=db_info.get("migration_head"),
                message=f"Connected, pool: {db_info.get('pool_checkedout', 0)}/{db_info.get('pool_size', 0)}",
                details=db_info,
            ))
        except Exception as e:
            logger.error(f"Database health check failed: {e}")
            result["database"]["error"] = str(e)
            critical_issues.append({
                "component": "database",
                "issue": f"Database health check failed: {e}",
            })
            indicators.append(HealthIndicator(
                name="database",
                status="critical",
                message=f"Health check failed: {e}",
            ))

        # Redis health
        try:
            redis_info = self._check_redis_health()
            result["redis"] = redis_info

            status = "healthy"
            if not redis_info.get("connected"):
                status = "critical"
                critical_issues.append({
                    "component": "redis",
                    "issue": "Redis connection failed",
                })
            elif redis_info.get("used_memory_mb", 0) > 500:
                status = "degraded"
                warnings.append({
                    "component": "redis",
                    "issue": f"Redis memory usage high: {redis_info.get('used_memory_mb')}MB",
                })

            indicators.append(HealthIndicator(
                name="redis",
                status=status,
                value=f"{redis_info.get('connected_clients', 0)} clients",
                message=f"Memory: {redis_info.get('used_memory_mb', 0):.1f}MB",
                details=redis_info,
            ))
        except Exception as e:
            logger.error(f"Redis health check failed: {e}")
            result["redis"]["error"] = str(e)
            indicators.append(HealthIndicator(
                name="redis",
                status="unknown",
                message=f"Health check failed: {e}",
            ))

        # Celery health
        try:
            celery_info = self._check_celery_health()
            result["celery"] = celery_info

            worker_count = celery_info.get("worker_count", 0)
            status = "healthy" if worker_count > 0 else "critical"

            if worker_count == 0:
                critical_issues.append({
                    "component": "celery",
                    "issue": "No Celery workers available",
                })
                recommendations.append("Start Celery workers: celery -A modules.celery_app worker")
            elif celery_info.get("queue_depth", 0) > self.thresholds.CELERY_QUEUE_DEPTH_WARN:
                status = "degraded"
                warnings.append({
                    "component": "celery",
                    "issue": f"High queue depth: {celery_info.get('queue_depth')}",
                })
                recommendations.append("Consider scaling Celery workers")

            indicators.append(HealthIndicator(
                name="celery",
                status=status,
                value=f"{worker_count} workers",
                message=f"Active: {celery_info.get('active_tasks', 0)}, Queue: {celery_info.get('queue_depth', 0)}",
                details=celery_info,
            ))
        except Exception as e:
            logger.error(f"Celery health check failed: {e}")
            result["celery"]["error"] = str(e)
            indicators.append(HealthIndicator(
                name="celery",
                status="unknown",
                message=f"Health check failed: {e}",
            ))

        # Vector DB health - check based on configured default provider
        try:
            vector_provider = os.environ.get("VECTOR_DB_DEFAULT_PROVIDER", "chroma")
            result["vector_db"] = {"provider": vector_provider}

            if vector_provider == "pgvector":
                vector_info = self._check_pgvector_health()
                provider_name = "PGVector"
            else:
                vector_info = self._check_chroma_health()
                provider_name = "ChromaDB"

            result["vector_db"].update(vector_info)

            status = "healthy" if vector_info.get("connected") else "critical"
            if not vector_info.get("connected"):
                critical_issues.append({
                    "component": "vector_db",
                    "issue": f"{provider_name} connection failed",
                })

            latency = vector_info.get('latency_ms', 'N/A')
            indicators.append(HealthIndicator(
                name="vector_db",
                status=status,
                value=f"{latency}ms latency" if latency != 'N/A' else "N/A",
                message=f"{provider_name} " + ("connected" if vector_info.get("connected") else "disconnected"),
                details=result["vector_db"],
            ))
        except Exception as e:
            logger.error(f"Vector DB health check failed: {e}")
            result["vector_db"]["error"] = str(e)
            indicators.append(HealthIndicator(
                name="vector_db",
                status="unknown",
                message=f"Health check failed: {e}",
            ))

        # Rate Limiters health
        try:
            rate_limiter_info = self._check_rate_limiters_health()
            result["rate_limiters"] = rate_limiter_info

            status = "healthy"
            llm_status = rate_limiter_info.get("llm", {})
            global_util = llm_status.get("global_utilization_pct", 0)

            # Check for providers in cooldown
            providers_in_cooldown = []
            for provider, info in llm_status.get("providers", {}).items():
                if info.get("in_cooldown"):
                    providers_in_cooldown.append(provider)

            if providers_in_cooldown:
                status = "degraded"
                warnings.append({
                    "component": "rate_limiters",
                    "issue": f"Providers in cooldown: {', '.join(providers_in_cooldown)}",
                })
            elif global_util > 80:
                status = "degraded"
                warnings.append({
                    "component": "rate_limiters",
                    "issue": f"High LLM concurrency: {global_util:.0f}%",
                })
                recommendations.append("Consider reducing concurrent LLM requests or scaling workers")

            # Check circuit breaker status
            circuit_breaker = rate_limiter_info.get("circuit_breaker", {})
            blocked_providers = []
            for provider, info in circuit_breaker.get("auth_failures", {}).items():
                if info.get("is_blocked"):
                    blocked_providers.append(f"{provider} (auth)")
            for provider, info in circuit_breaker.get("rate_limits", {}).items():
                if info.get("is_blocked"):
                    blocked_providers.append(f"{provider} (rate)")

            if blocked_providers:
                status = "degraded"
                warnings.append({
                    "component": "rate_limiters",
                    "issue": f"Providers blocked by circuit breaker: {', '.join(blocked_providers)}",
                })

            indicators.append(HealthIndicator(
                name="rate_limiters",
                status=status,
                value=f"{global_util:.0f}% global utilization",
                message=f"LLM: {llm_status.get('global_concurrent', 0)}/{llm_status.get('global_max_concurrent', 8)} concurrent",
                details=rate_limiter_info,
            ))
        except Exception as e:
            logger.error(f"Rate limiter health check failed: {e}")
            result["rate_limiters"]["error"] = str(e)
            indicators.append(HealthIndicator(
                name="rate_limiters",
                status="unknown",
                message=f"Health check failed: {e}",
            ))

        return result

    def _check_database_health(self) -> Dict[str, Any]:
        """Check database connectivity and health."""
        info = {
            "connected": False,
            "migration_head": None,
            "pool_size": 0,
            "pool_checkedout": 0,
            "pool_overflow": 0,
            "pool_exhaustion_pct": 0,
        }

        try:
            # Test connectivity
            self.db.execute(text("SELECT 1"))
            info["connected"] = True

            # Get migration version
            try:
                result = self.db.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
                row = result.fetchone()
                if row:
                    info["migration_head"] = row[0]
            except Exception:
                pass

            # Get connection pool stats
            engine = self.db.get_bind()
            pool = engine.pool
            if hasattr(pool, 'size'):
                info["pool_size"] = pool.size()
            if hasattr(pool, 'checkedout'):
                info["pool_checkedout"] = pool.checkedout()
            if hasattr(pool, 'overflow'):
                info["pool_overflow"] = pool.overflow()

            if info["pool_size"] > 0:
                info["pool_exhaustion_pct"] = round(
                    (info["pool_checkedout"] / info["pool_size"]) * 100, 1
                )

        except Exception as e:
            info["error"] = str(e)

        return info

    def _check_redis_health(self) -> Dict[str, Any]:
        """Check Redis connectivity and stats."""
        info = {
            "connected": False,
            "connected_clients": 0,
            "used_memory_mb": 0,
            "uptime_days": 0,
            "latency_ms": None,
        }

        try:
            import redis
            import time

            redis_url = resolve_redis_url()
            client = redis.from_url(redis_url, socket_connect_timeout=5)

            # Test connectivity with latency
            start = time.time()
            client.ping()
            info["latency_ms"] = round((time.time() - start) * 1000, 2)
            info["connected"] = True

            # Get stats
            redis_info = client.info()
            info["connected_clients"] = redis_info.get("connected_clients", 0)
            info["used_memory_mb"] = round(redis_info.get("used_memory", 0) / (1024 * 1024), 2)
            info["uptime_days"] = round(redis_info.get("uptime_in_seconds", 0) / 86400, 1)

            # Get queue depths
            queues = {}
            for queue in ["celery", "high_priority", "default", "low_priority"]:
                try:
                    length = client.llen(queue)
                    queues[queue] = length
                except Exception:
                    pass
            info["queues"] = queues

        except Exception as e:
            info["error"] = str(e)

        return info

    def _check_celery_health(self) -> Dict[str, Any]:
        """Check Celery worker status."""
        info = {
            "worker_count": 0,
            "active_tasks": 0,
            "reserved_tasks": 0,
            "scheduled_tasks": 0,
            "queue_depth": 0,
            "workers": [],
        }

        try:
            from modules.celery_app import celery_app

            inspect = celery_app.control.inspect(timeout=5)

            # Get active workers
            active = inspect.active() or {}
            reserved = inspect.reserved() or {}
            scheduled = inspect.scheduled() or {}

            info["worker_count"] = len(active)

            for worker_name, tasks in active.items():
                worker_info = {
                    "name": worker_name,
                    "active": len(tasks),
                    "reserved": len(reserved.get(worker_name, [])),
                    "scheduled": len(scheduled.get(worker_name, [])),
                }
                info["workers"].append(worker_info)
                info["active_tasks"] += worker_info["active"]
                info["reserved_tasks"] += worker_info["reserved"]
                info["scheduled_tasks"] += worker_info["scheduled"]

            # Get queue depth from Redis
            try:
                import redis
                redis_url = resolve_redis_url()
                client = redis.from_url(redis_url, socket_connect_timeout=5)
                info["queue_depth"] = client.llen("celery") or 0
            except Exception:
                pass

        except Exception as e:
            info["error"] = str(e)

        return info

    def _check_chroma_health(self) -> Dict[str, Any]:
        """Check ChromaDB connectivity."""
        info = {
            "connected": False,
            "latency_ms": None,
        }

        try:
            import time
            import urllib.request

            chroma_host = os.environ.get("CHROMA_HOST", "localhost")
            chroma_port = os.environ.get("CHROMA_PORT", "8000")

            # Try multiple API versions for compatibility
            # Note: /api/v1/version is what Docker healthcheck uses for ChromaDB 0.5.x
            endpoints = [
                f"http://{chroma_host}:{chroma_port}/api/v1/version",
                f"http://{chroma_host}:{chroma_port}/api/v1/heartbeat",
                f"http://{chroma_host}:{chroma_port}/api/v2/heartbeat",
                f"http://{chroma_host}:{chroma_port}/heartbeat",
            ]

            for url in endpoints:
                try:
                    start = time.time()
                    req = urllib.request.Request(url, method="GET")
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        if resp.status == 200:
                            info["connected"] = True
                            info["latency_ms"] = round((time.time() - start) * 1000, 2)
                            info["endpoint"] = url
                            break
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        continue  # Try next endpoint
                    raise
                except Exception:
                    continue

            if not info["connected"]:
                info["error"] = f"No working endpoint found (tried: {', '.join(endpoints)})"

        except Exception as e:
            info["error"] = str(e)

        return info

    def _check_pgvector_health(self) -> Dict[str, Any]:
        """Check PGVector (PostgreSQL) connectivity."""
        info = {
            "connected": False,
            "latency_ms": None,
            "extension_available": False,
        }

        try:
            import time

            pgvector_host = os.environ.get("PGVECTOR_HOST", "localhost")
            pgvector_port = os.environ.get("PGVECTOR_PORT", "5432")
            pgvector_db = os.environ.get("PGVECTOR_DATABASE", "app_db")

            info["host"] = pgvector_host
            info["port"] = pgvector_port
            info["database"] = pgvector_db

            start = time.time()

            # Use the existing database connection if available and pointing to same host
            # Otherwise, test the PGVector-specific connection
            try:
                # Check if pgvector extension exists
                result = self.db.execute(
                    text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                )
                row = result.fetchone()
                info["extension_available"] = row is not None

                # Simple connectivity test
                self.db.execute(text("SELECT 1"))
                info["connected"] = True
                info["latency_ms"] = round((time.time() - start) * 1000, 2)

                if not info["extension_available"]:
                    info["warning"] = "pgvector extension not installed"

            except Exception as e:
                info["error"] = f"Database query failed: {e}"

        except Exception as e:
            info["error"] = str(e)

        return info

    def _check_rate_limiters_health(self) -> Dict[str, Any]:
        """Check rate limiter status for LLM providers and external services."""
        info = {
            "llm": {},
            "external_services": {},
            "mcp": {},
            "circuit_breaker": {},
        }

        # LLM Rate Limiter
        try:
            from modules.providers.llm_rate_limiter import get_llm_rate_limiter
            llm_limiter = get_llm_rate_limiter()
            info["llm"] = llm_limiter.get_status()
        except Exception as e:
            info["llm"]["error"] = str(e)

        # External Service Rate Limiter
        try:
            from modules.providers.external_service_rate_limiter import get_external_rate_limiter
            ext_limiter = get_external_rate_limiter()
            info["external_services"] = ext_limiter.get_status()
        except Exception as e:
            info["external_services"]["error"] = str(e)

        # MCP Rate Limiter basic info
        try:
            from modules.mcp.rate_limiter import get_rate_limiter as get_mcp_rate_limiter
            mcp_limiter = get_mcp_rate_limiter()
            info["mcp"] = {
                "tier_limits": {
                    "internal": {"rpm": 1000, "rpd": 100000},
                    "registered": {"rpm": 100, "rpd": 10000},
                    "guest": {"rpm": 10, "rpd": 100},
                },
                "redis_available": mcp_limiter._get_redis() is not None,
            }
        except Exception as e:
            info["mcp"]["error"] = str(e)

        # Circuit Breaker Status
        try:
            from modules.providers.litellm_prefix_guard import get_circuit_breaker_status
            info["circuit_breaker"] = get_circuit_breaker_status()
        except Exception as e:
            info["circuit_breaker"]["error"] = str(e)

        return info

    # ---------------------------------------------------------------------------
    # ENTITY COUNTS
    # ---------------------------------------------------------------------------

    def _collect_entity_counts(self) -> Dict[str, Any]:
        """Collect counts of all major entities."""
        from modules.models import (
            Ecosystem, User, Agent, Conversation, Message, Content,
            LangGraphWorkflow, WorkflowExecution, MCPToolCallLog,
            MCPServerInstance, MCPDiscoveredTool, Task, SocialRoom,
            SocialPost, AgentMemory
        )

        counts = {
            "core": {},
            "engagement": {},
            "content": {},
            "automation": {},
            "mcp": {},
            "social": {},
        }

        try:
            # Core entities
            counts["core"]["ecosystems"] = self.db.query(func.count(Ecosystem.id)).scalar() or 0
            counts["core"]["users"] = self.db.query(func.count(User.id)).scalar() or 0

            agent_query = self.db.query(func.count(Agent.id))
            if self.ecosystem_id:
                agent_query = agent_query.filter(Agent.ecosystem_id == self.ecosystem_id)
            counts["core"]["agents"] = agent_query.scalar() or 0

            # Engagement
            conv_query = self.db.query(func.count(Conversation.id))
            msg_query = self.db.query(func.count(Message.id))
            if self.ecosystem_id:
                conv_query = conv_query.filter(Conversation.ecosystem_id == self.ecosystem_id)
                msg_query = msg_query.join(Conversation).filter(
                    Conversation.ecosystem_id == self.ecosystem_id
                )
            counts["engagement"]["conversations"] = conv_query.scalar() or 0
            counts["engagement"]["messages"] = msg_query.scalar() or 0

            # Content
            content_query = self.db.query(func.count(Content.id))
            if self.ecosystem_id:
                content_query = content_query.filter(Content.ecosystem_id == self.ecosystem_id)
            counts["content"]["documents"] = content_query.scalar() or 0

            # Automation
            workflow_query = self.db.query(func.count(LangGraphWorkflow.id))
            exec_query = self.db.query(func.count(WorkflowExecution.id))
            if self.ecosystem_id:
                workflow_query = workflow_query.filter(LangGraphWorkflow.ecosystem_id == self.ecosystem_id)
                exec_query = exec_query.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
            counts["automation"]["workflows"] = workflow_query.scalar() or 0
            counts["automation"]["workflow_executions"] = exec_query.scalar() or 0
            # Workflow template stats (Phase 9)
            template_query = self.db.query(func.count(LangGraphWorkflow.id)).filter(
                LangGraphWorkflow.is_template == True,
                LangGraphWorkflow.is_active == True
            )
            shared_query = self.db.query(func.count(LangGraphWorkflow.id)).filter(
                LangGraphWorkflow.is_public == True,
                LangGraphWorkflow.is_active == True
            )
            if self.ecosystem_id:
                template_query = template_query.filter(LangGraphWorkflow.ecosystem_id == self.ecosystem_id)
                shared_query = shared_query.filter(LangGraphWorkflow.ecosystem_id == self.ecosystem_id)
            counts["automation"]["workflow_templates"] = template_query.scalar() or 0
            counts["automation"]["workflow_shared"] = shared_query.scalar() or 0
            counts["automation"]["tasks"] = self.db.query(func.count(Task.id)).scalar() or 0

            # MCP
            counts["mcp"]["server_instances"] = self.db.query(func.count(MCPServerInstance.id)).scalar() or 0
            counts["mcp"]["discovered_tools"] = self.db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
            counts["mcp"]["tool_calls"] = self.db.query(func.count(MCPToolCallLog.id)).scalar() or 0

            # Social
            counts["social"]["rooms"] = self.db.query(func.count(SocialRoom.id)).scalar() or 0
            counts["social"]["posts"] = self.db.query(func.count(SocialPost.id)).scalar() or 0

            # Memories
            memory_query = self.db.query(func.count(AgentMemory.id))
            if self.ecosystem_id:
                memory_query = memory_query.filter(AgentMemory.ecosystem_id == self.ecosystem_id)
            counts["automation"]["memories"] = memory_query.scalar() or 0

        except Exception as e:
            logger.error(f"Failed to collect entity counts: {e}")
            self._safe_rollback()
            counts["error"] = str(e)

        return counts

    # ---------------------------------------------------------------------------
    # ACTIVITY ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_activity_analysis(
        self,
        cutoff_1h: datetime,
        cutoff_6h: datetime,
        cutoff_24h: datetime,
        include_details: bool = True,
    ) -> Dict[str, Any]:
        """Collect activity metrics and trends."""
        from modules.models import (
            Conversation, Message, Content, WorkflowExecution,
            MCPToolCallLog, Task, Agent
        )

        indicators = []
        warnings = []
        recommendations = []

        result = {
            "throughput": {},
            "by_hour": [],
            "trends": {},
            "recent_activity": {},
            "indicators": indicators,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            # Throughput metrics
            throughput = {
                "messages_1h": 0,
                "messages_6h": 0,
                "messages_24h": 0,
                "conversations_1h": 0,
                "conversations_24h": 0,
                "workflows_1h": 0,
                "workflows_24h": 0,
                "tool_calls_1h": 0,
                "tool_calls_24h": 0,
            }

            # Build queries with ecosystem filter
            msg_base = self.db.query(func.count(Message.id))
            conv_base = self.db.query(func.count(Conversation.id))
            wf_base = self.db.query(func.count(WorkflowExecution.id))
            tool_base = self.db.query(func.count(MCPToolCallLog.id))

            if self.ecosystem_id:
                msg_base = msg_base.join(Conversation).filter(
                    Conversation.ecosystem_id == self.ecosystem_id
                )
                conv_base = conv_base.filter(Conversation.ecosystem_id == self.ecosystem_id)
                wf_base = wf_base.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
                tool_base = tool_base.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)

            # Count by time window
            throughput["messages_1h"] = msg_base.filter(Message.created_at >= cutoff_1h).scalar() or 0
            throughput["messages_6h"] = msg_base.filter(Message.created_at >= cutoff_6h).scalar() or 0
            throughput["messages_24h"] = msg_base.filter(Message.created_at >= cutoff_24h).scalar() or 0

            throughput["conversations_1h"] = conv_base.filter(Conversation.created_at >= cutoff_1h).scalar() or 0
            throughput["conversations_24h"] = conv_base.filter(Conversation.created_at >= cutoff_24h).scalar() or 0

            throughput["workflows_1h"] = wf_base.filter(WorkflowExecution.started_at >= cutoff_1h).scalar() or 0
            throughput["workflows_24h"] = wf_base.filter(WorkflowExecution.started_at >= cutoff_24h).scalar() or 0

            throughput["tool_calls_1h"] = tool_base.filter(MCPToolCallLog.timestamp >= cutoff_1h).scalar() or 0
            throughput["tool_calls_24h"] = tool_base.filter(MCPToolCallLog.timestamp >= cutoff_24h).scalar() or 0

            # Calculate rates
            throughput["messages_per_hour"] = round(throughput["messages_24h"] / 24, 1)
            throughput["workflows_per_hour"] = round(throughput["workflows_24h"] / 24, 1)

            result["throughput"] = throughput

            # Hourly breakdown for last 24 hours
            hourly = []
            for i in range(24):
                hour_start = cutoff_24h + timedelta(hours=i)
                hour_end = hour_start + timedelta(hours=1)

                msgs = msg_base.filter(
                    Message.created_at >= hour_start,
                    Message.created_at < hour_end
                ).scalar() or 0

                wfs = wf_base.filter(
                    WorkflowExecution.started_at >= hour_start,
                    WorkflowExecution.started_at < hour_end
                ).scalar() or 0

                hourly.append({
                    "hour": hour_start.strftime("%H:00"),
                    "messages": msgs,
                    "workflows": wfs,
                })

            result["by_hour"] = hourly

            # Detect activity gaps
            zero_activity_hours = sum(1 for h in hourly if h["messages"] == 0 and h["workflows"] == 0)
            if zero_activity_hours >= self.thresholds.NO_ACTIVITY_HOURS:
                warnings.append({
                    "component": "activity",
                    "issue": f"{zero_activity_hours} hours with zero activity",
                })

            # Trend analysis (first 12h vs last 12h)
            first_half = sum(h["messages"] for h in hourly[:12])
            second_half = sum(h["messages"] for h in hourly[12:])

            if first_half > 0:
                trend_pct = ((second_half - first_half) / first_half) * 100
                result["trends"]["message_trend_pct"] = round(trend_pct, 1)
                result["trends"]["direction"] = "increasing" if trend_pct > 10 else ("decreasing" if trend_pct < -10 else "stable")
            else:
                result["trends"]["direction"] = "no_baseline"

            # Activity health indicator
            status = "healthy"
            if zero_activity_hours >= 6:
                status = "degraded"
            elif throughput["messages_24h"] == 0 and throughput["workflows_24h"] == 0:
                status = "critical"

            indicators.append(HealthIndicator(
                name="activity",
                status=status,
                value=f"{throughput['messages_per_hour']}/hour",
                message=f"{throughput['messages_24h']} messages, {throughput['workflows_24h']} workflows in 24h",
                details={
                    "zero_hours": zero_activity_hours,
                    "trend": result["trends"].get("direction"),
                },
            ))

            # Recent activity details
            if include_details:
                # Recent conversations
                conv_query = self.db.query(Conversation).filter(
                    Conversation.created_at >= cutoff_24h
                )
                if self.ecosystem_id:
                    conv_query = conv_query.filter(Conversation.ecosystem_id == self.ecosystem_id)

                recent_convs = conv_query.order_by(desc(Conversation.created_at)).limit(10).all()
                result["recent_activity"]["conversations"] = [
                    {
                        "id": c.id,
                        "created_at": c.created_at.isoformat() if c.created_at else None,
                        "agent_id": c.agent_id,
                        "ecosystem_id": c.ecosystem_id,
                    }
                    for c in recent_convs
                ]

        except Exception as e:
            logger.error(f"Failed to collect activity analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # ERROR ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_error_analysis(
        self,
        cutoff_1h: datetime,
        cutoff_6h: datetime,
        cutoff_24h: datetime,
        include_details: bool = True,
    ) -> Dict[str, Any]:
        """Collect comprehensive error analysis."""
        from modules.models import LogEntry

        indicators = []
        critical_issues = []
        warnings = []
        recommendations = []

        result = {
            "counts": {},
            "rates": {},
            "by_category": {},
            "by_error_type": {},
            "by_logger": {},
            "by_ecosystem": {},
            "trends": {},
            "critical_errors": [],
            "recent_errors": [],
            "indicators": indicators,
            "critical_issues": critical_issues,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            # Base query for errors (level >= 40 = ERROR)
            base_query = self.db.query(LogEntry).filter(LogEntry.level >= 40)
            if self.ecosystem_id:
                base_query = base_query.filter(LogEntry.ecosystem_id == self.ecosystem_id)

            # Error counts by time window
            errors_1h = base_query.filter(LogEntry.timestamp >= cutoff_1h).count()
            errors_6h = base_query.filter(LogEntry.timestamp >= cutoff_6h).count()
            errors_24h = base_query.filter(LogEntry.timestamp >= cutoff_24h).count()

            result["counts"] = {
                "errors_1h": errors_1h,
                "errors_6h": errors_6h,
                "errors_24h": errors_24h,
            }

            # Critical errors (level >= 50)
            critical_1h = base_query.filter(
                LogEntry.timestamp >= cutoff_1h,
                LogEntry.level >= 50
            ).count()
            critical_24h = base_query.filter(
                LogEntry.timestamp >= cutoff_24h,
                LogEntry.level >= 50
            ).count()

            result["counts"]["critical_1h"] = critical_1h
            result["counts"]["critical_24h"] = critical_24h

            # Error rates
            result["rates"] = {
                "errors_per_hour": round(errors_24h / 24, 1),
                "critical_per_hour": round(critical_24h / 24, 2),
            }

            # Check thresholds
            error_rate = result["rates"]["errors_per_hour"]
            if error_rate >= self.thresholds.ERROR_RATE_CRITICAL:
                critical_issues.append({
                    "component": "errors",
                    "issue": f"Critical error rate: {error_rate}/hour",
                    "threshold": self.thresholds.ERROR_RATE_CRITICAL,
                })
                recommendations.append("Investigate error sources immediately")
            elif error_rate >= self.thresholds.ERROR_RATE_WARN:
                warnings.append({
                    "component": "errors",
                    "issue": f"Elevated error rate: {error_rate}/hour",
                })
                recommendations.append("Review error logs for recurring issues")

            if critical_1h >= self.thresholds.CRITICAL_ERRORS_PER_HOUR:
                critical_issues.append({
                    "component": "errors",
                    "issue": f"{critical_1h} critical errors in last hour",
                })

            # Errors by category
            category_counts = self.db.query(
                LogEntry.category,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_24h
            )
            if self.ecosystem_id:
                category_counts = category_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            category_counts = category_counts.group_by(LogEntry.category).all()
            result["by_category"] = {cat or "unknown": count for cat, count in category_counts}

            # Errors by error_type
            type_counts = self.db.query(
                LogEntry.error_type,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_24h
            )
            if self.ecosystem_id:
                type_counts = type_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            type_counts = type_counts.group_by(LogEntry.error_type).order_by(
                desc(func.count(LogEntry.id))
            ).limit(20).all()
            result["by_error_type"] = {etype or "unknown": count for etype, count in type_counts}

            # Errors by logger (top 10)
            logger_counts = self.db.query(
                LogEntry.logger,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_24h
            )
            if self.ecosystem_id:
                logger_counts = logger_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            logger_counts = logger_counts.group_by(LogEntry.logger).order_by(
                desc(func.count(LogEntry.id))
            ).limit(10).all()
            result["by_logger"] = {lgr or "unknown": count for lgr, count in logger_counts}

            # Errors by ecosystem (platform scope only)
            if not self.ecosystem_id:
                eco_counts = self.db.query(
                    LogEntry.ecosystem_id,
                    func.count(LogEntry.id)
                ).filter(
                    LogEntry.level >= 40,
                    LogEntry.timestamp >= cutoff_24h
                ).group_by(LogEntry.ecosystem_id).all()
                result["by_ecosystem"] = {eco_id or "none": count for eco_id, count in eco_counts}

            # Hourly trend
            hourly_errors = []
            for i in range(24):
                hour_start = cutoff_24h + timedelta(hours=i)
                hour_end = hour_start + timedelta(hours=1)

                count = base_query.filter(
                    LogEntry.timestamp >= hour_start,
                    LogEntry.timestamp < hour_end
                ).count()
                hourly_errors.append(count)

            result["trends"]["hourly"] = hourly_errors

            # Trend direction
            first_half = sum(hourly_errors[:12])
            second_half = sum(hourly_errors[12:])
            if first_half > 0:
                trend_pct = ((second_half - first_half) / first_half) * 100
                result["trends"]["direction"] = "increasing" if trend_pct > 20 else ("decreasing" if trend_pct < -20 else "stable")
                result["trends"]["change_pct"] = round(trend_pct, 1)
            else:
                result["trends"]["direction"] = "no_baseline"

            # Health indicator
            status = "healthy"
            if error_rate >= self.thresholds.ERROR_RATE_CRITICAL or critical_1h > 0:
                status = "critical"
            elif error_rate >= self.thresholds.ERROR_RATE_WARN:
                status = "degraded"

            indicators.append(HealthIndicator(
                name="errors",
                status=status,
                value=f"{error_rate}/hour",
                threshold_warn=self.thresholds.ERROR_RATE_WARN,
                threshold_critical=self.thresholds.ERROR_RATE_CRITICAL,
                message=f"{errors_24h} errors in 24h, {critical_24h} critical",
                details={"trend": result["trends"].get("direction")},
            ))

            # Recent errors (if details requested)
            if include_details:
                # Critical errors
                critical = base_query.filter(
                    LogEntry.level >= 50,
                    LogEntry.timestamp >= cutoff_24h
                ).order_by(desc(LogEntry.timestamp)).limit(10).all()

                result["critical_errors"] = [
                    {
                        "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                        "logger": e.logger,
                        "category": e.category,
                        "error_type": e.error_type,
                        "message": (e.message or "")[:500],
                        "agent_id": e.agent_id,
                        "conversation_id": e.conversation_id,
                    }
                    for e in critical
                ]

                # Recent errors
                recent = base_query.filter(
                    LogEntry.timestamp >= cutoff_1h
                ).order_by(desc(LogEntry.timestamp)).limit(20).all()

                result["recent_errors"] = [
                    {
                        "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                        "level": e.level,
                        "logger": e.logger,
                        "error_type": e.error_type,
                        "message": (e.message or "")[:300],
                    }
                    for e in recent
                ]

        except Exception as e:
            logger.error(f"Failed to collect error analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # TASK ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_task_analysis(self, cutoff_24h: datetime) -> Dict[str, Any]:
        """Collect task processing health metrics."""
        from modules.models import Task

        indicators = []
        warnings = []
        recommendations = []

        result = {
            "counts": {},
            "by_status": {},
            "by_type": {},
            "stuck_tasks": [],
            "overdue_tasks": [],
            "recent_failures": [],
            "indicators": indicators,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            now = datetime.now(timezone.utc)

            # Total counts
            total = self.db.query(func.count(Task.id)).scalar() or 0
            result["counts"]["total"] = total

            # By status
            status_counts = self.db.query(
                Task.status,
                func.count(Task.id)
            ).group_by(Task.status).all()
            result["by_status"] = {status or "unknown": count for status, count in status_counts}

            # By type
            type_counts = self.db.query(
                Task.task_type,
                func.count(Task.id)
            ).group_by(Task.task_type).all()
            result["by_type"] = {ttype or "unknown": count for ttype, count in type_counts}

            # Calculate rates
            completed = result["by_status"].get("completed", 0)
            failed = result["by_status"].get("failed", 0)
            running = result["by_status"].get("running", 0)

            if total > 0:
                result["counts"]["completion_rate"] = round(completed / total, 3)
                result["counts"]["failure_rate"] = round(failed / total, 3)
            else:
                result["counts"]["completion_rate"] = 0
                result["counts"]["failure_rate"] = 0

            # Check failure rate threshold
            if result["counts"]["failure_rate"] >= self.thresholds.TASK_FAILURE_RATE_CRITICAL:
                warnings.append({
                    "component": "tasks",
                    "issue": f"High task failure rate: {result['counts']['failure_rate']*100:.1f}%",
                })
                recommendations.append("Investigate task failures and retry strategies")
            elif result["counts"]["failure_rate"] >= self.thresholds.TASK_FAILURE_RATE_WARN:
                warnings.append({
                    "component": "tasks",
                    "issue": f"Elevated task failure rate: {result['counts']['failure_rate']*100:.1f}%",
                })

            # Stuck tasks (running for too long)
            stuck_threshold = now - timedelta(minutes=self.thresholds.TASK_STUCK_MINUTES)
            stuck_tasks = self.db.query(Task).filter(
                Task.status == "running",
                Task.last_run < stuck_threshold
            ).all()

            if stuck_tasks:
                result["stuck_tasks"] = [
                    {
                        "id": t.id,
                        "task_id": t.task_id,
                        "task_type": t.task_type,
                        "started_at": t.last_run.isoformat() if t.last_run else None,
                        "running_minutes": int((now - t.last_run).total_seconds() / 60) if t.last_run else None,
                    }
                    for t in stuck_tasks
                ]
                warnings.append({
                    "component": "tasks",
                    "issue": f"{len(stuck_tasks)} stuck tasks (running > {self.thresholds.TASK_STUCK_MINUTES}min)",
                })
                recommendations.append("Review stuck tasks - may need manual intervention or restart")

            # Overdue tasks
            overdue_threshold = now - timedelta(minutes=self.thresholds.TASK_OVERDUE_MINUTES)
            overdue = self.db.query(Task).filter(
                Task.status == "scheduled",
                Task.next_run < overdue_threshold
            ).all()

            if overdue:
                result["overdue_tasks"] = [
                    {
                        "id": t.id,
                        "task_id": t.task_id,
                        "task_type": t.task_type,
                        "scheduled_for": t.next_run.isoformat() if t.next_run else None,
                        "overdue_minutes": int((now - t.next_run).total_seconds() / 60) if t.next_run else None,
                    }
                    for t in overdue
                ]
                warnings.append({
                    "component": "tasks",
                    "issue": f"{len(overdue)} overdue scheduled tasks",
                })

            # Health indicator
            status = "healthy"
            if stuck_tasks or result["counts"]["failure_rate"] >= self.thresholds.TASK_FAILURE_RATE_CRITICAL:
                status = "degraded"
            if len(stuck_tasks) > 5:
                status = "critical"

            indicators.append(HealthIndicator(
                name="tasks",
                status=status,
                value=f"{total} total",
                message=f"Completed: {completed}, Failed: {failed}, Running: {running}",
                details={
                    "completion_rate": result["counts"]["completion_rate"],
                    "stuck_count": len(stuck_tasks),
                },
            ))

        except Exception as e:
            logger.error(f"Failed to collect task analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # WORKFLOW ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_workflow_analysis(self, cutoff_24h: datetime) -> Dict[str, Any]:
        """Collect workflow execution health metrics."""
        from modules.models import WorkflowExecution, LangGraphWorkflow

        indicators = []
        warnings = []
        recommendations = []

        result = {
            "counts": {},
            "by_status": {},
            "by_workflow": {},
            "stuck_executions": [],
            "recent_failures": [],
            "performance": {},
            "indicators": indicators,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            now = datetime.now(timezone.utc)

            # Query base
            base = self.db.query(WorkflowExecution).filter(
                WorkflowExecution.started_at >= cutoff_24h
            )
            if self.ecosystem_id:
                base = base.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)

            # Total in 24h
            total_24h = base.count()
            result["counts"]["total_24h"] = total_24h

            # By status
            status_counts = self.db.query(
                WorkflowExecution.status,
                func.count(WorkflowExecution.id)
            ).filter(WorkflowExecution.started_at >= cutoff_24h)
            if self.ecosystem_id:
                status_counts = status_counts.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
            status_counts = status_counts.group_by(WorkflowExecution.status).all()
            result["by_status"] = {status or "unknown": count for status, count in status_counts}

            # Calculate success/failure rates
            completed = result["by_status"].get("completed", 0)
            failed = result["by_status"].get("failed", 0)
            running = result["by_status"].get("running", 0)

            if total_24h > 0:
                result["counts"]["success_rate"] = round(completed / total_24h, 3)
                result["counts"]["failure_rate"] = round(failed / total_24h, 3)
            else:
                result["counts"]["success_rate"] = 0
                result["counts"]["failure_rate"] = 0

            # Check thresholds
            if result["counts"]["failure_rate"] >= self.thresholds.WORKFLOW_FAILURE_RATE_CRITICAL:
                warnings.append({
                    "component": "workflows",
                    "issue": f"High workflow failure rate: {result['counts']['failure_rate']*100:.1f}%",
                })
                recommendations.append("Investigate workflow failures")

            # By workflow
            workflow_counts = self.db.query(
                WorkflowExecution.workflow_id,
                func.count(WorkflowExecution.id)
            ).filter(WorkflowExecution.started_at >= cutoff_24h)
            if self.ecosystem_id:
                workflow_counts = workflow_counts.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
            workflow_counts = workflow_counts.group_by(WorkflowExecution.workflow_id).all()

            # Get workflow names
            workflow_ids = [wid for wid, _ in workflow_counts]
            workflows = {w.id: w.name for w in self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id.in_(workflow_ids)
            ).all()}
            result["by_workflow"] = {
                workflows.get(wid, f"workflow_{wid}"): count
                for wid, count in workflow_counts
            }

            # Stuck executions
            stuck_threshold = now - timedelta(minutes=self.thresholds.WORKFLOW_STUCK_MINUTES)
            stuck = base.filter(
                WorkflowExecution.status == "running",
                WorkflowExecution.started_at < stuck_threshold
            ).all()

            if stuck:
                result["stuck_executions"] = [
                    {
                        "id": e.id,
                        "workflow_id": e.workflow_id,
                        "started_at": e.started_at.isoformat() if e.started_at else None,
                        "running_minutes": int((now - e.started_at).total_seconds() / 60) if e.started_at else None,
                    }
                    for e in stuck
                ]
                warnings.append({
                    "component": "workflows",
                    "issue": f"{len(stuck)} stuck workflows (running > {self.thresholds.WORKFLOW_STUCK_MINUTES}min)",
                })
                recommendations.append("Check stuck workflows - may need restart")

            # Performance metrics (avg duration)
            completed_execs = base.filter(
                WorkflowExecution.status == "completed",
                WorkflowExecution.completed_at.isnot(None)
            ).all()

            if completed_execs:
                durations = []
                for e in completed_execs:
                    if e.started_at and e.completed_at:
                        duration_ms = (e.completed_at - e.started_at).total_seconds() * 1000
                        durations.append(duration_ms)

                if durations:
                    result["performance"]["avg_duration_ms"] = round(sum(durations) / len(durations), 2)
                    result["performance"]["min_duration_ms"] = round(min(durations), 2)
                    result["performance"]["max_duration_ms"] = round(max(durations), 2)
                    result["performance"]["sample_count"] = len(durations)

                    if result["performance"]["avg_duration_ms"] > self.thresholds.WORKFLOW_AVG_DURATION_WARN_MS:
                        warnings.append({
                            "component": "workflows",
                            "issue": f"High avg workflow duration: {result['performance']['avg_duration_ms']/1000:.1f}s",
                        })

            # Recent failures
            failures = base.filter(
                WorkflowExecution.status == "failed"
            ).order_by(desc(WorkflowExecution.started_at)).limit(10).all()

            result["recent_failures"] = [
                {
                    "id": e.id,
                    "workflow_id": e.workflow_id,
                    "started_at": e.started_at.isoformat() if e.started_at else None,
                    "error": (e.error_message or "")[:200] if e.error_message else None,
                }
                for e in failures
            ]

            # Health indicator
            status = "healthy"
            if stuck or result["counts"]["failure_rate"] >= self.thresholds.WORKFLOW_FAILURE_RATE_CRITICAL:
                status = "degraded"
            if len(stuck) > 3:
                status = "critical"

            indicators.append(HealthIndicator(
                name="workflows",
                status=status,
                value=f"{total_24h} in 24h",
                message=f"Success: {result['counts']['success_rate']*100:.1f}%, Stuck: {len(stuck)}",
                details={
                    "avg_duration_ms": result["performance"].get("avg_duration_ms"),
                },
            ))

        except Exception as e:
            logger.error(f"Failed to collect workflow analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # MCP ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_mcp_analysis(self, cutoff_24h: datetime) -> Dict[str, Any]:
        """Collect MCP tool call health metrics."""
        from modules.models import MCPToolCallLog, MCPServerInstance, MCPDiscoveredTool

        indicators = []
        warnings = []
        recommendations = []

        result = {
            "counts": {},
            "server_instances": {},
            "tool_calls": {},
            "by_tool": {},
            "failing_tools": [],
            "slowest_tools": [],
            "indicators": indicators,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            # Server instance counts
            instance_query = self.db.query(MCPServerInstance)
            if self.ecosystem_id:
                instance_query = instance_query.filter(MCPServerInstance.ecosystem_id == self.ecosystem_id)

            instances = instance_query.all()
            total_instances = len(instances)
            enabled_instances = sum(1 for i in instances if i.enabled)
            healthy_instances = sum(1 for i in instances if i.enabled and i.status in ["healthy", "running", "connected", "external", "active"])

            result["server_instances"] = {
                "total": total_instances,
                "enabled": enabled_instances,
                "healthy": healthy_instances,
            }

            # Discovered tools count
            tool_count = self.db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
            result["counts"]["discovered_tools"] = tool_count

            # Tool call analysis
            call_base = self.db.query(MCPToolCallLog).filter(
                MCPToolCallLog.timestamp >= cutoff_24h
            )
            if self.ecosystem_id:
                call_base = call_base.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)

            total_calls = call_base.count()
            successful = call_base.filter(MCPToolCallLog.success == True).count()
            failed = call_base.filter(MCPToolCallLog.success == False).count()

            result["tool_calls"] = {
                "total_24h": total_calls,
                "successful": successful,
                "failed": failed,
                "success_rate": round(successful / total_calls, 3) if total_calls > 0 else 0,
            }

            # Check success rate threshold
            success_rate = result["tool_calls"]["success_rate"]
            if success_rate < self.thresholds.TOOL_SUCCESS_RATE_CRITICAL:
                warnings.append({
                    "component": "mcp",
                    "issue": f"Low tool success rate: {success_rate*100:.1f}%",
                })
                recommendations.append("Investigate failing MCP tools")
            elif success_rate < self.thresholds.TOOL_SUCCESS_RATE_WARN:
                warnings.append({
                    "component": "mcp",
                    "issue": f"Below-optimal tool success rate: {success_rate*100:.1f}%",
                })

            # Top tools by usage
            tool_usage = self.db.query(
                MCPToolCallLog.tool_name,
                func.count(MCPToolCallLog.id).label("count"),
                func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("success"),
                func.avg(MCPToolCallLog.duration_ms).label("avg_duration")
            ).filter(
                MCPToolCallLog.timestamp >= cutoff_24h
            )
            if self.ecosystem_id:
                tool_usage = tool_usage.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)
            tool_usage = tool_usage.group_by(MCPToolCallLog.tool_name).order_by(
                desc(func.count(MCPToolCallLog.id))
            ).limit(20).all()

            result["by_tool"] = {
                row.tool_name: {
                    "calls": row.count,
                    "success": row.success or 0,
                    "success_rate": round((row.success or 0) / row.count, 2) if row.count > 0 else 0,
                    "avg_duration_ms": round(row.avg_duration, 2) if row.avg_duration else None,
                }
                for row in tool_usage
            }

            # Failing tools (low success rate)
            result["failing_tools"] = [
                {"tool": name, **stats}
                for name, stats in result["by_tool"].items()
                if stats["calls"] >= 5 and stats["success_rate"] < 0.8
            ]

            # Slowest tools
            result["slowest_tools"] = sorted(
                [
                    {"tool": name, "avg_duration_ms": stats["avg_duration_ms"]}
                    for name, stats in result["by_tool"].items()
                    if stats["avg_duration_ms"] is not None
                ],
                key=lambda x: x["avg_duration_ms"],
                reverse=True
            )[:10]

            # Health indicator
            status = "healthy"
            if healthy_instances < enabled_instances:
                status = "degraded"
            if success_rate < self.thresholds.TOOL_SUCCESS_RATE_CRITICAL:
                status = "degraded"
            if healthy_instances == 0 and enabled_instances > 0:
                status = "critical"

            indicators.append(HealthIndicator(
                name="mcp",
                status=status,
                value=f"{success_rate*100:.1f}% success",
                message=f"{total_calls} calls, {healthy_instances}/{enabled_instances} healthy servers",
                details={
                    "discovered_tools": tool_count,
                    "failing_tools_count": len(result["failing_tools"]),
                },
            ))

        except Exception as e:
            logger.error(f"Failed to collect MCP analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # CONTENT ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_content_analysis(self) -> Dict[str, Any]:
        """Collect content/RAG system metrics."""
        from modules.models import Content, ContentCategory

        result = {
            "counts": {},
            "by_category": {},
            "by_status": {},
            "vector_processing": {},
        }

        try:
            # Content counts
            content_query = self.db.query(Content)
            if self.ecosystem_id:
                content_query = content_query.filter(Content.ecosystem_id == self.ecosystem_id)

            total = content_query.count()
            result["counts"]["total_documents"] = total

            # By category
            cat_counts = self.db.query(
                Content.category,
                func.count(Content.id)
            )
            if self.ecosystem_id:
                cat_counts = cat_counts.filter(Content.ecosystem_id == self.ecosystem_id)
            cat_counts = cat_counts.group_by(Content.category).all()
            result["by_category"] = {cat or "uncategorized": count for cat, count in cat_counts}

            # Vector processing status
            status_counts = self.db.query(
                Content.vector_processing_status,
                func.count(Content.id)
            )
            if self.ecosystem_id:
                status_counts = status_counts.filter(Content.ecosystem_id == self.ecosystem_id)
            status_counts = status_counts.group_by(Content.vector_processing_status).all()
            result["vector_processing"] = {status or "none": count for status, count in status_counts}

            # Category definitions
            result["counts"]["categories"] = self.db.query(func.count(ContentCategory.id)).scalar() or 0

        except Exception as e:
            logger.error(f"Failed to collect content analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # INTEGRITY RESULTS
    # ---------------------------------------------------------------------------

    def _collect_integrity_results(self, mode: str = "light") -> Dict[str, Any]:
        """Run or fetch latest integrity check results."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        critical_issues = []
        warnings = []
        recommendations = []

        result = {
            "mode": mode,
            "checks": [],
            "summary": {},
            "critical_issues": critical_issues,
            "warnings": warnings,
            "recommendations": recommendations,
        }

        try:
            service = PlatformIntegrityService(self.db)
            scope = "ecosystem" if self.ecosystem_id else "platform"

            checks = service.run_checks(
                scope=scope,
                mode=mode,
                ecosystem_id=self.ecosystem_id
            )

            # Process results
            passed = 0
            warned = 0
            failed = 0

            for check in checks:
                if check.status == "pass":
                    passed += 1
                elif check.status == "warn":
                    warned += 1
                    warnings.append({
                        "component": "integrity",
                        "check": check.check_key,
                        "issue": check.message,
                    })
                    recommendations.extend(check.recommendations)
                else:  # fail
                    failed += 1
                    critical_issues.append({
                        "component": "integrity",
                        "check": check.check_key,
                        "issue": check.message,
                        "details": check.details,
                    })
                    recommendations.extend(check.recommendations)

            result["summary"] = {
                "total_checks": len(checks),
                "passed": passed,
                "warned": warned,
                "failed": failed,
            }

            result["checks"] = [
                {
                    "key": c.check_key,
                    "status": c.status,
                    "message": c.message,
                    "details": c.details,
                    "recommendations": c.recommendations,
                }
                for c in checks
            ]

        except Exception as e:
            logger.error(f"Failed to collect integrity results: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # LOG ANALYSIS
    # ---------------------------------------------------------------------------

    def _collect_log_analysis(
        self,
        cutoff_1h: datetime,
        cutoff_6h: datetime,
        cutoff_24h: datetime,
    ) -> Dict[str, Any]:
        """Collect detailed log analysis."""
        from modules.models import LogEntry

        result = {
            "volume": {},
            "by_level": {},
            "by_component": {},
            "patterns": {},
        }

        try:
            # Log volume
            base = self.db.query(LogEntry)
            if self.ecosystem_id:
                base = base.filter(LogEntry.ecosystem_id == self.ecosystem_id)

            result["volume"] = {
                "logs_1h": base.filter(LogEntry.timestamp >= cutoff_1h).count(),
                "logs_6h": base.filter(LogEntry.timestamp >= cutoff_6h).count(),
                "logs_24h": base.filter(LogEntry.timestamp >= cutoff_24h).count(),
            }

            # By level
            level_counts = self.db.query(
                LogEntry.level,
                func.count(LogEntry.id)
            ).filter(LogEntry.timestamp >= cutoff_24h)
            if self.ecosystem_id:
                level_counts = level_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            level_counts = level_counts.group_by(LogEntry.level).all()

            level_names = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
            result["by_level"] = {
                level_names.get(level, f"LEVEL_{level}"): count
                for level, count in level_counts
            }

            # By component (logger)
            component_counts = self.db.query(
                LogEntry.logger,
                func.count(LogEntry.id)
            ).filter(LogEntry.timestamp >= cutoff_24h)
            if self.ecosystem_id:
                component_counts = component_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            component_counts = component_counts.group_by(LogEntry.logger).order_by(
                desc(func.count(LogEntry.id))
            ).limit(15).all()
            result["by_component"] = {lgr or "unknown": count for lgr, count in component_counts}

            # Detect patterns (repeated error messages)
            error_patterns = self.db.query(
                LogEntry.message,
                func.count(LogEntry.id).label("count")
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_24h,
                LogEntry.message.isnot(None)
            )
            if self.ecosystem_id:
                error_patterns = error_patterns.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            error_patterns = error_patterns.group_by(LogEntry.message).having(
                func.count(LogEntry.id) >= 5
            ).order_by(desc(func.count(LogEntry.id))).limit(10).all()

            result["patterns"]["repeated_errors"] = [
                {"message": (msg or "")[:200], "count": count}
                for msg, count in error_patterns
            ]

        except Exception as e:
            logger.error(f"Failed to collect log analysis: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # CAPACITY METRICS
    # ---------------------------------------------------------------------------

    def _collect_capacity_metrics(self) -> Dict[str, Any]:
        """Collect system capacity metrics."""
        indicators = []
        warnings = []

        result = {
            "system": {},
            "indicators": indicators,
            "warnings": warnings,
        }

        try:
            import psutil

            # CPU
            result["system"]["cpu_percent"] = psutil.cpu_percent(interval=1)
            result["system"]["cpu_count"] = psutil.cpu_count()

            # Memory
            mem = psutil.virtual_memory()
            result["system"]["memory_total_gb"] = round(mem.total / (1024**3), 2)
            result["system"]["memory_used_gb"] = round(mem.used / (1024**3), 2)
            result["system"]["memory_percent"] = mem.percent

            # Disk
            disk = psutil.disk_usage("/")
            result["system"]["disk_total_gb"] = round(disk.total / (1024**3), 2)
            result["system"]["disk_used_gb"] = round(disk.used / (1024**3), 2)
            result["system"]["disk_percent"] = round(disk.percent, 1)

            # Capacity health
            status = "healthy"
            if mem.percent > 90 or disk.percent > 90:
                status = "critical"
                warnings.append({
                    "component": "capacity",
                    "issue": f"High resource usage - Memory: {mem.percent}%, Disk: {disk.percent}%",
                })
            elif mem.percent > 80 or disk.percent > 80:
                status = "degraded"
                warnings.append({
                    "component": "capacity",
                    "issue": f"Elevated resource usage - Memory: {mem.percent}%, Disk: {disk.percent}%",
                })

            indicators.append(HealthIndicator(
                name="capacity",
                status=status,
                value=f"CPU: {result['system']['cpu_percent']}%",
                message=f"Memory: {mem.percent}%, Disk: {disk.percent}%",
            ))

        except ImportError:
            result["system"]["note"] = "psutil not available"
        except Exception as e:
            logger.error(f"Failed to collect capacity metrics: {e}")
            self._safe_rollback()
            result["error"] = str(e)

        return result

    # ---------------------------------------------------------------------------
    # HELPERS
    # ---------------------------------------------------------------------------

    def _compute_overall_status(
        self,
        indicators: List[HealthIndicator],
        critical_issues: List[Dict],
        warnings: List[Dict],
    ) -> Tuple[str, float]:
        """Compute overall system status and health score."""
        # Base score
        score = 100.0

        # Deduct for indicator status
        for ind in indicators:
            if ind.status == "critical":
                score -= 20
            elif ind.status == "degraded":
                score -= 10
            elif ind.status == "unknown":
                score -= 5

        # Deduct for issues
        score -= len(critical_issues) * 15
        score -= len(warnings) * 5

        # Clamp
        score = max(0, min(100, score))

        # Determine status
        if score >= 80:
            status = "healthy"
        elif score >= 50:
            status = "degraded"
        else:
            status = "critical"

        # Override if critical issues exist
        if critical_issues:
            status = "critical" if len(critical_issues) > 2 else "degraded"

        return status, round(score, 1)

    def _generate_summary(
        self,
        sections: Dict[str, Any],
        indicators: List[HealthIndicator],
        critical_issues: List[Dict],
        warnings: List[Dict],
    ) -> Dict[str, Any]:
        """Generate executive summary."""
        summary = {
            "indicator_counts": {
                "healthy": sum(1 for i in indicators if i.status == "healthy"),
                "degraded": sum(1 for i in indicators if i.status == "degraded"),
                "critical": sum(1 for i in indicators if i.status == "critical"),
                "unknown": sum(1 for i in indicators if i.status == "unknown"),
            },
            "issue_counts": {
                "critical": len(critical_issues),
                "warnings": len(warnings),
            },
            "key_metrics": {},
        }

        # Extract key metrics from sections
        if "entities" in sections:
            ent = sections["entities"]
            summary["key_metrics"]["agents"] = ent.get("core", {}).get("agents", 0)
            summary["key_metrics"]["ecosystems"] = ent.get("core", {}).get("ecosystems", 0)
            summary["key_metrics"]["conversations"] = ent.get("engagement", {}).get("conversations", 0)

        if "activity" in sections:
            act = sections["activity"].get("throughput", {})
            summary["key_metrics"]["messages_24h"] = act.get("messages_24h", 0)
            summary["key_metrics"]["workflows_24h"] = act.get("workflows_24h", 0)

        if "errors" in sections:
            err = sections["errors"].get("rates", {})
            summary["key_metrics"]["error_rate_per_hour"] = err.get("errors_per_hour", 0)

        if "mcp" in sections:
            mcp = sections["mcp"].get("tool_calls", {})
            summary["key_metrics"]["tool_success_rate"] = mcp.get("success_rate", 0)

        return summary

    def _get_app_version(self) -> str:
        """Get application version."""
        try:
            # Try to read from version file or git
            import subprocess
            result = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return "unknown"


# ---------------------------------------------------------------------------
# Convenience Functions
# ---------------------------------------------------------------------------

def generate_comprehensive_report(
    db: Session,
    ecosystem_id: Optional[int] = None,
    **kwargs
) -> ComprehensiveReport:
    """
    Convenience function to generate a comprehensive system report.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem filter
        **kwargs: Additional options for generate_report()

    Returns:
        ComprehensiveReport
    """
    service = ComprehensiveSystemReportService(db, ecosystem_id)
    return service.generate_report(**kwargs)


def format_report_for_cli(report: ComprehensiveReport) -> str:
    """
    Format a comprehensive report for CLI output.

    Args:
        report: The comprehensive report

    Returns:
        Formatted string for terminal display
    """
    lines = []

    # Header
    lines.append("=" * 100)
    lines.append("COMPREHENSIVE SYSTEM REPORT")
    lines.append("=" * 100)

    # Metadata
    meta = report.metadata
    lines.append(f"Generated: {meta.generated_at}")
    lines.append(f"Duration: {meta.generation_time_ms}ms")
    lines.append(f"Scope: {meta.scope}" + (f" (ecosystem_id={meta.ecosystem_id})" if meta.ecosystem_id else ""))
    lines.append(f"Host: {meta.hostname} | Environment: {meta.environment} | Version: {meta.version}")

    # Overall status
    lines.append("-" * 100)
    status_emoji = {"healthy": "✓", "degraded": "!", "critical": "✗"}.get(report.overall_status, "?")
    lines.append(f"Overall Status: [{status_emoji}] {report.overall_status.upper()} (Score: {report.health_score}/100)")
    lines.append("-" * 100)

    # Summary
    lines.append("")
    lines.append("SUMMARY")
    lines.append("-" * 50)
    ind = report.summary.get("indicator_counts", {})
    lines.append(f"Health Indicators: {ind.get('healthy', 0)} healthy, {ind.get('degraded', 0)} degraded, {ind.get('critical', 0)} critical")
    issues = report.summary.get("issue_counts", {})
    lines.append(f"Issues: {issues.get('critical', 0)} critical, {issues.get('warnings', 0)} warnings")

    km = report.summary.get("key_metrics", {})
    if km:
        lines.append("")
        lines.append("Key Metrics:")
        for key, value in km.items():
            lines.append(f"  - {key}: {value}")

    # Health Indicators
    lines.append("")
    lines.append("HEALTH INDICATORS")
    lines.append("-" * 50)
    for ind in report.health_indicators:
        emoji = {"healthy": "✓", "degraded": "!", "critical": "✗", "unknown": "?"}.get(ind.status, "?")
        lines.append(f"  [{emoji}] {ind.name}: {ind.message}")
        if ind.value:
            lines.append(f"      Value: {ind.value}")

    # Critical Issues
    if report.critical_issues:
        lines.append("")
        lines.append("CRITICAL ISSUES")
        lines.append("-" * 50)
        for issue in report.critical_issues:
            lines.append(f"  ✗ [{issue.get('component', 'unknown')}] {issue.get('issue', 'Unknown issue')}")

    # Warnings
    if report.warnings:
        lines.append("")
        lines.append("WARNINGS")
        lines.append("-" * 50)
        for warn in report.warnings[:15]:  # Limit display
            lines.append(f"  ! [{warn.get('component', 'unknown')}] {warn.get('issue', 'Unknown warning')}")
        if len(report.warnings) > 15:
            lines.append(f"  ... and {len(report.warnings) - 15} more warnings")

    # Detailed Sections
    sections = report.sections

    # Infrastructure
    if "infrastructure" in sections:
        lines.append("")
        lines.append("INFRASTRUCTURE")
        lines.append("-" * 50)
        infra = sections["infrastructure"]

        db_info = infra.get("database", {})
        lines.append(f"  Database: {'Connected' if db_info.get('connected') else 'DISCONNECTED'}")
        lines.append(f"    Migration: {db_info.get('migration_head', 'unknown')}")
        lines.append(f"    Pool: {db_info.get('pool_checkedout', 0)}/{db_info.get('pool_size', 0)} ({db_info.get('pool_exhaustion_pct', 0)}%)")

        redis_info = infra.get("redis", {})
        lines.append(f"  Redis: {'Connected' if redis_info.get('connected') else 'DISCONNECTED'}")
        lines.append(f"    Clients: {redis_info.get('connected_clients', 0)}, Memory: {redis_info.get('used_memory_mb', 0):.1f}MB")

        celery_info = infra.get("celery", {})
        lines.append(f"  Celery: {celery_info.get('worker_count', 0)} workers")
        lines.append(f"    Active: {celery_info.get('active_tasks', 0)}, Queue: {celery_info.get('queue_depth', 0)}")

        chroma_info = infra.get("vector_db", {})
        lines.append(f"  ChromaDB: {'Connected' if chroma_info.get('connected') else 'DISCONNECTED'}")
        if chroma_info.get("latency_ms"):
            lines.append(f"    Latency: {chroma_info.get('latency_ms')}ms")

    # Entities
    if "entities" in sections:
        lines.append("")
        lines.append("ENTITY COUNTS")
        lines.append("-" * 50)
        ent = sections["entities"]

        core = ent.get("core", {})
        lines.append(f"  Core: {core.get('ecosystems', 0)} ecosystems, {core.get('users', 0)} users, {core.get('agents', 0)} agents")

        eng = ent.get("engagement", {})
        lines.append(f"  Engagement: {eng.get('conversations', 0)} conversations, {eng.get('messages', 0)} messages")

        auto = ent.get("automation", {})
        lines.append(f"  Automation: {auto.get('workflows', 0)} workflows ({auto.get('workflow_templates', 0)} templates, {auto.get('workflow_shared', 0)} shared), {auto.get('tasks', 0)} tasks, {auto.get('memories', 0)} memories")

        mcp = ent.get("mcp", {})
        lines.append(f"  MCP: {mcp.get('server_instances', 0)} instances, {mcp.get('discovered_tools', 0)} tools, {mcp.get('tool_calls', 0)} calls")

    # Activity
    if "activity" in sections:
        lines.append("")
        lines.append("ACTIVITY (24h)")
        lines.append("-" * 50)
        act = sections["activity"]
        tp = act.get("throughput", {})
        lines.append(f"  Messages: {tp.get('messages_24h', 0)} ({tp.get('messages_per_hour', 0)}/hour)")
        lines.append(f"  Workflows: {tp.get('workflows_24h', 0)} ({tp.get('workflows_per_hour', 0)}/hour)")
        lines.append(f"  Tool Calls: {tp.get('tool_calls_24h', 0)}")

        trends = act.get("trends", {})
        if trends.get("direction"):
            lines.append(f"  Trend: {trends.get('direction')}")

    # Errors
    if "errors" in sections:
        lines.append("")
        lines.append("ERROR ANALYSIS")
        lines.append("-" * 50)
        err = sections["errors"]
        counts = err.get("counts", {})
        rates = err.get("rates", {})

        lines.append(f"  Errors (24h): {counts.get('errors_24h', 0)}")
        lines.append(f"  Critical (24h): {counts.get('critical_24h', 0)}")
        lines.append(f"  Rate: {rates.get('errors_per_hour', 0)}/hour")

        trends = err.get("trends", {})
        if trends.get("direction"):
            lines.append(f"  Trend: {trends.get('direction')} ({trends.get('change_pct', 0):+.1f}%)")

        by_type = err.get("by_error_type", {})
        if by_type:
            lines.append(f"  Top Error Types:")
            for etype, count in list(by_type.items())[:5]:
                lines.append(f"    - {etype}: {count}")

    # Tasks
    if "tasks" in sections:
        lines.append("")
        lines.append("TASK PROCESSING")
        lines.append("-" * 50)
        tasks = sections["tasks"]
        counts = tasks.get("counts", {})
        by_status = tasks.get("by_status", {})

        lines.append(f"  Total Tasks: {counts.get('total', 0)}")
        lines.append(f"  By Status: completed={by_status.get('completed', 0)}, running={by_status.get('running', 0)}, failed={by_status.get('failed', 0)}")
        lines.append(f"  Completion Rate: {counts.get('completion_rate', 0)*100:.1f}%")

        stuck = tasks.get("stuck_tasks", [])
        if stuck:
            lines.append(f"  Stuck Tasks: {len(stuck)}")

    # Workflows
    if "workflows" in sections:
        lines.append("")
        lines.append("WORKFLOW EXECUTION")
        lines.append("-" * 50)
        wf = sections["workflows"]
        counts = wf.get("counts", {})
        perf = wf.get("performance", {})

        lines.append(f"  Executions (24h): {counts.get('total_24h', 0)}")
        lines.append(f"  Success Rate: {counts.get('success_rate', 0)*100:.1f}%")
        if perf.get("avg_duration_ms"):
            lines.append(f"  Avg Duration: {perf.get('avg_duration_ms', 0)/1000:.1f}s")

        stuck = wf.get("stuck_executions", [])
        if stuck:
            lines.append(f"  Stuck: {len(stuck)}")

    # MCP
    if "mcp" in sections:
        lines.append("")
        lines.append("MCP TOOLS")
        lines.append("-" * 50)
        mcp = sections["mcp"]
        servers = mcp.get("server_instances", {})
        calls = mcp.get("tool_calls", {})

        lines.append(f"  Servers: {servers.get('healthy', 0)}/{servers.get('enabled', 0)} healthy")
        lines.append(f"  Discovered Tools: {mcp.get('counts', {}).get('discovered_tools', 0)}")
        lines.append(f"  Tool Calls (24h): {calls.get('total_24h', 0)}")
        lines.append(f"  Success Rate: {calls.get('success_rate', 0)*100:.1f}%")

        failing = mcp.get("failing_tools", [])
        if failing:
            lines.append(f"  Failing Tools: {len(failing)}")
            for ft in failing[:3]:
                lines.append(f"    - {ft.get('tool')}: {ft.get('success_rate', 0)*100:.0f}% success")

    # Integrity
    if "integrity" in sections:
        lines.append("")
        lines.append("INTEGRITY CHECKS")
        lines.append("-" * 50)
        integ = sections["integrity"]
        summary = integ.get("summary", {})

        lines.append(f"  Total Checks: {summary.get('total_checks', 0)}")
        lines.append(f"  Passed: {summary.get('passed', 0)}, Warned: {summary.get('warned', 0)}, Failed: {summary.get('failed', 0)}")

        # Show failed checks with details
        checks = integ.get("checks", [])
        failed_checks = [c for c in checks if c.get("status") == "fail"]
        if failed_checks:
            lines.append("")
            lines.append("  FAILED CHECKS (Critical):")
            for c in failed_checks[:10]:
                lines.append(f"    ✗ {c.get('key')}: {c.get('message')}")
                # Show details for critical checks (especially agent health)
                details = c.get("details")
                if details:
                    if isinstance(details, dict):
                        # Agent health details - show which agents are unhealthy
                        if "unhealthy_agents" in details:
                            for agent_info in details["unhealthy_agents"][:5]:
                                agent_name = agent_info.get("agent_name") or agent_info.get("agent_slug", "unknown")
                                issues = agent_info.get("issues", [])
                                error_rate = agent_info.get("error_rate")
                                tool_failure_rate = agent_info.get("tool_failure_rate")
                                lines.append(f"      → Agent: {agent_name}")
                                if issues:
                                    lines.append(f"        Issues: {', '.join(issues)}")
                                if error_rate is not None:
                                    lines.append(f"        Error rate: {error_rate*100:.1f}%")
                                if tool_failure_rate is not None:
                                    lines.append(f"        Tool failure rate: {tool_failure_rate*100:.1f}%")
                            if len(details.get("unhealthy_agents", [])) > 5:
                                lines.append(f"      ... and {len(details['unhealthy_agents']) - 5} more agents")
                        # Generic details - show key-value pairs
                        elif "count" in details or "violations" in details:
                            for key, val in details.items():
                                if isinstance(val, (list, dict)) and len(str(val)) > 100:
                                    lines.append(f"      {key}: ({len(val) if isinstance(val, list) else 'complex'} items)")
                                else:
                                    lines.append(f"      {key}: {val}")
                    elif isinstance(details, list):
                        for item in details[:3]:
                            lines.append(f"      - {item}")
                        if len(details) > 3:
                            lines.append(f"      ... and {len(details) - 3} more")
                # Show recommendations for this check
                recs = c.get("recommendations", [])
                if recs:
                    lines.append(f"      Recommendations:")
                    for rec in recs[:2]:
                        lines.append(f"        • {rec}")

        # Show warning checks with details
        warn_checks = [c for c in checks if c.get("status") == "warn"]
        if warn_checks:
            lines.append("")
            lines.append("  WARNING CHECKS:")
            for c in warn_checks[:10]:
                lines.append(f"    ! {c.get('key')}: {c.get('message')}")
                # Show details for important warnings
                details = c.get("details")
                if details and isinstance(details, dict):
                    # Show memory issues
                    if "no_memories_despite_activity" in str(c.get("key", "")):
                        lines.append(f"      Messages in 24h: {details.get('messages_24h', 'unknown')}")
                    # Show error rate details
                    if "error_rate" in details:
                        lines.append(f"      Error rate: {details.get('error_rate')}")
                    # Show top errors
                    if "top_errors" in details:
                        lines.append(f"      Top errors:")
                        for err in details.get("top_errors", [])[:3]:
                            if isinstance(err, dict):
                                lines.append(f"        - {err.get('type', 'unknown')}: {err.get('count', 0)}")
                            else:
                                lines.append(f"        - {err}")
            if len(warn_checks) > 10:
                lines.append(f"    ... and {len(warn_checks) - 10} more warnings")

    # Capacity
    if "capacity" in sections:
        lines.append("")
        lines.append("SYSTEM CAPACITY")
        lines.append("-" * 50)
        cap = sections["capacity"].get("system", {})

        lines.append(f"  CPU: {cap.get('cpu_percent', 0)}% ({cap.get('cpu_count', 0)} cores)")
        lines.append(f"  Memory: {cap.get('memory_used_gb', 0):.1f}/{cap.get('memory_total_gb', 0):.1f}GB ({cap.get('memory_percent', 0)}%)")
        lines.append(f"  Disk: {cap.get('disk_used_gb', 0):.1f}/{cap.get('disk_total_gb', 0):.1f}GB ({cap.get('disk_percent', 0)}%)")

    # Recommendations
    if report.recommendations:
        lines.append("")
        lines.append("RECOMMENDATIONS")
        lines.append("-" * 50)
        for rec in report.recommendations[:10]:
            lines.append(f"  → {rec}")

    # Footer
    lines.append("")
    lines.append("=" * 100)

    return "\n".join(lines)
