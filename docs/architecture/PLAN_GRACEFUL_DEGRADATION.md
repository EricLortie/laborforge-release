# Graceful Degradation System - Implementation Plan

## Current Implementation Update

As of 2026-04, the active implementation has been refined beyond the original plan in a few important ways:

- the effective runtime ladder is now `load_state` -> `ecosystem paused/degraded` -> `platform degraded` -> `platform maintenance`
- admin ecosystem stopper conditions are treated as platform-impacting through `platform.admin_ecosystem_stopper`
- provider `budget` failures are persisted as explicit provider-health/circuit incidents with credit-specific notice copy
- background paths such as scheduled work and RAG now prefer deferred/paused semantics when provider-budget or admin-platform stopper conditions are active
- `GET /api/notices/capability-hints` and `/api/public/status` expose normalized degradation summaries so the frontend and operators do not have to infer state from loosely related notices

For the most current operator-facing behavior, also read:

- `docs/features/agent-resource-management/BATCH_LOAD_AND_AUTONOMY_CONTROLS.md`

## Overview

This plan ties together existing LaborForge systems to enable automatic degradation when critical failures occur. The platform already has:
- Comprehensive integrity checks with tiered severity
- Full notification system with multi-channel delivery
- Agent/ecosystem `enabled` fields for programmatic disable
- Extensive error tracking at platform/ecosystem/agent levels
- Circuit breakers for LLM providers with fallback chains
- System agents (Admin) that already monitor health

**Goal**: When error thresholds are crossed, automatically reduce functionality with clear messaging, and provide a path to recovery (human or agent-assisted).

---

## Multi-Tier Architecture

The system operates at two levels:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ TIER 0: INFRASTRUCTURE (nginx)                                              │
│ Handles: Container down, rebuilds, crashes, manual maintenance              │
│ Serves: Static maintenance page when upstream unavailable                   │
│ Trigger: File flag, upstream failure, or Docker orchestration              │
└─────────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────────┐
│ TIER 1: APPLICATION (API)                                                   │
│ Handles: App running but degraded (agents, ecosystems, providers)           │
│ Serves: Dynamic 503 responses with entity-specific messaging                │
│ Trigger: Threshold monitor service, integrity checks                        │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Phase 0: Infrastructure Maintenance (Nginx)

This phase provides maintenance mode coverage for scenarios where the application cannot respond:
- Container rebuilds (`docker compose build`)
- Database migrations
- API crashes or unresponsive states
- Manual maintenance windows

### 0.1 Nginx Container Configuration

**File**: `docker/nginx/Dockerfile`

```dockerfile
FROM nginx:alpine
COPY nginx.conf /etc/nginx/nginx.conf
COPY maintenance.html /usr/share/nginx/html/maintenance.html
COPY api-maintenance.json /usr/share/nginx/html/api-maintenance.json
# Create empty maintenance flag (disabled by default)
RUN touch /etc/nginx/maintenance_disabled
```

**File**: `docker/nginx/nginx.conf`

```nginx
events {
    worker_connections 1024;
}

http {
    include       /etc/nginx/mime.types;
    default_type  application/octet-stream;

    # Upstream definitions
    upstream api {
        server api:8000;
    }

    upstream frontend {
        server frontend:3000;
    }

    # Map to check maintenance mode
    map $request_uri $maintenance_response {
        default          /maintenance.html;
        ~^/api/          /api-maintenance.json;
        ~^/health        /api-maintenance.json;
    }

    server {
        listen 80;
        server_name _;

        # Health check endpoint for load balancers (always responds)
        location = /nginx-health {
            access_log off;
            return 200 "healthy\n";
            add_header Content-Type text/plain;
        }

        # Check for maintenance flag file
        set $maintenance 0;
        if (-f /etc/nginx/maintenance_enabled) {
            set $maintenance 1;
        }

        # API routes
        location /api/ {
            # If maintenance flag is set, return maintenance response
            if ($maintenance) {
                add_header Content-Type application/json;
                return 503 '{"available":false,"status":"maintenance","message":"LaborForge is undergoing scheduled maintenance. Services will be restored shortly.","retry_after":300}';
            }

            proxy_pass http://api;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;

            # WebSocket support
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";

            # Timeouts
            proxy_connect_timeout 60s;
            proxy_send_timeout 60s;
            proxy_read_timeout 300s;

            # Handle upstream failures gracefully
            error_page 502 503 504 = @api_unavailable;
        }

        # Health endpoint (bypass maintenance for monitoring)
        location = /health {
            proxy_pass http://api/health;
            proxy_connect_timeout 5s;
            proxy_read_timeout 5s;
            error_page 502 503 504 = @api_unavailable;
        }

        # API unavailable fallback
        location @api_unavailable {
            default_type application/json;
            return 503 '{"available":false,"status":"unavailable","message":"LaborForge API is temporarily unavailable. Please try again in a few moments.","retry_after":60}';
        }

        # Frontend routes
        location / {
            if ($maintenance) {
                return 503;
            }

            proxy_pass http://frontend;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;

            # WebSocket support for HMR
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";

            # Handle upstream failures
            error_page 502 503 504 /maintenance.html;
        }

        # Maintenance page
        location = /maintenance.html {
            root /usr/share/nginx/html;
            internal;
        }

        # Static maintenance assets
        location /maintenance-assets/ {
            root /usr/share/nginx/html;
        }
    }
}
```

