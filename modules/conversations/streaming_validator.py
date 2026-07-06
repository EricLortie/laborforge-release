"""
Streaming Chunk Validator

Capability-driven validation and processing for streaming LLM responses.
Handles partial content, CoT markers that span chunks, encoding issues,
and model-specific streaming behaviors.

Key concepts:
- StreamingState tracks context across chunks for a single stream session
- ChunkValidator validates individual chunks and tracks CoT state
- Integrates with ResponseProcessorRegistry for capability-driven cleanup

Note on LiteLLM 1.63+ and reasoning models:
For reasoning models (o1, o3, DeepSeek R1, Anthropic with thinking), LiteLLM
automatically separates content from reasoning:
- response.choices[0].message.content → actual answer
- response.choices[0].message.reasoning_content → thinking/CoT (string)
- response.choices[0].message.thinking_blocks → Anthropic structured thinking

This validator handles cases where:
1. The model streams thinking tags that need real-time filtering
2. Legacy models that don't use LiteLLM's reasoning separation
3. Partial tag handling across chunk boundaries
"""

import re
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, Tuple
from enum import Enum

# Import TRACE level support
from modules.log_handlers_utils import TRACE_LEVEL  # noqa: F401 - registers TRACE level

logger = logging.getLogger(__name__)


class StreamingStateType(Enum):
    """State of the streaming session."""
    NORMAL = "normal"           # Normal content streaming
    IN_COT = "in_cot"           # Currently inside a CoT block
    BUFFERING = "buffering"     # Buffering content (might be CoT start)
    ERROR = "error"             # Error state


@dataclass
class StreamingState:
    """
    Tracks state across chunks in a streaming session.

    This enables proper handling of CoT markers that may span multiple chunks.
    For example, if "<think" arrives in one chunk and "ing>" in the next,
    we need to buffer and detect the full marker.
    """
    state: StreamingStateType = StreamingStateType.NORMAL
    buffer: str = ""                    # Buffered content awaiting marker detection
    accumulated_cot: str = ""           # Accumulated CoT content (for debugging)
    accumulated_content: str = ""       # Accumulated user-visible content
    cot_depth: int = 0                  # Nested CoT depth (for nested tags)
    chunks_processed: int = 0           # Number of chunks processed
    errors: List[str] = field(default_factory=list)  # Any errors encountered

    # Current session's CoT markers (set from capabilities)
    cot_start_markers: List[str] = field(default_factory=list)
    cot_end_markers: List[str] = field(default_factory=list)
    cot_format_type: str = "plain"      # "plain", "thinking_tags", "structured_cot"

    # LiteLLM 1.63+ reasoning model handling
    litellm_handles_reasoning: bool = False  # Whether LiteLLM separates reasoning_content
    thinking_blocks_received: int = 0        # Count of Anthropic thinking_blocks received


@dataclass
class ValidatedChunk:
    """Result of validating/processing a streaming chunk."""
    content: str                        # Cleaned content to emit
    is_valid: bool = True               # Whether chunk was valid
    is_cot: bool = False                # Whether this chunk is CoT (should not emit)
    should_emit: bool = True            # Whether to emit this chunk
    buffered: bool = False              # Whether content was buffered
    error: Optional[str] = None         # Error message if invalid
    original_content: str = ""          # Original content before processing


