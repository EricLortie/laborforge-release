"""
MCP Sampling Handler

Handles sampling requests from MCP servers.
Uses the LaborForge provider factory for LLM completions.
"""

import logging
from dataclasses import dataclass
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)


@dataclass
class ModelPreferences:
    """
    Model preferences for sampling requests.

    Attributes:
        costPriority: Priority for cost optimization (0-1)
        speedPriority: Priority for speed optimization (0-1)
        intelligencePriority: Priority for model intelligence (0-1)
        hints: List of model name hints
    """
    costPriority: float = 0.5
    speedPriority: float = 0.5
    intelligencePriority: float = 0.5
    hints: List[str] = None

    def __post_init__(self):
        if self.hints is None:
            self.hints = []


@dataclass
class SamplingMessage:
    """
    Message in a sampling request.

    Attributes:
        role: Message role (user, assistant)
        content: Message content (text or structured)
    """
    role: str  # "user" or "assistant"
    content: Any  # Text or list of content blocks


@dataclass
class SamplingResult:
    """
    Result of a sampling request.

    Attributes:
        role: Always "assistant"
        content: Response content
        model: Model that generated the response
        stopReason: Why generation stopped
    """
    role: str = "assistant"
    content: Any = None
    model: Optional[str] = None
    stopReason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to MCP response format."""
        result = {
            "role": self.role,
            "content": self.content,
        }
        if self.model:
            result["model"] = self.model
        if self.stopReason:
            result["stopReason"] = self.stopReason
        return result


class SamplingHandler:
    """
    Handles MCP sampling requests using the LaborForge provider factory.

    Sampling allows MCP servers to request LLM completions from the client.
    This handler uses the configured LLM providers to fulfill requests.

    Usage:
        handler = SamplingHandler.get_default()

        result = await handler.create_message(
            messages=[
                {"role": "user", "content": "Explain quantum computing"}
            ],
            max_tokens=500,
        )
    """

    def __init__(self, default_model: Optional[str] = None):
        """
        Initialize sampling handler.

        Args:
            default_model: Default model to use if not specified
        """
        self.default_model = default_model

    @classmethod
    def get_default(cls) -> "SamplingHandler":
        """Get default sampling handler."""
        return cls()

    async def create_message(
        self,
        messages: List[Dict[str, Any]],
        model_preferences: Optional[ModelPreferences] = None,
        system_prompt: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: Optional[float] = None,
        stop_sequences: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SamplingResult:
        """
        Create a message using an LLM.

        Args:
            messages: List of messages (role + content)
            model_preferences: Model selection preferences
            system_prompt: Optional system prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            stop_sequences: Sequences that stop generation
            metadata: Additional metadata

        Returns:
            SamplingResult with the generated response
        """
        try:
            from modules.providers.litellm_unified import LiteLLMUnifiedProvider
            from modules.providers.unified_model_resolver import (
                ModelResolutionScope,
                UnifiedModelResolver,
            )
            from modules.services.model_name_parser import ModelNameParser

            # Select an explicit requested model when supplied; otherwise use
            # the platform model resolver instead of hardcoding vendor names.
            model_id = await self._select_model(model_preferences)
            if model_id:
                provider_name, native_model = ModelNameParser.parse_provider_model(model_id)
                if not provider_name:
                    raise ValueError(
                        "MCP sampling model hints must include a provider-qualified model id"
                    )
                ecosystem_id = int((metadata or {}).get("ecosystem_id") or 1)
                agent_id = (metadata or {}).get("agent_id")
                runtime_call_spec = UnifiedModelResolver().build_call_spec_with_credentials(
                    ecosystem_id=ecosystem_id,
                    provider=provider_name,
                    native_model=native_model,
                    agent_id=agent_id,
                )
            else:
                ecosystem_id = int((metadata or {}).get("ecosystem_id") or 1)
                runtime_call_spec = UnifiedModelResolver().resolve_model(
                    ModelResolutionScope(
                        ecosystem_id=ecosystem_id,
                        agent_id=(metadata or {}).get("agent_id"),
                        capability="text_generation",
                    )
                )
                provider_name = runtime_call_spec.provider_key
                native_model = runtime_call_spec.litellm_model.split("/", 1)[1]
                model_id = runtime_call_spec.litellm_model
            llm_client = LiteLLMUnifiedProvider(
                provider=provider_name,
                ecosystem_id=int((metadata or {}).get("ecosystem_id") or 1),
                agent_id=(metadata or {}).get("agent_id"),
                runtime_call_spec=runtime_call_spec,
            )

            # Build messages
            llm_messages = []

            # Add system prompt if provided
            if system_prompt:
                llm_messages.append({
                    "role": "system",
                    "content": system_prompt,
                })

            # Add conversation messages
            for msg in messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")

                # Handle structured content
                if isinstance(content, list):
                    # Multi-part content (text + images)
                    content_parts = []
                    for part in content:
                        if part.get("type") == "text":
                            content_parts.append(part.get("text", ""))
                        elif part.get("type") == "image":
                            # Handle image content
                            content_parts.append(f"[Image: {part.get('mimeType', 'image')}]")
                    content = "\n".join(content_parts)

                llm_messages.append({
                    "role": role,
                    "content": content,
                })

            # Build completion kwargs
            completion_kwargs = {
                "messages": llm_messages,
                "max_tokens": max_tokens,
            }

            if temperature is not None:
                completion_kwargs["temperature"] = temperature
            if stop_sequences:
                completion_kwargs["stop"] = stop_sequences

            # Call LLM inside call_context so the litellm cost callback row
            # is attributed to the right ecosystem/agent/conversation/workflow.
            from modules.providers.litellm_cost_callback import call_context
            _md = metadata or {}
            with call_context(
                ecosystem_id=int(_md.get("ecosystem_id") or 1),
                agent_id=_md.get("agent_id"),
                conversation_id=_md.get("conversation_id"),
                workflow_execution_id=_md.get("workflow_execution_id"),
                skill_execution_id=_md.get("skill_execution_id"),
            ):
                response = await llm_client.acompletion(
                    **completion_kwargs,
                    conversation_id=_md.get("conversation_id"),
                    workflow_execution_id=_md.get("workflow_execution_id"),
                    skill_execution_id=_md.get("skill_execution_id"),
                    request_id=_md.get("request_id"),
                    operation="mcp_sampling",
                    request_metadata=metadata,
                )

            # Extract response
            content = response.choices[0].message.content
            stop_reason = response.choices[0].finish_reason

            return SamplingResult(
                role="assistant",
                content={"type": "text", "text": content},
                model=model_id,
                stopReason=stop_reason,
            )

        except Exception as e:
            logger.error(f"Sampling error: {e}")
            raise

    async def _select_model(
        self,
        preferences: Optional[ModelPreferences],
    ) -> Optional[str]:
        """
        Select a model based on preferences.

        Uses a simple heuristic based on priority scores.
        """
        if self.default_model:
            return self.default_model

        # Use preferences hints if available
        if preferences and preferences.hints:
            # Try to match a hint
            return preferences.hints[0]

        return None

    def get_capabilities(self) -> Dict[str, Any]:
        """
        Get sampling capabilities for capability negotiation.

        Returns:
            Sampling capabilities dict
        """
        return {
            "sampling": {}  # Empty object indicates sampling is supported
        }


# Singleton instance
_sampling_handler: Optional[SamplingHandler] = None


def get_sampling_handler() -> SamplingHandler:
    """Get the singleton sampling handler instance."""
    global _sampling_handler
    if _sampling_handler is None:
        _sampling_handler = SamplingHandler.get_default()
    return _sampling_handler
