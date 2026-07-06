# RAG Pipeline Cleanup - Work Plan

**Created**: 2025-10-18  
**Status**: In Progress  
**Goal**: Fix remaining technical debt and polish issues from RAG repair

---

## 🎯 **Objectives**

1. ✅ Commit RAG repair work (v0.21.0)
2. ⏳ Fix ChromaDB dimension validation warning
3. ⏳ Fix RAG task status 404 errors
4. ⏳ Fix memory task serialization failures
5. ⏳ Migrate Pydantic orm_mode to from_attributes

---

## 📝 **Task Breakdown**

### Task 1: ChromaDB Dimension Validation Warning ⚠️
**Priority**: HIGH (annoying log pollution)  
**Effort**: 5 minutes  
**Status**: Not started

**Problem**:
```python
# Line 228 in modules/providers/vector/chroma.py
if sample_results and sample_results.get("embeddings") and sample_results["embeddings"]:
    # ERROR: "The truth value of an array with more than one element is ambiguous"
```

**Root Cause**:
- ChromaDB returns embeddings as numpy array
- Boolean evaluation of numpy array with >1 element is ambiguous
- Python doesn't know if you mean `.any()` or `.all()`

**Solution**:
```python
# Check if embeddings key exists and has content
if sample_results and "embeddings" in sample_results and len(sample_results["embeddings"]) > 0:
    existing_dimension = len(sample_results["embeddings"][0])
```

**Impact**: Clean logs, proper dimension validation

---

### Task 2: RAG Task Status 404 Errors
**Priority**: HIGH (user experience)  
**Effort**: 30-60 minutes  
**Status**: Not started

**Problem**:
```
GET /api/tasks/rag_doc_2_ HTTP/1.1" 404 Not Found
```

**Root Causes (Need Investigation)**:
1. **ID Mismatch**: Frontend queries with prefix `rag_doc_2_`, backend stores full ID `rag_doc_2_d8222497`
2. **Task Deletion**: Task completes and gets deleted before frontend can query
3. **Route Parsing**: Trailing underscore in route not handled correctly

**Investigation Steps**:
1. Check frontend code for task ID construction
2. Check backend task API endpoint routing
3. Check task lifecycle (when is it deleted?)
4. Check APScheduler task storage

**Possible Solutions**:
1. **Frontend fix**: Use full task ID from creation response
2. **Backend fix**: Support prefix queries (e.g., `GET /api/tasks?id_prefix=rag_doc_2_`)
3. **Task retention**: Keep completed tasks for 5 minutes for status queries
4. **Route fix**: Handle trailing underscore or remove it

---

### Task 3: Memory Task Serialization Failures
**Priority**: MEDIUM (feature not working)  
**Effort**: 1-2 hours  
**Status**: Not started

**Problem**:
```
Failed to register memory extraction task: This Job cannot be serialized...
```

**Root Cause**:
- Memory extraction/consolidation tasks defined as nested functions
- APScheduler can't serialize nested/lambda functions
- Requires module:function reference format

**Solution**:
1. Move nested task functions to module level
2. Use string references: `"modules.memory:extract_memory_task"`
3. Or refactor to use class-based tasks

**Files to Check**:
- Search for memory task registration
- Look for `add_job()` calls with nested functions
- Refactor to module-level functions

---

### Task 4: Pydantic V2 Migration (orm_mode → from_attributes)
**Priority**: LOW (cosmetic warning)  
**Effort**: 15-30 minutes  
**Status**: Not started

**Problem**:
```
UserWarning: Valid config keys have changed in V2: 
* 'orm_mode' has been renamed to 'from_attributes'
```

**Solution**:
```python
# OLD (Pydantic V1)
class Config:
    orm_mode = True

# NEW (Pydantic V2)
class Config:
    from_attributes = True
```

**Files to Update**:
- Search entire codebase for `orm_mode`
- Replace with `from_attributes`
- Test to ensure SQLAlchemy ORM integration still works

---

## 📊 **Progress Tracking**

| Task | Priority | Effort | Status | Time Spent |
|------|----------|--------|--------|------------|
| 1. ChromaDB Warning | HIGH | 5 min | Not started | - |
| 2. Task 404 | HIGH | 60 min | Not started | - |
| 3. Memory Serialization | MEDIUM | 120 min | Not started | - |
| 4. Pydantic V2 | LOW | 30 min | Not started | - |

**Total Estimated Effort**: 3.5 hours  
**Completion**: 0%

---

## 🎯 **Success Criteria**

### Task 1 Success:
- ✅ No more "truth value ambiguous" warnings
- ✅ Dimension validation logs show correct detection
- ✅ Existing/new dimension comparison works

### Task 2 Success:
- ✅ No more 404 errors on task status queries
- ✅ Frontend can track RAG processing status
- ✅ Users see "Processing...", "Completed", or "Failed" states

### Task 3 Success:
- ✅ No more serialization errors in logs
- ✅ Memory extraction tasks register successfully
- ✅ Memory features functional (if they exist)

### Task 4 Success:
- ✅ No more Pydantic warnings
- ✅ ORM models still work correctly
- ✅ No breaking changes

---

## 📝 **Notes**

- All tasks are independent and can be done in any order
- High priority items affect user experience
- Medium/low priority items are technical debt cleanup
- After completion, run full test suite and manual verification

---

## 🚀 **Execution Order**

1. **Task 1** (5 min) - Quick win, clean logs immediately
2. **Task 2** (60 min) - User-facing improvement
3. **Task 4** (30 min) - Easy cleanup while investigating Task 3
4. **Task 3** (120 min) - Most complex, do last

**Total Time**: ~3.5 hours

