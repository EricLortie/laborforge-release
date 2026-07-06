"""
Generic Coding Agent A2A Adapter

Provides A2A-compatible interface for any coding agent backend.
Routes to the configured backend (Claude Code, Aider, Cursor, etc.).
"""

import logging
from typing import Any, AsyncIterator, Dict, List, Optional

from modules.providers.external_agents.adapters.base import A2AAdapter
from modules.providers.external_agents.types import (
    A2AMessage,
    A2AMessagePart,
    A2AStreamEvent,
    A2ATask,
    A2ATaskState,
    A2AArtifact,
    ExternalAgentProviderType,
)
from modules.providers.coding_agents import (
    get_coding_agent_backend,
    get_available_backends,
    CodingTask,
    CodingTaskResult,
)

logger = logging.getLogger(__name__)


class CodingAgentAdapter(A2AAdapter):
    """
    A2A adapter for generic coding agents.

    Routes requests to the configured backend (Claude Code, Aider, etc.)
    and translates responses to A2A format.
    """

    def __init__(
        self,
        backend_id: str = "claude_code",
        config: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize coding agent adapter.

        Args:
            backend_id: Which backend to use (claude_code, aider, cursor)
            config: Optional configuration override
        """
        self.backend_id = backend_id
        self._config = config or {}
        self._backend = None

    @property
    def provider_type(self) -> ExternalAgentProviderType:
        return ExternalAgentProviderType.LOCAL_RUNTIME

    @property
    def provider_name(self) -> str:
        if self._backend:
            return self._backend.display_name
        return "AI Coding Agent"

    @property
    def provider_id(self) -> str:
        return "coding_agent"

    def _get_backend(self):
        """Get or create the coding agent backend."""
        if self._backend is None:
            try:
                self._backend = get_coding_agent_backend(self.backend_id)
            except ValueError as e:
                logger.error(f"Failed to get coding agent backend: {e}")
                return None
        return self._backend

    async def health_check(self) -> bool:
        """Check if the coding agent is healthy."""
        backend = self._get_backend()
        if not backend:
            return False
        try:
            return await backend.health_check()
        except Exception as e:
            logger.warning(f"Coding agent health check failed: {e}")
            return False

    async def get_agent_info(self) -> Dict[str, Any]:
        """Get information about the coding agent."""
        backend = self._get_backend()

        return {
            "id": "developer",
            "name": backend.display_name if backend else "AI Coding Agent",
            "description": "External coding agent with full platform MCP access",
            "capabilities": [c.value for c in (backend.capabilities if backend else [])],
            "provider": self.provider_name,
            "provider_type": self.provider_type.value,
            "backend": self.backend_id,
        }

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> A2ATask:
        """
        Send A2A message to the coding agent.

        Args:
            message: A2A message to send
            context_id: Optional context for session continuity
            configuration: Additional configuration

        Returns:
            A2ATask with response
        """
        backend = self._get_backend()
        if not backend:
            return A2ATask(
                id="error",
                state=A2ATaskState.FAILED,
                messages=[message],
            )

        # Extract text from message
        text = self.extract_text_from_message(message)

        # Build coding task
        config = configuration or {}
        task = CodingTask(
            task_type="execute",
            description=text,
            working_directory=config.get("workspace"),
            session_id=context_id,
            max_turns=config.get("max_turns"),
        )

        # Execute
        result = await backend.execute(task)

        # Convert to A2A task
        return self._result_to_task(result, message)

    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[A2AStreamEvent]:
        """Send message with streaming response."""
        backend = self._get_backend()
        if not backend:
            yield A2AStreamEvent(
                type="error",
                data={"error": "Coding agent backend not available"},
            )
            return

        text = self.extract_text_from_message(message)
        config = configuration or {}

        task = CodingTask(
            task_type="execute",
            description=text,
            working_directory=config.get("workspace"),
            session_id=context_id,
            max_turns=config.get("max_turns"),
        )

        async for event in backend.execute_streaming(task):
            if event.get("type") == "complete":
                result = event.get("result")
                if result:
                    yield A2AStreamEvent(
                        type="complete",
                        data=self._result_to_task(result, message).__dict__,
                    )
            elif event.get("type") == "progress":
                yield A2AStreamEvent(
                    type="progress",
                    data=event.get("data", {}),
                )
            elif event.get("type") == "text":
                yield A2AStreamEvent(
                    type="text",
                    data={"text": event.get("text", "")},
                )
            else:
                yield A2AStreamEvent(
                    type=event.get("type", "unknown"),
                    data=event,
                )

    async def get_task_status(self, task_id: str) -> Optional[A2ATask]:
        """Get task status (not implemented for synchronous execution)."""
        return None

    async def cancel_task(self, task_id: str) -> bool:
        """Cancel task (not implemented)."""
        return False

    async def list_available_agents(self) -> List[Dict[str, Any]]:
        """List available coding agents (one per backend)."""
        agents = []
        for backend_id in get_available_backends():
            try:
                backend = get_coding_agent_backend(backend_id)
                agents.append({
                    "id": f"developer-{backend_id}",
                    "name": backend.display_name,
                    "backend": backend_id,
                    "capabilities": [c.value for c in backend.capabilities],
                })
            except Exception:
                pass
        return agents

    # =========================================================================
    # A2AAdapter Abstract Method Implementations
    # =========================================================================

    def translate_message_to_native(
        self,
        message: A2AMessage,
        context: Optional[Dict[str, Any]] = None,
    ) -> CodingTask:
        """Translate A2A message to CodingTask."""
        text = self.extract_text_from_message(message)
        ctx = context or {}
        return CodingTask(
            task_type="execute",
            description=text,
            working_directory=ctx.get("workspace"),
            session_id=ctx.get("context_id"),
            max_turns=ctx.get("max_turns"),
        )

    def translate_native_to_task(
        self,
        native_response: CodingTaskResult,
        task_id: str,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """Translate CodingTaskResult to A2ATask."""
        response_parts = [A2AMessagePart(type="text", text=native_response.output)]
        artifacts = []
        for artifact in native_response.artifacts:
            artifacts.append(A2AArtifact(
                type=artifact.get("type", "file"),
                name=artifact.get("name", "artifact"),
                data=artifact.get("data"),
            ))
        return A2ATask(
            id=task_id,
            state=A2ATaskState.COMPLETED if native_response.success else A2ATaskState.FAILED,
            messages=[A2AMessage(role="assistant", parts=response_parts)],
            artifacts=artifacts,
            metadata={
                "files_modified": native_response.files_modified,
                "files_created": native_response.files_created,
                "session_id": native_response.session_id,
                **native_response.metadata,
            },
        )

    async def translate_native_stream(
        self,
        native_stream: AsyncIterator[Dict[str, Any]],
        task_id: str,
    ) -> AsyncIterator[A2AStreamEvent]:
        """Translate backend stream to A2A stream events."""
        async for event in native_stream:
            event_type = event.get("type", "unknown")
            if event_type == "complete":
                result = event.get("result")
                if result:
                    yield A2AStreamEvent(
                        type="complete",
                        data={"task_id": task_id, "result": result},
                    )
            elif event_type == "progress":
                yield A2AStreamEvent(type="progress", data=event.get("data", {}))
            elif event_type == "text":
                yield A2AStreamEvent(type="text", data={"text": event.get("text", "")})
            else:
                yield A2AStreamEvent(type=event_type, data=event)

    async def get_task(self, task_id: str) -> Optional[A2ATask]:
        """Get task by ID (alias for get_task_status)."""
        return await self.get_task_status(task_id)

    def _result_to_task(self, result: CodingTaskResult, original_message: A2AMessage) -> A2ATask:
        """Convert CodingTaskResult to A2ATask."""
        response_parts = [A2AMessagePart(type="text", text=result.output)]

        # Add artifacts
        artifacts = []
        for artifact in result.artifacts:
            artifacts.append(A2AArtifact(
                type=artifact.get("type", "file"),
                name=artifact.get("name", "artifact"),
                data=artifact.get("data"),
            ))

        return A2ATask(
            id=result.task_id,
            state=A2ATaskState.COMPLETED if result.success else A2ATaskState.FAILED,
            messages=[
                original_message,
                A2AMessage(role="assistant", parts=response_parts),
            ],
            artifacts=artifacts,
            metadata={
                "files_modified": result.files_modified,
                "files_created": result.files_created,
                "session_id": result.session_id,
                **result.metadata,
            },
        )

    # =========================================================================
    # Coding-Specific Methods
    # =========================================================================

    async def implement_feature(
        self,
        description: str,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """Implement a feature."""
        backend = self._get_backend()
        if not backend:
            return A2ATask(id="error", state=A2ATaskState.FAILED, messages=[])

        result = await backend.implement_feature(description)
        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text=f"Implement: {description}")],
        )
        return self._result_to_task(result, message)

    async def fix_bug(
        self,
        description: str,
        error_message: Optional[str] = None,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """Fix a bug."""
        backend = self._get_backend()
        if not backend:
            return A2ATask(id="error", state=A2ATaskState.FAILED, messages=[])

        result = await backend.fix_bug(description, error_message)
        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text=f"Fix bug: {description}")],
        )
        return self._result_to_task(result, message)

    async def review_code(
        self,
        target: Optional[str] = None,
        focus: Optional[str] = None,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """Review code."""
        backend = self._get_backend()
        if not backend:
            return A2ATask(id="error", state=A2ATaskState.FAILED, messages=[])

        result = await backend.review_code(target, focus)
        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text=f"Review: {target or 'codebase'}")],
        )
        return self._result_to_task(result, message)


# Singleton adapter instances per backend
_adapters: Dict[str, CodingAgentAdapter] = {}


def get_coding_agent_adapter(backend_id: str = "claude_code") -> CodingAgentAdapter:
    """Get coding agent adapter for a specific backend."""
    if backend_id not in _adapters:
        _adapters[backend_id] = CodingAgentAdapter(backend_id)
    return _adapters[backend_id]


async def reset_adapters():
    """Reset all adapters (for testing)."""
    global _adapters
    _adapters = {}
