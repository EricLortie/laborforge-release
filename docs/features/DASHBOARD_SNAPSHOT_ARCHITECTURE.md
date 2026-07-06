# Dashboard Snapshot Architecture

**Created**: 2025-11-08  
**Status**: PROPOSED  
**Priority**: HIGH (Performance & Scalability)

---

## Problem Statement

The dashboard currently makes **13+ individual API calls** on every page load:
1. `getPlatformStats()`
2. `getPlatformAnalyticsOverview()`
3. `getPlatformCosts()`
4. `getPlatformGrowthTrends()`
5. `getSystemHealth()`
6. `getComprehensiveSystemMonitoring()`
7. `getLogStats()`
8. `getAllDatabaseHealth()`
9. `getPrometheusMetricsSummary()`
10. `getPopularAgents()`
11. `getExpensiveConversations()`
12. `getWorkflowStats()`
13. `getToolStats()`

**Issues**:
- 🐌 **Slow**: 13 sequential/parallel HTTP requests on every dashboard load
- 💸 **Expensive**: Each request hits multiple database tables, computes aggregations
- 📉 **Scales poorly**: As data grows, queries get slower
- 🔥 **Load**: Every user refreshing dashboard = thundering herd problem
- 🪲 **Complexity**: 13 separate codepaths, error handling, caching strategies

---

## Solution: Pre-computed Snapshot Architecture

### Core Concept
**Store a single, pre-computed snapshot of all dashboard data, updated at regular intervals by a scheduled task.**

### Benefits
- ✅ **1 API call** instead of 13+
- ✅ **Sub-10ms response** (single DB row read)
- ✅ **Predictable load**: Computation happens on schedule, not on user demand
- ✅ **Scalable**: 1,000 users refreshing dashboard = same 1 DB query
- ✅ **Simple**: Single source of truth, single error handling path
- ✅ **Testable**: Run snapshot task, verify data during reset

---

## Architecture

### 1. Database Table: `DashboardSnapshot`

**Purpose**: Store the complete, pre-computed dashboard state.

```python
# modules/models.py

class DashboardSnapshot(Base):
    """
    Pre-computed dashboard snapshot for performance.
    
    Updated every 5-15 minutes by scheduled task.
    Dashboard frontend reads from this single table instead of making 13+ API calls.
    """
    __tablename__ = 'dashboard_snapshots'
    
    id = Column(Integer, primary_key=True)
    
    # Scope
    scope = Column(String(20), nullable=False, index=True)  # 'platform' or 'ecosystem'
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id'), nullable=True, index=True)
    
    # Snapshot metadata
    snapshot_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    generation_time_ms = Column(Integer)  # How long it took to generate
    
    # Core metrics (from PlatformStats / EcosystemStats)
    stats = Column(JSON)  # {total_ecosystems, total_users, total_agents, ...}
    
    # Overview (from PlatformAnalyticsOverview / EcosystemAnalytics)
    overview = Column(JSON)  # {trends, recent_activity, platform_metrics}
    
    # Costs
    costs = Column(JSON)  # {total_cost, cost_by_provider, cost_by_model}
    
    # Growth trends
    growth = Column(JSON)  # {labels, datasets} for time-series charts
    
    # Health
    health = Column(JSON)  # {uptime, database_usage, storage_usage, api_call_volume}
    
    # Real-time system metrics (from SystemMonitor)
    comprehensive_metrics = Column(JSON)  # {system, database, application, health_status}
    
    # Log stats
    log_stats = Column(JSON)  # {log_levels, performance_metrics}
    
    # Database health
    database_health = Column(JSON)  # [{ecosystem_id, status, response_time_ms, ...}]
    
    # Prometheus metrics
    prometheus_metrics = Column(JSON)  # {llm, tool_calls, agent_runs}
    
    # Leaderboards
    popular_agents = Column(JSON)  # [{agent_id, agent_name, conversation_count}]
    expensive_conversations = Column(JSON)  # [{conversation_id, total_cost}]
    
    # Advanced analytics
    workflow_stats = Column(JSON)  # {workflow_overview, execution_summary, ...}
    tool_stats = Column(JSON)  # {tool_overview, usage_summary, top_tools}
    rag_stats = Column(JSON)  # {provider_overview, collection_summary, ...}
    storage_stats = Column(JSON)  # {provider_overview, file_record_summary, ...}
    email_stats = Column(JSON)  # {provider_overview, agent_email_stats, ...}
    
    # Indexes for fast lookup
    __table_args__ = (
        Index('idx_dashboard_snapshot_scope_ecosystem', 'scope', 'ecosystem_id'),
        Index('idx_dashboard_snapshot_latest', 'scope', 'ecosystem_id', 'snapshot_at'),
    )
```

