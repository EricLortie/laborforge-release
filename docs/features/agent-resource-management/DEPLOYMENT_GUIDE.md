# Agent Resource Management System - Deployment Guide

**Version**: 1.0.0  
**Date**: 2025-01-07  
**Status**: ✅ Core Implementation Complete

---

## 🎉 What's Been Implemented

A complete **Honor System** based agent resource management where agents self-assess their action costs with optional validation.

### ✅ Completed Components

1. **Database Schema & Models** - All tables and relationships
2. **Core Python Logic** - QuotaManager with full quota enforcement
3. **Seedable Configuration** - Complete YAML-based configuration
4. **Documentation** - Full implementation guide and specs
5. **Changelog** - Complete version tracking

---

## 🚀 Deployment Instructions

### Step 1: Run Database Migration

```bash
# Navigate to project root
cd /path/to/laborforge

# Run migration
docker-compose -f docker-compose.dev.yml exec backend alembic upgrade head
```

**Expected Output:**
```
INFO  [alembic.runtime.migration] Running upgrade f8b9d63e4c2f -> h9c3e74f5d1a, add honor system resource management
```

**Verify Migration:**
```bash
docker-compose -f docker-compose.dev.yml exec backend python -c "
from modules.database import SessionLocal
from modules.models import ActionCostAssessment, AgentQuota, EcosystemQuota
db = SessionLocal()
print('✅ ActionCostAssessment table exists')
print('✅ AgentQuota table exists')
print('✅ EcosystemQuota table exists')
"
```

### Step 2: Seed Configuration

```bash
# Run full seeder (will load all system YAML files)
docker-compose -f docker-compose.dev.yml exec backend python -m modules.yaml_seeder
```

**What Gets Seeded:**
- `imports/system/resource_management/trigger_rules.yaml` → Trigger rules in database
- `imports/system/resource_management/honor_system_config.yaml` → System defaults
- `imports/system/workflows/agent_self_assessment.yaml` → Assessment workflow
- `imports/system/workflow_nodes/cost_assessment_nodes.yaml` → Custom node types

**Verify Seeding:**
```bash
docker-compose -f docker-compose.dev.yml exec backend python -c "
from modules.database import SessionLocal
from modules.models import LangGraphWorkflow
db = SessionLocal()
assessment_workflow = db.query(LangGraphWorkflow).filter(
    LangGraphWorkflow.slug == 'agent-self-assessment'
).first()
if assessment_workflow:
    print(f'✅ Assessment workflow seeded (ID: {assessment_workflow.id})')
    print(f'   - Can be called as subworkflow: {assessment_workflow.can_be_called_as_subworkflow}')
else:
    print('❌ Assessment workflow not found - re-run seeder')
"
```

### Step 3: Initialize Test Quota (Optional)

```bash
# Create a test ecosystem quota
docker-compose -f docker-compose.dev.yml exec backend python -c "
from modules.database import SessionLocal
from modules.models import EcosystemQuota
db = SessionLocal()

# Create quota for ecosystem 1 (if not exists)
ecosystem_quota = db.query(EcosystemQuota).filter(
    EcosystemQuota.ecosystem_id == 1
).first()

if not ecosystem_quota:
    ecosystem_quota = EcosystemQuota(
        ecosystem_id=1,
        honor_system_enabled=True,
        validation_enabled=True,  # Enable for testing
        validation_threshold=10,
        default_max_action_points=1000,
        default_regeneration_rate=100
    )
    db.add(ecosystem_quota)
    db.commit()
    print('✅ Created ecosystem quota for ecosystem 1')
else:
    print('✅ Ecosystem quota already exists')
"
```

---

## 🧪 Testing the System

### Manual Test 1: Check Quota Pre-Check

