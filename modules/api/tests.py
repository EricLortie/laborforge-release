"""
Tests API endpoints for LaborForge testing system.

This module provides endpoints for:
- Test suite management (CRUD operations)
- Test execution and monitoring
- Test results and analytics
- Test configuration management
"""

import logging
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from slugify import slugify

from modules.database import get_db_session
from modules.models import (
    TestSuite, TestExecution, TestPrompt, TestVariable,
    User, Ecosystem, Agent
)
from modules.test_engine import get_test_engine
from modules.test_discovery import test_discovery
from modules.test_prerequisites import validate_test_prerequisites, PrerequisiteReport
from modules.api.auth import current_active_user, get_current_superuser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tests", tags=["tests"])

# Pydantic models for API requests/responses
class TestSuiteCreate(BaseModel):
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    category: str = "system"
    test_type: str = "functional"
    execution_mode: str = "manual"
    schedule_cron: Optional[str] = None
    is_active: bool = True
    requires_agents: bool = False
    agent_ids: List[int] = Field(default_factory=list)
    ecosystem_id: Optional[int] = None
    test_config: Dict[str, Any] = Field(default_factory=dict)
    variables: Dict[str, Any] = Field(default_factory=dict)
    prompts: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = 300
    max_retries: int = 0
    parallel_execution: bool = False
    tags: List[str] = Field(default_factory=list)

