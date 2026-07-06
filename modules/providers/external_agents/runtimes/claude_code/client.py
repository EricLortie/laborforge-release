"""
Claude Code Native Client

Communicates with Claude Code's HTTP server running in a container.
This client speaks the HTTP protocol to the Claude Code container.

The ClaudeCodeAdapter wraps this client to provide A2A compatibility.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional

import aiohttp

from modules.providers.external_agents.types import (
    A2AMessage,
    A2AMessagePart,
    A2AStreamEvent,
    A2ATask,
    A2ATaskState,
    A2AArtifact,
    ExternalAgentClient,
    ExternalAgentProviderType,
)
from modules.providers.external_agents.runtimes.claude_code.config import (
    ClaudeCodeConfig,
    get_claude_code_config,
)

logger = logging.getLogger(__name__)


@dataclass
class ClaudeCodeSession:
    """Represents a Claude Code session."""
    session_id: str
    claude_session_id: Optional[str] = None
    workspace: str = "/workspace"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "active"
    messages: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    last_activity: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ClaudeCodeResult:
    """Result from Claude Code execution."""
    success: bool
    result: str
    session_id: Optional[str] = None
    claude_session_id: Optional[str] = None
    exit_code: int = 0
    num_turns: int = 0
    total_cost_usd: Optional[float] = None
    files_modified: List[str] = field(default_factory=list)
    error: Optional[str] = None
    duration_ms: Optional[int] = None


class ClaudeCodeClient(ExternalAgentClient):
    """
    HTTP client for Claude Code container.

    Provides methods for:
    - Executing development tasks
    - Managing sessions for multi-turn conversations
    - Git operations
    - File operations
    """

    def __init__(
        self,
        config: Optional[ClaudeCodeConfig] = None,
        timeout: Optional[aiohttp.ClientTimeout] = None,
    ):
        """
        Initialize Claude Code client.

        Args:
            config: Optional configuration (defaults to global config)
            timeout: Optional HTTP timeout
        """
        self.config = config or get_claude_code_config()
        self.timeout = timeout or aiohttp.ClientTimeout(
            total=self.config.timeout_seconds,
            connect=30,
            sock_read=self.config.timeout_seconds,
        )

        self._session: Optional[aiohttp.ClientSession] = None
        self._sessions: Dict[str, ClaudeCodeSession] = {}

    @property
    def provider_type(self) -> ExternalAgentProviderType:
        return ExternalAgentProviderType.LOCAL_RUNTIME

    @property
    def provider_name(self) -> str:
        return "Claude Code"

    def _get_base_url(self) -> str:
        """Get base URL for Claude Code server."""
        return self.config.gateway_url.rstrip("/")

    async def _get_http_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self.timeout)
        return self._session

    async def close(self):
        """Close HTTP session."""
        if self._session and not self._session.closed:
            await self._session.close()

    async def health_check(self) -> bool:
        """Check if Claude Code server is healthy."""
        try:
            session = await self._get_http_session()
            async with session.get(f"{self._get_base_url()}/health") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get("status") == "healthy"
        except Exception as e:
            logger.warning(f"[ClaudeCode] Health check failed: {e}")
        return False

    async def get_version(self) -> str:
        """Get Claude Code version."""
        try:
            session = await self._get_http_session()
            async with session.get(f"{self._get_base_url()}/health") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get("version", "unknown")
        except Exception as e:
            logger.warning(f"[ClaudeCode] Failed to get version: {e}")
        return "unknown"

    async def execute(
        self,
        task: str,
        working_directory: Optional[str] = None,
        max_turns: Optional[int] = None,
        allowed_tools: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ClaudeCodeResult:
        """
        Execute a development task.

        Args:
            task: Natural language task description
            working_directory: Working directory for the task
            max_turns: Maximum conversation turns
            allowed_tools: List of allowed tools
            metadata: Additional metadata

        Returns:
            ClaudeCodeResult with execution results
        """
        start_time = datetime.now(timezone.utc)

        payload = {
            "task": task,
            "working_directory": working_directory or self.config.workspace_path,
            "max_turns": max_turns or self.config.max_turns,
            "allowed_tools": allowed_tools or self.config.allowed_tools,
            "metadata": metadata or {},
        }

        try:
            session = await self._get_http_session()
            async with session.post(
                f"{self._get_base_url()}/execute",
                json=payload,
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

                    return ClaudeCodeResult(
                        success=data.get("success", False),
                        result=data.get("result", ""),
                        session_id=data.get("session_id"),
                        claude_session_id=data.get("claude_session_id"),
                        exit_code=data.get("exit_code", 0),
                        num_turns=data.get("num_turns", 0),
                        total_cost_usd=data.get("total_cost_usd"),
                        files_modified=data.get("files_modified", []),
                        duration_ms=duration_ms,
                    )
                elif resp.status == 408:
                    return ClaudeCodeResult(
                        success=False,
                        result="",
                        error="Task timed out",
                        exit_code=-1,
                    )
                else:
                    error_data = await resp.json()
                    return ClaudeCodeResult(
                        success=False,
                        result="",
                        error=error_data.get("error", f"HTTP {resp.status}"),
                        exit_code=-1,
                    )

        except asyncio.TimeoutError:
            return ClaudeCodeResult(
                success=False,
                result="",
                error="Request timed out",
                exit_code=-1,
            )
        except Exception as e:
            logger.error(f"[ClaudeCode] Execute error: {e}", exc_info=True)
            return ClaudeCodeResult(
                success=False,
                result="",
                error=str(e),
                exit_code=-1,
            )

    async def create_session(
        self,
        workspace: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ClaudeCodeSession:
        """
        Create a new session for multi-turn conversations.

        Args:
            workspace: Working directory for the session
            metadata: Additional metadata

        Returns:
            ClaudeCodeSession
        """
        payload = {
            "workspace": workspace or self.config.workspace_path,
            "metadata": metadata or {},
        }

        try:
            session = await self._get_http_session()
            async with session.post(
                f"{self._get_base_url()}/sessions",
                json=payload,
            ) as resp:
                if resp.status == 201:
                    data = await resp.json()
                    cc_session = ClaudeCodeSession(
                        session_id=data.get("id"),
                        workspace=data.get("workspace", workspace),
                        metadata=data.get("metadata", {}),
                    )
                    self._sessions[cc_session.session_id] = cc_session
                    return cc_session
                else:
                    raise RuntimeError(f"Failed to create session: HTTP {resp.status}")

        except Exception as e:
            logger.error(f"[ClaudeCode] Create session error: {e}", exc_info=True)
            # Create local session as fallback
            cc_session = ClaudeCodeSession(
                session_id=str(uuid.uuid4()),
                workspace=workspace or self.config.workspace_path,
                metadata=metadata or {},
            )
            self._sessions[cc_session.session_id] = cc_session
            return cc_session

    async def send_message_to_session(
        self,
        session_id: str,
        message: str,
        max_turns: Optional[int] = None,
    ) -> ClaudeCodeResult:
        """
        Send message to existing session.

        Args:
            session_id: Session ID
            message: Message to send
            max_turns: Maximum turns for this message

        Returns:
            ClaudeCodeResult
        """
        start_time = datetime.now(timezone.utc)

        payload = {
            "message": message,
            "max_turns": max_turns or self.config.max_turns,
        }

        try:
            session = await self._get_http_session()
            async with session.post(
                f"{self._get_base_url()}/sessions/{session_id}/message",
                json=payload,
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

                    # Update local session
                    if session_id in self._sessions:
                        cc_session = self._sessions[session_id]
                        cc_session.last_activity = datetime.now(timezone.utc)
                        if data.get("claude_session_id"):
                            cc_session.claude_session_id = data["claude_session_id"]
                        cc_session.messages = data.get("messages", [])

                    return ClaudeCodeResult(
                        success=data.get("success", False),
                        result=data.get("result", ""),
                        session_id=session_id,
                        claude_session_id=data.get("claude_session_id"),
                        num_turns=data.get("num_turns", 0),
                        duration_ms=duration_ms,
                    )
                else:
                    error_data = await resp.json()
                    return ClaudeCodeResult(
                        success=False,
                        result="",
                        error=error_data.get("error", f"HTTP {resp.status}"),
                        exit_code=-1,
                    )

        except Exception as e:
            logger.error(f"[ClaudeCode] Send message error: {e}", exc_info=True)
            return ClaudeCodeResult(
                success=False,
                result="",
                error=str(e),
                exit_code=-1,
            )

    async def continue_session(
        self,
        session_id: str,
        message: str,
    ) -> ClaudeCodeResult:
        """Continue a conversation in a session (alias for send_message_to_session)."""
        return await self.send_message_to_session(session_id, message)

    def get_session(self, session_id: str) -> Optional[ClaudeCodeSession]:
        """Get a session by ID."""
        return self._sessions.get(session_id)

    # =========================================================================
    # A2A Protocol Implementation
    # =========================================================================

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> A2ATask:
        """
        Send A2A message to Claude Code.

        Args:
            message: A2A message to send
            context_id: Optional context for grouping related tasks
            configuration: Provider-specific configuration

        Returns:
            A2ATask with current state and response
        """
        config = configuration or {}
        task_id = str(uuid.uuid4())

        # Extract text from message parts
        text_parts = [p.text for p in message.parts if p.type == "text" and p.text]
        task_text = "\n".join(text_parts)

        if not task_text:
            return A2ATask(
                id=task_id,
                state=A2ATaskState.FAILED,
                context_id=context_id,
                status_message="No text content in message",
            )

        # Check if we have an existing session for this context
        if context_id and context_id in self._sessions:
            result = await self.send_message_to_session(context_id, task_text)
        else:
            # Create new session or execute one-off
            if context_id:
                session = await self.create_session(
                    workspace=config.get("workspace"),
                    metadata={"context_id": context_id},
                )
                self._sessions[context_id] = session
                result = await self.send_message_to_session(session.session_id, task_text)
            else:
                result = await self.execute(
                    task=task_text,
                    working_directory=config.get("workspace"),
                    max_turns=config.get("max_turns"),
                    allowed_tools=config.get("allowed_tools"),
                )

        # Convert result to A2ATask
        if result.success:
            return A2ATask(
                id=task_id,
                state=A2ATaskState.COMPLETED,
                context_id=context_id or result.session_id,
                messages=[
                    message,
                    A2AMessage(
                        role="agent",
                        parts=[A2AMessagePart(type="text", text=result.result)],
                        context_id=context_id,
                        task_id=task_id,
                    ),
                ],
                metadata={
                    "session_id": result.session_id,
                    "claude_session_id": result.claude_session_id,
                    "num_turns": result.num_turns,
                    "total_cost_usd": result.total_cost_usd,
                    "files_modified": result.files_modified,
                    "duration_ms": result.duration_ms,
                },
            )
        else:
            return A2ATask(
                id=task_id,
                state=A2ATaskState.FAILED,
                context_id=context_id,
                status_message=result.error or "Task failed",
                messages=[message],
            )

    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Send message with streaming response.

        Note: Claude Code HTTP server currently doesn't support streaming,
        so this simulates streaming by yielding chunks of the final response.
        """
        task = await self.send_message(message, context_id, configuration)

        # Yield status update
        yield A2AStreamEvent(
            type="status_update",
            task_id=task.id,
            data={"state": task.state.value},
        )

        # Yield response as message event
        if task.messages and len(task.messages) > 1:
            response_message = task.messages[-1]
            for part in response_message.parts:
                if part.type == "text" and part.text:
                    yield A2AStreamEvent(
                        type="message",
                        task_id=task.id,
                        data={
                            "role": "agent",
                            "text": part.text,
                        },
                    )

        # Yield artifacts if any
        if task.metadata.get("files_modified"):
            yield A2AStreamEvent(
                type="artifact_update",
                task_id=task.id,
                data={
                    "files_modified": task.metadata["files_modified"],
                },
            )

    async def get_task_status(
        self,
        task_id: str,
    ) -> Optional[A2ATask]:
        """Get status of a task by ID."""
        # Tasks are completed synchronously, so we don't track them
        return None

    async def get_task(self, task_id: str) -> Optional[A2ATask]:
        """Get task status and artifacts (implements abstract method)."""
        return await self.get_task_status(task_id)

    async def cancel_task(
        self,
        task_id: str,
    ) -> bool:
        """Cancel a running task."""
        # Not implemented for Claude Code
        return False

    async def list_agents(self) -> List[Dict[str, Any]]:
        """List available agents."""
        try:
            session = await self._get_http_session()
            async with session.get(f"{self._get_base_url()}/agents") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get("agents", [])
        except Exception as e:
            logger.warning(f"[ClaudeCode] Failed to list agents: {e}")

        # Return default agent
        return [{
            "id": "claude-code-developer",
            "name": self.config.agent_name,
            "description": self.config.agent_description,
            "capabilities": self.config.capabilities,
        }]

    # =========================================================================
    # Development-Specific Methods
    # =========================================================================

    async def git_clone(
        self,
        repo_url: str,
        target_dir: Optional[str] = None,
        branch: Optional[str] = None,
    ) -> ClaudeCodeResult:
        """Clone a git repository."""
        task = f"Clone the repository {repo_url}"
        if target_dir:
            task += f" to {target_dir}"
        if branch:
            task += f" and checkout branch {branch}"

        return await self.execute(
            task=task,
            allowed_tools=["Bash", "Read", "Write"],
        )

    async def run_tests(
        self,
        test_path: Optional[str] = None,
        test_command: Optional[str] = None,
    ) -> ClaudeCodeResult:
        """Run tests in the workspace."""
        if test_command:
            task = f"Run the test command: {test_command}"
        elif test_path:
            task = f"Run tests in {test_path}"
        else:
            task = "Discover and run all tests in this project"

        return await self.execute(
            task=task,
            allowed_tools=["Bash", "Read", "Glob", "Grep"],
        )

    async def review_code(
        self,
        file_path: Optional[str] = None,
        focus: Optional[str] = None,
    ) -> ClaudeCodeResult:
        """Review code for issues."""
        if file_path:
            task = f"Review the code in {file_path} for issues"
        else:
            task = "Review the codebase for issues"

        if focus:
            task += f". Focus on: {focus}"

        return await self.execute(
            task=task,
            allowed_tools=["Read", "Glob", "Grep"],
        )

    async def implement_feature(
        self,
        description: str,
        files: Optional[List[str]] = None,
    ) -> ClaudeCodeResult:
        """Implement a feature."""
        task = f"Implement the following feature: {description}"
        if files:
            task += f". The relevant files are: {', '.join(files)}"

        return await self.execute(
            task=task,
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

    async def fix_bug(
        self,
        description: str,
        error_message: Optional[str] = None,
    ) -> ClaudeCodeResult:
        """Fix a bug."""
        task = f"Fix the following bug: {description}"
        if error_message:
            task += f"\n\nError message:\n{error_message}"

        return await self.execute(
            task=task,
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

    async def refactor(
        self,
        description: str,
        files: Optional[List[str]] = None,
    ) -> ClaudeCodeResult:
        """Refactor code."""
        task = f"Refactor: {description}"
        if files:
            task += f". Files to refactor: {', '.join(files)}"

        return await self.execute(
            task=task,
            allowed_tools=["Read", "Write", "Edit", "Glob", "Grep"],
        )


# Singleton client instance
_client: Optional[ClaudeCodeClient] = None


def get_claude_code_client() -> ClaudeCodeClient:
    """Get Claude Code client singleton."""
    global _client
    if _client is None:
        _client = ClaudeCodeClient()
    return _client


async def reset_client():
    """Reset client (for testing)."""
    global _client
    if _client:
        await _client.close()
    _client = None
