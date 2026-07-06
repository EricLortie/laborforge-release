# Multi-Tenant Logging Architecture

## Executive Summary

**Current State**: The logging system has a fundamental architectural flaw where system-level logs (middleware, scheduler, email) have `ecosystem_id=NULL`, making them invisible to ecosystem-specific dashboards. A quick fix was applied to show NULL logs to all ecosystems, but this breaks multi-tenant isolation.

**Required**: A comprehensive multi-tenant logging strategy that supports:
1. **Superusers**: View all logs across all ecosystems + system logs
2. **Ecosystem Admins**: View only their ecosystem's logs + relevant system logs
3. **System Logs**: Properly categorized and accessible based on user role
4. **Scalability**: Efficient queries as log volume grows

---

## Current Architecture Analysis

### User Roles & Access Model

```
┌─────────────────────────────────────────────────────────────┐
│ User Types                                                   │
├─────────────────────────────────────────────────────────────┤
│ 1. Superuser (is_superuser=true)                            │
│    - Access to ALL ecosystems                                │
│    - Implicit admin role in all ecosystems                   │
│    - Should see: ALL logs (system + all ecosystems)          │
│                                                               │
│ 2. Ecosystem Admin (role='admin' in membership)             │
│    - Admin of specific ecosystem(s)                          │
│    - Should see: Their ecosystem logs + relevant system logs │
│                                                               │
│ 3. Ecosystem User (role='user' in membership)               │
│    - Member of specific ecosystem(s)                         │
│    - Should see: Limited logs (their own actions only)       │
└─────────────────────────────────────────────────────────────┘
```

### Current Log Distribution

**Database State** (from analysis):
```sql
SELECT ecosystem_id, level, COUNT(*) FROM log_entries GROUP BY ecosystem_id, level;

 ecosystem_id | level | count 
--------------+-------+-------
            1 |    30 |     5    -- Ecosystem 1: WARNING
            1 |    20 |   234    -- Ecosystem 1: INFO
         NULL |    40 |    90    -- System: ERROR (IMAP, Scheduler)
         NULL |    30 |  1,060   -- System: WARNING
         NULL |    20 |  4,705   -- System: INFO (Middleware)
```

**Problem**: 90 ERROR logs are system-level and have no ecosystem context!

---

## Issues with Current Implementation

### 1. **Broken Multi-Tenant Isolation**

**Current Fix** (temporary):
```python
# modules/api/logging.py line 356
query = db.query(LogEntry).filter(
    or_(LogEntry.ecosystem_id == ecosystem_id, LogEntry.ecosystem_id.is_(None))
)
```

**Problem**: This shows ALL system logs to ALL ecosystems!
- Ecosystem A admin sees logs from Ecosystem B's requests
- Privacy violation: middleware logs contain request paths, user agents, IPs
- Security risk: error logs may contain sensitive data from other ecosystems

### 2. **Missing Ecosystem Context in System Services**

**Services logging without ecosystem context**:
- `modules/middleware.py`: Extracts `X-Ecosystem-ID` header but many requests don't have it
- `modules/scheduler/__init__.py`: Task execution doesn't set ecosystem_id
- `modules/email/smtp.py`: IMAP polling has no ecosystem context
- `modules/logging/database_handler.py`: Correctly extracts ecosystem_id from JSON, but source doesn't provide it

### 3. **No Superuser Global View**

**Current**: Superusers use the same ecosystem-scoped view as regular admins
**Needed**: Dedicated `/api/logging/global` endpoint for superusers to see everything

### 4. **No Ecosystem Selector for Multi-Ecosystem Users**

**Scenario**: User is admin of 3 ecosystems
**Current**: Must navigate to each ecosystem's URL to see logs
**Needed**: Dropdown selector to switch between ecosystems + "All My Ecosystems" view

---

## Proposed Architecture

### Log Categorization Strategy

