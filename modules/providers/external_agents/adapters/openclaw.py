"""
OpenClaw A2A Protocol Adapter

Translates between A2A protocol and OpenClaw's native JSON-RPC protocol.
This adapter wraps the OpenClawClient to provide A2A-compatible interface.
"""

import logging
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

from modules.providers.external_agents.adapters.base import A2AAdapter
from modules.providers.external_agents.runtimes.openclaw.client import (
    OpenClawClient,
    OpenClawSession,
)
from modules.providers.external_agents.types import (
    A2AMessage,
    A2AMessagePart,
    A2AStreamEvent,
    A2ATask,
    A2ATaskState,
    A2AArtifact,
    ExternalAgentConfig,
    ExternalAgentProviderType,
)

logger = logging.getLogger(__name__)


class OpenClawA2AAdapter(A2AAdapter):
    """
    A2A protocol adapter for OpenClaw.

    Provides A2A-compatible interface over OpenClaw's native JSON-RPC protocol.

    Key Mappings:
    - A2A Task ↔ OpenClaw Session
    - A2A context_id ↔ OpenClaw session_id
    - A2A Task states ↔ OpenClaw session states
    - A2A skills ↔ OpenClaw agents

    Unique Capabilities: Browser automation, file system, code execution
    """

    def __init__(self, config: ExternalAgentConfig):
        """
        Initialize the OpenClaw adapter.

        Args:
            config: External agent configuration
        """
        self.config = config
        self._native_client = OpenClawClient(config)
        self._session_task_map: Dict[str, str] = {}  # session_id -> task_id
        self._task_session_map: Dict[str, str] = {}  # task_id -> session_id

    @property
    def provider_type(self) -> ExternalAgentProviderType:
        return ExternalAgentProviderType.LOCAL_RUNTIME

    @property
    def provider_name(self) -> str:
        return "openclaw"

    @property
    def native_client(self) -> OpenClawClient:
        """Access the underlying native client."""
        return self._native_client

    # =========================================================================
    # A2A Interface Implementation
    # =========================================================================

    async def health_check(self) -> bool:
        """Check if OpenClaw is healthy."""
        return await self._native_client.health_check()

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> A2ATask:
        """
        Send message to OpenClaw agent via A2A interface.

        Delegates to the native client's HTTP-based send_message method.

        Args:
            message: A2A message
            context_id: Optional context for conversation tracking
            configuration: May include agent_id, tools, etc.
            history: Optional conversation history [{"role": "user"|"assistant", "content": "..."}]

        Returns:
            A2ATask with response
        """
        # Delegate to native client which uses HTTP chat completions API
        return await self._native_client.send_message(
            message=message,
            context_id=context_id,
            configuration=configuration,
            history=history,
        )

    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Send message with streaming response.

        Streams OpenClaw responses as A2A stream events.
        """
        # Delegate to native client's streaming implementation
        async for event in self._native_client.send_streaming_message(
            message=message,
            context_id=context_id,
            configuration=configuration,
        ):
            yield event

    async def get_task(self, task_id: str) -> Optional[A2ATask]:
        """
        Get task status by looking up the associated session.
        """
        session_id = self._task_session_map.get(task_id)
        if not session_id:
            # Try treating task_id as session_id
            session_id = task_id

        try:
            history = await self._native_client.get_session_history(session_id)

            # Build task from session history
            messages = []
            artifacts = []

            for msg in history:
                role = msg.get("role", "user")
                content = msg.get("content", "")

                if role == "user":
                    messages.append(A2AMessage(
                        role="user",
                        parts=[A2AMessagePart(type="text", text=content)],
                    ))
                else:
                    # Agent response becomes artifact
                    artifacts.append(A2AArtifact(
                        name=f"response_{len(artifacts)}",
                        parts=[A2AMessagePart(type="text", text=content)],
                    ))

            return A2ATask(
                id=task_id,
                state=A2ATaskState.COMPLETED if artifacts else A2ATaskState.WORKING,
                context_id=session_id,
                messages=messages,
                artifacts=artifacts,
                metadata={"provider": "openclaw", "session_id": session_id},
            )

        except Exception as e:
            logger.warning(f"[OpenClawAdapter] Failed to get task {task_id}: {e}")
            return None

    async def cancel_task(self, task_id: str) -> bool:
        """Cancel task by closing the associated session."""
        session_id = self._task_session_map.get(task_id, task_id)
        result = await self._native_client.cancel_task(session_id)

        # Clean up mappings
        if task_id in self._task_session_map:
            session_id = self._task_session_map.pop(task_id)
            self._session_task_map.pop(session_id, None)

        return result

    async def list_agents(self) -> List[Dict[str, Any]]:
        """List available OpenClaw agents."""
        return await self._native_client.list_agents()

    # =========================================================================
    # Adapter Translation Methods
    # =========================================================================

    def translate_message_to_native(
        self,
        message: A2AMessage,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Translate A2A message to OpenClaw native format.

        OpenClaw expects simple string messages, so we concatenate text parts.
        """
        return self.extract_text_from_message(message)

    def translate_native_to_task(
        self,
        native_response: Any,
        task_id: str,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """
        Translate OpenClaw response to A2A task.
        """
        # Extract response text
        if isinstance(native_response, dict):
            response_text = native_response.get(
                "message",
                native_response.get("content", str(native_response))
            )
        else:
            response_text = str(native_response)

        # Build artifacts
        artifacts = [
            A2AArtifact(
                name="response",
                parts=[A2AMessagePart(type="text", text=response_text)],
            )
        ]

        # Check for tool outputs
        if isinstance(native_response, dict):
            tool_outputs = native_response.get("toolOutputs", [])
            for i, output in enumerate(tool_outputs):
                artifacts.append(A2AArtifact(
                    name=f"tool_output_{i}",
                    parts=[A2AMessagePart(
                        type="data",
                        data=output,
                    )],
                    metadata={"tool": output.get("tool", "unknown")},
                ))

        return A2ATask(
            id=task_id,
            state=A2ATaskState.COMPLETED,
            context_id=context_id,
            artifacts=artifacts,
            metadata={
                "provider": "openclaw",
                "raw_response": native_response if isinstance(native_response, dict) else None,
            },
        )

    async def translate_native_stream(
        self,
        native_stream: AsyncIterator[Any],
        task_id: str,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Translate OpenClaw native stream to A2A stream events.
        """
        async for chunk in native_stream:
            if isinstance(chunk, dict):
                chunk_type = chunk.get("type", "chunk")

                if chunk_type == "chunk":
                    yield A2AStreamEvent(
                        type="artifact_update",
                        task_id=task_id,
                        data={
                            "name": "response",
                            "parts": [{"type": "text", "text": chunk.get("content", "")}],
                            "append": True,
                        },
                    )

                elif chunk_type == "tool_start":
                    yield A2AStreamEvent(
                        type="status_update",
                        task_id=task_id,
                        data={
                            "state": A2ATaskState.WORKING.value,
                            "statusMessage": f"Executing tool: {chunk.get('tool', 'unknown')}",
                        },
                    )

                elif chunk_type == "tool_output":
                    yield A2AStreamEvent(
                        type="artifact_update",
                        task_id=task_id,
                        data={
                            "name": f"tool_output",
                            "parts": [{"type": "data", "data": chunk.get("output", {})}],
                        },
                    )

                elif chunk_type == "complete":
                    yield A2AStreamEvent(
                        type="status_update",
                        task_id=task_id,
                        data={"state": A2ATaskState.COMPLETED.value},
                    )

                elif chunk_type == "error":
                    yield A2AStreamEvent(
                        type="status_update",
                        task_id=task_id,
                        data={
                            "state": A2ATaskState.FAILED.value,
                            "statusMessage": chunk.get("message", "Unknown error"),
                        },
                    )

            else:
                # Plain text chunk
                yield A2AStreamEvent(
                    type="artifact_update",
                    task_id=task_id,
                    data={
                        "name": "response",
                        "parts": [{"type": "text", "text": str(chunk)}],
                        "append": True,
                    },
                )

    async def close(self) -> None:
        """Close the adapter and underlying client."""
        await self._native_client.close()
