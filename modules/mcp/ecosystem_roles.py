"""
Ecosystem Role Agents - MCP Integration

This module provides utilities for ecosystem role agents (Curator, Summarizer, Ethicist, etc.)
to integrate with the MCP protocol layer for frontend visibility.

Ecosystem Role Agents are agents that perform automated functions within an ecosystem:
- Curator: Contextual artifact generation for conversations
- Summarizer: Conversation and entity summarization
- Ethicist: Ethical review of sensitive operations
- Moderator: Content moderation (future)

These differ from regular agent calls:
1. They're triggered automatically (not by user request)
2. They run in the background (async/Celery)
3. They produce system artifacts (not conversation messages)
4. They need visibility in the frontend (MCPTask bridge)

The MCPTask bridge provides:
- Progress tracking for frontend components
- Protocol-compliant visibility without exposing internal Celery details
- Consistent UX via MCPTaskProgress components

Usage:
    from modules.mcp.ecosystem_roles import create_role_agent_task, update_role_agent_progress

    # When enqueueing a role agent task:
    mcp_task_id = create_role_agent_task(
        role="curator",
        tool_name="curator_generate_artifacts",
        arguments={"conversation_id": 123},
        ttl=300,
    )

    # When executing the task:
    await update_role_agent_progress(mcp_task_id, 0.5, "Analyzing content...")
    await complete_role_agent_task(mcp_task_id, {"artifacts_created": 5})
"""

import asyncio
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


# =============================================================================
# Ecosystem Role Registry
# =============================================================================

ECOSYSTEM_ROLES = {
    "curator": {
        "tool_name": "curator_generate_artifacts",
        "description": "Contextual artifact generation",
        "default_ttl": 300,
    },
    "summarizer": {
        "tool_name": "summarizer_generate_summary",
        "description": "Entity and conversation summarization",
        "default_ttl": 600,
    },
    "ethicist": {
        "tool_name": "ethicist_review",
        "description": "Ethical review of operations",
        "default_ttl": 300,
    },
}


# =============================================================================
# MCPTask Bridge Functions
# =============================================================================

def create_role_agent_task(
    role: str,
    arguments: Dict[str, Any],
    tool_name: Optional[str] = None,
    ttl: Optional[int] = None,
) -> Optional[str]:
    """
    Create an MCPTask for an ecosystem role agent.

    This bridges the internal Task system with the MCP protocol layer,
    allowing the frontend to show progress via MCPTaskProgress components.

    Args:
        role: Role name (curator, summarizer, ethicist)
        arguments: Arguments for the task (passed to MCPTask)
        tool_name: Override tool name (defaults to role's registered tool)
        ttl: Task TTL in seconds (defaults to role's default)

    Returns:
        MCP task ID if created, None otherwise
    """
    try:
        from modules.mcp.tasks import get_task_manager

        role_config = ECOSYSTEM_ROLES.get(role, {})
        effective_tool_name = tool_name or role_config.get("tool_name", f"{role}_task")
        effective_ttl = ttl or role_config.get("default_ttl", 300)

        manager = get_task_manager()

        async def _create_task():
            return await manager.create_task(
                session_id=None,  # Role agents run without session context
                tool_name=effective_tool_name,
                arguments=arguments,
                ttl=effective_ttl,
            )

        # Use _run_async_safely to handle both sync and async contexts
        mcp_task = _run_async_safely(_create_task())

        if mcp_task:
            logger.debug(
                f"Created MCPTask {mcp_task.task_id[:12]}... for {role} role agent"
            )
            return mcp_task.task_id
        else:
            # Task creation was scheduled but not awaited (running in async context)
            logger.debug(f"MCPTask creation scheduled for {role} role agent")
            return None

    except Exception as e:
        logger.warning(f"Failed to create MCPTask for {role} role agent: {e}")
        return None


async def update_role_agent_progress(
    mcp_task_id: Optional[str],
    progress: float,
    message: str,
) -> None:
    """
    Update MCPTask progress for frontend visibility.

    Args:
        mcp_task_id: MCP task ID (None is handled gracefully)
        progress: Progress value (0.0 to 1.0)
        message: Progress message for display
    """
    if not mcp_task_id:
        return
    try:
        from modules.mcp.tasks import get_task_manager
        manager = get_task_manager()
        await manager.update_progress(mcp_task_id, progress, message)
    except Exception as e:
        logger.debug(f"Failed to update MCPTask progress: {e}")


async def complete_role_agent_task(
    mcp_task_id: Optional[str],
    result: Dict[str, Any],
) -> None:
    """
    Mark MCPTask as completed.

    Args:
        mcp_task_id: MCP task ID (None is handled gracefully)
        result: Task result dictionary
    """
    if not mcp_task_id:
        return
    try:
        from modules.mcp.tasks import get_task_manager
        manager = get_task_manager()
        await manager.complete_task(
            task_id=mcp_task_id,
            result=result,
            structured_content=result,
        )
    except Exception as e:
        logger.debug(f"Failed to complete MCPTask: {e}")


async def fail_role_agent_task(
    mcp_task_id: Optional[str],
    reason: str,
) -> None:
    """
    Mark MCPTask as failed.

    Args:
        mcp_task_id: MCP task ID (None is handled gracefully)
        reason: Failure reason
    """
    if not mcp_task_id:
        return
    try:
        from modules.mcp.tasks import get_task_manager
        manager = get_task_manager()
        await manager.fail_task(
            task_id=mcp_task_id,
            error={"message": reason, "code": -1},
        )
    except Exception as e:
        logger.debug(f"Failed to fail MCPTask: {e}")


# =============================================================================
# Sync Wrappers (for use in Celery tasks)
# =============================================================================

def _run_async_safely(coro):
    """
    Run an async coroutine safely, whether or not an event loop is already running.

    If called from within an already-running event loop (e.g., inside an async function
    that's being awaited), schedules the coroutine on that loop. Otherwise, creates
    a new loop and runs it.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No running loop - safe to create one
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()
    else:
        # Loop is already running - schedule as a task
        # Note: This returns a Future, we don't wait for it
        asyncio.ensure_future(coro, loop=loop)
        return None


def sync_update_progress(mcp_task_id: Optional[str], progress: float, message: str) -> None:
    """Sync wrapper for update_role_agent_progress."""
    if not mcp_task_id:
        return
    try:
        _run_async_safely(update_role_agent_progress(mcp_task_id, progress, message))
    except Exception as e:
        # Don't let MCP task progress updates break the main task
        logger.warning(f"Failed to update MCP task progress: {e}")


def sync_complete_task(mcp_task_id: Optional[str], result: Dict[str, Any]) -> None:
    """Sync wrapper for complete_role_agent_task."""
    if not mcp_task_id:
        return
    try:
        _run_async_safely(complete_role_agent_task(mcp_task_id, result))
    except Exception as e:
        logger.warning(f"Failed to complete MCP task: {e}")


def sync_fail_task(mcp_task_id: Optional[str], reason: str) -> None:
    """Sync wrapper for fail_role_agent_task."""
    if not mcp_task_id:
        return
    try:
        _run_async_safely(fail_role_agent_task(mcp_task_id, reason))
    except Exception as e:
        logger.warning(f"Failed to fail MCP task: {e}")