```
┌─────────────────────────────────────────────────────────────┐
│ Log Categories                                               │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│ 1. ECOSYSTEM LOGS (ecosystem_id = X)                         │
│    - Agent execution                                          │
│    - User actions within ecosystem                            │
│    - Ecosystem-specific API calls                             │
│    - Tool usage                                               │
│    - Conversation logs                                        │
│    Access: Ecosystem admins + Superusers                      │
│                                                               │
│ 2. SYSTEM LOGS - REQUEST SCOPED (ecosystem_id = X)           │
│    - HTTP requests to ecosystem endpoints                     │
│    - Authentication attempts for ecosystem                    │
│    - API calls with X-Ecosystem-ID header                     │
│    Access: Ecosystem admins + Superusers                      │
│                                                               │
│ 3. SYSTEM LOGS - GLOBAL (ecosystem_id = NULL)                │
│    - Application startup/shutdown                             │
│    - Database migrations                                      │
│    - Health checks                                            │
│    - Background tasks (non-ecosystem-specific)                │
│    Access: Superusers ONLY                                    │
│                                                               │
│ 4. SYSTEM LOGS - MULTI-ECOSYSTEM (ecosystem_id = NULL)       │
│    - Scheduler tasks affecting multiple ecosystems            │
│    - Email polling (if shared IMAP)                           │
│    - Cross-ecosystem operations                               │
│    Access: Superusers ONLY                                    │
│                                                               │
└─────────────────────────────────────────────────────────────┘
```

### Access Control Matrix

| User Role        | Ecosystem Logs | Request-Scoped System | Global System | Multi-Ecosystem System |
|------------------|----------------|----------------------|---------------|------------------------|
| Superuser        | ✅ ALL          | ✅ ALL                | ✅ YES         | ✅ YES                  |
| Ecosystem Admin  | ✅ Own Only     | ✅ Own Only           | ❌ NO          | ❌ NO                   |
| Ecosystem User   | ⚠️ Own Actions | ⚠️ Own Actions       | ❌ NO          | ❌ NO                   |

---

## Implementation Plan

### Phase 1: Enhance Middleware to Capture Ecosystem Context

**Goal**: Ensure all request-scoped logs have proper ecosystem_id

**Changes**:
1. `modules/middleware.py`:
   - Extract ecosystem_id from URL path (`/ecosystem/{slug}/...`)
   - Fall back to `X-Ecosystem-ID` header
   - Store in request state for downstream use
   - Pass to all loggers

2. Add ecosystem context to FastAPI dependency:
```python
# modules/api/dependencies.py
async def get_request_ecosystem_id(request: Request) -> Optional[int]:
    """Extract ecosystem_id from request path or header"""
    # Check URL path first: /ecosystem/{slug}/...
    path_parts = request.url.path.split('/')
    if len(path_parts) >= 3 and path_parts[1] == 'ecosystem':
        slug = path_parts[2]
        # Lookup ecosystem by slug
        db = SessionLocal()
        ecosystem = db.query(Ecosystem).filter_by(slug=slug).first()
        db.close()
        if ecosystem:
            return ecosystem.id
    
    # Fall back to header
    ecosystem_id = request.headers.get("X-Ecosystem-ID")
    if ecosystem_id:
        try:
            return int(ecosystem_id)
        except ValueError:
            pass
    
    return None
```

### Phase 2: Add Log Scope Field

**Goal**: Distinguish between ecosystem, request-scoped, and global logs

**Database Migration**:
```python
# Add log_scope column to log_entries
op.add_column('log_entries', sa.Column('log_scope', sa.String(20), nullable=True))
op.create_index('ix_log_entries_log_scope', 'log_entries', ['log_scope'])

# Possible values:
# - 'ecosystem': Ecosystem-specific logs
# - 'request': Request-scoped system logs (has ecosystem context)
# - 'global': Global system logs (no ecosystem context)
# - 'multi_ecosystem': Cross-ecosystem operations
```