### 0.2 Maintenance Page

**File**: `docker/nginx/maintenance.html`

```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>LaborForge - Maintenance</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            color: #e8e8e8;
        }
        .container {
            text-align: center;
            padding: 2rem;
            max-width: 600px;
        }
        .logo {
            font-size: 3rem;
            margin-bottom: 1rem;
            background: linear-gradient(90deg, #00d4ff, #7b2cbf);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        h1 {
            font-size: 1.8rem;
            margin-bottom: 1rem;
            color: #fff;
        }
        p {
            font-size: 1.1rem;
            line-height: 1.6;
            color: #b8b8b8;
            margin-bottom: 1.5rem;
        }
        .status {
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            background: rgba(255,255,255,0.1);
            padding: 0.75rem 1.5rem;
            border-radius: 50px;
            font-size: 0.9rem;
        }
        .pulse {
            width: 10px;
            height: 10px;
            background: #ffc107;
            border-radius: 50%;
            animation: pulse 2s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.5; transform: scale(1.2); }
        }
        .refresh {
            margin-top: 2rem;
            color: #888;
            font-size: 0.85rem;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="logo">⚒️ LaborForge</div>
        <h1>We'll be right back</h1>
        <p>
            LaborForge is currently undergoing scheduled maintenance to improve
            your experience. We'll be back online shortly.
        </p>
        <div class="status">
            <span class="pulse"></span>
            <span>Maintenance in progress</span>
        </div>
        <p class="refresh">
            This page will automatically refresh when services are restored.
        </p>
    </div>
    <script>
        // Auto-refresh every 30 seconds
        setTimeout(() => location.reload(), 30000);

        // Check API health periodically
        setInterval(async () => {
            try {
                const res = await fetch('/health', { timeout: 5000 });
                if (res.ok) {
                    location.reload();
                }
            } catch (e) {
                // Still down, continue waiting
            }
        }, 10000);
    </script>
</body>
</html>
```

### 0.3 API Maintenance Response

**File**: `docker/nginx/api-maintenance.json`

```json
{
    "available": false,
    "status": "maintenance",
    "message": "LaborForge is undergoing scheduled maintenance. Services will be restored shortly.",
    "retry_after": 300,
    "support_url": "https://laborforge.io/status"
}
```

### 0.4 Docker Compose Integration

**File**: `docker/docker-compose.dev.yml` (add nginx service)

```yaml
services:
  nginx:
    build:
      context: ./nginx
      dockerfile: Dockerfile
    container_name: laborforge-dev-nginx-1
    ports:
      - "80:80"
    volumes:
      # Allow runtime maintenance flag control
      - nginx-maintenance:/etc/nginx/maintenance
    depends_on:
      - api
      - frontend
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost/nginx-health"]
      interval: 30s
      timeout: 10s
      retries: 3

volumes:
  nginx-maintenance:
```

### 0.5 Maintenance Control Scripts

**File**: `scripts/maintenance.sh`

```bash
#!/bin/bash
# Maintenance mode control script

CONTAINER="laborforge-dev-nginx-1"
FLAG_FILE="/etc/nginx/maintenance_enabled"

case "$1" in
    enable)
        echo "Enabling maintenance mode..."
        docker exec $CONTAINER touch $FLAG_FILE
        docker exec $CONTAINER nginx -s reload
        echo "✓ Maintenance mode enabled"
        ;;
    disable)
        echo "Disabling maintenance mode..."
        docker exec $CONTAINER rm -f $FLAG_FILE
        docker exec $CONTAINER nginx -s reload
        echo "✓ Maintenance mode disabled"
        ;;
    status)
        if docker exec $CONTAINER test -f $FLAG_FILE 2>/dev/null; then
            echo "Maintenance mode: ENABLED"
        else
            echo "Maintenance mode: DISABLED"
        fi
        ;;
    *)
        echo "Usage: $0 {enable|disable|status}"
        exit 1
        ;;
esac
```

### 0.6 Launcher Integration

Add to launcher menu (Docker Management):
- "Enter Maintenance Mode" → runs `scripts/maintenance.sh enable`
- "Exit Maintenance Mode" → runs `scripts/maintenance.sh disable`
- "Check Maintenance Status" → runs `scripts/maintenance.sh status`

### 0.7 Pre-Rebuild Hook

**File**: `scripts/rebuild-with-maintenance.sh`

```bash
#!/bin/bash
# Rebuild containers with automatic maintenance mode

set -e

echo "=== Enabling maintenance mode ==="
./scripts/maintenance.sh enable

echo "=== Rebuilding containers ==="
docker compose -f docker/docker-compose.dev.yml build --no-cache "$@"

echo "=== Restarting containers ==="
docker compose -f docker/docker-compose.dev.yml up -d "$@"

echo "=== Waiting for API health ==="
for i in {1..30}; do
    if curl -sf http://localhost/health > /dev/null 2>&1; then
        echo "API is healthy!"
        break
    fi
    echo "Waiting... ($i/30)"
    sleep 2
done

echo "=== Disabling maintenance mode ==="
./scripts/maintenance.sh disable

echo "=== Rebuild complete ==="
```

