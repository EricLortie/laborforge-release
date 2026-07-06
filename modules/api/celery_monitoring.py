"""
Celery Monitoring API

Provides secure access to Celery task and worker status via Flower API.
Enforces ecosystem tenancy and permission checks.
"""
import logging
import httpx
import os
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.models import User, UserEcosystemMembership
from modules.database import get_db
from modules.utils import safe_int

logger = logging.getLogger(__name__)


def _get_user_ecosystem_ids(user: User, db: Session) -> List[int]:
    """
    Get ecosystem IDs that a user has access to.
    
    Uses database session to avoid SQLAlchemy DetachedInstanceError.
    
    Args:
        user: User object (may be detached from session)
        db: Active database session
    
    Returns:
        List of ecosystem IDs
    """
    memberships = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id
    ).all()
    return [m.ecosystem_id for m in memberships]

router = APIRouter()


@router.get("/celery/periodic-health")
async def get_periodic_task_health(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Return a lightweight snapshot of periodic Celery-beat tasks.

    Why this exists:
    - Some periodic tasks historically returned {"success": false} instead of failing the task,
      which makes outages look "silent" in monitoring.
    - We record last success/failure timestamps via Celery signal hooks into PeriodicTaskHealth.

    This endpoint is safe to expose to normal users:
    - No secrets
    - No args/kwargs payloads
    - Only task names + timestamps + truncated error message
    """
    # Build the canonical list of beat task names from the active Celery config.
    try:
        from modules.celery_app import celery_app

        schedule = dict(getattr(celery_app.conf, "beat_schedule", {}) or {})
        # map celery task name -> schedule keys
        task_to_keys: Dict[str, List[str]] = {}
        for k, v in schedule.items():
            try:
                task_name = str((v or {}).get("task") or "").strip()
                if not task_name:
                    continue
                task_to_keys.setdefault(task_name, []).append(str(k))
            except Exception:
                continue
        beat_task_names = sorted(task_to_keys.keys())
    except Exception:
        beat_task_names = []
        task_to_keys = {}

    # Best-effort DB query. If migrations haven't run yet, degrade gracefully.
    table_available = True
    rows_by_name: Dict[str, Any] = {}
    try:
        from modules.models import PeriodicTaskHealth

        q = db.query(PeriodicTaskHealth)
        if beat_task_names:
            q = q.filter(PeriodicTaskHealth.task_name.in_(beat_task_names))
        rows = q.all()
        rows_by_name = {r.task_name: r for r in rows}
    except Exception as e:
        table_available = False
        rows_by_name = {}
        logger.debug("PeriodicTaskHealth table not available yet: %s", e)

    # LLM-related exception patterns for root cause detection
    LLM_EXCEPTION_TYPES = {
        "AllProvidersFailedError",
        "RateLimitError",
        "AuthenticationError",
        "APIConnectionError",
        "APIStatusError",
        "OpenAIError",
        "AnthropicError",
        "ProviderError",
    }
    LLM_ERROR_PATTERNS = [
        "rate limit",
        "rate_limit",
        "ratelimit",
        "provider",
        "llm",
        "openai",
        "anthropic",
        "model not found",
        "api key",
        "authentication failed",
        "circuit breaker",
    ]

    def _is_llm_related(exception_type: Optional[str], error: Optional[str]) -> bool:
        """Check if an error is LLM-provider related."""
        if exception_type and exception_type in LLM_EXCEPTION_TYPES:
            return True
        if error:
            error_lower = error.lower()
            for pattern in LLM_ERROR_PATTERNS:
                if pattern in error_lower:
                    return True
        return False

    out = []
    llm_failure_count = 0
    for task_name in beat_task_names:
        r = rows_by_name.get(task_name)
        exception_type = getattr(r, "last_exception_type", None) if r else None
        error = (getattr(r, "last_error", None) or None)[:500] if (r and getattr(r, "last_error", None)) else None
        is_llm_related = _is_llm_related(exception_type, error) if (r and getattr(r, "last_status", None) == "failure") else False

        if is_llm_related:
            llm_failure_count += 1

        out.append(
            {
                "task_name": task_name,
                "schedule_keys": sorted(task_to_keys.get(task_name, [])),
                "last_status": getattr(r, "last_status", None) if r else None,
                "last_task_id": getattr(r, "last_task_id", None) if r else None,
                "last_runtime_ms": getattr(r, "last_runtime_ms", None) if r else None,
                "last_success_at": getattr(r, "last_success_at", None).isoformat() if (r and getattr(r, "last_success_at", None)) else None,
                "last_failure_at": getattr(r, "last_failure_at", None).isoformat() if (r and getattr(r, "last_failure_at", None)) else None,
                "last_exception_type": exception_type,
                "last_error": error,
                "is_llm_related": is_llm_related,
            }
        )

    return {
        "success": True,
        "table_available": table_available,
        "beat_task_count": len(beat_task_names),
        "llm_failure_count": llm_failure_count,
        "tasks": out,
    }


def _get_flower_api_url() -> Optional[str]:
    # Prefer explicit env override for production deployments.
    # Example: "http://flower:5555/api" (docker-compose) or "https://example.com/flower/api"
    raw = (os.getenv("FLOWER_API_URL") or "http://flower:5555/api").strip()
    if not raw:
        return None
    return raw.rstrip("/")


def _get_flower_auth() -> Optional[tuple[str, str]]:
    """
    Flower basic auth is commonly configured via FLOWER_BASIC_AUTH=user:pass.
    If unset, we fall back to no auth (Flower may be unprotected behind the internal network).
    """
    raw = (os.getenv("FLOWER_BASIC_AUTH") or "").strip()
    if not raw:
        return None
    if ":" not in raw:
        return None
    user, pwd = raw.split(":", 1)
    user = user.strip()
    pwd = pwd.strip()
    if not user or not pwd:
        return None
    return (user, pwd)


FLOWER_API_URL = _get_flower_api_url()
FLOWER_TIMEOUT = float(os.getenv("FLOWER_TIMEOUT_SECONDS") or 5.0)  # seconds
FLOWER_AUTH = _get_flower_auth()


async def _call_flower_api(endpoint: str) -> Dict[str, Any]:
    """
    Call Flower API with timeout and error handling.
    
    Args:
        endpoint: API endpoint (e.g., "/tasks")
    
    Returns:
        JSON response from Flower
    
    Raises:
        HTTPException: If Flower API is unreachable or returns error
    """
    if not FLOWER_API_URL:
        raise HTTPException(
            status_code=503,
            detail="Celery monitoring service unavailable (Flower not configured). Set FLOWER_API_URL or deploy Flower.",
        )
    try:
        async with httpx.AsyncClient(timeout=FLOWER_TIMEOUT) as client:
            response = await client.get(
                f"{FLOWER_API_URL}{endpoint}",
                auth=FLOWER_AUTH
            )
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException:
        logger.error(f"Flower API timeout: {endpoint}")
        raise HTTPException(
            status_code=503,
            detail="Celery monitoring service unavailable (timeout)"
        )
    except httpx.HTTPError as e:
        logger.error("Flower API error: %s endpoint=%s base_url=%s", e, endpoint, FLOWER_API_URL)
        raise HTTPException(
            status_code=503,
            detail="Celery monitoring service error"
        )


def _parse_kwargs(kwargs_raw: Any) -> Dict[str, Any]:
    """
    Safely parse kwargs from Celery task data.
    
    Handles kwargs that might be:
    - Dict (normal case)
    - String (JSON string)
    - None/null
    
    Args:
        kwargs_raw: Raw kwargs value from task data
    
    Returns:
        Parsed kwargs dict, or empty dict if parsing fails
    """
    if isinstance(kwargs_raw, dict):
        return kwargs_raw
    elif isinstance(kwargs_raw, str):
        try:
            import json
            return json.loads(kwargs_raw)
        except (json.JSONDecodeError, TypeError):
            return {}
    elif kwargs_raw is None:
        return {}
    else:
        return {}


# Mapping of Celery task names to human-readable descriptions
TASK_NAME_MAPPINGS = {
    'execute_scheduled_task': 'Scheduled Task',
    'extract_memories': 'Memory Extraction',
    'process_documents_for_rag': 'RAG Document Processing',
    'process_document_for_rag': 'RAG Document Processing',
    'reprocess_failed_documents': 'RAG Retry Failed Documents',
    'poll_mailbox_task': 'Email Polling',
    'send_email_task': 'Sending Email',
    'update_dashboard_cache': 'Dashboard Cache Update',
    'refresh_conversation_analytics': 'Analytics Refresh',
    'process_pending_summaries': 'Summary Processing',
    'run_conversation_summarization': 'Conversation Summarization',
    'summarize_document': 'Summarize Document',
    'summarize_conversation': 'Summarize Conversation',
    'sync_a2a_cache': 'A2A Cache Sync',
    'cleanup_old_tasks': 'Task Cleanup',
    'refresh_task_analytics': 'Task Analytics Refresh',
}


def _get_friendly_task_name(celery_task_name: str, args: list, kwargs: dict) -> str:
    """
    Convert a Celery task name to a human-readable description.
    
    Args:
        celery_task_name: Full Celery task name (e.g., 'modules.tasks.scheduled_tasks.execute_scheduled_task')
        args: Positional arguments passed to the task
        kwargs: Keyword arguments passed to the task
    
    Returns:
        Human-readable task description
    """
    # Extract the short task name
    short_name = celery_task_name.split('.')[-1] if celery_task_name else 'unknown'
    
    # For execute_scheduled_task, try to infer type from task_id prefix
    if short_name == 'execute_scheduled_task' and args and len(args) > 0:
        task_id = str(args[0]) if args[0] else ''
        
        # Task ID prefixes map to friendly descriptions
        task_id_prefixes = {
            'checkin_': 'Agent Check-In',
            'welcome_': 'Welcome Post',
            'analytics_': 'System Analytics',
            'rag_doc_': 'RAG Document Processing',
            'summarize_': 'Summarization',
            'workflow_': 'Workflow Execution',
            'sync_': 'Sync Task',
            'cleanup_': 'Cleanup Task',
            'daily_': 'Daily Task',
            'weekly_': 'Weekly Task',
        }
        
        for prefix, friendly in task_id_prefixes.items():
            if task_id.startswith(prefix):
                return friendly
    
    # Look up friendly name from mappings
    friendly_name = TASK_NAME_MAPPINGS.get(short_name, None)
    
    if friendly_name:
        return friendly_name
    
    # Convert snake_case to Title Case as fallback
    words = short_name.replace('_', ' ').split()
    return ' '.join(word.capitalize() for word in words)


def _filter_task_by_ecosystem(
    task: Dict[str, Any],
    user_ecosystem_ids: List[int],
    is_superuser: bool
) -> bool:
    """
    Check if user can access this task based on ecosystem.
    
    Args:
        task: Celery task data from Flower
        user_ecosystem_ids: List of ecosystem IDs user has access to
        is_superuser: Whether user is a superuser
    
    Returns:
        True if user can access this task
    """
    # Superusers see everything
    if is_superuser:
        return True

    # Extract ecosystem_id from task args or kwargs
    args = task.get('args', [])
    kwargs = _parse_kwargs(task.get('kwargs', {}))

    # Check kwargs first (most common) - safely convert to int
    task_ecosystem_id = safe_int(kwargs.get('ecosystem_id'))
    
    # If not in kwargs, might be in args (positional)
    # Common patterns: (content_id, ecosystem_id, ...) or similar
    if task_ecosystem_id is None and len(args) > 1:
        # Try second argument (common pattern) - safely convert
        arg_ecosystem_id = safe_int(args[1])
        if arg_ecosystem_id is not None:
            task_ecosystem_id = arg_ecosystem_id
    
    # If we found a valid ecosystem_id, check access
    if task_ecosystem_id is not None:
        return task_ecosystem_id in user_ecosystem_ids
    
    # If no ecosystem_id found, deny access (safer)
    # System tasks without ecosystem context are superuser-only
    return False


def _sanitize_task_data(
    task: Dict[str, Any],
    is_superuser: bool
) -> Dict[str, Any]:
    """
    Sanitize task data to remove sensitive information.
    
    Args:
        task: Raw task data from Flower
        is_superuser: Whether user is superuser (sees more details)
    
    Returns:
        Sanitized task data
    """
    sanitized = {
        'uuid': task.get('uuid'),
        'name': task.get('name'),
        'state': task.get('state'),
        'received': task.get('received'),
        'started': task.get('started'),
        'succeeded': task.get('succeeded'),
        'failed': task.get('failed'),
        'retries': task.get('retries', 0),
        'eta': task.get('eta'),
        'expires': task.get('expires'),
        'worker': task.get('worker'),
        'routing_key': task.get('routing_key'),  # Shows queue priority
    }
    
    # Add runtime/result info if available
    if task.get('runtime'):
        sanitized['runtime'] = task['runtime']
    
    # Superusers get full details
    if is_superuser:
        sanitized['args'] = task.get('args', [])
        sanitized['kwargs'] = task.get('kwargs', {})
        sanitized['result'] = task.get('result')
        sanitized['exception'] = task.get('exception')
        sanitized['traceback'] = task.get('traceback')
    else:
        # Regular users get limited info
        kwargs = _parse_kwargs(task.get('kwargs', {}))
        sanitized['ecosystem_id'] = kwargs.get('ecosystem_id')
        sanitized['content_id'] = kwargs.get('content_id')
        sanitized['task_id'] = kwargs.get('task_id')
        
        # Show result/error but sanitize
        result = task.get('result')
        if result and isinstance(result, dict):
            sanitized['result'] = {
                'success': result.get('success'),
                'chunks_created': result.get('chunks_created'),
                'error': result.get('error')
            }
        
        # Show exception message but not full traceback
        if task.get('exception'):
            sanitized['exception'] = str(task['exception'])[:200]  # Truncate
    
    return sanitized


def _enrich_task_data(task: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """
    Enrich task data with contextual information from the database.
    
    Adds:
    - Document filenames for RAG tasks
    - Agent names for agent tasks
    - Ecosystem names
    - Task descriptions
    - Progress estimates
    """
    enriched = task.copy()

    # Extract IDs from kwargs (handle string/dict cases)
    kwargs = _parse_kwargs(task.get('kwargs', {}))
    args = task.get('args', [])

    # Safely extract IDs - ensure they're valid integers
    ecosystem_id = safe_int(kwargs.get('ecosystem_id'))
    content_id = safe_int(kwargs.get('content_id'))
    agent_id = safe_int(kwargs.get('agent_id'))
    task_id = kwargs.get('task_id')  # task_id is a string UUID, not an int

    # Get task name for context (ensure it's never None)
    task_name = task.get('name') or ''

    # Special handling for execute_scheduled_task - extract from args
    # args format: [task_id, ecosystem_id]
    if task_name and 'execute_scheduled_task' in task_name and len(args) >= 1:
        task_id = args[0] if args[0] else task_id
        if len(args) >= 2:
            # Safely convert ecosystem_id from args
            arg_ecosystem_id = safe_int(args[1])
            if arg_ecosystem_id is not None:
                ecosystem_id = arg_ecosystem_id
    
    # Enrich ecosystem info (only if we have a valid integer ID)
    if ecosystem_id is not None:
        from modules.models import Ecosystem
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            enriched['ecosystem_name'] = ecosystem.name
            enriched['ecosystem_slug'] = ecosystem.slug
    
    # Enrich document info for RAG/summary tasks
    if content_id and task_name and ('rag' in task_name.lower() or 'document' in task_name.lower()):
        from modules.models import Content
        content = db.query(Content).filter(Content.id == content_id).first()
        if content:
            enriched['document_filename'] = content.filename
            enriched['document_type'] = content.content_type
            enriched['document_size'] = content.size
            enriched['document_url'] = f"/ecosystem/{enriched.get('ecosystem_slug', 'admin')}/documents"
    
    # Enrich agent info
    if agent_id:
        from modules.models import Agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent:
            enriched['agent_name'] = agent.name
            enriched['agent_slug'] = agent.slug
    
    # Enrich scheduled task info (most important for execute_scheduled_task)
    if task_id:
        from modules.models import Task as ScheduledTask, Agent
        scheduled_task = db.query(ScheduledTask).filter(ScheduledTask.task_id == task_id).first()
        if scheduled_task:
            # Build a human-readable display name
            task_type = scheduled_task.task_type or 'task'
            task_category = scheduled_task.task_category or ''
            
            # Extract useful display info
            enriched['task_type'] = task_type
            enriched['task_category'] = task_category
            enriched['task_action_type'] = scheduled_task.action_type
            enriched['scheduled_task_id'] = scheduled_task.task_id
            
            # Build readable description
            if scheduled_task.description:
                # Truncate long descriptions but keep them informative
                desc = scheduled_task.description
                if len(desc) > 120:
                    desc = desc[:117] + '...'
                enriched['task_description'] = desc
            
            # Get target agent if this is an agent task
            target_agent_id = scheduled_task.target_agent_id
            if target_agent_id and not enriched.get('agent_name'):
                target_agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                if target_agent:
                    enriched['agent_name'] = target_agent.name
                    enriched['agent_slug'] = target_agent.slug
                    enriched['target_agent_id'] = target_agent_id
            
            # Get input_data for additional context
            input_data = scheduled_task.input_data or {}
            if isinstance(input_data, dict):
                # Extract meaningful context from input_data
                if input_data.get('target_agent_name'):
                    enriched['target_agent_name'] = input_data['target_agent_name']
                if input_data.get('conversation_type'):
                    enriched['conversation_type'] = input_data['conversation_type']
            
            # Determine ecosystem from task if not already set
            if not ecosystem_id and scheduled_task.ecosystem_id:
                ecosystem_id = scheduled_task.ecosystem_id
                from modules.models import Ecosystem
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if ecosystem:
                    enriched['ecosystem_name'] = ecosystem.name
                    enriched['ecosystem_slug'] = ecosystem.slug
    
    # Add estimated progress for STARTED tasks
    if task.get('state') == 'STARTED' and task.get('started'):
        runtime_seconds = task.get('runtime', 0) or 0
        estimated_duration = None
        
        # Rough estimates based on task type
        if 'rag' in task_name.lower():
            # RAG tasks typically take 10-60s depending on document size
            doc_size = enriched.get('document_size') or 0
            try:
                doc_size = float(doc_size) if doc_size else 0
                if doc_size and doc_size > 0:
                    # Estimate ~1MB per 10 seconds
                    estimated_duration = max(10, min(60, doc_size / (1024 * 1024) * 10))
                else:
                    estimated_duration = 30  # Default
            except (TypeError, ValueError):
                estimated_duration = 30  # Fallback if doc_size is invalid
        
        elif 'memory' in task_name.lower():
            # Memory tasks are usually quick (5-15s)
            estimated_duration = 10
        
        elif 'dashboard' in task_name.lower():
            # Dashboard snapshots take 20-40s
            estimated_duration = 30
        
        elif 'checkin' in task_name.lower() or ('agent' in task_name.lower() and 'checkin' in task_name.lower()):
            # Agent check-in tasks typically take 30-120s
            estimated_duration = 60
        
        elif 'email' in task_name.lower():
            # Email tasks are usually quick (5-20s)
            estimated_duration = 15
        
        elif 'sync' in task_name.lower():
            # Sync tasks can vary but are usually quick
            estimated_duration = 20
        
        else:
            # Default fallback for unknown task types
            estimated_duration = 30
        
        # Calculate progress if we have a valid estimated duration
        if estimated_duration is not None and estimated_duration > 0:
            try:
                progress = min(95, max(0, int((runtime_seconds / estimated_duration) * 100)))
                enriched['estimated_progress'] = progress
                enriched['estimated_remaining'] = max(0, int(estimated_duration - runtime_seconds))
            except (TypeError, ZeroDivisionError):
                # Fallback if calculation fails
                enriched['estimated_progress'] = None
                enriched['estimated_remaining'] = None
        else:
            # If we can't estimate, set reasonable defaults
            enriched['estimated_progress'] = None
            enriched['estimated_remaining'] = None
    
    return enriched


@router.get("/celery/tasks/active")
async def get_active_tasks(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    task_type: Optional[str] = None,
    worker: Optional[str] = None
):
    """
    Get currently active Celery tasks with filtering and enrichment.
    
    Security:
    - Regular users: Only see tasks for their ecosystems
    - Superusers: See all tasks
    
    Query Parameters:
    - ecosystem_id: Filter by specific ecosystem
    - task_type: Filter by task type (rag, summary, memory, dashboard, email)
    - worker: Filter by specific worker
    
    Returns:
        List of active tasks with enriched context
    """
    try:
        # Get user's ecosystem access
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser
        
        logger.debug(
            f"User {user.email} requesting active tasks "
            f"(superuser={is_superuser}, ecosystems={user_ecosystem_ids}, "
            f"filters: ecosystem_id={ecosystem_id}, task_type={task_type}, worker={worker})"
        )
        
        # Call Flower API
        data = await _call_flower_api("/tasks")
        
        # Filter, enrich, and sanitize tasks
        filtered_tasks = []
        for task_id, task_data in data.items():
            # Only include STARTED or PENDING tasks
            if task_data.get('state') not in ['STARTED', 'PENDING']:
                continue
            
            # Check ecosystem access
            if not _filter_task_by_ecosystem(task_data, user_ecosystem_ids, is_superuser):
                continue
            
            # Add task ID
            task_data['uuid'] = task_id
            
            # Apply filters
            task_kwargs = _parse_kwargs(task_data.get('kwargs', {}))
            task_name = (task_data.get('name') or '').lower()
            
            # Ecosystem filter
            if ecosystem_id is not None:
                if task_kwargs.get('ecosystem_id') != ecosystem_id:
                    continue
            
            # Task type filter
            if task_type:
                task_type_lower = task_type.lower()
                if task_type_lower not in task_name:
                    continue
            
            # Worker filter
            if worker:
                if task_data.get('worker') != worker:
                    continue
            
            # Sanitize
            sanitized = _sanitize_task_data(task_data, is_superuser)
            
            # Enrich with context
            enriched = _enrich_task_data(sanitized, db)
            
            filtered_tasks.append(enriched)
        
        logger.info(
            f"Returning {len(filtered_tasks)} active tasks for user {user.email}"
        )
        
        return {
            "tasks": filtered_tasks,
            "count": len(filtered_tasks),
            "is_superuser": is_superuser
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting active tasks: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get active tasks")


@router.get("/celery/tasks/recent")
async def get_recent_tasks(
    limit: int = 100,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    task_type: Optional[str] = None,
    state: Optional[str] = None
):
    """
    Get recently completed/failed Celery tasks with filtering.
    
    Security:
    - Regular users: Only see tasks for their ecosystems
    - Superusers: See all tasks
    
    Query Parameters:
    - limit: Maximum number of tasks to return (default: 100)
    - ecosystem_id: Filter by specific ecosystem
    - task_type: Filter by task type (rag, summary, memory, dashboard, email)
    - state: Filter by state (SUCCESS, FAILURE, REVOKED, RETRY)
    
    Returns:
        List of recent tasks with enrichment
    """
    try:
        # Get user's ecosystem access
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser
        
        # Call Flower API
        data = await _call_flower_api("/tasks")
        
        # Filter, enrich, and sort tasks
        filtered_tasks = []
        for task_id, task_data in data.items():
            # Only include completed/failed tasks
            if task_data.get('state') not in ['SUCCESS', 'FAILURE', 'REVOKED', 'RETRY']:
                continue
            
            # State filter
            if state and task_data.get('state') != state:
                continue
            
            # Check ecosystem access
            if not _filter_task_by_ecosystem(task_data, user_ecosystem_ids, is_superuser):
                continue
            
            # Add task ID
            task_data['uuid'] = task_id
            
            # Apply filters
            task_kwargs = _parse_kwargs(task_data.get('kwargs', {}))
            task_name = (task_data.get('name') or '').lower()
            
            # Ecosystem filter
            if ecosystem_id is not None:
                if task_kwargs.get('ecosystem_id') != ecosystem_id:
                    continue
            
            # Task type filter
            if task_type:
                task_type_lower = task_type.lower()
                if task_type_lower not in task_name:
                    continue
            
            # Sanitize
            sanitized = _sanitize_task_data(task_data, is_superuser)
            
            # Enrich with context
            enriched = _enrich_task_data(sanitized, db)
            
            filtered_tasks.append(enriched)
        
        # Sort by completion time (most recent first)
        filtered_tasks.sort(
            key=lambda t: t.get('succeeded') or t.get('failed') or 0,
            reverse=True
        )
        
        # Apply limit
        filtered_tasks = filtered_tasks[:limit]
        
        logger.info(
            f"Returning {len(filtered_tasks)} recent tasks for user {user.email}"
        )
        
        return {
            "tasks": filtered_tasks,
            "count": len(filtered_tasks),
            "is_superuser": is_superuser
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting recent tasks: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get recent tasks")


@router.get("/celery/tasks/{task_id}")
async def get_task_details(
    task_id: str,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Get detailed information about a specific Celery task.
    
    Security:
    - Check ecosystem access before returning details
    - Superusers see full details including traceback
    - Regular users see sanitized details
    
    Args:
        task_id: Celery task UUID
    
    Returns:
        Task details
    """
    try:
        # Get user's ecosystem access
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser
        
        # Call Flower API
        data = await _call_flower_api(f"/task/info/{task_id}")
        
        # Check ecosystem access
        if not _filter_task_by_ecosystem(data, user_ecosystem_ids, is_superuser):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Task belongs to a different ecosystem"
            )
        
        # Sanitize and return
        data['uuid'] = task_id
        return _sanitize_task_data(data, is_superuser)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting task details: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get task details")