**Update DatabaseHandler**:
```python
# modules/logging/database_handler.py
def emit(self, record):
    # Determine log scope
    if ecosystem_id:
        if category in ['agent', 'conversation', 'tool', 'user_action']:
            log_scope = 'ecosystem'
        else:
            log_scope = 'request'  # System log with ecosystem context
    else:
        if category in ['startup', 'shutdown', 'migration', 'health']:
            log_scope = 'global'
        else:
            log_scope = 'multi_ecosystem'  # Scheduler, email polling, etc.
```

### Phase 3: Implement Proper Access Control

**Backend API Changes**:

1. **Ecosystem-Scoped Endpoint** (existing, fix filtering):
```python
# modules/api/logging.py
@router.get("/tenant/{ecosystem_id}/errors")
async def get_tenant_errors(
    ecosystem_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    # Verify access
    if not user.is_superuser:
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(['admin', 'user'])
        ).first()
        if not membership:
            raise HTTPException(403, "Access denied")
    
    # Query logs
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id == ecosystem_id,
        LogEntry.log_scope.in_(['ecosystem', 'request'])  # Only ecosystem + request-scoped
    )
    
    # Apply min_level filter
    query = query.filter(LogEntry.level >= min_level)
    
    # ... rest of query
```

2. **Global Endpoint** (NEW - superusers only):
```python
@router.get("/global/logs")
async def get_global_logs(
    user: User = Depends(get_current_superuser),  # Superuser only!
    min_level: int = Query(0),
    limit: int = Query(100),
    db: Session = Depends(get_db)
):
    """Get all logs across all ecosystems (superusers only)"""
    query = db.query(LogEntry).filter(
        LogEntry.level >= min_level
    )
    
    # No ecosystem filtering - return everything
    logs = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()
    
    return {"logs": logs, "total": query.count()}
```

3. **Multi-Ecosystem Endpoint** (NEW - for users with multiple ecosystems):
```python
@router.get("/my-ecosystems/logs")
async def get_my_ecosystems_logs(
    user: User = Depends(current_active_user),
    min_level: int = Query(0),
    limit: int = Query(100),
    db: Session = Depends(get_db)
):
    """Get logs from all ecosystems the user is a member of"""
    if user.is_superuser:
        # Superusers see everything
        ecosystem_ids = db.query(Ecosystem.id).all()
    else:
        # Regular users see only their ecosystems
        ecosystem_ids = db.query(UserEcosystemMembership.ecosystem_id).filter(
            UserEcosystemMembership.user_id == user.id
        ).all()
    
    ecosystem_ids = [eid[0] for eid in ecosystem_ids]
    
    query = db.query(LogEntry).filter(
        LogEntry.ecosystem_id.in_(ecosystem_ids),
        LogEntry.log_scope.in_(['ecosystem', 'request']),
        LogEntry.level >= min_level
    )
    
    logs = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()
    
    return {"logs": logs, "ecosystems": ecosystem_ids, "total": query.count()}
```

### Phase 4: Frontend Enhancements

**1. Add Ecosystem Selector** (for multi-ecosystem users):
```tsx
// frontend/src/components/LoggingDashboard.tsx
const LoggingDashboard = () => {
  const { user } = useSession()
  const [selectedEcosystemId, setSelectedEcosystemId] = useState<number | 'all' | 'global'>(ecosystem.id)
  const [userEcosystems, setUserEcosystems] = useState<Ecosystem[]>([])
  
  // Fetch user's ecosystems
  useEffect(() => {
    const fetchEcosystems = async () => {
      const response = await api.get('/api/user/ecosystems')
      setUserEcosystems(response.data)
    }
    fetchEcosystems()
  }, [])
  
  // Render ecosystem selector
  if (userEcosystems.length > 1 || user.is_superuser) {
    return (
      <FormControl>
        <InputLabel>View Logs For</InputLabel>
        <Select value={selectedEcosystemId} onChange={(e) => setSelectedEcosystemId(e.target.value)}>
          {user.is_superuser && <MenuItem value="global">🌐 Global (All Systems)</MenuItem>}
          {userEcosystems.length > 1 && <MenuItem value="all">📊 All My Ecosystems</MenuItem>}
          {userEcosystems.map(eco => (
            <MenuItem key={eco.id} value={eco.id}>{eco.name}</MenuItem>
          ))}
        </Select>
      </FormControl>
    )
  }
}
```

