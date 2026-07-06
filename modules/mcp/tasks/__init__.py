"""
MCP Tasks Package

Implements the Tasks primitive for MCP 2025-11-25 specification.
Enables long-running operations with progress tracking and async execution.

Usage:
    from modules.mcp.tasks import TaskManager, MCPTaskState

    manager = TaskManager.get_default()

    # Create a task
    task = await manager.create_task(
        session_id="session-123",
        tool_name="analyze_document",
        arguments={"document_id": 456},
        ttl=600,  # 10 minutes
    )

    # Update progress
    await manager.update_progress(task.task_id, 0.5, "Processing page 5 of 10")

    # Complete task
    await manager.complete_task(task.task_id, result={"pages_analyzed": 10})

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools
"""

from modules.mcp.tasks.models import MCPTaskState, MCPTaskInfo
from modules.mcp.tasks.manager import TaskManager, get_task_manager

__all__ = [
    "MCPTaskState",
    "MCPTaskInfo",
    "TaskManager",
    "get_task_manager",
]
