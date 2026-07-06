# Avatar Implementation Roadmap: Path to Functional App

**Status**: System partially functional, avatar migration skipped, seeding errors present
**Goal**: Fully functional app with working avatar system
**Date**: 2025-11-03

---

## Current State Assessment

### ✅ What's Working
- Migrations complete without errors
- Core tables created (via `init_db()`)
- Basic seeding successful:
  - 5 Ecosystems
  - 3 Users  
  - 25 Agents
  - 13 Workflows
  - 3 Group chats

### ❌ What's Broken
1. **Avatar tables NOT created** - Migration skipped due to empty baseline
2. **OAuth2 seeding failing** - `ecosystem_id` NULL constraint violation
3. **Storage providers not configured** - File uploads failing
4. **Agent check-in seeding broken** - `Task.task_metadata` AttributeError
5. **Checkpointer not initialized** - Welcome messages failing

### 🔍 Root Cause
**Empty baseline migration + `init_db()` anti-pattern**:
- Baseline migration (`688daef425f2`) has `pass` in `upgrade()` - creates NO tables
- Core tables created by `init_db()` / `Base.metadata.create_all()` AFTER migrations run
- Avatar migration checks for `agents`, `users`, `ecosystems` tables → finds none → skips
- Then `init_db()` creates core tables, but avatar migration already ran

---

## Roadmap: 3 Phases

### **Phase 1: Emergency Fixes (Immediate - Get App Running)** ⚡
**Goal**: Make app functional NOW, defer proper architecture

#### Step 1.1: Create Avatar Tables Manually
Since migration skipped, manually create tables after seeding:

```python
# Run inside container after seeding completes
docker exec -it api-1 python -c "
from modules.database import engine
from modules.models import AgentAvatar, EcosystemAvatarLibrary, AvatarGenerationCost
from sqlalchemy import inspect

inspector = inspect(engine)
existing = inspector.get_table_names()

# Only create if missing
if 'agent_avatars' not in existing:
    AgentAvatar.__table__.create(engine)
    print('Created agent_avatars')
if 'ecosystem_avatar_library' not in existing:
    EcosystemAvatarLibrary.__table__.create(engine)
    print('Created ecosystem_avatar_library')
if 'avatar_generation_costs' not in existing:
    AvatarGenerationCost.__table__.create(engine)
    print('Created avatar_generation_costs')
"
```

**OR** add post-seeding hook to `YAMLSeeder`:
```python
# In modules/yaml_seeder.py after seed_all()
def create_missing_tables(self):
    """Create tables that migrations skipped (emergency fix)."""
    from sqlalchemy import inspect
    inspector = inspect(self.engine)
    existing = inspector.get_table_names()
    
    missing_tables = []
    for table_name, table in Base.metadata.tables.items():
        if table_name not in existing:
            table.create(self.engine)
            missing_tables.append(table_name)
    
    if missing_tables:
        logger.warning(f"Created missing tables (emergency fix): {missing_tables}")
```

#### Step 1.2: Fix OAuth2 Seeding
**Issue**: `ecosystem_id` is NULL

```python
# In modules/seeders/oauth2_seeder.py
# Find where OAuth2Client is created, ensure ecosystem_id is set
OAuth2Client(
    client_id="laborforge_admin",
    client_secret="...",
    name="LaborForge Admin Tools",
    ecosystem_id=1,  # ← ADD THIS (admin ecosystem)
    # ...
)
```

#### Step 1.3: Fix Storage Provider Configuration
**Issue**: No default storage provider

Add to `imports/ecosystems/admin/ecosystem.yaml`:
```yaml
storage_providers:
  - provider_name: local
    config:
      base_path: /app/data/uploads
    is_default: true
```

#### Step 1.4: Fix Agent Check-in Seeding
**Issue**: `Task.task_metadata` doesn't exist

```python
# In modules/scheduler/seed_agent_checkin_tasks.py line 131
# WRONG:
Task.task_metadata["target_agent_id"].as_integer() == agent.id

# CORRECT:
Task.task_config["target_agent_id"] == str(agent.id)
# OR
filter(Task.id.in_(task_ids_for_agent))
```

#### Step 1.5: Initialize Checkpointer on Startup
**Issue**: Checkpointer not initialized before use

```python
# In runtime/api.py startup event
@app.on_event("startup")
async def startup_event():
    # ... existing code ...
    
    # Initialize checkpointer
    from modules.conversations.checkpointer import setup_checkpointer
    await setup_checkpointer()
    logger.info("LangGraph checkpointer initialized")
```

**Timeline**: 30-45 minutes
**Outcome**: App starts, avatar tables exist, basic functionality works

---

### **Phase 2: Proper Migration Architecture (Next Sprint)** 🏗️
**Goal**: Fix the migration anti-pattern properly

#### Step 2.1: Populate Baseline Migration
Generate DDL for all core tables and add to baseline:

