"""
Tests for streaming validator reasoning model support.

Tests cover:
- LiteLLM native reasoning separation detection
- Anthropic thinking_blocks handling
- Reasoning model streaming behavior
"""

import pytest
from unittest.mock import patch, MagicMock


@pytest.mark.unit
class TestStreamingValidatorReasoningSupport:
    """Tests for streaming validator reasoning model support."""

    def test_validator_creates_with_provider_model(self):
        """Test that StreamingChunkValidator can be created with provider/model."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator(provider="openai", model="gpt-4o")

        assert validator.provider == "openai"
        assert validator.model == "gpt-4o"
        assert validator.state is not None

    def test_streaming_state_has_litellm_reasoning_flag(self):
        """Test that StreamingState has litellm_handles_reasoning flag."""
        from modules.conversations.streaming_validator import StreamingState

        state = StreamingState()

        assert hasattr(state, "litellm_handles_reasoning")
        assert state.litellm_handles_reasoning is False  # Default

    def test_streaming_state_has_thinking_blocks_counter(self):
        """Test that StreamingState tracks thinking_blocks count."""
        from modules.conversations.streaming_validator import StreamingState

        state = StreamingState()

        assert hasattr(state, "thinking_blocks_received")
        assert state.thinking_blocks_received == 0

    def test_check_litellm_reasoning_support_method_exists(self):
        """Test that _check_litellm_reasoning_support method exists."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()

        assert hasattr(validator, "_check_litellm_reasoning_support")
        assert callable(validator._check_litellm_reasoning_support)

    def test_litellm_reasoning_support_detection(self):
        """Test that LiteLLM reasoning support is detected correctly."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()

        # Mock LiteLLM's supports_reasoning to return True
        with patch("litellm.supports_reasoning", return_value=True):
            validator.provider = "openai"
            validator.model = "o1"
            result = validator._check_litellm_reasoning_support()
            assert result is True

        # Mock LiteLLM's supports_reasoning to return False
        with patch("litellm.supports_reasoning", return_value=False):
            validator.provider = "openai"
            validator.model = "gpt-4o"
            result = validator._check_litellm_reasoning_support()
            assert result is False

    def test_process_thinking_blocks_method_exists(self):
        """Test that process_thinking_blocks method exists."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()

        assert hasattr(validator, "process_thinking_blocks")
        assert callable(validator.process_thinking_blocks)

    def test_process_thinking_blocks_handles_empty(self):
        """Test that process_thinking_blocks handles empty/None input."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()

        # Should not raise
        validator.process_thinking_blocks(None)
        validator.process_thinking_blocks([])

        assert validator.state.thinking_blocks_received == 0

    def test_process_thinking_blocks_accumulates_content(self):
        """Test that process_thinking_blocks accumulates thinking content."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()

        thinking_blocks = [
            {"type": "thinking", "thinking": "First, let me consider...", "signature": "sig1"},
            {"type": "thinking", "thinking": "Now analyzing the problem...", "signature": "sig2"},
        ]

        validator.process_thinking_blocks(thinking_blocks)

        assert validator.state.thinking_blocks_received == 2
        assert "First, let me consider" in validator.state.accumulated_cot
        assert "Now analyzing the problem" in validator.state.accumulated_cot

    def test_plain_chunk_processing_when_litellm_handles_reasoning(self):
        """Test that chunks are processed as plain when LiteLLM handles reasoning."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()
        validator.state.litellm_handles_reasoning = True
        validator.state.cot_format_type = "thinking_tags"  # Would normally filter

        # Even with thinking_tags format, should process as plain
        result = validator.process_chunk("This is the clean response content")

        assert result.should_emit is True
        assert result.content == "This is the clean response content"
        assert result.is_cot is False

    def test_create_streaming_validator_factory(self):
        """Test the create_streaming_validator factory function."""
        from modules.conversations.streaming_validator import create_streaming_validator

        validator = create_streaming_validator(provider="anthropic", model="claude-3-sonnet")

        assert validator is not None
        assert validator.provider == "anthropic"
        assert validator.model == "claude-3-sonnet"


@pytest.mark.unit
class TestStreamingValidatorThinkingTagFiltering:
    """Tests for thinking tag filtering in streaming validator."""

    def test_filters_thinking_tags_when_not_litellm_handled(self):
        """Test that thinking tags are filtered when LiteLLM doesn't handle reasoning."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()
        validator.state.litellm_handles_reasoning = False
        validator.state.cot_format_type = "thinking_tags"
        validator.state.cot_start_markers = ["<thinking>"]
        validator.state.cot_end_markers = ["</thinking>"]

        # Process content with thinking tags
        result = validator.process_chunk("<thinking>Internal reasoning here</thinking>The answer is 42.")

        assert result.should_emit is True
        assert "The answer is 42" in result.content
        assert "Internal reasoning" not in result.content

    def test_skips_filtering_when_litellm_handles_reasoning(self):
        """Test that filtering is skipped when LiteLLM handles reasoning natively."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()
        validator.state.litellm_handles_reasoning = True
        validator.state.cot_format_type = "thinking_tags"
        validator.state.cot_start_markers = ["<thinking>"]
        validator.state.cot_end_markers = ["</thinking>"]

        # Content won't have thinking tags because LiteLLM already separated them
        result = validator.process_chunk("The answer is 42.")

        assert result.should_emit is True
        assert result.content == "The answer is 42."


@pytest.mark.unit
class TestStreamingValidatorFinalize:
    """Tests for streaming validator finalization."""

    def test_finalize_includes_thinking_blocks_info(self):
        """Test that finalize logs thinking_blocks count."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()
        validator.state.thinking_blocks_received = 3
        validator.state.accumulated_content = "Some content"

        # Should not raise
        final = validator.finalize()

        # Final should be empty (no buffer)
        assert final == ""

    def test_finalize_notes_litellm_reasoning(self):
        """Test that finalize notes when LiteLLM handled reasoning."""
        from modules.conversations.streaming_validator import StreamingChunkValidator

        validator = StreamingChunkValidator()
        validator.state.litellm_handles_reasoning = True
        validator.state.accumulated_content = "Response content"

        # Should not raise
        final = validator.finalize()

        assert final == ""  # No buffered content


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