class StreamingChunkValidator:
    """
    Validates and processes streaming chunks using capability-driven logic.

    Usage:
        validator = StreamingChunkValidator("openrouter", "openai/gpt-oss-120b")

        for chunk in stream:
            result = validator.process_chunk(chunk)
            if result.should_emit:
                yield result.content

        # Get any buffered content at end of stream
        final = validator.finalize()
        if final:
            yield final
    """

    # Maximum buffer size before forcing output
    MAX_BUFFER_SIZE = 500

    # Partial marker detection patterns (potential start of CoT markers)
    PARTIAL_MARKER_PATTERN = re.compile(r'<[^>]*$|<\|[^|]*$')

    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ):
        """
        Initialize validator with model capabilities.

        Args:
            provider: Provider name (e.g., "openrouter", "anthropic")
            model: Model name (e.g., "openai/gpt-oss-120b")
        """
        self.provider = provider
        self.model = model
        self.state = StreamingState()

        # Load capabilities if provider/model specified
        if provider and model:
            self._load_capabilities()

    def _load_capabilities(self):
        """Load response format capabilities for the model."""
        try:
            from modules.providers.capability_data import get_capability_manager

            cap_manager = get_capability_manager()
            response_format = cap_manager.get_response_format(self.provider, self.model)

            self.state.cot_format_type = response_format.format_type
            self.state.cot_start_markers = response_format.cot_start_markers or []
            self.state.cot_end_markers = response_format.cot_end_markers or []

            # Check if LiteLLM natively handles reasoning separation for this model
            # If so, we can skip tag-based filtering (LiteLLM already separates reasoning_content)
            self.state.litellm_handles_reasoning = self._check_litellm_reasoning_support()

            logger.log(TRACE_LEVEL,
                "[STREAMING_VALIDATOR] Loaded capabilities for %s/%s: format=%s, markers=%s/%s, "
                "litellm_handles_reasoning=%s",
                self.provider, self.model, self.state.cot_format_type,
                self.state.cot_start_markers, self.state.cot_end_markers,
                self.state.litellm_handles_reasoning
            )

        except Exception as e:
            logger.warning(
                "[STREAMING_VALIDATOR] Failed to load capabilities for %s/%s: %s",
                self.provider, self.model, e
            )
            # Default to no CoT handling
            self.state.cot_format_type = "plain"

    def _check_litellm_reasoning_support(self) -> bool:
        """
        Check if LiteLLM natively handles reasoning separation for this model.

        LiteLLM 1.63+ separates reasoning_content from content for models like:
        - OpenAI o1, o3
        - DeepSeek Reasoner
        - Anthropic with extended thinking

        When LiteLLM handles reasoning, the content field only contains the
        actual response, and we don't need to filter thinking tags ourselves.
        """
        try:
            import litellm
            if hasattr(litellm, 'supports_reasoning'):
                litellm_model = f"{self.provider}/{self.model}"
                return litellm.supports_reasoning(model=litellm_model)
        except Exception:
            pass
        return False

    def process_chunk(self, content: str) -> ValidatedChunk:
        """
        Process a streaming chunk.

        Args:
            content: Raw chunk content from LLM

        Returns:
            ValidatedChunk with processed content and metadata
        """
        self.state.chunks_processed += 1

        # Validate basic chunk structure
        validation_result = self._validate_chunk(content)
        if not validation_result.is_valid:
            return validation_result

        # If LiteLLM handles reasoning separation natively, skip tag-based filtering
        # The content we receive will already be the clean response
        if self.state.litellm_handles_reasoning:
            return self._process_plain_chunk(content)

        # Handle based on format type
        if self.state.cot_format_type == "thinking_tags":
            return self._process_thinking_tags_chunk(content)
        elif self.state.cot_format_type == "structured_cot":
            return self._process_structured_cot_chunk(content)
        else:
            # Plain text - minimal processing
            return self._process_plain_chunk(content)

    def process_thinking_blocks(self, thinking_blocks: List[Dict[str, Any]]) -> None:
        """
        Process Anthropic thinking_blocks from LiteLLM.

        LiteLLM 1.63+ provides Anthropic's extended thinking as structured blocks:
        [{"type": "thinking", "thinking": "...", "signature": "..."}]

        This is separate from the content stream, so we just log it for
        observability rather than filtering it.

        Args:
            thinking_blocks: List of thinking block dictionaries from LiteLLM
        """
        if not thinking_blocks:
            return

        self.state.thinking_blocks_received += len(thinking_blocks)

        total_thinking_chars = 0
        for block in thinking_blocks:
            thinking_text = block.get("thinking", "")
            if thinking_text:
                total_thinking_chars += len(thinking_text)
                self.state.accumulated_cot += thinking_text + "\n"

        logger.info(
            "[STREAMING_VALIDATOR] Received %d Anthropic thinking_blocks "
            "(%d total chars of reasoning)",
            len(thinking_blocks), total_thinking_chars
        )

    def _validate_chunk(self, content: str) -> ValidatedChunk:
        """Basic validation of chunk content."""
        if content is None:
            return ValidatedChunk(
                content="",
                is_valid=False,
                should_emit=False,
                error="Chunk content is None",
                original_content=""
            )

        if not isinstance(content, str):
            try:
                content = str(content)
            except Exception as e:
                return ValidatedChunk(
                    content="",
                    is_valid=False,
                    should_emit=False,
                    error=f"Could not convert chunk to string: {e}",
                    original_content=repr(content)
                )

        # Handle encoding issues
        try:
            # Ensure content is valid UTF-8
            content.encode('utf-8').decode('utf-8')
        except UnicodeError as e:
            logger.warning("[STREAMING_VALIDATOR] Unicode error in chunk: %s", e)
            # Try to clean up invalid characters
            content = content.encode('utf-8', errors='replace').decode('utf-8')

        return ValidatedChunk(
            content=content,
            is_valid=True,
            should_emit=True,
            original_content=content
        )

    def _process_plain_chunk(self, content: str) -> ValidatedChunk:
        """Process chunk for plain text format (no CoT handling)."""
        # Apply basic cleaning (internal tokens, JSON wrapping)
        cleaned = self._basic_clean(content)

        return ValidatedChunk(
            content=cleaned,
            is_valid=True,
            should_emit=bool(cleaned),
            original_content=content
        )

    def _process_thinking_tags_chunk(self, content: str) -> ValidatedChunk:
        """
        Process chunk for thinking tags format (e.g., <thinking>...</thinking>).

        Handles:
        - Complete tags within chunk
        - Partial tags at chunk boundaries
        - Nested tags
        """
        # Combine with any buffered content
        working_content = self.state.buffer + content
        self.state.buffer = ""

        output_content = ""
        remaining = working_content

        while remaining:
            if self.state.state == StreamingStateType.IN_COT:
                # Currently inside CoT - look for end marker
                end_pos, end_marker = self._find_marker(remaining, self.state.cot_end_markers)

                if end_pos == -1:
                    # No end marker found - all remaining is CoT
                    self.state.accumulated_cot += remaining

                    # Check for partial end marker at end
                    if self._has_partial_marker(remaining):
                        # Buffer potential partial marker
                        self.state.buffer = remaining[-20:]  # Keep last 20 chars
                        self.state.accumulated_cot = self.state.accumulated_cot[:-20]

                    remaining = ""
                else:
                    # Found end marker
                    self.state.accumulated_cot += remaining[:end_pos]
                    remaining = remaining[end_pos + len(end_marker):]
                    self.state.cot_depth -= 1

                    if self.state.cot_depth <= 0:
                        self.state.state = StreamingStateType.NORMAL
                        self.state.cot_depth = 0
                        logger.log(TRACE_LEVEL,
                            "[STREAMING_VALIDATOR] Exited CoT block, accumulated %d chars",
                            len(self.state.accumulated_cot)
                        )
            else:
                # Normal state - look for start marker
                start_pos, start_marker = self._find_marker(remaining, self.state.cot_start_markers)

                if start_pos == -1:
                    # No start marker - check for partial marker at end
                    if self._has_partial_marker(remaining):
                        # Buffer potential partial marker
                        partial_start = self._find_partial_marker_start(remaining)
                        output_content += remaining[:partial_start]
                        self.state.buffer = remaining[partial_start:]
                        remaining = ""
                    else:
                        # All content is normal output
                        output_content += remaining
                        remaining = ""
                else:
                    # Found start marker
                    output_content += remaining[:start_pos]
                    remaining = remaining[start_pos + len(start_marker):]
                    self.state.state = StreamingStateType.IN_COT
                    self.state.cot_depth += 1
                    self.state.accumulated_cot = ""
                    logger.log(TRACE_LEVEL,"[STREAMING_VALIDATOR] Entered CoT block")

        # Clean the output content
        cleaned = self._basic_clean(output_content)
        self.state.accumulated_content += cleaned

        return ValidatedChunk(
            content=cleaned,
            is_valid=True,
            is_cot=False,
            should_emit=bool(cleaned),
            buffered=bool(self.state.buffer),
            original_content=content
        )

    def _process_structured_cot_chunk(self, content: str) -> ValidatedChunk:
        """
        Process chunk for structured CoT format (e.g., analysis...assistantfinal).

        This format uses markers like "analysis", "assistantcommentary", "assistantfinal"
        without explicit delimiters. Content after the final marker is the response.
        """
        # Combine with buffered content
        working_content = self.state.buffer + content
        self.state.buffer = ""

        # Check if we're still accumulating analysis
        if self.state.state == StreamingStateType.IN_COT:
            # Look for end marker (assistantfinal, etc.)
            end_pos, end_marker = self._find_marker(
                working_content.lower(),
                [m.lower() for m in self.state.cot_end_markers]
            )

            if end_pos != -1:
                # Found end marker - content after is the actual response
                self.state.accumulated_cot += working_content[:end_pos]
                output_content = working_content[end_pos + len(end_marker):]
                self.state.state = StreamingStateType.NORMAL
                logger.log(TRACE_LEVEL,
                    "[STREAMING_VALIDATOR] Found end marker '%s', extracted response",
                    end_marker
                )
            else:
                # Still in CoT - accumulate
                self.state.accumulated_cot += working_content
                output_content = ""
        else:
            # Check if this chunk starts CoT section
            start_pos, start_marker = self._find_marker(
                working_content.lower(),
                [m.lower() for m in self.state.cot_start_markers]
            )

            if start_pos == 0 or (start_pos != -1 and working_content[:start_pos].strip() == ""):
                # Content starts with CoT marker
                self.state.state = StreamingStateType.IN_COT

                # Check for end marker in same chunk
                remaining = working_content[start_pos + len(start_marker):]
                end_pos, end_marker = self._find_marker(
                    remaining.lower(),
                    [m.lower() for m in self.state.cot_end_markers]
                )

                if end_pos != -1:
                    # Both markers in same chunk
                    self.state.accumulated_cot = remaining[:end_pos]
                    output_content = remaining[end_pos + len(end_marker):]
                    self.state.state = StreamingStateType.NORMAL
                else:
                    # Only start marker - buffer the rest
                    self.state.accumulated_cot = remaining
                    output_content = ""
            else:
                # Normal content (no CoT markers at start)
                output_content = working_content

        # Clean and emit
        cleaned = self._basic_clean(output_content)

        return ValidatedChunk(
            content=cleaned,
            is_valid=True,
            is_cot=self.state.state == StreamingStateType.IN_COT,
            should_emit=bool(cleaned),
            original_content=content
        )

    def _find_marker(self, content: str, markers: List[str]) -> Tuple[int, str]:
        """Find the first occurrence of any marker in content."""
        first_pos = -1
        found_marker = ""

        for marker in markers:
            pos = content.find(marker)
            if pos != -1 and (first_pos == -1 or pos < first_pos):
                first_pos = pos
                found_marker = marker

        return first_pos, found_marker

    def _has_partial_marker(self, content: str) -> bool:
        """Check if content ends with a potential partial marker."""
        if not content:
            return False

        # Check for partial XML-style markers
        if self.PARTIAL_MARKER_PATTERN.search(content):
            return True

        # Check if content ends with partial start marker
        for marker in self.state.cot_start_markers + self.state.cot_end_markers:
            for i in range(1, len(marker)):
                if content.endswith(marker[:i]):
                    return True

        return False

    def _find_partial_marker_start(self, content: str) -> int:
        """Find where a potential partial marker starts."""
        # Look for < near the end
        for i in range(len(content) - 1, max(0, len(content) - 20), -1):
            if content[i] == '<':
                return i

        # Check for partial markers from capability list
        for marker in self.state.cot_start_markers + self.state.cot_end_markers:
            for prefix_len in range(len(marker) - 1, 0, -1):
                prefix = marker[:prefix_len]
                if content.endswith(prefix):
                    return len(content) - prefix_len

        return len(content)

    def _basic_clean(self, content: str) -> str:
        """Apply basic cleaning to content (encoding, internal tokens)."""
        if not content:
            return ""

        # Remove internal channel/call tokens (e.g., <|channel|>, <|start|>)
        content = re.sub(r'<\|[^|]+\|>', '', content)

        # Remove null bytes and other control characters (except newlines/tabs)
        content = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', content)

        return content

    def finalize(self) -> str:
        """
        Finalize streaming session and return any buffered content.

        Call this at the end of the stream to ensure all content is emitted.
        """
        final_content = ""

        # Emit any buffered content
        if self.state.buffer:
            final_content = self._basic_clean(self.state.buffer)
            self.state.buffer = ""

        # If we ended while in CoT state, log warning
        if self.state.state == StreamingStateType.IN_COT:
            logger.warning(
                "[STREAMING_VALIDATOR] Stream ended while inside CoT block. "
                "Accumulated CoT: %d chars",
                len(self.state.accumulated_cot)
            )

        extra_info = ""
        if self.state.thinking_blocks_received > 0:
            extra_info = f", {self.state.thinking_blocks_received} thinking_blocks"
        if self.state.litellm_handles_reasoning:
            extra_info += ", litellm_reasoning=true"

        logger.info(
            "[STREAMING_VALIDATOR] Finalized stream: %d chunks, %d total content chars, %d CoT chars%s",
            self.state.chunks_processed,
            len(self.state.accumulated_content),
            len(self.state.accumulated_cot),
            extra_info
        )

        return final_content

    def get_accumulated_cot(self) -> str:
        """Get accumulated CoT content (for debugging/logging)."""
        return self.state.accumulated_cot


def create_streaming_validator(
    provider: Optional[str] = None,
    model: Optional[str] = None
) -> StreamingChunkValidator:
    """
    Factory function to create a streaming validator for a model.

    Args:
        provider: Provider name
        model: Model name

    Returns:
        Configured StreamingChunkValidator
    """
    return StreamingChunkValidator(provider, model)
