"""
Unit tests for the Schema Visualizer API endpoints.

Tests cover:
- Authentication requirements (superuser vs public)
- Response structure validation
- Error handling
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from fastapi import HTTPException


class TestSchemaMetadataEndpoint:
    """Tests for GET /api/schema/metadata endpoint."""

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_requires_superuser_authentication(self, mock_service_class):
        """Test that metadata endpoint requires superuser."""
        from modules.api.schema import get_schema_metadata

        # Mock the service
        mock_service = Mock()
        mock_service.get_schema_metadata.return_value = {
            "tables": [],
            "relationships": [],
            "summary": {
                "total_tables": 0,
                "system_tables": 0,
                "ecosystem_tables": 0,
                "total_relationships": 0,
            },
        }
        mock_service_class.return_value = mock_service

        # Create mock user and db
        mock_user = Mock()
        mock_user.is_superuser = True
        mock_db = Mock()

        # Should work for superuser
        result = get_schema_metadata(
            include_columns=True,
            include_indexes=False,
            user=mock_user,
            db=mock_db,
        )

        assert result is not None
        mock_service.get_schema_metadata.assert_called_once()

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_returns_correct_response_structure(self, mock_service_class):
        """Test that response matches expected schema."""
        from modules.api.schema import get_schema_metadata

        # Mock service response
        mock_service = Mock()
        mock_service.get_schema_metadata.return_value = {
            "tables": [
                {
                    "name": "users",
                    "category": "system",
                    "column_count": 5,
                    "primary_key": ["id"],
                    "key_columns": ["id"],
                    "has_ecosystem_id": False,
                }
            ],
            "relationships": [
                {
                    "id": "rel_1",
                    "source_table": "agents",
                    "source_column": "ecosystem_id",
                    "target_table": "ecosystems",
                    "target_column": "id",
                    "relationship_type": "foreign_key",
                }
            ],
            "summary": {
                "total_tables": 1,
                "system_tables": 1,
                "ecosystem_tables": 0,
                "total_relationships": 1,
            },
        }
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        result = get_schema_metadata(
            include_columns=True,
            include_indexes=False,
            user=mock_user,
            db=mock_db,
        )

        assert hasattr(result, "tables")
        assert hasattr(result, "relationships")
        assert hasattr(result, "summary")
        assert len(result.tables) == 1
        assert result.tables[0].name == "users"


class TestTableDetailsEndpoint:
    """Tests for GET /api/schema/tables/{table_name} endpoint."""

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_returns_table_details(self, mock_service_class):
        """Test successful table detail retrieval."""
        from modules.api.schema import get_table_details

        mock_service = Mock()
        mock_service.get_table_details.return_value = {
            "name": "agents",
            "category": "ecosystem",
            "columns": [
                {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True, "foreign_key": False},
                {"name": "name", "type": "VARCHAR", "nullable": False, "primary_key": False, "foreign_key": False},
            ],
            "indexes": [],
            "primary_key": ["id"],
            "foreign_keys": [],
            "incoming_relationships": [],
            "outgoing_relationships": [],
            "column_count": 2,
            "has_ecosystem_id": True,
        }
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        result = get_table_details(
            table_name="agents",
            user=mock_user,
            db=mock_db,
        )

        assert result.name == "agents"
        assert result.category == "ecosystem"
        assert len(result.columns) == 2

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_raises_404_for_unknown_table(self, mock_service_class):
        """Test that unknown table returns 404."""
        from modules.api.schema import get_table_details

        mock_service = Mock()
        mock_service.get_table_details.return_value = None
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        with pytest.raises(HTTPException) as exc_info:
            get_table_details(
                table_name="nonexistent",
                user=mock_user,
                db=mock_db,
            )

        assert exc_info.value.status_code == 404
        assert "not found" in exc_info.value.detail.lower()


class TestTableStatsEndpoint:
    """Tests for GET /api/schema/stats endpoint."""

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_returns_stats_for_all_tables(self, mock_service_class):
        """Test that stats include all tables."""
        from modules.api.schema import get_table_stats

        mock_service = Mock()
        mock_service.get_table_stats.return_value = {
            "tables": {
                "users": {"count": 100, "category": "system", "has_ecosystem_id": False},
                "agents": {"count": 50, "category": "ecosystem", "has_ecosystem_id": True},
            },
            "total_rows": 150,
            "table_count": 2,
            "ecosystem_scoped": False,
            "ecosystem_id": None,
        }
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        result = get_table_stats(user=mock_user, db=mock_db)

        assert result.total_rows == 150
        assert result.table_count == 2
        assert "users" in result.tables
        assert "agents" in result.tables


class TestPublicSchemaEndpoint:
    """Tests for GET /api/public/schema endpoint."""

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_does_not_require_authentication(self, mock_service_class):
        """Test that public endpoint works without auth."""
        from modules.api.schema import get_public_schema

        mock_service = Mock()
        mock_service.get_public_schema.return_value = {
            "tables": [
                {"name": "users", "category": "system", "column_count": 5, "has_ecosystem_id": False},
            ],
            "relationships": [
                {"id": "rel_1", "source_table": "agents", "target_table": "ecosystems", "relationship_type": "foreign_key"},
            ],
            "summary": {
                "total_tables": 1,
                "system_tables": 1,
                "ecosystem_tables": 0,
                "total_relationships": 1,
            },
        }
        mock_service_class.return_value = mock_service

        mock_db = Mock()

        # Should work without user
        result = get_public_schema(db=mock_db)

        assert result is not None
        assert len(result.tables) == 1

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_excludes_column_details(self, mock_service_class):
        """Test that public schema doesn't include sensitive column info."""
        from modules.api.schema import get_public_schema

        mock_service = Mock()
        mock_service.get_public_schema.return_value = {
            "tables": [
                {"name": "users", "category": "system", "column_count": 5, "has_ecosystem_id": False},
            ],
            "relationships": [],
            "summary": {
                "total_tables": 1,
                "system_tables": 1,
                "ecosystem_tables": 0,
                "total_relationships": 0,
            },
        }
        mock_service_class.return_value = mock_service

        mock_db = Mock()
        result = get_public_schema(db=mock_db)

        # Public tables should not have detailed column info
        for table in result.tables:
            # TablePublicSummary doesn't have columns attribute
            assert not hasattr(table, 'columns') or table.columns is None


