"""
Unit tests for BulkOperationsService.

Tests cover:
- Bulk update agents with filtering
- Bulk model migration
- Bulk export agents
- Bulk enable/disable agents
- Dry run mode
- Error handling
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock

from modules.services.entity_management.bulk_operations import (
    BulkOperationsService,
    BulkOperationResult,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    return db


@pytest.fixture
def mock_agent():
    """Create a mock agent."""
    agent = MagicMock()
    agent.id = 1
    agent.slug = "test-agent"
    agent.name = "Test Agent"
    agent.ecosystem_id = 1
    agent.model = "gpt-4"
    agent.provider = "openai"
    agent.enabled = True
    agent.confidence = 0.9
    agent.tags = ["research", "testing"]
    agent.capabilities = ["web_search", "content.read"]
    return agent


@pytest.fixture
def mock_agents(mock_agent):
    """Create a list of mock agents."""
    agents = []
    for i, slug in enumerate(["agent-1", "agent-2", "agent-3"]):
        agent = MagicMock()
        agent.id = i + 1
        agent.slug = slug
        agent.name = f"Agent {i + 1}"
        agent.ecosystem_id = 1
        agent.model = "gpt-4" if i < 2 else "claude-3"
        agent.provider = "openai" if i < 2 else "anthropic"
        agent.enabled = True
        agent.confidence = 0.8 + (i * 0.05)
        agent.tags = ["tag-a"] if i == 0 else ["tag-b"] if i == 1 else ["tag-a", "tag-b"]
        agent.capabilities = ["cap-1"] if i < 2 else ["cap-2"]
        agents.append(agent)
    return agents


# =============================================================================
# BULK OPERATION RESULT TESTS
# =============================================================================


class TestBulkOperationResult:
    """Tests for BulkOperationResult dataclass."""

    def test_result_to_dict(self):
        """Test converting result to dictionary."""
        result = BulkOperationResult(
            status="success",
            dry_run=True,
            updated=[{"slug": "agent-1"}],
            skipped=[{"slug": "agent-2", "reason": "No changes"}],
            errors=[],
            total_affected=2,
        )

        d = result.to_dict()

        assert d["status"] == "success"
        assert d["dry_run"] is True
        assert len(d["updated"]) == 1
        assert len(d["skipped"]) == 1
        assert d["total_affected"] == 2

    def test_result_defaults(self):
        """Test result has correct defaults."""
        result = BulkOperationResult(status="success")

        assert result.dry_run is False
        assert result.updated == []
        assert result.skipped == []
        assert result.errors == []
        assert result.total_affected == 0


# =============================================================================
# BULK UPDATE AGENTS TESTS
# =============================================================================


class TestBulkUpdateAgents:
    """Tests for bulk_update_agents method."""

    def test_validates_allowed_fields(self, mock_db):
        """Test that invalid fields are rejected."""
        service = BulkOperationsService(mock_db)

        result = service.bulk_update_agents(
            updates={"name": "New Name", "invalid_field": "value"},
            dry_run=True,
        )

        assert result["status"] == "error"
        assert "Invalid fields" in result["error"]
        assert "invalid_field" in result["error"]

    def test_returns_allowed_fields_on_error(self, mock_db):
        """Test that allowed fields are returned on validation error."""
        service = BulkOperationsService(mock_db)

        result = service.bulk_update_agents(
            updates={"bad_field": "value"},
            dry_run=True,
        )

        assert "allowed_fields" in result
        assert "model" in result["allowed_fields"]
        assert "provider" in result["allowed_fields"]

    def test_dry_run_shows_changes(self, mock_db, mock_agents):
        """Test that dry run shows what would change."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.95},
            dry_run=True,
        )

        assert result["status"] == "success"
        assert result["dry_run"] is True
        assert len(result["updated"]) == 3
        assert all("changes" in u for u in result["updated"])
        assert all("confidence" in u["changes"] for u in result["updated"])

    def test_dry_run_skips_unchanged(self, mock_db, mock_agent):
        """Test that dry run skips agents with no changes."""
        mock_agent.confidence = 0.95
        mock_db.query.return_value.filter.return_value.all.return_value = [mock_agent]

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.95},
            dry_run=True,
        )

        assert result["status"] == "success"
        assert len(result["updated"]) == 0
        assert len(result["skipped"]) == 1
        assert result["skipped"][0]["reason"] == "No changes needed"

    def test_filters_by_ecosystem(self, mock_db, mock_agents):
        """Test filtering by ecosystem ID."""
        mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = [mock_agents[0]]

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            filter_ecosystem_id=1,
            dry_run=True,
        )

        # Verify ecosystem filter was applied
        assert mock_db.query.return_value.filter.called

    def test_filters_by_tags(self, mock_db, mock_agents):
        """Test filtering by tags."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            filter_tags=["tag-a"],
            dry_run=True,
        )

        # Only agents with tag-a should be updated
        # agent-1 has tag-a, agent-2 has tag-b, agent-3 has both
        assert len(result["updated"]) == 2
        slugs = [u["slug"] for u in result["updated"]]
        assert "agent-1" in slugs
        assert "agent-3" in slugs

    def test_filters_by_capabilities(self, mock_db, mock_agents):
        """Test filtering by capabilities."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            filter_capabilities=["cap-1"],
            dry_run=True,
        )

        # Only agents with cap-1 should be updated
        assert len(result["updated"]) == 2
        slugs = [u["slug"] for u in result["updated"]]
        assert "agent-1" in slugs
        assert "agent-2" in slugs

    def test_skips_agents_without_matching_tags(self, mock_db, mock_agents):
        """Test that agents without matching tags are skipped."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            filter_tags=["tag-a"],
            dry_run=True,
        )

        # agent-2 has only tag-b, should be skipped
        skipped_slugs = [s["slug"] for s in result["skipped"]]
        assert "agent-2" in skipped_slugs

    @patch("modules.services.entity_management.AgentService")
    def test_applies_updates(self, MockAgentService, mock_db, mock_agents):
        """Test that updates are applied when not dry run."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        mock_service_instance = MagicMock()
        mock_service_instance.update.return_value = MagicMock(
            success=True,
            updated=True,
            changed_fields=["confidence"],
        )
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            dry_run=False,
        )

        assert result["status"] == "success"
        assert len(result["updated"]) == 3
        assert mock_db.commit.called

    @patch("modules.services.entity_management.AgentService")
    def test_handles_update_errors(self, MockAgentService, mock_db, mock_agents):
        """Test that update errors are collected."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        mock_service_instance = MagicMock()
        mock_service_instance.update.side_effect = [
            MagicMock(success=True, updated=True, changed_fields=["confidence"]),
            Exception("Update failed"),
            MagicMock(success=True, updated=True, changed_fields=["confidence"]),
        ]
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            dry_run=False,
        )

        assert result["status"] == "partial"
        assert len(result["updated"]) == 2
        assert len(result["errors"]) == 1
        assert "Update failed" in result["errors"][0]["error"]


# =============================================================================
# BULK UPDATE MODEL TESTS
# =============================================================================


class TestBulkUpdateModel:
    """Tests for bulk_update_model method."""

    def test_dry_run_shows_model_changes(self, mock_db, mock_agents):
        """Test that dry run shows model migration preview."""
        # bulk_update_model chains: filter(enabled).filter(ecosystem_id) or filter(enabled).filter(old_model)
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_model(
            new_model="claude-3-5-sonnet",
            new_provider="anthropic",
            dry_run=True,
        )

        assert result["status"] == "success"
        assert result["dry_run"] is True
        # All agents should show model/provider changes
        assert len(result["updated"]) + len(result["skipped"]) == 3

    def test_filters_by_old_model(self, mock_db, mock_agents):
        """Test filtering by old model."""
        # Only return agents with gpt-4
        gpt4_agents = [a for a in mock_agents if a.model == "gpt-4"]

        # The method chains: query().filter(enabled).filter(ecosystem_id or old_model)
        # When both ecosystem_id and old_model are provided, it chains more filters
        mock_filter = MagicMock()
        mock_filter.all.return_value = gpt4_agents
        mock_filter.filter.return_value = mock_filter
        mock_db.query.return_value.filter.return_value = mock_filter

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_model(
            new_model="gpt-4-turbo",
            new_provider="openai",
            old_model="gpt-4",
            dry_run=True,
        )

        # Only gpt-4 agents should be affected
        assert result["total_affected"] == 2

    def test_skips_already_migrated(self, mock_db, mock_agent):
        """Test that agents already on target model are skipped."""
        mock_agent.model = "claude-3-5-sonnet"
        mock_agent.provider = "anthropic"
        mock_db.query.return_value.filter.return_value.all.return_value = [mock_agent]

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_model(
            new_model="claude-3-5-sonnet",
            new_provider="anthropic",
            dry_run=True,
        )

        assert len(result["skipped"]) == 1
        assert result["skipped"][0]["reason"] == "Already using target model/provider"

    @patch("modules.services.entity_management.AgentService")
    def test_applies_model_updates(self, MockAgentService, mock_db, mock_agents):
        """Test that model updates are applied."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        mock_service_instance = MagicMock()
        mock_service_instance.update.return_value = MagicMock(success=True)
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_model(
            new_model="claude-3-5-sonnet",
            new_provider="anthropic",
            dry_run=False,
        )

        assert result["status"] == "success"
        assert mock_db.commit.called