@router.get("/celery/workers")
async def get_workers(
    user: User = Depends(current_active_user)
):
    """
    Get Celery worker status.
    
    Security:
    - Superusers: See all workers and full stats
    - Regular users: See worker count and aggregate stats only
    
    Returns:
        Worker information
    """
    try:
        is_superuser = user.is_superuser
        
        # Try Flower API first (best-effort). If unreachable in prod, fall back to Celery inspect.
        try:
            data = await _call_flower_api("/workers")
        except HTTPException as e:
            logger.warning(
                "Flower unavailable for /workers; falling back to Celery inspect. detail=%s",
                getattr(e, "detail", None),
            )
            data = {}
        
        # If Flower returns empty (inspection failed), fall back to Celery's native inspect API
        if not data or len(data) == 0:
            logger.warning("Flower returned no workers, falling back to Celery inspect API")
            from modules.celery_app import celery_app
            
            # Use Celery's app.control.inspect() to get active workers
            inspector = celery_app.control.inspect()
            active_workers = inspector.active()  # Returns dict of {worker_name: [...tasks]}
            stats_workers = inspector.stats()     # Returns dict of {worker_name: {...stats}}
            
            if not active_workers and not stats_workers:
                # Even Celery's inspect failed - workers might be starting up
                logger.warning("Celery inspect also returned no workers - workers may be starting")
                return {
                    "workers": {},
                    "count": 0,
                    "is_superuser": is_superuser,
                    "message": "No workers detected. Workers may be starting up or Celery inspection is disabled."
                }
            
            # Build worker data from Celery inspect
            data = {}
            all_worker_names = set(
                list(active_workers.keys() if active_workers else []) + 
                list(stats_workers.keys() if stats_workers else [])
            )
            
            for worker_name in all_worker_names:
                worker_stats = stats_workers.get(worker_name, {}) if stats_workers else {}
                data[worker_name] = {
                    "stats": worker_stats,
                    "active_tasks": len(active_workers.get(worker_name, [])) if active_workers else 0,
                    "source": "celery_inspect"  # Flag for frontend
                }
        
        # Transform Flower data to include status field
        # A worker is "online" if it has stats (Flower only returns stats for connected workers)
        transformed_workers = {}
        for worker_name, worker_data in data.items():
            # Handle both Flower format and Celery inspect format
            has_stats = worker_data.get('stats') is not None
            concurrency = 0
            queues = []
            
            if has_stats:
                stats = worker_data.get('stats', {})
                # Flower format: stats.pool.max-concurrency
                # Celery format: stats.pool.max-concurrency or stats.prefetch_count
                pool_info = stats.get('pool', {})
                concurrency = pool_info.get('max-concurrency', stats.get('prefetch_count', 4))
                
                # Try to get queues from active_queues or assume defaults
                if 'active_queues' in worker_data:
                    queues = [q.get('name') for q in worker_data.get('active_queues', [])]
                else:
                    # Default queues from celery_app.py configuration
                    queues = ['high_priority', 'default', 'low_priority']
            
            transformed_workers[worker_name] = {
                **worker_data,
                "status": has_stats,  # Online if stats exist
                "concurrency": concurrency,
                "queues": queues
            }
        
        if is_superuser:
            # Superusers get full worker details
            return {
                "workers": transformed_workers,
                "count": len(transformed_workers),
                "is_superuser": True
            }
        else:
            # Regular users get aggregate stats only
            total_active = sum(1 for w in transformed_workers.values() if w.get('status') == True)
            total_pools = sum(w.get('concurrency', 0) for w in transformed_workers.values())
            
            return {
                "workers": {
                    "active_count": total_active,
                    "total_count": len(transformed_workers),
                    "total_pool_size": total_pools
                },
                "count": len(transformed_workers),
                "is_superuser": False
            }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting workers: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get workers")