### 0.8 GCP Load Balancer Integration (Production)

For production deployments with GCP HTTPS Load Balancer:

1. **Backend Health Check**: Configure LB to check `/health` endpoint
2. **Fallback Backend**: Add Cloud Storage bucket with `maintenance.html`
3. **URL Map Rule**: When primary backend unhealthy, route to storage bucket

```yaml
# GCP URL Map configuration (conceptual)
defaultService: projects/PROJECT/global/backendServices/laborforge-api
hostRules:
  - hosts: ["laborforge.io"]
    pathMatcher: main
pathMatchers:
  - name: main
    defaultService: projects/PROJECT/global/backendServices/laborforge-api
    # When backend unhealthy, LB will return 503
    # Custom error page served from Cloud Storage
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           THRESHOLD MONITOR SERVICE                          │
│  (New service that runs on a schedule, evaluates metrics against thresholds) │
└───────────────────────────────────┬─────────────────────────────────────────┘
                                    │
        ┌───────────────────────────┼───────────────────────────┐
        │                           │                           │
        ▼                           ▼                           ▼
┌───────────────┐         ┌─────────────────┐         ┌─────────────────┐
│ AGENT-LEVEL   │         │ ECOSYSTEM-LEVEL │         │ PLATFORM-LEVEL  │
│ Degradation   │         │ Degradation     │         │ Degradation     │
│               │         │                 │         │                 │
│ • Tool errors │         │ • LLM failures  │         │ • DB health     │
│ • Response    │         │ • Agg. agent    │         │ • Redis health  │
│   failures    │         │   failures      │         │ • Celery health │
│ • Model       │         │ • Workflow      │         │ • Critical      │
│   failures    │         │   failures      │         │   services      │
└───────┬───────┘         └────────┬────────┘         └────────┬────────┘
        │                          │                           │
        ▼                          ▼                           ▼
┌───────────────┐         ┌─────────────────┐         ┌─────────────────┐
│ ACTIONS:      │         │ ACTIONS:        │         │ ACTIONS:        │
│ • Disable     │         │ • Disable all   │         │ • Maintenance   │
│   agent       │         │   ecosystem     │         │   mode          │
│ • Notify      │         │   agents        │         │ • Block all     │
│   admins      │         │ • Notify        │         │   requests      │
│ • Log         │         │   admins        │         │ • Notify        │
│   incident    │         │ • Log incident  │         │ • Log incident  │
└───────────────┘         └─────────────────┘         └─────────────────┘
```

---

## Phase 1: Data Model & Constants

### 1.1 New Model: `DegradationState`

**File**: `modules/models.py`

```python
class DegradationState(Base):
    """Tracks degradation state for agents, ecosystems, or platform."""
    __tablename__ = "degradation_states"

    id = Column(Integer, primary_key=True)

    # Scope
    scope = Column(String(20), nullable=False)  # "agent", "ecosystem", "platform"
    entity_id = Column(Integer, nullable=True)  # agent_id or ecosystem_id (null for platform)

    # State
    status = Column(String(20), nullable=False, default="healthy")
    # Values: "healthy", "degraded", "disabled", "maintenance"

    # Cause tracking
    reason = Column(String(500), nullable=True)
    triggered_by = Column(String(50), nullable=True)  # "threshold_monitor", "admin", "integrity_check"
    trigger_metrics = Column(JSONB, default={})  # Snapshot of metrics that triggered

    # Thresholds that were crossed
    threshold_key = Column(String(100), nullable=True)  # e.g., "agent.error_rate"
    threshold_value = Column(Float, nullable=True)
    actual_value = Column(Float, nullable=True)

    # Timing
    degraded_at = Column(DateTime, nullable=True)
    disabled_at = Column(DateTime, nullable=True)
    recovered_at = Column(DateTime, nullable=True)

    # Recovery
    recovery_mode = Column(String(20), default="manual")  # "manual", "auto", "agent"
    recovery_attempts = Column(Integer, default=0)
    last_recovery_attempt_at = Column(DateTime, nullable=True)
    recovered_by = Column(String(100), nullable=True)  # "admin_agent", "user:123", "auto"

    # Notification tracking
    notification_sent = Column(Boolean, default=False)
    notification_id = Column(Integer, nullable=True)  # FK to Notification

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("idx_degradation_scope_entity", "scope", "entity_id"),
        Index("idx_degradation_status", "status"),
        UniqueConstraint("scope", "entity_id", name="uq_degradation_scope_entity"),
    )
```

### 1.2 Threshold Constants

**File**: `modules/services/degradation_thresholds.py` (new file)

