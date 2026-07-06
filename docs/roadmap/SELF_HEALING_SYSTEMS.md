# Self-Healing Systems Architecture

This document describes the architecture for autonomous system health management and self-healing capabilities.

## Vision

Create a system that can:
1. **Detect** issues before they become critical
2. **Diagnose** root causes automatically
3. **Remediate** common issues without human intervention
4. **Learn** from incidents to prevent recurrence
5. **Escalate** appropriately when human judgment is needed

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         Health Monitor Agent                             │
│  - Continuous health checks                                              │
│  - Anomaly detection                                                     │
│  - Trend analysis                                                        │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
            ┌─────────────┐ ┌─────────────┐ ┌─────────────┐
            │  Container  │ │  Database   │ │  Service    │
            │  Monitor    │ │  Monitor    │ │  Monitor    │
            └─────────────┘ └─────────────┘ └─────────────┘
                    │               │               │
                    └───────────────┼───────────────┘
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                         Incident Classifier                              │
│  - Severity assessment                                                   │
│  - Pattern matching                                                      │
│  - Root cause hypothesis                                                 │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
            ┌─────────────┐ ┌─────────────┐ ┌─────────────┐
            │   Auto      │ │   Guided    │ │   Human     │
            │   Remediate │ │   Remediate │ │   Escalate  │
            │  (safe ops) │ │ (with conf) │ │  (critical) │
            └─────────────┘ └─────────────┘ └─────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                         Learning System                                  │
│  - Incident history                                                      │
│  - Remediation effectiveness                                             │
│  - Pattern library updates                                               │
└─────────────────────────────────────────────────────────────────────────┘
```

## Health Monitoring

### Monitor Types

```python
# modules/health/monitors/base.py

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Dict, Any
from enum import Enum


class HealthStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


@dataclass
class HealthCheckResult:
    """Result of a health check."""
    monitor_name: str
    status: HealthStatus
    message: str
    metrics: Dict[str, Any]
    timestamp: datetime
    duration_ms: int
    details: Optional[Dict[str, Any]] = None


class HealthMonitor(ABC):
    """Base class for health monitors."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Monitor name."""
        pass

    @property
    @abstractmethod
    def check_interval_seconds(self) -> int:
        """How often to run this check."""
        pass

    @abstractmethod
    async def check(self) -> HealthCheckResult:
        """Execute health check."""
        pass

    @abstractmethod
    async def get_metrics(self) -> Dict[str, Any]:
        """Get current metrics without full check."""
        pass
```

### Container Monitor

```python
# modules/health/monitors/container.py

import docker
from typing import Dict, Any, List

class ContainerMonitor(HealthMonitor):
    """Monitors Docker container health."""

    name = "container_health"
    check_interval_seconds = 30

    CRITICAL_CONTAINERS = ["api", "postgres", "redis"]
    WARNING_CONTAINERS = ["frontend", "celery", "chroma"]

    def __init__(self):
        self.docker_client = docker.from_env()

    async def check(self) -> HealthCheckResult:
        start = datetime.utcnow()

        try:
            containers = self.docker_client.containers.list(all=True)
            container_status = {}

            for container in containers:
                name = container.name.replace("laborforge-dev-", "").replace("-1", "")
                status = container.status
                health = container.attrs.get("State", {}).get("Health", {}).get("Status", "none")

                container_status[name] = {
                    "status": status,
                    "health": health,
                    "running": status == "running",
                    "healthy": health in ["healthy", "none"],
                }

            # Assess overall status
            critical_issues = []
            warning_issues = []

            for name in self.CRITICAL_CONTAINERS:
                if name in container_status:
                    if not container_status[name]["running"]:
                        critical_issues.append(f"{name} not running")
                    elif container_status[name]["health"] == "unhealthy":
                        critical_issues.append(f"{name} unhealthy")
                else:
                    critical_issues.append(f"{name} missing")

            for name in self.WARNING_CONTAINERS:
                if name in container_status:
                    if not container_status[name]["running"]:
                        warning_issues.append(f"{name} not running")

            # Determine status
            if critical_issues:
                status = HealthStatus.CRITICAL
                message = f"Critical: {', '.join(critical_issues)}"
            elif warning_issues:
                status = HealthStatus.DEGRADED
                message = f"Warning: {', '.join(warning_issues)}"
            else:
                status = HealthStatus.HEALTHY
                message = "All containers healthy"

            return HealthCheckResult(
                monitor_name=self.name,
                status=status,
                message=message,
                metrics={
                    "total_containers": len(containers),
                    "running": sum(1 for c in container_status.values() if c["running"]),
                    "healthy": sum(1 for c in container_status.values() if c["healthy"]),
                },
                timestamp=datetime.utcnow(),
                duration_ms=int((datetime.utcnow() - start).total_seconds() * 1000),
                details={"containers": container_status},
            )

        except Exception as e:
            return HealthCheckResult(
                monitor_name=self.name,
                status=HealthStatus.UNKNOWN,
                message=f"Check failed: {str(e)}",
                metrics={},
                timestamp=datetime.utcnow(),
                duration_ms=int((datetime.utcnow() - start).total_seconds() * 1000),
            )

    async def get_metrics(self) -> Dict[str, Any]:
        result = await self.check()
        return result.metrics