class TestSuiteUpdate(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    test_type: Optional[str] = None
    execution_mode: Optional[str] = None
    schedule_cron: Optional[str] = None
    is_active: Optional[bool] = None
    requires_agents: Optional[bool] = None
    agent_ids: Optional[List[int]] = None
    ecosystem_id: Optional[int] = None
    test_config: Optional[Dict[str, Any]] = None
    variables: Optional[Dict[str, Any]] = None
    prompts: Optional[Dict[str, Any]] = None
    timeout_seconds: Optional[int] = None
    max_retries: Optional[int] = None
    parallel_execution: Optional[bool] = None
    tags: Optional[List[str]] = None

class TestSuiteResponse(BaseModel):
    id: int
    name: str
    slug: str
    description: Optional[str]
    category: str
    test_type: str
    execution_mode: str
    schedule_cron: Optional[str]
    is_active: bool
    requires_agents: bool
    agent_ids: Optional[List[int]]
    ecosystem_id: Optional[int]
    test_config: Optional[Dict[str, Any]]
    variables: Optional[Dict[str, Any]]
    prompts: Optional[Dict[str, Any]]
    timeout_seconds: int
    max_retries: int
    parallel_execution: bool
    tags: Optional[List[str]]
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class TestSuiteSummary(BaseModel):
    id: int
    name: str
    slug: str
    category: str
    test_type: str
    ecosystem_id: Optional[int]

    class Config:
        from_attributes = True


class TestExecutionRequest(BaseModel):
    test_suite_id: int
    execution_mode: str = "manual"
    variables: Optional[Dict[str, Any]] = {}
    triggered_by: str = "user"
    ecosystem_slug: Optional[str] = None


class TestExecutionResponse(BaseModel):
    execution_id: str
    test_suite_id: int
    status: str
    execution_mode: Optional[str] = None
    triggered_by: Optional[str] = None
    start_time: Optional[datetime]
    end_time: Optional[datetime]
    duration_seconds: Optional[float]
    result_summary: Optional[str]
    success_count: int
    failure_count: int
    total_count: int
    created_at: datetime
    suite: Optional[TestSuiteSummary] = None

    class Config:
        from_attributes = True


class TestExecutionListResponse(BaseModel):
    total: int
    items: List[TestExecutionResponse]

class TestResultDetail(BaseModel):
    test_name: str
    status: str
    duration: float
    result: Optional[Any]
    error: Optional[str]
    metadata: Optional[Dict[str, Any]]

def _generate_unique_test_suite_slug(
    db: Session,
    name: str,
    preferred_slug: Optional[str] = None,
    exclude_id: Optional[int] = None,
) -> str:
    """Generate a unique slug for a test suite based on the provided name."""
    base = slugify(preferred_slug or name) or "test-suite"
    candidate = base
    suffix = 1

    while True:
        existing = db.query(TestSuite).filter(TestSuite.slug == candidate).first()
        if not existing or (exclude_id is not None and existing.id == exclude_id):
            return candidate
        candidate = f"{base}-{suffix}"
        suffix += 1


def serialize_test_prompt(prompt: TestPrompt) -> Dict[str, Any]:
    return {
        "id": prompt.id,
        "name": prompt.name,
        "description": prompt.description,
        "prompt_type": prompt.prompt_type,
        "content": prompt.content,
        "variables": prompt.variables or {},
        "suite_id": prompt.test_suite_id,
        "agent_id": prompt.agent_id,
        "ecosystem_id": prompt.ecosystem_id,
        "is_system_prompt": prompt.is_system_prompt,
        "priority": prompt.priority,
        "is_active": prompt.is_active,
        "tags": prompt.tags or [],
        "created_at": prompt.created_at.isoformat() if prompt.created_at else None,
        "updated_at": prompt.updated_at.isoformat() if prompt.updated_at else None,
    }


def serialize_test_variable(variable: TestVariable) -> Dict[str, Any]:
    return {
        "id": variable.id,
        "name": variable.name,
        "description": variable.description,
        "value_type": variable.value_type,
        "default_value": variable.default_value,
        "value": variable.value,
        "suite_id": variable.test_suite_id,
        "ecosystem_id": variable.ecosystem_id,
        "is_global": variable.is_global,
        "is_encrypted": variable.is_encrypted,
        "is_required": variable.is_required,
        "validation_rules": variable.validation_rules or {},
        "created_at": variable.created_at.isoformat() if variable.created_at else None,
        "updated_at": variable.updated_at.isoformat() if variable.updated_at else None,
    }


# Test Suite Management Endpoints

@router.get("/suites", response_model=List[TestSuiteResponse])
async def list_test_suites(
    category: Optional[str] = Query(None, description="Filter by test category"),
    test_type: Optional[str] = Query(None, description="Filter by test type"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """List all test suites with optional filtering."""
    query = db.query(TestSuite)
    
    if category:
        query = query.filter(TestSuite.category == category)
    if test_type:
        query = query.filter(TestSuite.test_type == test_type)
    if ecosystem_id:
        query = query.filter(TestSuite.ecosystem_id == ecosystem_id)
    if is_active is not None:
        query = query.filter(TestSuite.is_active == is_active)
    
    # Apply ecosystem filtering based on user permissions
    if current_user and not current_user.is_superuser:
        # Filter by user's ecosystem memberships
        user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
        query = query.filter(TestSuite.ecosystem_id.in_(user_ecosystems))
    
    test_suites = query.all()
    return test_suites

@router.get("/suites/{suite_id}", response_model=TestSuiteResponse)
async def get_test_suite(
    suite_id: int,
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get a specific test suite by ID."""
    test_suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    # Check ecosystem access permissions
    if current_user and not current_user.is_superuser:
        if test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test suite")
    
    return test_suite

@router.post("/suites", response_model=TestSuiteResponse)
async def create_test_suite(
    test_suite: TestSuiteCreate,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Create a new test suite."""
    # Validate ecosystem access
    if test_suite.ecosystem_id:
        if not current_user.is_superuser:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to specified ecosystem")

    payload = test_suite.dict()
    payload["slug"] = _generate_unique_test_suite_slug(db, payload["name"], payload.get("slug"))

    # Normalize lists/dicts to avoid None
    payload["agent_ids"] = payload.get("agent_ids") or []
    payload["tags"] = payload.get("tags") or []
    payload["test_config"] = payload.get("test_config") or {}
    payload["variables"] = payload.get("variables") or {}
    payload["prompts"] = payload.get("prompts") or {}

    db_test_suite = TestSuite(
        **payload,
        created_by_user_id=current_user.id
    )
    
    db.add(db_test_suite)
    db.commit()
    db.refresh(db_test_suite)
    
    logger.info(f"Created test suite '{test_suite.name}' by user {current_user.id}")

    # Trigger auto-summarization in background if ecosystem is set
    if db_test_suite.ecosystem_id:
        try:
            from modules.services.summary_trigger_service import trigger_summary_if_needed
            trigger_summary_if_needed(
                db=db,
                subject_type="test_suite",
                subject_id=db_test_suite.id,
                ecosystem_id=db_test_suite.ecosystem_id,
                user_id=current_user.id,
                event="create"
            )
        except Exception as e:
            logger.warning(f"Failed to trigger test suite summarization: {e}")

    return db_test_suite

@router.put("/suites/{suite_id}", response_model=TestSuiteResponse)
async def update_test_suite(
    suite_id: int,
    test_suite_update: TestSuiteUpdate,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Update an existing test suite."""
    db_test_suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not db_test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        if db_test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if db_test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test suite")
    
    # Update fields
    update_data = test_suite_update.dict(exclude_unset=True)

    if "slug" in update_data or "name" in update_data:
        desired_slug = update_data.get("slug")
        name_basis = update_data.get("name", db_test_suite.name)
        update_data["slug"] = _generate_unique_test_suite_slug(
            db,
            name_basis,
            desired_slug or name_basis,
            exclude_id=db_test_suite.id,
        )

    if "agent_ids" in update_data and update_data["agent_ids"] is None:
        update_data["agent_ids"] = []
    if "tags" in update_data and update_data["tags"] is None:
        update_data["tags"] = []
    if "test_config" in update_data and update_data["test_config"] is None:
        update_data["test_config"] = {}
    if "variables" in update_data and update_data["variables"] is None:
        update_data["variables"] = {}
    if "prompts" in update_data and update_data["prompts"] is None:
        update_data["prompts"] = {}

    for field, value in update_data.items():
        setattr(db_test_suite, field, value)
    
    db_test_suite.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(db_test_suite)
    
    logger.info(f"Updated test suite '{db_test_suite.name}' by user {current_user.id}")
    return db_test_suite

@router.delete("/suites/{suite_id}")
async def delete_test_suite(
    suite_id: int,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Delete a test suite."""
    db_test_suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not db_test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        if db_test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if db_test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test suite")
    
    # Check if there are active executions
    active_executions = db.query(TestExecution).filter(
        TestExecution.test_suite_id == suite_id,
        TestExecution.status.in_(["pending", "running"])
    ).count()
    
    if active_executions > 0:
        raise HTTPException(
            status_code=400, 
            detail="Cannot delete test suite with active executions"
        )
    
    db.delete(db_test_suite)
    db.commit()
    
    logger.info(f"Deleted test suite '{db_test_suite.name}' by user {current_user.id}")
    return {"message": "Test suite deleted successfully"}

# Prerequisite Validation Models

class PrerequisiteReportResponse(BaseModel):
    """Response model for prerequisite validation."""
    can_run: bool
    blocking_issues: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    missing_agents: List[Dict[str, Any]] = Field(default_factory=list)
    missing_api_keys: List[str] = Field(default_factory=list)
    missing_ecosystem_config: List[str] = Field(default_factory=list)
    missing_providers: List[str] = Field(default_factory=list)
    available_agents: List[Dict[str, Any]] = Field(default_factory=list)
    ecosystem_status: Optional[Dict[str, Any]] = None
    recommendations: List[str] = Field(default_factory=list)
    
    class Config:
        from_attributes = True


# Prerequisite Validation Endpoints

@router.get("/suites/{suite_id}/prerequisites", response_model=PrerequisiteReportResponse)
async def validate_suite_prerequisites(
    suite_id: int,
    ecosystem_slug: Optional[str] = Query(None),
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """
    Validate prerequisites for a test suite.
    
    Returns detailed information about what's required to run the test,
    what's missing, and recommendations for setup.
    """
    # Verify test suite exists
    test_suite = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    # Check access permissions
    if not current_user.is_superuser:
        if test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test suite")
    
    try:
        report = await validate_test_prerequisites(
            test_suite_id=suite_id,
            ecosystem_slug=ecosystem_slug,
            db=db
        )
        
        return PrerequisiteReportResponse(
            can_run=report.can_run,
            blocking_issues=report.blocking_issues,
            warnings=report.warnings,
            missing_agents=report.missing_agents,
            missing_api_keys=report.missing_api_keys,
            missing_ecosystem_config=report.missing_ecosystem_config,
            missing_providers=report.missing_providers,
            available_agents=report.available_agents,
            ecosystem_status=report.ecosystem_status,
            recommendations=report.recommendations
        )
        
    except Exception as e:
        logger.error(f"Failed to validate prerequisites for test suite {suite_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to validate prerequisites"
        )


# Test Execution Endpoints

@router.post("/execute", response_model=TestExecutionResponse)
async def execute_test_suite(
    execution_request: TestExecutionRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Execute a test suite."""
    # Verify test suite exists and is active
    test_suite = db.query(TestSuite).filter(TestSuite.id == execution_request.test_suite_id).first()
    if not test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    if not test_suite.is_active:
        raise HTTPException(status_code=400, detail="Test suite is not active")
    
    # Validate prerequisites before execution
    try:
        prereq_report = await validate_test_prerequisites(
            test_suite_id=execution_request.test_suite_id,
            ecosystem_slug=execution_request.ecosystem_slug,
            db=db
        )
        
        if not prereq_report.can_run:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Test suite cannot run due to missing prerequisites",
                    "blocking_issues": prereq_report.blocking_issues,
                    "recommendations": prereq_report.recommendations
                }
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Failed to validate prerequisites before execution: {e}")
        # Continue with execution even if validation fails
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        if test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test suite")

    if execution_request.ecosystem_slug:
        target_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == execution_request.ecosystem_slug).first()
        if not target_ecosystem:
            raise HTTPException(status_code=404, detail="Target ecosystem not found")
        if not current_user.is_superuser:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if target_ecosystem.id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to specified ecosystem")
    
    try:
        # Start test execution
        engine = get_test_engine()
        execution_id = await engine.execute_test_suite(
            test_suite_id=execution_request.test_suite_id,
            execution_mode=execution_request.execution_mode,
            triggered_by=execution_request.triggered_by,
            triggered_by_id=current_user.id,
            variables=execution_request.variables,
            ecosystem_slug=execution_request.ecosystem_slug
        )
        
        # Get execution record
        execution = db.query(TestExecution).filter(
            TestExecution.execution_id == execution_id
        ).first()
        
        if execution:
            suite_summary = TestSuiteSummary.model_validate(test_suite)
            return TestExecutionResponse(
                execution_id=execution.execution_id,
                test_suite_id=execution.test_suite_id,
                status=execution.status,
                execution_mode=execution.execution_mode,
                triggered_by=execution.triggered_by,
                start_time=execution.start_time,
                end_time=execution.end_time,
                duration_seconds=execution.duration_seconds,
                result_summary=execution.result_summary,
                success_count=execution.success_count,
                failure_count=execution.failure_count,
                total_count=execution.total_count,
                created_at=execution.created_at,
                suite=suite_summary,
            )
        else:
            raise HTTPException(status_code=500, detail="Failed to create execution record")
            
    except Exception as e:
        logger.error(f"Failed to execute test suite {execution_request.test_suite_id}: {e}")
        raise HTTPException(status_code=500, detail="Test execution failed")

@router.get("/executions", response_model=TestExecutionListResponse)
async def list_test_executions(
    suite_id: Optional[int] = Query(None, description="Filter by test suite ID"),
    status: Optional[str] = Query(None, description="Filter by execution status"),
    triggered_by: Optional[str] = Query(None, description="Filter by trigger source"),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of executions to return"),
    offset: int = Query(0, ge=0, description="Number of executions to skip"),
    order: str = Query("desc", pattern="^(asc|desc)$", description="Sort order by creation time"),
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """List test executions with optional filtering and pagination."""

    query = db.query(TestExecution)

    if suite_id:
        query = query.filter(TestExecution.test_suite_id == suite_id)
    if status:
        query = query.filter(TestExecution.status == status)
    if triggered_by:
        query = query.filter(TestExecution.triggered_by == triggered_by)

    if current_user and not current_user.is_superuser:
        user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
        if user_ecosystems:
            query = query.join(TestSuite).filter(TestSuite.ecosystem_id.in_(user_ecosystems))
        else:
            return TestExecutionListResponse(total=0, items=[])

    total = query.count()

    if order.lower() == "asc":
        query = query.order_by(TestExecution.created_at.asc())
    else:
        query = query.order_by(TestExecution.created_at.desc())

    executions = query.offset(offset).limit(limit).all()

    suite_ids = {execution.test_suite_id for execution in executions}
    suites_map: Dict[int, TestSuite] = {}
    if suite_ids:
        suites = db.query(TestSuite).filter(TestSuite.id.in_(suite_ids)).all()
        suites_map = {suite.id: suite for suite in suites}

    items: List[TestExecutionResponse] = []
    for execution in executions:
        suite = suites_map.get(execution.test_suite_id)
        suite_summary = TestSuiteSummary.model_validate(suite) if suite else None
        items.append(
            TestExecutionResponse(
                execution_id=execution.execution_id,
                test_suite_id=execution.test_suite_id,
                status=execution.status,
                execution_mode=execution.execution_mode,
                triggered_by=execution.triggered_by,
                start_time=execution.start_time,
                end_time=execution.end_time,
                duration_seconds=execution.duration_seconds,
                result_summary=execution.result_summary,
                success_count=execution.success_count,
                failure_count=execution.failure_count,
                total_count=execution.total_count,
                created_at=execution.created_at,
                suite=suite_summary,
            )
        )

    return TestExecutionListResponse(total=total, items=items)


@router.get("/executions/{execution_id}", response_model=Dict[str, Any])
async def get_execution_status(
    execution_id: str,
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get the status of a test execution."""
    execution = db.query(TestExecution).filter(
        TestExecution.execution_id == execution_id
    ).first()
    
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    # Check ecosystem access permissions
    if current_user and not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this execution")
    
    # Get detailed status from test engine
    engine = get_test_engine()
    status = await engine.get_execution_status(execution_id)
    
    if status:
        return status
    else:
        # Fallback to database record
        return {
            "execution_id": execution.execution_id,
            "status": execution.status,
            "start_time": execution.start_time.isoformat() if execution.start_time else None,
            "end_time": execution.end_time.isoformat() if execution.end_time else None,
            "duration_seconds": execution.duration_seconds,
            "success_count": execution.success_count,
            "failure_count": execution.failure_count,
            "total_count": execution.total_count,
            "result_summary": execution.result_summary
        }

@router.post("/executions/{execution_id}/cancel")
async def cancel_execution(
    execution_id: str,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Cancel a running test execution."""
    execution = db.query(TestExecution).filter(
        TestExecution.execution_id == execution_id
    ).first()
    
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this execution")
    
    # Cancel execution
    engine = get_test_engine()
    success = await engine.cancel_execution(execution_id)
    
    if success:
        return {"message": "Execution cancelled successfully"}
    else:
        raise HTTPException(status_code=400, detail="Failed to cancel execution")

# Test Results and Analytics

@router.get("/executions/{execution_id}/results")
async def get_execution_results(
    execution_id: str,
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get detailed results for a test execution."""
    execution = db.query(TestExecution).filter(
        TestExecution.execution_id == execution_id
    ).first()
    
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    # Check ecosystem access permissions
    if current_user and not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this execution")
    
    return {
        "execution_id": execution.execution_id,
        "status": execution.status,
        "start_time": execution.start_time.isoformat() if execution.start_time else None,
        "end_time": execution.end_time.isoformat() if execution.end_time else None,
        "duration_seconds": execution.duration_seconds,
        "success_count": execution.success_count,
        "failure_count": execution.failure_count,
        "total_count": execution.total_count,
        "result_summary": execution.result_summary,
        "test_results": execution.test_results,
        "logs": execution.logs,
        "errors": execution.errors,
        "performance_metrics": {
            "memory_usage_mb": execution.memory_usage_mb,
            "cpu_usage_percent": execution.cpu_usage_percent,
            "tokens_used": execution.tokens_used,
            "cost": float(execution.cost) if execution.cost else None
        }
    }

@router.get("/analytics/summary")
async def get_test_analytics_summary(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    date_from: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    date_to: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get summary analytics for test executions."""
    query = db.query(TestExecution)
    
    # Apply filters
    if ecosystem_id:
        query = query.join(TestSuite).filter(TestSuite.ecosystem_id == ecosystem_id)
    
    if date_from:
        query = query.filter(TestExecution.created_at >= date_from)
    if date_to:
        query = query.filter(TestExecution.created_at <= date_to)
    
    # Apply ecosystem access permissions
    if current_user and not current_user.is_superuser:
        user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
        query = query.join(TestSuite).filter(TestSuite.ecosystem_id.in_(user_ecosystems))
    
    executions = query.all()
    
    # Calculate summary statistics
    total_executions = len(executions)
    successful_executions = len([e for e in executions if e.status == "completed"])
    failed_executions = len([e for e in executions if e.status == "failed"])
    cancelled_executions = len([e for e in executions if e.status == "cancelled"])
    
    total_duration = sum([e.duration_seconds or 0 for e in executions])
    avg_duration = total_duration / total_executions if total_executions > 0 else 0
    
    total_success_count = sum([e.success_count or 0 for e in executions])
    total_failure_count = sum([e.failure_count or 0 for e in executions])
    
    return {
        "total_executions": total_executions,
        "successful_executions": successful_executions,
        "failed_executions": failed_executions,
        "cancelled_executions": cancelled_executions,
        "success_rate": (successful_executions / total_executions * 100) if total_executions > 0 else 0,
        "total_tests_run": total_success_count + total_failure_count,
        "total_tests_passed": total_success_count,
        "total_tests_failed": total_failure_count,
        "test_success_rate": (total_success_count / (total_success_count + total_failure_count) * 100) if (total_success_count + total_failure_count) > 0 else 0,
        "avg_execution_duration": avg_duration,
        "total_execution_time": total_duration
    }

# Test Discovery and Catalog

@router.get("/catalog")
async def get_test_catalog(
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get a catalog of discovered test files organized by suite."""
    import os
    import importlib.util
    import inspect
    from pathlib import Path
    
    # Get the project root directory
    project_root = Path(__file__).parent.parent.parent
    
    # Common test directories and patterns
    test_dirs = [
        project_root / "tests",
        project_root / "test",
        project_root / "modules" / "tests",
        project_root / "frontend" / "src" / "__tests__",
        project_root / "frontend" / "tests"
    ]
    
    # Test file patterns
    test_patterns = ["test_*.py", "*_test.py", "*.test.py", "*.spec.js", "*.test.js", "*.test.ts", "*.test.tsx"]
    
    catalog = {}
    total_files = 0
    
    # First include database test suites (priority)
    try:
        db_suites = db.query(TestSuite).filter(TestSuite.is_active == True).all()
        if db_suites:
            if "database" not in catalog:
                catalog["database"] = []
            
            for suite in db_suites:
                catalog["database"].append({
                    "path": f"db://{suite.slug}",
                    "name": suite.name,
                    "markers": suite.tags or [],
                    "tests": [],
                    "is_test_file": False,
                    "suite_id": suite.id,
                    "description": suite.description
                })
    except Exception:
        # Database connection might fail, ignore
        pass
    
    # Then do file system discovery (secondary priority)
    for test_dir in test_dirs:
        if not test_dir.exists():
            continue
            
        suite_name = test_dir.name
        if suite_name not in catalog:
            catalog[suite_name] = []
        
        for pattern in test_patterns:
            for test_file in test_dir.glob(pattern):
                if test_file.is_file():
                    total_files += 1
                    
                    # Try to extract test information from Python files
                    if test_file.suffix == '.py':
                        try:
                            # Read file content instead of executing it to avoid pytest.skip() and other execution issues
                            with open(test_file, 'r', encoding='utf-8') as f:
                                content = f.read()
                            
                            # Find test functions and classes using regex instead of importing
                            import re
                            tests = []
                            
                            # Look for test functions (def test_*)
                            test_funcs = re.findall(r'def\s+(test_\w+)', content)
                            for func_name in test_funcs:
                                tests.append({
                                    'func': func_name,
                                    'class': None,
                                    'doc': ''
                                })
                            
                            # Look for test classes (class Test*)
                            test_classes = re.findall(r'class\s+(Test\w+)', content)
                            for class_name in test_classes:
                                tests.append({
                                    'func': class_name,
                                    'class': class_name,
                                    'doc': ''
                                })
                            
                            # Extract markers from function names
                            markers = []
                            if tests:
                                for test in tests:
                                    if test['func'] and 'test_' in test['func']:
                                        # Extract category from function name
                                        func_parts = test['func'].split('_')
                                        if len(func_parts) > 1:
                                            markers.append(func_parts[1])
                                
                                markers = list(set(markers))  # Remove duplicates
                                
                                catalog[suite_name].append({
                                    "path": str(test_file.relative_to(project_root)),
                                    "name": test_file.stem,
                                    "markers": markers,
                                    "tests": tests,
                                    "is_test_file": True
                                })
                                
                        except Exception as e:
                            # If we can't parse the file, still include it
                            catalog[suite_name].append({
                                "path": str(test_file.relative_to(project_root)),
                                "name": test_file.stem,
                                "markers": [],
                                "tests": [],
                                "is_test_file": True
                            })
                    
                    # For JavaScript/TypeScript files, just include basic info
                    elif test_file.suffix in ['.js', '.ts', '.tsx']:
                        catalog[suite_name].append({
                            "path": str(test_file.relative_to(project_root)),
                            "name": test_file.stem,
                            "markers": [],
                            "tests": [],
                            "is_test_file": True
                        })
    
    # Separate dynamic (database) and static (file system) tests
    dynamic_tests = catalog.get("database", [])
    static_tests = {k: v for k, v in catalog.items() if k != "database"}
    
    return {
        "dynamic_tests": {
            "suites": dynamic_tests,
            "total_suites": len(dynamic_tests),
            "type": "database"
        },
        "static_tests": {
            "suites": static_tests,
            "total_files": total_files,
            "type": "file_system"
        },
        "generated_at": datetime.now().isoformat()
    }

# Test Prompts Management Endpoints

@router.get("/prompts")
async def list_test_prompts(
    suite_id: Optional[int] = Query(None, description="Filter by test suite ID"),
    prompt_type: Optional[str] = Query(None, description="Filter by prompt type"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """List all test prompts with optional filtering."""
    query = db.query(TestPrompt)

    if suite_id:
        query = query.filter(TestPrompt.test_suite_id == suite_id)
    if prompt_type:
        query = query.filter(TestPrompt.prompt_type == prompt_type)
    if is_active is not None:
        query = query.filter(TestPrompt.is_active == is_active)

    if current_user and not current_user.is_superuser:
        user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
        if user_ecosystems:
            query = query.join(TestSuite, TestPrompt.test_suite_id == TestSuite.id)
            query = query.filter(TestSuite.ecosystem_id.in_(user_ecosystems))
        else:
            return []

    test_prompts = query.all()
    return [serialize_test_prompt(prompt) for prompt in test_prompts]

@router.get("/prompts/{prompt_id}")
async def get_test_prompt(
    prompt_id: int,
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get a specific test prompt by ID."""
    test_prompt = db.query(TestPrompt).filter(TestPrompt.id == prompt_id).first()
    if not test_prompt:
        raise HTTPException(status_code=404, detail="Test prompt not found")
    
    # Check ecosystem access permissions
    if current_user and not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == test_prompt.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test prompt")
    
    return serialize_test_prompt(test_prompt)

@router.post("/prompts")
async def create_test_prompt(
    data: dict,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Create a new test prompt."""
    required_fields = ['suite_id', 'name']
    for field in required_fields:
        if field not in data:
            raise HTTPException(status_code=400, detail=f"Missing required field: {field}")

    content = data.get('content') or data.get('prompt_text')
    if not content:
        raise HTTPException(status_code=400, detail="Missing required field: content")

    # Check if test suite exists and user has access
    test_suite = db.query(TestSuite).filter(TestSuite.id == data['suite_id']).first()
    if not test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    if not current_user.is_superuser:
        if test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to specified test suite")
    
    # Create the test prompt
    db_test_prompt = TestPrompt(
        test_suite_id=data['suite_id'],
        name=data['name'],
        description=data.get('description'),
        prompt_type=data.get('prompt_type', 'instruction'),
        content=content,
        variables=data.get('variables') or {},
        agent_id=data.get('agent_id'),
        ecosystem_id=data.get('ecosystem_id'),
        is_system_prompt=data.get('is_system_prompt', False),
        priority=data.get('priority', 0),
        is_active=data.get('is_active', True),
        tags=data.get('tags') or [],
    )
    
    db.add(db_test_prompt)
    db.commit()
    db.refresh(db_test_prompt)
    
    logger.info(f"Created test prompt '{data['name']}' by user {current_user.id}")
    return serialize_test_prompt(db_test_prompt)

@router.put("/prompts/{prompt_id}")
async def update_test_prompt(
    prompt_id: int,
    data: dict,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Update an existing test prompt."""
    db_test_prompt = db.query(TestPrompt).filter(TestPrompt.id == prompt_id).first()
    if not db_test_prompt:
        raise HTTPException(status_code=404, detail="Test prompt not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == db_test_prompt.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test prompt")
    
    updateable_fields = {
        'name': 'name',
        'description': 'description',
        'prompt_type': 'prompt_type',
        'content': 'content',
        'prompt_text': 'content',
        'is_active': 'is_active',
        'is_system_prompt': 'is_system_prompt',
        'priority': 'priority',
        'variables': 'variables',
        'tags': 'tags',
        'suite_id': 'test_suite_id',
        'test_suite_id': 'test_suite_id',
        'agent_id': 'agent_id',
        'ecosystem_id': 'ecosystem_id',
    }

    for incoming_field, model_field in updateable_fields.items():
        if incoming_field in data:
            value = data[incoming_field]
            if model_field in {'variables', 'tags'} and value is None:
                value = {} if model_field == 'variables' else []
            if model_field == 'test_suite_id' and value is not None:
                target_suite = db.query(TestSuite).filter(TestSuite.id == value).first()
                if not target_suite:
                    raise HTTPException(status_code=404, detail="Target test suite not found")
                if not current_user.is_superuser and target_suite.ecosystem_id:
                    user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
                    if target_suite.ecosystem_id not in user_ecosystems:
                        raise HTTPException(status_code=403, detail="Access denied to specified test suite")
            setattr(db_test_prompt, model_field, value)
    
    db_test_prompt.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(db_test_prompt)
    
    logger.info(f"Updated test prompt '{db_test_prompt.name}' by user {current_user.id}")
    return serialize_test_prompt(db_test_prompt)

@router.delete("/prompts/{prompt_id}")
async def delete_test_prompt(
    prompt_id: int,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Delete a test prompt."""
    db_test_prompt = db.query(TestPrompt).filter(TestPrompt.id == prompt_id).first()
    if not db_test_prompt:
        raise HTTPException(status_code=404, detail="Test prompt not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == db_test_prompt.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test prompt")
    
    db.delete(db_test_prompt)
    db.commit()
    
    logger.info(f"Deleted test prompt '{db_test_prompt.name}' by user {current_user.id}")
    return {"message": "Test prompt deleted successfully"}

# Test Variables Management Endpoints

@router.get("/variables")
async def list_test_variables(
    suite_id: Optional[int] = Query(None, description="Filter by test suite ID"),
    variable_type: Optional[str] = Query(None, description="Filter by variable type"),
    is_required: Optional[bool] = Query(None, description="Filter by required status"),
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """List all test variables with optional filtering."""
    query = db.query(TestVariable)
    
    if suite_id:
        query = query.filter(TestVariable.test_suite_id == suite_id)
    if variable_type:
        query = query.filter(TestVariable.variable_type == variable_type)
    if is_required is not None:
        query = query.filter(TestVariable.is_required == is_required)
    
    # Apply ecosystem filtering based on user permissions
    if current_user and not current_user.is_superuser:
        user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
        if user_ecosystems:
            query = query.join(TestSuite, TestVariable.test_suite_id == TestSuite.id)
            query = query.filter(TestSuite.ecosystem_id.in_(user_ecosystems))
        else:
            return []
    
    test_variables = query.all()
    return [serialize_test_variable(variable) for variable in test_variables]

@router.get("/variables/{variable_id}")
async def get_test_variable(
    variable_id: int,
    db: Session = Depends(get_db_session),
    current_user: Optional[User] = Depends(current_active_user)
):
    """Get a specific test variable by ID."""
    test_variable = db.query(TestVariable).filter(TestVariable.id == variable_id).first()
    if not test_variable:
        raise HTTPException(status_code=404, detail="Test variable not found")
    
    # Check ecosystem access permissions
    if current_user and not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == test_variable.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test variable")
    
    return serialize_test_variable(test_variable)

@router.post("/variables")
async def create_test_variable(
    data: dict,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Create a new test variable."""
    # Validate required fields
    required_fields = ['suite_id', 'name', 'variable_type', 'default_value']
    for field in required_fields:
        if field not in data:
            raise HTTPException(status_code=400, detail=f"Missing required field: {field}")
    
    # Check if test suite exists and user has access
    test_suite = db.query(TestSuite).filter(TestSuite.id == data['suite_id']).first()
    if not test_suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    
    if not current_user.is_superuser:
        if test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to specified test suite")
    
    # Create the test variable
    db_test_variable = TestVariable(
        test_suite_id=data['suite_id'],
        name=data['name'],
        value_type=data['variable_type'],
        default_value=data.get('default_value'),
        value=data.get('value'),
        description=data.get('description'),
        is_required=data.get('is_required', False),
        is_global=data.get('is_global', False),
        is_encrypted=data.get('is_encrypted', False),
        ecosystem_id=data.get('ecosystem_id'),
        validation_rules=data.get('validation_rules') or {},
    )
    
    db.add(db_test_variable)
    db.commit()
    db.refresh(db_test_variable)
    
    logger.info(f"Created test variable '{data['name']}' by user {current_user.id}")
    return serialize_test_variable(db_test_variable)

@router.put("/variables/{variable_id}")
async def update_test_variable(
    variable_id: int,
    data: dict,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Update an existing test variable."""
    db_test_variable = db.query(TestVariable).filter(TestVariable.id == variable_id).first()
    if not db_test_variable:
        raise HTTPException(status_code=404, detail="Test variable not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == db_test_variable.test_suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test variable")
    
    updateable_fields = {
        'name': 'name',
        'variable_type': 'value_type',
        'default_value': 'default_value',
        'value': 'value',
        'description': 'description',
        'is_required': 'is_required',
        'is_global': 'is_global',
        'is_encrypted': 'is_encrypted',
        'validation_rules': 'validation_rules',
        'suite_id': 'test_suite_id',
        'test_suite_id': 'test_suite_id',
        'ecosystem_id': 'ecosystem_id',
    }

    for incoming_field, model_field in updateable_fields.items():
        if incoming_field in data:
            value = data[incoming_field]
            if model_field == 'validation_rules' and value is None:
                value = {}
            if model_field == 'test_suite_id' and value is not None:
                target_suite = db.query(TestSuite).filter(TestSuite.id == value).first()
                if not target_suite:
                    raise HTTPException(status_code=404, detail="Target test suite not found")
                if not current_user.is_superuser and target_suite.ecosystem_id:
                    user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
                    if target_suite.ecosystem_id not in user_ecosystems:
                        raise HTTPException(status_code=403, detail="Access denied to specified test suite")
            setattr(db_test_variable, model_field, value)
    
    db_test_variable.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(db_test_variable)
    
    logger.info(f"Updated test variable '{db_test_variable.name}' by user {current_user.id}")
    return serialize_test_variable(db_test_variable)

@router.delete("/variables/{variable_id}")
async def delete_test_variable(
    variable_id: int,
    db: Session = Depends(get_db_session),
    current_user: User = Depends(current_active_user)
):
    """Delete a test variable."""
    db_test_variable = db.query(TestVariable).filter(TestVariable.id == variable_id).first()
    if not db_test_variable:
        raise HTTPException(status_code=404, detail="Test variable not found")
    
    # Check ecosystem access permissions
    if not current_user.is_superuser:
        test_suite = db.query(TestSuite).filter(TestSuite.id == db_test_variable.suite_id).first()
        if test_suite and test_suite.ecosystem_id:
            user_ecosystems = [m.ecosystem_id for m in current_user.memberships]
            if test_suite.ecosystem_id not in user_ecosystems:
                raise HTTPException(status_code=403, detail="Access denied to this test variable")
    
    db.delete(db_test_variable)
    db.commit()
    
    logger.info(f"Deleted test variable '{db_test_variable.name}' by user {current_user.id}")
    return {"message": "Test variable deleted successfully"}


# Test Discovery Endpoints
@router.get("/discovery/summary")
async def get_test_discovery_summary(
    current_user: User = Depends(current_active_user)
):
    """Get a summary of all discoverable tests."""
    try:
        summary = test_discovery.get_test_summary()
        return summary
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to get test summary")


@router.get("/discovery/category/{category}")
async def discover_tests_by_category(
    category: str,
    current_user: User = Depends(current_active_user)
):
    """Discover tests in a specific category."""
    try:
        tests = test_discovery.discover_tests(category=category)
        return {
            "category": category,
            "tests": [
                {
                    "file_path": t.file_path,
                    "test_name": t.test_name,
                    "subcategory": t.subcategory,
                    "test_count": t.test_count,
                    "estimated_duration": t.estimated_duration,
                    "tags": t.tags,
                    "dependencies": t.dependencies
                }
                for t in tests
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to discover tests")


@router.get("/discovery/category/{category}/{subcategory}")
async def discover_tests_by_subcategory(
    category: str,
    subcategory: str,
    current_user: User = Depends(current_active_user)
):
    """Discover tests in a specific subcategory."""
    try:
        tests = test_discovery.discover_tests(category=category, subcategory=subcategory)
        return {
            "category": category,
            "subcategory": subcategory,
            "tests": [
                {
                    "file_path": t.file_path,
                    "test_name": t.test_name,
                    "test_count": t.test_count,
                    "estimated_duration": t.estimated_duration,
                    "tags": t.tags,
                    "dependencies": t.dependencies
                }
                for t in tests
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to discover tests")


@router.get("/discovery/search")
async def search_tests(
    tag: Optional[str] = Query(None, description="Search by tag"),
    dependency: Optional[str] = Query(None, description="Search by dependency"),
    current_user: User = Depends(current_active_user)
):
    """Search tests by tag or dependency."""
    try:
        if tag:
            tests = test_discovery.find_tests_by_tag(tag)
        elif dependency:
            tests = test_discovery.find_tests_by_dependency(dependency)
        else:
            raise HTTPException(status_code=400, detail="Must specify either tag or dependency")
        
        return {
            "search_criteria": {"tag": tag, "dependency": dependency},
            "tests": [
                {
                    "file_path": t.file_path,
                    "test_name": t.test_name,
                    "category": t.category,
                    "subcategory": t.subcategory,
                    "test_count": t.test_count,
                    "estimated_duration": t.estimated_duration,
                    "tags": t.tags,
                    "dependencies": t.dependencies
                }
                for t in tests
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to search tests") 