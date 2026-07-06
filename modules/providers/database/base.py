"""
Base Database Provider Interface

Defines the abstract interface that all database providers must implement.
This enables LaborForge to support multiple database technologies (PostgreSQL, MySQL, MongoDB, etc.)
while maintaining a consistent API.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
import logging

logger = logging.getLogger(__name__)


class BaseDatabaseProvider(ABC):
    """
    Base class for database providers.
    
    All database providers must implement this interface to be compatible
    with LaborForge's multi-database architecture.
    
    Attributes:
        ecosystem_id: The ecosystem this provider serves
        connection_config: Provider-specific connection configuration
        engine: SQLAlchemy engine instance
        session_factory: SQLAlchemy session factory
    """
    
    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        """
        Initialize database provider.
        
        Args:
            ecosystem_id: ID of the ecosystem this provider serves
            connection_config: Provider-specific connection configuration
                Example for PostgreSQL:
                {
                    "host": "localhost",
                    "port": 5432,
                    "database": "ecosystem_1",
                    "username": "postgres",
                    "password": "secret",
                    "pool_size": 10,
                    "max_overflow": 20
                }
        """
        self.ecosystem_id = ecosystem_id
        self.connection_config = connection_config
        self.engine: Optional[Engine] = None
        self.session_factory: Optional[sessionmaker] = None
        self._initialize_connection()
    
    @abstractmethod
    def _initialize_connection(self):
        """
        Initialize database connection and session factory.
        
        This method should:
        1. Create the database engine
        2. Configure connection pooling
        3. Set up the session factory
        4. Test the connection
        
        Raises:
            ValueError: If required connection parameters are missing
            ConnectionError: If unable to connect to database
        """
        pass
    
    @abstractmethod
    def create_schema(self, models: List[Any]) -> bool:
        """
        Create database schema from SQLAlchemy models.
        
        Args:
            models: List of SQLAlchemy model classes to create tables for
            
        Returns:
            True if schema creation succeeded, False otherwise
            
        Note:
            This is typically used for initial ecosystem setup.
            For ongoing changes, use run_migrations() instead.
        """
        pass
    
    @abstractmethod
    def run_migrations(self, migration_path: str) -> bool:
        """
        Run database migrations.
        
        Args:
            migration_path: Path to Alembic migrations directory
            
        Returns:
            True if migrations succeeded, False otherwise
            
        Note:
            Each ecosystem has its own migration history to prevent
            cross-ecosystem migration conflicts.
        """
        pass
    
    @abstractmethod
    def backup(self, backup_path: str) -> bool:
        """
        Create database backup.
        
        Args:
            backup_path: Path where backup file should be saved
            
        Returns:
            True if backup succeeded, False otherwise
            
        Note:
            Backup format is provider-specific (e.g., pg_dump for PostgreSQL)
        """
        pass
    
    @abstractmethod
    def restore(self, backup_path: str) -> bool:
        """
        Restore database from backup.
        
        Args:
            backup_path: Path to backup file
            
        Returns:
            True if restore succeeded, False otherwise
            
        Warning:
            This will overwrite all existing data in the database.
        """
        pass
    
    @abstractmethod
    def get_health_status(self) -> Dict[str, Any]:
        """
        Get database health metrics.
        
        Returns:
            Dictionary containing health information:
            {
                "status": "healthy" | "degraded" | "unhealthy",
                "response_time_ms": 15.3,
                "active_connections": 5,
                "max_connections": 100,
                "size_mb": 256.7,
                "last_backup": "2025-10-31T10:30:00Z",
                "uptime_seconds": 86400
            }
        """
        pass
    
    def test_connection(self) -> Dict[str, Any]:
        """
        Test database connectivity with detailed diagnostics.
        
        Returns:
            Dictionary with connection test results:
            {
                "status": "success" | "failed",
                "latency_ms": 15.3,
                "connected_as": "username",
                "database": "dbname",
                "ssl_enabled": True,
                "error": "error message" (if failed)
            }
        """
        import time
        from sqlalchemy import text
        
        try:
            start_time = time.time()
            
            with self.engine.connect() as conn:
                # Test basic connectivity
                conn.execute(text("SELECT 1"))
                
                # Calculate latency
                latency = (time.time() - start_time) * 1000  # ms
                
                # Try to get current user and database (provider-specific)
                try:
                    result = conn.execute(text("SELECT current_user, current_database()"))
                    user, database = result.fetchone()
                except:
                    user = "unknown"
                    database = self.connection_config.get('database', 'unknown')
                
                # Check SSL status (PostgreSQL-specific, others may differ)
                ssl_enabled = False
                try:
                    result = conn.execute(text("SHOW ssl"))
                    ssl_status = result.fetchone()
                    ssl_enabled = ssl_status[0] == 'on' if ssl_status else False
                except:
                    # SSL check not supported or failed
                    ssl_enabled = self.connection_config.get('ssl_mode') not in [None, 'disable']
                
                return {
                    "status": "success",
                    "latency_ms": round(latency, 2),
                    "connected_as": user,
                    "database": database,
                    "ssl_enabled": ssl_enabled,
                    "provider": self.__class__.__name__,
                    "ecosystem_id": self.ecosystem_id
                }
        except Exception as e:
            logger.error(f"Connection test failed for ecosystem {self.ecosystem_id}: {e}")
            return {
                "status": "failed",
                "error": str(e),
                "error_type": type(e).__name__,
                "provider": self.__class__.__name__,
                "ecosystem_id": self.ecosystem_id
            }
    
    def get_session(self) -> Session:
        """
        Get a database session.
        
        Returns:
            SQLAlchemy Session instance
            
        Raises:
            RuntimeError: If session factory not initialized
            
        Note:
            Caller is responsible for closing the session.
            Use context manager pattern:
            
            with provider.get_session() as session:
                # use session
                session.commit()
        """
        if not self.session_factory:
            raise RuntimeError(f"Session factory not initialized for ecosystem {self.ecosystem_id}")
        return self.session_factory()
    
    def close(self):
        """
        Close database connection and clean up resources.
        
        This should be called when the provider is no longer needed,
        typically during application shutdown or ecosystem deletion.
        """
        if self.engine:
            self.engine.dispose()
            logger.info(f"Database provider for ecosystem {self.ecosystem_id} closed")
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - ensures cleanup."""
        self.close()

