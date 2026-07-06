# Testing System Phase 1 Implementation Guide

**Status**: In Progress  
**Last Updated**: November 1, 2025  
**Completed**: BatchExecution model + migration, CLI test command  
**Remaining**: Batch API endpoints, Frontend components

---

## ✅ Completed Work

### 1. Database Schema
- ✅ Created `BatchExecution` model in `modules/models.py`
- ✅ Added `batch_execution_id` foreign key to `TestExecution`
- ✅ Generated and applied Alembic migration `0f7d0e29f685_add_batch_execution_system.py`

### 2. CLI Test Runner
- ✅ Added `laborforge test` command to `installer/cli/commands.py`
- ✅ Supports `--list`, `--suite`, `--category`, `--tag`, `--verbose` options
- ✅ Real-time test execution with progress indicators
- ✅ Summary report with pass/fail counts

---

## 🔄 In Progress: Batch Execution API

### Step 2.1: Add Batch Execution Endpoints

**File**: `modules/api/tests.py`

Add these endpoints after the existing test execution endpoints:

```python
# Batch Execution Models
class BatchExecutionRequest(BaseModel):
    suite_ids: List[int]
    name: Optional[str] = None
    description: Optional[str] = None
    execution_mode: str = "manual"
    parallel: bool = False
    stop_on_failure: bool = False
    max_parallel_workers: int = 3
    ecosystem_slug: Optional[str] = None
    variables: Optional[Dict[str, Any]] = None

class BatchExecutionResponse(BaseModel):
    batch_id: str
    status: str
    total_suites: int
    suite_ids: List[int]
    estimated_duration_seconds: Optional[float] = None
    
    class Config:
        from_attributes = True

class BatchExecutionStatus(BaseModel):
    batch_id: str
    name: Optional[str]
    status: str
    total_suites: int
    completed_suites: int
    passed_suites: int
    failed_suites: int
    skipped_suites: int
    start_time: Optional[datetime]
    end_time: Optional[datetime]
    duration_seconds: Optional[float]
    estimated_duration_seconds: Optional[float]
    execution_ids: List[str]
    current_suite: Optional[str] = None
    progress_percent: float = 0.0
    
    class Config:
        from_attributes = True

# Batch Execution Endpoints

@router.post("/execute/batch", response_model=BatchExecutionResponse)
async def execute_test_batch(
    batch_request: BatchExecutionRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """
    Execute multiple test suites in batch.
    
    Supports:
    - Sequential or parallel execution
    - Stop on first failure
    - Progress tracking
    - Estimated completion time
    """
    import uuid
    from modules.models import BatchExecution
    
    # Validate all suites exist and user has access
    suites = db.query(TestSuite).filter(TestSuite.id.in_(batch_request.suite_ids)).all()
    
    if len(suites) != len(batch_request.suite_ids):
        found_ids = [s.id for s in suites]
        missing_ids = [sid for sid in batch_request.suite_ids if sid not in found_ids]
        raise HTTPException(
            status_code=404,
            detail=f"Test suites not found: {missing_ids}"
        )
    
    # Check permissions
    if not current_user.is_superuser:
        for suite in suites:
            if suite.ecosystem_id:
                user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
                if suite.ecosystem_id not in user_ecosystems:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Access denied to test suite: {suite.name}"
                    )
    
    # Estimate duration based on historical data
    estimated_duration = None
    if batch_request.parallel:
        # Parallel: longest test duration
        max_duration = max([s.timeout_seconds or 300 for s in suites])
        estimated_duration = max_duration * 1.2  # Add 20% buffer
    else:
        # Sequential: sum of all durations
        total_duration = sum([s.timeout_seconds or 300 for s in suites])
        estimated_duration = total_duration * 1.1  # Add 10% buffer
    
    # Create batch execution record
    batch_id = str(uuid.uuid4())
    batch_execution = BatchExecution(
        id=batch_id,
        name=batch_request.name,
        description=batch_request.description,
        suite_ids=batch_request.suite_ids,
        execution_mode=batch_request.execution_mode,
        triggered_by="user",
        triggered_by_id=current_user.id,
        parallel=batch_request.parallel,
        stop_on_failure=batch_request.stop_on_failure,
        max_parallel_workers=batch_request.max_parallel_workers,
        total_suites=len(batch_request.suite_ids),
        status="pending",
        estimated_duration_seconds=estimated_duration
    )
    
    db.add(batch_execution)
    db.commit()
    db.refresh(batch_execution)
    
    # Queue batch execution in background
    background_tasks.add_task(
        _execute_batch_background,
        batch_id=batch_id,
        suite_ids=batch_request.suite_ids,
        parallel=batch_request.parallel,
        stop_on_failure=batch_request.stop_on_failure,
        max_workers=batch_request.max_parallel_workers,
        ecosystem_slug=batch_request.ecosystem_slug,
        variables=batch_request.variables,
        user_id=current_user.id
    )
    
    return BatchExecutionResponse(
        batch_id=batch_id,
        status="pending",
        total_suites=len(batch_request.suite_ids),
        suite_ids=batch_request.suite_ids,
        estimated_duration_seconds=estimated_duration
    )

@router.get("/execute/batch/{batch_id}", response_model=BatchExecutionStatus)
async def get_batch_execution_status(
    batch_id: str,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Get status of a batch execution."""
    from modules.models import BatchExecution
    
    batch = db.query(BatchExecution).filter(BatchExecution.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch execution not found")
    
    # Check permissions
    if not current_user.is_superuser and batch.triggered_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Calculate progress
    progress_percent = 0.0
    if batch.total_suites > 0:
        progress_percent = (batch.completed_suites / batch.total_suites) * 100
    
    # Get current running suite
    current_suite = None
    if batch.status == "running":
        running_executions = db.query(TestExecution).filter(
            TestExecution.batch_execution_id == batch_id,
            TestExecution.status == "running"
        ).all()
        if running_executions:
            suite = db.query(TestSuite).filter(
                TestSuite.id == running_executions[0].test_suite_id
            ).first()
            if suite:
                current_suite = suite.name
    
    return BatchExecutionStatus(
        batch_id=batch.id,
        name=batch.name,
        status=batch.status,
        total_suites=batch.total_suites,
        completed_suites=batch.completed_suites,
        passed_suites=batch.passed_suites,
        failed_suites=batch.failed_suites,
        skipped_suites=batch.skipped_suites,
        start_time=batch.start_time,
        end_time=batch.end_time,
        duration_seconds=batch.duration_seconds,
        estimated_duration_seconds=batch.estimated_duration_seconds,
        execution_ids=batch.execution_ids or [],
        current_suite=current_suite,
        progress_percent=progress_percent
    )

@router.post("/execute/batch/{batch_id}/cancel")
async def cancel_batch_execution(
    batch_id: str,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Cancel a running batch execution."""
    from modules.models import BatchExecution
    from datetime import datetime, timezone
    
    batch = db.query(BatchExecution).filter(BatchExecution.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch execution not found")
    
    # Check permissions
    if not current_user.is_superuser and batch.triggered_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    if batch.status not in ["pending", "running"]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel batch in status: {batch.status}"
        )
    
    # Cancel all running executions
    running_executions = db.query(TestExecution).filter(
        TestExecution.batch_execution_id == batch_id,
        TestExecution.status.in_(["pending", "running"])
    ).all()
    
    for execution in running_executions:
        await test_engine.cancel_execution(execution.execution_id)
    
    # Update batch status
    batch.status = "cancelled"
    batch.end_time = datetime.now(timezone.utc)
    if batch.start_time:
        batch.duration_seconds = (batch.end_time - batch.start_time).total_seconds()
    
    db.commit()
    
    return {"message": "Batch execution cancelled", "batch_id": batch_id}

@router.get("/execute/batch", response_model=List[BatchExecutionStatus])
async def list_batch_executions(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """List batch executions."""
    from modules.models import BatchExecution
    
    query = db.query(BatchExecution)
    
    # Filter by user if not superuser
    if not current_user.is_superuser:
        query = query.filter(BatchExecution.triggered_by_id == current_user.id)
    
    # Filter by status if provided
    if status:
        query = query.filter(BatchExecution.status == status)
    
    # Order by most recent first
    query = query.order_by(BatchExecution.created_at.desc())
    
    # Paginate
    batches = query.offset(offset).limit(limit).all()
    
    # Convert to response format
    results = []
    for batch in batches:
        progress_percent = 0.0
        if batch.total_suites > 0:
            progress_percent = (batch.completed_suites / batch.total_suites) * 100
        
        results.append(BatchExecutionStatus(
            batch_id=batch.id,
            name=batch.name,
            status=batch.status,
            total_suites=batch.total_suites,
            completed_suites=batch.completed_suites,
            passed_suites=batch.passed_suites,
            failed_suites=batch.failed_suites,
            skipped_suites=batch.skipped_suites,
            start_time=batch.start_time,
            end_time=batch.end_time,
            duration_seconds=batch.duration_seconds,
            estimated_duration_seconds=batch.estimated_duration_seconds,
            execution_ids=batch.execution_ids or [],
            progress_percent=progress_percent
        ))
    
    return results

# Background execution function
async def _execute_batch_background(
    batch_id: str,
    suite_ids: List[int],
    parallel: bool,
    stop_on_failure: bool,
    max_workers: int,
    ecosystem_slug: Optional[str],
    variables: Optional[Dict[str, Any]],
    user_id: int
):
    """Execute batch in background."""
    from modules.database import SessionLocal
    from modules.models import BatchExecution
    from datetime import datetime, timezone
    import asyncio
    
    db = SessionLocal()
    try:
        batch = db.query(BatchExecution).filter(BatchExecution.id == batch_id).first()
        if not batch:
            return
        
        # Update status to running
        batch.status = "running"
        batch.start_time = datetime.now(timezone.utc)
        db.commit()
        
        execution_ids = []
        
        if parallel:
            # Parallel execution
            async def run_suite(suite_id):
                try:
                    execution_id = await test_engine.execute_test_suite(
                        test_suite_id=suite_id,
                        execution_mode=batch.execution_mode,
                        triggered_by="batch",
                        triggered_by_id=user_id,
                        variables=variables,
                        ecosystem_slug=ecosystem_slug
                    )
                    
                    # Update execution with batch_id
                    execution = db.query(TestExecution).filter(
                        TestExecution.execution_id == execution_id
                    ).first()
                    if execution:
                        execution.batch_execution_id = batch_id
                        db.commit()
                    
                    return execution_id, True
                except Exception as e:
                    logger.error(f"Error executing suite {suite_id} in batch: {e}")
                    return None, False
            
            # Run in parallel with worker limit
            semaphore = asyncio.Semaphore(max_workers)
            
            async def run_with_semaphore(suite_id):
                async with semaphore:
                    return await run_suite(suite_id)
            
            results = await asyncio.gather(*[run_with_semaphore(sid) for sid in suite_ids])
            
            for execution_id, success in results:
                if execution_id:
                    execution_ids.append(execution_id)
                    batch.completed_suites += 1
                    if success:
                        batch.passed_suites += 1
                    else:
                        batch.failed_suites += 1
                else:
                    batch.skipped_suites += 1
                
                db.commit()
        
        else:
            # Sequential execution
            for suite_id in suite_ids:
                try:
                    execution_id = await test_engine.execute_test_suite(
                        test_suite_id=suite_id,
                        execution_mode=batch.execution_mode,
                        triggered_by="batch",
                        triggered_by_id=user_id,
                        variables=variables,
                        ecosystem_slug=ecosystem_slug
                    )
                    
                    # Update execution with batch_id
                    execution = db.query(TestExecution).filter(
                        TestExecution.execution_id == execution_id
                    ).first()
                    if execution:
                        execution.batch_execution_id = batch_id
                        db.commit()
                    
                    execution_ids.append(execution_id)
                    batch.completed_suites += 1
                    
                    # Check if test passed or failed
                    # Wait for completion
                    max_wait = 300  # 5 minutes
                    waited = 0
                    while waited < max_wait:
                        await asyncio.sleep(1)
                        waited += 1
                        
                        db.refresh(execution)
                        if execution.status in ["completed", "failed", "cancelled"]:
                            if execution.status == "completed" and execution.failure_count == 0:
                                batch.passed_suites += 1
                            else:
                                batch.failed_suites += 1
                                
                                # Stop on failure if configured
                                if stop_on_failure:
                                    batch.status = "failed"
                                    batch.result_summary = f"Stopped after failure in suite {suite_id}"
                                    db.commit()
                                    return
                            break
                    else:
                        # Timeout
                        batch.skipped_suites += 1
                    
                    db.commit()
                    
                except Exception as e:
                    logger.error(f"Error executing suite {suite_id} in batch: {e}")
                    batch.skipped_suites += 1
                    batch.errors.append({
                        "suite_id": suite_id,
                        "error": str(e)
                    })
                    db.commit()
                    
                    if stop_on_failure:
                        batch.status = "failed"
                        batch.result_summary = f"Stopped after error in suite {suite_id}: {e}"
                        db.commit()
                        return
        
        # Update final status
        batch.execution_ids = execution_ids
        batch.end_time = datetime.now(timezone.utc)
        batch.duration_seconds = (batch.end_time - batch.start_time).total_seconds()
        
        if batch.failed_suites > 0:
            batch.status = "failed"
            batch.result_summary = f"Completed with {batch.failed_suites} failures"
        else:
            batch.status = "completed"
            batch.result_summary = f"All {batch.passed_suites} tests passed"
        
        db.commit()
        
    except Exception as e:
        logger.error(f"Error in batch execution {batch_id}: {e}")
        batch = db.query(BatchExecution).filter(BatchExecution.id == batch_id).first()
        if batch:
            batch.status = "failed"
            batch.result_summary = f"Batch execution failed: {e}"
            batch.end_time = datetime.now(timezone.utc)
            if batch.start_time:
                batch.duration_seconds = (batch.end_time - batch.start_time).total_seconds()
            db.commit()
    finally:
        db.close()
```