### 2. Snapshot Generator Service

**File**: `modules/services/dashboard_snapshot_service.py`

```python
"""
Dashboard Snapshot Service

Generates and stores pre-computed dashboard snapshots for performance.
Consolidates all 13+ dashboard data sources into a single snapshot.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
import time

from modules.models import DashboardSnapshot, Ecosystem
from modules.database import SessionLocal

# Import all existing services
from modules.services.platform_data_service import PlatformDataService
from modules.services.workflow_data_service import WorkflowDataService
from modules.services.tool_data_service import ToolDataService
from modules.services.rag_data_service import RagDataService
from modules.services.storage_data_service import StorageDataService
from modules.services.email_data_service import EmailDataService
from modules.system_monitoring import get_system_monitor
# ... other imports

logger = logging.getLogger(__name__)

class DashboardSnapshotService:
    """
    Service for generating and managing dashboard snapshots.
    
    Consolidates all dashboard data sources into a single pre-computed snapshot
    stored in the database for fast retrieval.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def generate_platform_snapshot(self) -> Dict[str, Any]:
        """
        Generate a complete platform dashboard snapshot.
        
        Consolidates all 13+ data sources into one object.
        """
        start_time = time.time()
        
        try:
            # 1. Platform stats (PlatformDataService)
            platform_service = PlatformDataService(self.db)
            stats_data = platform_service.get_all_stats(
                time_range="30d",
                include_ecosystem_breakdown=False,
                include_tasks=True,
                include_models=False
            )
            
            # 2. System monitoring (SystemMonitor)
            system_monitor = get_system_monitor()
            comprehensive_metrics = system_monitor.get_comprehensive_metrics()
            
            # 3. Workflow analytics
            workflow_service = WorkflowDataService(self.db, ecosystem_id=None)
            workflow_stats = workflow_service.get_all_workflow_stats(time_range="7d", limit=10)
            
            # 4. Tool analytics
            tool_service = ToolDataService(self.db, ecosystem_id=None)
            tool_stats = tool_service.get_all_tool_stats(time_range="7d", limit=10)
            
            # 5. RAG analytics
            rag_service = RagDataService(self.db, ecosystem_id=None)
            rag_stats = rag_service.get_all_rag_stats(time_range="7d")
            
            # 6. Storage analytics
            storage_service = StorageDataService(self.db, ecosystem_id=None)
            storage_stats = storage_service.get_all_storage_stats(time_range="7d")
            
            # 7. Email analytics
            email_service = EmailDataService(self.db, ecosystem_id=None)
            email_stats = email_service.get_all_email_stats(time_range="7d")
            
            # 8. Other data sources (costs, growth, leaderboards, etc.)
            # ... (fetch remaining data) ...
            
            generation_time_ms = int((time.time() - start_time) * 1000)
            
            snapshot_data = {
                'scope': 'platform',
                'ecosystem_id': None,
                'snapshot_at': datetime.now(timezone.utc),
                'generation_time_ms': generation_time_ms,
                'stats': stats_data.get('overview'),
                'overview': stats_data.get('overview'),
                'costs': stats_data.get('costs'),
                'growth': None,  # TODO: implement growth trends
                'health': stats_data.get('system_health'),
                'comprehensive_metrics': comprehensive_metrics,
                'log_stats': None,  # TODO: implement log stats
                'database_health': None,  # TODO: implement database health
                'prometheus_metrics': None,  # TODO: implement prometheus metrics
                'popular_agents': [],  # TODO: implement popular agents
                'expensive_conversations': [],  # TODO: implement expensive conversations
                'workflow_stats': workflow_stats,
                'tool_stats': tool_stats,
                'rag_stats': rag_stats,
                'storage_stats': storage_stats,
                'email_stats': email_stats
            }
            
            logger.info(f"Generated platform snapshot in {generation_time_ms}ms")
            return snapshot_data
            
        except Exception as e:
            logger.error(f"Error generating platform snapshot: {e}", exc_info=True)
            raise
    
    def generate_ecosystem_snapshot(self, ecosystem_id: int) -> Dict[str, Any]:
        """Generate a complete ecosystem dashboard snapshot."""
        # Similar to platform, but scoped to ecosystem
        pass
    
    def save_snapshot(self, snapshot_data: Dict[str, Any]) -> DashboardSnapshot:
        """Save a snapshot to the database."""
        snapshot = DashboardSnapshot(**snapshot_data)
        self.db.add(snapshot)
        self.db.commit()
        self.db.refresh(snapshot)
        
        logger.info(f"Saved {snapshot.scope} snapshot (ID: {snapshot.id})")
        return snapshot
    
    def get_latest_snapshot(self, scope: str = 'platform', ecosystem_id: Optional[int] = None) -> Optional[DashboardSnapshot]:
        """Get the most recent snapshot for a given scope."""
        query = self.db.query(DashboardSnapshot).filter(
            DashboardSnapshot.scope == scope
        )
        
        if ecosystem_id:
            query = query.filter(DashboardSnapshot.ecosystem_id == ecosystem_id)
        
        snapshot = query.order_by(DashboardSnapshot.snapshot_at.desc()).first()
        return snapshot
    
    def cleanup_old_snapshots(self, keep_last_n: int = 100):
        """Delete old snapshots, keeping only the most recent N per scope/ecosystem."""
        # Keep the last 100 snapshots for each (scope, ecosystem_id) combination
        # Delete older ones to prevent table bloat
        pass
```

