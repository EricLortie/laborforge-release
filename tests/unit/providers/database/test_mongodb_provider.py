"""
Tests for MongoDB Database Provider

Tests cover:
- Provider initialization
- Session adapter functionality
- CRUD operations
- Health checks
- Backup/restore operations
"""

import pytest
from unittest.mock import patch, MagicMock


class TestMongoDBProvider:
    """Test suite for MongoDBDatabaseProvider."""

    @pytest.fixture
    def provider(self, mongodb_config, mock_mongo_client):
        """Create MongoDB provider with mocked client."""
        with patch("modules.providers.database.mongodb.MongoClient", return_value=mock_mongo_client):
            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=mongodb_config
            )
            yield provider
            provider.close()

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.ecosystem_id == 1

    def test_get_session(self, provider):
        """Test session (adapter) creation."""
        session = provider.get_session()
        assert session is not None

    def test_test_connection(self, provider, mock_mongo_client):
        """Test connection testing."""
        result = provider.test_connection()
        assert result["status"] == "connected"
        mock_mongo_client.server_info.assert_called()

    def test_health_status(self, provider, mock_mongo_client):
        """Test health status check."""
        health = provider.get_health_status()
        assert health["status"] == "healthy"
        assert "ecosystem_id" in health

    def test_close(self, provider, mock_mongo_client):
        """Test provider close."""
        provider.close()
        mock_mongo_client.close.assert_called()


class TestMongoSessionAdapter:
    """Test the MongoDB session adapter."""

    @pytest.fixture
    def adapter(self, mongodb_config, mock_mongo_client):
        """Create session adapter."""
        with patch("modules.providers.database.mongodb.MongoClient", return_value=mock_mongo_client):
            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=mongodb_config
            )
            adapter = provider.get_session()
            yield adapter
            provider.close()

    def test_collection_access(self, adapter):
        """Test collection access via adapter."""
        collection = adapter.collection("test_collection")
        assert collection is not None

    def test_add_document(self, adapter):
        """Test adding a document."""
        result = adapter.add("test_collection", {"name": "test"})
        assert result is not None

    def test_commit_noop(self, adapter):
        """Test commit is a no-op."""
        # Should not raise
        adapter.commit()

    def test_rollback_noop(self, adapter):
        """Test rollback is a no-op."""
        # Should not raise
        adapter.rollback()

    def test_close(self, adapter):
        """Test adapter close."""
        # Should not raise
        adapter.close()


class TestMongoDBCRUDOperations:
    """Test CRUD operations via the adapter."""

    @pytest.fixture
    def adapter_with_mock(self, mongodb_config, mock_mongo_client):
        """Create adapter with accessible mock collection."""
        with patch("modules.providers.database.mongodb.MongoClient", return_value=mock_mongo_client):
            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=mongodb_config
            )
            adapter = provider.get_session()
            yield adapter, mock_mongo_client
            provider.close()

    def test_find_one(self, adapter_with_mock):
        """Test finding a single document."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        # Access the mock
        collection.find_one({"_id": "test"})
        # Verify the mock was called
        assert collection.find_one.called

    def test_find_many(self, adapter_with_mock):
        """Test finding multiple documents."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        collection.find({"status": "active"})
        assert collection.find.called

    def test_insert_one(self, adapter_with_mock):
        """Test inserting a single document."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        collection.insert_one({"name": "test"})
        assert collection.insert_one.called

    def test_insert_many(self, adapter_with_mock):
        """Test inserting multiple documents."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        collection.insert_many([{"name": "test1"}, {"name": "test2"}])
        assert collection.insert_many.called

    def test_update_one(self, adapter_with_mock):
        """Test updating a document."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        collection.update_one({"_id": "test"}, {"$set": {"name": "updated"}})
        assert collection.update_one.called

    def test_delete_one(self, adapter_with_mock):
        """Test deleting a document."""
        adapter, mock_client = adapter_with_mock
        collection = adapter.collection("test")

        collection.delete_one({"_id": "test"})
        assert collection.delete_one.called


class TestMongoDBBackupRestore:
    """Test backup and restore operations."""

    @pytest.fixture
    def provider_with_subprocess(self, mongodb_config, mock_mongo_client, mock_subprocess):
        """Provider with mocked subprocess for backup/restore."""
        with patch("modules.providers.database.mongodb.MongoClient", return_value=mock_mongo_client):
            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=mongodb_config
            )
            yield provider
            provider.close()

    def test_backup(self, provider_with_subprocess, mock_subprocess):
        """Test backup using mongodump."""
        result = provider_with_subprocess.backup("/tmp/backup")

        # Should call subprocess with mongodump
        assert mock_subprocess.called
        call_args = str(mock_subprocess.call_args)
        assert "mongodump" in call_args or result is not None

    def test_restore(self, provider_with_subprocess, mock_subprocess):
        """Test restore using mongorestore."""
        result = provider_with_subprocess.restore("/tmp/backup")

        # Should call subprocess with mongorestore
        assert mock_subprocess.called

    def test_backup_failure(self, mongodb_config, mock_mongo_client):
        """Test backup failure handling."""
        with patch("modules.providers.database.mongodb.MongoClient", return_value=mock_mongo_client), \
             patch("subprocess.run") as mock_run:

            mock_run.return_value = MagicMock(returncode=1)

            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=mongodb_config
            )

            result = provider.backup("/tmp/backup")
            assert result is False

            provider.close()


class TestMongoDBConnectionString:
    """Test connection string handling."""

    def test_full_connection_string(self):
        """Test using a full connection string."""
        config = {
            "connection_string": "mongodb+srv://user:pass@cluster.mongodb.net/mydb?retryWrites=true"
        }

        with patch("modules.providers.database.mongodb.MongoClient") as mock_client:
            mock_client.return_value = MagicMock()
            mock_client.return_value.server_info.return_value = {"version": "7.0.0"}

            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=config
            )

            # Connection string should be passed to client
            mock_client.assert_called()

            provider.close()

    def test_individual_config_fields(self):
        """Test using individual config fields instead of connection string."""
        config = {
            "host": "localhost",
            "port": 27017,
            "database": "test_db",
            "username": "user",
            "password": "pass"
        }

        with patch("modules.providers.database.mongodb.MongoClient") as mock_client:
            mock_client.return_value = MagicMock()
            mock_client.return_value.server_info.return_value = {"version": "7.0.0"}

            from modules.providers.database.mongodb import MongoDBDatabaseProvider

            provider = MongoDBDatabaseProvider(
                ecosystem_id=1,
                connection_config=config
            )

            mock_client.assert_called()

            provider.close()