```python
"""
Degradation thresholds - constants for now, configurable per-ecosystem later.
All thresholds use a rolling window (default 1 hour).
"""

from dataclasses import dataclass
from typing import Dict, Any

@dataclass
class ThresholdConfig:
    """Configuration for a single threshold."""
    key: str
    description: str
    warning_threshold: float  # Triggers "degraded" state
    critical_threshold: float  # Triggers "disabled" state
    window_minutes: int = 60
    min_sample_size: int = 10  # Need at least N events to evaluate
    recovery_threshold: float = None  # Must drop below this to auto-recover (optional)

# Agent-level thresholds
AGENT_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "error_rate": ThresholdConfig(
        key="agent.error_rate",
        description="Percentage of agent responses that result in errors",
        warning_threshold=10.0,  # 10% error rate = degraded
        critical_threshold=25.0,  # 25% error rate = disabled
        recovery_threshold=5.0,
    ),
    "tool_failure_rate": ThresholdConfig(
        key="agent.tool_failure_rate",
        description="Percentage of tool calls that fail",
        warning_threshold=20.0,
        critical_threshold=50.0,
        recovery_threshold=10.0,
    ),
    "llm_failure_rate": ThresholdConfig(
        key="agent.llm_failure_rate",
        description="Percentage of LLM calls that fail (after retries/fallbacks)",
        warning_threshold=15.0,
        critical_threshold=40.0,
        recovery_threshold=5.0,
    ),
    "consecutive_failures": ThresholdConfig(
        key="agent.consecutive_failures",
        description="Number of consecutive conversation failures",
        warning_threshold=3,
        critical_threshold=5,
        recovery_threshold=0,
        min_sample_size=1,
    ),
}

# Ecosystem-level thresholds
ECOSYSTEM_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "agent_degradation_rate": ThresholdConfig(
        key="ecosystem.agent_degradation_rate",
        description="Percentage of agents in degraded or disabled state",
        warning_threshold=25.0,  # 25% of agents degraded
        critical_threshold=50.0,  # 50% of agents disabled
        recovery_threshold=10.0,
    ),
    "overall_error_rate": ThresholdConfig(
        key="ecosystem.overall_error_rate",
        description="Aggregate error rate across all agents",
        warning_threshold=15.0,
        critical_threshold=30.0,
        recovery_threshold=5.0,
    ),
    "workflow_failure_rate": ThresholdConfig(
        key="ecosystem.workflow_failure_rate",
        description="Percentage of workflows that fail",
        warning_threshold=20.0,
        critical_threshold=40.0,
        recovery_threshold=10.0,
    ),
    "llm_provider_health": ThresholdConfig(
        key="ecosystem.llm_provider_health",
        description="Average health score of configured LLM providers",
        warning_threshold=0.7,  # Below 0.7 = degraded (inverted)
        critical_threshold=0.5,  # Below 0.5 = disabled
        recovery_threshold=0.85,
        min_sample_size=1,
    ),
}

# Platform-level thresholds
PLATFORM_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "db_health": ThresholdConfig(
        key="platform.db_health",
        description="Database connectivity and migration status",
        warning_threshold=0,  # Any failure = warning
        critical_threshold=1,  # Persistent failure = critical
        min_sample_size=1,
    ),
    "redis_health": ThresholdConfig(
        key="platform.redis_health",
        description="Redis connectivity",
        warning_threshold=0,
        critical_threshold=1,
        min_sample_size=1,
    ),
    "celery_health": ThresholdConfig(
        key="platform.celery_health",
        description="Celery worker availability",
        warning_threshold=0,
        critical_threshold=1,
        min_sample_size=1,
    ),
    "ecosystem_degradation_rate": ThresholdConfig(
        key="platform.ecosystem_degradation_rate",
        description="Percentage of ecosystems in degraded state",
        warning_threshold=25.0,
        critical_threshold=50.0,
        recovery_threshold=10.0,
    ),
    "integrity_check_failures": ThresholdConfig(
        key="platform.integrity_failures",
        description="Number of critical integrity check failures",
        warning_threshold=1,
        critical_threshold=3,
        recovery_threshold=0,
        min_sample_size=1,
    ),
}

def get_all_thresholds() -> Dict[str, Dict[str, ThresholdConfig]]:
    """Return all thresholds organized by scope."""
    return {
        "agent": AGENT_THRESHOLDS,
        "ecosystem": ECOSYSTEM_THRESHOLDS,
        "platform": PLATFORM_THRESHOLDS,
    }
```

---

## Phase 2: Threshold Monitor Service

### 2.1 Core Service

**File**: `modules/services/threshold_monitor_service.py` (new file)

