"""
MCP Tasks Models

Data models for MCP 2025-11-25 Tasks primitive.

Task States:
- working: Task is in progress
- input_required: Task needs user input (elicitation)
- completed: Task finished successfully
- failed: Task failed with error
- cancelled: Task was cancelled by client
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, Dict, Any, List


class MCPTaskState(str, Enum):
    """Task states per MCP 2025-11-25 specification."""

    WORKING = "working"
    INPUT_REQUIRED = "input_required"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class MCPTaskInfo:
    """
    Information about an MCP task.

    Attributes:
        task_id: Unique task identifier
        session_id: Associated session ID
        tool_name: Name of the tool being executed
        arguments: Tool arguments
        state: Current task state
        progress: Progress value (0.0 to 1.0)
        message: Status message for UI display
        result: Successful completion result
        structured_content: Structured output matching outputSchema
        error: Error details if failed
        celery_task_id: Celery task ID for background execution
        created_at: When task was created
        updated_at: When task was last updated
        expires_at: When task expires
        completed_at: When task completed (if completed)
    """
    task_id: str
    session_id: Optional[str] = None
    tool_name: str = ""
    arguments: Dict[str, Any] = field(default_factory=dict)

    # State
    state: MCPTaskState = MCPTaskState.WORKING
    progress: Optional[float] = None
    message: Optional[str] = None

    # Results
    result: Optional[Dict[str, Any]] = None
    structured_content: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None

    # Celery integration
    celery_task_id: Optional[str] = None

    # Timestamps
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    def is_terminal(self) -> bool:
        """Check if task is in a terminal state."""
        return self.state in (
            MCPTaskState.COMPLETED,
            MCPTaskState.FAILED,
            MCPTaskState.CANCELLED,
        )

    def is_expired(self) -> bool:
        """Check if task has expired."""
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = {
            "taskId": self.task_id,
            "status": self.state.value,
        }

        if self.progress is not None:
            data["progress"] = self.progress
        if self.message:
            data["message"] = self.message
        if self.session_id:
            data["sessionId"] = self.session_id

        return data

    def to_full_dict(self) -> Dict[str, Any]:
        """Convert to full dictionary including internal fields."""
        return {
            "task_id": self.task_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "state": self.state.value,
            "progress": self.progress,
            "message": self.message,
            "result": self.result,
            "structured_content": self.structured_content,
            "error": self.error,
            "celery_task_id": self.celery_task_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MCPTaskInfo":
        """Create from dictionary."""
        # Parse timestamps
        for ts_field in ["created_at", "updated_at", "expires_at", "completed_at"]:
            if ts_field in data and isinstance(data[ts_field], str):
                data[ts_field] = datetime.fromisoformat(data[ts_field])

        # Parse state
        if "state" in data and isinstance(data["state"], str):
            data["state"] = MCPTaskState(data["state"])

        return cls(**data)

    def to_response(self) -> Dict[str, Any]:
        """
        Convert to MCP tools/call task response format.

        Returns format suitable for ToolCallResponse.task field.
        """
        response = {
            "taskId": self.task_id,
            "status": self.state.value,
        }

        # Add poll interval suggestion based on state
        if self.state == MCPTaskState.WORKING:
            response["pollInterval"] = 5000  # 5 seconds
        elif self.state == MCPTaskState.INPUT_REQUIRED:
            response["pollInterval"] = 30000  # 30 seconds (waiting for user)

        return response

    def to_result_response(self) -> Dict[str, Any]:
        """
        Convert to MCP tasks/result response format.

        Returns full result for completed tasks.
        """
        response = {
            "taskId": self.task_id,
            "status": self.state.value,
        }

        if self.state == MCPTaskState.COMPLETED:
            if self.result:
                response["content"] = [
                    {"type": "text", "text": str(self.result)}
                ]
            if self.structured_content:
                response["structuredContent"] = self.structured_content
        elif self.state == MCPTaskState.FAILED:
            response["error"] = self.error or {"message": "Unknown error"}
        elif self.state == MCPTaskState.CANCELLED:
            response["error"] = {"message": "Task was cancelled"}

        return response


@dataclass
class TaskProgress:
    """Progress update for a task."""
    task_id: str
    progress: float  # 0.0 to 1.0
    message: Optional[str] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_notification(self) -> Dict[str, Any]:
        """Convert to MCP notification format."""
        return {
            "method": "notifications/progress",
            "params": {
                "progressToken": self.task_id,
                "progress": self.progress,
                "message": self.message,
            }
        }


@dataclass
class TaskListResponse:
    """Response for tasks/list endpoint."""
    tasks: List[MCPTaskInfo]
    total: int
    next_cursor: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to MCP response format."""
        result = {
            "tasks": [t.to_dict() for t in self.tasks],
            "total": self.total,
        }
        if self.next_cursor:
            result["nextCursor"] = self.next_cursor
        return result