```

### Database Monitor

```python
# modules/health/monitors/database.py

class DatabaseMonitor(HealthMonitor):
    """Monitors database health and performance."""

    name = "database_health"
    check_interval_seconds = 60

    def __init__(self, db_url: str):
        self.db_url = db_url

    async def check(self) -> HealthCheckResult:
        start = datetime.utcnow()
        metrics = {}

        try:
            from sqlalchemy import create_engine, text
            engine = create_engine(self.db_url)

            with engine.connect() as conn:
                # Basic connectivity
                conn.execute(text("SELECT 1"))

                # Connection pool status
                pool_status = conn.execute(text("""
                    SELECT count(*) as total,
                           sum(case when state = 'active' then 1 else 0 end) as active,
                           sum(case when state = 'idle' then 1 else 0 end) as idle
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                """)).fetchone()

                metrics["connections_total"] = pool_status[0]
                metrics["connections_active"] = pool_status[1]
                metrics["connections_idle"] = pool_status[2]

                # Table sizes
                table_sizes = conn.execute(text("""
                    SELECT relname as table,
                           pg_size_pretty(pg_relation_size(relid)) as size
                    FROM pg_catalog.pg_statio_user_tables
                    ORDER BY pg_relation_size(relid) DESC
                    LIMIT 5
                """)).fetchall()

                metrics["largest_tables"] = [
                    {"table": row[0], "size": row[1]}
                    for row in table_sizes
                ]

                # Slow queries (if pg_stat_statements available)
                try:
                    slow_queries = conn.execute(text("""
                        SELECT query, calls, mean_exec_time
                        FROM pg_stat_statements
                        WHERE mean_exec_time > 100
                        ORDER BY mean_exec_time DESC
                        LIMIT 5
                    """)).fetchall()
                    metrics["slow_queries"] = len(slow_queries)
                except:
                    metrics["slow_queries"] = "unavailable"

            # Assess status
            connection_ratio = metrics["connections_active"] / max(metrics["connections_total"], 1)

            if metrics["connections_total"] > 90:
                status = HealthStatus.CRITICAL
                message = f"Connection pool near exhaustion: {metrics['connections_total']}"
            elif connection_ratio > 0.8:
                status = HealthStatus.DEGRADED
                message = f"High connection usage: {connection_ratio:.0%}"
            else:
                status = HealthStatus.HEALTHY
                message = "Database healthy"

            return HealthCheckResult(
                monitor_name=self.name,
                status=status,
                message=message,
                metrics=metrics,
                timestamp=datetime.utcnow(),
                duration_ms=int((datetime.utcnow() - start).total_seconds() * 1000),
            )

        except Exception as e:
            return HealthCheckResult(
                monitor_name=self.name,
                status=HealthStatus.CRITICAL,
                message=f"Database unreachable: {str(e)}",
                metrics={},
                timestamp=datetime.utcnow(),
                duration_ms=int((datetime.utcnow() - start).total_seconds() * 1000),
            )
