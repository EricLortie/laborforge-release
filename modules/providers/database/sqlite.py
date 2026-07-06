"""
SQLite Database Provider

Implementation of BaseDatabaseProvider for SQLite databases.
Ideal for development, testing, and lightweight single-user scenarios.
"""

from .base import BaseDatabaseProvider
from sqlalchemy import create_engine, text, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool
from typing import Dict, Any, List
import logging
import shutil
import os
from datetime import datetime

logger = logging.getLogger(__name__)


class SQLiteDatabaseProvider(BaseDatabaseProvider):
    """
    SQLite database provider implementation.

    Features:
    - Serverless, zero-configuration database
    - In-memory database support for testing
    - File copy for backups
    - Full SQLAlchemy compatibility

    Connection Config:
        {
            "database_path": "/path/to/db.sqlite",  # Or ":memory:" for in-memory
            "check_same_thread": False,  # Allow multi-threaded access
            "timeout": 5,  # Lock timeout in seconds
            "echo": False  # Log SQL statements
        }
    """

    def _initialize_connection(self):
        """Initialize SQLite connection."""
        database_path = self.connection_config.get("database_path", ":memory:")
        check_same_thread = self.connection_config.get("check_same_thread", False)
        timeout = self.connection_config.get("timeout", 5)

        # Build connection URL
        if database_path == ":memory:":
            # In-memory database - use StaticPool for shared connection
            connection_string = "sqlite:///:memory:"
            pool_class = StaticPool
            connect_args = {"check_same_thread": check_same_thread}
        else:
            # File-based database - ensure directory exists
            db_dir = os.path.dirname(database_path)
            if db_dir and not os.path.exists(db_dir):
                os.makedirs(db_dir, exist_ok=True)

            connection_string = f"sqlite:///{database_path}"
            # Use NullPool for SQLite file databases to avoid connection issues
            pool_class = NullPool
            connect_args = {
                "check_same_thread": check_same_thread,
                "timeout": timeout,
            }

        try:
            self.engine = create_engine(
                connection_string,
                poolclass=pool_class,
                connect_args=connect_args,
                echo=self.connection_config.get("echo", False),
            )

            # Enable foreign keys (disabled by default in SQLite)
            @event.listens_for(self.engine, "connect")
            def set_sqlite_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                # Enable WAL mode for better concurrency (file-based only)
                if database_path != ":memory:":
                    cursor.execute("PRAGMA journal_mode=WAL")
                cursor.close()

            # Test connection
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))

            # Create session factory
            self.session_factory = sessionmaker(
                bind=self.engine,
                expire_on_commit=False,
                autoflush=True,
                autocommit=False,
            )

            logger.info(
                f"SQLite provider initialized for ecosystem {self.ecosystem_id}: "
                f"{database_path}"
            )

        except Exception as e:
            logger.error(
                f"Failed to initialize SQLite provider for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            raise ConnectionError(f"Could not connect to SQLite database: {e}")

    def create_schema(self, models: List[Any]) -> bool:
        """
        Create database schema from SQLAlchemy models.

        Args:
            models: List of SQLAlchemy model classes

        Returns:
            True if schema creation succeeded
        """
        try:
            from sqlalchemy.orm import DeclarativeBase

            # Find the declarative base from the models
            base = None
            for model in models:
                if hasattr(model, "__table__") and hasattr(model, "metadata"):
                    base = model
                    break

            if not base:
                logger.warning(f"No valid models found for ecosystem {self.ecosystem_id}")
                return True

            # Get tables to create
            tables_to_create = [
                model.__table__ for model in models if hasattr(model, "__table__")
            ]

            if not tables_to_create:
                logger.warning(f"No tables to create for ecosystem {self.ecosystem_id}")
                return True

            # Create tables
            base.metadata.create_all(self.engine, tables=tables_to_create)

            logger.info(
                f"Created {len(tables_to_create)} tables for ecosystem {self.ecosystem_id}: "
                f"{[t.name for t in tables_to_create]}"
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to create schema for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def run_migrations(self, migration_path: str) -> bool:
        """
        Run Alembic migrations for this ecosystem.

        Note: SQLite has limited ALTER TABLE support. Complex migrations
        may require table recreation strategies.

        Args:
            migration_path: Path to Alembic migrations directory

        Returns:
            True if migrations succeeded
        """
        try:
            import subprocess

            # Build alembic command
            cmd = [
                "alembic",
                "-c",
                os.path.join(migration_path, "alembic.ini"),
                "-x",
                f"ecosystem_id={self.ecosystem_id}",
                "upgrade",
                "head",
            ]

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=300  # 5 minute timeout
            )

            if result.returncode == 0:
                logger.info(f"Migrations completed for ecosystem {self.ecosystem_id}")
                return True
            else:
                logger.error(
                    f"Migration failed for ecosystem {self.ecosystem_id}: {result.stderr}"
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Migration timeout for ecosystem {self.ecosystem_id}")
            return False
        except Exception as e:
            logger.error(
                f"Failed to run migrations for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def backup(self, backup_path: str) -> bool:
        """
        Create SQLite backup by copying the database file.

        For in-memory databases, uses SQLite backup API.

        Args:
            backup_path: Path where backup file should be saved

        Returns:
            True if backup succeeded
        """
        try:
            database_path = self.connection_config.get("database_path", ":memory:")

            if database_path == ":memory:":
                # For in-memory, use SQLite backup API
                import sqlite3

                # Get raw connection from engine
                with self.engine.connect() as conn:
                    raw_conn = conn.connection.dbapi_connection

                    # Create backup database
                    backup_conn = sqlite3.connect(backup_path)
                    raw_conn.backup(backup_conn)
                    backup_conn.close()

                logger.info(
                    f"In-memory backup created for ecosystem {self.ecosystem_id}: {backup_path}"
                )
            else:
                # For file-based, ensure WAL is checkpointed first
                with self.engine.connect() as conn:
                    conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))

                # Simple file copy
                shutil.copy2(database_path, backup_path)

                logger.info(
                    f"Backup created for ecosystem {self.ecosystem_id}: {backup_path}"
                )

            return True

        except Exception as e:
            logger.error(
                f"Failed to create backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def restore(self, backup_path: str) -> bool:
        """
        Restore SQLite backup by replacing the database file.

        Args:
            backup_path: Path to backup file

        Returns:
            True if restore succeeded

        Warning:
            This will overwrite all existing data in the database.
        """
        try:
            database_path = self.connection_config.get("database_path", ":memory:")

            if not os.path.exists(backup_path):
                logger.error(f"Backup file not found: {backup_path}")
                return False

            if database_path == ":memory:":
                # For in-memory, load backup into memory
                import sqlite3

                # Read backup file
                backup_conn = sqlite3.connect(backup_path)

                with self.engine.connect() as conn:
                    raw_conn = conn.connection.dbapi_connection
                    backup_conn.backup(raw_conn)

                backup_conn.close()

                logger.info(
                    f"In-memory restore completed for ecosystem {self.ecosystem_id}"
                )
            else:
                # Close engine to release file handles
                self.engine.dispose()

                # Replace database file
                shutil.copy2(backup_path, database_path)

                # Reinitialize connection
                self._initialize_connection()

                logger.info(
                    f"Restore completed for ecosystem {self.ecosystem_id} from {backup_path}"
                )

            return True

        except Exception as e:
            logger.error(
                f"Failed to restore backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def get_health_status(self) -> Dict[str, Any]:
        """
        Get SQLite database health metrics.

        Returns:
            Dictionary with health information
        """
        try:
            database_path = self.connection_config.get("database_path", ":memory:")

            with self.engine.connect() as conn:
                start_time = datetime.now()

                # Test query
                conn.execute(text("SELECT 1"))

                response_time = (datetime.now() - start_time).total_seconds() * 1000

                # Get database size
                if database_path != ":memory:" and os.path.exists(database_path):
                    size_bytes = os.path.getsize(database_path)
                    size_mb = size_bytes / (1024 * 1024)

                    # Also check for WAL file
                    wal_path = database_path + "-wal"
                    if os.path.exists(wal_path):
                        size_mb += os.path.getsize(wal_path) / (1024 * 1024)
                else:
                    # For in-memory, estimate from page count
                    result = conn.execute(text("PRAGMA page_count"))
                    page_count = result.fetchone()[0]
                    result = conn.execute(text("PRAGMA page_size"))
                    page_size = result.fetchone()[0]
                    size_mb = (page_count * page_size) / (1024 * 1024)

                # Get table count
                result = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    )
                )
                table_count = result.fetchone()[0]

                # Get SQLite version
                result = conn.execute(text("SELECT sqlite_version()"))
                version = result.fetchone()[0]

                # Determine health status
                status = "healthy"
                if response_time > 1000:  # > 1 second
                    status = "degraded"

                return {
                    "status": status,
                    "response_time_ms": round(response_time, 2),
                    "size_mb": round(size_mb, 2),
                    "table_count": table_count,
                    "sqlite_version": version,
                    "database_path": database_path,
                    "provider": "sqlite",
                    "ecosystem_id": self.ecosystem_id,
                }

        except Exception as e:
            logger.error(
                f"Failed to get health status for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return {
                "status": "unhealthy",
                "error": str(e),
                "provider": "sqlite",
                "ecosystem_id": self.ecosystem_id,
            }

    def test_connection(self) -> Dict[str, Any]:
        """
        Test database connectivity with detailed diagnostics.

        Returns:
            Dictionary with connection test results
        """
        import time

        try:
            start_time = time.time()
            database_path = self.connection_config.get("database_path", ":memory:")

            with self.engine.connect() as conn:
                # Test basic connectivity
                conn.execute(text("SELECT 1"))

                # Calculate latency
                latency = (time.time() - start_time) * 1000  # ms

                # Get SQLite version
                result = conn.execute(text("SELECT sqlite_version()"))
                version = result.fetchone()[0]

                return {
                    "status": "success",
                    "latency_ms": round(latency, 2),
                    "database": database_path,
                    "sqlite_version": version,
                    "provider": self.__class__.__name__,
                    "ecosystem_id": self.ecosystem_id,
                }

        except Exception as e:
            logger.error(f"Connection test failed for ecosystem {self.ecosystem_id}: {e}")
            return {
                "status": "failed",
                "error": str(e),
                "error_type": type(e).__name__,
                "provider": self.__class__.__name__,
                "ecosystem_id": self.ecosystem_id,
            }