@router.post("/celery/tasks/{task_id}/revoke")
async def revoke_task(
    task_id: str,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Revoke (cancel) a Celery task.
    
    Security:
    - Check ecosystem access before allowing revoke
    - Superusers can revoke any task
    - Regular users can only revoke tasks in their ecosystems
    
    Args:
        task_id: Celery task UUID
    
    Returns:
        Success message
    """
    try:
        # Get user's ecosystem access
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser
        
        # Get task info to check access
        data = await _call_flower_api(f"/task/info/{task_id}")
        
        # Check ecosystem access
        if not _filter_task_by_ecosystem(data, user_ecosystem_ids, is_superuser):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Cannot revoke task from different ecosystem"
            )
        
        # Revoke via Flower API
        await _call_flower_api(f"/task/revoke/{task_id}")
        
        logger.info(f"User {user.email} revoked task {task_id}")
        
        return {
            "message": "Task revoked successfully",
            "task_id": task_id
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error revoking task: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to revoke task")


@router.get("/celery/metrics")
async def get_metrics(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = None,
    time_window: int = 3600  # Last hour by default
):
    """
    Get comprehensive Celery metrics and statistics.
    
    Security:
    - Regular users: See metrics for their ecosystems only
    - Superusers: See platform-wide metrics
    
    Query Parameters:
    - ecosystem_id: Filter by specific ecosystem
    - time_window: Time window in seconds (default: 3600 = last hour)
    
    Returns:
        Metrics including success rate, avg duration, throughput, queue depths
    """
    try:
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser
        
        # Get all tasks from Flower (best-effort). If unavailable, fall back to DB Task rows.
        tasks_data = None
        flower_error_detail = None
        try:
            tasks_data = await _call_flower_api("/tasks")
        except HTTPException as e:
            tasks_data = None
            flower_error_detail = getattr(e, "detail", None)
            logger.warning("Flower unavailable for /tasks in get_metrics; using DB fallback. detail=%s", flower_error_detail)
        
        # Calculate metrics
        total_tasks = 0
        success_count = 0
        failure_count = 0
        total_duration = 0
        duration_count = 0
        task_type_counts = {}
        state_counts = {"SUCCESS": 0, "FAILURE": 0, "STARTED": 0, "PENDING": 0, "RETRY": 0, "REVOKED": 0}
        
        # Import for time filtering
        from time import time as current_time
        current_timestamp = current_time()
        cutoff_timestamp = current_timestamp - time_window

        if isinstance(tasks_data, dict):
            for task_id, task_data in tasks_data.items():
                # Check ecosystem access
                if not _filter_task_by_ecosystem(task_data, user_ecosystem_ids, is_superuser):
                    continue

                # Ecosystem filter
                if ecosystem_id:
                    task_kwargs = _parse_kwargs(task_data.get('kwargs', {}))
                    if safe_int(task_kwargs.get('ecosystem_id')) != ecosystem_id:
                        continue
                
                # Time filter - check if task is within time window
                task_time = (
                    task_data.get('succeeded') or 
                    task_data.get('failed') or
                    task_data.get('started') or 
                    task_data.get('received') or 
                    current_timestamp
                )
                
                if task_time < cutoff_timestamp:
                    continue
                
                total_tasks += 1
                
                # Count by state
                state = task_data.get('state', 'UNKNOWN')
                if state in state_counts:
                    state_counts[state] += 1
                
                # Success/failure tracking
                if state == 'SUCCESS':
                    success_count += 1
                elif state == 'FAILURE':
                    failure_count += 1
                
                # Duration tracking
                runtime = task_data.get('runtime')
                if runtime:
                    total_duration += runtime
                    duration_count += 1
                
                # Task type counts
                task_name = task_data.get('name') or 'unknown'
                task_name_lower = task_name.lower()
                # Extract task type (rag, summary, memory, etc.)
                if 'rag' in task_name_lower:
                    task_type = 'RAG'
                elif 'summary' in task_name_lower:
                    task_type = 'Summary'
                elif 'memory' in task_name_lower:
                    task_type = 'Memory'
                elif 'dashboard' in task_name_lower:
                    task_type = 'Dashboard'
                elif 'email' in task_name_lower:
                    task_type = 'Email'
                elif 'adp' in task_name_lower:
                    task_type = 'A2A'
                else:
                    task_type = 'Other'
                
                task_type_counts[task_type] = task_type_counts.get(task_type, 0) + 1
        else:
            # DB fallback: use platform Task rows as a coarse "task activity" signal.
            try:
                from modules.models import Task as DbTask
                from datetime import timedelta
                cutoff_dt = datetime.now(timezone.utc) - timedelta(seconds=time_window)
                q = db.query(DbTask).filter(DbTask.updated_at >= cutoff_dt)
                if ecosystem_id:
                    q = q.filter(DbTask.ecosystem_id == ecosystem_id)
                rows = q.order_by(DbTask.updated_at.desc()).limit(5000).all()

                for t in rows:
                    # Access control: regular users only see their ecosystems.
                    eco = getattr(t, "ecosystem_id", None)
                    if not is_superuser and eco is not None and eco not in user_ecosystem_ids:
                        continue
                    total_tasks += 1
                    status = str(getattr(t, "status", "") or "").lower()
                    # Map scheduler statuses into a Celery-ish state breakdown.
                    if status in ("completed", "success"):
                        state_counts["SUCCESS"] += 1
                        success_count += 1
                    elif status in ("failed",):
                        state_counts["FAILURE"] += 1
                        failure_count += 1
                    elif status in ("running", "processing"):
                        state_counts["STARTED"] += 1
                    elif status in ("scheduled", "queued", "pending"):
                        state_counts["PENDING"] += 1
                    elif status in ("retrying",):
                        state_counts["RETRY"] += 1

                    # Task type counts (best-effort)
                    fn = str(getattr(t, "function_name", "") or getattr(t, "action_type", "") or "").lower()
                    if "rag" in fn:
                        task_type = "RAG"
                    elif "summar" in fn:
                        task_type = "Summary"
                    elif "memory" in fn:
                        task_type = "Memory"
                    elif "dashboard" in fn:
                        task_type = "Dashboard"
                    elif "email" in fn:
                        task_type = "Email"
                    else:
                        task_type = "Other"
                    task_type_counts[task_type] = task_type_counts.get(task_type, 0) + 1
            except Exception as e:
                logger.error("DB fallback failed in get_metrics: %s", e, exc_info=True)
        
        # Calculate derived metrics
        success_rate = (success_count / total_tasks * 100) if total_tasks > 0 else 0
        failure_rate = (failure_count / total_tasks * 100) if total_tasks > 0 else 0
        avg_duration = (total_duration / duration_count) if duration_count > 0 else 0
        throughput = total_tasks / (time_window / 60)  # tasks per minute
        
        # Get queue depths from Celery
        from modules.celery_app import celery_app
        inspector = celery_app.control.inspect()
        reserved = inspector.reserved() or {}
        active = inspector.active() or {}
        
        queue_depths = {
            'high_priority': 0,
            'default': 0,
            'low_priority': 0
        }
        
        # Count reserved (queued) tasks by queue
        for worker_name, tasks in reserved.items():
            for task in tasks:
                routing_key = task.get('delivery_info', {}).get('routing_key', '')
                if 'high_priority' in routing_key:
                    queue_depths['high_priority'] += 1
                elif 'low_priority' in routing_key:
                    queue_depths['low_priority'] += 1
                else:
                    queue_depths['default'] += 1
        
        return {
            "time_window_seconds": time_window,
            "ecosystem_id": ecosystem_id,
            "total_tasks": total_tasks,
            "success_count": success_count,
            "failure_count": failure_count,
            "success_rate": round(success_rate, 2),
            "failure_rate": round(failure_rate, 2),
            "avg_duration_seconds": round(avg_duration, 2),
            "throughput_per_minute": round(throughput, 2),
            "state_breakdown": state_counts,
            "task_type_breakdown": task_type_counts,
            "queue_depths": queue_depths,
            "is_superuser": is_superuser,
            "flower_available": tasks_data is not None,
            "flower_error": flower_error_detail,
            "data_source": "flower" if tasks_data is not None else "db_fallback",
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting metrics: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get metrics")


@router.get("/celery/workers/activity")
async def get_worker_activity(
    user: User = Depends(current_active_user)
):
    """
    Get detailed worker activity including current tasks.
    
    Security:
    - Superusers only
    
    Returns:
        Worker activity with current tasks per worker
    """
    try:
        if not user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="Access denied: Worker activity details are superuser-only"
            )
        
        from modules.celery_app import celery_app
        inspector = celery_app.control.inspect()
        
        # Get worker info
        stats = inspector.stats() or {}
        active_tasks = inspector.active() or {}
        reserved_tasks = inspector.reserved() or {}
        
        worker_activity = {}
        
        for worker_name in stats.keys():
            worker_stats = stats.get(worker_name, {})
            pool_info = worker_stats.get('pool', {})
            
            # Get current tasks with enrichment
            current_tasks = []
            for task in active_tasks.get(worker_name, []):
                celery_task_name = task.get('name', '')
                task_args = task.get('args', []) or []
                task_kwargs = _parse_kwargs(task.get('kwargs', {}))
                
                # Calculate running duration
                time_start = task.get('time_start')
                running_seconds = None
                if time_start:
                    import time
                    running_seconds = round(time.time() - time_start, 1)
                
                task_info = {
                    'id': task.get('id'),
                    'name': celery_task_name,
                    'args': task_args,
                    'kwargs': task_kwargs,
                    'time_start': time_start,
                    'running_seconds': running_seconds,
                    # Derived friendly name (cleaned up Celery task name)
                    'celery_task_short': celery_task_name.split('.')[-1] if celery_task_name else 'unknown'
                }
                
                # Extract task_id from args (execute_scheduled_task passes task_id as first arg)
                # or from kwargs (some tasks may use keyword arguments)
                task_id = task_kwargs.get('task_id')
                
                # For execute_scheduled_task, task_id is the first positional arg
                # Task IDs can be UUID format (36 chars) OR custom format like:
                # - checkin_{agent_id}_{uuid_short}
                # - welcome_{agent_id}_{uuid_short}
                # - rag_doc_{uuid_short}
                # - analytics_{uuid_short}
                if not task_id and task_args and isinstance(task_args, (list, tuple)) and len(task_args) > 0:
                    first_arg = task_args[0]
                    # Accept any string that looks like a task ID (UUID or custom format)
                    # UUID: 36 chars with dashes (e.g., "550e8400-e29b-41d4-a716-446655440000")
                    # Custom: contains underscore OR is alphanumeric (e.g., "checkin_5_abc12345")
                    if isinstance(first_arg, str) and len(first_arg) >= 8:
                        is_uuid = len(first_arg) == 36 and '-' in first_arg
                        is_custom_id = '_' in first_arg or first_arg.isalnum()
                        if is_uuid or is_custom_id:
                            task_id = first_arg
                
                # Add ecosystem_id if available from args (second positional arg)
                if len(task_args) > 1 and isinstance(task_args[1], int):
                    task_info['ecosystem_id_from_args'] = task_args[1]
                
                if task_id:
                    try:
                        from modules.models import Task
                        from modules.database import SessionLocal
                        db_session = SessionLocal()
                        
                        laborforge_task = db_session.query(Task).filter(
                            Task.task_id == task_id
                        ).first()
                        
                        if laborforge_task:
                            # Add meaningful information
                            task_info['task_description'] = laborforge_task.description[:100] + '...' if len(laborforge_task.description) > 100 else laborforge_task.description
                            task_info['task_type'] = laborforge_task.task_type
                            task_info['task_category'] = laborforge_task.task_category
                            task_info['function_name'] = laborforge_task.function_name
                            task_info['scheduled_task_id'] = task_id
                            
                            # Add scheduling context
                            task_info['priority'] = laborforge_task.priority
                            task_info['status'] = laborforge_task.status
                            if laborforge_task.scheduled_for:
                                task_info['scheduled_for'] = laborforge_task.scheduled_for.isoformat()
                            if laborforge_task.created_at:
                                task_info['created_at'] = laborforge_task.created_at.isoformat()
                            
                            # Add trigger source info (if available on this task type)
                            if hasattr(laborforge_task, 'trigger_type') and laborforge_task.trigger_type:
                                task_info['trigger_type'] = laborforge_task.trigger_type
                            if laborforge_task.parent_task_id:
                                task_info['parent_task_id'] = laborforge_task.parent_task_id
                            if laborforge_task.input_data:
                                input_data = laborforge_task.input_data or {}
                                if input_data.get('source'):
                                    task_info['trigger_source'] = input_data.get('source')
                                if input_data.get('target_agent_id'):
                                    task_info['target_agent_id'] = input_data.get('target_agent_id')
                            
                            # Add agent name if available
                            if laborforge_task.target_agent_id:
                                from modules.models import Agent
                                agent = db_session.query(Agent).get(laborforge_task.target_agent_id)
                                if agent:
                                    task_info['agent_name'] = agent.name
                                    task_info['agent_id'] = agent.id
                            
                            # Add ecosystem name
                            if laborforge_task.ecosystem_id:
                                from modules.models import Ecosystem
                                ecosystem = db_session.query(Ecosystem).get(laborforge_task.ecosystem_id)
                                if ecosystem:
                                    task_info['ecosystem_name'] = ecosystem.name
                                    task_info['ecosystem_id'] = laborforge_task.ecosystem_id
                            
                            # Add document filename for RAG tasks
                            if laborforge_task.function_name == 'rag_document_processing':
                                content_id = laborforge_task.input_data.get('content_id') if laborforge_task.input_data else None
                                if content_id:
                                    from modules.models import Content
                                    content = db_session.query(Content).get(content_id)
                                    if content:
                                        task_info['document_filename'] = content.filename
                                        task_info['content_id'] = content_id
                        
                        db_session.close()
                    except Exception as e:
                        logger.warning(f"Failed to enrich task {task_id}: {e}")
                        # Continue without enrichment
                
                # Special handling for summarize_document tasks (called directly, not via scheduler)
                short_task_name = celery_task_name.split('.')[-1] if celery_task_name else ''
                if short_task_name == 'summarize_document':
                    # Extract kwargs passed directly to summarize_document task
                    content_id = task_kwargs.get('content_id')
                    ecosystem_id = task_kwargs.get('ecosystem_id')
                    content_title = task_kwargs.get('content_title')
                    content_type = task_kwargs.get('content_type')
                    chunk_count = task_kwargs.get('chunk_count', 0)
                    collection_name = task_kwargs.get('collection_name')
                    
                    # Enrich with document info
                    if content_title:
                        task_info['document_filename'] = content_title
                    if content_type:
                        task_info['document_type'] = content_type
                    if chunk_count:
                        task_info['chunk_count'] = chunk_count
                    if collection_name:
                        task_info['collection_name'] = collection_name
                    if content_id:
                        task_info['content_id'] = content_id
                    if ecosystem_id:
                        task_info['ecosystem_id'] = ecosystem_id
                    
                    # If no title in kwargs, try to look up from database
                    if content_id and not content_title:
                        try:
                            from modules.models import Content
                            from modules.database import SessionLocal
                            db_session = SessionLocal()
                            content = db_session.query(Content).get(content_id)
                            if content:
                                task_info['document_filename'] = content.filename
                                task_info['document_type'] = content.content_type
                                task_info['document_size'] = content.size
                            db_session.close()
                        except Exception as e:
                            logger.debug(f"Failed to look up content {content_id}: {e}")
                    
                    # Look up ecosystem name
                    if ecosystem_id and not task_info.get('ecosystem_name'):
                        try:
                            from modules.models import Ecosystem
                            from modules.database import SessionLocal
                            db_session = SessionLocal()
                            ecosystem = db_session.query(Ecosystem).get(ecosystem_id)
                            if ecosystem:
                                task_info['ecosystem_name'] = ecosystem.name
                            db_session.close()
                        except Exception as e:
                            logger.debug(f"Failed to look up ecosystem {ecosystem_id}: {e}")
                    
                    # Build a detailed description
                    doc_name = task_info.get('document_filename', f'Document #{content_id}')
                    chunks = task_info.get('chunk_count', 0)
                    if chunks:
                        task_info['task_description'] = f"Summarizing: {doc_name} ({chunks} chunks)"
                    else:
                        task_info['task_description'] = f"Summarizing: {doc_name}"
                
                # Special handling for summarize_conversation tasks
                elif short_task_name == 'summarize_conversation':
                    conversation_id = task_kwargs.get('conversation_id')
                    ecosystem_id = task_kwargs.get('ecosystem_id')
                    
                    if conversation_id:
                        task_info['conversation_id'] = conversation_id
                    if ecosystem_id:
                        task_info['ecosystem_id'] = ecosystem_id
                        # Look up ecosystem name
                        if not task_info.get('ecosystem_name'):
                            try:
                                from modules.models import Ecosystem
                                from modules.database import SessionLocal
                                db_session = SessionLocal()
                                ecosystem = db_session.query(Ecosystem).get(ecosystem_id)
                                if ecosystem:
                                    task_info['ecosystem_name'] = ecosystem.name
                                db_session.close()
                            except Exception as e:
                                logger.debug(f"Failed to look up ecosystem {ecosystem_id}: {e}")
                    
                    task_info['task_description'] = f"Summarizing Conversation #{conversation_id}"
                
                # Special handling for process_document_for_rag tasks
                elif short_task_name in ('process_document_for_rag', 'process_documents_for_rag'):
                    content_id = task_kwargs.get('content_id')
                    ecosystem_id = task_kwargs.get('ecosystem_id')
                    
                    if content_id:
                        task_info['content_id'] = content_id
                        # Look up document info
                        try:
                            from modules.models import Content
                            from modules.database import SessionLocal
                            db_session = SessionLocal()
                            content = db_session.query(Content).get(content_id)
                            if content:
                                task_info['document_filename'] = content.filename
                                task_info['document_type'] = content.content_type
                                task_info['document_size'] = content.size
                            db_session.close()
                        except Exception as e:
                            logger.debug(f"Failed to look up content {content_id}: {e}")
                    
                    if ecosystem_id:
                        task_info['ecosystem_id'] = ecosystem_id
                        if not task_info.get('ecosystem_name'):
                            try:
                                from modules.models import Ecosystem
                                from modules.database import SessionLocal
                                db_session = SessionLocal()
                                ecosystem = db_session.query(Ecosystem).get(ecosystem_id)
                                if ecosystem:
                                    task_info['ecosystem_name'] = ecosystem.name
                                db_session.close()
                            except Exception as e:
                                logger.debug(f"Failed to look up ecosystem {ecosystem_id}: {e}")
                    
                    doc_name = task_info.get('document_filename', f'Document #{content_id}')
                    task_info['task_description'] = f"RAG Processing: {doc_name}"
                
                # If no Task record found, try to provide useful fallback info
                if not task_info.get('task_description'):
                    # Generate a human-readable description from Celery task name
                    task_info['task_description'] = _get_friendly_task_name(celery_task_name, task_args, task_kwargs)
                
                current_tasks.append(task_info)
            
            # Get queued tasks (reserved for this worker)
            queued_tasks = len(reserved_tasks.get(worker_name, []))
            
            # Extract worker identity info from name (format: "celery@hostname" or "worker-1@hostname")
            worker_short_name = worker_name.split('@')[0] if '@' in worker_name else worker_name
            worker_host = worker_name.split('@')[1] if '@' in worker_name else 'unknown'
            
            # Get broker info for queue routing
            broker_info = worker_stats.get('broker', {})
            
            # Get uptime from clock
            clock = worker_stats.get('clock', 0)
            
            worker_activity[worker_name] = {
                # Identity
                'worker_short_name': worker_short_name,
                'worker_host': worker_host,
                'pid': worker_stats.get('pid'),
                'clock': clock,
                # Capacity
                'concurrency': pool_info.get('max-concurrency', 4),
                'pool_type': pool_info.get('implementation', 'unknown'),
                'prefetch_count': worker_stats.get('prefetch_count', 1),
                # Current state
                'current_tasks_count': len(current_tasks),
                'current_tasks': current_tasks[:5],  # Limit to 5 for brevity
                'queued_tasks_count': queued_tasks,
                # Stats
                'pool_writes': pool_info.get('writes', 0),
                'total_completed': worker_stats.get('total', {}).get('celery.tasks.successful', 0),
                'total_failed': worker_stats.get('total', {}).get('celery.tasks.failed', 0),
                # Connection info
                'broker_transport': broker_info.get('transport', 'unknown'),
                'broker_hostname': broker_info.get('hostname', 'unknown'),
            }
        
        return {
            "workers": worker_activity,
            "count": len(worker_activity)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting worker activity: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get worker activity")


@router.get("/celery/queues")
async def get_queue_info(
    user: User = Depends(current_active_user)
):
    """
    Get queue depth information for all priority queues.
    
    Returns:
        Queue depths and task distribution
    """
    try:
        from modules.celery_app import celery_app
        inspector = celery_app.control.inspect()
        
        # Get reserved (queued) tasks
        reserved = inspector.reserved() or {}
        
        # Count tasks by queue
        queue_info = {
            'high_priority': {'count': 0, 'workers': []},
            'default': {'count': 0, 'workers': []},
            'low_priority': {'count': 0, 'workers': []}
        }
        
        for worker_name, tasks in reserved.items():
            worker_queues = {'high_priority': 0, 'default': 0, 'low_priority': 0}
            
            for task in tasks:
                routing_key = task.get('delivery_info', {}).get('routing_key', '')
                if 'high_priority' in routing_key:
                    queue_info['high_priority']['count'] += 1
                    worker_queues['high_priority'] += 1
                elif 'low_priority' in routing_key:
                    queue_info['low_priority']['count'] += 1
                    worker_queues['low_priority'] += 1
                else:
                    queue_info['default']['count'] += 1
                    worker_queues['default'] += 1
            
            # Add worker info to each queue
            for queue_name, count in worker_queues.items():
                if count > 0:
                    queue_info[queue_name]['workers'].append({
                        'worker': worker_name,
                        'queued': count
                    })
        
        return queue_info
        
    except Exception as e:
        logger.error(f"Error getting queue info: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get queue info")


@router.get("/celery/event-counts")
async def get_event_counts(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    time_window: int = 3600,  # Last hour by default
    ecosystem_id: Optional[int] = None,
):
    """
    Get counts for monitoring page event filter buttons.
    
    This endpoint provides real-time counts for:
    - Tasks (active + recent Celery tasks)
    - Workflows (recent workflow executions)
    - Agents (recent agent conversations)
    - Task Errors (failed tasks)
    - Log Errors (error/critical logs)
    
    Security:
    - Regular users: See counts for their ecosystems only
    - Superusers: See platform-wide counts
    
    Query Parameters:
    - time_window: Time window in seconds (default: 3600 = last hour)
    
    Returns:
        Dictionary with counts for each event type
    """
    try:
        user_ecosystem_ids = _get_user_ecosystem_ids(user, db)
        is_superuser = user.is_superuser

        # Optional ecosystem scoping (used by ecosystem-specific monitoring pages).
        if ecosystem_id is not None:
            if not is_superuser and ecosystem_id not in user_ecosystem_ids:
                raise HTTPException(status_code=403, detail="Access denied: Cannot query other ecosystems")
        
        # Import for time filtering
        from time import time as current_time
        from datetime import datetime, timedelta
        
        current_timestamp = current_time()
        cutoff_timestamp = current_timestamp - time_window
        cutoff_datetime = datetime.now(timezone.utc) - timedelta(seconds=time_window)
        
        # 1. Count Tasks (Flower best-effort; DB fallback when Flower is unavailable)
        tasks_data = None
        flower_error_detail = None
        try:
            tasks_data = await _call_flower_api("/tasks")
        except HTTPException as e:
            tasks_data = None
            flower_error_detail = getattr(e, "detail", None)
            logger.warning("Flower unavailable for /tasks in get_event_counts; using DB fallback. detail=%s", flower_error_detail)
        task_count = 0
        task_error_count = 0

        if isinstance(tasks_data, dict):
            for task_id, task_data in tasks_data.items():
                # Check ecosystem access
                if not _filter_task_by_ecosystem(task_data, user_ecosystem_ids, is_superuser):
                    continue

                # Optional ecosystem filter (applied after access control)
                if ecosystem_id is not None:
                    kwargs = _parse_kwargs(task_data.get("kwargs", {}))
                    if safe_int(kwargs.get("ecosystem_id")) != ecosystem_id:
                        continue
                
                # Time filter
                task_time = (
                    task_data.get('succeeded') or 
                    task_data.get('failed') or
                    task_data.get('started') or 
                    task_data.get('received') or 
                    current_timestamp
                )
                
                if task_time < cutoff_timestamp:
                    continue
                
                task_count += 1
                
                # Count errors
                if task_data.get('state') == 'FAILURE':
                    task_error_count += 1
        else:
            # DB fallback: use Task table activity as a coarse "task events" signal.
            try:
                from modules.models import Task as DbTask
                q = db.query(DbTask).filter(DbTask.updated_at >= cutoff_datetime)
                if ecosystem_id is not None:
                    q = q.filter(DbTask.ecosystem_id == ecosystem_id)
                rows = q.order_by(DbTask.updated_at.desc()).limit(5000).all()
                for t in rows:
                    eco = getattr(t, "ecosystem_id", None)
                    if not is_superuser and eco is not None and eco not in user_ecosystem_ids:
                        continue
                    task_count += 1
                    if str(getattr(t, "status", "") or "").lower() == "failed":
                        task_error_count += 1
            except Exception as e:
                logger.error("DB fallback failed in get_event_counts: %s", e, exc_info=True)
        
        # 2. Count Workflow runs (from database)
        from modules.models import WorkflowExecution
        
        workflow_query = db.query(WorkflowExecution).filter(WorkflowExecution.started_at >= cutoff_datetime)
        
        # Filter by ecosystem access
        if ecosystem_id is not None:
            workflow_query = workflow_query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)
        elif not is_superuser:
            workflow_query = workflow_query.filter(WorkflowExecution.ecosystem_id.in_(user_ecosystem_ids))
        
        workflow_count = workflow_query.count()
        
        # 3. Count Agent Conversations (from database)
        from modules.models import Conversation
        
        agent_query = db.query(Conversation).filter(
            Conversation.created_at >= cutoff_datetime
        )
        
        # Filter by ecosystem access
        if ecosystem_id is not None:
            agent_query = agent_query.filter(Conversation.ecosystem_id == ecosystem_id)
        elif not is_superuser:
            agent_query = agent_query.filter(Conversation.ecosystem_id.in_(user_ecosystem_ids))
        
        agent_count = agent_query.count()
        
        # 4. Count Log Errors and Warnings (from database)
        from modules.models import LogEntry
        
        # Log levels: 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL
        # Base filter for time and ecosystem
        log_base_filters = [LogEntry.timestamp >= cutoff_datetime]
        if ecosystem_id is not None:
            log_base_filters.append(LogEntry.ecosystem_id == ecosystem_id)
        elif not is_superuser and user_ecosystem_ids:
            log_base_filters.append(LogEntry.ecosystem_id.in_(user_ecosystem_ids))
        
        # Count actual ERRORS (40) and CRITICAL (50) - matches Logging Dashboard
        log_error_count = db.query(LogEntry).filter(
            *log_base_filters,
            LogEntry.level.in_([40, 50])  # ERROR, CRITICAL only
        ).count()
        
        # Count WARNINGS (30) separately for clarity
        log_warning_count = db.query(LogEntry).filter(
            *log_base_filters,
            LogEntry.level == 30  # WARNING only
        ).count()
        
        # 5. Count Social Posts (from database)
        from modules.models import SocialPost
        
        social_base_filters = [SocialPost.created_at >= cutoff_datetime]
        if ecosystem_id is not None:
            social_base_filters.append(SocialPost.ecosystem_id == ecosystem_id)
        elif not is_superuser and user_ecosystem_ids:
            social_base_filters.append(SocialPost.ecosystem_id.in_(user_ecosystem_ids))
        
        social_count = db.query(SocialPost).filter(*social_base_filters).count()
        
        # 6. All Events = sum of everything
        all_events_count = task_count + workflow_count + agent_count + social_count
        
        return {
            "time_window_seconds": time_window,
            "all_events": all_events_count,
            "tasks": task_count,
            "workflows": workflow_count,
            "agents": agent_count,
            "social": social_count,  # Social posts count
            "task_errors": task_error_count,
            "log_errors": log_error_count,  # Now only ERROR+CRITICAL (matches Logging Dashboard)
            "log_warnings": log_warning_count,  # Separate count for warnings
            "is_superuser": is_superuser,
            "flower_available": tasks_data is not None,
            "flower_error": flower_error_detail,
            "data_source": "flower" if tasks_data is not None else "db_fallback",
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting event counts: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get event counts")


@router.get("/memory-extraction/diagnostics")
async def get_memory_extraction_diagnostics(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get diagnostics for the memory extraction system.

    Shows:
    - Extraction status breakdown (pending/extracting/completed/failed)
    - Ecosystems with missing text_generation model config
    - Recent extraction errors
    - Total memories created

    Helps identify why extraction may be silently failing.
    """
    try:
        from modules.models import (
            MemoryExtractionTracking,
            AgentMemory,
            Ecosystem,
        )
        from modules.cascading_config import CascadingConfigManager
        from sqlalchemy import func

        # 1. Get extraction status breakdown
        status_counts = db.query(
            MemoryExtractionTracking.extraction_status,
            func.count(MemoryExtractionTracking.id)
        ).group_by(
            MemoryExtractionTracking.extraction_status
        ).all()

        status_breakdown = {status: count for status, count in status_counts}

        # 2. Get extraction with high message counts but not being processed
        stale_extractions = db.query(
            MemoryExtractionTracking.ecosystem_id,
            MemoryExtractionTracking.extraction_status,
            MemoryExtractionTracking.messages_since_extraction,
            MemoryExtractionTracking.error_count,
            MemoryExtractionTracking.last_error,
        ).filter(
            MemoryExtractionTracking.messages_since_extraction >= 3,
            MemoryExtractionTracking.extraction_status == "pending"
        ).order_by(
            MemoryExtractionTracking.messages_since_extraction.desc()
        ).limit(10).all()

        # 3. Get recent failed extractions with errors
        failed_extractions = db.query(
            MemoryExtractionTracking.ecosystem_id,
            MemoryExtractionTracking.conversation_id,
            MemoryExtractionTracking.error_count,
            MemoryExtractionTracking.last_error,
            MemoryExtractionTracking.updated_at,
        ).filter(
            MemoryExtractionTracking.extraction_status == "failed"
        ).order_by(
            MemoryExtractionTracking.updated_at.desc()
        ).limit(10).all()

        # 4. Check model configuration for each ecosystem
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        config_manager = CascadingConfigManager(db)

        ecosystems_missing_model = []
        ecosystem_configs = []

        for eco in ecosystems:
            try:
                model_config = config_manager.get_default_model_config(
                    ecosystem_id=eco.id,
                    capability="text_generation"
                )
                has_config = model_config is not None and model_config.get("provider") and model_config.get("model")

                eco_info = {
                    "id": eco.id,
                    "name": eco.name,
                    "has_text_generation_model": has_config,
                    "provider": model_config.get("provider") if model_config else None,
                    "model": model_config.get("model") if model_config else None,
                }
                ecosystem_configs.append(eco_info)

                if not has_config:
                    ecosystems_missing_model.append(eco.name)

            except Exception as e:
                ecosystems_missing_model.append(f"{eco.name} (error: {str(e)[:50]})")
                ecosystem_configs.append({
                    "id": eco.id,
                    "name": eco.name,
                    "has_text_generation_model": False,
                    "error": str(e)[:100],
                })

        # 5. Get total memory counts
        total_memories = db.query(func.count(AgentMemory.id)).scalar() or 0

        memories_by_ecosystem = db.query(
            AgentMemory.ecosystem_id,
            func.count(AgentMemory.id)
        ).group_by(
            AgentMemory.ecosystem_id
        ).all()

        memories_breakdown = {eco_id: count for eco_id, count in memories_by_ecosystem}

        # 6. Get extraction counts by ecosystem
        extractions_by_ecosystem = db.query(
            MemoryExtractionTracking.ecosystem_id,
            MemoryExtractionTracking.extraction_status,
            func.count(MemoryExtractionTracking.id)
        ).group_by(
            MemoryExtractionTracking.ecosystem_id,
            MemoryExtractionTracking.extraction_status
        ).all()

        eco_extraction_stats = {}
        for eco_id, status, count in extractions_by_ecosystem:
            if eco_id not in eco_extraction_stats:
                eco_extraction_stats[eco_id] = {}
            eco_extraction_stats[eco_id][status] = count

        # Build response
        return {
            "success": True,
            "summary": {
                "total_extractions": sum(status_breakdown.values()),
                "pending": status_breakdown.get("pending", 0),
                "extracting": status_breakdown.get("extracting", 0),
                "completed": status_breakdown.get("completed", 0),
                "failed": status_breakdown.get("failed", 0),
                "total_memories": total_memories,
                "ecosystems_missing_model_config": len(ecosystems_missing_model),
            },
            "issues": {
                "ecosystems_without_text_generation_model": ecosystems_missing_model,
                "stale_pending_extractions": [
                    {
                        "ecosystem_id": r.ecosystem_id,
                        "status": r.extraction_status,
                        "messages_waiting": r.messages_since_extraction,
                        "error_count": r.error_count,
                        "last_error": r.last_error[:200] if r.last_error else None,
                    }
                    for r in stale_extractions
                ],
                "recent_failures": [
                    {
                        "ecosystem_id": r.ecosystem_id,
                        "conversation_id": r.conversation_id,
                        "error_count": r.error_count,
                        "last_error": r.last_error[:200] if r.last_error else None,
                        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                    }
                    for r in failed_extractions
                ],
            },
            "ecosystem_details": [
                {
                    **eco_info,
                    "memories_count": memories_breakdown.get(eco_info["id"], 0),
                    "extraction_stats": eco_extraction_stats.get(eco_info["id"], {}),
                }
                for eco_info in ecosystem_configs
            ],
        }

    except Exception as e:
        logger.error(f"Error getting memory extraction diagnostics: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get memory extraction diagnostics"
        )

