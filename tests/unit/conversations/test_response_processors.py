"""
Tests for response processors, particularly the ReActProcessor.

These tests ensure that:
1. ReAct-style reasoning traces are properly cleaned
2. Legitimate content containing words like "Thought" or "Action" is NOT stripped
3. Code blocks and JSON content are preserved
4. Edge cases are handled gracefully
"""

import pytest
from modules.conversations.response_processors import (
    ReActProcessor,
    ThinkingTagsProcessor,
    StructuredCoTProcessor,
    PlainTextProcessor,
    ResponseProcessorRegistry,
)


class TestReActProcessor:
    """Tests for the ReActProcessor class."""

    @pytest.fixture
    def processor(self):
        return ReActProcessor()

    # =========================================================================
    # POSITIVE CASES: Content that SHOULD be processed
    # =========================================================================

    def test_basic_react_trace_with_final_answer(self, processor):
        """Standard ReAct trace with Final Answer should extract the answer."""
        content = """Thought: I need to check the system health.
Action: get_system_health
Action Input: {}
Observation: {"status": "healthy", "uptime": "24h"}
Final Answer: The system is healthy with 24 hours of uptime."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "The system is healthy" in result.content
        assert "Thought:" not in result.content
        assert "Action:" not in result.content
        assert result.reasoning is not None

    def test_react_trace_multiple_rounds(self, processor):
        """Multiple reasoning rounds should still extract final answer."""
        content = """Thought: First I'll check health.
Action: get_health
Observation: healthy
Thought: Now I'll check stats.
Action: get_stats
Observation: {"users": 100}
Final Answer: System is healthy with 100 users."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "System is healthy with 100 users" in result.content
        assert "Thought:" not in result.content

    def test_react_with_uppercase_markers(self, processor):
        """UPPERCASE markers should be handled."""
        content = """THOUGHT: Checking status.
ACTION: check_status
OBSERVATION: All good.
FINAL ANSWER: Everything is operational."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "Everything is operational" in result.content

    def test_react_with_mixed_case(self, processor):
        """Mixed case markers should be handled."""
        content = """Thought: Starting investigation.
action: investigate
Observation: Found issue.
final answer: The issue has been identified and documented."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "identified and documented" in result.content

    # =========================================================================
    # NEGATIVE CASES: Content that should NOT be processed
    # =========================================================================

    def test_schema_with_action_field_not_stripped(self, processor):
        """JSON schema with 'action' field should NOT be stripped."""
        content = """Here's the API response schema:
```json
{
  "action": "create_user",
  "thought_process": "validation",
  "observation_time": "2024-01-01"
}
```
This schema defines the standard request format."""

        result = processor.process(content)

        assert result.was_processed is False
        assert '"action": "create_user"' in result.content
        assert '"thought_process"' in result.content

    def test_documentation_about_react_not_stripped(self, processor):
        """Documentation discussing the ReAct pattern should be preserved."""
        content = """The ReAct pattern consists of:
- Thought: where the model reasons
- Action: where it decides what to do
- Observation: the result of the action

This is different from chain-of-thought prompting."""

        result = processor.process(content)

        # This should NOT be processed as a ReAct trace because the markers
        # are embedded in explanatory text, not at line starts
        assert "Thought: where the model reasons" in result.content
        assert "Action: where it decides" in result.content

    def test_single_thought_word_not_stripped(self, processor):
        """Single occurrence of 'Thought:' shouldn't trigger processing."""
        content = """My thought process for this solution:

Thought: We should consider performance implications.

The above consideration led me to choose Redis for caching."""

        result = processor.process(content)

        # Single Thought without Action/Observation shouldn't be processed
        assert result.was_processed is False
        assert "Thought: We should consider" in result.content

    def test_code_block_with_markers_preserved(self, processor):
        """Code blocks containing marker-like strings should be preserved."""
        content = """Here's the implementation:

```python
def process_action():
    # Thought: this handles user actions
    action = get_action()
    observation = observe(action)
    return observation
```

The code above implements the core logic."""

        result = processor.process(content)

        assert result.was_processed is False
        assert "def process_action():" in result.content
        assert "# Thought: this handles user actions" in result.content

    def test_inline_mentions_not_stripped(self, processor):
        """Inline mentions of these words in sentences should be preserved."""
        content = """The agent's thought was to investigate further.
The action taken was appropriate for the situation.
My observation is that the system performed well.
The final answer depends on the context."""

        result = processor.process(content)

        # These are not line-start markers, so shouldn't be processed
        assert result.was_processed is False
        assert "thought was to investigate" in result.content
        assert "action taken was appropriate" in result.content

    def test_yaml_config_not_stripped(self, processor):
        """YAML config with action/thought keys should be preserved."""
        content = """Configure the workflow:

```yaml
steps:
  - action: deploy
    thought: verify first
    observation: check logs
```

Apply this configuration to enable the workflow."""

        result = processor.process(content)

        assert result.was_processed is False
        assert "action: deploy" in result.content

    def test_plain_text_response(self, processor):
        """Plain text without any ReAct markers should pass through."""
        content = """The system is currently healthy. All services are operational
and responding within expected latency thresholds. No incidents have been
reported in the last 24 hours."""

        result = processor.process(content)

        assert result.was_processed is False
        assert result.content == content.strip()

    # =========================================================================
    # EDGE CASES
    # =========================================================================

    def test_empty_content(self, processor):
        """Empty content should return empty result."""
        result = processor.process("")
        assert result.content == ""
        assert result.was_processed is False

    def test_none_content(self, processor):
        """None content should return empty result."""
        result = processor.process(None)
        assert result.content == ""

    def test_final_answer_with_markdown(self, processor):
        """Final answer containing markdown should be preserved."""
        content = """Thought: I'll summarize the findings.
Action: generate_report
Observation: Report generated successfully.
Final Answer: ## Summary

Here are the key findings:

1. **Performance**: Excellent
2. **Stability**: Good
3. **Security**: No issues

The system meets all requirements."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "## Summary" in result.content
        assert "**Performance**" in result.content
        assert "Thought:" not in result.content

    def test_partial_react_trace_no_final_answer(self, processor):
        """ReAct trace without Final Answer should try to extract content."""
        content = """Thought: Let me check the status.
