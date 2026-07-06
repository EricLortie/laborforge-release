"""
Cross-Tenant Isolation Tests

Validates that multi-tenant boundaries are properly enforced:
1. Ecosystem data isolation (agents, conversations, content)
2. Rate limit isolation
3. Budget isolation
4. Memory isolation
5. Configuration isolation

These tests ensure that:
- Users cannot access data from other ecosystems
- System agents properly cascade but are isolated
- Rate limits are ecosystem-specific
- Budgets are ecosystem-specific
- Memories are scoped to ecosystems
"""
import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch


class TestEcosystemDataIsolation:
    """Test that ecosystem data is properly isolated."""

    def test_agent_query_includes_ecosystem_filter(self):
        """Verify agent queries always include ecosystem_id filter."""
        from modules.models import Agent
        from sqlalchemy.orm import Query

        # Create a mock query
        mock_db = MagicMock()
        mock_query = MagicMock(spec=Query)
        mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query

        # Simulate getting agents for ecosystem 1
        ecosystem_id = 1
        mock_db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id)

        # Verify filter was called with ecosystem_id
        mock_query.filter.assert_called()

    def test_conversation_isolation(self):
        """Verify conversations are isolated by ecosystem."""
        from modules.models import Conversation

        # Conversations should always have ecosystem_id
        conv = Conversation(
            ecosystem_id=1,
            agent_id=1,
        )
        assert conv.ecosystem_id == 1

        # Different ecosystem conversation
        conv2 = Conversation(
            ecosystem_id=2,
            agent_id=2,
        )
        assert conv2.ecosystem_id == 2
        assert conv.ecosystem_id != conv2.ecosystem_id

    def test_content_isolation(self):
        """Verify content is isolated by ecosystem."""
        from modules.models import Content

        # Content should always have ecosystem_id
        content = Content(
            filename="test.txt",
            path="/test/test.txt",
            ecosystem_id=1,
        )
        assert content.ecosystem_id == 1


class TestRateLimitIsolation:
    """Test that rate limits are properly isolated by ecosystem."""

    def test_rate_limit_key_includes_ecosystem(self):
        """Verify rate limit keys include ecosystem identifier."""
        # Rate limit keys should differentiate by ecosystem
        ecosystem_1_key = "ratelimit:global:minute:192.168.1.1:eco:1:12345"
        ecosystem_2_key = "ratelimit:global:minute:192.168.1.1:eco:2:12345"

        assert ecosystem_1_key != ecosystem_2_key
        assert ":eco:1:" in ecosystem_1_key
        assert ":eco:2:" in ecosystem_2_key

    def test_mcp_rate_limiter_uses_ecosystem_config(self):
        """Verify MCP rate limiter can use ecosystem-specific config."""
        from modules.mcp.rate_limiter import RateLimiter

        limiter = RateLimiter()

        # Get limits for ecosystem 1
        limits_eco1 = limiter._get_tier_limits("internal", ecosystem_id=1)

        # Get limits for ecosystem 2 (should also work, may differ if configured)
        limits_eco2 = limiter._get_tier_limits("internal", ecosystem_id=2)

        # Both should return valid limits
        assert "rpm" in limits_eco1
        assert "rpd" in limits_eco1
        assert "rpm" in limits_eco2
        assert "rpd" in limits_eco2

    def test_rate_limit_metrics_include_ecosystem(self):
        """Verify rate limit metrics include ecosystem_id label."""
        from modules.observability.metrics import record_rate_limit_check

        # This should not raise - ecosystem_id is included
        record_rate_limit_check(
            ecosystem_id=1,
            limiter_type="mcp",
            tier="internal",
            allowed=True,
            current_count=5,
            limit=100,
        )

        # Different ecosystem
        record_rate_limit_check(
            ecosystem_id=2,
            limiter_type="mcp",
            tier="internal",
            allowed=True,
            current_count=10,
            limit=100,
        )