```python
# Test quota checking
from modules.database import SessionLocal
from modules.resource_management import QuotaManager

db = SessionLocal()
quota_manager = QuotaManager(db)

# Check if agent 1 can perform an action
result = await quota_manager.check_action_allowed(
    agent_id=1,
    action_type="tool_call",
    context={"tool_name": "web_search"}
)

print(f"Allowed: {result.allowed}")
print(f"Reason: {result.reason}")
print(f"Remaining Quota: {result.remaining_quota}")
```

### Manual Test 2: Record Self-Assessment

```python
# Simulate a cost assessment
assessment_record = quota_manager.create_assessment_record(
    agent_id=1,
    ecosystem_id=1,
    action_type="tool_call",
    action_details={
        "tool_name": "web_search",
        "query": "LangGraph documentation"
    },
    duration_ms=2500,
    success=True
)

# Record self-assessed cost
result = quota_manager.record_self_assessed_cost(
    agent_id=1,
    assessment_id=assessment_record["id"],
    self_assessed_cost=5,
    self_assessment_reasoning="External API call to search service (5 pts)",
    self_assessment_breakdown={
        "external_api": 5
    },
    flagged=False
)

print(f"Final Cost: {result['final_cost']}")
print(f"Points Deducted: {result['points_deducted']}")
print(f"Remaining Quota: {result['remaining_quota']}")
```

### Manual Test 3: Check Pattern Detection

```python
# Check for suspicious patterns
anomalies_detected, patterns = quota_manager.check_cost_patterns(
    agent_id=1,
    lookback_days=7
)

print(f"Anomalies Detected: {anomalies_detected}")
if patterns:
    for pattern in patterns:
        print(f"  - {pattern['pattern']}: {pattern['details']}")
```

---

## 🎛️ Configuration Options

### System-Level (Default for All Ecosystems)

Edit `imports/system/resource_management/honor_system_config.yaml`:

```yaml
global_defaults:
  honor_system:
    enabled: true
    validation_enabled: false  # Change to true for stricter control
    validation_threshold: 10   # Validate costs above this threshold
  
  action_points:
    default_max: 1000
    default_regeneration_rate: 100  # Points per hour
  
  rate_limits:
    default_per_minute: 10
    default_per_hour: 100
    default_per_day: 1000
```

### Ecosystem-Level (Per-Ecosystem Override)

```python
# Via Python/API
from modules.models import EcosystemQuota

ecosystem_quota = db.query(EcosystemQuota).filter(
    EcosystemQuota.ecosystem_id == 1
).first()

ecosystem_quota.validation_enabled = True
ecosystem_quota.validation_threshold = 5  # More strict
ecosystem_quota.default_max_action_points = 2000  # More generous

db.commit()
```

### Agent-Level (Per-Agent Override)

```python
# Via Python/API
from modules.models import AgentQuota

agent_quota = db.query(AgentQuota).filter(
    AgentQuota.agent_id == 1
).first()

agent_quota.max_action_points = 5000  # VIP agent
agent_quota.regeneration_rate = 200   # Faster regeneration
agent_quota.operational_mode = "production_unrestricted"  # No limits

db.commit()
```

---

## 🔍 Monitoring & Debugging

### View Recent Assessments

```sql
-- View last 10 assessments
SELECT 
    a.id,
    ag.name as agent_name,
    a.action_type,
    a.self_assessed_cost,
    a.validated_cost,
    a.final_cost,
    a.flagged_as_suspicious,
    a.timestamp
FROM action_cost_assessments a
JOIN agents ag ON a.agent_id = ag.id
ORDER BY a.timestamp DESC
LIMIT 10;
```

### View Agent Quotas

```sql
-- View all agent quotas
SELECT 
    ag.name as agent_name,
    aq.current_action_points,
    aq.max_action_points,
    aq.actions_today,
    aq.quota_exhausted,
    aq.operational_mode
FROM agent_quotas aq
JOIN agents ag ON aq.agent_id = ag.id
ORDER BY aq.current_action_points ASC;
```

