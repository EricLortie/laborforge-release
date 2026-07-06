# Database Health Check System

**Date**: October 31, 2024  
**Status**: ✅ Implemented  
**Version**: 1.0.0

---

## 📋 Overview

The Database Health Check System is a comprehensive solution for detecting and preventing model-database drift in LaborForge. It replaces the problematic `Base.metadata.create_all()` pattern with a proper migration-based workflow.

### **Problem Solved**

Previously, `runtime/main.py` and `runtime/api.py` called `Base.metadata.create_all()` on every startup, which:
- Bypassed Alembic migration history
- Created model-database drift (294 drift items detected)
- Caused missing columns (e.g., `execution_order`)
- Made migrations unreliable and massive (1000+ lines)

### **Solution**

- ✅ Removed all `create_all()` calls from production code
- ✅ Added comprehensive health check system
- ✅ Deprecated `init_db()` with warnings
- ✅ Updated `.cursorrules` to prevent recurrence
- ✅ Production-ready with strict mode support

---

## 🏗️ Architecture

### **Core Module: `modules/database_health.py`**

```
modules/database_health.py
├── MigrationStatus (Enum)
│   ├── UP_TO_DATE
│   ├── PENDING
│   ├── UNINITIALIZED
│   └── ERROR
│
├── DatabaseHealthCheck (Class)
│   ├── check_migration_status()
│   ├── check_database_connectivity()
│   ├── get_table_count()
│   ├── check_critical_tables()
│   └── perform_full_health_check()
│
└── check_database_health_on_startup() (Convenience Function)
```

### **Integration Points**

1. **`runtime/api.py`** (FastAPI startup)
   - Checks health on API startup
   - Logs warnings if issues found
   - Configurable strict mode

2. **`runtime/main.py`** (CLI startup)
   - Checks health before running scheduler
   - Same health check logic
   - Consistent behavior

3. **`modules/database.py`** (Deprecated init_db)
   - `init_db()` now emits deprecation warnings
   - Kept for backward compatibility
   - Will be removed in future version

---

## 🎯 Features

### **1. Migration Status Detection**

Checks if Alembic migrations are up to date:

```python
status = health_check.check_migration_status()

# Returns:
{
    "status": MigrationStatus.UP_TO_DATE,
    "current_revision": "abc123",
    "head_revision": "abc123",
    "pending_migrations": [],
    "message": "Database migrations are up to date: abc123"
}
```

**Detects**:
- ✅ Migrations up to date
- ⚠️ Pending migrations (with list)
- ⚠️ Uninitialized database
- ❌ Errors in migration system

### **2. Database Connectivity Check**

Verifies database is accessible:

```python
connectivity = health_check.check_database_connectivity()

# Returns:
{
    "connected": True,
    "message": "Database connection successful"
}
```

### **3. Critical Table Verification**

Ensures required tables exist:

```python
table_check = health_check.check_critical_tables(
    ["users", "ecosystems", "agents", "conversations"]
)

# Returns:
{
    "all_present": True,
    "missing_tables": [],
    "existing_tables": ["users", "ecosystems", "agents", "conversations"],
    "message": "All 4 critical tables are present"
}
```

### **4. Comprehensive Health Check**

Runs all checks together:

```python
results = health_check.perform_full_health_check(
    required_tables=["users", "ecosystems", "agents"],
    strict_mode=False  # True in production
)

# Returns:
{
    "healthy": True,
    "checks": {
        "connectivity": {...},
        "migrations": {...},
        "critical_tables": {...}
    },
    "summary": "[OK] Database is healthy and ready"
}
```

---

## 🚀 Usage

### **Development Mode (Warnings Only)**

```python
from modules.database import engine
from modules.database_health import check_database_health_on_startup

# Check health, log warnings, but don't fail
is_healthy = check_database_health_on_startup(
    engine=engine,
    strict_mode=False,
    required_tables=["users", "ecosystems", "agents"]
)

if not is_healthy:
    logger.warning("Database has issues, but starting anyway")
```

**Output**:
```
[OK] Database health check passed
[OK] Database migrations are up to date: abc123
```

Or if issues:
```
[!] Database health issues: 2 pending migration(s)
  - Migrations: Database has 2 pending migration(s). Current: abc123, Head: def456. 
    Run 'alembic upgrade head' to apply migrations.
```

### **Production Mode (Fail Fast)**

```python
# Raise exception on any issues
is_healthy = check_database_health_on_startup(
    engine=engine,
    strict_mode=True,  # Fail fast
    required_tables=["users", "ecosystems", "agents"]
)

# If not healthy, RuntimeError is raised and app won't start
```