```python
"""
ThresholdMonitorService - Evaluates metrics against thresholds and triggers degradation.

Runs on a schedule (every 5 minutes) and:
1. Collects metrics for agents, ecosystems, platform
2. Evaluates against configured thresholds
3. Triggers degradation actions when thresholds crossed
4. Triggers recovery when metrics return to healthy
"""

class ThresholdMonitorService:
    def __init__(self, db: Session):
        self.db = db
        self.notification_service = NotificationService(db, ecosystem_id=1)  # Admin ecosystem
        self.integrity_service = SystemIntegrityService(db)
        self.analytics_collector = AnalyticsCollector(db)

    async def run_evaluation(self) -> Dict[str, Any]:
        """Main entry point - evaluate all scopes."""
        results = {
            "platform": await self._evaluate_platform(),
            "ecosystems": await self._evaluate_all_ecosystems(),
            "agents": await self._evaluate_all_agents(),
            "summary": {},
        }
        results["summary"] = self._compute_summary(results)
        return results

    async def _evaluate_agent(self, agent: Agent) -> Optional[DegradationAction]:
        """Evaluate a single agent against thresholds."""
        metrics = self._collect_agent_metrics(agent)

        for key, threshold in AGENT_THRESHOLDS.items():
            value = metrics.get(key)
            if value is None or metrics.get("sample_size", 0) < threshold.min_sample_size:
                continue

            if value >= threshold.critical_threshold:
                return DegradationAction(
                    scope="agent",
                    entity_id=agent.id,
                    action="disable",
                    threshold=threshold,
                    actual_value=value,
                )
            elif value >= threshold.warning_threshold:
                return DegradationAction(
                    scope="agent",
                    entity_id=agent.id,
                    action="degrade",
                    threshold=threshold,
                    actual_value=value,
                )

        # Check for recovery
        current_state = self._get_current_state("agent", agent.id)
        if current_state and current_state.status in ("degraded", "disabled"):
            if self._check_recovery_conditions(current_state, metrics):
                return DegradationAction(
                    scope="agent",
                    entity_id=agent.id,
                    action="recover",
                    threshold=None,
                    actual_value=None,
                )

        return None

    def _collect_agent_metrics(self, agent: Agent) -> Dict[str, float]:
        """Collect metrics for threshold evaluation."""
        window = timedelta(hours=1)
        cutoff = datetime.utcnow() - window

        # Get conversation stats
        convos = self.db.query(Conversation).filter(
            Conversation.agent_id == agent.id,
            Conversation.created_at >= cutoff,
        ).all()

        # Get message stats with error tracking
        messages = self.db.query(Message).join(Conversation).filter(
            Conversation.agent_id == agent.id,
            Message.created_at >= cutoff,
            Message.role == "assistant",
        ).all()

        # Get tool call stats
        tool_calls = self.db.query(MCPToolCallLog).filter(
            MCPToolCallLog.agent_id == agent.id,
            MCPToolCallLog.timestamp >= cutoff,
        ).all()

        total_messages = len(messages)
        error_messages = sum(1 for m in messages if self._is_error_message(m))

        total_tools = len(tool_calls)
        failed_tools = sum(1 for t in tool_calls if not t.success)

        return {
            "error_rate": (error_messages / total_messages * 100) if total_messages > 0 else 0,
            "tool_failure_rate": (failed_tools / total_tools * 100) if total_tools > 0 else 0,
            "llm_failure_rate": self._get_llm_failure_rate(agent.id, cutoff),
            "consecutive_failures": self._get_consecutive_failures(agent.id),
            "sample_size": total_messages,
        }
```

### 2.2 Scheduled Task

**File**: `modules/seed_threshold_monitor_task.py` (new file)

```python
"""Seed the threshold monitor scheduled task."""

THRESHOLD_MONITOR_TASK = {
    "key": "threshold_monitor_evaluation",
    "name": "Threshold Monitor Evaluation",
    "description": "Evaluates system metrics against degradation thresholds",
    "function_name": "run_threshold_monitor",
    "cron_expression": "*/5 * * * *",  # Every 5 minutes
    "enabled": True,
    "priority": "high",
    "timeout_seconds": 120,
    "ecosystem_id": 1,  # Admin ecosystem
}
```

---

## Phase 3: Degradation Actions

### 3.1 Action Executor

**File**: `modules/services/degradation_action_service.py` (new file)

```python
"""
DegradationActionService - Executes degradation and recovery actions.
"""

class DegradationActionService:
    async def execute_action(self, action: DegradationAction) -> DegradationResult:
        """Execute a degradation or recovery action."""
        if action.action == "disable":
            return await self._disable_entity(action)
        elif action.action == "degrade":
            return await self._degrade_entity(action)
        elif action.action == "recover":
            return await self._recover_entity(action)
        elif action.action == "maintenance":
            return await self._enter_maintenance(action)

    async def _disable_entity(self, action: DegradationAction) -> DegradationResult:
        """Disable an agent or ecosystem."""
        if action.scope == "agent":
            agent = self.db.query(Agent).get(action.entity_id)
            agent.enabled = False

            # Store degradation state
            state = self._upsert_degradation_state(
                scope="agent",
                entity_id=action.entity_id,
                status="disabled",
                reason=f"Threshold crossed: {action.threshold.key}",
                threshold_key=action.threshold.key,
                threshold_value=action.threshold.critical_threshold,
                actual_value=action.actual_value,
            )

            # Send notification
            await self._notify_degradation(state, action)

            # Log incident
            self._log_incident(state, action)

            return DegradationResult(success=True, state=state)

        elif action.scope == "ecosystem":
            ecosystem = self.db.query(Ecosystem).get(action.entity_id)
            ecosystem.is_active = False

            # Also disable all agents in ecosystem
            self.db.query(Agent).filter(
                Agent.ecosystem_id == action.entity_id
            ).update({"enabled": False})

            # ... similar state/notification/logging

    async def _recover_entity(self, action: DegradationAction) -> DegradationResult:
        """Recover an entity from degraded/disabled state."""
        state = self._get_degradation_state(action.scope, action.entity_id)

        if action.scope == "agent":
            agent = self.db.query(Agent).get(action.entity_id)
            agent.enabled = True

            state.status = "healthy"
            state.recovered_at = datetime.utcnow()
            state.recovered_by = "auto"  # or "admin_agent"

            # Send recovery notification
            await self._notify_recovery(state)
```