### 3. Scheduled Task

**File**: `modules/scheduler/dashboard_snapshot_task.py`

```python
"""
Dashboard Snapshot Task

Scheduled task to generate and save dashboard snapshots.
Runs every 5-15 minutes to keep dashboard data fresh.
"""

import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from modules.database import SessionLocal
from modules.services.dashboard_snapshot_service import DashboardSnapshotService
from modules.models import Ecosystem

logger = logging.getLogger(__name__)

async def generate_dashboard_snapshots():
    """
    Generate dashboard snapshots for platform and all ecosystems.
    
    This is called by the scheduler every 5-15 minutes.
    """
    db = SessionLocal()
    try:
        service = DashboardSnapshotService(db)
        
        # 1. Generate platform snapshot
        logger.info("Generating platform dashboard snapshot...")
        platform_data = service.generate_platform_snapshot()
        service.save_snapshot(platform_data)
        logger.info("Platform snapshot saved")
        
        # 2. Generate ecosystem snapshots
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        logger.info(f"Generating snapshots for {len(ecosystems)} ecosystems...")
        
        for ecosystem in ecosystems:
            try:
                ecosystem_data = service.generate_ecosystem_snapshot(ecosystem.id)
                service.save_snapshot(ecosystem_data)
                logger.info(f"Snapshot saved for ecosystem {ecosystem.slug}")
            except Exception as e:
                logger.error(f"Failed to generate snapshot for ecosystem {ecosystem.slug}: {e}")
        
        # 3. Cleanup old snapshots (keep last 100)
        service.cleanup_old_snapshots(keep_last_n=100)
        
        logger.info("Dashboard snapshot generation complete")
        
    except Exception as e:
        logger.error(f"Error in dashboard snapshot task: {e}", exc_info=True)
    finally:
        db.close()

def register_dashboard_snapshot_task(scheduler: AsyncIOScheduler):
    """
    Register the dashboard snapshot task with the scheduler.
    
    Runs every 10 minutes by default (configurable).
    """
    scheduler.add_job(
        generate_dashboard_snapshots,
        'cron',
        minute='*/10',  # Every 10 minutes
        id='dashboard_snapshot_generation',
        name='Dashboard Snapshot Generation',
        replace_existing=True,
        max_instances=1  # Don't run multiple instances concurrently
    )
    
    logger.info("Dashboard snapshot task registered (every 10 minutes)")
```