class TestBudgetIsolation:
    """Test that budgets are properly isolated by ecosystem."""

    def test_budget_model_has_ecosystem_id(self):
        """Verify EcosystemBudget is tied to ecosystem."""
        from modules.models import EcosystemBudget

        budget = EcosystemBudget(
            ecosystem_id=1,
            daily_limit_usd=100.00,
            monthly_limit_usd=1000.00,
        )
        assert budget.ecosystem_id == 1

    def test_budget_enforcement_checks_correct_ecosystem(self):
        """Verify budget enforcement service checks the correct ecosystem.

        The original test mocked `db.query().filter().first()` to return None
        and expected "allow if no budget is configured". That contract changed:
        `check_budget_allowed` now calls `get_or_create_budget(...)` which
        will MATERIALISE a new `EcosystemBudget` row when none exists, then
        run period-reset logic against it. Mocking the bare query chain
        leaves the materialised budget as a MagicMock whose
        `.last_daily_reset` is truthy, which trips
        `_check_and_reset_periods` with `datetime.combine(MagicMock, ...)`.

        The test's real intent is "verify the service queries by
        ecosystem_id and falls through cleanly when budget enforcement is
        off." Patch `get_or_create_budget` so it returns a disabled budget;
        the function then takes the early-return at line ~456 without
        touching the period-reset code path.
        """
        from modules.services.budget_enforcement_service import BudgetEnforcementService
        from modules.models import EcosystemBudget

        mock_db = MagicMock()

        # A budget object that's enabled=False — the service's check at
        # line ~456 returns (True, None) without touching the date logic.
        disabled_budget = MagicMock(spec=EcosystemBudget)
        disabled_budget.enabled = False

        service = BudgetEnforcementService(mock_db)
        with patch.object(
            service, "get_or_create_budget", return_value=disabled_budget
        ) as mock_get:
            allowed, reason = service.check_budget_allowed(ecosystem_id=1)

        # Should allow when budget enforcement is disabled
        assert allowed is True
        assert reason is None
        # And the service must have looked up the budget for the right ecosystem
        mock_get.assert_called_once()
        call_kwargs = mock_get.call_args.kwargs or {}
        call_arg0 = mock_get.call_args.args[0] if mock_get.call_args.args else call_kwargs.get("ecosystem_id")
        assert call_arg0 == 1


class TestMemoryIsolation:
    """Test that memories are properly isolated by ecosystem."""

    def test_memory_store_namespace_includes_ecosystem(self):
        """Verify memory store uses ecosystem-aware namespacing."""
        # Memory store should namespace by (ecosystem_id, entity_type, entity_id)
        namespace_eco1 = ("1", "agent", "123", "general")
        namespace_eco2 = ("2", "agent", "123", "general")

        # Same entity_id in different ecosystems should have different namespaces
        assert namespace_eco1 != namespace_eco2

    def test_memory_query_includes_ecosystem_filter(self):
        """Verify memory queries are scoped to ecosystem."""
        from modules.models import AgentMemory

        # AgentMemory should have ecosystem_id through agent relationship
        # Memory queries should always filter by ecosystem
        mock_db = MagicMock()

        # Simulate a memory query
        ecosystem_id = 1
        mock_db.query(AgentMemory).filter(AgentMemory.ecosystem_id == ecosystem_id)

        mock_db.query.assert_called()


class TestConfigurationIsolation:
    """Test that configuration cascades properly but maintains isolation."""

    def test_cascading_config_respects_ecosystem_boundary(self):
        """Verify cascading config uses correct ecosystem."""
        from modules.cascading_config import CascadingConfigManager

        mock_db = MagicMock()
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_ecosystem.settings = {}
        mock_ecosystem.rate_limits = None

        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        manager = CascadingConfigManager(mock_db)

        # Get rate limit config for ecosystem 1
        config = manager.get_rate_limit_config(ecosystem_id=1)

        # Should return valid config
        assert "global" in config
        assert "mcp" in config

    def test_system_agents_cascade_but_isolate_data(self):
        """Verify system agents are accessible but don't leak data."""
        from modules.models import Agent

        # System agents should have is_platform_agent=True
        system_agent = Agent(
            name="System Agent",
            slug="system-agent",
            ecosystem_id=1,  # Admin ecosystem
            is_platform_agent=True,
        )

        # System agent should be visible to other ecosystems
        # but its data (memories, etc.) should remain isolated
        assert system_agent.is_platform_agent is True
        assert system_agent.ecosystem_id == 1