Action: check_status
Observation: {"healthy": true, "message": "All systems operational"}

Based on my investigation, all systems are operational and healthy."""

        result = processor.process(content)

        # Should extract the content after Observation
        assert result.was_processed is True
        assert "all systems are operational" in result.content.lower()

    def test_react_trace_inside_larger_response(self, processor):
        """ReAct trace embedded in larger response should be handled."""
        content = """I'll investigate this for you.

Thought: First, let me check the health.
Action: get_health
Observation: healthy
Final Answer: The system is healthy and all services are running normally.

Let me know if you need anything else!"""

        result = processor.process(content)

        assert result.was_processed is True
        # Should extract Final Answer content
        assert "system is healthy" in result.content.lower()


class TestThinkingTagsProcessor:
    """Tests for the ThinkingTagsProcessor class."""

    @pytest.fixture
    def processor(self):
        return ThinkingTagsProcessor()

    def test_basic_thinking_tags(self, processor):
        """Basic <thinking> tags should be stripped."""
        content = """<thinking>
Let me analyze this problem carefully.
The user wants to know about system health.
</thinking>

The system is currently healthy and operational."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "<thinking>" not in result.content
        assert "The system is currently healthy" in result.content
        assert result.reasoning is not None

    def test_think_tags_deepseek_style(self, processor):
        """DeepSeek-style <think> tags should be stripped."""
        content = """<think>
Processing the request...
</think>

Here is your answer."""

        result = processor.process(content)

        assert result.was_processed is True
        assert "<think>" not in result.content
        assert "Here is your answer" in result.content

    def test_no_thinking_tags(self, processor):
        """Content without thinking tags should pass through."""
        content = "This is a normal response without any thinking tags."

        result = processor.process(content)

        assert result.was_processed is False
        assert result.content == content


class TestResponseProcessorRegistry:
    """Tests for the ResponseProcessorRegistry class."""

    def test_get_plain_processor(self):
        """Should return PlainTextProcessor for unknown format."""
        processor = ResponseProcessorRegistry._processors.get("plain")
        assert processor == PlainTextProcessor

    def test_get_thinking_tags_processor(self):
        """Should return ThinkingTagsProcessor for thinking_tags format."""
        processor = ResponseProcessorRegistry._processors.get("thinking_tags")
        assert processor == ThinkingTagsProcessor

    def test_get_react_processor(self):
        """Should return ReActProcessor for react format."""
        processor = ResponseProcessorRegistry._processors.get("react")
        assert processor == ReActProcessor

    def test_registry_has_all_processors(self):
        """Registry should have all expected processor types."""
        expected = {"plain", "thinking_tags", "structured_cot", "xml_tags", "react"}
        actual = set(ResponseProcessorRegistry._processors.keys())
        assert expected.issubset(actual)
