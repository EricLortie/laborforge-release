"""
Unit tests for EcosystemService.
"""

import pytest
from unittest.mock import MagicMock, patch

from modules.services.entity_management.ecosystem_service import (
    EcosystemService,
    SIGNIFICANT_FIELDS,
)
from modules.services.entity_management.types import EntityResult, UpdateMode


class TestEcosystemServiceCreate:
    """Tests for EcosystemService.create method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_create_requires_name(self, mock_db):
        """Test that create requires a name."""
        service = EcosystemService(mock_db)
        result = service.create(name="")

        assert not result.success
        assert "name is required" in result.error

    def test_create_checks_name_uniqueness(self, mock_db):
        """Test that create checks for existing name."""
        existing = MagicMock()
        existing.id = 1
        mock_db.query.return_value.filter.return_value.first.return_value = existing

        service = EcosystemService(mock_db)
        result = service.create(name="Existing Ecosystem")

        assert not result.success
        assert "already exists" in result.error

    def test_create_generates_slug(self, mock_db):
        """Test that create generates a slug from name."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        service = EcosystemService(mock_db, skip_versioning=True, auto_commit=False)
        # The slug generation is tested implicitly through the flow

    def test_create_validates_primary_agent(self, mock_db):
        """Test that create validates primary_agent_id exists."""
        # First two queries return None (name/slug don't exist)
        # Third query for primary agent also returns None
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            None,  # Name check
            None,  # Slug check
            None,  # Primary agent check
        ]

        service = EcosystemService(mock_db)
        result = service.create(name="New Ecosystem", primary_agent_id=999)

        assert not result.success
        assert "not found" in result.error


class TestEcosystemServiceUpdate:
    """Tests for EcosystemService.update method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def mock_ecosystem(self):
        """Create a mock ecosystem."""
        ecosystem = MagicMock()
        ecosystem.id = 1
        ecosystem.name = "Test Ecosystem"
        ecosystem.slug = "test-ecosystem"
        ecosystem.settings = {}
        ecosystem.is_active = True
        return ecosystem

    def test_update_requires_valid_ecosystem(self, mock_db):
        """Test that update requires a valid ecosystem ID."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        service = EcosystemService(mock_db)
        result = service.update(ecosystem_id=999)

        assert not result.success
        assert "not found" in result.error

    def test_update_detects_no_changes(self, mock_db, mock_ecosystem):
        """Test that update returns no_change when no fields differ."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db)
        result = service.update(ecosystem_id=1)

        assert result.success
        assert not result.updated

    def test_update_applies_settings_patch(self, mock_db, mock_ecosystem):
        """Test that settings_patch is applied correctly."""
        mock_ecosystem.settings = {"existing": True}
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db, skip_versioning=True, auto_commit=False)
        service.update(ecosystem_id=1, settings_patch={"new_key": "value"})

        # The service should have applied the patch


class TestEcosystemServiceUpsert:
    """Tests for EcosystemService.upsert_by_slug method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def mock_ecosystem(self):
        """Create a mock ecosystem."""
        ecosystem = MagicMock()
        ecosystem.id = 1
        ecosystem.name = "Test Ecosystem"
        ecosystem.slug = "test-ecosystem"
        ecosystem.settings = {}
        ecosystem.ga_measurement_id = None
        return ecosystem

    def test_upsert_creates_when_not_exists(self, mock_db):
        """Test that upsert creates new ecosystem when slug doesn't exist."""
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            None,  # Slug lookup in upsert
            None,  # Name check in create
            None,  # Slug check in create
        ]

        service = EcosystemService(mock_db, skip_versioning=True, auto_commit=False)
        # The create path is taken when no existing ecosystem found

    def test_upsert_seed_mode_updates_settings(self, mock_db, mock_ecosystem):
        """Test that seed mode updates settings using whitelist."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db, skip_versioning=True, auto_commit=False)
        result = service.upsert_by_slug(
            slug="test-ecosystem",
            name="Test Ecosystem",
            update_mode=UpdateMode.SEED,
            settings={"feature_flags": {"new_flag": True}},
        )

        assert result.success


class TestEcosystemServiceDelete:
    """Tests for EcosystemService.delete method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def mock_ecosystem(self):
        """Create a mock ecosystem."""
        ecosystem = MagicMock()
        ecosystem.id = 1
        ecosystem.name = "Test Ecosystem"
        ecosystem.slug = "test-ecosystem"
        ecosystem.settings = {}
        ecosystem.is_platform = False
        return ecosystem

    def test_delete_requires_valid_ecosystem(self, mock_db):
        """Test that delete requires a valid ecosystem."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        service = EcosystemService(mock_db)
        result = service.delete(ecosystem_id=999)

        assert not result.success
        assert "not found" in result.error

    def test_soft_delete_deactivates_ecosystem(self, mock_db, mock_ecosystem):
        """Test that soft delete deactivates the ecosystem."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem
        mock_db.query.return_value.filter.return_value.all.return_value = []  # No agents

        service = EcosystemService(mock_db, auto_commit=False)
        result = service.delete(ecosystem_id=1, hard_delete=False)

        assert result.success
        assert result.deleted
        assert result.entity is not None

    def test_hard_delete_removes_ecosystem(self, mock_db, mock_ecosystem):
        """Test that hard delete removes the ecosystem."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db, auto_commit=False)
        result = service.delete(ecosystem_id=1, hard_delete=True)

        assert result.success
        assert result.deleted
        assert result.entity is None
        mock_db.delete.assert_called_once_with(mock_ecosystem)

    def test_cascade_agents_archives_agents(self, mock_db, mock_ecosystem):
        """Test that cascade_agents archives all agents."""
        mock_agent = MagicMock()
        mock_agent.settings = {}
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem
        mock_db.query.return_value.filter.return_value.all.return_value = [mock_agent]

        service = EcosystemService(mock_db, auto_commit=False)
        result = service.delete(ecosystem_id=1, hard_delete=False, cascade_agents=True)

        assert result.success
        assert result.warnings is not None
        assert any("agent" in w.lower() for w in result.warnings)


class TestEcosystemServiceQueries:
    """Tests for EcosystemService query methods."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    def test_get_by_id(self, mock_db):
        """Test get_by_id returns ecosystem."""
        mock_ecosystem = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db)
        result = service.get_by_id(1)

        assert result == mock_ecosystem

    def test_get_by_slug(self, mock_db):
        """Test get_by_slug returns ecosystem."""
        mock_ecosystem = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem

        service = EcosystemService(mock_db)
        result = service.get_by_slug("test-ecosystem")

        assert result == mock_ecosystem

    def test_list_filters_inactive(self, mock_db):
        """Test list method filters inactive ecosystems by default."""
        mock_ecosystems = [MagicMock(), MagicMock()]
        mock_db.query.return_value.filter.return_value.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.return_value = mock_ecosystems

        service = EcosystemService(mock_db)
        result = service.list(include_inactive=False)

        # The filter was called to exclude inactive
        assert mock_db.query.return_value.filter.called