**Output** (on error):
```
RuntimeError: Database has 2 pending migration(s). Current: abc123, Head: def456. 
Run 'alembic upgrade head' to apply migrations.
```

---

## 📝 Implementation Details

### **Changes Made**

#### **1. Created `modules/database_health.py`** (New File)
- 400+ lines of comprehensive health check logic
- Enum-based status system
- Detailed error messages
- Production-ready with strict mode

#### **2. Modified `runtime/main.py`**
**Before**:
```python
# Create tables
Base.metadata.create_all(bind=engine)  # ❌ CAUSES DRIFT
```

**After**:
```python
# Check database health (migrations, connectivity, schema)
from modules.database_health import check_database_health_on_startup

is_healthy = check_database_health_on_startup(
    engine=engine,
    strict_mode=False,  # Set to True in production
    required_tables=["users", "ecosystems", "agents"]
)

if not is_healthy:
    logger.warning(
        "Database health check found issues. "
        "Run 'alembic upgrade head' to apply pending migrations."
    )
```

#### **3. Modified `runtime/api.py`**
Same change as `runtime/main.py`, integrated into FastAPI startup event.

#### **4. Modified `modules/database.py`**
**Before**:
```python
def init_db() -> None:
    """Create *all* tables."""
    Base.metadata.create_all(bind=engine)
```

**After**:
```python
def init_db() -> None:
    """
    DEPRECATED: Create *all* tables.
    
    WARNING: This function is deprecated and should not be used.
    It bypasses Alembic migrations and causes drift.
    """
    import warnings
    warnings.warn(
        "init_db() is deprecated. Use 'alembic upgrade head' instead.",
        DeprecationWarning,
        stacklevel=2
    )
    logger.warning("init_db() called - this is deprecated.")
    Base.metadata.create_all(bind=engine)
```

#### **5. Updated `.cursorrules`**
Added comprehensive section:
- ❌ **BANNED** `Base.metadata.create_all()` in production code
- ❌ **BANNED** `init_db()` (deprecated)
- ✅ **REQUIRED** Alembic migrations for all schema changes
- ✅ **REQUIRED** Database health checks on startup

---

## 🔍 How It Prevents Drift

### **The Old Problem**

```
1. Reset database → Alembic creates tables (migration history)
2. API starts → calls create_all() ⚠️
3. SQLAlchemy creates/modifies tables (models.py)
4. Database schema ≠ migration history
5. DRIFT CREATED ❌
```

### **The New Solution**

```
1. Reset database → Alembic creates tables (migration history)
2. API starts → checks migration status ✅
3. If migrations pending → logs warning/raises error
4. NO schema modification
5. Database schema = migration history ✅
```

---

## 📊 Health Check Workflow

```mermaid
graph TD
    A[Application Startup] --> B[Database Health Check]
    B --> C{Check Connectivity}
    C -->|Failed| D[Log Error / Raise Exception]
    C -->|Success| E{Check Migrations}
    E -->|Pending| F[Log Warning / Raise Exception]
    E -->|Up to Date| G{Check Critical Tables}
    G -->|Missing| H[Log Warning / Raise Exception]
    G -->|Present| I[Health Check Passed]
    I --> J[Continue Startup]
    D --> K{Strict Mode?}
    F --> K
    H --> K
    K -->|True| L[Raise RuntimeError - Stop Startup]
    K -->|False| M[Log Warning - Continue Startup]
```

---

## 🧪 Testing

### **Manual Testing**

```bash
# 1. Test with up-to-date migrations
docker exec laborforge-dev-api-1 alembic upgrade head
docker restart laborforge-dev-api-1
# Should see: [OK] Database health check passed

# 2. Test with pending migrations
# (Create a new migration but don't apply it)
docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "test"
docker restart laborforge-dev-api-1
# Should see: [!] Database has 1 pending migration(s)

# 3. Test with uninitialized database
# (Drop alembic_version table)
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c "DROP TABLE alembic_version;"
docker restart laborforge-dev-api-1
# Should see: [!] Database is not initialized with Alembic

# 4. Test strict mode
# (Modify runtime/api.py to set strict_mode=True)
# Should raise RuntimeError and prevent startup
```

### **Automated Testing**

