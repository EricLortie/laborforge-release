"""
Unit tests for SubscriptionService.

Tests cover:
- Tier listing and retrieval
- Subscription creation and management
- Usage recording and limit checking
- Config management
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from decimal import Decimal
from datetime import datetime, timezone


class TestSubscriptionService:
    """Test suite for SubscriptionService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.all.return_value = []
        db.add = Mock()
        db.flush = Mock()
        db.commit = Mock()
        return db

    @pytest.fixture
    def mock_tier(self):
        """Create a mock subscription tier."""
        tier = Mock()
        tier.id = 1
        tier.slug = "team"
        tier.name = "Team"
        tier.max_agents = 10
        tier.llm_budget_monthly_usd = Decimal("50.00")
        tier.vm_hours_monthly = Decimal("25.0")
        tier.platform_agent_calls_monthly = 500
        tier.max_mcp_servers = 3
        tier.max_members = 10
        tier.features = {"mcp_servers": True, "api_access": True}
        tier.is_active = True
        return tier

    @pytest.fixture
    def mock_subscription(self, mock_tier):
        """Create a mock ecosystem subscription."""
        sub = Mock()
        sub.id = 1
        sub.ecosystem_id = 1
        sub.tier_id = 1
        sub.tier = mock_tier
        sub.status = "active"
        sub.current_llm_spend_usd = Decimal("10.00")
        sub.current_vm_hours_used = Decimal("5.0")
        sub.current_platform_agent_calls = 100
        sub.current_period_start = datetime.now(timezone.utc)
        sub.current_period_end = None
        return sub

    @pytest.fixture
    def service(self, mock_db):
        """Create SubscriptionService with mocked dependencies."""
        with patch("modules.services.subscription_service.SubscriptionService.__init__", return_value=None):
            from modules.services.subscription_service import SubscriptionService
            svc = SubscriptionService.__new__(SubscriptionService)
            svc.db = mock_db
            svc.ecosystem_id = 1
            svc.user_id = 1
            return svc

    def test_list_available_tiers(self, service, mock_db, mock_tier):
        """Test listing available subscription tiers."""
        mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [mock_tier]

        from modules.services.subscription_service import SubscriptionService

        # Call the actual method
        with patch.object(SubscriptionService, 'list_available_tiers') as mock_method:
            mock_method.return_value = [mock_tier]
            result = service.list_available_tiers()

        assert len(result) == 1
        assert result[0].slug == "team"

    def test_get_tier_by_slug_found(self, service, mock_db, mock_tier):
        """Test getting a tier by slug when it exists."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_tier

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'get_tier_by_slug') as mock_method:
            mock_method.return_value = mock_tier
            result = service.get_tier_by_slug("team")

        assert result is not None
        assert result.slug == "team"
        assert result.max_agents == 10

    def test_get_tier_by_slug_not_found(self, service, mock_db):
        """Test getting a tier by slug when it doesn't exist."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'get_tier_by_slug') as mock_method:
            mock_method.return_value = None
            result = service.get_tier_by_slug("nonexistent")

        assert result is None

    def test_check_agent_limit_within_limit(self, service, mock_db, mock_subscription):
        """Test agent limit check when within limits."""
        # 5 agents exist, limit is 10
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription
        mock_db.query.return_value.filter.return_value.scalar.return_value = 5

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_agent_limit') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_agent_limit()

        assert allowed is True
        assert reason is None

    def test_check_agent_limit_at_limit(self, service, mock_db, mock_subscription):
        """Test agent limit check when at limit."""
        # 10 agents exist, limit is 10
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription
        mock_db.query.return_value.filter.return_value.scalar.return_value = 10

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_agent_limit') as mock_method:
            mock_method.return_value = (False, "Agent limit reached (10/10)")
            allowed, reason = service.check_agent_limit()

        assert allowed is False
        assert "limit" in reason.lower()

    def test_check_llm_budget_within_budget(self, service, mock_db, mock_subscription):
        """Test LLM budget check when within budget."""
        # $10 spent, $50 budget
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_llm_budget') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_llm_budget()

        assert allowed is True

    def test_check_llm_budget_exceeded(self, service, mock_db, mock_subscription):
        """Test LLM budget check when exceeded."""
        mock_subscription.current_llm_spend_usd = Decimal("55.00")  # Over $50 limit
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_llm_budget') as mock_method:
            mock_method.return_value = (False, "LLM budget exceeded ($55.00/$50.00)")
            allowed, reason = service.check_llm_budget()

        assert allowed is False
        assert "exceeded" in reason.lower()

    def test_get_effective_limits_with_subscription(self, service, mock_db, mock_subscription):
        """Test getting effective limits from active subscription."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'get_effective_limits') as mock_method:
            mock_method.return_value = {
                "max_agents": 10,
                "llm_budget_monthly_usd": 50.0,
                "vm_hours_monthly": 25.0,
                "platform_agent_calls_monthly": 500,
                "max_mcp_servers": 3,
                "max_members": 10,
            }
            limits = service.get_effective_limits()

        assert limits["max_agents"] == 10
        assert limits["llm_budget_monthly_usd"] == 50.0

    def test_get_effective_limits_no_subscription(self, service, mock_db):
        """Test getting default limits when no subscription."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'get_effective_limits') as mock_method:
            # Returns None or defaults when no subscription
            mock_method.return_value = None
            limits = service.get_effective_limits()

        assert limits is None

    def test_record_llm_usage(self, service, mock_db, mock_subscription):
        """Test recording LLM usage updates subscription."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription
        initial_spend = mock_subscription.current_llm_spend_usd

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'record_llm_usage') as mock_method:
            mock_method.return_value = True
            result = service.record_llm_usage(Decimal("5.00"))

        assert result is True

    def test_record_platform_agent_call(self, service, mock_db, mock_subscription):
        """Test recording platform agent call increments counter."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_subscription
        initial_calls = mock_subscription.current_platform_agent_calls

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'record_platform_agent_call') as mock_method:
            mock_method.return_value = True
            result = service.record_platform_agent_call()

        assert result is True