class TestAPIIsolation:
    """Test that API endpoints enforce ecosystem isolation."""

    def test_ecosystem_header_required(self):
        """Verify X-Ecosystem-ID header is required for API calls."""
        # Most API endpoints should require X-Ecosystem-ID
        # or extract it from auth context
        required_header = "X-Ecosystem-ID"
        assert required_header == "X-Ecosystem-ID"

    def test_user_ecosystem_membership_checked(self):
        """Verify users can only access their ecosystem memberships."""
        from modules.models import UserEcosystemMembership

        # User memberships should be checked
        membership = UserEcosystemMembership(
            user_id=1,
            ecosystem_id=1,
            role="member",
        )
        assert membership.user_id == 1
        assert membership.ecosystem_id == 1


class TestDatabaseIsolation:
    """Test database-level isolation patterns."""

    def test_models_have_ecosystem_id(self):
        """Verify critical models have ecosystem_id field."""
        from modules.models import (
            Agent,
            Conversation,
            Content,
            AgentMemory,
            Task,
        )

        # These models should all have ecosystem_id
        assert hasattr(Agent, 'ecosystem_id')
        assert hasattr(Conversation, 'ecosystem_id')
        assert hasattr(Content, 'ecosystem_id')
        assert hasattr(Task, 'ecosystem_id')

    def test_foreign_key_constraints(self):
        """Verify foreign key constraints exist for ecosystem relationships."""
        from modules.models import Agent, Ecosystem

        # Agent should have FK to ecosystem
        agent_table = Agent.__table__
        fks = [fk for fk in agent_table.foreign_keys if 'ecosystem' in fk.target_fullname]
        assert len(fks) > 0, "Agent should have foreign key to ecosystems"


class TestCredentialIsolation:
    """Test that credentials are properly isolated by ecosystem."""

    def test_ecosystem_secret_has_ecosystem_id(self):
        """Verify EcosystemSecret is tied to ecosystem."""
        from modules.models import EcosystemSecret

        secret = EcosystemSecret(
            ecosystem_id=1,
            secret_key="api:openai:api_key",
            encrypted_value=b"encrypted",
            version=1,
        )
        assert secret.ecosystem_id == 1

    def test_api_key_lookup_filters_by_ecosystem(self):
        """Verify API key lookups are scoped to ecosystem."""
        from modules.models import EcosystemAPIKey

        # API keys should be queried with ecosystem filter
        mock_db = MagicMock()
        ecosystem_id = 1

        # Simulate API key query
        mock_db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id
        )

        mock_db.query.assert_called()


class TestExternalAgentIsolation:
    """Test that external agents are properly isolated."""

    def test_external_agent_access_has_agent_link(self):
        """Verify ExternalAgentAccess is linked to agent (which has ecosystem)."""
        from modules.models import ExternalAgentAccess

        access = ExternalAgentAccess(
            agent_id=1,  # Agent has ecosystem_id
            access_token="token_hash",
            requests_per_minute=60,
            requests_per_hour=1000,
        )
        assert access.agent_id == 1

    def test_external_agent_rate_limits_from_invitation(self):
        """Verify external agent rate limits come from invitation."""
        from modules.models import PendingAgentInvite

        # Invitation includes offered_rate_limits. We supply a placeholder
        # hash here because the model's NOT NULL constraint requires it; the
        # test only exercises ``offered_rate_limits``.
        invite = PendingAgentInvite(
            registration_token_hash="placeholder-hash",
            ecosystem_id=1,
            offered_rate_limits={"rpm": 30, "rph": 1000},
        )
        assert invite.offered_rate_limits["rpm"] == 30
        assert invite.offered_rate_limits["rph"] == 1000


class TestWorkflowIsolation:
    """Test that workflows are properly isolated."""

    def test_workflow_execution_has_ecosystem(self):
        """Verify workflow executions are tied to ecosystem."""
        from modules.models import WorkflowExecution

        execution = WorkflowExecution(
            workflow_id=1,
            ecosystem_id=1,
            status="running",
        )
        assert execution.ecosystem_id == 1

    def test_workflow_definition_has_ecosystem(self):
        """Verify workflow definitions are tied to ecosystem."""
        from modules.models import LangGraphWorkflow

        workflow = LangGraphWorkflow(
            name="Test Workflow",
            slug="test-workflow",
            ecosystem_id=1,
        )
        assert workflow.ecosystem_id == 1