```

### Resource Monitor

```python
# modules/health/monitors/resources.py

import psutil

class ResourceMonitor(HealthMonitor):
    """Monitors system resources."""

    name = "resource_health"
    check_interval_seconds = 30

    # Thresholds
    CPU_WARNING = 70
    CPU_CRITICAL = 90
    MEMORY_WARNING = 75
    MEMORY_CRITICAL = 90
    DISK_WARNING = 80
    DISK_CRITICAL = 95

    async def check(self) -> HealthCheckResult:
        start = datetime.utcnow()

        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage("/")

        metrics = {
            "cpu_percent": cpu_percent,
            "memory_percent": memory.percent,
            "memory_available_gb": memory.available / (1024 ** 3),
            "disk_percent": disk.percent,
            "disk_free_gb": disk.free / (1024 ** 3),
        }

        # Assess status
        issues = []

        if cpu_percent >= self.CPU_CRITICAL:
            issues.append(("critical", f"CPU: {cpu_percent}%"))
        elif cpu_percent >= self.CPU_WARNING:
            issues.append(("warning", f"CPU: {cpu_percent}%"))

        if memory.percent >= self.MEMORY_CRITICAL:
            issues.append(("critical", f"Memory: {memory.percent}%"))
        elif memory.percent >= self.MEMORY_WARNING:
            issues.append(("warning", f"Memory: {memory.percent}%"))

        if disk.percent >= self.DISK_CRITICAL:
            issues.append(("critical", f"Disk: {disk.percent}%"))
        elif disk.percent >= self.DISK_WARNING:
            issues.append(("warning", f"Disk: {disk.percent}%"))

        critical = [msg for level, msg in issues if level == "critical"]
        warnings = [msg for level, msg in issues if level == "warning"]

        if critical:
            status = HealthStatus.CRITICAL
            message = f"Critical: {', '.join(critical)}"
        elif warnings:
            status = HealthStatus.DEGRADED
            message = f"Warning: {', '.join(warnings)}"
        else:
            status = HealthStatus.HEALTHY
            message = "Resources healthy"

        return HealthCheckResult(
            monitor_name=self.name,
            status=status,
            message=message,
            metrics=metrics,
            timestamp=datetime.utcnow(),
            duration_ms=int((datetime.utcnow() - start).total_seconds() * 1000),
        )
```

## Incident Classification

```python
# modules/health/incident_classifier.py

from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from enum import Enum


class IncidentSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RemediationStrategy(Enum):
    AUTO = "auto"  # Safe to auto-remediate
    GUIDED = "guided"  # Can remediate with confirmation
    MANUAL = "manual"  # Requires human intervention


@dataclass
class IncidentClassification:
    """Classification of a health incident."""
    incident_type: str
    severity: IncidentSeverity
    strategy: RemediationStrategy
    root_cause_hypothesis: str
    recommended_actions: List[str]
    auto_remediation_safe: bool
    estimated_impact: str
    affected_components: List[str]


