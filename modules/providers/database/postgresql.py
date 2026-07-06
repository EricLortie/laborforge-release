"""
PostgreSQL Database Provider

Implementation of BaseDatabaseProvider for PostgreSQL databases.
Supports connection pooling, migrations, backups, and health monitoring.
"""

from .base import BaseDatabaseProvider
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, QueuePool
from typing import Dict, Any, List
import logging
import subprocess
import os
from datetime import datetime

logger = logging.getLogger(__name__)


class PostgreSQLDatabaseProvider(BaseDatabaseProvider):
    """
    PostgreSQL database provider implementation.
    
    Features:
    - Connection pooling with configurable pool size
    - Automatic connection health checks (pool_pre_ping)
    - Support for SSL connections
    - pg_dump/pg_restore for backups
    - Alembic integration for migrations
    """
    
    def _initialize_connection(self):
        """Initialize PostgreSQL connection with support for connection strings and SSL/TLS."""
        import time
        
        # Check if using connection string method
        connection_method = self.connection_config.get('connection_method', 'individual_fields')
        
        if connection_method == 'connection_string' and self.connection_config.get('connection_string'):
            # Use provided connection string directly
            connection_string = self.connection_config['connection_string']
            logger.info(f"Using connection string for ecosystem {self.ecosystem_id}")
        else:
            # Build connection string from individual fields
            host = self.connection_config.get('host', 'localhost')
            port = self.connection_config.get('port', 5432)
            database = self.connection_config.get('database')
            username = self.connection_config.get('username')
            password = self.connection_config.get('password')
            
            # Validate required parameters
            if not all([database, username, password]):
                raise ValueError(
                    f"Missing required PostgreSQL connection parameters for ecosystem {self.ecosystem_id}. "
                    f"Required: database, username, password"
                )
            
            # Build connection string
            connection_string = f"postgresql+psycopg2://{username}:{password}@{host}:{port}/{database}"
            
            # Add SSL/TLS parameters
            ssl_params = []
            ssl_mode = self.connection_config.get('ssl_mode')
            if ssl_mode:
                ssl_params.append(f"sslmode={ssl_mode}")
            
            if self.connection_config.get('ssl_cert_path'):
                ssl_params.append(f"sslcert={self.connection_config['ssl_cert_path']}")
            
            if self.connection_config.get('ssl_key_path'):
                ssl_params.append(f"sslkey={self.connection_config['ssl_key_path']}")
            
            if self.connection_config.get('ssl_root_cert_path'):
                ssl_params.append(f"sslrootcert={self.connection_config['ssl_root_cert_path']}")
            
            # Add connection timeout
            connect_timeout = self.connection_config.get('connect_timeout', 30)
            ssl_params.append(f"connect_timeout={connect_timeout}")
            
            if ssl_params:
                connection_string += "?" + "&".join(ssl_params)
        
        # Connection pool configuration
        pool_size = self.connection_config.get('pool_size', 10)
        max_overflow = self.connection_config.get('max_overflow', 20)
        pool_timeout = self.connection_config.get('pool_timeout', 30)
        pool_recycle = self.connection_config.get('pool_recycle', 3600)
        
        # Create engine with connection pooling
        try:
            self.engine = create_engine(
                connection_string,
                poolclass=QueuePool,
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout,
                pool_recycle=pool_recycle,
                pool_pre_ping=True,  # Verify connections before use
                echo=self.connection_config.get('echo', False),
                echo_pool=self.connection_config.get('echo_pool', False)
            )
            
            # Test connection
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            
            # Create session factory
            self.session_factory = sessionmaker(
                bind=self.engine,
                expire_on_commit=False,
                autoflush=True,
                autocommit=False
            )
            
            logger.info(
                f"PostgreSQL provider initialized for ecosystem {self.ecosystem_id}: "
                f"{host}:{port}/{database} (pool_size={pool_size}, max_overflow={max_overflow})"
            )
            
        except Exception as e:
            logger.error(
                f"Failed to initialize PostgreSQL provider for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True
            )
            raise ConnectionError(f"Could not connect to PostgreSQL database: {e}")
    
    def create_schema(self, models: List[Any]) -> bool:
        """
        Create database schema from SQLAlchemy models.
        
        Args:
            models: List of SQLAlchemy model classes
            
        Returns:
            True if schema creation succeeded
        """
        try:
            from modules.models_ecosystem import Base
            
            # Create all tables for the provided models
            tables_to_create = [model.__table__ for model in models if hasattr(model, '__table__')]
            
            if not tables_to_create:
                logger.warning(f"No tables to create for ecosystem {self.ecosystem_id}")
                return True
            
            Base.metadata.create_all(self.engine, tables=tables_to_create)
            
            logger.info(
                f"Created {len(tables_to_create)} tables for ecosystem {self.ecosystem_id}: "
                f"{[t.name for t in tables_to_create]}"
            )
            
            return True
            
        except Exception as e:
            logger.error(
                f"Failed to create schema for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True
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
            # Build alembic command
            # Use -x flag to pass ecosystem_id to alembic env.py
            cmd = [
                'alembic',
                '-c', os.path.join(migration_path, 'alembic.ini'),
                '-x', f'ecosystem_id={self.ecosystem_id}',
                'upgrade', 'head'
            ]
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300  # 5 minute timeout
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
                exc_info=True
            )
            return False
    
    def backup(self, backup_path: str) -> bool:
        """
        Create PostgreSQL backup using pg_dump.
        
        Args:
            backup_path: Path where backup file should be saved
            
        Returns:
            True if backup succeeded
        """
        try:
            host = self.connection_config.get('host', 'localhost')
            port = self.connection_config.get('port', 5432)
            database = self.connection_config.get('database')
            username = self.connection_config.get('username')
            password = self.connection_config.get('password')
            
            # Set password environment variable for pg_dump
            env = os.environ.copy()
            env['PGPASSWORD'] = password
            
            # Build pg_dump command
            cmd = [
                'pg_dump',
                '-h', host,
                '-p', str(port),
                '-U', username,
                '-F', 'c',  # Custom format (compressed)
                '-b',  # Include large objects
                '-v',  # Verbose
                '-f', backup_path,
                database
            ]
            
            result = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=1800  # 30 minute timeout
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
                exc_info=True
            )
            return False
    
    def restore(self, backup_path: str) -> bool:
        """
        Restore PostgreSQL backup using pg_restore.
        
        Args:
            backup_path: Path to backup file
            
        Returns:
            True if restore succeeded
            
        Warning:
            This will drop and recreate the database, destroying all existing data.
        """
        try:
            host = self.connection_config.get('host', 'localhost')
            port = self.connection_config.get('port', 5432)
            database = self.connection_config.get('database')
            username = self.connection_config.get('username')
            password = self.connection_config.get('password')
            
            # Set password environment variable
            env = os.environ.copy()
            env['PGPASSWORD'] = password
            
            # Build pg_restore command
            cmd = [
                'pg_restore',
                '-h', host,
                '-p', str(port),
                '-U', username,
                '-d', database,
                '-c',  # Clean (drop) database objects before recreating
                '-v',  # Verbose
                backup_path
            ]
            
            result = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=1800  # 30 minute timeout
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
                exc_info=True
            )
            return False
    
    def get_health_status(self) -> Dict[str, Any]:
        """
        Get PostgreSQL database health metrics.
        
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
                result = conn.execute(text("""
                    SELECT 
                        count(*) as active_connections,
                        (SELECT setting::int FROM pg_settings WHERE name = 'max_connections') as max_connections
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                """))
                stats = result.fetchone()
                
                # Get database size
                result = conn.execute(text("""
                    SELECT pg_database_size(current_database()) / (1024.0 * 1024.0) as size_mb
                """))
                size = result.fetchone()
                
                # Get uptime
                result = conn.execute(text("""
                    SELECT EXTRACT(EPOCH FROM (now() - pg_postmaster_start_time())) as uptime_seconds
                """))
                uptime = result.fetchone()
                
                # Determine health status
                if response_time > 1000:  # > 1 second
                    status = "degraded"
                elif stats[0] > stats[1] * 0.9:  # > 90% connections used
                    status = "degraded"
                else:
                    status = "healthy"
                
                return {
                    "status": status,
                    "response_time_ms": round(response_time, 2),
                    "active_connections": stats[0],
                    "max_connections": stats[1],
                    "size_mb": round(size[0], 2),
                    "uptime_seconds": int(uptime[0]),
                    "provider": "postgresql",
                    "ecosystem_id": self.ecosystem_id
                }
                
        except Exception as e:
            logger.error(
                f"Failed to get health status for ecosystem {self.ecosystem_id}: {e}",
                exc_info=True
            )
            return {
                "status": "unhealthy",
                "error": str(e),
                "provider": "postgresql",
                "ecosystem_id": self.ecosystem_id
            }

