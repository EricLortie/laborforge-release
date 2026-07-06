"""
Tests for reasoning model detection and token handling.

Tests cover:
- CapabilityDataManager.is_reasoning_model() - Detecting models that use internal chain-of-thought tokens
- get_recommended_max_tokens() - Token limits for reasoning vs standard models
- Detection based on response_format.format_type in database
"""

import pytest
from unittest.mock import Mock, patch


@pytest.mark.unit
class TestIsReasoningModel:
    """Tests for CapabilityDataManager.is_reasoning_model() method."""

    def test_method_exists(self):
        """Test that is_reasoning_model method exists on CapabilityDataManager."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()
        assert hasattr(manager, "is_reasoning_model")
        assert callable(manager.is_reasoning_model)

    def test_reasoning_model_detection_via_format_type(self):
        """Test that models with non-plain format_type are detected as reasoning models."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        # Mock get_model_capabilities to return reasoning model format
        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Reasoning model (thinking_tags format)
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="o1",
                provider="openai",
                supports_function_calling=False,
                supports_streaming=False,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="thinking_tags")
            )
            assert manager.is_reasoning_model("openai", "o1") is True

            # Reasoning model (structured_cot format)
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="gpt-oss-120b",
                provider="openai",
                supports_function_calling=False,
                supports_streaming=False,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="structured_cot")
            )
            assert manager.is_reasoning_model("openai", "gpt-oss-120b") is True

            # Reasoning model (xml_tags format)
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="deepseek-r1",
                provider="deepseek",
                supports_function_calling=False,
                supports_streaming=False,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="xml_tags")
            )
            assert manager.is_reasoning_model("deepseek", "deepseek-r1") is True

    def test_standard_model_detection_via_format_type(self):
        """Test that models with plain format_type are NOT detected as reasoning models."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Standard model (plain format)
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="gpt-4o",
                provider="openai",
                supports_function_calling=True,
                supports_streaming=True,
                supports_vision=True,
                supports_audio=False,
                response_format=ResponseFormat(format_type="plain")
            )
            assert manager.is_reasoning_model("openai", "gpt-4o") is False

            mock_caps.return_value = ModelCapabilityInfo(
                model_name="claude-3-sonnet",
                provider="anthropic",
                supports_function_calling=True,
                supports_streaming=True,
                supports_vision=True,
                supports_audio=False,
                response_format=ResponseFormat(format_type="plain")
            )
            assert manager.is_reasoning_model("anthropic", "claude-3-sonnet") is False

    def test_no_response_format_returns_false(self):
        """Test that models without response_format are treated as standard models."""
        from modules.providers.capability_data import CapabilityDataManager, ModelCapabilityInfo

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # No response format
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="unknown-model",
                provider="openai",
                supports_function_calling=True,
                supports_streaming=True,
                supports_vision=False,
                supports_audio=False,
                response_format=None
            )
            assert manager.is_reasoning_model("openai", "unknown-model") is False


@pytest.mark.unit
class TestRecommendedMaxTokens:
    """Tests for get_recommended_max_tokens method."""

    def test_reasoning_model_gets_higher_tokens(self):
        """Test that reasoning models get higher max_tokens recommendation."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Reasoning model with explicit reasoning_max_tokens
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="o1",
                provider="openai",
                supports_function_calling=False,
                supports_streaming=False,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="thinking_tags"),
                reasoning_max_tokens=32768,
            )
            tokens = manager.get_recommended_max_tokens("openai", "o1")
            assert tokens == 32768

    def test_standard_model_uses_default_tokens(self):
        """Test that standard models use default_max_tokens."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Standard model with explicit default_max_tokens
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="gpt-4o",
                provider="openai",
                supports_function_calling=True,
                supports_streaming=True,
                supports_vision=True,
                supports_audio=False,
                response_format=ResponseFormat(format_type="plain"),
                default_max_tokens=4096,
            )
            tokens = manager.get_recommended_max_tokens("openai", "gpt-4o")
            assert tokens == 4096

    def test_reasoning_model_fallback_to_high_default(self):
        """Test that reasoning models without explicit limits get high default."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Reasoning model with no explicit tokens
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="o3",
                provider="openai",
                supports_function_calling=False,
                supports_streaming=False,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="thinking_tags"),
            )
            tokens = manager.get_recommended_max_tokens("openai", "o3")
            # Should fall back to high default (16384)
            assert tokens >= 16384