```bash
# Option A: Use Alembic to auto-generate from clean state
docker exec -it api-1 bash -c "
  # Backup current migration
  cp alembic/versions/688daef425f2_baseline.py alembic/versions/688daef425f2_baseline.py.bak
  
  # Generate new baseline from models
  alembic revision --autogenerate -m 'proper_baseline'
  
  # Manually merge into baseline file
"
```

#### Step 2.2: Remove `init_db()` Calls
Search and destroy all `init_db()` calls:

```bash
# Find all calls
grep -r "init_db()" modules/ runtime/ scripts/

# Replace with migration check
# In runtime/api.py:
from modules.database_health import check_database_health_on_startup
check_database_health_on_startup(engine, strict_mode=True)
```

#### Step 2.3: Update Avatar Migration
Remove the "skip if missing tables" logic - tables will exist from proper baseline.

#### Step 2.4: Add Migration Order Tests
```python
# tests/integration/test_migrations.py
def test_migration_order():
    """Ensure migrations create all required tables."""
    # Run all migrations
    alembic upgrade head
    
    # Check all models have tables
    inspector = inspect(engine)
    existing = inspector.get_table_names()
    
    for table in Base.metadata.tables.keys():
        assert table in existing, f"Table {table} not created by migrations"
```

**Timeline**: 2-3 hours
**Outcome**: Migrations are proper source of truth

---

### **Phase 3: Avatar Feature Testing & Polish (After Phase 2)** 🎨
**Goal**: Test and refine avatar functionality

#### Step 3.1: Test Avatar API Endpoints
```bash
# Test avatar creation
curl -X POST http://localhost:8080/api/avatars/agents/1/avatar/self-design \
  -H "Content-Type: application/json" \
  -d '{"style_preferences": ["anime", "professional"], "approval_required": false}'

# Test avatar retrieval
curl http://localhost:8080/api/avatars/agents/1/avatar
```

#### Step 3.2: Test Frontend Avatar Display
1. Navigate to `/chat`
2. Select agent with avatar enabled
3. Switch to "Avatar" mode
4. Verify sprite canvas renders

#### Step 3.3: Test Agent Self-Design Tools
```python
# In agent conversation, trigger:
"Design my visual appearance as a friendly anime-style character"

# Should call design_my_avatar tool
# Should generate images via AI
# Should save to database
```

#### Step 3.4: Performance & Edge Cases
- Test with missing image layers
- Test with invalid URLs
- Test concurrent avatar generation
- Test memory usage with multiple avatars

**Timeline**: 2-4 hours
**Outcome**: Avatar system fully functional and tested

---

## Immediate Action Plan (Next 1 Hour)

### Priority Order:
1. **Fix seeding errors** (OAuth2, storage, check-ins) ← Blocks app startup
2. **Create avatar tables** (post-seeding hook) ← Enables avatar feature
3. **Initialize checkpointer** (startup event) ← Fixes welcome messages
4. **Test app startup** ← Verify success
5. **Commit all fixes** ← Preserve work

### Files to Modify:
```
modules/yaml_seeder.py              # Add create_missing_tables()
modules/seeders/oauth2_seeder.py    # Fix ecosystem_id
imports/ecosystems/admin/ecosystem.yaml  # Add storage provider
modules/scheduler/seed_agent_checkin_tasks.py  # Fix Task.task_metadata
runtime/api.py                      # Initialize checkpointer
```

---

## Success Criteria

### Phase 1 Complete When:
- [ ] App starts without errors
- [ ] Frontend loads at http://localhost:3000
- [ ] Avatar tables exist in database
- [ ] Seeding completes without errors
- [ ] Can create conversations with agents

### Phase 2 Complete When:
- [ ] Baseline migration creates all core tables
- [ ] `init_db()` removed from codebase
- [ ] Fresh reset works: `docker-compose down -v && docker-compose up`
- [ ] Migration tests pass

### Phase 3 Complete When:
- [ ] Avatar API endpoints return 200
- [ ] Frontend avatar canvas renders sprite
- [ ] Agent can design its own avatar via tool
- [ ] Avatar persists across sessions

---

## Risk Assessment

### High Risk:
- **Baseline migration refactor** - Could break existing deployments
  - Mitigation: Test in isolated environment first

### Medium Risk:
- **Checkpointer initialization** - Timing issues with async startup
  - Mitigation: Add retry logic and health checks

### Low Risk:
- **Avatar table creation** - Simple DDL, no dependencies
- **OAuth2/storage fixes** - Configuration only

---

## Next Steps

**IMMEDIATE**: Start Phase 1 implementation
**After Phase 1**: Schedule Phase 2 for next sprint
**After Phase 2**: Feature testing and documentation

---

**Questions before proceeding?**
- Should I implement Phase 1 fixes now?
- Any preference on baseline migration approach (Phase 2)?
- Should avatar feature be optional/feature-flagged?