### Step 2.2: Update Test Engine

**File**: `modules/test_engine.py`

Add cancel_execution method:

```python
async def cancel_execution(self, execution_id: str):
    """Cancel a running test execution."""
    if execution_id in self.active_executions:
        task = self.active_executions[execution_id]
        task.cancel()
        del self.active_executions[execution_id]
        
        # Update database
        db = next(get_db_session())
        try:
            execution = db.query(TestExecution).filter(
                TestExecution.execution_id == execution_id
            ).first()
            if execution:
                execution.status = "cancelled"
                execution.end_time = datetime.now(timezone.utc)
                if execution.start_time:
                    execution.duration_seconds = (execution.end_time - execution.start_time).total_seconds()
                db.commit()
        finally:
            db.close()
```

---

## 📝 Remaining Work

### Phase 1: Frontend Components

#### 1. Test Queue Component
**File**: `frontend/src/components/testing/TestQueue.tsx` (new)

Features:
- Checkbox selection for multiple tests
- Drag-and-drop reordering
- "Add to Queue" button
- "Run Queue" button with options (sequential/parallel)
- Queue status display
- Clear queue button

#### 2. Test Runner Dashboard
**File**: `frontend/src/components/testing/TestRunnerDashboard.tsx` (new)

Features:
- Real-time progress bar
- Live test status updates
- Pass/fail/skip counters
- Estimated time remaining
- Cancel batch button
- Test execution timeline