### 3.2 User-Facing Messages

**File**: `modules/services/degradation_message_service.py` (new file)

```python
"""
DegradationMessageService - Provides clear, user-facing messages about unavailability.
"""

DEGRADATION_MESSAGES = {
    "agent": {
        "degraded": (
            "{agent_name} is experiencing issues and may respond slowly or with errors. "
            "Our team is investigating. Please try again later or use an alternative agent."
        ),
        "disabled": (
            "{agent_name} is temporarily unavailable due to technical issues. "
            "The issue has been logged and will be resolved shortly. "
            "Please try an alternative agent or check back later."
        ),
    },
    "ecosystem": {
        "degraded": (
            "The {ecosystem_name} workspace is experiencing degraded performance. "
            "Some features may be unavailable. Our team is working on it."
        ),
        "disabled": (
            "The {ecosystem_name} workspace is temporarily unavailable for maintenance. "
            "We're working to restore service as quickly as possible."
        ),
    },
    "platform": {
        "maintenance": (
            "LaborForge is currently undergoing maintenance. "
            "All services will be restored shortly. Thank you for your patience."
        ),
    },
}

class DegradationMessageService:
    def get_message(
        self,
        scope: str,
        status: str,
        entity_name: str = None
    ) -> str:
        """Get user-facing message for degradation state."""
        template = DEGRADATION_MESSAGES.get(scope, {}).get(status, "")
        return template.format(
            agent_name=entity_name or "This agent",
            ecosystem_name=entity_name or "This workspace",
        )

    def get_api_response(
        self,
        scope: str,
        entity_id: int,
        status: str
    ) -> Dict[str, Any]:
        """Get structured API response for degraded entity."""
        state = self._get_degradation_state(scope, entity_id)
        return {
            "available": False,
            "status": status,
            "message": self.get_message(scope, status, state.entity_name),
            "degraded_at": state.degraded_at.isoformat() if state.degraded_at else None,
            "estimated_recovery": None,  # Could add estimation later
            "support_url": "/support",
        }
```

---

## Phase 4: Integrity System Expansion

### 4.1 New Agent-Level Checks

**File**: `modules/services/system_integrity_service.py` (extend existing)

```python
# Add to TIER 2 checks

def _check_agent_health(
    self, *, scope: IntegrityScope, ecosystem_id: Optional[int]
) -> List[CheckResult]:
    """
    Check individual agent health metrics.

    Detects: Agents with high error rates or consecutive failures
    Action: Flag for review, trigger degradation if thresholds crossed
    """
    results = []

    # Get agents to check
    q = self.db.query(Agent).filter(Agent.enabled == True)
    if scope == "ecosystem" and ecosystem_id:
        q = q.filter(Agent.ecosystem_id == ecosystem_id)

    agents = q.all()

    unhealthy_agents = []
    for agent in agents:
        metrics = self._collect_agent_health_metrics(agent)

        if metrics["error_rate"] > 10:  # Warning threshold
            unhealthy_agents.append({
                "id": agent.id,
                "name": agent.name,
                "error_rate": metrics["error_rate"],
                "tool_failure_rate": metrics["tool_failure_rate"],
                "sample_size": metrics["sample_size"],
            })

    if unhealthy_agents:
        results.append(CheckResult(
            check_key="agents.health",
            status="warn" if len(unhealthy_agents) < 3 else "fail",
            message=f"{len(unhealthy_agents)} agents showing elevated error rates",
            details={"unhealthy_agents": unhealthy_agents[:10]},
            recommendations=[
                "Review agent configurations",
                "Check LLM provider health",
                "Consider disabling problematic agents",
            ],
        ))
    else:
        results.append(CheckResult(
            check_key="agents.health",
            status="pass",
            message=f"All {len(agents)} agents healthy",
        ))

    return results

def _check_degradation_states(
    self, *, scope: IntegrityScope, ecosystem_id: Optional[int]
) -> List[CheckResult]:
    """
    Check for entities currently in degraded or disabled state.

    Detects: Accumulated degradation across platform
    Action: Alert if too many entities degraded
    """
    results = []

    q = self.db.query(DegradationState).filter(
        DegradationState.status.in_(["degraded", "disabled"])
    )

    degraded = q.all()

    by_scope = {"agent": [], "ecosystem": [], "platform": []}
    for d in degraded:
        by_scope[d.scope].append(d)

    if degraded:
        results.append(CheckResult(
            check_key="degradation.active",
            status="warn" if len(degraded) < 5 else "fail",
            message=f"{len(degraded)} entities currently degraded/disabled",
            details={
                "agents_affected": len(by_scope["agent"]),
                "ecosystems_affected": len(by_scope["ecosystem"]),
                "platform_affected": len(by_scope["platform"]) > 0,
            },
            recommendations=[
                "Review degradation causes",
                "Attempt recovery where possible",
                "Notify affected users",
            ],
        ))
    else:
        results.append(CheckResult(
            check_key="degradation.active",
            status="pass",
            message="No entities currently degraded",
        ))

    return results
```

