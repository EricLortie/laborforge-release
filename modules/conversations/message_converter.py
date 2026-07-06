"""
Message Converter Service

Converts LangGraph AIMessage responses to database Message format, handling both
structured output (AgentResponse) and plain text responses.

Architecture:
- Preserves all existing Message fields (backward compatible)
- Extracts structured artifacts when present
- Falls back gracefully to plain text
- Handles tool calls, reasoning, metadata

Usage:
    from modules.conversations.message_converter import MessageConverter
    
    converter = MessageConverter()
    message_data = converter.convert_ai_message_to_db(
        ai_message=response,
        conversation_id=1,
        agent=agent
    )
    
    # Create Message model
    message = Message(**message_data)
    db.add(message)
    db.commit()
"""

from __future__ import annotations

from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
import logging
import json

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from modules.conversations.persona_audit import (
    classify_message_content,
    detect_speaker_label_mismatch,
    looks_like_thinking_payload,
    normalize_leading_speaker_label,
    strict_persona_violation,
)
from modules.conversations.response_schemas import AgentResponse
from modules.conversations.artifact_registry import (
    load_agent_response,
    try_load_artifact_with_fallback,
    ArtifactRegistryError
)
from modules.conversations.artifact_validator import get_artifact_validator
from modules.models import Agent
from modules.providers.continuation_metadata import extract_continuation_metadata

logger = logging.getLogger(__name__)


from modules.utils.json_sanitize import sanitize_for_json as _sanitize_for_json  # noqa: E402