**2. Update API Calls**:
```tsx
const fetchLogs = useCallback(async () => {
  let endpoint: string
  
  if (selectedEcosystemId === 'global') {
    // Superuser global view
    endpoint = '/api/logging/global/logs'
  } else if (selectedEcosystemId === 'all') {
    // Multi-ecosystem view
    endpoint = '/api/logging/my-ecosystems/logs'
  } else {
    // Single ecosystem view
    endpoint = `/api/logging/tenant/${selectedEcosystemId}/errors`
  }
  
  const response = await api.get(endpoint, { params: { min_level, limit } })
  setLogs(response.data.logs)
}, [selectedEcosystemId, min_level, limit])
```

### Phase 5: Scheduler & Background Tasks

**Goal**: Properly scope scheduler tasks to ecosystems

**Changes**:
1. `modules/scheduler/__init__.py`:
```python
async def execute_agent_task(task_id: int):
    db = SessionLocal()
    task = db.query(ScheduledTask).filter_by(id=task_id).first()
    
    # Get ecosystem_id from task
    ecosystem_id = task.ecosystem_id
    
    # Set ecosystem context for logging
    logger = StructuredLogger("scheduler")
    logger.set_user_context(None, ecosystem_id)
    
    # Log with ecosystem context
    logger.info(f"Executing task {task.name}", extra={
        "task_id": task_id,
        "ecosystem_id": ecosystem_id,
        "log_scope": "ecosystem"  # This is ecosystem-specific
    })
    
    # ... execute task
```

2. Email polling (if ecosystem-specific):
```python
# modules/email/smtp.py
async def poll_imap(ecosystem_id: int, provider_config: dict):
    logger = StructuredLogger("email")
    logger.set_user_context(None, ecosystem_id)
    
    logger.info("Polling IMAP", extra={
        "ecosystem_id": ecosystem_id,
        "log_scope": "ecosystem"
    })
```

---

## Migration Strategy

### Step 1: Add log_scope Column (Non-Breaking)
```bash
docker exec -it api-1 alembic revision --autogenerate -m "add_log_scope_to_log_entries"
docker exec -it api-1 alembic upgrade head
```

### Step 2: Backfill Existing Logs
```python
# Migration script
def upgrade():
    # Add column
    op.add_column('log_entries', sa.Column('log_scope', sa.String(20), nullable=True))
    
    # Backfill existing logs
    connection = op.get_bind()
    
    # Ecosystem logs: has ecosystem_id and is agent/conversation/tool related
    connection.execute("""
        UPDATE log_entries 
        SET log_scope = 'ecosystem'
        WHERE ecosystem_id IS NOT NULL 
        AND category IN ('agent', 'conversation', 'tool', 'user_action')
    """)
    
    # Request-scoped: has ecosystem_id but is system category
    connection.execute("""
        UPDATE log_entries 
        SET log_scope = 'request'
        WHERE ecosystem_id IS NOT NULL 
        AND log_scope IS NULL
    """)
    
    # Global: no ecosystem_id and is startup/health/migration
    connection.execute("""
        UPDATE log_entries 
        SET log_scope = 'global'
        WHERE ecosystem_id IS NULL 
        AND category IN ('startup', 'shutdown', 'migration', 'health', 'system')
    """)
    
    # Multi-ecosystem: everything else with no ecosystem_id
    connection.execute("""
        UPDATE log_entries 
        SET log_scope = 'multi_ecosystem'
        WHERE ecosystem_id IS NULL 
        AND log_scope IS NULL
    """)
    
    # Create index
    op.create_index('ix_log_entries_log_scope', 'log_entries', ['log_scope'])
```