### 4.2 Link Integrity to Degradation

When integrity checks fail at CRITICAL tier, auto-trigger platform degradation:

```python
def run_and_persist(self, ...) -> SystemIntegrityReport:
    report = super().run_and_persist(...)

    # Check for critical failures
    critical_failures = [
        c for c in report.checks
        if c["status"] == "fail" and c["check_key"].startswith(("db.", "redis.", "celery."))
    ]

    if len(critical_failures) >= 2:
        # Trigger platform degradation
        degradation_service = DegradationActionService(self.db)
        degradation_service.trigger_platform_maintenance(
            reason="Multiple critical integrity check failures",
            failures=critical_failures,
        )

    return report
```

---

## Phase 5: Notification Integration

### 5.1 Degradation Notification Types

**File**: `modules/services/notification_service.py` (extend existing)

Add new notification types:

```python
NOTIFICATION_TYPE_CATEGORIES = {
    # ... existing ...
    "agent_degraded": "system",
    "agent_disabled": "system",
    "agent_recovered": "system",
    "ecosystem_degraded": "system",
    "ecosystem_disabled": "system",
    "ecosystem_recovered": "system",
    "platform_maintenance": "system",
    "platform_recovered": "system",
}
```

### 5.2 Degradation Notification Service

```python
class DegradationNotificationService:
    async def notify_degradation(
        self,
        state: DegradationState,
        action: DegradationAction
    ):
        """Send notifications for degradation events."""
        notification_type = f"{action.scope}_{state.status}"

        # Get ecosystem admins to notify
        admin_user_ids = self._get_admin_user_ids(action.entity_id, action.scope)

        for user_id in admin_user_ids:
            await self.notification_service.create_notification(
                user_id=user_id,
                notification_type=notification_type,
                title=self._get_notification_title(state),
                message=self._get_notification_message(state, action),
                data={
                    "scope": action.scope,
                    "entity_id": action.entity_id,
                    "threshold_key": action.threshold.key if action.threshold else None,
                    "threshold_value": action.threshold.critical_threshold if action.threshold else None,
                    "actual_value": action.actual_value,
                },
                priority="critical" if state.status == "disabled" else "high",
                action_url=self._get_action_url(action),
                group_key=f"degradation:{action.scope}:{action.entity_id}",
                dedupe_key=f"degradation:{action.scope}:{action.entity_id}:{state.status}",
            )

        # Also notify Admin Agent for automated follow-up
        await self._notify_admin_agent(state, action)
```

---

## Phase 6: API Changes

### 6.1 Chat Endpoint Guards

**File**: `modules/api/chat.py` (extend existing)

Before processing chat requests, check degradation state:

```python
@router.post("/chat")
async def chat(request: ChatRequest, ...):
    # Check agent degradation
    degradation_state = get_degradation_state("agent", request.agent_id)
    if degradation_state and degradation_state.status in ("disabled", "degraded"):
        message_service = DegradationMessageService()
        return JSONResponse(
            status_code=503,
            content=message_service.get_api_response(
                "agent", request.agent_id, degradation_state.status
            ),
        )

    # Check ecosystem degradation
    agent = db.query(Agent).get(request.agent_id)
    eco_state = get_degradation_state("ecosystem", agent.ecosystem_id)
    if eco_state and eco_state.status == "disabled":
        # ... similar response

    # Proceed with normal chat flow
    ...
```

### 6.2 New Degradation API Endpoints

**File**: `modules/api/degradation.py` (new file)

```python
@router.get("/degradation/status")
async def get_degradation_status(
    scope: str = Query(...),
    entity_id: Optional[int] = Query(None),
):
    """Get current degradation status for an entity."""

@router.get("/degradation/history")
async def get_degradation_history(
    scope: str = Query(...),
    entity_id: Optional[int] = Query(None),
    limit: int = Query(20),
):
    """Get degradation history for an entity."""

@router.post("/degradation/recover")
async def trigger_recovery(
    scope: str = Body(...),
    entity_id: int = Body(...),
    current_user: User = Depends(get_current_superuser),
):
    """Manually trigger recovery for a degraded entity."""

@router.post("/degradation/disable")
async def manual_disable(
    scope: str = Body(...),
    entity_id: int = Body(...),
    reason: str = Body(...),
    current_user: User = Depends(get_current_superuser),
):
    """Manually disable an entity."""
```

---

## Phase 7: Admin Agent Integration

### 7.1 New MCP Tools

**File**: `modules/mcp_servers/admin/server.py` (extend existing)