class MessageConverter:
    """
    Converts LangGraph messages to database Message format.

    Handles:
    - Structured output (AgentResponse Pydantic objects)
    - Plain text responses
    - Tool calls
    - Reasoning and confidence
    - Metadata extraction
    """

    def convert_ai_message_to_db(
        self,
        ai_message: BaseMessage,
        conversation_id: int,
        agent: Optional[Agent] = None,
        **extra_fields
    ) -> Dict[str, Any]:
        """
        Convert LangChain AIMessage to database Message format.
        
        Args:
            ai_message: LangChain message object from LLM
            conversation_id: Conversation ID this message belongs to
            agent: Optional agent that generated this message
            **extra_fields: Additional fields to include in message
        
        Returns:
            Dict of fields ready for Message(**dict) creation
        
        Example:
            >>> converter = MessageConverter()
            >>> message_data = converter.convert_ai_message_to_db(
            ...     ai_message=response,
            ...     conversation_id=1,
            ...     agent=agent
            ... )
            >>> message = Message(**message_data)
        """
        logger.debug(f"Converting AIMessage for conversation {conversation_id}, agent={agent.name if agent else 'None'}")
        
        # Base fields (always present)
        message_data = {
            "conversation_id": conversation_id,
            "sender": "agent",
            "role": "assistant",
            "content_type": "text",
            "created_at": datetime.now(timezone.utc),
        }
        
        # Add agent info if available
        if agent:
            message_data["provider_used"] = agent.provider
            message_data["model_used"] = agent.model
            message_data["source_agent_id"] = agent.id
            message_data["sender_id"] = agent.id  # For attribution and routing display
            message_data["sender_type"] = "agent"  # For multi-agent conversation support
        
        # Check if response is structured output (Pydantic AgentResponse)
        if isinstance(ai_message.content, AgentResponse):
            logger.info("Converting structured AgentResponse to database format")
            message_data.update(self._extract_structured_response(ai_message.content))
        
        # Check if content is a Pydantic BaseModel (structured but not AgentResponse)
        elif isinstance(ai_message.content, BaseModel):
            logger.info(f"Converting Pydantic {type(ai_message.content).__name__} to database format")
            message_data.update(self._extract_pydantic_response(ai_message.content))
        
        # Plain text response
        elif isinstance(ai_message.content, str):
            logger.debug("Converting plain text response to database format")
            message_data.update(self._extract_plain_text_response(ai_message.content))
        
        # List of content blocks (multimodal or streaming)
        elif isinstance(ai_message.content, list):
            logger.debug("Converting content list to database format")
            message_data.update(self._extract_content_list(ai_message.content))
        
        # Unknown format
        else:
            logger.warning(f"Unknown AIMessage content type: {type(ai_message.content)}")
            message_data["content"] = str(ai_message.content)
            message_data["response_type"] = "unknown"

        self._normalize_content_speaker_label(message_data, agent)
        
        # Extract tool calls if present
        if hasattr(ai_message, 'tool_calls') and ai_message.tool_calls:
            tool_data = self._extract_tool_calls(ai_message.tool_calls)
            message_data.update(tool_data)

        continuation_metadata = extract_continuation_metadata(ai_message)
        if continuation_metadata:
            message_data["reasoning_state"] = {
                "provider_continuation_fields": sorted(continuation_metadata.keys()),
                "tool_loop_continuation": bool(getattr(ai_message, "tool_calls", None)),
            }
            message_data["has_reasoning"] = True
        
        # Extract metadata (tokens, timing, etc.)
        if hasattr(ai_message, 'response_metadata'):
            metadata = self._extract_response_metadata(ai_message.response_metadata)
            message_data.update(metadata)
        
        # Merge any extra fields passed in
        message_data.update(extra_fields)

        # Persona audit: classify the final content + capture any strict
        # persona contract violations and speaker-label mismatches. This
        # is the canonical insertion point because every assistant message
        # save path lands here. The audit verdict goes into
        # message_metadata.persona_audit so dashboards / queries can
        # surface NATURAL_OUTPUT vs THINKING_LEAK vs PROVIDER_FAILURE
        # rates per agent without reparsing message content. Cheap (regex +
        # str comparisons); runs synchronously per message save.
        self._attach_persona_audit(message_data, agent)

        logger.debug(
            f"Converted message: type={message_data.get('response_type')}, "
            f"artifacts={len(message_data.get('artifacts', [])) if message_data.get('artifacts') else 0}, "
            f"tools={len(message_data.get('tools_used', []))}"
        )

        return message_data

    def _attach_persona_audit(
        self,
        message_data: Dict[str, Any],
        agent: Optional[Agent],
    ) -> None:
        """Add ``message_metadata.persona_audit`` with a content-class verdict."""
        try:
            content = message_data.get("content")
            content_class = classify_message_content(
                content if isinstance(content, str) else None
            )
            audit: Dict[str, Any] = {"content_class": content_class}

            violation = strict_persona_violation(agent, content if isinstance(content, str) else None)
            if violation:
                audit["strict_violation"] = violation

            mismatch = detect_speaker_label_mismatch(
                agent, content if isinstance(content, str) else None
            )
            if mismatch is not None:
                audit["speaker_label_mismatch"] = {
                    "expected": mismatch.expected,
                    "observed": mismatch.observed,
                }

            metadata = message_data.get("message_metadata")
            if not isinstance(metadata, dict):
                metadata = {}
            metadata["persona_audit"] = audit
            message_data["message_metadata"] = metadata
        except Exception as e:  # noqa: BLE001
            # Audit is best-effort; never block message save on it.
            logger.debug(f"Persona audit skipped (non-fatal): {e}")

    def _normalize_content_speaker_label(
        self,
        message_data: Dict[str, Any],
        agent: Optional[Agent],
    ) -> None:
        """Prevent bracketed speaker labels from diverging from DB attribution."""
        content = message_data.get("content")
        if not isinstance(content, str):
            return

        normalized_content, label_metadata = normalize_leading_speaker_label(content, agent)
        if not label_metadata:
            return

        message_data["content"] = normalized_content
        metadata = message_data.get("message_metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        metadata.update(label_metadata)
        message_data["message_metadata"] = metadata
    
    def _extract_structured_response(self, agent_response: AgentResponse) -> Dict[str, Any]:
        """
        Extract fields from AgentResponse Pydantic object.
        
        Maps AgentResponse fields to Message model fields:
        - message → content
        - artifacts → artifacts (JSON)
        - tools_used → tools_used (JSON)
        - confidence → confidence
        - needs_followup → needs_followup
        - suggested_actions → suggested_actions (JSON)
        - metadata → message_metadata (JSON)
        
        Now includes:
        - schema_version → response_type (for versioning)
        - Artifact validation via registry (graceful degradation on errors)
        """
        data = {
            "response_type": f"AgentResponse:{agent_response.schema_version}",
            "content": agent_response.message,  # Natural language goes to content
        }
        
        # Artifacts (list of AgentResponseArtifact) - with validation
        if agent_response.artifacts:
            validated_artifacts = []
            for idx, artifact in enumerate(agent_response.artifacts):
                try:
                    # Validate artifact via registry
                    # This ensures artifacts conform to their schema version
                    artifact_dict = artifact.model_dump(mode='json')
                    validated_artifact = try_load_artifact_with_fallback(
                        artifact_dict,
                        fallback_to_base=True  # Graceful degradation
                    )
                    validated_artifacts.append(validated_artifact.model_dump(mode='json'))
                    
                except ArtifactRegistryError as e:
                    logger.error(
                        f"Artifact validation failed at index {idx}: {e}",
                        extra={
                            "artifact_id": artifact.artifact_id if hasattr(artifact, 'artifact_id') else 'unknown',
                            "display_type": artifact.display_type if hasattr(artifact, 'display_type') else 'unknown',
                            "error_code": "ARTIFACT_VALIDATION_FAILED"
                        }
                    )
                    # Skip invalid artifact (graceful degradation)
                    continue
            
            # Security validation: check size limits and dangerous content
            if validated_artifacts:
                validator = get_artifact_validator()
                is_valid, validation_errors = validator.validate_artifacts(validated_artifacts)
                
                if not is_valid:
                    logger.warning(
                        f"Artifact security validation failed: {len(validation_errors)} issues",
                        extra={
                            "validation_errors": validation_errors,
                            "artifact_count": len(validated_artifacts),
                            "error_code": "ARTIFACT_SECURITY_VALIDATION_FAILED"
                        }
                    )
                    # Log errors but still store artifacts (non-blocking)
                    # Database constraints will enforce hard limits (4MB)
            
            data["artifacts"] = validated_artifacts
            logger.debug(
                f"Extracted {len(validated_artifacts)}/{len(agent_response.artifacts)} valid artifacts"
            )
        else:
            data["artifacts"] = []
        
        # Tools used
        if agent_response.tools_used:
            data["tools_used"] = agent_response.tools_used
        else:
            data["tools_used"] = []
        
        # Confidence
        if agent_response.confidence is not None:
            data["confidence"] = agent_response.confidence
        
        # Needs followup
        if agent_response.needs_followup:
            data["needs_followup"] = agent_response.needs_followup
        
        # Suggested actions
        if agent_response.suggested_actions:
            data["suggested_actions"] = agent_response.suggested_actions
        
        # Metadata
        if agent_response.metadata:
            data["message_metadata"] = agent_response.metadata
        
        return data
    
    def _extract_pydantic_response(self, pydantic_obj: BaseModel) -> Dict[str, Any]:
        """
        Extract fields from any Pydantic model (not AgentResponse).
        
        Stores the entire object as structured response with type name.
        """
        obj_dict = pydantic_obj.model_dump(mode='json')
        
        data = {
            "response_type": type(pydantic_obj).__name__,
            "content": json.dumps(obj_dict, indent=2),  # Pretty print for readability
            "message_metadata": obj_dict,  # Full structured data
        }
        
        return data
    
    def _extract_plain_text_response(self, text: str) -> Dict[str, Any]:
        """
        Extract fields from plain text response.
        
        CRITICAL: If this message is from an agent using structured output,
        we want the FULL JSON stored in artifact field, not extracted text.
        
        For other cases, handles model quirks where some models output JSON
        when they shouldn't.
        """
        # Log input for debugging
        logger.info(f"_extract_plain_text_response: text type={type(text)}, len={len(str(text)) if text else 0}")
        logger.info(f"_extract_plain_text_response: preview={str(text)[:200]}")

        if looks_like_thinking_payload(text):
            logger.warning("DB SAVE: Suppressed reasoning-only payload from assistant content")
            return {
                "response_type": "reasoning_only",
                "content": "",
                "message_metadata": {
                    "content_suppressed_reason": "reasoning_only_payload",
                    "reasoning_payload_preview": str(text)[:500],
                },
            }

        # Check if this is JSON
        stripped = text.strip()
        if stripped.startswith('{') and stripped.endswith('}'):
            try:
                parsed = json.loads(stripped)
                
                if isinstance(parsed, dict):
                    # REFINEMENT #1: Check if this is structured output (AgentResponse schema)
                    if self._is_agent_response_schema(parsed):
                        logger.info("DB SAVE: Detected AgentResponse-like schema, storing structured payload safely")
                        # NOTE: Message has `artifacts` (plural) and `content` is NOT NULL.
                        # Do NOT return an unknown key like `artifact` or a None `content`.
                        raw_text = parsed.get("message") if isinstance(parsed.get("message"), str) else None
                        if raw_text is None and isinstance(parsed.get("content"), str):
                            raw_text = parsed.get("content")
                        raw_text = raw_text or ""
                        raw_artifacts = parsed.get("artifacts")
                        artifacts_list = raw_artifacts if isinstance(raw_artifacts, list) else []
                        return {
                            "response_type": "structured_output",
                            "content": raw_text,
                            # If the payload includes an artifacts array, persist it.
                            # Otherwise, keep artifacts empty and store raw in metadata.
                            "artifacts": artifacts_list,
                            "message_metadata": {
                                "original_format": "json",
                                "schema": "AgentResponse",
                                "structured_output_raw": parsed,
                            }
                        }
                    
                    # Otherwise, extract conversational text (model quirk)
                    from modules.conversations.json_extractor import extract_conversational_text
                    extracted = extract_conversational_text(parsed)
                    
                    if extracted:
                        logger.info(f"DB SAVE: Extracted conversational text from JSON: {extracted[:100]}")
                        return {
                            "response_type": "plain_text",
                            "content": extracted,
                            "message_metadata": {"original_format": "json"}
                        }
                    else:
                        logger.warning(f"DB SAVE: JSON parsed but no conversational content found. Keys: {list(parsed.keys())}")
                        
            except (json.JSONDecodeError, ValueError):
                # Not JSON, continue as plain text
                pass
        
        # Normal plain text response
        logger.info(f"Treating as normal plain text (no JSON extraction)")
        return {
            "response_type": "plain_text",
            "content": text,
        }
    
    def _is_agent_response_schema(self, obj: dict) -> bool:
        """
        Check if JSON matches AgentResponse schema.
        
        AgentResponse has fields like: content, artifacts, tool_calls, confidence
        This prevents extracting text from legitimate structured outputs.
        """
        if not isinstance(obj, dict):
            return False
        
        # AgentResponse must include a primary message/content field OR a schema version.
        # Avoid treating unrelated payloads (e.g., Curator context {"keywords":[],"artifacts":[]}) as AgentResponse.
        has_primary_text = ("message" in obj and isinstance(obj.get("message"), str)) or ("content" in obj and isinstance(obj.get("content"), str))
        has_schema_version = "schema_version" in obj
        if not (has_primary_text or has_schema_version):
            return False

        # Then check for any of the other common structured-output fields.
        agent_response_fields = {"artifacts", "confidence", "reasoning", "tools_used", "suggested_actions", "needs_followup", "message_metadata"}
        if any(field in obj for field in agent_response_fields):
            return True
        
        return False
    
    def _extract_content_list(self, content_list: List) -> Dict[str, Any]:
        """
        Extract fields from content list (multimodal or streaming).
        
        Concatenates text blocks and notes other content types in metadata.
        """
        text_blocks = []
        other_blocks = []
        reasoning_blocks = []
        
        for block in content_list:
            if isinstance(block, str):
                if looks_like_thinking_payload(block):
                    reasoning_blocks.append(block[:500])
                else:
                    text_blocks.append(block)
            elif isinstance(block, dict) and 'text' in block:
                block_type = str(block.get("type", "")).lower()
                text = block.get("text") or ""
                if block_type in {"thinking", "reasoning"} or looks_like_thinking_payload(str(block)):
                    reasoning_blocks.append(text[:500] if text else str(block)[:500])
                else:
                    text_blocks.append(text)
            elif isinstance(block, dict) and str(block.get("type", "")).lower() in {"thinking", "reasoning"}:
                reasoning_blocks.append(str(block.get("thinking") or block.get("reasoning") or block)[:500])
            else:
                other_blocks.append(block)
        
        data = {
            "response_type": "multimodal" if other_blocks else "plain_text",
            "content": "\n".join(text_blocks) if text_blocks else str(content_list),
        }

        if not text_blocks and reasoning_blocks:
            data["response_type"] = "reasoning_only"
            data["content"] = ""
        
        metadata = {}
        if other_blocks:
            metadata["non_text_blocks"] = other_blocks
        if reasoning_blocks:
            metadata["content_suppressed_reason"] = "reasoning_blocks"
            metadata["reasoning_payload_preview"] = reasoning_blocks[:3]
        if metadata:
            data["message_metadata"] = metadata
        
        return data
    
    def _extract_tool_calls(self, tool_calls: List) -> Dict[str, Any]:
        """
        Extract tool call information.
        
        Maps to existing Message fields:
        - tool_calls → tool_calls (JSON)
        - has_tool_calls → has_tool_calls (Boolean)
        - tools_used → tools_used (JSON, list of tool names)
        """
        # Extract tool names
        tool_names = []
        serialized_calls = []
        
        for call in tool_calls:
            if isinstance(call, dict):
                tool_name = call.get('name') or call.get('function', {}).get('name')
                serialized_calls.append(call)
            elif hasattr(call, 'name'):
                tool_name = call.name
                # Convert to dict for JSON storage
                serialized_calls.append({
                    'name': call.name,
                    'args': call.get('args', {}),
                    'id': getattr(call, 'id', None),
                })
            else:
                tool_name = str(call)
                serialized_calls.append({'name': str(call)})
            
            if tool_name and tool_name not in tool_names:
                tool_names.append(tool_name)
        
        data = {
            "tool_calls": serialized_calls,
            "has_tool_calls": True,
        }
        
        # Merge with existing tools_used if present
        if tool_names:
            data["tools_used"] = tool_names
        
        logger.debug(f"Extracted {len(tool_calls)} tool calls: {tool_names}")
        
        return data
    
    def _extract_response_metadata(self, response_metadata: Dict) -> Dict[str, Any]:
        """
        Extract metadata from LLM response.

        Maps to Message fields:
        - token_usage → input_tokens, output_tokens, tokens_used
        - model_name → model_used
        - error → error_type, error_details (Phase 4 structured error tracking)
        - finish_reason → message_metadata
        - other → message_metadata
        """
        data = {}

        # Token usage (including extended tracking fields - 2026-02)
        if 'token_usage' in response_metadata:
            token_usage = response_metadata['token_usage']
            if isinstance(token_usage, dict):
                data["input_tokens"] = token_usage.get('prompt_tokens')
                data["output_tokens"] = token_usage.get('completion_tokens')
                data["tokens_used"] = token_usage.get('total_tokens')

                # Extended token tracking (2026-02) - captures hidden costs
                # Reasoning tokens: chain-of-thought models (o1, o3, DeepSeek R1)
                if token_usage.get('reasoning_tokens'):
                    data["reasoning_tokens"] = token_usage.get('reasoning_tokens')

                # Prompt cache tokens (Anthropic/OpenAI) - cost optimization tracking
                if token_usage.get('cache_read_tokens'):
                    data["cache_read_tokens"] = token_usage.get('cache_read_tokens')
                if token_usage.get('cache_creation_tokens'):
                    data["cache_creation_tokens"] = token_usage.get('cache_creation_tokens')

                # Audio processing tokens (multimodal models)
                if token_usage.get('audio_tokens'):
                    data["audio_tokens"] = token_usage.get('audio_tokens')

                # Retry tokens: tokens consumed by failed attempts before success
                if token_usage.get('retry_tokens'):
                    data["retry_tokens"] = token_usage.get('retry_tokens')

                # Context tokens: total context size including history
                if token_usage.get('context_tokens'):
                    data["context_tokens"] = token_usage.get('context_tokens')

        # Model name
        # Only adopt provider-returned model_name if we don't already have a canonical model.
        # Canonical attribution should come from the configured Agent (for pricing joins).
        if 'model_name' in response_metadata and not data.get("model_used"):
            data["model_used"] = response_metadata['model_name']

        # Error tracking (Phase 4 intelligent detection)
        # Extract structured error info for root cause analysis
        if response_metadata.get('error'):
            # Map error_type from response metadata
            error_type = response_metadata.get('error_type')
            if error_type:
                # Normalize error types to our standard categories
                error_type_lower = str(error_type).lower()
                if any(x in error_type_lower for x in ['rate', 'limit', '429', 'quota']):
                    data["error_type"] = "rate_limit"
                elif any(x in error_type_lower for x in ['auth', 'unauthorized', '401', '403']):
                    data["error_type"] = "auth"
                elif any(x in error_type_lower for x in ['timeout', 'connection', '5', 'transient']):
                    data["error_type"] = "transient"
                elif any(x in error_type_lower for x in ['budget', 'quota_exhausted', 'action_point']):
                    data["error_type"] = "budget"
                elif any(x in error_type_lower for x in ['tool', 'mcp']):
                    data["error_type"] = "tool_error"
                else:
                    data["error_type"] = error_type_lower[:50]  # Truncate to column size

            # Build error_details JSON
            error_details = {}
            if response_metadata.get('original_error'):
                error_details["message"] = str(response_metadata['original_error'])[:500]
            if response_metadata.get('provider'):
                error_details["provider"] = response_metadata['provider']
            if response_metadata.get('model'):
                error_details["model"] = response_metadata['model']
            if response_metadata.get('retry_after_s'):
                error_details["retry_after_s"] = response_metadata['retry_after_s']

            if error_details:
                data["error_details"] = error_details

        # Store full metadata for debugging/analysis
        # Sanitize to handle non-JSON-serializable objects like Usage
        if response_metadata:
            existing_metadata = data.get("message_metadata", {})
            existing_metadata["response_metadata"] = _sanitize_for_json(response_metadata)

            # Extract prompt metrics for top-level visibility in analytics
            if "prompt_metrics" in response_metadata:
                existing_metadata["prompt_metrics"] = response_metadata["prompt_metrics"]

            data["message_metadata"] = existing_metadata

        return data


# Singleton instance for convenience
_converter = MessageConverter()


def convert_ai_message_to_db(
    ai_message: BaseMessage,
    conversation_id: int,
    agent: Optional[Agent] = None,
    **extra_fields
) -> Dict[str, Any]:
    """
    Convenience function to convert AIMessage to database format.
    
    Uses singleton MessageConverter instance.
    
    Args:
        ai_message: LangChain message object from LLM
        conversation_id: Conversation ID
        agent: Optional agent that generated the message
        **extra_fields: Additional fields to include
    
    Returns:
        Dict of fields for Message model
    
    Example:
        >>> message_data = convert_ai_message_to_db(
        ...     ai_message=response,
        ...     conversation_id=1,
        ...     agent=agent
        ... )
        >>> message = Message(**message_data)
        >>> db.add(message)
    """
    return _converter.convert_ai_message_to_db(
        ai_message=ai_message,
        conversation_id=conversation_id,
        agent=agent,
        **extra_fields
    )


def get_agent_attribution_fields(
    agent: Optional[Agent] = None,
    agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Get consistent message attribution fields for an agent.

    IMPORTANT: Always use this helper when creating Message objects with agent attribution
    to ensure both sender_id AND source_agent_id are properly set.

    The Message model has two overlapping agent ID fields:
    - source_agent_id: ForeignKey for agent-to-agent conversations (canonical)
    - sender_id: Generic sender ID for multi-actor conversations

    Both should be set for consistency. This helper ensures they match.

    Args:
        agent: Optional Agent object
        agent_id: Optional agent ID (used if agent object not available)

    Returns:
        Dict with consistent attribution fields:
        - sender_id
        - sender_type
        - source_agent_id
        - sender (legacy field)

    Example:
        >>> from modules.conversations.message_converter import get_agent_attribution_fields
        >>> msg = Message(
        ...     conversation_id=1,
        ...     role="assistant",
        ...     content="Hello",
        ...     **get_agent_attribution_fields(agent=my_agent)
        ... )
    """
    if agent is not None:
        return {
            "sender": "agent",
            "sender_type": "agent",
            "sender_id": agent.id,
            "source_agent_id": agent.id,
        }
    elif agent_id is not None:
        return {
            "sender": "agent",
            "sender_type": "agent",
            "sender_id": agent_id,
            "source_agent_id": agent_id,
        }
    else:
        return {
            "sender": "system",
            "sender_type": "system",
            "sender_id": None,
            "source_agent_id": None,
        }


def get_user_attribution_fields(
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Get consistent message attribution fields for a user.

    Args:
        user_id: Optional user ID

    Returns:
        Dict with consistent attribution fields
    """
    return {
        "sender": "user",
        "sender_type": "user",
        "sender_id": user_id,
        "source_agent_id": None,  # Not an agent
    }

