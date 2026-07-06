"""
Response Processor Registry

Capability-driven response processing for different model output formats.
Instead of hardcoding cleanup patterns for specific models, this module
uses the capability data system to determine how to process responses.

Key concepts:
- ResponseFormat (from capability_data) describes how a model formats output
- ResponseProcessor implementations handle specific format types
- ResponseProcessorRegistry routes to the correct processor based on capabilities

Note on reasoning models (Jan 2025):
LiteLLM 1.63.0+ handles reasoning models (o1, o3, DeepSeek R1, gpt-oss, etc.)
natively by separating content from reasoning:
- response.choices[0].message.content → actual answer
- response.choices[0].message.reasoning_content → thinking/CoT
- ChatLiteLLM propagates this via additional_kwargs['reasoning_content']

Use litellm.supports_reasoning(model) for capability detection.
"""

import re
import logging
from abc import ABC, abstractmethod
from typing import Optional, List
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class ProcessedResponse:
    """Result of processing a model response."""
    content: str  # The cleaned, user-visible content
    reasoning: Optional[str] = None  # Extracted chain-of-thought (for debugging)
    was_processed: bool = False  # Whether any processing was applied
    format_detected: Optional[str] = None  # The format type that was detected


class ResponseProcessor(ABC):
    """Base class for response processors."""

    @abstractmethod
    def process(
        self,
        content: str,
        cot_start_markers: Optional[List[str]] = None,
        cot_end_markers: Optional[List[str]] = None,
    ) -> ProcessedResponse:
        """
        Process model output and extract the user-visible content.

        Args:
            content: Raw model output
            cot_start_markers: Optional list of markers that start CoT sections
            cot_end_markers: Optional list of markers that end CoT sections

        Returns:
            ProcessedResponse with cleaned content and optional reasoning
        """
        pass

    def _escape_for_regex(self, marker: str) -> str:
        """Escape a marker for use in regex, unless it's already a pattern."""
        # If marker contains regex special chars that look intentional, don't escape
        if any(c in marker for c in ['*', '+', '?', '[', ']', '(', ')']):
            return marker
        return re.escape(marker)


class PlainTextProcessor(ResponseProcessor):
    """
    Processor for models that output plain text without CoT markers.

    This is the default processor - it returns content as-is.
    """

    def process(
        self,
        content: str,
        cot_start_markers: Optional[List[str]] = None,
        cot_end_markers: Optional[List[str]] = None,
    ) -> ProcessedResponse:
        return ProcessedResponse(
            content=content.strip() if content else "",
            reasoning=None,
            was_processed=False,
            format_detected="plain"
        )


class ThinkingTagsProcessor(ResponseProcessor):
    """
    Processor for models that use XML-like thinking tags.

    Handles formats like:
    - Claude: <thinking>...</thinking>
    - DeepSeek: <think>...</think>
    - Custom: Any start/end tag pair
    """

    def process(
        self,
        content: str,
        cot_start_markers: Optional[List[str]] = None,
        cot_end_markers: Optional[List[str]] = None,
    ) -> ProcessedResponse:
        if not content:
            return ProcessedResponse(content="", format_detected="thinking_tags")

        # Default markers if not provided
        start_markers = cot_start_markers or ["<thinking>", "<think>"]
        end_markers = cot_end_markers or ["</thinking>", "</think>"]

        reasoning_parts = []
        cleaned_content = content

        # Process each start/end marker pair
        for start, end in zip(start_markers, end_markers):
            start_escaped = self._escape_for_regex(start)
            end_escaped = self._escape_for_regex(end)

            # Extract thinking blocks
            pattern = rf'{start_escaped}(.*?){end_escaped}'
            matches = re.findall(pattern, cleaned_content, re.DOTALL | re.IGNORECASE)

            for match in matches:
                reasoning_parts.append(match.strip())

            # Remove thinking blocks from content
            cleaned_content = re.sub(pattern, '', cleaned_content, flags=re.DOTALL | re.IGNORECASE)

        cleaned_content = cleaned_content.strip()

        # Handle case where entire response was thinking
        if not cleaned_content and reasoning_parts:
            logger.warning(
                "[RESPONSE_PROCESSOR] Entire response was inside thinking tags - "
                "this may indicate a model configuration issue"
            )

        reasoning = "\n---\n".join(reasoning_parts) if reasoning_parts else None

        if reasoning:
            logger.info(
                "[RESPONSE_PROCESSOR] Extracted %d thinking block(s) from response "
                "(original: %d chars, cleaned: %d chars)",
                len(reasoning_parts), len(content), len(cleaned_content)
            )

        return ProcessedResponse(
            content=cleaned_content,
            reasoning=reasoning,
            was_processed=bool(reasoning_parts),
            format_detected="thinking_tags"
        )