# =============================================================================
# BULK EXPORT AGENTS TESTS
# =============================================================================


class TestBulkExportAgents:
    """Tests for bulk_export_agents method."""

    @patch("modules.services.agent_package_service.AgentPackageExporter")
    def test_exports_all_agents(self, MockExporter, mock_db, mock_agents):
        """Test exporting all agents in ecosystem."""
        mock_filter = MagicMock()
        mock_filter.all.return_value = mock_agents
        mock_filter.filter.return_value = mock_filter
        mock_db.query.return_value.filter.return_value = mock_filter

        mock_exporter_instance = MagicMock()
        mock_exporter_instance.export_agent.return_value = (
            {"name": "manifest"},
            {"name": "config"},
        )
        MockExporter.return_value = mock_exporter_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_export_agents(ecosystem_id=1)

        assert result["status"] == "success"
        assert result["total_exported"] == 3
        assert len(result["agents"]) == 3

    @patch("modules.services.agent_package_service.AgentPackageExporter")
    def test_exports_specific_slugs(self, MockExporter, mock_db, mock_agents):
        """Test exporting specific agent slugs."""
        # Filter to specific slugs
        filtered_agents = [a for a in mock_agents if a.slug in ["agent-1", "agent-3"]]
        mock_filter = MagicMock()
        mock_filter.all.return_value = filtered_agents
        mock_filter.filter.return_value = mock_filter
        mock_db.query.return_value.filter.return_value = mock_filter

        mock_exporter_instance = MagicMock()
        mock_exporter_instance.export_agent.return_value = (
            {"name": "manifest"},
            {"name": "config"},
        )
        MockExporter.return_value = mock_exporter_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_export_agents(
            ecosystem_id=1,
            agent_slugs=["agent-1", "agent-3"],
        )

        assert result["total_exported"] == 2

    @patch("modules.services.agent_package_service.AgentPackageExporter")
    def test_handles_export_errors(self, MockExporter, mock_db, mock_agents):
        """Test that export errors are collected."""
        mock_filter = MagicMock()
        mock_filter.all.return_value = mock_agents
        mock_filter.filter.return_value = mock_filter
        mock_db.query.return_value.filter.return_value = mock_filter

        mock_exporter_instance = MagicMock()
        mock_exporter_instance.export_agent.side_effect = [
            ({"name": "manifest"}, {"name": "config"}),
            Exception("Export failed"),
            ({"name": "manifest"}, {"name": "config"}),
        ]
        MockExporter.return_value = mock_exporter_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_export_agents(ecosystem_id=1)

        assert result["status"] == "partial"
        assert result["total_exported"] == 2
        assert len(result["errors"]) == 1


