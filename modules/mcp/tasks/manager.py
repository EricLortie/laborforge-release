"""
MCP Task Manager

Manages task lifecycle for MCP 2025-11-25 Tasks primitive.
Integrates with Celery for background execution.

Features:
- Task creation and tracking
- Progress updates
- Task result retrieval
- Task cancellation
- Celery integration for async execution
"""

import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List, Callable, Awaitable

from modules.mcp.tasks.models import MCPTaskInfo, MCPTaskState, TaskProgress, TaskListResponse

logger = logging.getLogger(__name__)

# Default task TTL (10 minutes)
DEFAULT_TASK_TTL_SECONDS = 600

# Redis key prefix for tasks
TASK_KEY_PREFIX = "mcp:task:"


class TaskManager:
    """
    Manages MCP task lifecycle with Redis persistence and Celery integration.

    Provides:
    - Task creation with TTL
    - Progress tracking and updates
    - Result retrieval (blocking and non-blocking)
    - Task cancellation
    - Cleanup of expired tasks

    Usage:
        manager = TaskManager.get_default()

        # Create task for async execution
        task = await manager.create_task(
            session_id="session-123",
            tool_name="analyze",
            arguments={"data": "..."},
            ttl=600,
        )

        # Update progress
        await manager.update_progress(task.task_id, 0.5, "Halfway done")

        # Complete task
        await manager.complete_task(
            task.task_id,
            result={"analysis": "..."},
            structured_content={"score": 0.95}
        )

        # Client retrieves result
        result = await manager.get_result(task.task_id, block=True, timeout=30)
    """

    def __init__(self, redis_client=None, db_session_factory=None):
        """
        Initialize task manager.

        Args:
            redis_client: Redis client for task state caching
            db_session_factory: SQLAlchemy session factory for persistence
        """
        self._redis = redis_client
        self._db_session_factory = db_session_factory

        # In-memory fallback for testing
        self._memory_tasks: Dict[str, MCPTaskInfo] = {}

        # Progress callbacks
        self._progress_callbacks: Dict[str, List[Callable[[TaskProgress], Awaitable[None]]]] = {}

    @classmethod
    def get_default(cls) -> "TaskManager":
        """Get default task manager with Redis and DB connections."""
        try:
            from modules.cache_manager import get_redis_client
            from modules.database import SessionLocal
            redis_client = get_redis_client()
            return cls(redis_client=redis_client, db_session_factory=SessionLocal)
        except Exception as e:
            logger.warning(f"Failed to initialize task manager with Redis: {e}")
            return cls(redis_client=None)

    def _generate_task_id(self) -> str:
        """Generate a unique task ID."""
        return f"task_{secrets.token_urlsafe(24)}"

    async def create_task(
        self,
        session_id: Optional[str],
        tool_name: str,
        arguments: Dict[str, Any],
        ttl: int = DEFAULT_TASK_TTL_SECONDS,
    ) -> MCPTaskInfo:
        """
        Create a new task for async execution.

        Args:
            session_id: Associated session ID
            tool_name: Name of the tool being executed
            arguments: Tool arguments
            ttl: Task time-to-live in seconds

        Returns:
            MCPTaskInfo for the new task
        """
        now = datetime.now(timezone.utc)

        task = MCPTaskInfo(
            task_id=self._generate_task_id(),
            session_id=session_id,
            tool_name=tool_name,
            arguments=arguments,
            state=MCPTaskState.WORKING,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )

        await self._persist_task(task)

        logger.info(f"Created task {task.task_id[:12]}... for tool {tool_name}")

        return task

    async def get_task(self, task_id: str) -> Optional[MCPTaskInfo]:
        """
        Get a task by ID.

        Args:
            task_id: Task ID

        Returns:
            MCPTaskInfo if found, None otherwise
        """
        # Check Redis first
        if self._redis:
            try:
                key = f"{TASK_KEY_PREFIX}{task_id}"
                data = self._redis.get(key)
                if data:
                    task = MCPTaskInfo.from_dict(json.loads(data))
                    if not task.is_expired():
                        return task
            except Exception as e:
                logger.error(f"Redis error getting task: {e}")

        # Fallback to memory
        task = self._memory_tasks.get(task_id)
        if task and not task.is_expired():
            return task

        # Check database
        if self._db_session_factory:
            try:
                from modules.models import MCPTask
                db = self._db_session_factory()
                try:
                    db_task = db.query(MCPTask).filter(
                        MCPTask.task_id == task_id
                    ).first()
                    if db_task:
                        return self._db_task_to_info(db_task)
                finally:
                    db.close()
            except Exception as e:
                logger.error(f"Database error getting task: {e}")

        return None

    async def update_progress(
        self,
        task_id: str,
        progress: float,
        message: Optional[str] = None,
    ) -> bool:
        """
        Update task progress.

        Args:
            task_id: Task ID
            progress: Progress value (0.0 to 1.0)
            message: Optional status message

        Returns:
            True if task was updated, False if not found
        """
        task = await self.get_task(task_id)
        if not task:
            return False

        if task.is_terminal():
            logger.warning(f"Cannot update progress of terminal task {task_id}")
            return False

        task.progress = max(0.0, min(1.0, progress))
        task.message = message
        task.updated_at = datetime.now(timezone.utc)

        await self._persist_task(task)

        # Notify progress callbacks
        progress_update = TaskProgress(
            task_id=task_id,
            progress=task.progress,
            message=message,
        )
        await self._notify_progress(progress_update)

        return True

    async def complete_task(
        self,
        task_id: str,
        result: Optional[Dict[str, Any]] = None,
        structured_content: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Mark a task as completed.

        Args:
            task_id: Task ID
            result: Task result
            structured_content: Structured output matching outputSchema

        Returns:
            True if task was completed, False if not found
        """
        task = await self.get_task(task_id)
        if not task:
            return False

        if task.is_terminal():
            logger.warning(f"Cannot complete already terminal task {task_id}")
            return False

        task.state = MCPTaskState.COMPLETED
        task.progress = 1.0
        task.result = result
        task.structured_content = structured_content
        task.updated_at = datetime.now(timezone.utc)
        task.completed_at = datetime.now(timezone.utc)

        await self._persist_task(task)

        logger.info(f"Task {task_id[:12]}... completed")

        return True

    async def fail_task(
        self,
        task_id: str,
        error: Dict[str, Any],
    ) -> bool:
        """
        Mark a task as failed.

        Args:
            task_id: Task ID
            error: Error details

        Returns:
            True if task was failed, False if not found
        """
        task = await self.get_task(task_id)
        if not task:
            return False

        if task.is_terminal():
            logger.warning(f"Cannot fail already terminal task {task_id}")
            return False

        task.state = MCPTaskState.FAILED
        task.error = error
        task.updated_at = datetime.now(timezone.utc)
        task.completed_at = datetime.now(timezone.utc)

        await self._persist_task(task)

        logger.warning(f"Task {task_id[:12]}... failed: {error.get('message', 'Unknown error')}")

        return True

    async def cancel_task(self, task_id: str) -> bool:
        """
        Cancel a task.

        Args:
            task_id: Task ID

        Returns:
            True if task was cancelled, False if not found or already terminal
        """
        task = await self.get_task(task_id)
        if not task:
            return False

        if task.is_terminal():
            logger.warning(f"Cannot cancel already terminal task {task_id}")
            return False

        task.state = MCPTaskState.CANCELLED
        task.updated_at = datetime.now(timezone.utc)
        task.completed_at = datetime.now(timezone.utc)

        await self._persist_task(task)

        # Cancel Celery task if running
        if task.celery_task_id:
            try:
                from modules.celery_app import celery_app
                celery_app.control.revoke(task.celery_task_id, terminate=True)
            except Exception as e:
                logger.error(f"Failed to revoke Celery task: {e}")

        logger.info(f"Task {task_id[:12]}... cancelled")

        return True

    async def require_input(
        self,
        task_id: str,
        message: Optional[str] = None,
    ) -> bool:
        """
        Mark a task as requiring user input.

        Args:
            task_id: Task ID
            message: Message describing what input is needed

        Returns:
            True if task was updated, False if not found
        """
        task = await self.get_task(task_id)
        if not task:
            return False

        if task.is_terminal():
            return False

        task.state = MCPTaskState.INPUT_REQUIRED
        task.message = message
        task.updated_at = datetime.now(timezone.utc)

        await self._persist_task(task)

        return True

    async def get_result(
        self,
        task_id: str,
        block: bool = True,
        timeout: float = 30.0,
    ) -> Optional[Dict[str, Any]]:
        """
        Get the result of a task.

        Args:
            task_id: Task ID
            block: Whether to block until completion
            timeout: Maximum time to wait in seconds

        Returns:
            Task result response or None if not found/timed out
        """
        import asyncio

        start_time = datetime.now(timezone.utc)
        poll_interval = 0.5  # 500ms

        while True:
            task = await self.get_task(task_id)
            if not task:
                return None

            if task.is_terminal():
                return task.to_result_response()

            if not block:
                # Return current state for non-blocking
                return task.to_dict()

            # Check timeout
            elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
            if elapsed >= timeout:
                return None

            # Wait before polling again
            await asyncio.sleep(poll_interval)

    async def list_tasks(
        self,
        session_id: Optional[str] = None,
        state: Optional[MCPTaskState] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> TaskListResponse:
        """
        List tasks with optional filtering.

        Args:
            session_id: Filter by session ID
            state: Filter by state
            limit: Maximum tasks to return
            cursor: Pagination cursor

        Returns:
            TaskListResponse with matching tasks
        """
        tasks = []

        # Get from memory (simple implementation)
        for task in self._memory_tasks.values():
            if task.is_expired():
                continue
            if session_id and task.session_id != session_id:
                continue
            if state and task.state != state:
                continue
            tasks.append(task)

        # Sort by created_at descending
        tasks.sort(key=lambda t: t.created_at, reverse=True)

        # Apply limit
        total = len(tasks)
        tasks = tasks[:limit]

        return TaskListResponse(
            tasks=tasks,
            total=total,
        )

    async def _persist_task(self, task: MCPTaskInfo) -> None:
        """Persist task to Redis and database."""
        # Calculate TTL
        if task.expires_at:
            ttl = int((task.expires_at - datetime.now(timezone.utc)).total_seconds())
            if ttl <= 0:
                ttl = 60  # Minimum 60 seconds for cleanup
        else:
            ttl = DEFAULT_TASK_TTL_SECONDS

        # Save to Redis
        if self._redis:
            try:
                key = f"{TASK_KEY_PREFIX}{task.task_id}"
                self._redis.setex(key, ttl, json.dumps(task.to_full_dict()))
            except Exception as e:
                logger.error(f"Redis error persisting task: {e}")

        # Always keep in memory
        self._memory_tasks[task.task_id] = task

        # Persist to database
        if self._db_session_factory and task.is_terminal():
            try:
                from modules.models import MCPTask
                db = self._db_session_factory()
                try:
                    db_task = db.query(MCPTask).filter(
                        MCPTask.task_id == task.task_id
                    ).first()

                    if db_task:
                        # Update existing
                        db_task.state = task.state.value
                        db_task.progress = task.progress
                        db_task.message = task.message
                        db_task.result = task.result
                        db_task.structured_content = task.structured_content
                        db_task.error = task.error
                        db_task.completed_at = task.completed_at
                    else:
                        # Create new
                        db_task = MCPTask(
                            task_id=task.task_id,
                            session_id=task.session_id,
                            tool_name=task.tool_name,
                            arguments=task.arguments,
                            state=task.state.value,
                            progress=task.progress,
                            message=task.message,
                            result=task.result,
                            structured_content=task.structured_content,
                            error=task.error,
                            celery_task_id=task.celery_task_id,
                            expires_at=task.expires_at,
                            completed_at=task.completed_at,
                        )
                        db.add(db_task)

                    db.commit()
                finally:
                    db.close()
            except Exception as e:
                logger.error(f"Database error persisting task: {e}")

    def _db_task_to_info(self, db_task) -> MCPTaskInfo:
        """Convert database task to MCPTaskInfo."""
        return MCPTaskInfo(
            task_id=db_task.task_id,
            session_id=db_task.session_id,
            tool_name=db_task.tool_name,
            arguments=db_task.arguments or {},
            state=MCPTaskState(db_task.state),
            progress=db_task.progress,
            message=db_task.message,
            result=db_task.result,
            structured_content=db_task.structured_content,
            error=db_task.error,
            celery_task_id=db_task.celery_task_id,
            created_at=db_task.created_at,
            updated_at=db_task.updated_at,
            expires_at=db_task.expires_at,
            completed_at=db_task.completed_at,
        )

    async def _notify_progress(self, progress: TaskProgress) -> None:
        """Notify progress callbacks."""
        callbacks = self._progress_callbacks.get(progress.task_id, [])
        for callback in callbacks:
            try:
                await callback(progress)
            except Exception as e:
                logger.error(f"Error in progress callback: {e}")

    def subscribe_progress(
        self,
        task_id: str,
        callback: Callable[[TaskProgress], Awaitable[None]],
    ) -> Callable[[], None]:
        """
        Subscribe to progress updates for a task.

        Args:
            task_id: Task ID
            callback: Async function to call with progress updates

        Returns:
            Unsubscribe function
        """
        if task_id not in self._progress_callbacks:
            self._progress_callbacks[task_id] = []
        self._progress_callbacks[task_id].append(callback)

        def unsubscribe():
            if task_id in self._progress_callbacks:
                if callback in self._progress_callbacks[task_id]:
                    self._progress_callbacks[task_id].remove(callback)

        return unsubscribe

    async def cleanup_expired(self) -> int:
        """
        Clean up expired tasks from memory.

        Returns:
            Number of tasks cleaned up
        """
        expired = []
        for task_id, task in self._memory_tasks.items():
            if task.is_expired():
                expired.append(task_id)

        for task_id in expired:
            del self._memory_tasks[task_id]
            if task_id in self._progress_callbacks:
                del self._progress_callbacks[task_id]

        if expired:
            logger.info(f"Cleaned up {len(expired)} expired tasks")

        return len(expired)

    def stats(self) -> Dict[str, Any]:
        """Get task manager statistics."""
        by_state = {}
        for task in self._memory_tasks.values():
            state = task.state.value
            by_state[state] = by_state.get(state, 0) + 1

        return {
            "total_tasks": len(self._memory_tasks),
            "by_state": by_state,
            "redis_connected": self._redis is not None,
            "db_connected": self._db_session_factory is not None,
        }


# Singleton instance
_task_manager: Optional[TaskManager] = None


def get_task_manager() -> TaskManager:
    """Get the singleton task manager instance."""
    global _task_manager
    if _task_manager is None:
        _task_manager = TaskManager.get_default()
    return _task_manager