```python
# tests/unit/test_database_health.py
import pytest
from modules.database_health import DatabaseHealthCheck, MigrationStatus

def test_migration_status_up_to_date(engine):
    health_check = DatabaseHealthCheck(engine)
    status = health_check.check_migration_status()
    assert status["status"] == MigrationStatus.UP_TO_DATE

def test_critical_tables_present(engine):
    health_check = DatabaseHealthCheck(engine)
    result = health_check.check_critical_tables(["users", "ecosystems"])
    assert result["all_present"] is True

def test_strict_mode_raises_on_pending(engine_with_pending_migrations):
    with pytest.raises(RuntimeError, match="pending migration"):
        check_database_health_on_startup(
            engine=engine_with_pending_migrations,
            strict_mode=True
        )
```

---

## 🚨 Migration to New System

### **For Existing Installations**

1. **Pull latest code**:
   ```bash
   git pull origin feature/database-provider-system
   ```

2. **Run database reset** (clears drift):
   ```bash
   python scripts/reset/reset_database.py --reset-optimized
   ```

3. **Restart containers**:
   ```bash
   docker compose -f docker/docker-compose.dev.yml restart api
   ```

4. **Verify health check works**:
   ```bash
   docker logs laborforge-dev-api-1 | grep "Database health"
   # Should see: [OK] Database health check passed
   ```

5. **Run drift detection** (should be clean):
   ```bash
   docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
   # Should see: [OK] No drift detected
   ```

---

## 📚 Best Practices

### **DO ✅**

1. **Use Alembic for ALL schema changes**:
   ```bash
   # Modify models.py
   docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "add_feature"
   docker exec laborforge-dev-api-1 alembic upgrade head
   ```

2. **Check health on startup**:
   ```python
   check_database_health_on_startup(engine, strict_mode=False)
   ```

3. **Use strict mode in production**:
   ```python
   check_database_health_on_startup(engine, strict_mode=True)
   ```

4. **Review autogenerated migrations**:
   - Should only include your changes
   - If 100+ lines, you have drift

5. **Run drift detection regularly**:
   ```bash
   docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
   ```

### **DON'T ❌**

1. **NEVER call `Base.metadata.create_all()` in production code**
   - Only allowed in test fixtures
   - Causes immediate drift

2. **NEVER use `init_db()`**
   - It's deprecated
   - Will be removed in future version

3. **NEVER skip migrations**
   - Don't modify `models.py` without creating a migration
   - Don't apply changes directly to database

4. **NEVER ignore health check warnings**
   - They indicate real problems
   - Fix them before deploying

---

## 🔮 Future Enhancements

### **Planned Features**

1. **Automated drift detection** (scheduled task)
   - Run schema inspector daily
   - Alert on drift detection
   - Integration with monitoring systems

2. **Migration approval workflow**
   - Require manual approval for production migrations
   - CI/CD gate for migration review
   - Automated backup before migration

3. **Schema versioning**
   - Track schema version in database
   - Prevent version mismatches
   - Support multiple schema versions (blue/green deployments)

4. **Health check API endpoint**
   - `/api/health/database` endpoint
   - Kubernetes readiness/liveness probes
   - Monitoring integration

5. **Migration rollback automation**
   - Automated backup before migration
   - One-command rollback
   - Rollback testing in CI/CD

---

## 📖 References

- **Root Cause Analysis**: `docs/analysis/DRIFT_ROOT_CAUSE_ANALYSIS.md`
- **Migration Guide**: `docs/development/ALEMBIC_MIGRATION_GUIDE.md`
- **Schema Introspection**: `scripts/introspection/README.md`
- **Cursor Rules**: `.cursorrules` (section 3: Database Migrations)

---

## 🎓 Lessons Learned

### **What Went Wrong**

1. **MVP Development Anti-Pattern**: Using `create_all()` for quick iteration
2. **Hidden Schema Changes**: `create_all()` on startup masked migration issues
3. **No Drift Detection**: Didn't notice drift until runtime errors

### **What We Fixed**

1. ✅ **Removed all `create_all()` calls** from production code
2. ✅ **Added comprehensive health checks** with strict mode
3. ✅ **Deprecated `init_db()`** with clear warnings
4. ✅ **Updated documentation** to prevent recurrence
5. ✅ **Created drift detection tools** for ongoing monitoring

### **Key Takeaways**

- 🎯 **Migrations are the ONLY way** to change schema
- 🎯 **Health checks prevent drift** before it causes problems
- 🎯 **Strict mode in production** ensures reliability
- 🎯 **Documentation prevents recurrence** of anti-patterns

---

**TL;DR**: Replaced `Base.metadata.create_all()` with proper health checks. Database schema now managed exclusively through Alembic migrations. Drift prevention is now built into the application startup. Production-ready with strict mode support. 🎯