class StructuredCoTProcessor(ResponseProcessor):
    """
    Processor for models that use structured CoT markers.

    Handles formats like:
    - analysis...assistantcommentary...assistantfinal<actual response>

    The key difference from thinking tags is that we extract content
    AFTER a specific marker, rather than removing tagged sections.
    """

    def process(
        self,
        content: str,
        cot_start_markers: Optional[List[str]] = None,
        cot_end_markers: Optional[List[str]] = None,
    ) -> ProcessedResponse:
        if not content:
            return ProcessedResponse(content="", format_detected="structured_cot")

        # Default markers if not provided
        start_markers = cot_start_markers or ["analysis", "assistantcommentary"]
        end_markers = cot_end_markers or ["assistantfinal"]

        # Check if content contains any CoT markers
        content_lower = content.lower()
        has_start_markers = any(m.lower() in content_lower for m in start_markers)
        has_end_markers = any(m.lower() in content_lower for m in end_markers)

        if not has_start_markers and not has_end_markers:
            # No CoT markers found - return as-is
            return ProcessedResponse(
                content=content.strip(),
                reasoning=None,
                was_processed=False,
                format_detected="structured_cot"
            )

        reasoning_parts = []

        # Extract analysis blocks
        for start_marker in start_markers:
            pattern = rf'{re.escape(start_marker)}\s*(.*?)(?={"|".join(re.escape(m) for m in start_markers + end_markers)}|$)'
            matches = re.findall(pattern, content, re.IGNORECASE | re.DOTALL)
            for match in matches:
                if match.strip() and len(match.strip()) > 10:
                    reasoning_parts.append(f"[{start_marker}] {match.strip()[:1000]}")

        # Extract content after the final marker
        cleaned_content = content
        for end_marker in end_markers:
            pattern = rf'{re.escape(end_marker)}\s*(.*)'
            match = re.search(pattern, content, re.IGNORECASE | re.DOTALL)
            if match:
                cleaned_content = match.group(1).strip()
                logger.info(
                    "[RESPONSE_PROCESSOR] Extracted content after '%s' marker "
                    "(original: %d chars, cleaned: %d chars)",
                    end_marker, len(content), len(cleaned_content)
                )
                break

        # If no end marker found but we have start markers, try to find response patterns
        if cleaned_content == content and has_start_markers:
            response_patterns = [
                (r'\*\*Actions taken\*\*', 'Actions taken'),
                (r'\*\*Summary\*\*', 'Summary'),
                (r'\*\*Response\*\*', 'Response'),
                (r'\*\*Result\*\*', 'Result'),
                (r'(?:^|\n)(?:Here is|I have|I\'ve|Based on)', 'response_start'),
            ]

            for pattern, name in response_patterns:
                match = re.search(pattern, content, re.IGNORECASE | re.MULTILINE)
                if match:
                    potential_content = content[match.start():].strip()
                    # Verify it's not more CoT
                    if not any(potential_content.lower().startswith(m.lower()) for m in start_markers):
                        cleaned_content = potential_content
                        logger.info(
                            "[RESPONSE_PROCESSOR] Extracted content using '%s' pattern "
                            "(original: %d chars, cleaned: %d chars)",
                            name, len(content), len(cleaned_content)
                        )
                        break

        # If we still couldn't extract clean content, log warning
        if cleaned_content == content and has_start_markers:
            logger.warning(
                "[RESPONSE_PROCESSOR] Could not extract clean content from structured CoT. "
                "Content preview: %s...",
                content[:150].replace('\n', ' ')
            )

        reasoning = "\n".join(reasoning_parts) if reasoning_parts else None

        return ProcessedResponse(
            content=cleaned_content,
            reasoning=reasoning,
            was_processed=(cleaned_content != content),
            format_detected="structured_cot"
        )


