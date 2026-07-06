"""
API endpoints for task scheduler management
"""

from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.models import User
from modules.api.access import require_ecosystem_admin_or_superuser
from modules.scheduler import get_unified_task_scheduler, TaskStatus, TaskPriority, TaskType, TaskCategory
from modules.database import get_db
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

router = APIRouter()
task_scheduler = get_unified_task_scheduler()

# Dependency for scheduler endpoints - allows both authenticated users and system access
async def scheduler_access():
    """Allow access to scheduler endpoints for authenticated users or system access"""
    # This dependency doesn't require authentication, allowing system tasks to be accessed
    # while still allowing authenticated users to access the endpoints
    return True

class TaskCreateRequest(BaseModel):
    task_type: str
    name: str
    schedule: str
    priority: str = "normal"
    category: str = "system"
    ecosystem_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    created_by_agent_id: Optional[int] = None
    target_agent_id: Optional[int] = None
    message_content: Optional[str] = None
    function_name: Optional[str] = None
    function_params: Optional[Dict[str, Any]] = None
    data: Dict[str, Any] = None

class AgentMessageRequest(BaseModel):
    from_agent_id: int
    to_agent_id: int
    message_content: str
    schedule: str
    ecosystem_id: int
    priority: str = "normal"

class AgentTaskRequest(BaseModel):
    agent_id: int
    function_name: str
    function_params: Dict[str, Any]
    schedule: str
    ecosystem_id: int
    priority: str = "normal"

class TaskResponse(BaseModel):
    task_id: str
    task_type: str
    name: str  # Human-readable display name (generated)
    description: Optional[str] = None  # Original description from database
    schedule: Optional[str] = None  # Allow None values from database
    priority: str
    category: str
    ecosystem_id: Optional[int] = None
    ecosystem_name: Optional[str] = None  # Human-readable ecosystem name
    created_by_user_id: Optional[int] = None
    created_by_agent_id: Optional[int] = None
    created_by_agent_name: Optional[str] = None  # Human-readable agent name
    target_agent_id: Optional[int] = None
    target_agent_name: Optional[str] = None  # Human-readable agent name
    message_content: Optional[str] = None
    function_name: Optional[str] = None
    function_params: Optional[Dict[str, Any]] = None
    input_data: Optional[Dict[str, Any]] = None
    scheduled_for: Optional[str] = None
    overdue_minutes: Optional[int] = None
    backlog_kind: Optional[str] = None
    diagnostic_excerpt: Optional[str] = None
    status: str
    is_paused: bool
    last_run: Optional[str] = None
    next_run: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: str
    updated_at: str
    # Execution tracking
    retry_count: Optional[int] = None
    max_retries: Optional[int] = None
    execution_history: Optional[List[Dict[str, Any]]] = None
    run_count: Optional[int] = None  # Computed from execution_history
    last_execution_time_ms: Optional[int] = None  # Duration of last execution
    # NEW: Task source and Celery integration
    source: str = "scheduler"  # "scheduler" or "celery"
    celery_task_id: Optional[str] = None  # Celery task UUID if source is "celery"
    celery_task_name: Optional[str] = None  # Full Celery task name (e.g., "modules.tasks.summary_tasks.summarize_document")
    celery_args: Optional[List[Any]] = None  # Celery task positional arguments
    celery_kwargs: Optional[Dict[str, Any]] = None  # Celery task keyword arguments


def _safe_task_payload(value: Any) -> Optional[Dict[str, Any]]:
    """Return dict payloads as-is so task diagnostics can inspect prompts safely."""
    return value if isinstance(value, dict) else None


def _task_scheduled_for_iso(task: Any) -> Optional[str]:
    scheduled_for = getattr(task, "scheduled_for", None)
    if scheduled_for is None:
        scheduled_for = getattr(task, "next_run", None)
    return scheduled_for.isoformat() if scheduled_for else None