### Step 3: Update Middleware (Gradual Rollout)
1. Deploy middleware changes to capture ecosystem_id from URL
2. Monitor logs to ensure ecosystem_id is being set correctly
3. Adjust log_scope classification as needed

### Step 4: Update API Endpoints (Feature Flag)
1. Add new endpoints (`/global/logs`, `/my-ecosystems/logs`)
2. Update existing endpoint with proper filtering
3. Test with superuser and regular admin accounts
4. Enable feature flag in production

### Step 5: Update Frontend (Progressive Enhancement)
1. Add ecosystem selector component
2. Update API calls to use new endpoints
3. Test multi-ecosystem scenarios
4. Deploy to production

---

## Performance Considerations

### Indexing Strategy

```sql
-- Existing indexes
CREATE INDEX ix_log_entries_ecosystem_id ON log_entries(ecosystem_id);
CREATE INDEX ix_log_entries_level ON log_entries(level);
CREATE INDEX ix_log_entries_timestamp ON log_entries(timestamp DESC);

-- New indexes for multi-tenant queries
CREATE INDEX ix_log_entries_log_scope ON log_entries(log_scope);
CREATE INDEX ix_log_entries_ecosystem_scope ON log_entries(ecosystem_id, log_scope, level, timestamp DESC);

-- For superuser global view
CREATE INDEX ix_log_entries_global_view ON log_entries(level, timestamp DESC) WHERE log_scope IN ('global', 'multi_ecosystem');
```

### Query Optimization

**Ecosystem-Scoped Query** (most common):
```sql
-- Optimized for single ecosystem view
SELECT * FROM log_entries
WHERE ecosystem_id = 1 
AND log_scope IN ('ecosystem', 'request')
AND level >= 40
ORDER BY timestamp DESC
LIMIT 100;

-- Uses index: ix_log_entries_ecosystem_scope
```

**Multi-Ecosystem Query** (less common):
```sql
-- For users with multiple ecosystems
SELECT * FROM log_entries
WHERE ecosystem_id IN (1, 2, 3)
AND log_scope IN ('ecosystem', 'request')
AND level >= 40
ORDER BY timestamp DESC
LIMIT 100;

-- Uses index: ix_log_entries_ecosystem_scope (with IN clause)
```

**Global Query** (superusers only):
```sql
-- For superuser global view
SELECT * FROM log_entries
WHERE level >= 40
ORDER BY timestamp DESC
LIMIT 100;

-- Uses index: ix_log_entries_global_view
```

### Partitioning Strategy (Future)

For very large deployments:
```sql
-- Partition by ecosystem_id for horizontal scaling
CREATE TABLE log_entries_ecosystem_1 PARTITION OF log_entries
FOR VALUES IN (1);

CREATE TABLE log_entries_ecosystem_2 PARTITION OF log_entries
FOR VALUES IN (2);

-- Partition global logs separately
CREATE TABLE log_entries_global PARTITION OF log_entries
FOR VALUES IN (NULL);
```

---

## Security Considerations

### 1. **Sensitive Data in Logs**

**Risk**: Logs may contain sensitive data (API keys, passwords, user data)

**Mitigation**:
- Already implemented: `modules/security/sanitization.py` redacts sensitive data
- Ensure all log entries pass through sanitization before storage
- Add audit trail for log access (who viewed what logs when)

### 2. **Cross-Ecosystem Data Leakage**

**Risk**: Ecosystem A admin sees logs from Ecosystem B

**Mitigation**:
- Strict filtering by ecosystem_id + log_scope
- Access control checks on every API call
- Audit logging for unauthorized access attempts

### 3. **Privilege Escalation**

**Risk**: Regular user gains access to admin logs

**Mitigation**:
- Role-based access control (RBAC) at API level
- Frontend hides admin-only features, but backend enforces
- Regular security audits of access patterns

---

