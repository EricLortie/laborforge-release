"""
MCP Celery Tasks

Celery task wrappers for MCP async tool execution.
Enables long-running tools to execute in background workers.

Usage:
    # In tool execution
    from modules.mcp.tasks.celery_tasks import execute_tool_async

    celery_task = execute_tool_async.delay(
        task_id="mcp-task-123",
        server_name="analytics",
        tool_name="analyze_document",
        arguments={"document_id": 456},
        ecosystem_id=1,
    )
"""

import logging
from typing import Dict, Any, Optional

from modules.database import SessionLocal
from modules.mcp.client_manager import get_mcp_client_manager
from modules.mcp.server_resolution import resolve_mcp_server_instance

logger = logging.getLogger(__name__)


def _get_celery_app():
    """Get Celery app, lazy import to avoid circular dependencies."""
    from modules.celery_app import celery_app as celery_application
    return celery_application


def _get_task_manager():
    """Get task manager, lazy import."""
    from modules.mcp.tasks.manager import get_task_manager
    return get_task_manager()


# Register Celery task
celery_app = _get_celery_app()


async def _execute_tool_async_impl(
    *,
    celery_request_id: Optional[str],
    task_id: str,
    server_name: str,
    tool_name: str,
    arguments: Dict[str, Any],
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Shared async implementation used by the Celery task and unit tests."""
    from modules.mcp.tasks.manager import get_task_manager

    task_manager = get_task_manager()

    task = await task_manager.get_task(task_id)
    if task and celery_request_id:
        task.celery_task_id = celery_request_id
        persist_task = getattr(task_manager, "_persist_task", None)
        if persist_task is not None:
            await persist_task(task)

    try:
        db = SessionLocal()
        try:
            server_instance = resolve_mcp_server_instance(
                db,
                server_name=server_name,
                ecosystem_id=ecosystem_id,
            )
        finally:
            db.close()

        client_manager = get_mcp_client_manager()
        result = await client_manager.call_tool(
            server_id=int(server_instance.id),
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            user_id=user_id,
            conversation_id=conversation_id,
            user_initiated=False,
        )

        if isinstance(result, dict) and result.get("success") is False:
            raise RuntimeError(result.get("error", "Unknown MCP error"))

        await task_manager.complete_task(
            task_id=task_id,
            result=result,
        )
        return result

    except Exception as e:
        logger.exception("Error executing async tool %s: %s", tool_name, e)
        await task_manager.fail_task(
            task_id=task_id,
            error={
                "message": str(e),
                "type": type(e).__name__,
            }
        )
        raise


@celery_app.task(
    bind=True,
    name="mcp.execute_tool_async",
    queue="default",
    max_retries=3,
    soft_time_limit=300,  # 5 minutes soft limit
    time_limit=600,  # 10 minutes hard limit
)
def execute_tool_async(
    self,
    task_id: str,
    server_name: str,
    tool_name: str,
    arguments: Dict[str, Any],
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Execute an MCP tool asynchronously in a Celery worker.

    Args:
        task_id: MCP task ID for tracking
        server_name: Name of the MCP server
        tool_name: Name of the tool to execute
        arguments: Tool arguments
        ecosystem_id: Ecosystem context
        agent_id: Agent context
        user_id: User context
        conversation_id: Conversation context

    Returns:
        Tool execution result
    """
    import asyncio
    from modules.mcp.tasks.manager import get_task_manager
    logger.info("Executing async tool %s on %s, task %s...", tool_name, server_name, task_id[:12])

    # Get or create event loop
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    return loop.run_until_complete(
        _execute_tool_async_impl(
            celery_request_id=getattr(self.request, "id", None),
            task_id=task_id,
            server_name=server_name,
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            user_id=user_id,
            conversation_id=conversation_id,
        )
    )


@celery_app.task(
    name="mcp.cleanup_expired_tasks",
    queue="low_priority",
)
def cleanup_expired_tasks() -> Dict[str, Any]:
    """
    Periodic task to clean up expired MCP tasks.

    Should be scheduled via Celery Beat.
    """
    import asyncio

    logger.info("Running MCP task cleanup")

    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    async def _cleanup():
        manager = _get_task_manager()
        count = await manager.cleanup_expired()
        return {"cleaned_up": count}

    return loop.run_until_complete(_cleanup())


def submit_tool_for_async_execution(
    task_id: str,
    server_name: str,
    tool_name: str,
    arguments: Dict[str, Any],
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    priority: str = "default",
) -> str:
    """
    Submit a tool for async execution via Celery.

    Args:
        task_id: MCP task ID for tracking
        server_name: Name of the MCP server
        tool_name: Name of the tool to execute
        arguments: Tool arguments
        ecosystem_id: Ecosystem context
        agent_id: Agent context
        user_id: User context
        conversation_id: Conversation context
        priority: Queue priority (high_priority, default, low_priority)

    Returns:
        Celery task ID
    """
    # Map priority to queue
    queue_map = {
        "high": "high_priority",
        "high_priority": "high_priority",
        "default": "default",
        "low": "low_priority",
        "low_priority": "low_priority",
    }
    queue = queue_map.get(priority, "default")

    # Submit to Celery
    celery_task = execute_tool_async.apply_async(
        args=[],
        kwargs={
            "task_id": task_id,
            "server_name": server_name,
            "tool_name": tool_name,
            "arguments": arguments,
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "user_id": user_id,
            "conversation_id": conversation_id,
        },
        queue=queue,
    )

    logger.info(
        "Submitted async tool execution: task=%s..., celery_id=%s, queue=%s",
        task_id[:12],
        celery_task.id,
        queue,
    )

    return celery_task.id