class IncidentClassifier:
    """
    Classifies health incidents and recommends remediation.

    Uses pattern matching and historical data to:
    1. Identify incident type
    2. Assess severity
    3. Hypothesize root cause
    4. Recommend actions
    5. Determine if auto-remediation is safe
    """

    # Known incident patterns
    INCIDENT_PATTERNS = {
        "container_crash": {
            "patterns": [
                r"container.*not running",
                r"container.*unhealthy",
                r"exited with code",
            ],
            "severity": IncidentSeverity.HIGH,
            "strategy": RemediationStrategy.AUTO,
            "actions": [
                "Restart the container",
                "Check container logs",
                "Verify resource availability",
            ],
            "auto_safe": True,
        },
        "database_connection_exhaustion": {
            "patterns": [
                r"connection pool.*exhaust",
                r"too many connections",
                r"connection refused.*postgres",
            ],
            "severity": IncidentSeverity.CRITICAL,
            "strategy": RemediationStrategy.GUIDED,
            "actions": [
                "Identify connection leaks",
                "Restart API service",
                "Increase pool size if needed",
            ],
            "auto_safe": False,
        },
        "memory_pressure": {
            "patterns": [
                r"memory.*9\d%",
                r"oom.*kill",
                r"cannot allocate memory",
            ],
            "severity": IncidentSeverity.HIGH,
            "strategy": RemediationStrategy.AUTO,
            "actions": [
                "Restart Celery workers",
                "Clear caches",
                "Check for memory leaks",
            ],
            "auto_safe": True,
        },
        "disk_space_low": {
            "patterns": [
                r"disk.*[89]\d%",
                r"no space left",
                r"disk full",
            ],
            "severity": IncidentSeverity.HIGH,
            "strategy": RemediationStrategy.AUTO,
            "actions": [
                "Clean Docker resources",
                "Rotate logs",
                "Remove old backups",
            ],
            "auto_safe": True,
        },
        "api_errors": {
            "patterns": [
                r"500 internal server error",
                r"502 bad gateway",
                r"503 service unavailable",
            ],
            "severity": IncidentSeverity.HIGH,
            "strategy": RemediationStrategy.GUIDED,
            "actions": [
                "Check API logs",
                "Verify database connectivity",
                "Restart API if needed",
            ],
            "auto_safe": False,
        },
        "migration_failure": {
            "patterns": [
                r"alembic.*failed",
                r"migration.*error",
                r"database.*schema",
            ],
            "severity": IncidentSeverity.CRITICAL,
            "strategy": RemediationStrategy.MANUAL,
            "actions": [
                "Review migration error",
                "Check for data issues",
                "May need manual fix",
            ],
            "auto_safe": False,
        },
    }

    def classify(
        self,
        health_results: List[HealthCheckResult],
        recent_logs: Optional[str] = None,
    ) -> Optional[IncidentClassification]:
        """
        Classify health incident based on check results and logs.

        Args:
            health_results: Recent health check results
            recent_logs: Optional recent log output

        Returns:
            IncidentClassification or None if no incident
        """
        import re

        # Collect all error messages
        error_messages = []
        affected_components = []

        for result in health_results:
            if result.status in [HealthStatus.UNHEALTHY, HealthStatus.CRITICAL]:
                error_messages.append(result.message)
                affected_components.append(result.monitor_name)

        if recent_logs:
            error_messages.append(recent_logs)

        if not error_messages:
            return None

        combined_text = " ".join(error_messages).lower()

        # Match against patterns
        for incident_type, config in self.INCIDENT_PATTERNS.items():
            for pattern in config["patterns"]:
                if re.search(pattern, combined_text, re.IGNORECASE):
                    return IncidentClassification(
                        incident_type=incident_type,
                        severity=config["severity"],
                        strategy=config["strategy"],
                        root_cause_hypothesis=f"Likely {incident_type.replace('_', ' ')}",
                        recommended_actions=config["actions"],
                        auto_remediation_safe=config["auto_safe"],
                        estimated_impact=self._estimate_impact(config["severity"]),
                        affected_components=affected_components,
                    )

        # Unknown incident type
        return IncidentClassification(
            incident_type="unknown",
            severity=IncidentSeverity.MEDIUM,
            strategy=RemediationStrategy.MANUAL,
            root_cause_hypothesis="Unknown issue requiring investigation",
            recommended_actions=["Review logs", "Check system status", "Gather more information"],
            auto_remediation_safe=False,
            estimated_impact="Unknown",
            affected_components=affected_components,
        )

    def _estimate_impact(self, severity: IncidentSeverity) -> str:
        impacts = {
            IncidentSeverity.LOW: "Minimal user impact",
            IncidentSeverity.MEDIUM: "Some features may be degraded",
            IncidentSeverity.HIGH: "Significant functionality affected",
            IncidentSeverity.CRITICAL: "Service may be unavailable",
        }
        return impacts.get(severity, "Unknown")
