# Phase 3: Memory Consolidation & Reflection Testing Guide

## 🎯 Overview

This guide covers testing for Phase 3 of the memory system implementation:
- **Agent-driven consolidation workflows**
- **Memory deduplication and merging**
- **Reflection and pattern analysis**
- **Quality management (importance scoring, pruning)**
- **Scheduled and on-demand execution**

---

## 📋 Prerequisites

Before testing Phase 3, ensure Phase 1 & 2 are working:
- ✅ Agents can save and recall memories
- ✅ Scheduled extraction is running (every 15 minutes)
- ✅ Memory search returns relevant results

---

## 🧪 Test Suite

### **Test 1: Find Similar Memories (5 mins)**

**Purpose**: Verify the consolidation agent can identify duplicate/similar memories.

**Steps**:
1. **Create duplicate memories manually**:
   ```python
   # Open Python shell or notebook
   from modules.database import SessionLocal
   from modules.models import AgentMemory
   import uuid
   from datetime import datetime
   
   db = SessionLocal()
   
   # Create similar memories
   memories = [
       AgentMemory(
           memory_id=str(uuid.uuid4()),
           ecosystem_id=1,
           entity_type="user",
           entity_id=1,
           content="User prefers TypeScript",
           importance_score=0.6,
           created_at=datetime.utcnow()
       ),
       AgentMemory(
           memory_id=str(uuid.uuid4()),
           ecosystem_id=1,
           entity_type="user",
           entity_id=1,
           content="User likes TypeScript",
           importance_score=0.5,
           created_at=datetime.utcnow()
       ),
       AgentMemory(
           memory_id=str(uuid.uuid4()),
           ecosystem_id=1,
           entity_type="user",
           entity_id=1,
           content="User is working on a TypeScript project",
           importance_score=0.7,
           created_at=datetime.utcnow()
       )
   ]
   
   for mem in memories:
       db.add(mem)
   db.commit()
   db.close()
   ```

2. **Test consolidation workflow**:
   ```bash
   # Call API endpoint to trigger consolidation
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 1,
       "mode": "duplicates_only",
       "ecosystem_id": 1
     }'
   ```

3. **Expected Result**:
   - API returns `200 OK` with consolidation report
   - Agent's report includes:
     - "Found X groups of similar memories"
     - "Merged Y duplicate memories"
     - Details of what was merged
   - Check database: Duplicate memories should be consolidated

---

### **Test 2: Memory Reflection (5 mins)**

**Purpose**: Verify the agent can analyze memory patterns and generate insights.

**Steps**:
1. **Ensure you have diverse memories** (from Phase 2 testing or manually create them)

2. **Trigger reflection-only consolidation**:
   ```bash
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 1,
       "mode": "reflection_only",
       "ecosystem_id": 1
     }'
   ```

3. **Expected Result**:
   - Agent's report includes:
     - "Identified X recurring themes"
     - "User's primary interests: ..."
     - "Implicit goals detected: ..."
     - Pattern analysis
   - No memories are modified (reflection_only mode)
   - Report contains actionable insights

---

### **Test 3: Full Consolidation Workflow (10 mins)**

**Purpose**: Test complete consolidation including merge, reflect, and quality updates.

**Steps**:
1. **Prepare test data**:
   - Have at least 10 memories for a user
   - Include duplicates, related memories, and outdated ones

2. **Run full consolidation**:
   ```bash
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 1,
       "mode": "full",
       "ecosystem_id": 1
     }'
   ```

3. **Expected Result**:
   - Agent performs all consolidation steps:
     1. Finds similar memories
     2. Merges duplicates
     3. Reflects on patterns
     4. Updates importance scores
     5. Identifies outdated memories
     6. Generates comprehensive report
   - Database changes:
     - Fewer total memories (duplicates merged)
     - Updated importance scores
     - Structured data includes merge history
   - Report is detailed and human-readable

---

### **Test 4: Scheduled Consolidation (Daily)**

**Purpose**: Verify daily consolidation task runs automatically.

**Steps**:
1. **Check task registration**:
   - Look for startup log: `"Memory consolidation task registered (daily at 2 AM UTC)"`
   - Or check via API:
     ```bash
     curl "http://localhost:8000/memory-consolidation/status" \
       -H "Authorization: Bearer YOUR_TOKEN"
     ```

2. **Verify next run time**:
   - Status should show: `"next_run": "2025-10-09T02:00:00Z"` (or similar)

3. **Test immediate execution** (optional):
   ```python
   # Modify the cron trigger temporarily to run in 1 minute
   # Or wait until 2 AM UTC to observe natural execution
   ```

4. **Monitor logs at 2 AM UTC**:
   ```bash
   docker-compose -f docker/docker-compose.dev.yml logs -f api | grep -i "consolidation"
   ```

5. **Expected Result**:
   - At 2 AM UTC, logs show:
     - "Starting scheduled memory consolidation task"
     - "Users processed: X"
     - "Success: Y, Errors: Z"
     - "Memory consolidation task completed"
   - All users' memories are consolidated
   - Batch processing is efficient (uses `duplicates_only` mode)

---

### **Test 5: Batch Consolidation (All Users)**

**Purpose**: Test consolidation across multiple users.

**Steps**:
1. **Create memories for multiple users**:
   ```python
   # Create memories for users 1, 2, 3
   # Each with some duplicates
   ```