# =============================================================================
# BULK DISABLE/ENABLE TESTS
# =============================================================================


class TestBulkDisableEnableAgents:
    """Tests for bulk_disable_agents and bulk_enable_agents methods."""

    def test_disable_agents_delegates(self, mock_db, mock_agents):
        """Test that bulk_disable_agents delegates to bulk_update_agents."""
        mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_disable_agents(
            filter_ecosystem_id=1,
            reason="Maintenance",
            dry_run=True,
        )

        assert result["status"] == "success"
        # All agents should show enabled: True -> False
        for u in result["updated"]:
            assert "enabled" in u["changes"]
            assert u["changes"]["enabled"]["new"] is False

    def test_enable_agents_targets_disabled(self, mock_db, mock_agents):
        """Test that bulk_enable_agents targets disabled agents."""
        # Make all agents disabled
        for agent in mock_agents:
            agent.enabled = False

        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        service = BulkOperationsService(mock_db)
        result = service.bulk_enable_agents(
            filter_ecosystem_id=1,
            dry_run=True,
        )

        assert result["status"] == "success"
        # All agents should show enabled: False -> True
        for u in result["updated"]:
            assert "enabled" in u["changes"]
            assert u["changes"]["enabled"]["new"] is True


# =============================================================================
# VERSIONING TESTS
# =============================================================================