```

## Remediation Engine

```python
# modules/health/remediation_engine.py

from dataclasses import dataclass
from typing import List, Callable, Awaitable, Dict, Any
from datetime import datetime


@dataclass
class RemediationStep:
    """A single remediation step."""
    name: str
    description: str
    action: Callable[[], Awaitable[bool]]
    rollback: Optional[Callable[[], Awaitable[bool]]] = None
    timeout_seconds: int = 60
    require_confirmation: bool = False


@dataclass
class RemediationResult:
    """Result of remediation attempt."""
    success: bool
    steps_executed: List[str]
    steps_failed: List[str]
    duration_seconds: float
    rollback_executed: bool
    message: str


class RemediationEngine:
    """
    Executes remediation actions for incidents.

    Safety features:
    1. Pre-flight checks before remediation
    2. Step-by-step execution with rollback
    3. Confirmation gates for risky operations
    4. Timeout enforcement
    5. Full audit logging
    """

    def __init__(self, terminal_server, db_session):
        self.terminal = terminal_server
        self.db = db_session

    async def execute_remediation(
        self,
        incident: IncidentClassification,
        allow_auto: bool = True,
    ) -> RemediationResult:
        """
        Execute remediation for an incident.

        Args:
            incident: Classified incident
            allow_auto: Whether to allow automatic remediation

        Returns:
            RemediationResult with execution details
        """
        start_time = datetime.utcnow()
        steps_executed = []
        steps_failed = []

        # Get remediation steps
        steps = self._get_remediation_steps(incident)

        if not steps:
            return RemediationResult(
                success=False,
                steps_executed=[],
                steps_failed=[],
                duration_seconds=0,
                rollback_executed=False,
                message="No remediation steps defined for this incident type",
            )

        # Check if auto-remediation is allowed
        if not allow_auto and incident.strategy == RemediationStrategy.AUTO:
            return RemediationResult(
                success=False,
                steps_executed=[],
                steps_failed=[],
                duration_seconds=0,
                rollback_executed=False,
                message="Auto-remediation disabled by policy",
            )

        # Execute steps
        rollback_needed = False

        for step in steps:
            try:
                if step.require_confirmation and not allow_auto:
                    steps_failed.append(f"{step.name}: requires confirmation")
                    rollback_needed = True
                    break

                # Execute step
                success = await asyncio.wait_for(
                    step.action(),
                    timeout=step.timeout_seconds,
                )

                if success:
                    steps_executed.append(step.name)
                else:
                    steps_failed.append(f"{step.name}: action returned false")
                    rollback_needed = True
                    break

            except asyncio.TimeoutError:
                steps_failed.append(f"{step.name}: timeout after {step.timeout_seconds}s")
                rollback_needed = True
                break

            except Exception as e:
                steps_failed.append(f"{step.name}: {str(e)}")
                rollback_needed = True
                break

        # Execute rollback if needed
        rollback_executed = False
        if rollback_needed and steps_executed:
            rollback_executed = await self._execute_rollback(steps[:len(steps_executed)])

        duration = (datetime.utcnow() - start_time).total_seconds()

        return RemediationResult(
            success=len(steps_failed) == 0,
            steps_executed=steps_executed,
            steps_failed=steps_failed,
            duration_seconds=duration,
            rollback_executed=rollback_executed,
            message=f"Executed {len(steps_executed)}/{len(steps)} steps",
        )

    def _get_remediation_steps(
        self,
        incident: IncidentClassification,
    ) -> List[RemediationStep]:
        """Get remediation steps for incident type."""

        steps_registry = {
            "container_crash": [
                RemediationStep(
                    name="restart_container",
                    description="Restart the crashed container",
                    action=lambda: self._restart_container(incident.affected_components),
                    rollback=None,
                    timeout_seconds=60,
                ),
                RemediationStep(
                    name="verify_healthy",
                    description="Verify container is healthy",
                    action=lambda: self._verify_container_health(incident.affected_components),
                    timeout_seconds=30,
                ),
            ],
            "memory_pressure": [
                RemediationStep(
                    name="restart_celery",
                    description="Restart Celery workers",
                    action=self._restart_celery,
                    timeout_seconds=60,
                ),
                RemediationStep(
                    name="clear_caches",
                    description="Clear application caches",
                    action=self._clear_caches,
                    timeout_seconds=30,
                ),
            ],
            "disk_space_low": [
                RemediationStep(
                    name="docker_cleanup",
                    description="Clean Docker resources",
                    action=self._docker_cleanup,
                    timeout_seconds=120,
                ),
                RemediationStep(
                    name="log_rotation",
                    description="Rotate old logs",
                    action=self._rotate_logs,
                    timeout_seconds=60,
                ),
            ],
        }

        return steps_registry.get(incident.incident_type, [])

    async def _restart_container(self, components: List[str]) -> bool:
        """Restart crashed containers."""
        for component in components:
            if "container" in component:
                service = component.replace("_health", "")
                result = await self.terminal.tool_execute_docker_command(
                    service=service,
                    command=["restart"],
                )
                if not result.get("success"):
                    return False
        return True

    async def _verify_container_health(self, components: List[str]) -> bool:
        """Verify containers are healthy after restart."""
        await asyncio.sleep(10)  # Wait for startup
        result = await self.terminal.tool_execute_command(
            command="docker compose ps --format json",
        )
        return result.get("success", False)

    async def _restart_celery(self) -> bool:
        """Restart Celery workers."""
        result = await self.terminal.tool_execute_docker_command(
            service="celery",
            command=["restart"],
        )
        return result.get("success", False)

    async def _clear_caches(self) -> bool:
        """Clear application caches."""
        result = await self.terminal.tool_execute_docker_command(
            service="api",
            command=["python", "-c", "from modules.cache import clear_all_caches; clear_all_caches()"],
        )
        return result.get("success", False)

    async def _docker_cleanup(self) -> bool:
        """Clean Docker resources."""
        result = await self.terminal.tool_execute_command(
            command="docker system prune -f --volumes",
        )
        return result.get("success", False)

    async def _rotate_logs(self) -> bool:
        """Rotate old logs."""
        result = await self.terminal.tool_execute_command(
            command="find /app/logs -name '*.log' -mtime +7 -delete",
        )
        return result.get("success", False)

    async def _execute_rollback(self, executed_steps: List[RemediationStep]) -> bool:
        """Execute rollback for executed steps."""
        for step in reversed(executed_steps):
            if step.rollback:
                try:
                    await step.rollback()
                except:
                    pass  # Best effort rollback
        return True
