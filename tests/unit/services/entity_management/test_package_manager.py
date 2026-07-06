"""
Unit tests for PackageManagerService.
"""

import pytest
import tempfile
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from modules.services.package_manager_service import (
    PackageManagerService,
    InstallMode,
    PackageValidationResult,
    PackageDiffResult,
    InstallResult,
    ValidationIssue,
)


class TestPackageValidation:
    """Tests for package validation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    def test_validate_nonexistent_path(self, mock_db):
        """Test validation fails for nonexistent path."""
        service = PackageManagerService(mock_db)
        result = service.validate_package("/nonexistent/path")

        assert not result.valid
        assert any("does not exist" in e.message for e in result.errors)

    def test_validate_empty_directory(self, mock_db):
        """Test validation fails for directory with no YAML files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            service = PackageManagerService(mock_db)
            result = service.validate_package(tmpdir)

            assert not result.valid
            assert any("No YAML files" in e.message for e in result.errors)

    def test_validate_valid_agent_yaml(self, mock_db):
        """Test validation passes for valid agent YAML."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Test Agent
persona: A helpful assistant
instructions: Be helpful
capabilities:
  - content.read
tools:
  - search
""")

            service = PackageManagerService(mock_db)
            result = service.validate_package(str(agent_yaml))

            assert result.valid
            assert result.package_type == "agent"
            assert result.package_name == "Test Agent"

    def test_validate_agent_missing_name(self, mock_db):
        """Test validation fails for agent without name."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
persona: A helpful assistant
""")

            service = PackageManagerService(mock_db)
            result = service.validate_package(str(agent_yaml))

            assert not result.valid
            assert any("missing required field: name" in e.message for e in result.errors)

    def test_validate_warns_no_model(self, mock_db):
        """Test validation warns when no model/provider specified."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Test Agent
persona: A helpful assistant
""")

            service = PackageManagerService(mock_db)
            result = service.validate_package(str(agent_yaml))

            assert result.valid  # Still valid, just a warning
            assert any("no model/provider" in w.message for w in result.warnings)

    def test_validate_invalid_yaml_syntax(self, mock_db):
        """Test validation fails for invalid YAML syntax."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_yaml = Path(tmpdir) / "bad.yaml"
            bad_yaml.write_text("""
name: Test
  invalid: indent
""")

            service = PackageManagerService(mock_db)
            result = service.validate_package(str(bad_yaml))

            assert not result.valid
            assert any("Invalid YAML syntax" in e.message for e in result.errors)


class TestPackageDiff:
    """Tests for package diffing."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    def test_diff_new_agent(self, mock_db):
        """Test diff shows agent would be created."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: New Agent
slug: new-agent
persona: A new agent
""")

            service = PackageManagerService(mock_db)
            result = service.diff_package(str(agent_yaml))

            assert len(result.agents) == 1
            assert result.agents[0].would_create
            assert not result.agents[0].would_update
            assert result.total_creates == 1

    def test_diff_existing_agent_with_changes(self, mock_db):
        """Test diff shows agent would be updated."""
        mock_agent = MagicMock()
        mock_agent.slug = "existing-agent"
        mock_agent.name = "Existing Agent"
        mock_agent.persona = "Old persona"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_agent

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Existing Agent
slug: existing-agent
persona: New persona
""")

            service = PackageManagerService(mock_db)
            result = service.diff_package(str(agent_yaml))

            assert len(result.agents) == 1
            assert not result.agents[0].would_create
            assert result.agents[0].would_update
            assert "persona" in result.agents[0].changed_fields

    def test_diff_existing_agent_no_changes(self, mock_db):
        """Test diff shows no changes when agent is same."""
        mock_agent = MagicMock()
        mock_agent.slug = "existing-agent"
        mock_agent.name = "Existing Agent"
        mock_agent.persona = "Same persona"
        mock_agent.instructions = None
        mock_agent.model = None
        mock_agent.provider = None
        mock_agent.capabilities = []
        mock_agent.tools = []
        mock_agent.memory_scope = None
        mock_agent.enabled = None
        mock_db.query.return_value.filter.return_value.first.return_value = mock_agent

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Existing Agent
slug: existing-agent
persona: Same persona
""")

            service = PackageManagerService(mock_db)
            result = service.diff_package(str(agent_yaml))

            assert len(result.agents) == 1
            assert not result.agents[0].would_create
            assert not result.agents[0].would_update


class TestPackageInstall:
    """Tests for package installation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    def test_install_dry_run(self, mock_db):
        """Test dry run doesn't make changes."""
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_ecosystem,  # Ecosystem lookup
            None,  # Agent doesn't exist
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Test Agent
ecosystem_name: test
persona: A test agent
""")

            service = PackageManagerService(mock_db)
            result = service.install_package(str(agent_yaml), dry_run=True)

            assert result.success
            assert result.dry_run
            assert result.created == 1

    def test_install_create_only_skips_existing(self, mock_db):
        """Test CREATE_ONLY mode skips existing agents."""
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_ecosystem,  # Ecosystem lookup
            mock_agent,  # Agent exists
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Existing Agent
slug: existing-agent
ecosystem_name: test
persona: Updated persona
""")

            service = PackageManagerService(mock_db)
            result = service.install_package(
                str(agent_yaml),
                mode=InstallMode.CREATE_ONLY,
                dry_run=False,
            )

            assert result.success
            assert result.skipped == 1
            assert result.created == 0

    def test_install_update_only_skips_new(self, mock_db):
        """Test UPDATE_ONLY mode skips new agents."""
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_ecosystem,  # Ecosystem lookup
            None,  # Agent doesn't exist
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: New Agent
slug: new-agent
ecosystem_name: test
persona: A new agent
""")

            service = PackageManagerService(mock_db)
            result = service.install_package(
                str(agent_yaml),
                mode=InstallMode.UPDATE_ONLY,
                dry_run=False,
            )

            assert result.success
            assert result.skipped == 1
            assert result.created == 0

    def test_install_requires_ecosystem(self, mock_db):
        """Test install fails when ecosystem not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with tempfile.TemporaryDirectory() as tmpdir:
            agent_yaml = Path(tmpdir) / "agent.yaml"
            agent_yaml.write_text("""
name: Test Agent
ecosystem_name: nonexistent
persona: A test agent
""")

            service = PackageManagerService(mock_db)
            result = service.install_package(str(agent_yaml))

            assert not result.success
            assert any("not found" in e for e in result.errors)