### 4. API Endpoint

**File**: `modules/api/dashboard.py` (NEW)

```python
"""
Dashboard API

Provides dashboard snapshot data.
Single endpoint to replace 13+ individual calls.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.auth import current_active_user
from modules.models import User, DashboardSnapshot
from modules.services.dashboard_snapshot_service import DashboardSnapshotService

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

@router.get("/snapshot")
async def get_dashboard_snapshot(
    scope: str = 'platform',
    ecosystem_id: int = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get the latest dashboard snapshot.
    
    **Single endpoint to replace 13+ individual dashboard API calls.**
    
    Returns pre-computed dashboard data that's updated every 10 minutes
    by a scheduled task. This provides:
    - Sub-10ms response time (single DB row read)
    - Consistent data across all dashboard components
    - Predictable performance regardless of data volume
    - Reduced database load
    
    Args:
        scope: 'platform' (superuser only) or 'ecosystem'
        ecosystem_id: Required if scope='ecosystem'
    
    Returns:
        Complete dashboard data including:
        - stats, overview, costs, growth, health
        - comprehensive_metrics (CPU, memory, disk)
        - workflow_stats, tool_stats, rag_stats
        - storage_stats, email_stats
        - popular_agents, expensive_conversations
        - log_stats, database_health, prometheus_metrics
    """
    # Validate permissions
    if scope == 'platform' and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform dashboard requires superuser access")
    
    if scope == 'ecosystem' and not ecosystem_id:
        raise HTTPException(status_code=400, detail="ecosystem_id required for ecosystem scope")
    
    # Get latest snapshot
    service = DashboardSnapshotService(db)
    snapshot = service.get_latest_snapshot(scope=scope, ecosystem_id=ecosystem_id)
    
    if not snapshot:
        # No snapshot exists yet - trigger generation or return empty state
        raise HTTPException(
            status_code=404, 
            detail="No dashboard snapshot available yet. Snapshot generation is in progress."
        )
    
    # Return snapshot data
    return {
        "success": True,
        "data": {
            "scopeType": snapshot.scope,
            "ecosystemId": snapshot.ecosystem_id,
            "snapshotAt": snapshot.snapshot_at.isoformat(),
            "generationTimeMs": snapshot.generation_time_ms,
            "platform" if scope == 'platform' else "ecosystem": {
                "stats": snapshot.stats,
                "overview": snapshot.overview,
                "costs": snapshot.costs,
                "growth": snapshot.growth,
                "health": snapshot.health,
                "comprehensiveMetrics": snapshot.comprehensive_metrics,
                "logStats": snapshot.log_stats,
                "databaseHealth": snapshot.database_health,
                "prometheusMetrics": snapshot.prometheus_metrics,
                "popularAgents": snapshot.popular_agents or [],
                "expensiveConversations": snapshot.expensive_conversations or [],
                "workflowStats": snapshot.workflow_stats,
                "toolStats": snapshot.tool_stats,
                "ragStats": snapshot.rag_stats,
                "storageStats": snapshot.storage_stats,
                "emailStats": snapshot.email_stats
            }
        },
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

@router.post("/snapshot/generate")
async def trigger_snapshot_generation(
    scope: str = 'platform',
    ecosystem_id: int = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Manually trigger snapshot generation (for superusers).
    
    Useful for testing or forcing an immediate refresh.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser access required")
    
    service = DashboardSnapshotService(db)
    
    if scope == 'platform':
        snapshot_data = service.generate_platform_snapshot()
    else:
        snapshot_data = service.generate_ecosystem_snapshot(ecosystem_id)
    
    snapshot = service.save_snapshot(snapshot_data)
    
    return {
        "success": True,
        "message": f"Snapshot generated in {snapshot.generation_time_ms}ms",
        "snapshot_id": snapshot.id,
        "snapshot_at": snapshot.snapshot_at.isoformat()
    }
```