class ReActProcessor(ResponseProcessor):
    """
    Processor for models that output ReAct-style reasoning patterns.

    Handles formats like:
    - Thought: I'll check the current platform health...
    - Action: search_available_tools
    - Action Input: {"query": "system health stats"}
    - Observation: [tool results...]
    - Final Answer: Here's what I found...

    IMPORTANT: This processor uses STRICT detection to avoid false positives.
    It only processes content when:
    1. Multiple distinct ReAct markers are present (at least 2 of: Thought, Action, Observation)
    2. The markers appear at the START of lines (not embedded in text)
    3. Content is NOT inside code blocks or JSON structures

    This prevents stripping legitimate content that happens to contain
    words like "Thought" or "Action" in schemas, documentation, or conversation.
    """

    # Strict line-start patterns for ReAct markers
    # These must appear at the very start of a line (after optional whitespace)
    MARKER_THOUGHT = re.compile(r'^\s*Thought:\s+', re.IGNORECASE | re.MULTILINE)
    MARKER_ACTION = re.compile(r'^\s*Action:\s+', re.IGNORECASE | re.MULTILINE)
    MARKER_ACTION_INPUT = re.compile(r'^\s*Action\s*Input:\s*', re.IGNORECASE | re.MULTILINE)
    MARKER_OBSERVATION = re.compile(r'^\s*Observation:\s*', re.IGNORECASE | re.MULTILINE)
    MARKER_FINAL_ANSWER = re.compile(r'^\s*Final\s*Answer:\s*', re.IGNORECASE | re.MULTILINE)

    def _is_inside_code_block(self, content: str, position: int) -> bool:
        """Check if a position is inside a markdown code block."""
        # Count code block delimiters before this position
        before = content[:position]
        # Triple backticks
        triple_count = before.count('```')
        if triple_count % 2 == 1:
            return True
        # Also check for indented code (4+ spaces at line start)
        lines_before = before.rsplit('\n', 1)
        if len(lines_before) > 1:
            last_line = lines_before[1]
            if last_line.startswith('    ') or last_line.startswith('\t'):
                return True
        return False

    def _count_react_markers(self, content: str) -> dict:
        """
        Count distinct ReAct markers in content, excluding those in code blocks.
        Returns dict with marker types and their counts.
        """
        counts = {
            'thought': 0,
            'action': 0,
            'action_input': 0,
            'observation': 0,
            'final_answer': 0,
        }

        for match in self.MARKER_THOUGHT.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                counts['thought'] += 1

        for match in self.MARKER_ACTION.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                # Make sure it's not "Action Input:" which is a different marker
                if not self.MARKER_ACTION_INPUT.match(content[match.start():]):
                    counts['action'] += 1

        for match in self.MARKER_ACTION_INPUT.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                counts['action_input'] += 1

        for match in self.MARKER_OBSERVATION.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                counts['observation'] += 1

        for match in self.MARKER_FINAL_ANSWER.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                counts['final_answer'] += 1

        return counts

    def _looks_like_react_trace(self, counts: dict) -> bool:
        """
        Determine if the marker counts indicate a genuine ReAct trace.

        A genuine ReAct trace has:
        - At least one Thought marker
        - At least one Action OR Observation marker
        - OR a Final Answer marker with at least one other marker

        Single occurrences of "Thought:" alone could be legitimate content.
        """
        has_thought = counts['thought'] > 0
        has_action = counts['action'] > 0 or counts['action_input'] > 0
        has_observation = counts['observation'] > 0
        has_final = counts['final_answer'] > 0

        # Strong signal: Final Answer with Thought
        if has_final and has_thought:
            return True

        # Strong signal: Thought + Action sequence
        if has_thought and has_action:
            return True

        # Strong signal: Thought + Observation (completed reasoning)
        if has_thought and has_observation:
            return True

        # Multiple thoughts suggest iterative reasoning
        if counts['thought'] >= 2:
            return True

        # Final answer alone with action/observation
        if has_final and (has_action or has_observation):
            return True

        return False

    def process(
        self,
        content: str,
        cot_start_markers: Optional[List[str]] = None,
        cot_end_markers: Optional[List[str]] = None,
    ) -> ProcessedResponse:
        if not content:
            return ProcessedResponse(content="", format_detected="react")

        # Count ReAct markers (excluding those in code blocks)
        marker_counts = self._count_react_markers(content)

        # Check if this looks like a genuine ReAct trace
        if not self._looks_like_react_trace(marker_counts):
            # Not enough evidence of ReAct format - return as-is
            logger.debug(
                "[RESPONSE_PROCESSOR] ReAct check: insufficient markers %s, returning as-is",
                marker_counts
            )
            return ProcessedResponse(
                content=content.strip(),
                reasoning=None,
                was_processed=False,
                format_detected="react"
            )

        logger.debug(
            "[RESPONSE_PROCESSOR] ReAct trace detected with markers: %s",
            marker_counts
        )

        # Try to extract Final Answer first (most reliable)
        final_match = None
        for match in self.MARKER_FINAL_ANSWER.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                final_match = match
                # Use the LAST Final Answer if there are multiple
                # (some models do multiple reasoning rounds)

        if final_match:
            # Extract everything after "Final Answer:"
            final_answer = content[final_match.end():].strip()

            # Check if there's another ReAct cycle after this Final Answer
            # (would indicate we grabbed wrong one - use last match logic above)
            subsequent_thought = self.MARKER_THOUGHT.search(final_answer)
            if subsequent_thought and not self._is_inside_code_block(final_answer, subsequent_thought.start()):
                # There's more reasoning after - truncate at the next Thought
                final_answer = final_answer[:subsequent_thought.start()].strip()

            # Extract the reasoning portion for debugging
            reasoning = content[:final_match.start()].strip()

            if final_answer:
                logger.info(
                    "[RESPONSE_PROCESSOR] Extracted Final Answer from ReAct trace "
                    "(original: %d chars, cleaned: %d chars)",
                    len(content), len(final_answer)
                )
                return ProcessedResponse(
                    content=final_answer,
                    reasoning=reasoning if reasoning else None,
                    was_processed=True,
                    format_detected="react"
                )

        # No Final Answer - try to find content after the last Observation
        # This handles cases where the model outputs the answer after observation
        # without explicitly saying "Final Answer:"
        last_observation_end = 0
        for match in self.MARKER_OBSERVATION.finditer(content):
            if not self._is_inside_code_block(content, match.start()):
                # Find where this observation block ends
                # Look for the next marker or significant content break
                obs_start = match.end()
                next_thought = self.MARKER_THOUGHT.search(content[obs_start:])

                if next_thought:
                    # Another reasoning cycle - this observation ends at next Thought
                    obs_end = obs_start + next_thought.start()
                else:
                    # No more Thought markers - find where observation value ends
                    # Look for double newline (paragraph break) or just end of line for JSON
                    obs_text = content[obs_start:]

                    # Check if observation is JSON (starts with { or [)
                    obs_stripped = obs_text.lstrip()
                    if obs_stripped.startswith('{') or obs_stripped.startswith('['):
                        # Find matching closing brace/bracket
                        brace_count = 0
                        bracket_count = 0
                        for i, char in enumerate(obs_stripped):
                            if char == '{':
                                brace_count += 1
                            elif char == '}':
                                brace_count -= 1
                            elif char == '[':
                                bracket_count += 1
                            elif char == ']':
                                bracket_count -= 1

                            if (obs_stripped[0] == '{' and brace_count == 0) or \
                               (obs_stripped[0] == '[' and bracket_count == 0):
                                # Found end of JSON
                                json_end = i + 1
                                # Account for leading whitespace
                                leading_ws = len(obs_text) - len(obs_stripped)
                                obs_end = obs_start + leading_ws + json_end
                                break
                        else:
                            obs_end = len(content)
                    else:
                        # Look for paragraph break (double newline)
                        para_break = obs_text.find('\n\n')
                        if para_break > 0:
                            obs_end = obs_start + para_break
                        else:
                            obs_end = len(content)

                last_observation_end = max(last_observation_end, obs_end)

        # If we have content after all observations that isn't more ReAct markers
        if last_observation_end > 0:
            remaining = content[last_observation_end:].strip()
            # Check it's not just more markers
            if remaining and not self.MARKER_THOUGHT.match(remaining):
                # Check for common response patterns that indicate actual answer
                response_indicators = [
                    remaining.lower().startswith('here'),
                    remaining.lower().startswith('based on'),
                    remaining.lower().startswith('the '),
                    remaining.lower().startswith('i '),
                    remaining.startswith('**'),  # Markdown bold (common in summaries)
                    remaining.startswith('1.'),  # Numbered list
                    remaining.startswith('- '),  # Bullet list
                ]
                if any(response_indicators) or len(remaining) > 50:
                    logger.info(
                        "[RESPONSE_PROCESSOR] Extracted content after ReAct observations "
                        "(original: %d chars, cleaned: %d chars)",
                        len(content), len(remaining)
                    )
                    return ProcessedResponse(
                        content=remaining,
                        reasoning=content[:last_observation_end].strip(),
                        was_processed=True,
                        format_detected="react"
                    )

        # Couldn't cleanly extract - return original with warning
        logger.warning(
            "[RESPONSE_PROCESSOR] ReAct trace detected but could not extract clean answer. "
            "Markers: %s. Returning original content.",
            marker_counts
        )
        return ProcessedResponse(
            content=content.strip(),
            reasoning=None,
            was_processed=False,
            format_detected="react"
        )


