"""
Unit tests for the Self-Healing System services.

Tests cover:
- EcosystemProviderFallbackService (dynamic provider switching)
- ProviderCreditService (credit balance checking)
- FailureAttributionService (root cause analysis)
- ThresholdMonitorService error detection methods

These tests verify:
- No hardcoded providers (dynamic discovery)
- Proper fallback selection logic
- Error classification accuracy
- Recovery hysteresis behavior
"""

import pytest
from unittest.mock import Mock, MagicMock, patch, AsyncMock
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass


class TestEcosystemProviderFallbackService:
    """Test suite for EcosystemProviderFallbackService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.all.return_value = []
        return db

    @pytest.fixture
    def mock_config_manager(self):
        """Mock CascadingConfigManager with dynamic providers.

        Uses real LLM provider names from `TEXT_GENERATION_PROVIDERS` —
        `gemini` is the canonical Google provider in this codebase, not
        `google` (which would be filtered as non-LLM by design).
        """
        config = Mock()
        config.get_all_settings_for_ecosystem.return_value = {
            "provider_configs": {
                "openrouter": {"is_enabled": True},
                "anthropic": {"is_enabled": True},
                "openai": {"is_enabled": False},  # Disabled
                "gemini": {"is_enabled": True},
            }
        }
        return config

    def test_get_available_providers_returns_only_enabled(self, mock_db, mock_config_manager):
        """Verify only enabled LLM providers are returned (dynamic discovery)."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = mock_config_manager

        providers = service._get_available_providers(1)

        # Should return enabled providers only
        assert "openrouter" in providers
        assert "anthropic" in providers
        assert "gemini" in providers
        assert "openai" not in providers  # Disabled

    def test_get_available_providers_excludes_video_and_tooling_keys(self, mock_db):
        """Video/search/email provider keys must not be treated as LLM fallbacks."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        config = Mock()
        config.get_all_settings_for_ecosystem.return_value = {
            "provider_configs": {
                "openrouter": {"is_enabled": True},
                "heygen": {"is_enabled": True},
                "tavily": {"is_enabled": True},
            }
        }

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = config

        providers = service._get_available_providers(1)

        assert "openrouter" in providers
        assert "heygen" not in providers
        assert "tavily" not in providers

    def test_no_hardcoded_fallback_chains(self, mock_db):
        """Verify no FALLBACK_CHAINS constant exists (removed in refactor)."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        service = EcosystemProviderFallbackService(mock_db)

        # Should NOT have hardcoded fallback chains
        assert not hasattr(service, 'FALLBACK_CHAINS')

    @pytest.mark.asyncio
    async def test_get_healthy_fallback_uses_dynamic_discovery(self, mock_db, mock_config_manager):
        """Verify fallback selection queries config dynamically."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = mock_config_manager

        # Mock health service to return all healthy
        mock_health = Mock()
        mock_health.is_healthy.return_value = True
        service._health_service = mock_health

        # Mock API key check
        with patch.object(service, '_has_api_key', return_value=True):
            fallback = await service.get_healthy_fallback("openrouter", ecosystem_id=1)

        # Should return one of the other enabled providers
        assert fallback in ["anthropic", "gemini"]

    @pytest.mark.asyncio
    async def test_get_healthy_fallback_skips_unhealthy(self, mock_db, mock_config_manager):
        """Verify unhealthy providers are skipped."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = mock_config_manager

        # Mock health service - anthropic unhealthy
        mock_health = Mock()
        mock_health.is_healthy.side_effect = lambda p: p != "anthropic"
        service._health_service = mock_health

        with patch.object(service, '_has_api_key', return_value=True):
            fallback = await service.get_healthy_fallback("openrouter", ecosystem_id=1)

        # Should skip anthropic and return gemini
        assert fallback == "gemini"

    @pytest.mark.asyncio
    async def test_get_healthy_fallback_skips_no_api_key(self, mock_db, mock_config_manager):
        """Verify providers without API keys are skipped."""
        from modules.services.ecosystem_provider_fallback import EcosystemProviderFallbackService

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = mock_config_manager

        mock_health = Mock()
        mock_health.is_healthy.return_value = True
        service._health_service = mock_health

        # Only gemini has API key
        def has_key(provider, eco_id):
            return provider == "gemini"

        with patch.object(service, '_has_api_key', side_effect=has_key):
            fallback = await service.get_healthy_fallback("openrouter", ecosystem_id=1)

        assert fallback == "gemini"

    @pytest.mark.asyncio
    async def test_get_healthy_fallback_never_selects_non_llm_provider(self, mock_db):
        """Regression: a non-LLM provider must never be returned as a candidate.

        The original incident wrote `agent.provider="heygen"` because the
        candidate filter union'd `provider_configs` (which contains every API-
        key-bearing integration) without a text-generation gate. Even when
        non-LLM providers are enabled with valid keys and pass the health
        check, fallback selection must skip them entirely.
        """
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )

        config = Mock()
        config.get_all_settings_for_ecosystem.return_value = {
            "provider_configs": {
                "heygen": {"is_enabled": True},   # video — must never be picked
                "tavily": {"is_enabled": True},   # search — must never be picked
                "elevenlabs": {"is_enabled": True},  # voice — must never be picked
                "anthropic": {"is_enabled": True},   # only valid candidate
            }
        }

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)
        service._config_manager = config

        mock_health = Mock()
        mock_health.is_healthy.return_value = True
        service._health_service = mock_health

        # All providers report having API keys — the only thing keeping non-LLMs
        # out of the result must be the text-generation gate.
        with patch.object(service, "_has_api_key", return_value=True):
            fallback = await service.get_healthy_fallback("openrouter", ecosystem_id=1)

        assert fallback == "anthropic"

    @pytest.mark.asyncio
    async def test_switch_ecosystem_provider_refuses_non_llm_target(self, mock_db):
        """Defense in depth: the write path refuses non-LLM provider names.

        Even if a future regression of `_get_available_providers` lets a non-LLM
        through, `switch_ecosystem_provider` must not commit `agent.provider="heygen"`
        — it returns a failed ProviderSwitchResult and writes nothing.
        """
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )

        service = EcosystemProviderFallbackService(mock_db, ecosystem_id=1)

        result = await service.switch_ecosystem_provider(
            ecosystem_id=1,
            new_provider="heygen",
            reason="simulated regression",
            failed_provider="openrouter",
        )

        assert result.success is False
        assert "not a text-generation" in result.reason.lower()
        # Most importantly: the DB was never queried for agents to mutate.
        mock_db.query.assert_not_called()
        mock_db.commit.assert_not_called()