### 5. Frontend Integration

**File**: `frontend/src/features/dashboard/hooks/useDashboardData.ts`

**BEFORE** (13+ API calls):
```typescript
const [stats, overview, costs, growth, health, ...] = await Promise.all([
  getPlatformStats().catch(() => null),
  getPlatformAnalyticsOverview().catch(() => null),
  getPlatformCosts(timeRange).catch(() => null),
  getPlatformGrowthTrends(timeRange).catch(() => null),
  getSystemHealth().catch(() => null),
  getComprehensiveSystemMonitoring().catch(() => null),
  // ... 7 more calls ...
])
```

**AFTER** (1 API call):
```typescript
const snapshot = await getDashboardSnapshot({ scope: scopeType, ecosystemId, timeRange })
return snapshot.data  // All data in one object
```

**New API function** (`frontend/src/api/dashboard.ts`):
```typescript
export const getDashboardSnapshot = async (options: {
  scope: 'platform' | 'ecosystem'
  ecosystemId?: number
  timeRange?: string
}) => {
  const params = new URLSearchParams()
  params.append('scope', options.scope)
  if (options.ecosystemId) params.append('ecosystem_id', options.ecosystemId.toString())
  
  const response = await api.get(`/api/dashboard/snapshot?${params.toString()}`)
  return response.data
}
```

### 6. Seeding & Initialization

**Update** `runtime/api.py` to register the task on startup:

```python
# runtime/api.py (in @app.on_event("startup"))

from modules.scheduler.dashboard_snapshot_task import register_dashboard_snapshot_task

# ... (after scheduler.start()) ...

try:
    register_dashboard_snapshot_task(scheduler._get_scheduler())
    startup_logger.info("Dashboard snapshot task registered (every 10 minutes)")
except Exception as e:
    startup_logger.warning(f"Failed to register dashboard snapshot task: {e}")
```

**Update** `scripts/reset/reset_database.py` to generate initial snapshot:

```python
# scripts/reset/reset_database.py (near end of reset_optimized)

if args.reset_optimized:
    # ... (existing reset code) ...
    
    print("\n[STEP 8] Generating initial dashboard snapshot...")
    try:
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService
        
        service = DashboardSnapshotService(db)
        
        # Generate platform snapshot
        platform_data = service.generate_platform_snapshot()
        service.save_snapshot(platform_data)
        print("  ✓ Platform snapshot generated")
        
        # Generate ecosystem snapshots
        for ecosystem in db.query(Ecosystem).filter(Ecosystem.is_active == True).all():
            ecosystem_data = service.generate_ecosystem_snapshot(ecosystem.id)
            service.save_snapshot(ecosystem_data)
            print(f"  ✓ Snapshot generated for ecosystem '{ecosystem.slug}'")
        
        print("  ✅ Initial dashboard snapshots created")
    except Exception as e:
        print(f"  ⚠️ Warning: Could not generate dashboard snapshots: {e}")
```

---

## Implementation Phases

### Phase 1: Core Infrastructure (2-3 hours)
1. ✅ Create `DashboardSnapshot` model
2. ✅ Create Alembic migration
3. ✅ Create `DashboardSnapshotService`
4. ✅ Implement `generate_platform_snapshot()`
5. ✅ Test manual generation

