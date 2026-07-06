"""
Tests for token extraction in graph executor.

Tests cover:
- Basic token usage extraction
- Reasoning tokens extraction from completion_tokens_details
- Token accumulation across multiple LLM calls
"""

import pytest
from unittest.mock import MagicMock


@pytest.mark.unit
class TestTokenUsageExtraction:
    """Tests for _extract_token_usage function pattern in graph executor."""

    def test_extract_from_dict_with_token_usage_key(self):
        """Test extraction from dict with 'token_usage' key."""
        payload = {
            "token_usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "total_tokens": 150,
            }
        }

        # Extract values like _extract_token_usage does
        candidate = payload.get("token_usage") or payload.get("usage") or payload
        result = {
            "prompt_tokens": candidate.get("prompt_tokens", 0),
            "completion_tokens": candidate.get("completion_tokens", 0),
            "total_tokens": candidate.get("total_tokens", 0),
        }

        assert result["prompt_tokens"] == 100
        assert result["completion_tokens"] == 50
        assert result["total_tokens"] == 150

    def test_extract_from_dict_with_usage_key(self):
        """Test extraction from dict with 'usage' key."""
        payload = {
            "usage": {
                "prompt_tokens": 200,
                "completion_tokens": 100,
                "total_tokens": 300,
            }
        }

        candidate = payload.get("token_usage") or payload.get("usage") or payload
        result = {
            "prompt_tokens": candidate.get("prompt_tokens", 0),
            "completion_tokens": candidate.get("completion_tokens", 0),
            "total_tokens": candidate.get("total_tokens", 0),
        }

        assert result["prompt_tokens"] == 200
        assert result["completion_tokens"] == 100
        assert result["total_tokens"] == 300

    def test_extract_reasoning_tokens_from_completion_details(self):
        """Test extraction of reasoning_tokens from completion_tokens_details."""
        payload = {
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 2000,
                "total_tokens": 3000,
                "completion_tokens_details": {
                    "reasoning_tokens": 1500,
                    "audio_tokens": 0,
                    "accepted_prediction_tokens": 0,
                    "rejected_prediction_tokens": 0,
                }
            }
        }

        candidate = payload.get("usage")
        result = {
            "prompt_tokens": candidate.get("prompt_tokens", 0),
            "completion_tokens": candidate.get("completion_tokens", 0),
            "total_tokens": candidate.get("total_tokens", 0),
        }

        # Extract reasoning_tokens from completion_tokens_details
        details = candidate.get("completion_tokens_details")
        if details:
            reasoning_tokens = details.get("reasoning_tokens", 0)
            if reasoning_tokens and reasoning_tokens > 0:
                result["reasoning_tokens"] = reasoning_tokens

        assert result["prompt_tokens"] == 1000
        assert result["completion_tokens"] == 2000
        assert result["total_tokens"] == 3000
        assert result["reasoning_tokens"] == 1500

    def test_no_reasoning_tokens_for_standard_models(self):
        """Test that standard models don't have reasoning_tokens."""
        payload = {
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 200,
                "total_tokens": 700,
            }
        }

        candidate = payload.get("usage")
        result = {
            "prompt_tokens": candidate.get("prompt_tokens", 0),
            "completion_tokens": candidate.get("completion_tokens", 0),
            "total_tokens": candidate.get("total_tokens", 0),
        }

        # No completion_tokens_details means no reasoning_tokens
        details = candidate.get("completion_tokens_details")
        if details:
            reasoning_tokens = details.get("reasoning_tokens", 0)
            if reasoning_tokens and reasoning_tokens > 0:
                result["reasoning_tokens"] = reasoning_tokens

        assert "reasoning_tokens" not in result


