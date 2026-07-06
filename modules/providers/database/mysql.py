"""
MySQL Database Provider

Implementation of BaseDatabaseProvider for MySQL/MariaDB databases.
Supports connection pooling, SSL, migrations, and backup/restore.
"""

from .base import BaseDatabaseProvider
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool
from typing import Dict, Any, List
import logging
import subprocess
import os
from datetime import datetime

logger = logging.getLogger(__name__)


class MySQLDatabaseProvider(BaseDatabaseProvider):
    """
    MySQL/MariaDB database provider implementation.

    Features:
    - Connection pooling with configurable pool size
    - SSL/TLS support
    - mysqldump/mysql for backups
    - Alembic integration for migrations

    Connection Config:
        {
            "host": "localhost",
            "port": 3306,
            "database": "mydb",
            "username": "user",
            "password": "pass",
            "ssl_mode": "PREFERRED",  # DISABLED|PREFERRED|REQUIRED|VERIFY_CA|VERIFY_IDENTITY
            "ssl_ca": "/path/to/ca.pem",  # Optional CA certificate
            "pool_size": 10,
            "max_overflow": 20,
            "pool_timeout": 30,
            "pool_recycle": 3600,
            "charset": "utf8mb4",
            "echo": False
        }
    """

    def _initialize_connection(self):
        """Initialize MySQL connection with support for SSL."""
        host = self.connection_config.get("host", "localhost")
        port = self.connection_config.get("port", 3306)
        database = self.connection_config.get("database")
        username = self.connection_config.get("username")
        password = self.connection_config.get("password")
        charset = self.connection_config.get("charset", "utf8mb4")

        # Validate required parameters
        if not all([database, username, password]):
            raise ValueError(
                f"Missing required MySQL connection parameters for ecosystem {self.ecosystem_id}. "
                f"Required: database, username, password"
            )

        # Build connection string using PyMySQL driver
        connection_string = (
            f"mysql+pymysql://{username}:{password}@{host}:{port}/{database}"
            f"?charset={charset}"
        )

        # Build SSL configuration
        connect_args = {}
        ssl_mode = self.connection_config.get("ssl_mode", "PREFERRED")

        if ssl_mode and ssl_mode.upper() != "DISABLED":
            ssl_config = {"ssl_mode": ssl_mode}

            if self.connection_config.get("ssl_ca"):
                ssl_config["ssl"] = {"ca": self.connection_config["ssl_ca"]}

            if self.connection_config.get("ssl_cert"):
                ssl_config.setdefault("ssl", {})["cert"] = self.connection_config["ssl_cert"]

            if self.connection_config.get("ssl_key"):
                ssl_config.setdefault("ssl", {})["key"] = self.connection_config["ssl_key"]

            connect_args.update(ssl_config)

        # Connection pool configuration
        pool_size = self.connection_config.get("pool_size", 10)
        max_overflow = self.connection_config.get("max_overflow", 20)
        pool_timeout = self.connection_config.get("pool_timeout", 30)
        pool_recycle = self.connection_config.get("pool_recycle", 3600)

        try:
            self.engine = create_engine(
                connection_string,
                poolclass=QueuePool,
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout,
                pool_recycle=pool_recycle,
                pool_pre_ping=True,  # Verify connections before use
                connect_args=connect_args if connect_args else None,
                echo=self.connection_config.get("echo", False),
            )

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
                f"MySQL provider initialized for ecosystem {self.ecosystem_id}: "
                f"{host}:{port}/{database} (pool_size={pool_size}, max_overflow={max_overflow})"
            )

        except Exception as e:
            logger.error(
                f"Failed to initialize MySQL provider for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            raise ConnectionError(f"Could not connect to MySQL database: {e}")

    def create_schema(self, models: List[Any]) -> bool:
        """
        Create database schema from SQLAlchemy models.

        Args:
            models: List of SQLAlchemy model classes

        Returns:
            True if schema creation succeeded
        """
        try:
            # Get tables to create
            tables_to_create = [
                model.__table__ for model in models if hasattr(model, "__table__")
            ]

            if not tables_to_create:
                logger.warning(f"No tables to create for ecosystem {self.ecosystem_id}")
                return True

            # Find the metadata from the models
            if tables_to_create:
                metadata = tables_to_create[0].metadata
                metadata.create_all(self.engine, tables=tables_to_create)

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

        Args:
            migration_path: Path to Alembic migrations directory

        Returns:
            True if migrations succeeded
        """
        try:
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
        Create MySQL backup using mysqldump.

        Args:
            backup_path: Path where backup file should be saved

        Returns:
            True if backup succeeded
        """
        try:
            host = self.connection_config.get("host", "localhost")
            port = self.connection_config.get("port", 3306)
            database = self.connection_config.get("database")
            username = self.connection_config.get("username")
            password = self.connection_config.get("password")

            # Build mysqldump command
            cmd = [
                "mysqldump",
                f"--host={host}",
                f"--port={port}",
                f"--user={username}",
                f"--password={password}",
                "--single-transaction",  # Consistent snapshot without locking
                "--routines",  # Include stored procedures
                "--triggers",  # Include triggers
                "--events",  # Include events
                "--result-file",
                backup_path,
                database,
            ]

            # Add SSL options if configured
            ssl_mode = self.connection_config.get("ssl_mode")
            if ssl_mode and ssl_mode.upper() != "DISABLED":
                cmd.append(f"--ssl-mode={ssl_mode}")

            if self.connection_config.get("ssl_ca"):
                cmd.append(f"--ssl-ca={self.connection_config['ssl_ca']}")

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800  # 30 minute timeout
            )

            if result.returncode == 0:
                logger.info(
                    f"Backup created for ecosystem {self.ecosystem_id}: {backup_path}"
                )
                return True
            else:
                logger.error(
                    f"Backup failed for ecosystem {self.ecosystem_id}: {result.stderr}"
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Backup timeout for ecosystem {self.ecosystem_id}")
            return False
        except Exception as e:
            logger.error(
                f"Failed to create backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def restore(self, backup_path: str) -> bool:
        """
        Restore MySQL backup using mysql client.

        Args:
            backup_path: Path to backup file

        Returns:
            True if restore succeeded

        Warning:
            This will overwrite all existing data in the database.
        """
        try:
            host = self.connection_config.get("host", "localhost")
            port = self.connection_config.get("port", 3306)
            database = self.connection_config.get("database")
            username = self.connection_config.get("username")
            password = self.connection_config.get("password")

            if not os.path.exists(backup_path):
                logger.error(f"Backup file not found: {backup_path}")
                return False

            # Build mysql command
            cmd = [
                "mysql",
                f"--host={host}",
                f"--port={port}",
                f"--user={username}",
                f"--password={password}",
                database,
            ]

            # Add SSL options if configured
            ssl_mode = self.connection_config.get("ssl_mode")
            if ssl_mode and ssl_mode.upper() != "DISABLED":
                cmd.append(f"--ssl-mode={ssl_mode}")

            if self.connection_config.get("ssl_ca"):
                cmd.append(f"--ssl-ca={self.connection_config['ssl_ca']}")

            # Pipe backup file to mysql
            with open(backup_path, "r") as backup_file:
                result = subprocess.run(
                    cmd,
                    stdin=backup_file,
                    capture_output=True,
                    text=True,
                    timeout=1800,  # 30 minute timeout
                )

            if result.returncode == 0:
                logger.info(
                    f"Restore completed for ecosystem {self.ecosystem_id} from {backup_path}"
                )
                return True
            else:
                logger.error(
                    f"Restore failed for ecosystem {self.ecosystem_id}: {result.stderr}"
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Restore timeout for ecosystem {self.ecosystem_id}")
            return False
        except Exception as e:
            logger.error(
                f"Failed to restore backup for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True,
            )
            return False

    def get_health_status(self) -> Dict[str, Any]:
        """
        Get MySQL database health metrics.

        Returns:
            Dictionary with health information
        """
        try:
            with self.engine.connect() as conn:
                start_time = datetime.now()

                # Test query
                conn.execute(text("SELECT 1"))

                response_time = (datetime.now() - start_time).total_seconds() * 1000

                # Get connection stats
                result = conn.execute(
                    text(
                        """
                    SELECT
                        (SELECT COUNT(*) FROM information_schema.PROCESSLIST) as active_connections,
                        @@max_connections as max_connections
                """
                    )
                )
                stats = result.fetchone()

                # Get database size
                database = self.connection_config.get("database")
                result = conn.execute(
                    text(
                        f"""
                    SELECT
                        SUM(data_length + index_length) / (1024 * 1024) as size_mb
                    FROM information_schema.TABLES
                    WHERE table_schema = '{database}'
                """
                    )
                )
                size = result.fetchone()

                # Get uptime
                result = conn.execute(
                    text("SHOW GLOBAL STATUS LIKE 'Uptime'")
                )
                uptime_row = result.fetchone()
                uptime_seconds = int(uptime_row[1]) if uptime_row else 0

                # Get MySQL version
                result = conn.execute(text("SELECT VERSION()"))
                version = result.fetchone()[0]

                # Determine health status
                active_connections = stats[0] if stats else 0
                max_connections = stats[1] if stats else 100

                if response_time > 1000:  # > 1 second
                    status = "degraded"
                elif active_connections > max_connections * 0.9:  # > 90% connections used
                    status = "degraded"
                else:
                    status = "healthy"

                return {
                    "status": status,
                    "response_time_ms": round(response_time, 2),
                    "active_connections": active_connections,
                    "max_connections": max_connections,
                    "size_mb": round(size[0], 2) if size and size[0] else 0,
                    "uptime_seconds": uptime_seconds,
                    "mysql_version": version,
                    "provider": "mysql",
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
                "provider": "mysql",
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

            with self.engine.connect() as conn:
                # Test basic connectivity
                conn.execute(text("SELECT 1"))

                # Calculate latency
                latency = (time.time() - start_time) * 1000  # ms

                # Get current user and database
                try:
                    result = conn.execute(text("SELECT CURRENT_USER(), DATABASE()"))
                    user, database = result.fetchone()
                except Exception:
                    user = "unknown"
                    database = self.connection_config.get("database", "unknown")

                # Check SSL status
                ssl_enabled = False
                try:
                    result = conn.execute(text("SHOW STATUS LIKE 'Ssl_cipher'"))
                    ssl_row = result.fetchone()
                    ssl_enabled = bool(ssl_row and ssl_row[1])
                except Exception:
                    ssl_enabled = self.connection_config.get("ssl_mode") not in [
                        None,
                        "DISABLED",
                    ]

                return {
                    "status": "success",
                    "latency_ms": round(latency, 2),
                    "connected_as": user,
                    "database": database,
                    "ssl_enabled": ssl_enabled,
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