### Phase 2: Scheduled Task (1 hour)
1. ✅ Create `dashboard_snapshot_task.py`
2. ✅ Register task in `runtime/api.py` startup
3. ✅ Test scheduled execution

### Phase 3: API Endpoint (1 hour)
1. ✅ Create `modules/api/dashboard.py`
2. ✅ Register router in `runtime/api.py`
3. ✅ Test endpoint returns snapshot

### Phase 4: Frontend Integration (1-2 hours)
1. ✅ Create `getDashboardSnapshot()` API function
2. ✅ Update `useDashboardData` to use single call
3. ✅ Remove old 13+ API calls
4. ✅ Test dashboard loads correctly

### Phase 5: Seeding (1 hour)
1. ✅ Update `reset_database.py` to generate initial snapshot
2. ✅ Test reset populates dashboard data
3. ✅ Document snapshot generation in reset logs

---

## Performance Comparison

### BEFORE (Current)
- **API calls**: 13+ per dashboard load
- **Response time**: 500-2000ms (total for all calls)
- **Database queries**: 50-100+ (across all endpoints)
- **Load scaling**: Linear with users (10 users = 130 API calls)

### AFTER (Snapshot)
- **API calls**: 1 per dashboard load
- **Response time**: 5-10ms (single row read)
- **Database queries**: 1 (read snapshot)
- **Load scaling**: Constant (10,000 users = same 1 DB query per user)

**Expected speedup**: **50-200x faster** dashboard loads

---

## Monitoring & Maintenance

### Snapshot Generation Metrics
- Track generation time per snapshot
- Alert if generation takes > 30 seconds
- Log errors during generation

### Snapshot Freshness
- Display snapshot age in dashboard UI
- Show warning if snapshot is > 30 minutes old
- Provide "Refresh" button to trigger manual generation

### Database Maintenance
- Scheduled task to cleanup old snapshots (keep last 100)
- Monitor `dashboard_snapshots` table size
- Set up database index on `(scope, ecosystem_id, snapshot_at)`

---

## Future Enhancements

1. **Real-time Updates**: Use WebSocket to push snapshot updates to connected clients
2. **Partial Snapshots**: Update only changed sections instead of full regeneration
3. **Caching**: Add Redis cache layer for even faster reads
4. **Compression**: JSONB compression for large snapshot payloads
5. **Versioning**: Store snapshot schema version for backward compatibility

---

## Migration Strategy

1. **Deploy snapshot infrastructure** (model, service, task, endpoint)
2. **Run in parallel** (old 13+ calls + new snapshot endpoint)
3. **Verify snapshot data matches** old endpoint data
4. **Switch frontend** to use snapshot endpoint
5. **Deprecate old endpoints** (or keep for direct access)
6. **Monitor for 1 week**, revert if issues
7. **Remove old code** after successful migration

---

## Testing Checklist

- [ ] Alembic migration creates `dashboard_snapshots` table
- [ ] Manual snapshot generation works
- [ ] Scheduled task runs every 10 minutes
- [ ] Snapshot endpoint returns correct data structure
- [ ] Dashboard loads with 1 API call
- [ ] Dashboard displays same data as before
- [ ] Reset script generates initial snapshots
- [ ] Snapshot generation completes in < 5 seconds
- [ ] Old snapshots are cleaned up automatically
- [ ] Error handling works (missing snapshot, generation failure)

---

## Conclusion

This architecture solves the performance problem by **pre-computing expensive dashboard queries** and serving them from a single, fast endpoint. It follows best practices for scalable web applications and aligns with the existing analytics infrastructure (PlatformAnalytics, AnalyticsCollector, scheduled tasks).

**Estimated implementation time**: 6-8 hours for full rollout.
**Expected performance improvement**: 50-200x faster dashboard loads.

