"""
Base A2A Protocol Adapter

Abstract base class for protocol adapters that translate between
A2A protocol and provider-native protocols.
"""

from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, Optional

from modules.providers.external_agents.types import (
    A2AMessage,
    A2AStreamEvent,
    A2ATask,
    ExternalAgentClient,
)


class A2AAdapter(ExternalAgentClient, ABC):
    """
    Base class for A2A protocol adapters.

    Adapters translate between A2A protocol semantics and
    provider-native protocols. They extend ExternalAgentClient
    and add translation methods.
    """

    @abstractmethod
    def translate_message_to_native(
        self,
        message: A2AMessage,
        context: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """
        Translate A2A message to provider-native format.

        Args:
            message: A2A message to translate
            context: Optional context (task_id, session_id, etc.)

        Returns:
            Provider-native message format
        """
        pass

    @abstractmethod
    def translate_native_to_task(
        self,
        native_response: Any,
        task_id: str,
        context_id: Optional[str] = None,
    ) -> A2ATask:
        """
        Translate provider-native response to A2A task.

        Args:
            native_response: Response from provider
            task_id: A2A task ID
            context_id: Optional A2A context ID

        Returns:
            A2ATask with translated response
        """
        pass

    @abstractmethod
    async def translate_native_stream(
        self,
        native_stream: AsyncIterator[Any],
        task_id: str,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Translate provider-native stream to A2A stream events.

        Args:
            native_stream: Stream from provider
            task_id: A2A task ID

        Yields:
            A2AStreamEvent for each native stream event
        """
        pass

    def extract_text_from_message(self, message: A2AMessage) -> str:
        """Extract text content from A2A message parts."""
        texts = []
        for part in message.parts:
            if part.text:
                texts.append(part.text)
            elif part.data:
                texts.append(str(part.data))
        return "\n".join(texts)
