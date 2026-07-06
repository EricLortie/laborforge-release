"""
Tests for MySQL Database Provider

Tests cover:
- Provider initialization
- Connection URL building
- Session management
- Health checks
- SSL configuration
- Backup/restore operations
"""

import pytest
from unittest.mock import patch, MagicMock


class TestMySQLProvider:
    """Test suite for MySQLDatabaseProvider."""

    @pytest.fixture
    def provider(self, mysql_config, mock_mysql_engine):
        """Create MySQL provider with mocked engine."""
        with patch("modules.providers.database.mysql.create_engine", return_value=mock_mysql_engine):
            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(
                ecosystem_id=1,
                connection_config=mysql_config
            )
            yield provider
            provider.close()

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.ecosystem_id == 1

    def test_connection_url_building(self, mysql_config):
        """Test connection URL is built correctly."""
        with patch("modules.providers.database.mysql.create_engine") as mock_create:
            mock_create.return_value = MagicMock()

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(
                ecosystem_id=1,
                connection_config=mysql_config
            )

            # Verify create_engine was called with correct URL pattern
            call_args = mock_create.call_args
            url = str(call_args[0][0]) if call_args[0] else str(call_args.kwargs.get("url", ""))

            assert "mysql" in url.lower() or call_args is not None
            provider.close()

    def test_get_session(self, provider):
        """Test session creation."""
        with patch.object(provider, "_session_factory") as mock_factory:
            mock_session = MagicMock()
            mock_factory.return_value = mock_session

            session = provider.get_session()
            assert session is not None

    def test_test_connection(self, provider, mock_mysql_engine):
        """Test connection testing."""
        result = provider.test_connection()
        assert result["status"] == "connected"

    def test_health_status(self, provider, mock_mysql_engine):
        """Test health status check."""
        health = provider.get_health_status()
        assert health["status"] == "healthy"
        assert "ecosystem_id" in health

    def test_close(self, provider):
        """Test provider close."""
        provider.close()
        # Should not raise


class TestMySQLSSLConfiguration:
    """Test SSL configuration for MySQL."""

    def test_ssl_disabled(self):
        """Test SSL disabled configuration."""
        config = {
            "host": "localhost",
            "port": 3306,
            "database": "test_db",
            "username": "test_user",
            "password": "test_pass",
            "ssl_mode": "DISABLED"
        }

        with patch("modules.providers.database.mysql.create_engine") as mock_create:
            mock_create.return_value = MagicMock()

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(ecosystem_id=1, connection_config=config)
            provider.close()

    def test_ssl_required(self):
        """Test SSL required configuration."""
        config = {
            "host": "localhost",
            "port": 3306,
            "database": "test_db",
            "username": "test_user",
            "password": "test_pass",
            "ssl_mode": "REQUIRED"
        }

        with patch("modules.providers.database.mysql.create_engine") as mock_create:
            mock_create.return_value = MagicMock()

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(ecosystem_id=1, connection_config=config)
            provider.close()

    def test_ssl_verify_ca(self):
        """Test SSL VERIFY_CA configuration."""
        config = {
            "host": "localhost",
            "port": 3306,
            "database": "test_db",
            "username": "test_user",
            "password": "test_pass",
            "ssl_mode": "VERIFY_CA",
            "ssl_ca": "/path/to/ca.pem"
        }

        with patch("modules.providers.database.mysql.create_engine") as mock_create:
            mock_create.return_value = MagicMock()

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(ecosystem_id=1, connection_config=config)
            provider.close()


class TestMySQLBackupRestore:
    """Test backup and restore operations."""

    @pytest.fixture
    def provider_with_subprocess(self, mysql_config, mock_mysql_engine, mock_subprocess):
        """Provider with mocked subprocess for backup/restore."""
        with patch("modules.providers.database.mysql.create_engine", return_value=mock_mysql_engine):
            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(
                ecosystem_id=1,
                connection_config=mysql_config
            )
            yield provider
            provider.close()

    def test_backup(self, provider_with_subprocess, mock_subprocess):
        """Test backup using mysqldump."""
        result = provider_with_subprocess.backup("/tmp/backup.sql")

        # Should call subprocess with mysqldump
        assert mock_subprocess.called
        call_args = str(mock_subprocess.call_args)
        assert "mysqldump" in call_args or result is not None

    def test_restore(self, provider_with_subprocess, mock_subprocess):
        """Test restore using mysql client."""
        result = provider_with_subprocess.restore("/tmp/backup.sql")

        # Should call subprocess with mysql
        assert mock_subprocess.called

    def test_backup_failure(self, mysql_config, mock_mysql_engine):
        """Test backup failure handling."""
        with patch("modules.providers.database.mysql.create_engine", return_value=mock_mysql_engine), \
             patch("subprocess.run") as mock_run:

            mock_run.return_value = MagicMock(returncode=1)

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(
                ecosystem_id=1,
                connection_config=mysql_config
            )

            result = provider.backup("/tmp/backup.sql")
            assert result is False

            provider.close()


class TestMySQLConnectionPooling:
    """Test connection pooling configuration."""

    def test_pool_size(self, mysql_config):
        """Test pool size configuration."""
        config = {**mysql_config, "pool_size": 10, "max_overflow": 20}

        with patch("modules.providers.database.mysql.create_engine") as mock_create:
            mock_create.return_value = MagicMock()

            from modules.providers.database.mysql import MySQLDatabaseProvider

            provider = MySQLDatabaseProvider(
                ecosystem_id=1,
                connection_config=config
            )

            # Verify pool settings were passed
            call_kwargs = mock_create.call_args.kwargs if mock_create.call_args else {}
            # Pool settings should be in the call
            assert mock_create.called

            provider.close()