def _task_overdue_minutes(task: Any) -> Optional[int]:
    scheduled_for = getattr(task, "scheduled_for", None) or getattr(task, "next_run", None)
    status = str(getattr(task, "status", "") or "").strip().lower()
    if not scheduled_for or status not in {"scheduled", "pending", "queued"}:
        return None
    now = datetime.now(timezone.utc)
    if scheduled_for.tzinfo is None:
        scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)
    if scheduled_for >= now:
        return None
    return max(0, int((now - scheduled_for).total_seconds() // 60))


def _task_diagnostic_excerpt(task: Any) -> Optional[str]:
    payload = _safe_task_payload(getattr(task, "input_data", None)) or {}
    candidates = [
        payload.get("message"),
        payload.get("prompt"),
        getattr(task, "description", None),
        getattr(task, "error", None),
    ]
    for candidate in candidates:
        text = str(candidate or "").strip()
        if text:
            return text[:500]
    return None


def _task_backlog_kind(task: Any) -> Optional[str]:
    status = str(getattr(task, "status", "") or "").strip().lower()
    if status not in {"scheduled", "pending", "queued"}:
        return None

    payload = _safe_task_payload(getattr(task, "input_data", None)) or {}
    identifier_haystack = " ".join(
        str(value or "")
        for value in [
            getattr(task, "task_id", None),
            getattr(task, "task_type", None),
            getattr(task, "task_category", None),
            getattr(task, "function_name", None),
            getattr(task, "description", None),
            payload.get("job_slug"),
            payload.get("schedule_key"),
        ]
    ).lower()
    payload_haystack = " ".join(
        str(value or "")
        for value in [
            payload.get("job_slug"),
            payload.get("schedule_key"),
            payload.get("message"),
            payload.get("prompt"),
        ]
    ).lower()

    if (
        "public_post_init" in identifier_haystack
        or "welcome_post" in identifier_haystack
        or "create initial public post" in identifier_haystack
    ):
        return "social_bootstrap"
    if any(marker in identifier_haystack for marker in ("content-freshness", "socialite", "ecosystem-social-publisher")):
        return "social_scheduled"
    if any(marker in payload_haystack for marker in ("create_post(", "create_post\n", '"create_post"', "'create_post'")):
        return "social_scheduled"
    if getattr(task, "function_name", None) == "execute_agent_task":
        return "agent_execution"
    if getattr(task, "function_name", None) == "run_job_schedules":
        return "schedule_runner"
    return None

class MetricResultResponse(BaseModel):
    metric_name: str
    data: Dict[str, Any]
    cached_at: str


class AgentOpsTriggerRequest(BaseModel):
    """Request to trigger an existing agent-operations scheduled task."""

    task_type: str = Field(..., description="Task type to trigger (agent_check_in or agent_autonomy_moment)")


def _normalize_agent_ops_task_type(task_type: str) -> str:
    t = (task_type or "").strip().lower()
    if t in ("agent_check_in", "checkin", "check-in", "self_reflection", "self-reflection", "reflection"):
        return "agent_check_in"
    if t in ("agent_autonomy_moment", "autonomy", "autonomy_moment", "moment_of_autonomy", "moment-of-autonomy"):
        return "agent_autonomy_moment"
    return t


def _enqueue_scheduler_task_immediately(db: Session, *, task_id: str, ecosystem_id: Optional[int]) -> Dict[str, Any]:
    """Internal helper to enqueue an existing scheduler Task via the same path as /tasks/{task_id}/trigger."""
    from modules.models import Task
    from modules.tasks.scheduled_tasks import execute_scheduled_task

    scheduler_task = db.query(Task).filter(Task.task_id == task_id).first()
    if not scheduler_task:
        raise HTTPException(status_code=404, detail="Task not found")

    celery_task = execute_scheduled_task.delay(task_id=task_id, ecosystem_id=ecosystem_id or scheduler_task.ecosystem_id)
    scheduler_task.celery_task_id = celery_task.id
    scheduler_task.status = "queued"
    db.commit()

    return {
        "task_id": task_id,
        "celery_task_id": celery_task.id,
        "status": "queued",
        "action_type": scheduler_task.action_type,
        "source": "scheduler",
    }


def _generate_task_display_name(
    task_id: str,
    task_type: str,
    task_category: str,
    description: Optional[str],
    function_name: Optional[str],
    target_agent_name: Optional[str],
    ecosystem_name: Optional[str]
) -> str:
    """
    Generate a human-readable display name for a task.
    
    Priority:
    1. Use description if meaningful (not empty, not generic)
    2. Infer from task_id prefix
    3. Build from task_type + category + target
    4. Fallback to task type
    """
    # 1. If description exists and is meaningful, use it
    if description and description.strip() and description.lower() not in [
        'execute scheduled task', 'scheduled task', 'task', '', 'none'
    ]:
        return description.strip()
    
    # 2. Infer from task_id prefix (common patterns)
    task_id_mappings = {
        'checkin_': 'Agent Check-In',
        'welcome_': 'Welcome Post',
        'analytics_': 'System Analytics',
        'rag_doc_': 'Document Processing (RAG)',
        'summarize_': 'Content Summarization',
        'summary_': 'Content Summarization',
        'workflow_': 'Workflow Execution',
        'analysis_': 'Conversation Analysis',
        'branding_': 'Ecosystem Branding',
        'dashboard_': 'Dashboard Update',
        'email_': 'Email Processing',
        'memory_': 'Memory Processing',
        'bootstrap_': 'System Bootstrap',
        'test_': 'Test Execution',
        'sync_': 'Data Synchronization',
        'cleanup_': 'Data Cleanup',
        'refresh_': 'Cache Refresh',
    }
    
    for prefix, friendly_name in task_id_mappings.items():
        if task_id.startswith(prefix):
            # Try to add more context
            if target_agent_name:
                return f"{friendly_name}: {target_agent_name}"
            return friendly_name
    
    # 3. Build from task_type + category
    type_mappings = {
        'system': 'System Task',
        'agent': 'Agent Task',
        'workflow': 'Workflow',
        'conversation_analysis': 'Conversation Analysis',
        'conversation_summarization': 'Conversation Summarization',
        'agent_check_in': 'Agent Check-In',
        'memory_consolidation': 'Memory Consolidation',
        'document_processing': 'Document Processing',
        'email_processing': 'Email Processing',
        'scheduled': 'Scheduled Task',
    }
    
    category_mappings = {
        'analytics': 'Analytics',
        'rag': 'RAG/Documents',
        'summarization': 'Summarization',
        'workflow': 'Workflow',
        'maintenance': 'Maintenance',
        'communication': 'Communication',
        'social': 'Social',
        'memory': 'Memory',
    }
    
    base_name = type_mappings.get(task_type, task_type.replace('_', ' ').title() if task_type else 'Task')
    
    # Add category context if different from type
    if task_category and task_category != task_type:
        category_name = category_mappings.get(task_category, task_category.replace('_', ' ').title())
        if category_name.lower() not in base_name.lower():
            base_name = f"{base_name} ({category_name})"
    
    # Add target agent if available
    if target_agent_name:
        base_name = f"{base_name}: {target_agent_name}"
    elif ecosystem_name and ecosystem_name.lower() not in base_name.lower():
        base_name = f"{base_name} [{ecosystem_name}]"
    
    return base_name

def _convert_celery_task_to_response(
    celery_task: Dict[str, Any],
    db: Session,
    ecosystem_names: Dict[int, str],
    agent_names: Dict[int, str]
) -> TaskResponse:
    """
    Convert a Celery task from Flower API to TaskResponse format.
    
    Args:
        celery_task: Celery task data from Flower API
        db: Database session for enrichment
        ecosystem_names: Pre-fetched ecosystem name mapping
        agent_names: Pre-fetched agent name mapping
    
    Returns:
        TaskResponse object
    """
    from modules.api.celery_monitoring import _enrich_task_data, _sanitize_task_data
    
    # Enrich task data
    enriched = _enrich_task_data(celery_task, db)
    
    # Extract task info (use `or ''` to handle None values)
    task_id = celery_task.get('uuid') or ''
    task_name = celery_task.get('name') or ''
    state = celery_task.get('state') or 'UNKNOWN'
    
    # Handle kwargs - might be dict, string (JSON), or None
    kwargs_raw = celery_task.get('kwargs', {})
    kwargs = {}
    if isinstance(kwargs_raw, dict):
        kwargs = kwargs_raw
    elif isinstance(kwargs_raw, str):
        try:
            import json
            kwargs = json.loads(kwargs_raw)
        except (json.JSONDecodeError, TypeError):
            kwargs = {}
    
    # Handle args - might be list, tuple, string (like '()' or '[]'), or None
    args_raw = celery_task.get('args', [])
    args = []
    if isinstance(args_raw, (list, tuple)):
        args = list(args_raw) if isinstance(args_raw, tuple) else args_raw
    elif isinstance(args_raw, str):
        # Handle string representations like '()', '[]', or JSON arrays
        args_raw_stripped = args_raw.strip()
        if args_raw_stripped in ['()', '[]', '']:
            args = []
        else:
            try:
                import json
                # Try parsing as JSON array first (safest)
                parsed = json.loads(args_raw_stripped)
                if isinstance(parsed, (list, tuple)):
                    args = list(parsed) if isinstance(parsed, tuple) else parsed
                else:
                    args = []
            except (json.JSONDecodeError, TypeError):
                # If JSON parsing fails, try ast.literal_eval (safe for Python literals)
                try:
                    import ast
                    parsed = ast.literal_eval(args_raw_stripped)
                    if isinstance(parsed, (list, tuple)):
                        args = list(parsed) if isinstance(parsed, tuple) else parsed
                    else:
                        args = []
                except (SyntaxError, ValueError, TypeError):
                    logger.warning(f"Could not parse Celery task args string '{args_raw_stripped}', defaulting to empty list")
                    args = []
    elif args_raw is None:
        args = []
    
    # Map Celery state to scheduler status
    state_map = {
        'PENDING': 'pending',
        'STARTED': 'running',
        'SUCCESS': 'completed',
        'FAILURE': 'failed',
        'REVOKED': 'cancelled',
        'RETRY': 'retrying'
    }
    status = state_map.get(state, state.lower())
    
    # Extract ecosystem_id (handle both dict and string kwargs, ensure it's a valid int)
    def safe_int(value):
        """Convert value to int, return None if not possible."""
        if value is None:
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except (ValueError, TypeError):
                return None
        return None
    
    raw_ecosystem_id = kwargs.get('ecosystem_id') if isinstance(kwargs, dict) else None
    ecosystem_id = safe_int(raw_ecosystem_id)
    
    # Generate human-readable task name
    name_parts = task_name.split('.')
    if len(name_parts) >= 3:
        # e.g., "modules.tasks.summary_tasks.summarize_document" -> "Summarize Document"
        task_type = name_parts[-1].replace('_', ' ').title()
        module = name_parts[-2].replace('_', ' ').title()
        name = f"{module}: {task_type}"
    else:
        name = task_name.replace('_', ' ').title()
    
    # Determine task type and category from task name
    task_type = "system"
    category = "workflow"
    if 'rag' in task_name.lower() or 'document' in task_name.lower():
        category = "rag"
    elif 'summary' in task_name.lower():
        category = "summary"
    elif 'memory' in task_name.lower():
        category = "memory"
    elif 'email' in task_name.lower():
        category = "communication"
    elif 'dashboard' in task_name.lower():
        category = "analytics"
    
    # Extract timestamps with safe handling
    received_timestamp = celery_task.get('received')
    try:
        if received_timestamp and isinstance(received_timestamp, (int, float)):
            created_at = datetime.fromtimestamp(received_timestamp, tz=timezone.utc).isoformat()
        else:
            created_at = datetime.now(timezone.utc).isoformat()
    except (TypeError, ValueError, OSError) as e:
        logger.warning(f"Invalid received timestamp for task {task_id}: {received_timestamp} - {e}")
        created_at = datetime.now(timezone.utc).isoformat()
    
    # Extract last_run from succeeded or failed timestamp
    succeeded_timestamp = celery_task.get('succeeded')
    failed_timestamp = celery_task.get('failed')
    last_run = None
    
    # Try succeeded first, then failed
    for timestamp in [succeeded_timestamp, failed_timestamp]:
        if timestamp is not None and isinstance(timestamp, (int, float)):
            try:
                last_run = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
                break  # Use first valid timestamp
            except (TypeError, ValueError, OSError) as e:
                logger.warning(f"Invalid timestamp for task {task_id}: {timestamp} - {e}")
                continue
    
    # Extract result
    result = {}
    if celery_task.get('result'):
        if isinstance(celery_task['result'], dict):
            result = celery_task['result']
        else:
            result = {'raw': str(celery_task['result'])}
    
    # Extract error
    error = None
    if celery_task.get('exception'):
        error = str(celery_task['exception'])
    elif celery_task.get('traceback'):
        # Extract first line of traceback as error summary
        tb_lines = celery_task['traceback'].split('\n')
        if tb_lines:
            error = tb_lines[0]
    
    return TaskResponse(
        task_id=task_id,
        task_type=task_type,
        name=name,
        schedule=None,  # Celery tasks don't have schedules (they're one-off)
        priority="normal",  # Default priority
        category=category,
        ecosystem_id=ecosystem_id,
        ecosystem_name=ecosystem_names.get(ecosystem_id) if ecosystem_id else None,
        created_by_user_id=None,
        created_by_agent_id=None,
        created_by_agent_name=None,
        target_agent_id=None,
        target_agent_name=None,
        message_content=None,
        function_name=task_name,
        function_params=kwargs,
        status=status,
        is_paused=False,  # Celery tasks can't be paused
        last_run=last_run,
        next_run=None,  # Celery tasks are one-off
        result=result,
        error=error,
        created_at=created_at,
        updated_at=last_run or created_at,
        source="celery",
        celery_task_id=task_id,
        celery_task_name=task_name,
        celery_args=args,
        celery_kwargs=kwargs
    )


@router.get("/tasks", response_model=List[TaskResponse])
async def get_scheduled_tasks(access: bool = Depends(scheduler_access)):
    """
    Get all tasks (scheduler + recent Celery tasks).
    
    Returns unified list of:
    - All scheduler tasks from Task table
    - Recent Celery tasks (last 50 completed/failed, all active)
    """
    try:
        logger.info("Getting unified tasks (scheduler + Celery)")
        
        # Get scheduler tasks
        scheduler_tasks = await task_scheduler.get_all_tasks()
        logger.info(f"Found {len(scheduler_tasks)} scheduler tasks")
        
        # Get recent Celery tasks (active + recent completed/failed)
        celery_tasks = []
        try:
            from modules.api.celery_monitoring import _call_flower_api, _filter_task_by_ecosystem, _get_user_ecosystem_ids
            from modules.api.auth import current_active_user
            from modules.database import SessionLocal
            
            # Get all Celery tasks from Flower
            flower_data = await _call_flower_api("/tasks")
            
            # Filter to active + recent completed/failed (last 50)
            active_and_recent = []
            completed_failed = []
            
            for task_id, task_data in flower_data.items():
                state = task_data.get('state', '')
                if state in ['PENDING', 'STARTED']:
                    active_and_recent.append((task_id, task_data))
                elif state in ['SUCCESS', 'FAILURE']:
                    completed_failed.append((task_id, task_data))
            
            # Sort completed/failed by completion time (most recent first)
            # Handle None values - use 0 as default for sorting
            completed_failed.sort(
                key=lambda x: x[1].get('succeeded') or x[1].get('failed') or 0,
                reverse=True
            )
            
            # Take last 50 completed/failed
            celery_tasks = active_and_recent + completed_failed[:50]
            logger.info(f"Found {len(celery_tasks)} Celery tasks (active + recent)")
            
        except Exception as e:
            logger.warning(f"Failed to fetch Celery tasks: {e} - continuing with scheduler tasks only")
            celery_tasks = []
        
        # Batch fetch ecosystem and agent names for efficiency
        from modules.database import SessionLocal
        from modules.models import Ecosystem, Agent
        
        db = SessionLocal()
        try:
            # Collect all ecosystem IDs
            ecosystem_ids = set()
            for task in scheduler_tasks:
                if task.ecosystem_id:
                    ecosystem_ids.add(task.ecosystem_id)
            for _, task_data in celery_tasks:
                # Handle kwargs - might be dict, string (JSON), or None
                kwargs_raw = task_data.get('kwargs', {})
                kwargs = {}
                if isinstance(kwargs_raw, dict):
                    kwargs = kwargs_raw
                elif isinstance(kwargs_raw, str):
                    try:
                        import json
                        kwargs = json.loads(kwargs_raw)
                    except (json.JSONDecodeError, TypeError):
                        kwargs = {}
                
                if kwargs and isinstance(kwargs, dict) and kwargs.get('ecosystem_id'):
                    ecosystem_ids.add(kwargs['ecosystem_id'])
            
            # Collect all agent IDs
            agent_ids = set()
            for task in scheduler_tasks:
                if task.created_by_agent_id:
                    agent_ids.add(task.created_by_agent_id)
                if task.target_agent_id:
                    agent_ids.add(task.target_agent_id)
            
            # Batch fetch
            ecosystem_names = {}
            agent_names = {}
            
            if ecosystem_ids:
                ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()
                ecosystem_names = {e.id: e.name for e in ecosystems}
            
            if agent_ids:
                agents = db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
                agent_names = {a.id: a.name for a in agents}
            
            # Convert scheduler tasks
            scheduler_responses = []
            for task in scheduler_tasks:
                target_agent_name = agent_names.get(task.target_agent_id) if task.target_agent_id else None
                ecosystem_name = ecosystem_names.get(task.ecosystem_id) if task.ecosystem_id else None
                
                task_display_name = _generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=target_agent_name,
                    ecosystem_name=ecosystem_name
                )
                
                scheduler_responses.append(TaskResponse(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    name=task_display_name,
                    description=task.description,
                    schedule=task.schedule or "",
                    priority=task.priority,
                    category=task.task_category,
                    ecosystem_id=task.ecosystem_id,
                    ecosystem_name=ecosystem_name,
                    created_by_user_id=task.created_by_user_id,
                    created_by_agent_id=task.created_by_agent_id,
                    created_by_agent_name=agent_names.get(task.created_by_agent_id) if task.created_by_agent_id else None,
                    target_agent_id=task.target_agent_id,
                    target_agent_name=target_agent_name,
                    message_content=None,
                    function_name=task.function_name,
                    function_params=task.function_params,
                    input_data=_safe_task_payload(getattr(task, "input_data", None)),
                    scheduled_for=_task_scheduled_for_iso(task),
                    overdue_minutes=_task_overdue_minutes(task),
                    backlog_kind=_task_backlog_kind(task),
                    diagnostic_excerpt=_task_diagnostic_excerpt(task),
                    status=task.status,
                    is_paused=task.status == "paused",
                    last_run=task.last_run.isoformat() if task.last_run else None,
                    next_run=task.next_run.isoformat() if task.next_run else None,
                    result=task.result if isinstance(task.result, dict) else {},
                    error=task.error,
                    created_at=task.created_at.isoformat(),
                    updated_at=task.updated_at.isoformat(),
                    source="scheduler",
                    celery_task_id=task.celery_task_id
                ))
            
            # Convert Celery tasks
            celery_responses = [
                _convert_celery_task_to_response(
                    task_data,
                    db,
                    ecosystem_names,
                    agent_names
                )
                for _, task_data in celery_tasks
            ]
            
            # Combine and sort by created_at (most recent first)
            all_tasks = scheduler_responses + celery_responses
            all_tasks.sort(
                key=lambda t: t.created_at,
                reverse=True
            )
            
            logger.info(f"Returning {len(all_tasks)} total tasks ({len(scheduler_responses)} scheduler, {len(celery_responses)} Celery)")
            return all_tasks
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Error getting unified tasks: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get tasks")

@router.get("/tasks/system", response_model=List[TaskResponse])
async def get_system_tasks(user: User = Depends(current_active_user)):
    """Get all system tasks"""
    try:
        tasks = await task_scheduler.get_system_tasks()
        return [
            TaskResponse(
                task_id=task.task_id,
                task_type=task.task_type,
                name=_generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=None,
                    ecosystem_name=None
                ),
                schedule=task.schedule or "",
                priority=task.priority,
                category=task.task_category,
                ecosystem_id=task.ecosystem_id,
                created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=None,
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,
                is_paused=task.status == "paused",
                last_run=task.last_run.isoformat() if task.last_run else None,
                next_run=task.next_run.isoformat() if task.next_run else None,
                result=task.result if isinstance(task.result, dict) else {},
                error=task.error,
                created_at=task.created_at.isoformat(),
                updated_at=task.updated_at.isoformat()
            )
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting system tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to get system tasks")

@router.get("/tasks/agent", response_model=List[TaskResponse])
async def get_agent_tasks(user: User = Depends(current_active_user)):
    """Get all agent-created tasks"""
    try:
        tasks = await task_scheduler.get_agent_tasks()
        return [
            TaskResponse(
                task_id=task.task_id,
                task_type=task.task_type,
                name=_generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=None,
                    ecosystem_name=None
                ),
                schedule=task.schedule or "",
                priority=task.priority,
                category=task.task_category,
                ecosystem_id=task.ecosystem_id,
                created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=None,  # Not available in Task model
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,  # Already a string from database
                is_paused=task.status == "paused",  # Calculate from status field
                last_run=task.last_run.isoformat() if task.last_run else None,
                next_run=task.next_run.isoformat() if task.next_run else None,
                result=task.result if isinstance(task.result, dict) else {},  # Ensure result is a dict
                error=task.error,
                created_at=task.created_at.isoformat(),
                updated_at=task.updated_at.isoformat()
            )
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting agent tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to get agent tasks")

@router.get("/tasks/ecosystem/{ecosystem_id}", response_model=List[TaskResponse])
async def get_ecosystem_tasks(ecosystem_id: int, user: User = Depends(current_active_user)):
    """Get tasks for a specific ecosystem"""
    try:
        tasks = await task_scheduler.get_tasks_by_ecosystem(ecosystem_id)
        return [
            TaskResponse(
                task_id=task.task_id,
                task_type=task.task_type,
                name=_generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=None,
                    ecosystem_name=None
                ),
                schedule=task.schedule or "",
                priority=task.priority,
                category=task.task_category,
                ecosystem_id=task.ecosystem_id,
                created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=None,  # Not available in Task model
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,  # Already a string from database
                is_paused=task.status == "paused",  # Calculate from status field
                last_run=task.last_run.isoformat() if task.last_run else None,
                next_run=task.next_run.isoformat() if task.next_run else None,
                result=task.result if isinstance(task.result, dict) else {},  # Ensure result is a dict
                error=task.error,
                created_at=task.created_at.isoformat(),
                updated_at=task.updated_at.isoformat()
            )
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting ecosystem tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to get ecosystem tasks")

@router.get("/tasks/running", response_model=List[TaskResponse])
async def get_running_tasks(user: User = Depends(current_active_user)):
    """Get currently running tasks"""
    try:
        tasks = await task_scheduler.get_running_tasks()
        return [
            TaskResponse(
                task_id=task.task_id,
                task_type=task.task_type,
                name=_generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=None,
                    ecosystem_name=None
                ),
                schedule=task.schedule or "",
                priority=task.priority,
                category=task.task_category,
                ecosystem_id=task.ecosystem_id,
                created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=None,  # Not available in Task model
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,  # Already a string from database
                is_paused=task.status == "paused",  # Calculate from status field
                last_run=task.last_run.isoformat() if task.last_run else None,
                next_run=task.next_run.isoformat() if task.next_run else None,
                result=task.result if isinstance(task.result, dict) else {},  # Ensure result is a dict
                error=task.error,
                created_at=task.created_at.isoformat(),
                updated_at=task.updated_at.isoformat()
            )
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting running tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to get running tasks")

@router.get("/tasks/queue", response_model=List[TaskResponse])
async def get_task_queue(user: User = Depends(current_active_user)):
    """Get tasks in the queue"""
    try:
        tasks = await task_scheduler.get_task_queue()
        return [
            TaskResponse(
                task_id=task.task_id,
                task_type=task.task_type,
                name=_generate_task_display_name(
                    task_id=task.task_id,
                    task_type=task.task_type,
                    task_category=task.task_category,
                    description=task.description,
                    function_name=task.function_name,
                    target_agent_name=None,
                    ecosystem_name=None
                ),
                schedule=task.schedule or "",
                priority=task.priority,
                category=task.task_category,
                ecosystem_id=task.ecosystem_id,
                created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=None,  # Not available in Task model
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,  # Already a string from database
                is_paused=task.status == "paused",  # Calculate from status field
                last_run=task.last_run.isoformat() if task.last_run else None,
                next_run=task.next_run.isoformat() if task.next_run else None,
                result=task.result if isinstance(task.result, dict) else {},  # Ensure result is a dict
                error=task.error,
                created_at=task.created_at.isoformat(),
                updated_at=task.updated_at.isoformat()
            )
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting task queue: {e}")
        raise HTTPException(status_code=500, detail="Failed to get task queue")

@router.get("/tasks/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str, user: User = Depends(current_active_user)):
    """
    Get a specific scheduled task.
    
    Supports prefix matching: if task_id ends with underscore, searches for most recent task with that prefix.
    Example: "rag_doc_2_" will find "rag_doc_2_d8222497"
    """
    try:
        # Check if this is a prefix query (ends with underscore)
        if task_id.endswith('_'):
            # Get all tasks and filter by prefix
            queued_tasks = await task_scheduler.get_task_queue()
            running_tasks = await task_scheduler.get_running_tasks()
            all_tasks = queued_tasks + running_tasks
            # Also get recently completed tasks from ecosystem tasks
            # Find tasks matching the prefix
            matching_tasks = [t for t in all_tasks if t.task_id.startswith(task_id)]
            
            if not matching_tasks:
                # Try looking in database for completed/failed tasks
                from modules.database import SessionLocal
                from modules.models import Task as DBTask
                db = SessionLocal()
                try:
                    # Search for tasks with matching prefix (most recent first)
                    db_tasks = db.query(DBTask).filter(
                        DBTask.task_id.like(f"{task_id}%")
                    ).order_by(DBTask.created_at.desc()).limit(1).all()
                    
                    if db_tasks:
                        db_task = db_tasks[0]
                        # Convert DBTask to Task model
                        from modules.scheduler import Task as SchedulerTask, TaskStatus, TaskPriority
                        task = SchedulerTask(
                            task_id=db_task.task_id,
                            task_type=db_task.task_type,
                            description=db_task.description,
                            status=db_task.status,
                            priority=db_task.priority,
                            task_category=db_task.task_category,
                            ecosystem_id=db_task.ecosystem_id,
                            created_by_user_id=db_task.created_by_user_id,
                            created_by_agent_id=db_task.created_by_agent_id,
                            target_agent_id=db_task.target_agent_id,
                            function_name=db_task.function_name,
                            function_params=db_task.function_params,
                            result=db_task.result,
                            error=db_task.error,
                            last_run=db_task.last_run,
                            next_run=db_task.next_run,
                            created_at=db_task.created_at,
                            updated_at=db_task.updated_at
                        )
                    else:
                        task = None
                finally:
                    db.close()
                    
                if not task:
                    raise HTTPException(status_code=404, detail=f"No task found matching prefix: {task_id}")
            else:
                # Return the most recent matching task
                task = max(matching_tasks, key=lambda t: t.created_at if hasattr(t, 'created_at') else t.task_id)
        else:
            # Exact task ID lookup - first try database
            task = await task_scheduler.get_task(task_id)
            
            # If not found in database, try Celery/Flower
            if not task:
                try:
                    from modules.api.celery_monitoring import _call_flower_api
                    flower_data = await _call_flower_api("/tasks")
                    
                    # Look for matching task in Celery
                    celery_task_data = flower_data.get(task_id)
                    if celery_task_data:
                        # Found in Celery - convert to TaskResponse directly
                        from modules.database import SessionLocal
                        from modules.models import Ecosystem, Agent
                        
                        db = SessionLocal()
                        try:
                            # Get ecosystem and agent names for the Celery task
                            ecosystem_names = {}
                            agent_names = {}
                            
                            kwargs_raw = celery_task_data.get('kwargs', {})
                            kwargs = {}
                            if isinstance(kwargs_raw, dict):
                                kwargs = kwargs_raw
                            elif isinstance(kwargs_raw, str):
                                try:
                                    import json
                                    kwargs = json.loads(kwargs_raw)
                                except (json.JSONDecodeError, TypeError):
                                    kwargs = {}
                            
                            eco_id = kwargs.get('ecosystem_id')
                            if eco_id:
                                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
                                if ecosystem:
                                    ecosystem_names[eco_id] = ecosystem.name
                            
                            # Return the converted Celery task
                            return _convert_celery_task_to_response(
                                celery_task_data, db, ecosystem_names, agent_names
                            )
                        finally:
                            db.close()
                except Exception as e:
                    logger.warning(f"Failed to check Celery for task {task_id}: {e}")
        
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Fetch ecosystem name and agent names from database
        from modules.database import SessionLocal
        from modules.models import Ecosystem, Agent
        
        ecosystem_name = None
        created_by_agent_name = None
        target_agent_name = None
        
        db = SessionLocal()
        try:
            # Get ecosystem name
            if task.ecosystem_id:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == task.ecosystem_id).first()
                if ecosystem:
                    ecosystem_name = ecosystem.name
            
            # Get created_by agent name
            if task.created_by_agent_id:
                created_agent = db.query(Agent).filter(Agent.id == task.created_by_agent_id).first()
                if created_agent:
                    created_by_agent_name = created_agent.name
            
            # Get target agent name
            if task.target_agent_id:
                target_agent = db.query(Agent).filter(Agent.id == task.target_agent_id).first()
                if target_agent:
                    target_agent_name = target_agent.name
        finally:
            db.close()
        
        # Calculate run_count and last execution time from execution_history
        execution_history = task.execution_history if hasattr(task, 'execution_history') and task.execution_history else []
        run_count = len(execution_history) if execution_history else 0
        last_execution_time_ms = None
        if execution_history and len(execution_history) > 0:
            last_execution = execution_history[-1]
            if isinstance(last_execution, dict) and 'duration_ms' in last_execution:
                last_execution_time_ms = last_execution['duration_ms']
        
        # Generate meaningful task name
        task_display_name = _generate_task_display_name(
            task_id=task.task_id,
            task_type=task.task_type,
            task_category=task.task_category,
            description=task.description,
            function_name=task.function_name,
            target_agent_name=target_agent_name,
            ecosystem_name=ecosystem_name
        )
        
        return TaskResponse(
            task_id=task.task_id,
            task_type=task.task_type,
            name=task_display_name,  # Human-readable name
            description=task.description,
            schedule=task.schedule or "",
            priority=task.priority,
            category=task.task_category,
            ecosystem_id=task.ecosystem_id,
            ecosystem_name=ecosystem_name,  # Human-readable name
            created_by_user_id=task.created_by_user_id,
            created_by_agent_id=task.created_by_agent_id,
            created_by_agent_name=created_by_agent_name,  # Human-readable name
            target_agent_id=task.target_agent_id,
            target_agent_name=target_agent_name,  # Human-readable name
            message_content=None,  # Not available in unified model
            function_name=task.function_name,
            function_params=task.function_params,
            input_data=_safe_task_payload(getattr(task, "input_data", None)),
            scheduled_for=_task_scheduled_for_iso(task),
            overdue_minutes=_task_overdue_minutes(task),
            backlog_kind=_task_backlog_kind(task),
            diagnostic_excerpt=_task_diagnostic_excerpt(task),
            status=task.status,
            is_paused=task.status == "paused",
            last_run=task.last_run.isoformat() if task.last_run else None,
            next_run=task.next_run.isoformat() if task.next_run else None,
            result=task.result if isinstance(task.result, dict) else {},  # Ensure result is a dict
            error=task.error,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat(),
            # Execution tracking
            retry_count=task.retry_count if hasattr(task, 'retry_count') else 0,
            max_retries=task.max_retries if hasattr(task, 'max_retries') else 3,
            execution_history=execution_history,
            run_count=run_count,
            last_execution_time_ms=last_execution_time_ms
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get task")

@router.post("/tasks", response_model=TaskResponse)
async def create_task(
    request: TaskCreateRequest,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Create a new scheduled task"""
    try:
        # Validate task type
        try:
            task_type = TaskType(request.task_type)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid task type: {request.task_type}")
        
        # Validate priority
        try:
            priority = TaskPriority(request.priority)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid priority: {request.priority}")
        
        # Validate category
        try:
            category = TaskCategory(request.category)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid category: {request.category}")
        
        # Create task using centralized TaskService
        from datetime import datetime, timezone
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_type=request.task_type,
            dedupe_strategy=DedupeStrategy.NONE,  # Custom tasks are explicitly created
            ecosystem_id=request.ecosystem_id,
            created_by=user.username,
            provider="system",
            action_type=request.function_name or "custom_task",
            description=request.name,
            scheduled_for=datetime.now(timezone.utc),
            schedule=request.schedule,
            priority=request.priority,
            task_category=request.category,
            created_by_user_id=request.created_by_user_id,
            created_by_agent_id=request.created_by_agent_id,
            target_agent_id=request.target_agent_id,
            function_name=request.function_name,
            function_params=request.function_params,
            input_data=request.data or {},
        )

        if not result.created or not result.task:
            raise HTTPException(status_code=500, detail=f"Failed to create task: {result.skip_reason}")

        task = result.task
        task_scheduler.add_task(task)
        
        return TaskResponse(
            task_id=task.task_id,
            task_type=task.task_type,  # Already a string from database
            name=task.description,
            schedule=task.schedule or "",  # Handle None values gracefully
            priority=task.priority,  # Already a string from database
            category=task.task_category,  # Already a string from database
            ecosystem_id=task.ecosystem_id,
            created_by_user_id=task.created_by_user_id,
            created_by_agent_id=task.created_by_agent_id,
            target_agent_id=task.target_agent_id,
            message_content=task.message_content,
            function_name=task.function_name,
            function_params=task.function_params,
            status=task.status,  # Already a string from database
            is_paused=task.status == "paused",  # Calculate from status field
            last_run=task.last_run.isoformat() if task.last_run else None,
            next_run=task.next_run.isoformat() if task.next_run else None,
            result=task.result,
            error=task.error,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat()
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating task: {e}")
        raise HTTPException(status_code=500, detail="Failed to create task")

@router.post("/tasks/agent-message", response_model=TaskResponse)
async def create_agent_message(request: AgentMessageRequest, user: User = Depends(current_active_user)):
    """Create an agent-to-agent message task"""
    try:
        # Validate priority
        try:
            priority = TaskPriority(request.priority)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid priority: {request.priority}")
        
        task_id = task_scheduler.create_agent_to_agent_message(
            from_agent_id=request.from_agent_id,
            to_agent_id=request.to_agent_id,
            message_content=request.message_content,
            schedule=request.schedule,
            ecosystem_id=request.ecosystem_id,
            priority=priority.value
        )
        
        task = await task_scheduler.get_task(task_id)
        if not task:
            raise HTTPException(status_code=500, detail="Created task could not be reloaded")
        
        return TaskResponse(
            task_id=task.task_id,
            task_type=task.task_type,  # Already a string from database
            name=task.description,
            schedule=task.schedule or "",  # Handle None values gracefully
            priority=task.priority,  # Already a string from database
            category=task.task_category,  # Already a string from database
            ecosystem_id=task.ecosystem_id,
            created_by_user_id=task.created_by_user_id,
                created_by_agent_id=task.created_by_agent_id,
                target_agent_id=task.target_agent_id,
                message_content=task.message_content,
                function_name=task.function_name,
                function_params=task.function_params,
                status=task.status,  # Already a string from database
                is_paused=task.status == "paused",  # Calculate from status field
            last_run=task.last_run.isoformat() if task.last_run else None,
            next_run=task.next_run.isoformat() if task.next_run else None,
            result=task.result,
            error=task.error,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat()
        )
    except Exception as e:
        logger.error(f"Error creating agent message: {e}")
        raise HTTPException(status_code=500, detail="Failed to create agent message")

@router.post("/tasks/agent-task", response_model=TaskResponse)
async def create_agent_task(request: AgentTaskRequest, user: User = Depends(current_active_user)):
    """Create an agent task"""
    try:
        # Validate priority
        try:
            priority = TaskPriority(request.priority)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid priority: {request.priority}")
        
        task_id = task_scheduler.create_agent_task(
            agent_id=request.agent_id,
            function_name=request.function_name,
            function_params=request.function_params,
            schedule=request.schedule,
            ecosystem_id=request.ecosystem_id,
            priority=priority.value
        )
        
        task = await task_scheduler.get_task(task_id)
        if not task:
            raise HTTPException(status_code=500, detail="Created task could not be reloaded")
        
        return TaskResponse(
            task_id=task.task_id,
            task_type=task.task_type,  # Already a string from database
            name=task.description,
            schedule=task.schedule or "",  # Handle None values gracefully
            priority=task.priority,  # Already a string from database
            category=task.task_category,  # Already a string from database
            ecosystem_id=task.ecosystem_id,
            created_by_user_id=task.created_by_user_id,
            created_by_agent_id=task.created_by_agent_id,
            target_agent_id=task.target_agent_id,
            message_content=task.message_content,
            function_name=task.function_name,
            function_params=task.function_params,
            status=task.status,  # Already a string from database
            is_paused=task.status == "paused",  # Calculate from status field
            last_run=task.last_run.isoformat() if task.last_run else None,
            next_run=task.next_run.isoformat() if task.next_run else None,
            result=task.result,
            error=task.error,
            created_at=task.created_at.isoformat(),
            updated_at=task.updated_at.isoformat()
        )
    except Exception as e:
        logger.error(f"Error creating agent task: {e}")
        raise HTTPException(status_code=500, detail="Failed to create agent task")

@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, access: bool = Depends(scheduler_access)):
    """Delete a scheduled task"""
    try:
        logger.info(f"Deleting task: {task_id}")
        task_scheduler.remove_task(task_id)
        return {"message": f"Task {task_id} deleted successfully"}
    except Exception as e:
        logger.error(f"Error deleting task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete task")

@router.post("/tasks/{task_id}/pause")
async def pause_task(task_id: str, access: bool = Depends(scheduler_access)):
    """Pause a scheduled task"""
    try:
        logger.info(f"Pausing task: {task_id}")
        task_scheduler.pause_task(task_id)
        return {"message": f"Task {task_id} paused successfully"}
    except Exception as e:
        logger.error(f"Error pausing task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to pause task")

@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: str, access: bool = Depends(scheduler_access)):
    """Resume a paused task"""
    try:
        logger.info(f"Resuming task: {task_id}")
        task_scheduler.resume_task(task_id)
        return {"message": f"Task {task_id} resumed successfully"}
    except Exception as e:
        logger.error(f"Error resuming task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to resume task")

@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str, access: bool = Depends(scheduler_access)):
    """Retry a failed task"""
    try:
        logger.info(f"Retrying task: {task_id}")
        task_scheduler.retry_task(task_id)
        return {"message": f"Task {task_id} retry initiated successfully"}
    except Exception as e:
        logger.error(f"Error retrying task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to retry task")

@router.post("/tasks/system/pause")
async def pause_system_tasks(user: User = Depends(current_active_user)):
    """Pause all system tasks"""
    try:
        await task_scheduler.pause_system_tasks()
        return {"message": "All system tasks paused successfully"}
    except Exception as e:
        logger.error(f"Error pausing system tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to pause system tasks")

@router.post("/tasks/system/resume")
async def resume_system_tasks(user: User = Depends(current_active_user)):
    """Resume all system tasks"""
    try:
        await task_scheduler.resume_system_tasks()
        return {"message": "All system tasks resumed successfully"}
    except Exception as e:
        logger.error(f"Error resuming system tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to resume system tasks")

@router.get("/metrics/{metric_name}", response_model=MetricResultResponse)
async def get_metric_result(metric_name: str, user: User = Depends(current_active_user)):
    """Get cached metric result"""
    try:
        result = task_scheduler.get_metric_result(metric_name)
        if not result:
            raise HTTPException(status_code=404, detail="Metric result not found")
        
        return MetricResultResponse(
            metric_name=metric_name,
            data=result["data"],
            cached_at=result["cached_at"]
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting metric result for {metric_name}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get metric result")

@router.get("/metrics")
async def get_available_metrics(user: User = Depends(current_active_user)):
    """Get list of available metrics"""
    try:
        available_metrics = ["platform_metrics", "system_health", "platform_cost"]
        results = {}
        
        for metric in available_metrics:
            result = task_scheduler.get_metric_result(metric)
            if result:
                results[metric] = {
                    "cached_at": result["cached_at"],
                    "has_data": True
                }
            else:
                results[metric] = {
                    "cached_at": None,
                    "has_data": False
                }
        
        return {"metrics": results}
    except Exception as e:
        logger.error(f"Error getting available metrics: {e}")
        raise HTTPException(status_code=500, detail="Failed to get available metrics")

@router.post("/tasks/{task_id}/trigger")
async def trigger_task(
    task_id: str, 
    access: bool = Depends(scheduler_access),
    db: Session = Depends(get_db)
):
    """
    Trigger a task to run immediately.
    
    Supports both:
    - Scheduler tasks: Re-queues via execute_scheduled_task
    - Celery tasks: Re-executes with same args/kwargs from Flower API
    """
    try:
        logger.info(f"Triggering task: {task_id}")
        
        # First, try to find as scheduler task
        from modules.models import Task
        scheduler_task = db.query(Task).filter(Task.task_id == task_id).first()
        
        if scheduler_task:
            # Scheduler task - route to Celery via universal executor
            logger.info(f"Routing scheduler task {task_id} (action_type={scheduler_task.action_type}) to Celery worker")
            
            from modules.tasks.scheduled_tasks import execute_scheduled_task
            
            # Queue task in Celery using universal executor
            celery_task = execute_scheduled_task.delay(
                task_id=task_id,
                ecosystem_id=scheduler_task.ecosystem_id
            )
            
            # Update task with Celery task ID and status
            scheduler_task.celery_task_id = celery_task.id
            scheduler_task.status = "queued"
            db.commit()
            
            logger.info(f"Scheduler task {task_id} queued in Celery (celery_task_id={celery_task.id})")
            
            return {
                "message": f"Task {task_id} queued in Celery",
                "celery_task_id": celery_task.id,
                "status": "queued",
                "action_type": scheduler_task.action_type,
                "source": "scheduler"
            }
        
        # Not a scheduler task - try to find as Celery task and re-execute
        try:
            from modules.api.celery_monitoring import _call_flower_api
            
            # Get Celery task details from Flower
            celery_task_data = await _call_flower_api(f"/task/info/{task_id}")
            
            task_name = celery_task_data.get('name')
            task_args = celery_task_data.get('args', [])
            task_kwargs = celery_task_data.get('kwargs', {})
            
            if not task_name:
                raise HTTPException(
                    status_code=404,
                    detail=f"Celery task {task_id} not found or has no name"
                )
            
            logger.info(f"Re-executing Celery task {task_name} with args={task_args}, kwargs={task_kwargs}")
            
            # Import the task function dynamically
            # Task names are like "modules.tasks.summary_tasks.summarize_document"
            module_path, func_name = task_name.rsplit('.', 1)
            module = __import__(module_path, fromlist=[func_name])
            task_func = getattr(module, func_name)
            
            # Re-queue the task with same arguments
            new_celery_task = task_func.apply_async(
                args=task_args,
                kwargs=task_kwargs
            )
            
            logger.info(f"Celery task {task_id} re-queued as {new_celery_task.id}")
            
            return {
                "message": f"Celery task re-queued successfully",
                "original_task_id": task_id,
                "new_celery_task_id": new_celery_task.id,
                "task_name": task_name,
                "source": "celery"
            }
            
        except HTTPException:
            raise
        except Exception as celery_error:
            logger.warning(f"Failed to re-execute as Celery task: {celery_error}")
            # If it's not a scheduler task and not a valid Celery task, return 404
            raise HTTPException(
                status_code=404,
                detail=f"Task {task_id} not found (checked scheduler and Celery)"
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error triggering task {task_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to trigger task")

# NOTE: /reload-tasks endpoint removed - not needed with Celery
# Celery Beat automatically handles periodic tasks from celery_app.py configuration
# Manual task triggering is done via /tasks/{task_id}/trigger endpoint


@router.post("/agent-ops/agents/{agent_id}/trigger")
async def trigger_agent_ops_for_agent(
    agent_id: int,
    payload: AgentOpsTriggerRequest,
    request: Request,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Trigger an agent's scheduled self-reflection/check-in or autonomy moment immediately."""
    from modules.models import Agent, Task
    from modules.api.agents import get_current_ecosystem_id

    ecosystem_id = int(await get_current_ecosystem_id(request))
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    agent = db.query(Agent).filter(Agent.id == int(agent_id), Agent.ecosystem_id == ecosystem_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")

    task_type = _normalize_agent_ops_task_type(payload.task_type)
    if task_type not in ("agent_check_in", "agent_autonomy_moment"):
        raise HTTPException(status_code=400, detail="Invalid task_type (expected agent_check_in or agent_autonomy_moment)")

    # Ensure the task exists and is up to date by using the existing sync managers.
    try:
        if task_type == "agent_check_in":
            from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_agent
            sync_checkin_tasks_for_agent(int(agent_id), db)
        else:
            from modules.scheduler.agent_autonomy_manager import sync_autonomy_tasks_for_agent
            sync_autonomy_tasks_for_agent(int(agent_id), db)
    except Exception:
        # Best-effort; triggering should still work if task already exists.
        pass

    task = (
        db.query(Task)
        .filter(Task.ecosystem_id == ecosystem_id, Task.target_agent_id == int(agent_id), Task.task_type == task_type)
        .order_by(Task.updated_at.desc(), Task.created_at.desc())
        .first()
    )
    if not task:
        raise HTTPException(status_code=404, detail="Scheduled task not found for this agent")
    if task.status == "paused":
        raise HTTPException(status_code=409, detail="Task is paused and cannot be triggered")

    return _enqueue_scheduler_task_immediately(db, task_id=str(task.task_id), ecosystem_id=task.ecosystem_id)


@router.post("/agent-ops/ecosystems/{ecosystem_id}/trigger")
async def trigger_agent_ops_for_ecosystem(
    ecosystem_id: int,
    payload: AgentOpsTriggerRequest,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Trigger all scheduled check-ins or autonomy moments for a specific ecosystem immediately."""
    from modules.models import Task

    require_ecosystem_admin_or_superuser(db, user, int(ecosystem_id))

    task_type = _normalize_agent_ops_task_type(payload.task_type)
    if task_type not in ("agent_check_in", "agent_autonomy_moment"):
        raise HTTPException(status_code=400, detail="Invalid task_type (expected agent_check_in or agent_autonomy_moment)")

    # Sync tasks first using existing managers so the set is correct.
    try:
        if task_type == "agent_check_in":
            from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_ecosystem
            sync_checkin_tasks_for_ecosystem(int(ecosystem_id), db)
        else:
            from modules.scheduler.agent_autonomy_manager import sync_autonomy_tasks_for_ecosystem
            sync_autonomy_tasks_for_ecosystem(int(ecosystem_id), db)
    except Exception:
        pass

    tasks = (
        db.query(Task)
        .filter(Task.ecosystem_id == int(ecosystem_id), Task.task_type == task_type)
        .order_by(Task.created_at.desc())
        .all()
    )

    triggered = 0
    skipped_paused = 0
    errors: List[str] = []
    for t in tasks:
        if t.status == "paused":
            skipped_paused += 1
            continue
        try:
            _enqueue_scheduler_task_immediately(db, task_id=str(t.task_id), ecosystem_id=t.ecosystem_id)
            triggered += 1
        except Exception as e:
            errors.append(f"{t.task_id}: {e}")

    return {
        "ecosystem_id": int(ecosystem_id),
        "task_type": task_type,
        "triggered": triggered,
        "skipped_paused": skipped_paused,
        "errors": errors,
    }


@router.post("/agent-ops/system/trigger")
async def trigger_agent_ops_systemwide(
    payload: AgentOpsTriggerRequest,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """Trigger all scheduled check-ins or autonomy moments across all ecosystems (superuser only)."""
    from modules.models import Ecosystem

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser required")

    task_type = _normalize_agent_ops_task_type(payload.task_type)
    if task_type not in ("agent_check_in", "agent_autonomy_moment"):
        raise HTTPException(status_code=400, detail="Invalid task_type (expected agent_check_in or agent_autonomy_moment)")

    ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
    totals = {"ecosystems": 0, "triggered": 0, "skipped_paused": 0, "errors": []}

    for eco in ecosystems:
        totals["ecosystems"] += 1
        r = await trigger_agent_ops_for_ecosystem(int(eco.id), payload, user=user, db=db)
        totals["triggered"] += int(r.get("triggered", 0))
        totals["skipped_paused"] += int(r.get("skipped_paused", 0))
        if r.get("errors"):
            totals["errors"].extend([f"eco:{eco.id} {e}" for e in r["errors"]])

    return {"task_type": task_type, **totals}


# Agent Check-In Configuration Endpoints

class AgentCheckinConfig(BaseModel):
    enabled: bool
    interval_hours: int = Field(ge=1, le=168, description="Hours between check-ins (1-168, i.e., 1 hour to 1 week)")
    schedule_hour: int = Field(ge=0, le=23, description="Hour of day to run (0-23, only used for daily intervals)")
    include_tool_list: bool = True

class CheckinSyncResponse(BaseModel):
    ecosystem_id: int
    tasks_created: int
    tasks_updated: int
    tasks_paused: int
    tasks_skipped: int
    errors: List[str] = []


@router.get("/agent-checkins/config", response_model=AgentCheckinConfig)
async def get_checkin_config(
    request: Request,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get check-in configuration for the current ecosystem (from X-Ecosystem-ID header)."""
    try:
        from modules.models import Ecosystem, Agent
        from modules.scheduler.checkin_config import get_agent_checkin_config
        from modules.api.agents import get_current_ecosystem_id
        
        # Get ecosystem_id from header (validates user access)
        ecosystem_id = await get_current_ecosystem_id(request)

        # Get a sample agent from the ecosystem to use for config retrieval
        # (config is ecosystem-level, agent is just needed for the function signature)
        sample_agent = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).first()
        if not sample_agent:
            # Create a temporary agent object for config retrieval
            from modules.models import Agent as AgentModel
            sample_agent = AgentModel(
                id=0,
                slug="temp",
                name="temp",
                ecosystem_id=ecosystem_id,
                settings={}
            )
        
        config = get_agent_checkin_config(sample_agent, ecosystem_id, db)
        
        return AgentCheckinConfig(
            enabled=config.get("enabled", False),
            interval_hours=config.get("interval_hours", 24),
            schedule_hour=config.get("schedule_hour", 9),
            include_tool_list=config.get("include_tool_list", True)
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting check-in config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get check-in config")


@router.get("/agent-checkins/config/system", response_model=AgentCheckinConfig)
async def get_system_checkin_config(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get system-level check-in configuration (from admin ecosystem ID 1).
    
    This returns the system defaults that cascade to all ecosystems.
    Used for comparing against ecosystem-specific overrides.
    """
    try:
        from modules.models import Ecosystem
        
        # Get admin ecosystem (ID 1) config directly
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        
        # Default config (hardcoded baseline)
        default_config = {
            "enabled": False,
            "interval_hours": 24,
            "schedule_hour": 9,
            "include_tool_list": True
        }
        
        # Apply system ecosystem overrides if present
        if system_ecosystem and system_ecosystem.settings:
            system_checkin = system_ecosystem.settings.get("agent_checkin", {})
            if system_checkin:
                default_config.update(system_checkin)
        
        return AgentCheckinConfig(
            enabled=default_config.get("enabled", False),
            interval_hours=default_config.get("interval_hours", 24),
            schedule_hour=default_config.get("schedule_hour", 9),
            include_tool_list=default_config.get("include_tool_list", True)
        )
    
    except Exception as e:
        logger.error(f"Error getting system check-in config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get system check-in config")


@router.put("/agent-checkins/config", response_model=AgentCheckinConfig)
async def update_checkin_config(
    request: Request,
    config: AgentCheckinConfig,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Update check-in configuration for the current ecosystem (from X-Ecosystem-ID header)."""
    try:
        from modules.models import Ecosystem
        from modules.api.agents import get_current_ecosystem_id
        
        # Get ecosystem_id from header (validates user access)
        ecosystem_id = await get_current_ecosystem_id(request)

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail=f"Ecosystem {ecosystem_id} not found")
        
        # Update ecosystem settings
        if ecosystem.settings is None:
            ecosystem.settings = {}
        
        ecosystem.settings["agent_checkin"] = {
            "enabled": config.enabled,
            "interval_hours": config.interval_hours,
            "schedule_hour": config.schedule_hour,
            "include_tool_list": config.include_tool_list
        }
        
        db.commit()
        db.refresh(ecosystem)
        
        # Sync check-in tasks for this ecosystem
        try:
            from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_ecosystem
            sync_result = sync_checkin_tasks_for_ecosystem(ecosystem_id, db)
            logger.info(
                f"Synced check-in tasks after config update: "
                f"created={sync_result.get('tasks_created', 0)}, "
                f"updated={sync_result.get('tasks_updated', 0)}"
            )
        except Exception as sync_error:
            logger.warning(f"Failed to sync check-in tasks after config update: {sync_error}")
        
        return config
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating check-in config: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update check-in config")


@router.post("/agent-checkins/sync", response_model=CheckinSyncResponse)
async def sync_ecosystem_checkins(
    request: Request,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Manually trigger check-in task sync for the current ecosystem (from X-Ecosystem-ID header)."""
    try:
        from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_ecosystem
        from modules.api.agents import get_current_ecosystem_id
        
        # Get ecosystem_id from header (validates user access)
        ecosystem_id = await get_current_ecosystem_id(request)

        result = sync_checkin_tasks_for_ecosystem(ecosystem_id, db)
        
        return CheckinSyncResponse(
            ecosystem_id=result.get("ecosystem_id", ecosystem_id),
            tasks_created=result.get("tasks_created", 0),
            tasks_updated=result.get("tasks_updated", 0),
            tasks_paused=result.get("tasks_paused", 0),
            tasks_skipped=result.get("tasks_skipped", 0),
            errors=result.get("errors", [])
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error syncing check-in tasks: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to sync check-in tasks")


@router.post("/agent-checkins/sync/agent/{agent_id}", response_model=Dict[str, Any])
async def sync_agent_checkin(
    agent_id: int,
    request: Request,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Manually trigger check-in task sync for a specific agent (validates agent belongs to user's ecosystem)."""
    try:
        from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_agent
        from modules.api.agents import get_current_ecosystem_id
        from modules.models import Agent
        
        # Get ecosystem_id from header (validates user access)
        ecosystem_id = await get_current_ecosystem_id(request)

        # Validate agent belongs to user's ecosystem
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
        if agent.ecosystem_id != ecosystem_id:
            raise HTTPException(
                status_code=403,
                detail=f"Agent {agent_id} does not belong to your ecosystem"
            )
        
        result = sync_checkin_tasks_for_agent(agent_id, db)
        
        if not result.get("success"):
            raise HTTPException(
                status_code=400,
                detail=result.get("error", "Failed to sync check-in task")
            )
        
        return {
            "success": True,
            "agent_id": agent_id,
            "action": result.get("action", "unknown"),
            "task_id": result.get("task_id")
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error syncing check-in task for agent {agent_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to sync check-in task")