```python
@mcp.tool()
async def get_degradation_status(
    scope: str = "platform",
    entity_id: int = None,
) -> dict:
    """Get current degradation status across the system."""

@mcp.tool()
async def diagnose_degradation(
    scope: str,
    entity_id: int,
) -> dict:
    """Diagnose why an entity is degraded and suggest remediation."""

@mcp.tool()
async def attempt_recovery(
    scope: str,
    entity_id: int,
    force: bool = False,
) -> dict:
    """Attempt to recover a degraded entity."""

@mcp.tool()
async def list_recovery_actions(
    scope: str,
    entity_id: int,
) -> list:
    """List available recovery actions for a degraded entity."""
```

### 7.2 Admin Agent Prompt Updates

Add degradation monitoring to Admin Agent's scheduled check-in prompt:

```yaml
# In imports/ecosystems/admin/agents.yaml, update admin check-in prompt

- Check current degradation states:
  - get_degradation_status(scope="platform")
  - For any degraded entities, run diagnose_degradation()
  - Attempt automated recovery where safe
  - Escalate to humans for critical/persistent issues
```

---

## Phase 8: Recovery Mechanisms

### 8.1 Auto-Recovery

```python
class RecoveryService:
    async def check_and_recover(self, state: DegradationState) -> bool:
        """Check if entity can be auto-recovered."""
        if state.recovery_mode != "auto":
            return False

        # Get current metrics
        metrics = self._get_current_metrics(state.scope, state.entity_id)
        threshold = self._get_threshold(state.threshold_key)

        if metrics[threshold.key] < threshold.recovery_threshold:
            # Metrics have recovered
            await self.degradation_service.recover(state)
            return True

        return False

    async def agent_assisted_recovery(
        self,
        state: DegradationState
    ) -> RecoveryResult:
        """Use Admin Agent to attempt recovery."""
        # Create task for Admin Agent
        task = await self.task_service.create_task(
            agent_id=ADMIN_AGENT_ID,
            task_type="degradation_recovery",
            target_scope=state.scope,
            target_entity_id=state.entity_id,
            prompt=f"Diagnose and attempt to recover {state.scope} {state.entity_id}",
        )
        return RecoveryResult(task_id=task.id, status="pending")
```

### 8.2 Manual Recovery UI

Frontend should show:
- Current degradation states in admin dashboard
- Recovery button for superusers
- Degradation history and cause analysis
- Clear messaging for end users when features unavailable

---

## File Summary

### New Files to Create

| File | Purpose |
|------|---------|
| `docker/nginx/Dockerfile` | Nginx container with maintenance support |
| `docker/nginx/nginx.conf` | Nginx config with upstream fallback |
| `docker/nginx/maintenance.html` | Static maintenance page |
| `docker/nginx/api-maintenance.json` | JSON response for API during maintenance |
| `scripts/maintenance.sh` | Maintenance mode control script |
| `scripts/rebuild-with-maintenance.sh` | Rebuild with auto-maintenance |
| `modules/services/degradation_thresholds.py` | Threshold constants |
| `modules/services/threshold_monitor_service.py` | Main evaluation service |
| `modules/services/degradation_action_service.py` | Execute degradation/recovery |
| `modules/services/degradation_message_service.py` | User-facing messages |
| `modules/services/degradation_notification_service.py` | Notification integration |
| `modules/services/recovery_service.py` | Recovery mechanisms |
| `modules/api/degradation.py` | API endpoints |
| `modules/seed_threshold_monitor_task.py` | Scheduled task seeding |
| `alembic/versions/xxx_add_degradation_state.py` | Migration |

### Files to Modify

| File | Changes |
|------|---------|
| `modules/models.py` | Add `DegradationState` model |
| `modules/services/system_integrity_service.py` | Add agent health checks, degradation state checks |
| `modules/services/notification_service.py` | Add degradation notification types |
| `modules/api/chat.py` | Add degradation state guards |
| `modules/mcp_servers/admin/server.py` | Add degradation MCP tools |
| `imports/ecosystems/admin/agents.yaml` | Update Admin Agent prompts |
| `runtime/api.py` | Register degradation router |
| `docker/docker-compose.dev.yml` | Add nginx service |
| `docker/docker-compose.yml` | Add nginx service (production) |

---

## Implementation Order

0. **Phase 0**: Infrastructure maintenance (nginx + scripts) - Independent, can be deployed first
1. **Phase 1**: Data model + migration + threshold constants
2. **Phase 2**: Threshold monitor service + scheduled task
3. **Phase 3**: Degradation action service + message service
4. **Phase 4**: Integrity system expansion
5. **Phase 5**: Notification integration
6. **Phase 6**: API changes + guards
7. **Phase 7**: Admin Agent MCP tools
8. **Phase 8**: Recovery mechanisms

---

## Testing Strategy

1. **Unit tests**: Each service in isolation
2. **Integration tests**: Threshold crossing → action → notification flow
3. **Manual testing**:
   - Inject high error rates on test agent
   - Verify agent gets disabled
   - Verify notification sent
   - Verify API returns 503 with message
   - Test manual recovery

---

## Future Enhancements

- Per-ecosystem configurable thresholds (stored in ecosystem settings)
- ML-based anomaly detection instead of fixed thresholds
- Predictive degradation (detect trends before threshold crossed)
- Automated A/B testing of recovery strategies
- Integration with external monitoring (PagerDuty, Datadog)