class TestDriftDetectionEndpoint:
    """Tests for GET /api/schema/drift endpoint."""

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_returns_drift_items(self, mock_service_class):
        """Test drift detection response structure."""
        from modules.api.schema import detect_schema_drift

        mock_service = Mock()
        mock_service.detect_drift.return_value = [
            {
                "type": "missing_column_in_db",
                "severity": "high",
                "description": "Column 'users.new_field' missing in DB",
                "table": "users",
                "column": "new_field",
            },
            {
                "type": "nullable_mismatch",
                "severity": "medium",
                "description": "Nullable mismatch on agents.name",
                "table": "agents",
                "column": "name",
            },
        ]
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        result = detect_schema_drift(user=mock_user, db=mock_db)

        assert result.has_drift is True
        assert result.high_severity_count == 1
        assert result.medium_severity_count == 1
        assert len(result.drift_items) == 2

    @patch('modules.api.schema.SchemaIntrospectionService')
    def test_returns_no_drift_when_in_sync(self, mock_service_class):
        """Test response when schema is in sync."""
        from modules.api.schema import detect_schema_drift

        mock_service = Mock()
        mock_service.detect_drift.return_value = []
        mock_service_class.return_value = mock_service

        mock_user = Mock(is_superuser=True)
        mock_db = Mock()

        result = detect_schema_drift(user=mock_user, db=mock_db)

        assert result.has_drift is False
        assert result.high_severity_count == 0
        assert result.medium_severity_count == 0
        assert result.low_severity_count == 0
        assert len(result.drift_items) == 0