class TestProviderCreditService:
    """Test suite for ProviderCreditService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def mock_config_manager(self):
        """Mock CascadingConfigManager."""
        config = Mock()
        config.get_all_settings_for_ecosystem.return_value = {
            "provider_configs": {
                "openrouter": {"is_enabled": True},
                "anthropic": {"is_enabled": True},
            }
        }
        return config

    def test_credit_checker_registry_pattern(self, mock_db):
        """Verify registry pattern is used (not hardcoded if/elif)."""
        from modules.services.provider_credit_service import ProviderCreditService

        service = ProviderCreditService(mock_db)

        # Should use registry lookup
        checker = service._get_credit_checker("openrouter")
        assert checker is not None
        assert callable(checker)

        # Unknown provider returns None (not an error)
        checker = service._get_credit_checker("unknown_provider")
        assert checker is None

    def test_get_available_providers_is_dynamic(self, mock_db, mock_config_manager):
        """Verify providers are discovered from config, not hardcoded."""
        from modules.services.provider_credit_service import ProviderCreditService

        service = ProviderCreditService(mock_db, ecosystem_id=1)
        service._config_manager = mock_config_manager

        providers = service._get_available_providers()

        assert "openrouter" in providers
        assert "anthropic" in providers

    @pytest.mark.asyncio
    async def test_check_credits_uses_registry(self, mock_db):
        """Verify check_credits uses registry pattern."""
        from modules.services.provider_credit_service import ProviderCreditService

        service = ProviderCreditService(mock_db)

        # Mock the checker
        with patch.object(service, '_get_credit_checker') as mock_get:
            mock_checker = AsyncMock(return_value=Mock(known=True, remaining_usd=10.0))
            mock_get.return_value = mock_checker

            result = await service.check_credits("openrouter")

            mock_get.assert_called_once_with("openrouter")

    @pytest.mark.asyncio
    async def test_unknown_provider_returns_unknown_status(self, mock_db):
        """Verify unknown providers return known=False (not error)."""
        from modules.services.provider_credit_service import ProviderCreditService

        service = ProviderCreditService(mock_db)

        result = await service.check_credits("unknown_provider_xyz")

        assert result.known is False
        assert "does not support" in result.error.lower()


class TestFailureAttributionService:
    """Test suite for FailureAttributionService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.all.return_value = []
        return db

    @pytest.mark.asyncio
    async def test_provider_correlation_detection(self, mock_db):
        """Verify provider correlation is detected when 3+ agents fail."""
        from modules.services.failure_attribution_service import FailureAttributionService

        service = FailureAttributionService(mock_db)

        # Mock agents all using same provider
        mock_agents = []
        for i in range(4):
            agent = Mock()
            agent.id = i
            agent.provider = "openrouter"
            mock_agents.append(agent)

        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        # Mock health service with open circuit
        mock_health = Mock()
        mock_circuit = Mock()
        mock_circuit.state = Mock(value="open")
        mock_health.get_circuit_state.return_value = mock_circuit
        service._health_service = mock_health

        # Mock error messages
        with patch.object(service, '_get_error_messages', return_value=[]):
            result = await service._check_provider_pattern([1, 2, 3, 4], [])

        assert result is not None
        assert result.pattern_type == "provider_correlation"
        assert result.details["provider"] == "openrouter"

    @pytest.mark.asyncio
    async def test_no_correlation_with_few_failures(self, mock_db):
        """Verify no correlation detected with < 3 agent failures."""
        from modules.services.failure_attribution_service import FailureAttributionService

        service = FailureAttributionService(mock_db)

        # Only 2 agents
        mock_agents = [Mock(id=1, provider="openrouter"), Mock(id=2, provider="openrouter")]
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        with patch.object(service, '_get_error_messages', return_value=[]):
            result = await service._check_provider_pattern([1, 2], [])

        # Should NOT detect correlation with only 2 agents
        assert result is None

    @pytest.mark.asyncio
    async def test_budget_pattern_detection(self, mock_db):
        """Verify budget exhaustion pattern is detected."""
        from modules.services.failure_attribution_service import FailureAttributionService

        service = FailureAttributionService(mock_db)

        # Create mock messages with budget error_type
        # Each message with error_type="budget" AND error_details triggers 2 conversation lookups
        mock_messages = []
        for i in range(3):
            msg = Mock()
            msg.error_type = "budget"
            msg.error_details = {"quota_exhausted": True}
            msg.conversation_id = i + 1  # conversation_ids 1, 2, 3
            mock_messages.append(msg)

        # Mock conversation lookup to return different agent_ids for each conversation
        # MIN_PATTERN_THRESHOLD is 3, so we need 3 different agents
        # The code checks both error_type AND error_details, so each message may cause 2 lookups
        def make_convo(agent_id):
            convo = Mock()
            convo.agent_id = agent_id
            return convo

        # Return different conversations with different agent_ids
        # Provide enough return values for both error_type and error_details lookups
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            make_convo(1),  # msg1 error_type lookup
            make_convo(1),  # msg1 error_details lookup
            make_convo(2),  # msg2 error_type lookup
            make_convo(2),  # msg2 error_details lookup
            make_convo(3),  # msg3 error_type lookup
            make_convo(3),  # msg3 error_details lookup
        ]

        result = service._check_budget_pattern(mock_messages)

        assert result is not None
        assert result.pattern_type == "budget_exhaustion"


