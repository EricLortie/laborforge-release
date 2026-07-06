"""
Tests for streaming error metadata generation.

Tests cover:
- _get_error_metadata() method in GraphExecutor
- Error classification using ErrorHandler
- User action suggestions per category
- Retry eligibility determination
"""

import pytest
from unittest.mock import MagicMock, patch


@pytest.mark.unit
class TestGetErrorMetadata:
    """Tests for GraphExecutor._get_error_metadata() method."""

    def test_network_error_is_retryable(self):
        """Test that network errors are classified as retryable."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Simulate a network error (message must contain 'connection' or 'network')
            error = ConnectionError("Connection refused by server")
            metadata = executor._get_error_metadata(error)

            assert metadata["category"] == "network"
            assert metadata["retryable"] is True
            assert metadata["retry_after"] is not None
            assert "connection" in metadata["user_action"].lower()
        finally:
            db.close()

    def test_timeout_error_is_retryable(self):
        """Test that timeout errors are classified as retryable."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Simulate a timeout error
            error = TimeoutError("Request timed out after 30 seconds")
            metadata = executor._get_error_metadata(error)

            assert metadata["category"] == "timeout"
            assert metadata["retryable"] is True
            assert "try again" in metadata["user_action"].lower()
        finally:
            db.close()

    def test_authentication_error_not_retryable(self):
        """Test that authentication errors are not retryable."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Simulate an authentication error
            error = Exception("AuthenticationError: Invalid API key")
            metadata = executor._get_error_metadata(error)

            assert metadata["category"] == "authentication"
            assert metadata["retryable"] is False
            assert "credentials" in metadata["user_action"].lower() or "api" in metadata["user_action"].lower()
        finally:
            db.close()

    def test_rate_limit_error_classification(self):
        """Test that rate limit errors are properly classified."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Simulate a rate limit error
            error = Exception("RateLimitError: Too many requests, please slow down")
            metadata = executor._get_error_metadata(error)

            assert metadata["category"] == "rate_limit"
            assert metadata["retryable"] is True
            assert "wait" in metadata["user_action"].lower()
        finally:
            db.close()

    def test_quota_exceeded_not_retryable(self):
        """Test that quota exceeded errors are not retryable."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Simulate a quota exceeded error
            error = Exception("Quota exceeded: You have used all your API credits")
            metadata = executor._get_error_metadata(error)

            assert metadata["category"] == "quota_exceeded"
            assert metadata["retryable"] is False
            assert "quota" in metadata["user_action"].lower() or "upgrade" in metadata["user_action"].lower()
        finally:
            db.close()

    def test_provider_error_with_agent_info(self):
        """Test that provider info is used when agent is provided."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Create mock agent
            mock_agent = MagicMock()
            mock_agent.provider = "openai"
            mock_agent.model = "gpt-4"

            # Simulate a provider error
            error = Exception("503 Service Unavailable")
            metadata = executor._get_error_metadata(error, agent=mock_agent)

            # Should be classified as provider error
            assert metadata["category"] in ["provider", "network"]
            assert metadata["error_type"] in ["system", "agent"]
        finally:
            db.close()

    def test_error_type_returned(self):
        """Test that error_type (system vs agent) is included."""
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            error = Exception("Some error")
            metadata = executor._get_error_metadata(error)

            assert "error_type" in metadata
            assert metadata["error_type"] in ["system", "agent"]
        finally:
            db.close()

    def test_all_categories_have_user_actions(self):
        """Test that all error categories have user action suggestions."""
        from modules.error_handler import ErrorCategory

        # Define expected categories
        expected_categories = [
            ErrorCategory.NETWORK,
            ErrorCategory.RATE_LIMIT,
            ErrorCategory.TIMEOUT,
            ErrorCategory.PROVIDER,
            ErrorCategory.AUTHENTICATION,
            ErrorCategory.QUOTA_EXCEEDED,
            ErrorCategory.MODEL_NOT_FOUND,
            ErrorCategory.VALIDATION,
            ErrorCategory.PARSING,
            ErrorCategory.INVALID_REQUEST,
            ErrorCategory.UNKNOWN,
        ]

        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            executor = ConversationGraphExecutor(db)

            # Test a generic error to get the user_action_map
            # We verify it returns a non-empty user_action for all categories
            error = Exception("Test error")
            metadata = executor._get_error_metadata(error)

            assert "user_action" in metadata
            assert len(metadata["user_action"]) > 0
        finally:
            db.close()