class ResponseProcessorRegistry:
    """
    Registry for response processors based on model capabilities.

    Usage:
        from modules.conversations.response_processors import ResponseProcessorRegistry

        # Get processor for a model
        processor = ResponseProcessorRegistry.get_processor("openrouter", "openai/gpt-oss-120b")

        # Process response
        result = processor.process(raw_content)
        clean_content = result.content
        reasoning = result.reasoning
    """

    _processors = {
        "plain": PlainTextProcessor,
        "thinking_tags": ThinkingTagsProcessor,
        "structured_cot": StructuredCoTProcessor,
        "xml_tags": ThinkingTagsProcessor,  # Alias - same logic
        "react": ReActProcessor,  # ReAct-style reasoning patterns
    }

    @classmethod
    def get_processor(cls, provider: str, model_name: str) -> ResponseProcessor:
        """
        Get the appropriate response processor for a model.

        Args:
            provider: Provider name (e.g., "openrouter", "anthropic")
            model_name: Model name (e.g., "openai/gpt-oss-120b", "claude-3-5-sonnet")

        Returns:
            ResponseProcessor instance configured for the model
        """
        try:
            from modules.providers.capability_data import get_capability_manager

            cap_manager = get_capability_manager()
            response_format = cap_manager.get_response_format(provider, model_name)

            format_type = response_format.format_type
            processor_class = cls._processors.get(format_type, PlainTextProcessor)

            logger.debug(
                "[RESPONSE_PROCESSOR] Using %s processor for %s/%s",
                format_type, provider, model_name
            )

            return processor_class()

        except Exception as e:
            logger.warning(
                "[RESPONSE_PROCESSOR] Failed to get processor for %s/%s: %s. Using plain text.",
                provider, model_name, e
            )
            return PlainTextProcessor()

    @classmethod
    def process_response(
        cls,
        content: str,
        provider: str,
        model_name: str
    ) -> ProcessedResponse:
        """
        Convenience method to process a response in one call.

        Note: For reasoning models (o1, o3, DeepSeek R1, gpt-oss, etc.),
        LiteLLM already separates content from reasoning_content. This
        processor handles cases where CoT markers appear in the content
        field itself (e.g., Anthropic's <thinking> tags).

        Args:
            content: Raw model output
            provider: Provider name
            model_name: Model name

        Returns:
            ProcessedResponse with cleaned content and optional reasoning
        """
        try:
            from modules.providers.capability_data import get_capability_manager

            cap_manager = get_capability_manager()
            response_format = cap_manager.get_response_format(provider, model_name)

            processor = cls.get_processor(provider, model_name)
            return processor.process(
                content,
                cot_start_markers=response_format.cot_start_markers,
                cot_end_markers=response_format.cot_end_markers
            )

        except Exception as e:
            logger.warning(
                "[RESPONSE_PROCESSOR] Error processing response for %s/%s: %s",
                provider, model_name, e
            )
            return ProcessedResponse(
                content=content.strip() if content else "",
                reasoning=None,
                was_processed=False,
                format_detected="error"
            )

    @classmethod
    def register_processor(cls, format_type: str, processor_class: type):
        """
        Register a custom processor for a format type.

        Args:
            format_type: Format type identifier
            processor_class: ResponseProcessor subclass
        """
        if not issubclass(processor_class, ResponseProcessor):
            raise ValueError(f"processor_class must be a ResponseProcessor subclass")
        cls._processors[format_type] = processor_class
        logger.info("[RESPONSE_PROCESSOR] Registered processor for format: %s", format_type)