class TestThresholdMonitorErrorDetection:
    """Test suite for ThresholdMonitorService error detection methods."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    def test_is_error_message_uses_structured_field(self, mock_db):
        """Verify error detection uses error_type field first."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        # Message with structured error_type
        msg = Mock()
        msg.error_type = "rate_limit"
        msg.content = "Everything is fine"  # Content doesn't indicate error
        msg.message_metadata = {}

        result = service._is_error_message(msg)

        # Should use error_type, not content
        assert result is True

    def test_is_error_message_fallback_to_heuristic(self, mock_db):
        """Verify heuristic fallback for legacy messages."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        # Legacy message without error_type but with strong error pattern
        # The heuristic looks for specific technical patterns, not generic apologies
        msg = Mock()
        msg.error_type = None
        msg.content = "Rate limit exceeded while processing your request"
        msg.message_metadata = {}

        result = service._is_error_message(msg)

        # Should fall back to heuristic and detect the error pattern
        assert result is True

    def test_is_error_message_healthy_content(self, mock_db):
        """Verify healthy messages return False."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        # Healthy message
        msg = Mock()
        msg.error_type = None
        msg.content = "Hello! How can I help you today?"
        msg.message_metadata = {}

        result = service._is_error_message(msg)

        assert result is False

    def test_is_llm_failure_uses_structured_field(self, mock_db):
        """Verify LLM failure detection uses error_type."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        # Message with auth error
        msg = Mock()
        msg.error_type = "auth"
        msg.content = "Response content"

        result = service._is_llm_failure(msg)

        assert result is True

    def test_is_llm_failure_transient_error(self, mock_db):
        """Verify transient errors are detected as LLM failures."""
        from modules.services.threshold_monitor_service import ThresholdMonitorService

        service = ThresholdMonitorService(mock_db)

        msg = Mock()
        msg.error_type = "transient"
        msg.content = "Content"

        result = service._is_llm_failure(msg)

        assert result is True


class TestMessageConverterErrorExtraction:
    """Test suite for error extraction in MessageConverter."""

    def test_error_type_extraction_rate_limit(self):
        """Verify rate limit errors are classified correctly."""
        from modules.conversations.message_converter import MessageConverter

        converter = MessageConverter()

        metadata = {
            "error": True,
            "error_type": "RateLimitError",
            "original_error": "Rate limit exceeded"
        }

        result = converter._extract_response_metadata(metadata)

        assert result.get("error_type") == "rate_limit"

    def test_error_type_extraction_auth(self):
        """Verify auth errors are classified correctly."""
        from modules.conversations.message_converter import MessageConverter

        converter = MessageConverter()

        metadata = {
            "error": True,
            "error_type": "AuthenticationError",
            "original_error": "Invalid API key"
        }

        result = converter._extract_response_metadata(metadata)

        assert result.get("error_type") == "auth"

    def test_error_type_extraction_transient(self):
        """Verify transient errors are classified correctly."""
        from modules.conversations.message_converter import MessageConverter

        converter = MessageConverter()

        metadata = {
            "error": True,
            "error_type": "TimeoutError",
            "original_error": "Connection timed out"
        }

        result = converter._extract_response_metadata(metadata)

        assert result.get("error_type") == "transient"

    def test_error_details_populated(self):
        """Verify error_details JSON is populated."""
        from modules.conversations.message_converter import MessageConverter

        converter = MessageConverter()

        metadata = {
            "error": True,
            "error_type": "RateLimitError",
            "original_error": "Rate limit exceeded",
            "provider": "openrouter",
            "model": "gpt-4",
            "retry_after_s": 60
        }

        result = converter._extract_response_metadata(metadata)

        assert "error_details" in result
        assert result["error_details"]["provider"] == "openrouter"
        assert result["error_details"]["model"] == "gpt-4"
        assert result["error_details"]["retry_after_s"] == 60

    def test_no_error_no_extraction(self):
        """Verify no error fields when no error present."""
        from modules.conversations.message_converter import MessageConverter

        converter = MessageConverter()

        metadata = {
            "token_usage": {"total_tokens": 100}
        }

        result = converter._extract_response_metadata(metadata)

        assert "error_type" not in result
        assert "error_details" not in result


class TestDegradationHealthEndpoint:
    """Test suite for _get_degradation_health in public.py."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.all.return_value = []
        return db

    def test_returns_healthy_when_no_issues(self, mock_db):
        """Verify healthy status when no degradation states."""
        from modules.api.public import _get_degradation_health

        result = _get_degradation_health(mock_db)

        assert result["platform"] == "healthy"
        assert result["has_issues"] is False
        assert result["degraded_ecosystems"] == []
        assert result["degraded_agents"] == []

    def test_detects_degraded_platform(self, mock_db):
        """Verify degraded platform is detected."""
        from modules.api.public import _get_degradation_health

        # Mock degraded platform state
        mock_state = Mock()
        mock_state.scope = "platform"
        mock_state.status = "degraded"
        mock_state.entity_id = None
        mock_state.reason = "High error rate"
        mock_db.query.return_value.filter.return_value.all.return_value = [mock_state]

        result = _get_degradation_health(mock_db)

        assert result["platform"] == "degraded"
        assert result["has_issues"] is True

    def test_detects_degraded_agents(self, mock_db):
        """Verify degraded agents are listed."""
        from modules.api.public import _get_degradation_health

        mock_state = Mock()
        mock_state.scope = "agent"
        mock_state.status = "degraded"
        mock_state.entity_id = 42
        mock_state.reason = "High failure rate"
        mock_db.query.return_value.filter.return_value.all.return_value = [mock_state]

        result = _get_degradation_health(mock_db)

        assert result["has_issues"] is True
        assert len(result["degraded_agents"]) == 1
        assert result["degraded_agents"][0]["id"] == 42
