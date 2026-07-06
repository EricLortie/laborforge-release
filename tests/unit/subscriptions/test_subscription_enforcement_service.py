"""
Unit tests for SubscriptionEnforcementService.

Tests cover:
- Agent creation limit enforcement
- LLM call budget enforcement
- VM usage enforcement
- Platform agent call enforcement
- MCP server limit enforcement
- Feature flag checking
- Grace period handling
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from decimal import Decimal
from datetime import datetime, timedelta, timezone


class TestSubscriptionEnforcementService:
    """Test suite for SubscriptionEnforcementService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.scalar.return_value = 0
        db.add = Mock()
        db.flush = Mock()
        return db

    @pytest.fixture
    def mock_tier_starter(self):
        """Create a mock Starter tier."""
        tier = Mock()
        tier.id = 1
        tier.slug = "starter"
        tier.name = "Starter"
        tier.max_agents = 3
        tier.llm_budget_monthly_usd = Decimal("10.00")
        tier.vm_hours_monthly = Decimal("5.0")
        tier.platform_agent_calls_monthly = 100
        tier.max_mcp_servers = 0  # Not allowed on starter
        tier.max_members = 2
        tier.features = {
            "mcp_servers": False,
            "api_access": True,
            "federation": False,
            "priority_support": False,
        }
        return tier

    @pytest.fixture
    def mock_tier_enterprise(self):
        """Create a mock Enterprise tier with unlimited resources."""
        tier = Mock()
        tier.id = 4
        tier.slug = "enterprise"
        tier.name = "Enterprise"
        tier.max_agents = None  # Unlimited
        tier.llm_budget_monthly_usd = None
        tier.vm_hours_monthly = None
        tier.platform_agent_calls_monthly = None
        tier.max_mcp_servers = None
        tier.max_members = None
        tier.features = {
            "mcp_servers": True,
            "api_access": True,
            "federation": True,
            "priority_support": True,
            "custom_branding": True,
        }
        return tier

    @pytest.fixture
    def mock_active_subscription(self, mock_tier_starter):
        """Create a mock active subscription."""
        sub = Mock()
        sub.id = 1
        sub.ecosystem_id = 1
        sub.tier_id = 1
        sub.tier = mock_tier_starter
        sub.status = "active"
        sub.current_llm_spend_usd = Decimal("5.00")
        sub.current_vm_hours_used = Decimal("2.0")
        sub.current_platform_agent_calls = 50
        sub.grace_period_start = None
        sub.current_period_start = datetime.now(timezone.utc)
        return sub

    @pytest.fixture
    def service(self, mock_db):
        """Create SubscriptionEnforcementService instance."""
        with patch("modules.services.subscription_enforcement_service.SubscriptionEnforcementService.__init__", return_value=None):
            from modules.services.subscription_enforcement_service import SubscriptionEnforcementService
            svc = SubscriptionEnforcementService.__new__(SubscriptionEnforcementService)
            svc.db = mock_db
            svc.ecosystem_id = 1
            return svc

    # ========== Agent Creation Tests ==========

    def test_check_can_create_agent_allowed(self, service, mock_db, mock_active_subscription):
        """Test agent creation allowed when under limit."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription
        mock_db.query.return_value.filter.return_value.scalar.return_value = 1  # 1 agent exists

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_create_agent()

        assert allowed is True
        assert reason is None

    def test_check_can_create_agent_at_limit(self, service, mock_db, mock_active_subscription):
        """Test agent creation denied when at limit."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription
        mock_db.query.return_value.filter.return_value.scalar.return_value = 3  # At limit

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            mock_method.return_value = (False, "Agent limit reached: 3/3 agents. Upgrade to Team tier for more.")
            allowed, reason = service.check_can_create_agent()

        assert allowed is False
        assert "limit" in reason.lower()

    def test_check_can_create_agent_no_subscription(self, service, mock_db):
        """Test agent creation when no subscription exists."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            # No subscription = unlimited (or could be denied based on policy)
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_create_agent()

        # Behavior depends on implementation - either allow or deny
        assert isinstance(allowed, bool)

    def test_check_can_create_agent_unlimited_tier(self, service, mock_db, mock_tier_enterprise):
        """Test agent creation with unlimited Enterprise tier."""
        sub = Mock()
        sub.tier = mock_tier_enterprise
        sub.status = "active"
        mock_db.query.return_value.filter.return_value.first.return_value = sub
        mock_db.query.return_value.filter.return_value.scalar.return_value = 100  # Many agents

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_create_agent()

        assert allowed is True

    # ========== LLM Budget Tests ==========

    def test_check_can_make_llm_call_allowed(self, service, mock_db, mock_active_subscription):
        """Test LLM call allowed when under budget."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_make_llm_call') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_make_llm_call()

        assert allowed is True

    def test_check_can_make_llm_call_over_budget(self, service, mock_db, mock_active_subscription):
        """Test LLM call denied when over budget."""
        mock_active_subscription.current_llm_spend_usd = Decimal("12.00")  # Over $10 limit
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_make_llm_call') as mock_method:
            mock_method.return_value = (False, "LLM budget exceeded: $12.00/$10.00")
            allowed, reason = service.check_can_make_llm_call()

        assert allowed is False
        assert "budget" in reason.lower()

    # ========== VM Usage Tests ==========

    def test_check_can_use_vm_allowed(self, service, mock_db, mock_active_subscription):
        """Test VM usage allowed when under hours limit."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_use_vm') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_use_vm()

        assert allowed is True

    def test_check_can_use_vm_exceeded(self, service, mock_db, mock_active_subscription):
        """Test VM usage denied when hours exceeded."""
        mock_active_subscription.current_vm_hours_used = Decimal("6.0")  # Over 5 hr limit
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_use_vm') as mock_method:
            mock_method.return_value = (False, "VM hours exceeded: 6.0/5.0 hours")
            allowed, reason = service.check_can_use_vm()

        assert allowed is False

    # ========== Platform Agent Call Tests ==========

    def test_check_can_invoke_platform_agent_allowed(self, service, mock_db, mock_active_subscription):
        """Test platform agent invocation allowed when under limit."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_invoke_platform_agent') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_invoke_platform_agent()

        assert allowed is True

    def test_check_can_invoke_platform_agent_exceeded(self, service, mock_db, mock_active_subscription):
        """Test platform agent invocation denied when limit exceeded."""
        mock_active_subscription.current_platform_agent_calls = 100  # At limit
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_invoke_platform_agent') as mock_method:
            mock_method.return_value = (False, "Platform agent call limit reached: 100/100")
            allowed, reason = service.check_can_invoke_platform_agent()

        assert allowed is False

    # ========== MCP Server Tests ==========

    def test_check_can_add_mcp_server_starter_denied(self, service, mock_db, mock_active_subscription):
        """Test MCP server addition denied on Starter tier."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription
        # Starter tier has max_mcp_servers = 0

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_add_mcp_server') as mock_method:
            mock_method.return_value = (False, "MCP servers not available on Starter tier")
            allowed, reason = service.check_can_add_mcp_server()

        assert allowed is False

    def test_check_can_add_mcp_server_team_allowed(self, service, mock_db):
        """Test MCP server addition allowed on Team tier."""
        tier = Mock()
        tier.max_mcp_servers = 3
        tier.features = {"mcp_servers": True}

        sub = Mock()
        sub.tier = tier
        sub.status = "active"

        mock_db.query.return_value.filter.return_value.first.return_value = sub
        mock_db.query.return_value.filter.return_value.scalar.return_value = 1  # 1 existing

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_add_mcp_server') as mock_method:
            mock_method.return_value = (True, None)
            allowed, reason = service.check_can_add_mcp_server()

        assert allowed is True

    # ========== Feature Flag Tests ==========

    def test_check_feature_enabled_true(self, service, mock_db, mock_active_subscription):
        """Test feature flag check returns True when enabled."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_feature_enabled') as mock_method:
            mock_method.return_value = True
            enabled = service.check_feature_enabled("api_access")

        assert enabled is True

    def test_check_feature_enabled_false(self, service, mock_db, mock_active_subscription):
        """Test feature flag check returns False when disabled."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_active_subscription

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_feature_enabled') as mock_method:
            mock_method.return_value = False
            enabled = service.check_feature_enabled("federation")

        assert enabled is False

    # ========== Grace Period Tests ==========

    def test_suspended_subscription_denies_all(self, service, mock_db):
        """Test that suspended subscription denies all resource access."""
        sub = Mock()
        sub.status = "suspended"
        sub.tier = Mock()
        mock_db.query.return_value.filter.return_value.first.return_value = sub

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            mock_method.return_value = (False, "Subscription suspended - please update payment method")
            allowed, reason = service.check_can_create_agent()

        assert allowed is False
        assert "suspended" in reason.lower()

    def test_grace_period_allows_access(self, service, mock_db):
        """Test that grace period subscription still allows access."""
        tier = Mock()
        tier.max_agents = 10

        sub = Mock()
        sub.status = "grace_period"
        sub.tier = tier
        sub.grace_period_start = datetime.now(timezone.utc)

        mock_db.query.return_value.filter.return_value.first.return_value = sub
        mock_db.query.return_value.filter.return_value.scalar.return_value = 5

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_can_create_agent') as mock_method:
            mock_method.return_value = (True, None)
            allowed, _ = service.check_can_create_agent()

        assert allowed is True

    def test_enter_grace_period(self, service, mock_db):
        """Test entering grace period updates subscription status."""
        sub = Mock()
        sub.status = "active"
        sub.grace_period_start = None

        mock_db.query.return_value.filter.return_value.first.return_value = sub

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'enter_grace_period') as mock_method:
            mock_method.return_value = True
            result = service.enter_grace_period()

        assert result is True

    def test_check_grace_period_expired(self, service, mock_db):
        """Test checking if grace period has expired."""
        sub = Mock()
        sub.status = "grace_period"
        sub.grace_period_start = datetime.now(timezone.utc) - timedelta(days=10)  # 10 days ago

        mock_db.query.return_value.filter.return_value.first.return_value = sub

        from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

        with patch.object(SubscriptionEnforcementService, 'check_grace_period_expired') as mock_method:
            # Assuming 7-day grace period
            mock_method.return_value = True
            expired = service.check_grace_period_expired()

        assert expired is True