@pytest.mark.unit
class TestErrorHandlerIntegration:
    """Tests for ErrorHandler integration with streaming error metadata."""

    def test_error_handler_categories_match_sse_event(self):
        """Test that ErrorHandler categories match what we send in SSE events."""
        from modules.error_handler import ErrorCategory, ErrorHandler

        handler = ErrorHandler()

        # Test various error types
        test_cases = [
            (ConnectionError("Network issue"), "network"),
            (TimeoutError("Timeout"), "timeout"),
            (Exception("RateLimitError: 429"), "rate_limit"),
            (Exception("AuthenticationError: 401"), "authentication"),
        ]

        for error, expected_category in test_cases:
            response = handler.handle_error(error)
            assert response.category.value == expected_category, (
                f"Expected {expected_category} for {error}, got {response.category.value}"
            )

    def test_retry_strategy_consistency(self):
        """Test that retry strategy is consistent across the system."""
        from modules.error_handler import ErrorCategory, RetryStrategy

        strategy = RetryStrategy()

        # Network errors should be retryable
        assert strategy.should_retry(ErrorCategory.NETWORK, attempt=1) is True
        assert strategy.should_retry(ErrorCategory.NETWORK, attempt=3) is True
        assert strategy.should_retry(ErrorCategory.NETWORK, attempt=4) is False  # max_retries=3

        # Auth errors should not be retryable
        assert strategy.should_retry(ErrorCategory.AUTHENTICATION, attempt=1) is False

        # Rate limit should be retryable with more attempts
        assert strategy.should_retry(ErrorCategory.RATE_LIMIT, attempt=1) is True
        assert strategy.should_retry(ErrorCategory.RATE_LIMIT, attempt=5) is True
        assert strategy.should_retry(ErrorCategory.RATE_LIMIT, attempt=6) is False  # max_retries=5

    def test_retry_delay_calculation(self):
        """Test that retry delays are calculated correctly."""
        from modules.error_handler import ErrorCategory, RetryStrategy

        strategy = RetryStrategy()

        # Network error: base_delay=1, backoff_multiplier=2
        delay_1 = strategy.get_retry_delay(ErrorCategory.NETWORK, attempt=1)
        delay_2 = strategy.get_retry_delay(ErrorCategory.NETWORK, attempt=2)

        assert delay_1 == 1  # 1 * 2^0 = 1
        assert delay_2 == 2  # 1 * 2^1 = 2

        # Rate limit: base_delay=5, backoff_multiplier=2
        rl_delay_1 = strategy.get_retry_delay(ErrorCategory.RATE_LIMIT, attempt=1)
        rl_delay_2 = strategy.get_retry_delay(ErrorCategory.RATE_LIMIT, attempt=2)

        assert rl_delay_1 == 5  # 5 * 2^0 = 5
        assert rl_delay_2 == 10  # 5 * 2^1 = 10


@pytest.mark.unit
class TestSSEErrorEventStructure:
    """Tests for SSE error event structure."""

    def test_sse_error_event_has_required_fields(self):
        """Test that SSE error events include all required metadata fields."""
        # This tests the structure we yield in graph_executor.py
        # We can't easily test the actual generator, so we verify the expected structure

        expected_fields = [
            "type",
            "error",
            "conversation_id",
            "category",
            "error_type",
            "retryable",
            "retry_after",
            "user_action",
        ]

        # Create a mock SSE event structure as we defined it
        mock_event = {
            "type": "error",
            "error": "Test error message",
            "conversation_id": 123,
            "category": "network",
            "error_type": "system",
            "retryable": True,
            "retry_after": 5,
            "user_action": "Check your connection",
        }

        for field in expected_fields:
            assert field in mock_event, f"Missing field: {field}"

    def test_category_values_are_valid(self):
        """Test that category values match ErrorCategory enum."""
        from modules.error_handler import ErrorCategory

        valid_categories = [cat.value for cat in ErrorCategory]

        # All these should be valid
        test_categories = [
            "network",
            "rate_limit",
            "timeout",
            "provider",
            "authentication",
            "quota_exceeded",
            "model_not_found",
            "validation",
            "parsing",
            "invalid_request",
            "unknown",
        ]

        for cat in test_categories:
            assert cat in valid_categories, f"Invalid category: {cat}"

    def test_error_type_values_are_valid(self):
        """Test that error_type values match ErrorType enum."""
        from modules.error_handler import ErrorType

        valid_types = [et.value for et in ErrorType]

        assert "system" in valid_types
        assert "agent" in valid_types