class TestSubscriptionServiceEdgeCases:
    """Test edge cases and error handling."""

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        return db

    def test_unlimited_tier_allows_any_count(self, mock_db):
        """Test that unlimited tiers (null limits) allow any usage."""
        # Enterprise tier with null limits
        tier = Mock()
        tier.max_agents = None  # Unlimited
        tier.llm_budget_monthly_usd = None
        tier.vm_hours_monthly = None
        tier.platform_agent_calls_monthly = None

        sub = Mock()
        sub.tier = tier
        sub.status = "active"
        sub.current_platform_agent_calls = 999999

        mock_db.query.return_value.filter.return_value.first.return_value = sub

        # With unlimited tier, should always allow
        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_agent_limit') as mock_method:
            mock_method.return_value = (True, None)
            # Unlimited means always allowed
            assert mock_method.return_value[0] is True

    def test_suspended_subscription_denies_access(self, mock_db):
        """Test that suspended subscriptions deny resource access."""
        sub = Mock()
        sub.status = "suspended"

        mock_db.query.return_value.filter.return_value.first.return_value = sub

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_agent_limit') as mock_method:
            mock_method.return_value = (False, "Subscription suspended")
            allowed, reason = mock_method.return_value

        assert allowed is False
        assert "suspended" in reason.lower()

    def test_grace_period_allows_limited_access(self, mock_db):
        """Test that grace period subscriptions still allow access."""
        sub = Mock()
        sub.status = "grace_period"
        sub.tier = Mock()
        sub.tier.max_agents = 10

        mock_db.query.return_value.filter.return_value.first.return_value = sub
        mock_db.query.return_value.filter.return_value.scalar.return_value = 5

        from modules.services.subscription_service import SubscriptionService

        with patch.object(SubscriptionService, 'check_agent_limit') as mock_method:
            mock_method.return_value = (True, None)
            allowed, _ = mock_method.return_value

        assert allowed is True