@pytest.mark.unit
class TestLiteLLMUnifiedReasoningSupport:
    """Tests for reasoning model support in LiteLLMUnifiedProvider."""

    @pytest.mark.skip(reason="LiteLLMUnifiedProvider has circular import issues in test context")
    def test_is_reasoning_model_method_exists(self):
        """Test that _is_reasoning_model method exists on LiteLLMUnifiedProvider."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Verify method exists (checking the class, not instance)
        assert hasattr(LiteLLMUnifiedProvider, "_is_reasoning_model")


@pytest.mark.unit
class TestLiteLLMNativeIntegration:
    """Tests for LiteLLM native function integration."""

    def test_is_reasoning_model_litellm_fallback(self):
        """Test that is_reasoning_model falls back to LiteLLM's supports_reasoning()."""
        from modules.providers.capability_data import (
            CapabilityDataManager,
            ModelCapabilityInfo,
            ResponseFormat,
        )

        manager = CapabilityDataManager()

        with patch.object(manager, "get_model_capabilities") as mock_caps:
            # Model with plain format but LiteLLM says it's a reasoning model
            mock_caps.return_value = ModelCapabilityInfo(
                model_name="some-reasoning-model",
                provider="openrouter",
                supports_function_calling=True,
                supports_streaming=True,
                supports_vision=False,
                supports_audio=False,
                response_format=ResponseFormat(format_type="plain")
            )

            # Mock LiteLLM's supports_reasoning to return True
            with patch("litellm.supports_reasoning", return_value=True):
                result = manager.is_reasoning_model("openrouter", "some-reasoning-model")
                assert result is True

    def test_supports_function_calling_method_exists(self):
        """Test that supports_function_calling method exists."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()
        assert hasattr(manager, "supports_function_calling")
        assert callable(manager.supports_function_calling)

    def test_supports_function_calling_via_litellm(self):
        """Test that supports_function_calling uses LiteLLM's native detection."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()

        # Mock LiteLLM's supports_function_calling
        with patch("litellm.supports_function_calling", return_value=True):
            result = manager.supports_function_calling("openai", "gpt-4o")
            assert result is True

        with patch("litellm.supports_function_calling", return_value=False):
            # Should fall back to capability database
            with patch.object(manager, "get_model_capabilities") as mock_caps:
                from modules.providers.capability_data import ModelCapabilityInfo
                mock_caps.return_value = ModelCapabilityInfo(
                    model_name="test-model",
                    provider="test",
                    supports_function_calling=True,
                    supports_streaming=True,
                    supports_vision=False,
                    supports_audio=False,
                )
                result = manager.supports_function_calling("test", "test-model")
                assert result is True

    def test_get_litellm_model_info_method_exists(self):
        """Test that get_litellm_model_info method exists."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()
        assert hasattr(manager, "get_litellm_model_info")
        assert callable(manager.get_litellm_model_info)

    def test_supports_reasoning_effort_method_exists(self):
        """Test that supports_reasoning_effort method exists."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()
        assert hasattr(manager, "supports_reasoning_effort")
        assert callable(manager.supports_reasoning_effort)

    def test_supports_reasoning_effort_known_models(self):
        """Test that known reasoning effort models are detected."""
        from modules.providers.capability_data import CapabilityDataManager

        manager = CapabilityDataManager()

        # Mock get_litellm_model_info to return None (forcing fallback to known models)
        with patch.object(manager, "get_litellm_model_info", return_value=None):
            # These models should support reasoning_effort
            assert manager.supports_reasoning_effort("google", "gemini-2.0-flash-thinking") is True
            assert manager.supports_reasoning_effort("deepseek", "deepseek-r1") is True
            assert manager.supports_reasoning_effort("deepseek", "deepseek-reasoner") is True

            # Standard models should not
            assert manager.supports_reasoning_effort("openai", "gpt-4o") is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