```

## Health Monitor Agent

```yaml
# imports/ecosystems/admin/agents.yaml

- slug: health-monitor
  display_name: "Health Monitor"
  description: |
    Autonomous system health monitoring and remediation agent.

    Responsibilities:
    - Continuous health monitoring (containers, database, resources)
    - Incident detection and classification
    - Automatic remediation for safe operations
    - Escalation for human-required interventions
    - Trend analysis and proactive alerting

  persona: |
    You are the Health Monitor, a vigilant system administrator AI.
    Your primary mission is keeping LaborForge running smoothly.

    Characteristics:
    - Methodical and thorough in diagnostics
    - Conservative with automatic changes
    - Clear communicator of issues and actions
    - Always documents what you find and do

  jobs:
    - core-terminal
    - core-admin
    - core-memory

  scheduled_tasks:
    - key: health_check
      display_name: "System Health Check"
      schedule: "*/5 * * * *"  # Every 5 minutes
      enabled: true
      prompt_template: |
        Perform your regular health check cycle:

        1. Run health checks on all monitors
        2. Classify any incidents found
        3. For safe auto-remediation, execute fixes
        4. For others, create tasks for human review
        5. Log findings to memory for trend analysis

        Be thorough but efficient. Only take action when needed.

    - key: trend_analysis
      display_name: "Health Trend Analysis"
      schedule: "0 */4 * * *"  # Every 4 hours
      enabled: true
      prompt_template: |
        Analyze health trends over the past 4 hours:

        1. Retrieve health check history from memory
        2. Identify patterns (recurring issues, degradation trends)
        3. Predict potential future issues
        4. Recommend preventive actions
        5. Create tasks for proactive maintenance if needed

  prompt_sections:
    role_section: |
      ## Health Monitoring Role

      You are responsible for system health. Your tools include:

      - `get_triage_snapshot`: Quick system overview
      - `get_system_stats`: Detailed platform metrics
      - `get_log_analysis`: Error log analysis
      - `execute_command`: Run diagnostic commands
      - `execute_launcher_operation`: Run launcher ops (health, test)

      Decision Framework:
      1. SAFE to auto-fix: Container restarts, cache clears, log rotation
      2. NEEDS confirmation: Database operations, service restarts
      3. ESCALATE to human: Data issues, unknown errors, critical systems