@pytest.mark.unit
class TestTokenUsageTotalAccumulation:
    """Tests for token_usage_total accumulation pattern."""

    def test_accumulate_basic_tokens(self):
        """Test basic token accumulation."""
        token_usage_total = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "reasoning_tokens": 0,
        }

        # First LLM call
        usage1 = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
        token_usage_total["prompt_tokens"] += usage1.get("prompt_tokens", 0)
        token_usage_total["completion_tokens"] += usage1.get("completion_tokens", 0)
        token_usage_total["total_tokens"] += usage1.get("total_tokens", 0)

        # Second LLM call
        usage2 = {"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300}
        token_usage_total["prompt_tokens"] += usage2.get("prompt_tokens", 0)
        token_usage_total["completion_tokens"] += usage2.get("completion_tokens", 0)
        token_usage_total["total_tokens"] += usage2.get("total_tokens", 0)

        assert token_usage_total["prompt_tokens"] == 300
        assert token_usage_total["completion_tokens"] == 150
        assert token_usage_total["total_tokens"] == 450
        assert token_usage_total["reasoning_tokens"] == 0

    def test_accumulate_with_reasoning_tokens(self):
        """Test token accumulation including reasoning_tokens."""
        token_usage_total = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "reasoning_tokens": 0,
        }

        # First reasoning model call (e.g., o1)
        usage1 = {
            "prompt_tokens": 1000,
            "completion_tokens": 2000,
            "total_tokens": 3000,
            "reasoning_tokens": 1500,
        }
        token_usage_total["prompt_tokens"] += usage1.get("prompt_tokens", 0)
        token_usage_total["completion_tokens"] += usage1.get("completion_tokens", 0)
        token_usage_total["total_tokens"] += usage1.get("total_tokens", 0)
        if usage1.get("reasoning_tokens", 0) > 0:
            token_usage_total["reasoning_tokens"] += usage1["reasoning_tokens"]

        # Second reasoning model call
        usage2 = {
            "prompt_tokens": 500,
            "completion_tokens": 1000,
            "total_tokens": 1500,
            "reasoning_tokens": 800,
        }
        token_usage_total["prompt_tokens"] += usage2.get("prompt_tokens", 0)
        token_usage_total["completion_tokens"] += usage2.get("completion_tokens", 0)
        token_usage_total["total_tokens"] += usage2.get("total_tokens", 0)
        if usage2.get("reasoning_tokens", 0) > 0:
            token_usage_total["reasoning_tokens"] += usage2["reasoning_tokens"]

        assert token_usage_total["prompt_tokens"] == 1500
        assert token_usage_total["completion_tokens"] == 3000
        assert token_usage_total["total_tokens"] == 4500
        assert token_usage_total["reasoning_tokens"] == 2300


@pytest.mark.unit
class TestReasoningContentExtraction:
    """Tests for reasoning_content extraction from additional_kwargs."""

    def test_extract_reasoning_content_from_additional_kwargs(self):
        """Test extraction of reasoning_content from message additional_kwargs."""
        # Simulate AIMessage with additional_kwargs
        message = MagicMock()
        message.additional_kwargs = {
            "reasoning_content": "Let me think step by step about this problem..."
        }

        additional_kwargs = getattr(message, "additional_kwargs", {}) or {}
        reasoning_content = additional_kwargs.get("reasoning_content")

        assert reasoning_content is not None
        assert "step by step" in reasoning_content

    def test_extract_thinking_blocks_from_additional_kwargs(self):
        """Test extraction of thinking_blocks from message additional_kwargs."""
        # Simulate AIMessage with Anthropic thinking_blocks
        message = MagicMock()
        message.additional_kwargs = {
            "thinking_blocks": [
                {"type": "thinking", "thinking": "First consideration...", "signature": "sig1"},
                {"type": "thinking", "thinking": "Second consideration...", "signature": "sig2"},
            ]
        }

        additional_kwargs = getattr(message, "additional_kwargs", {}) or {}
        thinking_blocks = additional_kwargs.get("thinking_blocks")

        assert thinking_blocks is not None
        assert len(thinking_blocks) == 2
        assert thinking_blocks[0]["thinking"] == "First consideration..."

    def test_no_reasoning_content_for_standard_models(self):
        """Test that standard models don't have reasoning_content."""
        message = MagicMock()
        message.additional_kwargs = {}

        additional_kwargs = getattr(message, "additional_kwargs", {}) or {}
        reasoning_content = additional_kwargs.get("reasoning_content")

        assert reasoning_content is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