2. **Trigger batch consolidation**:
   ```bash
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "mode": "duplicates_only",
       "ecosystem_id": 1
     }'
   # Note: user_id is null = consolidate all users
   ```

3. **Expected Result**:
   - Response includes:
     - `"users_processed": 3` (or however many have memories)
     - `"success_count": 3`
     - `"error_count": 0`
   - Each user's memories are consolidated independently
   - Processing time is reasonable (< 5 seconds per user)

---

### **Test 6: Error Handling**

**Purpose**: Verify graceful handling of errors and edge cases.

**Steps**:
1. **Test with non-existent user**:
   ```bash
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 999999,
       "mode": "full",
       "ecosystem_id": 1
     }'
   ```
   - Expected: Returns error or "No memories found" message

2. **Test with no memories**:
   ```bash
   # User exists but has no memories
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 2,
       "mode": "full",
       "ecosystem_id": 1
     }'
   ```
   - Expected: `"No memories found for user 2"`

3. **Test non-admin access**:
   ```bash
   # Use non-admin token
   curl -X POST "http://localhost:8000/memory-consolidation/run" \
     -H "Authorization: Bearer REGULAR_USER_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": 1,
       "mode": "full",
       "ecosystem_id": 1
     }'
   ```
   - Expected: `403 Forbidden` - "Only admin users can trigger memory consolidation"

---

## 🔍 Verification Checklist

After running tests, verify:

### **Database Changes**:
```sql
-- Check total memories before/after
SELECT COUNT(*) FROM agent_memories WHERE entity_id = 1;

-- Check for merge history in structured_data
SELECT memory_id, content, structured_data 
FROM agent_memories 
WHERE structured_data::text LIKE '%merged_from%';

-- Check importance scores were updated
SELECT memory_id, content, importance_score, structured_data
FROM agent_memories
WHERE structured_data::text LIKE '%importance_updates%';
```

### **Logs**:
```bash
# Check for consolidation execution
docker-compose -f docker/docker-compose.dev.yml logs api | grep -i "consolidation"

# Should see:
# - "Starting memory consolidation workflow for user X"
# - "Memory consolidation completed for user X"
# - "Merged N memories into M"
# - Agent's reasoning and decisions
```

### **API Responses**:
- All responses include `"success": true` for valid requests
- Agent reports are detailed and human-readable
- Reports show specific actions taken (merges, deletions, updates)

---

## 📊 Success Criteria

Phase 3 is successful if:

1. ✅ **Consolidation tools work**: Agent can find, merge, and manage memories
2. ✅ **Reflection tools work**: Agent can analyze patterns and generate insights
3. ✅ **Workflows execute**: Both manual and scheduled consolidation run successfully
4. ✅ **Quality improves**: Duplicate memories are merged, importance scores are updated
5. ✅ **Scheduled task runs**: Daily consolidation executes at 2 AM UTC
6. ✅ **API endpoints work**: Manual consolidation via `/memory-consolidation/run`
7. ✅ **Error handling**: Graceful failures for edge cases
8. ✅ **Performance**: Batch consolidation processes users efficiently

---

## 🐛 Common Issues & Solutions

### **Issue 1: Consolidation task not registered**
**Symptom**: Status endpoint shows `"not_scheduled"`

**Solution**:
```bash
# Check API startup logs
docker-compose -f docker/docker-compose.dev.yml logs api | grep "consolidation"

# Should see: "Memory consolidation task registered (daily at 2 AM UTC)"
# If not, check imports in runtime/api.py
```

### **Issue 2: Agent doesn't find similar memories**
**Symptom**: Agent reports "No similar memories found" despite duplicates

**Solution**:
- Check that memories have embeddings (vector search required)
- Verify semantic search is working in Phase 2
- Try with more obviously similar memories (e.g., exact duplicates)

### **Issue 3: Merge fails**
**Symptom**: Agent identifies duplicates but merge tool fails

**Solution**:
```python
# Check database directly
from modules.database import SessionLocal
from modules.models import AgentMemory

db = SessionLocal()
mem = db.query(AgentMemory).filter(AgentMemory.memory_id == "MEMORY_ID").first()
print(mem)  # Verify memory exists

# Check for foreign key constraints or other issues
```

### **Issue 4: Scheduled task runs but does nothing**
**Symptom**: Task executes but no consolidation happens

**Solution**:
- Check that users actually have memories
- Verify `duplicates_only` mode is finding duplicates
- Review agent's reasoning in logs (may be correctly determining no action needed)

---

## 📝 Next Steps

After Phase 3 testing is complete:

1. **Monitor in production**:
   - Watch daily consolidation logs
   - Track memory count trends
   - Observe agent's decision patterns

2. **Optional: Add Phase 4 (Multi-Agent Memory)**:
   - Agent-specific memory namespaces
   - Shared team memory
   - Memory transfer between agents

3. **Optional: UI for consolidation**:
   - Frontend to view consolidation reports
   - Manual trigger button for admins
   - Memory timeline visualization

---

## 🎉 Completion

Phase 3 is complete when all tests pass and you're confident in:
- Agent-driven consolidation quality
- Scheduled execution reliability
- API endpoints for manual control
- Error handling and edge cases

**Ready to ship!** 🚀