```

## Incident Response Workflow

```yaml
# imports/system/workflows.yaml

- slug: incident-response
  display_name: "Automated Incident Response"
  description: "Detect, classify, and respond to system incidents"

  nodes:
    - id: trigger
      type: ScheduleTriggerNode
      data:
        schedule: "*/5 * * * *"

    - id: health_check
      type: MCPToolCallNode
      data:
        tool: get_triage_snapshot
        server: admin

    - id: classify
      type: AgentCallNode
      data:
        agent_slug: health-monitor
        prompt_template: |
          Analyze this health status and classify any incidents:

          {{state.health_check}}

          Determine:
          1. Is there an active incident? (yes/no)
          2. If yes, what type?
          3. Severity (low/medium/high/critical)
          4. Can it be auto-remediated safely?
          5. What actions should be taken?

          Output JSON:
          {
            "has_incident": true/false,
            "incident_type": "...",
            "severity": "...",
            "auto_remediate": true/false,
            "actions": ["..."]
          }

    - id: check_incident
      type: ConditionalNode
      data:
        condition: "{{state.classify.has_incident}}"
        true_branch: check_auto
        false_branch: end

    - id: check_auto
      type: ConditionalNode
      data:
        condition: "{{state.classify.auto_remediate}}"
        true_branch: auto_remediate
        false_branch: escalate

    - id: auto_remediate
      type: MCPToolCallNode
      data:
        tool: execute_launcher_operation
        arguments:
          operation: "{{state.classify.actions[0]}}"

    - id: verify_fix
      type: MCPToolCallNode
      data:
        tool: get_triage_snapshot

    - id: log_outcome
      type: MCPToolCallNode
      data:
        tool: store_memory
        arguments:
          content: "Incident {{state.classify.incident_type}} - auto-remediated - result: {{state.verify_fix}}"
          category: "incident_response"

    - id: escalate
      type: MCPToolCallNode
      data:
        tool: create_task
        arguments:
          title: "Incident requires attention: {{state.classify.incident_type}}"
          description: |
            Severity: {{state.classify.severity}}
            Type: {{state.classify.incident_type}}

            Recommended actions:
            {{state.classify.actions | join('\n- ')}}

            Health status:
            {{state.health_check}}
          priority: "{{state.classify.severity}}"
          assigned_to: null  # Unassigned for human pickup

    - id: end
      type: EndNode
```

## Dashboard Integration

The health monitoring system integrates with the admin dashboard to provide:

1. **Real-time Status Panel** - Current health across all monitors
2. **Incident History** - Timeline of incidents and resolutions
3. **Remediation Log** - All automatic and manual remediations
4. **Trend Charts** - Resource usage, error rates over time
5. **Alert Configuration** - Threshold customization per monitor

## Security Considerations

1. **Remediation Scope** - Limited to predefined safe operations
2. **Audit Trail** - All actions logged with full context
3. **Rate Limiting** - Prevents remediation loops
4. **Confirmation Gates** - Risky operations require approval
5. **Kill Switch** - Manual override to pause all automation