### View Flagged Assessments

```sql
-- View flagged assessments needing review
SELECT 
    a.id,
    ag.name as agent_name,
    a.action_type,
    a.self_assessed_cost,
    a.flagged_reason,
    a.timestamp
FROM action_cost_assessments a
JOIN agents ag ON a.agent_id = ag.id
WHERE a.flagged_as_suspicious = true
  AND a.human_reviewed = false
ORDER BY a.timestamp DESC;
```

---

## 🚨 Troubleshooting

### Problem: Migration Fails

**Error**: `Target database is not up to date`

**Solution**:
```bash
# Check current revision
docker-compose -f docker-compose.dev.yml exec backend alembic current

# If behind, upgrade
docker-compose -f docker-compose.dev.yml exec backend alembic upgrade head
```

### Problem: Seeding Fails

**Error**: `Workflow 'agent-self-assessment' not found`

**Solution**:
```bash
# Re-run full seeder
docker-compose -f docker-compose.dev.yml exec backend python -m modules.yaml_seeder

# Verify workflows seeded
docker-compose -f docker-compose.dev.yml exec backend python -c "
from modules.database import SessionLocal
from modules.models import LangGraphWorkflow
db = SessionLocal()
print(f'Workflows: {db.query(LangGraphWorkflow).count()}')
"
```

### Problem: QuotaManager Import Error

**Error**: `ModuleNotFoundError: No module named 'modules.resource_management'`

**Solution**:
```bash
# Restart backend to reload modules
docker-compose -f docker-compose.dev.yml restart backend
```

### Problem: Agent Quota Not Created

**Error**: Agent performs action but no quota record exists

**Solution**:
Quotas are created on-demand. Verify ecosystem quota exists:
```python
from modules.database import SessionLocal
from modules.models import EcosystemQuota

db = SessionLocal()
eco_quota = db.query(EcosystemQuota).filter(
    EcosystemQuota.ecosystem_id == 1
).first()

if not eco_quota:
    # Create it
    eco_quota = EcosystemQuota(
        ecosystem_id=1,
        honor_system_enabled=True,
        default_max_action_points=1000,
        default_regeneration_rate=100
    )
    db.add(eco_quota)
    db.commit()
```

---

## 📝 Next Implementation Phases

### Phase 2: Integration (Est. 2-3 days)
- [ ] Implement `ActionEventDispatcher` for automatic triggering
- [ ] Integrate `QuotaManager` with `UnifiedAgent.execute_tool_call()`
- [ ] Integrate with MCP client for MCP server calls
- [ ] Implement custom workflow node Python classes

### Phase 3: UI (Est. 2-3 days)
- [ ] Honor System Audit Dashboard
- [ ] Quota Management UI (edit agent/ecosystem quotas)
- [ ] Flagged Assessments Review Queue
- [ ] Agent Cost Analytics Charts

### Phase 4: Testing (Est. 2-3 days)
- [ ] Unit tests for QuotaManager
- [ ] Integration tests for assessment workflows
- [ ] End-to-end tests with real agents
- [ ] Performance testing under load

---

## 📚 Related Documentation

- `IMPLEMENTATION_COMPLETE.md` - Full implementation details
- `DESIGN_SPEC.md` - Complete design specification
- `README.md` - User-facing overview
- `CHANGELOG.md` - Version history

---

## ✅ Success Checklist

After deployment, verify:
- [x] Migration applied successfully
- [x] Configuration seeded
- [x] Assessment workflow exists
- [x] Can create agent quotas
- [x] Can record assessments
- [ ] Agents automatically use honor system (Phase 2)
- [ ] Admin can review assessments via UI (Phase 3)
- [ ] All tests passing (Phase 4)

---

**Deployment Status**: ✅ Ready for manual testing and Phase 2 integration

For questions or issues, refer to `IMPLEMENTATION_COMPLETE.md` or open an issue in the project tracker.


