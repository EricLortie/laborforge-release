"""
Pytest fixtures for subscription unit tests.
"""

import pytest
from unittest.mock import Mock, MagicMock
from decimal import Decimal
from datetime import datetime, timezone


@pytest.fixture
def mock_subscription_tier():
    """Create a mock subscription tier."""
    tier = Mock()
    tier.id = 1
    tier.slug = "team"
    tier.name = "Team"
    tier.description = "For teams"
    tier.price_monthly_usd = Decimal("99.00")
    tier.price_yearly_usd = Decimal("990.00")
    tier.max_agents = 10
    tier.llm_budget_monthly_usd = Decimal("50.00")
    tier.vm_hours_monthly = Decimal("25.0")
    tier.platform_agent_calls_monthly = 500
    tier.max_mcp_servers = 3
    tier.max_members = 10
    tier.max_storage_gb = Decimal("10.0")
    tier.features = {
        "mcp_servers": True,
        "api_access": True,
        "federation": False,
        "priority_support": False,
    }
    tier.overage_rate_llm_per_dollar = Decimal("1.5")
    tier.overage_rate_vm_per_hour = Decimal("2.0")
    tier.sort_order = 2
    tier.is_popular = True
    tier.is_custom = False
    tier.is_active = True
    tier.stripe_product_id = None
    tier.stripe_price_monthly_id = None
    tier.stripe_price_yearly_id = None
    return tier


@pytest.fixture
def mock_ecosystem_subscription(mock_subscription_tier):
    """Create a mock ecosystem subscription."""
    sub = Mock()
    sub.id = 1
    sub.ecosystem_id = 1
    sub.tier_id = mock_subscription_tier.id
    sub.tier = mock_subscription_tier
    sub.status = "active"
    sub.billing_interval = "monthly"
    sub.stripe_subscription_id = None
    sub.stripe_status = None
    sub.current_period_start = datetime.now(timezone.utc)
    sub.current_period_end = None
    sub.current_llm_spend_usd = Decimal("25.00")
    sub.current_vm_hours_used = Decimal("10.0")
    sub.current_platform_agent_calls = 250
    sub.overage_charges_usd = Decimal("0.00")
    sub.grace_period_start = None
    sub.created_at = datetime.now(timezone.utc)
    sub.updated_at = datetime.now(timezone.utc)
    return sub


@pytest.fixture
def mock_subscription_config():
    """Create a mock subscription config."""
    config = Mock()
    config.id = 1
    config.ecosystem_id = 1
    config.is_enabled = True
    config.billing_email = "billing@example.com"
    config.billing_name = "Test Ecosystem"
    config.overage_policy = "hard_cap"
    config.grace_period_days = 7
    config.stripe_customer_id = None
    config.features_enabled = {}
    return config


@pytest.fixture
def all_subscription_tiers():
    """Create all 4 subscription tiers."""
    tiers = []

    # Starter
    starter = Mock()
    starter.id = 1
    starter.slug = "starter"
    starter.name = "Starter"
    starter.price_monthly_usd = Decimal("29.00")
    starter.max_agents = 3
    starter.llm_budget_monthly_usd = Decimal("10.00")
    starter.vm_hours_monthly = Decimal("5.0")
    starter.platform_agent_calls_monthly = 100
    starter.max_mcp_servers = 0
    starter.features = {"mcp_servers": False, "api_access": True}
    starter.is_active = True
    starter.sort_order = 1
    tiers.append(starter)

    # Team
    team = Mock()
    team.id = 2
    team.slug = "team"
    team.name = "Team"
    team.price_monthly_usd = Decimal("99.00")
    team.max_agents = 10
    team.llm_budget_monthly_usd = Decimal("50.00")
    team.vm_hours_monthly = Decimal("25.0")
    team.platform_agent_calls_monthly = 500
    team.max_mcp_servers = 3
    team.features = {"mcp_servers": True, "api_access": True}
    team.is_active = True
    team.sort_order = 2
    team.is_popular = True
    tiers.append(team)

    # Business
    business = Mock()
    business.id = 3
    business.slug = "business"
    business.name = "Business"
    business.price_monthly_usd = Decimal("299.00")
    business.max_agents = 25
    business.llm_budget_monthly_usd = Decimal("200.00")
    business.vm_hours_monthly = Decimal("100.0")
    business.platform_agent_calls_monthly = 2000
    business.max_mcp_servers = None  # Unlimited
    business.features = {"mcp_servers": True, "api_access": True, "federation": True}
    business.is_active = True
    business.sort_order = 3
    tiers.append(business)

    # Enterprise
    enterprise = Mock()
    enterprise.id = 4
    enterprise.slug = "enterprise"
    enterprise.name = "Enterprise"
    enterprise.price_monthly_usd = None  # Custom pricing
    enterprise.max_agents = None  # Unlimited
    enterprise.llm_budget_monthly_usd = None
    enterprise.vm_hours_monthly = None
    enterprise.platform_agent_calls_monthly = None
    enterprise.max_mcp_servers = None
    enterprise.features = {"mcp_servers": True, "api_access": True, "federation": True, "custom_branding": True}
    enterprise.is_active = True
    enterprise.sort_order = 4
    enterprise.is_custom = True
    tiers.append(enterprise)

    return tiers
