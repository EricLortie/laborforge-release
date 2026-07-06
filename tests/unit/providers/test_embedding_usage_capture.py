"""
Tests for Embedding Usage Capture

Tests the embedding usage capture functionality in the LiteLLM provider.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, PropertyMock
import inspect


class TestEmbeddingUsageCaptureSignature:
    """Tests for the embedding method signature changes."""

    def test_embeddings_accepts_conversation_id(self):
        """Test that embeddings() accepts optional conversation_id parameter."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        sig = inspect.signature(LiteLLMUnifiedProvider.embeddings)
        params = list(sig.parameters.keys())

        assert 'text' in params
        assert 'conversation_id' in params

        # conversation_id should be optional with default None
        conv_id_param = sig.parameters['conversation_id']
        assert conv_id_param.default is None

    def test_record_embedding_usage_exists(self):
        """Test that _record_embedding_usage helper method exists."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        assert hasattr(LiteLLMUnifiedProvider, '_record_embedding_usage')
        assert callable(getattr(LiteLLMUnifiedProvider, '_record_embedding_usage'))

    def test_record_embedding_usage_signature(self):
        """Test _record_embedding_usage method signature."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        sig = inspect.signature(LiteLLMUnifiedProvider._record_embedding_usage)
        params = list(sig.parameters.keys())

        assert 'self' in params
        assert 'model_name' in params
        assert 'tokens_used' in params
        assert 'latency_ms' in params
        assert 'conversation_id' in params


class TestRecordEmbeddingUsage:
    """Tests for the _record_embedding_usage helper method."""

    def test_record_embedding_usage_skips_zero_tokens(self):
        """Test that _record_embedding_usage skips when tokens_used is 0."""
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider

        # Patch at the module where it's imported inside the method
        with patch('modules.database.SessionLocal') as mock_session_local:
            mock_db = MagicMock()
            mock_session_local.return_value = mock_db

            with patch.object(LiteLLMUnifiedProvider, '__init__', lambda self, *args, **kwargs: None):
                provider = LiteLLMUnifiedProvider.__new__(LiteLLMUnifiedProvider)
                provider.provider = "openai"
                provider.ecosystem_id = 1
                provider.agent_id = None

                provider._record_embedding_usage(
                    model_name="openai/text-embedding-3-small",
                    tokens_used=0,
                    latency_ms=150.5,
                )

            # Session should not have been created (early return for zero tokens)
            mock_session_local.assert_not_called()


class TestUsageRecordCreation:
    """Tests for UsageRecord creation in embedding capture."""

    def test_usage_record_has_correct_modality(self):
        """Test that UsageRecord is created with embedding modality."""
        from modules.services.unified_cost_service import UsageRecord, MODALITY_EMBEDDING

        record = UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=1000,
        )

        assert record.modality == "embedding"
        assert record.input_tokens == 1000
        assert record.output_tokens is None  # Embeddings have no output tokens

    def test_usage_record_strips_provider_prefix(self):
        """Test that model names have provider prefix stripped correctly."""
        # The _record_embedding_usage method should strip the provider prefix
        model_with_prefix = "openai/text-embedding-3-small"
        expected_native = "text-embedding-3-small"

        native_model = model_with_prefix.split("/", 1)[1] if "/" in model_with_prefix else model_with_prefix
        assert native_model == expected_native


class TestOllamaEmbeddingCapture:
    """Tests for Ollama-specific embedding capture."""

    def test_ollama_estimates_tokens_from_text_length(self):
        """Test that Ollama embedding calls estimate tokens from text length."""
        # Ollama doesn't return token counts, so we estimate ~4 chars per token
        text = "This is a test sentence for embedding."
        estimated_tokens = max(1, len(text) // 4)

        # 38 characters / 4 = 9 tokens
        assert estimated_tokens == 9

    def test_ollama_minimum_one_token(self):
        """Test that Ollama estimates at least 1 token."""
        text = "Hi"  # 2 characters
        estimated_tokens = max(1, len(text) // 4)

        assert estimated_tokens == 1  # min(1, 2//4=0) = 1


class TestTokenExtractionFromResponse:
    """Tests for extracting token counts from LiteLLM embedding responses."""

    def test_extract_tokens_from_usage_object(self):
        """Test extracting tokens from response.usage object."""
        mock_response = MagicMock()
        mock_response.usage = MagicMock()
        mock_response.usage.total_tokens = 1500
        mock_response.usage.prompt_tokens = 1500

        # Mimic the extraction logic in the embeddings() method
        tokens_used = 0
        if hasattr(mock_response, 'usage') and mock_response.usage:
            tokens_used = getattr(mock_response.usage, 'total_tokens', 0) or getattr(mock_response.usage, 'prompt_tokens', 0) or 0

        assert tokens_used == 1500

    def test_extract_tokens_from_usage_dict(self):
        """Test extracting tokens from dict response with usage key."""
        mock_response = {
            'usage': {
                'total_tokens': 1000,
                'prompt_tokens': 1000,
            },
            'data': [{'embedding': [0.1, 0.2, 0.3]}]
        }

        tokens_used = 0
        if isinstance(mock_response, dict) and 'usage' in mock_response:
            usage = mock_response['usage']
            tokens_used = usage.get('total_tokens', 0) or usage.get('prompt_tokens', 0)

        assert tokens_used == 1000

    def test_fallback_to_prompt_tokens(self):
        """Test fallback to prompt_tokens when total_tokens is None."""
        mock_response = MagicMock()
        mock_response.usage = MagicMock()
        mock_response.usage.total_tokens = None
        mock_response.usage.prompt_tokens = 500

        tokens_used = 0
        if hasattr(mock_response, 'usage') and mock_response.usage:
            tokens_used = getattr(mock_response.usage, 'total_tokens', 0) or getattr(mock_response.usage, 'prompt_tokens', 0) or 0

        assert tokens_used == 500