## Testing Strategy

### Unit Tests

```python
# tests/test_logging_multi_tenant.py

def test_ecosystem_admin_sees_own_logs_only():
    """Ecosystem admin should only see their ecosystem's logs"""
    # Setup: Create 2 ecosystems, user is admin of ecosystem 1
    # Action: Request logs for ecosystem 1
    # Assert: Only ecosystem 1 logs returned
    # Assert: No ecosystem 2 logs returned
    # Assert: No global system logs returned

def test_superuser_sees_all_logs():
    """Superuser should see all logs"""
    # Setup: Create 2 ecosystems, user is superuser
    # Action: Request global logs
    # Assert: Logs from both ecosystems returned
    # Assert: Global system logs returned

def test_multi_ecosystem_user_sees_combined_logs():
    """User admin of multiple ecosystems sees combined view"""
    # Setup: User is admin of ecosystems 1 and 2
    # Action: Request "my ecosystems" logs
    # Assert: Logs from ecosystems 1 and 2 returned
    # Assert: No logs from ecosystem 3 returned
    # Assert: No global system logs returned

def test_log_scope_classification():
    """Logs are correctly classified by scope"""
    # Setup: Create logs with various categories
    # Assert: Agent logs have log_scope='ecosystem'
    # Assert: Middleware logs with ecosystem_id have log_scope='request'
    # Assert: Startup logs have log_scope='global'
    # Assert: Scheduler logs without ecosystem_id have log_scope='multi_ecosystem'
```

### Integration Tests

```python
def test_end_to_end_logging_flow():
    """Test complete logging flow from request to dashboard"""
    # 1. Make API request to ecosystem 1
    # 2. Verify log created with correct ecosystem_id and log_scope
    # 3. Login as ecosystem 1 admin
    # 4. Request logs via API
    # 5. Verify log appears in response
    # 6. Login as ecosystem 2 admin
    # 7. Request logs via API
    # 8. Verify ecosystem 1 log does NOT appear
```

---

## Rollout Plan

### Week 1: Database Schema
- [ ] Create migration for log_scope column
- [ ] Backfill existing logs
- [ ] Deploy to staging
- [ ] Monitor query performance

### Week 2: Backend API
- [ ] Update middleware to capture ecosystem context
- [ ] Implement new API endpoints
- [ ] Update existing endpoint filtering
- [ ] Add access control tests
- [ ] Deploy to staging

### Week 3: Frontend
- [ ] Add ecosystem selector component
- [ ] Update API calls
- [ ] Add loading states and error handling
- [ ] Deploy to staging

### Week 4: Testing & Production
- [ ] End-to-end testing with real users
- [ ] Performance testing under load
- [ ] Security audit
- [ ] Deploy to production
- [ ] Monitor for issues

---

## Success Metrics

### Functional Metrics
- ✅ Ecosystem admins see only their logs
- ✅ Superusers see all logs
- ✅ Multi-ecosystem users can switch between ecosystems
- ✅ No cross-ecosystem data leakage
- ✅ All system logs properly categorized

### Performance Metrics
- ✅ Log queries < 200ms (p95)
- ✅ Dashboard load time < 1s (p95)
- ✅ No N+1 queries
- ✅ Database CPU usage < 50%

### Security Metrics
- ✅ Zero unauthorized access incidents
- ✅ All sensitive data redacted
- ✅ Audit trail for all log access
- ✅ Pass security penetration testing

---

## Conclusion

The current logging system has a critical multi-tenant isolation flaw. The proposed architecture:

1. **Properly categorizes logs** by scope (ecosystem, request, global, multi-ecosystem)
2. **Enforces strict access control** based on user role and ecosystem membership
3. **Provides appropriate views** for superusers, admins, and regular users
4. **Scales efficiently** with proper indexing and query optimization
5. **Maintains security** through sanitization and access auditing

**Next Steps**: Begin implementation with Phase 1 (middleware enhancements) and proceed through the rollout plan.

