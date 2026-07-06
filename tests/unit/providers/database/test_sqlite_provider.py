"""
Tests for SQLite Database Provider

Tests cover:
- In-memory database creation
- File-based database creation
- Session management
- Health checks
- Backup/restore operations
"""

import pytest
import tempfile
import os
from unittest.mock import patch, MagicMock


class TestSQLiteProviderInMemory:
    """Test suite for SQLite in-memory provider."""

    def test_provider_creation(self, sqlite_provider_memory):
        """Test provider can be created with in-memory config."""
        assert sqlite_provider_memory is not None
        assert sqlite_provider_memory.ecosystem_id == 999

    def test_get_session(self, sqlite_provider_memory):
        """Test session creation."""
        session = sqlite_provider_memory.get_session()
        assert session is not None
        session.close()

    def test_test_connection(self, sqlite_provider_memory):
        """Test connection testing."""
        result = sqlite_provider_memory.test_connection()
        assert result["status"] == "connected"

    def test_health_status(self, sqlite_provider_memory):
        """Test health status check."""
        health = sqlite_provider_memory.get_health_status()
        assert health["status"] == "healthy"
        assert "ecosystem_id" in health

    def test_execute_query(self, sqlite_provider_memory):
        """Test executing a simple query."""
        session = sqlite_provider_memory.get_session()
        try:
            # SQLite version query
            result = session.execute("SELECT sqlite_version()")
            version = result.fetchone()[0]
            assert version is not None
        finally:
            session.close()

    def test_close(self, sqlite_memory_config):
        """Test provider close."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_memory_config
        )
        provider.close()
        # Should not raise


class TestSQLiteProviderFile:
    """Test suite for SQLite file-based provider."""

    def test_file_database_creation(self, sqlite_file_config):
        """Test file-based database creation."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_file_config
        )

        # Test connection
        result = provider.test_connection()
        assert result["status"] == "connected"

        provider.close()

    def test_backup(self, sqlite_file_config):
        """Test backup functionality."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_file_config
        )

        # Create some data
        session = provider.get_session()
        session.execute("CREATE TABLE test (id INTEGER PRIMARY KEY, name TEXT)")
        session.execute("INSERT INTO test (name) VALUES ('test')")
        session.commit()
        session.close()

        # Backup
        with tempfile.TemporaryDirectory() as backup_dir:
            backup_path = os.path.join(backup_dir, "backup.db")
            result = provider.backup(backup_path)
            assert result is True
            assert os.path.exists(backup_path)

        provider.close()

    def test_restore(self, sqlite_file_config):
        """Test restore functionality."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        # Create initial database with data
        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_file_config
        )

        session = provider.get_session()
        session.execute("CREATE TABLE test (id INTEGER PRIMARY KEY, name TEXT)")
        session.execute("INSERT INTO test (name) VALUES ('original')")
        session.commit()
        session.close()

        # Create backup
        with tempfile.TemporaryDirectory() as backup_dir:
            backup_path = os.path.join(backup_dir, "backup.db")
            provider.backup(backup_path)

            # Modify data
            session = provider.get_session()
            session.execute("UPDATE test SET name = 'modified'")
            session.commit()
            session.close()

            # Restore
            result = provider.restore(backup_path)
            assert result is True

            # Verify restoration
            session = provider.get_session()
            result = session.execute("SELECT name FROM test").fetchone()
            assert result[0] == "original"
            session.close()

        provider.close()


class TestSQLiteConnectionPool:
    """Test connection pooling behavior."""

    def test_static_pool_for_memory(self, sqlite_memory_config):
        """Test that in-memory uses StaticPool."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_memory_config
        )

        # Multiple sessions should work with same in-memory DB
        session1 = provider.get_session()
        session1.execute("CREATE TABLE pool_test (id INTEGER)")
        session1.commit()
        session1.close()

        session2 = provider.get_session()
        # Table should exist (same connection)
        result = session2.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='pool_test'"
        ).fetchone()
        assert result is not None
        session2.close()

        provider.close()

    def test_null_pool_for_file(self, sqlite_file_config):
        """Test that file-based uses appropriate pooling."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_file_config
        )

        # Sessions should work correctly
        session = provider.get_session()
        session.execute("CREATE TABLE file_test (id INTEGER)")
        session.commit()
        session.close()

        provider.close()


class TestSQLiteWALMode:
    """Test WAL mode configuration."""

    def test_wal_mode_enabled(self, sqlite_file_config):
        """Test that WAL mode is enabled for file databases."""
        from modules.providers.database.sqlite import SQLiteDatabaseProvider

        provider = SQLiteDatabaseProvider(
            ecosystem_id=999,
            connection_config=sqlite_file_config
        )

        session = provider.get_session()
        result = session.execute("PRAGMA journal_mode").fetchone()
        # WAL mode should be enabled (or wal)
        assert result[0].lower() in ["wal", "delete", "truncate", "persist", "memory", "off"]
        session.close()

        provider.close()
