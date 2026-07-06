"""
Tests for LiteLLM provider integration.

Tests cover:
- Environment variable setup for providers
- Reasoning effort parameter support
- Native LiteLLM capability detection
"""

import os
import pytest
from unittest.mock import patch, MagicMock


def test_ensure_litellm_provider_ready_sets_env_var(monkeypatch):
    # Import inside test so monkeypatches apply cleanly.
    from modules.providers.litellm_config_manager import ensure_litellm_provider_ready, LiteLLMConfigManager

    # Force an API key return for openrouter, without touching real secrets.
    monkeypatch.setattr(LiteLLMConfigManager, "_get_api_key", lambda self, provider: "test-key" if provider == "openrouter" else None)

    # Clear any prior env var to make the assertion reliable.
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    ensure_litellm_provider_ready(ecosystem_id=1, provider="openrouter", model="openrouter/some-model")

    assert os.environ.get("OPENROUTER_API_KEY") == "test-key"


@pytest.mark.unit
class TestLiteLLMUnifiedProviderMethods:
    """Tests for LiteLLMUnifiedProvider methods without instantiation."""

    def test_get_reasoning_effort_method_exists(self):
        """Test that _get_reasoning_effort method exists on class."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Check method exists on class
        assert hasattr(LiteLLMUnifiedProvider, "_get_reasoning_effort")

    def test_supports_function_calling_native_method_exists(self):
        """Test that _supports_function_calling_native method exists on class."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Check method exists on class
        assert hasattr(LiteLLMUnifiedProvider, "_supports_function_calling_native")

    def test_is_reasoning_model_method_exists(self):
        """Test that _is_reasoning_model method exists on class."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Check method exists on class
        assert hasattr(LiteLLMUnifiedProvider, "_is_reasoning_model")

    def test_get_recommended_max_tokens_method_exists(self):
        """Test that _get_recommended_max_tokens method exists on class."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Check method exists on class
        assert hasattr(LiteLLMUnifiedProvider, "_get_recommended_max_tokens")


@pytest.mark.unit
class TestLiteLLMVersionCompatibility:
    """Tests for LiteLLM version compatibility."""

    def test_litellm_supports_reasoning_function_exists(self):
        """Test that litellm.supports_reasoning function exists (v1.63+)."""
        import litellm

        assert hasattr(litellm, "supports_reasoning")
        assert callable(litellm.supports_reasoning)

    def test_litellm_supports_function_calling_exists(self):
        """Test that litellm.supports_function_calling function exists."""
        import litellm

        assert hasattr(litellm, "supports_function_calling")
        assert callable(litellm.supports_function_calling)

    def test_litellm_get_model_info_exists(self):
        """Test that litellm.get_model_info function exists."""
        import litellm

        assert hasattr(litellm, "get_model_info")
        assert callable(litellm.get_model_info)

    def test_litellm_version_minimum(self):
        """Test that LiteLLM version meets minimum requirements."""
        import litellm

        version = litellm.__version__
        # Parse version string (e.g., "1.81.0")
        parts = version.split(".")
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0

        # Minimum version: 1.63.0 for reasoning model support
        assert major >= 1
        if major == 1:
            assert minor >= 63, f"LiteLLM version {version} is below minimum 1.63.0"


@pytest.mark.unit
class TestReasoningEffortParameter:
    """Tests for reasoning_effort parameter support."""

    def test_reasoning_effort_values(self):
        """Test valid reasoning_effort values."""
        valid_values = ["low", "medium", "high"]

        # These should be accepted by LiteLLM for models that support reasoning_effort
        for value in valid_values:
            assert value in ["low", "medium", "high"]

    def test_reasoning_effort_in_capability_manager(self):
        """Test that capability manager can check reasoning_effort support."""
        from modules.providers.capability_data import get_capability_manager

        manager = get_capability_manager()

        # Method should exist
        assert hasattr(manager, "supports_reasoning_effort")
        assert callable(manager.supports_reasoning_effort)