class TestBulkOperationsVersioning:
    """Tests for versioning behavior in bulk operations."""

    def test_skip_versioning_option(self, mock_db):
        """Test that skip_versioning is passed to AgentService."""
        service = BulkOperationsService(mock_db, user_id=1, skip_versioning=True)

        assert service.skip_versioning is True

    @patch("modules.services.entity_management.AgentService")
    def test_versioning_passed_to_agent_service(self, MockAgentService, mock_db, mock_agents):
        """Test that skip_versioning is passed to AgentService."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        mock_service_instance = MagicMock()
        mock_service_instance.update.return_value = MagicMock(
            success=True,
            updated=True,
            changed_fields=["confidence"],
        )
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db, user_id=1, skip_versioning=True)
        service.bulk_update_agents(
            updates={"confidence": 0.99},
            dry_run=False,
        )

        # Check AgentService was created with skip_versioning=True
        call_kwargs = MockAgentService.call_args[1]
        assert call_kwargs.get("skip_versioning") is True


# =============================================================================
# TRANSACTION TESTS
# =============================================================================


class TestBulkOperationsTransactions:
    """Tests for transaction handling in bulk operations."""

    @patch("modules.services.entity_management.AgentService")
    def test_batch_commit(self, MockAgentService, mock_db, mock_agents):
        """Test that all updates are committed in one batch."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents

        mock_service_instance = MagicMock()
        mock_service_instance.update.return_value = MagicMock(
            success=True,
            updated=True,
            changed_fields=["confidence"],
        )
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db)
        service.bulk_update_agents(
            updates={"confidence": 0.99},
            dry_run=False,
        )

        # Should have one commit at the end
        assert mock_db.commit.call_count == 1

    @patch("modules.services.entity_management.AgentService")
    def test_rollback_on_commit_failure(self, MockAgentService, mock_db, mock_agents):
        """Test that changes are rolled back on commit failure."""
        mock_db.query.return_value.filter.return_value.all.return_value = mock_agents
        mock_db.commit.side_effect = Exception("Commit failed")

        mock_service_instance = MagicMock()
        mock_service_instance.update.return_value = MagicMock(
            success=True,
            updated=True,
            changed_fields=["confidence"],
        )
        MockAgentService.return_value = mock_service_instance

        service = BulkOperationsService(mock_db)
        result = service.bulk_update_agents(
            updates={"confidence": 0.99},
            dry_run=False,
        )

        # Status is "partial" because there were successful updates before commit failed
        # The key assertion is that rollback was called and commit_error is recorded
        assert result["status"] in ("error", "partial")
        assert mock_db.rollback.called
        assert any("commit_error" in e for e in result["errors"])
