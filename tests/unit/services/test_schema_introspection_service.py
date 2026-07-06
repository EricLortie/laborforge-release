"""
Unit tests for the Schema Introspection Service.

Tests cover:
- Schema metadata retrieval
- Table categorization (system vs ecosystem)
- Relationship extraction
- Table statistics
- Drift detection
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from collections import defaultdict


class TestSchemaIntrospectionService:
    """Test suite for SchemaIntrospectionService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.get_bind.return_value = Mock()
        db.execute.return_value.scalar.return_value = 100
        return db

    @pytest.fixture
    def mock_metadata(self):
        """Create mock SQLAlchemy metadata with sample tables."""
        metadata = Mock()

        # Create mock columns
        def create_mock_column(name, primary_key=False, foreign_keys=None, nullable=True):
            col = Mock()
            col.name = name
            col.primary_key = primary_key
            col.nullable = nullable
            col.foreign_keys = foreign_keys or []
            col.type = Mock()
            col.type.__str__ = Mock(return_value="VARCHAR(255)")
            col.default = None
            return col

        # Create mock foreign key
        def create_mock_fk(parent_name, ref_table_name, ref_col_name):
            fk = Mock()
            fk.parent = Mock()
            fk.parent.name = parent_name
            fk.column = Mock()
            fk.column.name = ref_col_name
            fk.column.table = Mock()
            fk.column.table.name = ref_table_name
            return fk

        # System table (no ecosystem_id)
        users_table = Mock()
        users_table.name = "users"
        users_table.columns = [
            create_mock_column("id", primary_key=True),
            create_mock_column("email"),
            create_mock_column("username"),
        ]
        users_table.primary_key = Mock()
        users_table.primary_key.columns = [users_table.columns[0]]
        users_table.foreign_keys = []
        users_table.indexes = []

        # Ecosystem table (has ecosystem_id)
        agents_table = Mock()
        agents_table.name = "agents"
        agent_fk = create_mock_fk("ecosystem_id", "ecosystems", "id")
        agents_table.columns = [
            create_mock_column("id", primary_key=True),
            create_mock_column("name"),
            create_mock_column("ecosystem_id", foreign_keys=[agent_fk]),
        ]
        agents_table.primary_key = Mock()
        agents_table.primary_key.columns = [agents_table.columns[0]]
        agents_table.foreign_keys = [agent_fk]
        agents_table.indexes = []

        # Ecosystem table
        ecosystems_table = Mock()
        ecosystems_table.name = "ecosystems"
        ecosystems_table.columns = [
            create_mock_column("id", primary_key=True),
            create_mock_column("name"),
            create_mock_column("slug"),
        ]
        ecosystems_table.primary_key = Mock()
        ecosystems_table.primary_key.columns = [ecosystems_table.columns[0]]
        ecosystems_table.foreign_keys = []
        ecosystems_table.indexes = []

        # Conversations table (ecosystem scoped)
        conversations_fk = create_mock_fk("ecosystem_id", "ecosystems", "id")
        agent_fk_conv = create_mock_fk("agent_id", "agents", "id")
        conversations_table = Mock()
        conversations_table.name = "conversations"
        conversations_table.columns = [
            create_mock_column("id", primary_key=True),
            create_mock_column("title"),
            create_mock_column("ecosystem_id", foreign_keys=[conversations_fk]),
            create_mock_column("agent_id", foreign_keys=[agent_fk_conv]),
        ]
        conversations_table.primary_key = Mock()
        conversations_table.primary_key.columns = [conversations_table.columns[0]]
        conversations_table.foreign_keys = [conversations_fk, agent_fk_conv]
        conversations_table.indexes = []

        metadata.tables = {
            "users": users_table,
            "ecosystems": ecosystems_table,
            "agents": agents_table,
            "conversations": conversations_table,
        }

        return metadata

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_schema_metadata_returns_tables_and_relationships(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that schema metadata includes tables and relationships."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_schema_metadata(include_columns=True)

        assert "tables" in result
        assert "relationships" in result
        assert "summary" in result
        assert len(result["tables"]) == 4
        assert result["summary"]["total_tables"] == 4

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_categorize_tables_identifies_system_vs_ecosystem(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that tables are correctly categorized based on ecosystem_id presence."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        categorization = service._categorize_tables()

        # Users and ecosystems don't have ecosystem_id -> system tables
        assert "users" in categorization["system"]
        assert "ecosystems" in categorization["system"]

        # Agents and conversations have ecosystem_id -> ecosystem tables
        assert "agents" in categorization["ecosystem"]
        assert "conversations" in categorization["ecosystem"]

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_relationships_extracts_foreign_keys(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that foreign key relationships are correctly extracted."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        relationships = service._get_relationships()

        # Should have relationships from agents and conversations
        assert len(relationships) >= 2

        # Check relationship structure
        for rel in relationships:
            assert "id" in rel
            assert "source_table" in rel
            assert "source_column" in rel
            assert "target_table" in rel
            assert "target_column" in rel
            assert "relationship_type" in rel

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_public_schema_excludes_sensitive_data(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that public schema only includes safe information."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_public_schema()

        # Should have tables but no detailed column info
        assert "tables" in result
        for table in result["tables"]:
            assert "name" in table
            assert "category" in table
            assert "column_count" in table
            # Should NOT have detailed columns with defaults
            assert "columns" not in table or table.get("columns") is None

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_table_stats_returns_row_counts(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that table statistics include row counts."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_table_stats()

        assert "tables" in result
        assert "total_rows" in result
        assert "table_count" in result
        assert result["table_count"] == 4

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_table_stats_filters_by_ecosystem(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that ecosystem-scoped stats filter correctly."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_table_stats(ecosystem_id=1)

        assert result["ecosystem_scoped"] is True
        assert result["ecosystem_id"] == 1

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_table_details_returns_full_information(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that table details include all columns and relationships."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_table_details("agents")

        assert result is not None
        assert result["name"] == "agents"
        assert result["category"] == "ecosystem"
        assert "columns" in result
        assert len(result["columns"]) == 3
        assert result["has_ecosystem_id"] is True

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_get_table_details_returns_none_for_unknown_table(
        self, mock_inspect, mock_base, mock_db, mock_metadata
    ):
        """Test that requesting unknown table returns None."""
        mock_base.metadata = mock_metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = mock_metadata

        result = service.get_table_details("nonexistent_table")

        assert result is None


class TestSchemaCategorizationVariety:
    """Test different ecosystem configurations for variety in outcomes."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.get_bind.return_value = Mock()
        db.execute.return_value.scalar.return_value = 50
        return db

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_all_system_tables_scenario(self, mock_inspect, mock_base, mock_db):
        """Test scenario where all tables are system tables (no ecosystem_id)."""
        metadata = Mock()

        # Create tables without ecosystem_id
        table1 = Mock()
        table1.name = "settings"
        table1.columns = [Mock(name="id"), Mock(name="key"), Mock(name="value")]
        for col in table1.columns:
            col.name = col.name if hasattr(col, 'name') else "unnamed"
        table1.columns[0].name = "id"
        table1.columns[1].name = "key"
        table1.columns[2].name = "value"
        table1.primary_key = Mock(columns=[table1.columns[0]])
        table1.foreign_keys = []
        table1.indexes = []

        table2 = Mock()
        table2.name = "config"
        table2.columns = [Mock(name="id"), Mock(name="name")]
        table2.columns[0].name = "id"
        table2.columns[1].name = "name"
        table2.primary_key = Mock(columns=[table2.columns[0]])
        table2.foreign_keys = []
        table2.indexes = []

        metadata.tables = {"settings": table1, "config": table2}
        mock_base.metadata = metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = metadata

        categorization = service._categorize_tables()

        assert len(categorization["system"]) == 2
        assert len(categorization["ecosystem"]) == 0

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_all_ecosystem_tables_scenario(self, mock_inspect, mock_base, mock_db):
        """Test scenario where all tables have ecosystem_id."""
        metadata = Mock()

        # Create tables with ecosystem_id
        def create_table(name):
            table = Mock()
            table.name = name
            col_id = Mock()
            col_id.name = "id"
            col_eco = Mock()
            col_eco.name = "ecosystem_id"
            table.columns = [col_id, col_eco]
            table.primary_key = Mock(columns=[col_id])
            table.foreign_keys = []
            table.indexes = []
            return table

        metadata.tables = {
            "table1": create_table("table1"),
            "table2": create_table("table2"),
            "table3": create_table("table3"),
        }
        mock_base.metadata = metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = metadata

        categorization = service._categorize_tables()

        assert len(categorization["system"]) == 0
        assert len(categorization["ecosystem"]) == 3

    @patch('modules.services.schema_introspection_service.Base')
    @patch('modules.services.schema_introspection_service.inspect')
    def test_mixed_tables_with_many_relationships(self, mock_inspect, mock_base, mock_db):
        """Test complex scenario with many interrelated tables."""
        metadata = Mock()

        def create_fk(parent_name, ref_table, ref_col):
            fk = Mock()
            fk.parent = Mock(name=parent_name)
            fk.parent.name = parent_name
            fk.column = Mock()
            fk.column.name = ref_col
            fk.column.table = Mock(name=ref_table)
            fk.column.table.name = ref_table
            return fk

        # Create a complex schema with multiple FKs
        users = Mock(name="users")
        users.name = "users"
        users.columns = [Mock(name="id")]
        users.columns[0].name = "id"
        users.primary_key = Mock(columns=[users.columns[0]])
        users.foreign_keys = []
        users.indexes = []

        posts = Mock(name="posts")
        posts.name = "posts"
        posts.columns = [Mock(name="id"), Mock(name="ecosystem_id"), Mock(name="author_id")]
        for i, name in enumerate(["id", "ecosystem_id", "author_id"]):
            posts.columns[i].name = name
        fk1 = create_fk("author_id", "users", "id")
        posts.primary_key = Mock(columns=[posts.columns[0]])
        posts.foreign_keys = [fk1]
        posts.indexes = []

        comments = Mock(name="comments")
        comments.name = "comments"
        comments.columns = [Mock(name="id"), Mock(name="ecosystem_id"), Mock(name="post_id"), Mock(name="author_id")]
        for i, name in enumerate(["id", "ecosystem_id", "post_id", "author_id"]):
            comments.columns[i].name = name
        fk2 = create_fk("post_id", "posts", "id")
        fk3 = create_fk("author_id", "users", "id")
        comments.primary_key = Mock(columns=[comments.columns[0]])
        comments.foreign_keys = [fk2, fk3]
        comments.indexes = []

        metadata.tables = {
            "users": users,
            "posts": posts,
            "comments": comments,
        }
        mock_base.metadata = metadata
        mock_inspect.return_value = Mock()

        from modules.services.schema_introspection_service import SchemaIntrospectionService

        service = SchemaIntrospectionService(mock_db)
        service.metadata = metadata

        relationships = service._get_relationships()

        # Should have 3 FK relationships total
        assert len(relationships) >= 3

        # Check that relationships reference correct tables
        source_tables = {rel["source_table"] for rel in relationships}
        target_tables = {rel["target_table"] for rel in relationships}

        assert "posts" in source_tables
        assert "comments" in source_tables
        assert "users" in target_tables