#### 3. Test Results Viewer
**File**: `frontend/src/components/testing/TestResultsViewer.tsx` (new)

Features:
- Expandable test details
- Color-coded indicators
- Error stack traces
- Test logs
- Duration breakdown
- Retry button

### Phase 2: Integration

#### Update TestsTab
**File**: `frontend/src/components/settings/TestsTab.tsx`

Add:
- Import new components
- Add "Queue" tab
- Add "Results" tab
- Integrate batch execution API calls
- Add real-time status polling

---

## 🧪 Testing Checklist

- [ ] Test batch execution with 2-3 suites sequentially
- [ ] Test batch execution with 2-3 suites in parallel
- [ ] Test stop-on-failure behavior
- [ ] Test batch cancellation
- [ ] Test progress tracking accuracy
- [ ] Test with failing tests
- [ ] Test with long-running tests (>60s)
- [ ] Test permissions (non-superuser access)
- [ ] Test CLI integration with batch execution
- [ ] Load test with 10+ suites

---

## 📚 Next Steps

1. Complete batch execution API implementation
2. Test API endpoints with Postman/curl
3. Create frontend components
4. Integrate components into TestsTab
5. Add WebSocket support for real-time updates
6. Update CLI to support batch execution
7. Write user documentation
8. Create demo video

---

**End of Implementation Guide**

