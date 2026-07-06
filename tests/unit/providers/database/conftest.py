"""
Database Provider Test Fixtures

Provides fixtures for testing database providers with minimal dependencies.
"""

import pytest
from unittest.mock import MagicMock, patch
import tempfile
import os


# ============================================================================
# SQLite Fixtures
# ============================================================================

@pytest.fixture
def sqlite_memory_config():
    """Configuration for in-memory SQLite."""
    return {
        "database_path": ":memory:",
        "check_same_thread": False,
        "timeout": 5
    }


@pytest.fixture
def sqlite_file_config():
    """Configuration for file-based SQLite."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        yield {
            "database_path": db_path,
            "check_same_thread": False,
            "timeout": 5
        }


@pytest.fixture
def sqlite_provider_memory(sqlite_memory_config):
    """Create in-memory SQLite provider (no mocking needed)."""
    from modules.providers.database.sqlite import SQLiteDatabaseProvider

    provider = SQLiteDatabaseProvider(
        ecosystem_id=999,
        connection_config=sqlite_memory_config
    )
    yield provider
    provider.close()


# ============================================================================
# MySQL Fixtures
# ============================================================================

@pytest.fixture
def mysql_config():
    """Configuration for MySQL provider."""
    return {
        "host": "localhost",
        "port": 3306,
        "database": "test_db",
        "username": "test_user",
        "password": "test_pass",
        "ssl_mode": "DISABLED"
    }


@pytest.fixture
def mock_mysql_engine():
    """Mock SQLAlchemy engine for MySQL."""
    with patch("modules.providers.database.mysql.create_engine") as mock_create:
        mock_engine = MagicMock()
        mock_engine.connect.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_engine.connect.return_value.__exit__ = MagicMock(return_value=False)

        # Mock execute for queries
        mock_result = MagicMock()
        mock_result.scalar.return_value = "8.0.32"
        mock_result.fetchone.return_value = ("8.0.32",)
        mock_engine.execute = MagicMock(return_value=mock_result)

        mock_create.return_value = mock_engine
        yield mock_engine


@pytest.fixture
def mock_mysql_session():
    """Mock SQLAlchemy session for MySQL."""
    session = MagicMock()
    session.execute = MagicMock()
    session.commit = MagicMock()
    session.rollback = MagicMock()
    session.close = MagicMock()
    return session


# ============================================================================
# MongoDB Fixtures
# ============================================================================

@pytest.fixture
def mongodb_config():
    """Configuration for MongoDB provider."""
    return {
        "connection_string": "mongodb://localhost:27017/test_db",
        "tls": False,
        "max_pool_size": 10
    }


@pytest.fixture
def mock_mongo_client():
    """Mock MongoDB client."""
    with patch("modules.providers.database.mongodb.MongoClient") as mock_client_class:
        mock_client = MagicMock()

        # Mock database
        mock_db = MagicMock()
        mock_client.__getitem__ = MagicMock(return_value=mock_db)
        mock_client.get_database = MagicMock(return_value=mock_db)

        # Mock server info
        mock_client.server_info = MagicMock(return_value={"version": "7.0.0"})

        # Mock admin commands
        mock_admin = MagicMock()
        mock_admin.command = MagicMock(return_value={"ok": 1})
        mock_client.admin = mock_admin

        # Mock collection
        mock_collection = MagicMock()
        mock_collection.find = MagicMock(return_value=[])
        mock_collection.find_one = MagicMock(return_value=None)
        mock_collection.insert_one = MagicMock(return_value=MagicMock(inserted_id="test_id"))
        mock_collection.insert_many = MagicMock(return_value=MagicMock(inserted_ids=["id1", "id2"]))
        mock_collection.update_one = MagicMock()
        mock_collection.delete_one = MagicMock()
        mock_db.__getitem__ = MagicMock(return_value=mock_collection)

        mock_client_class.return_value = mock_client
        yield mock_client


@pytest.fixture
def mock_mongomock():
    """Mock MongoDB using mongomock for in-memory testing."""
    try:
        import mongomock
        client = mongomock.MongoClient()
        yield client
    except ImportError:
        pytest.skip("mongomock not installed")


# ============================================================================
# Shared Fixtures
# ============================================================================

@pytest.fixture
def sample_table_data():
    """Sample data for table operations."""
    return [
        {"id": 1, "name": "Test 1", "value": 100},
        {"id": 2, "name": "Test 2", "value": 200},
        {"id": 3, "name": "Test 3", "value": 300},
    ]


@pytest.fixture
def mock_subprocess():
    """Mock subprocess for backup/restore operations."""
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        yield mock_run
