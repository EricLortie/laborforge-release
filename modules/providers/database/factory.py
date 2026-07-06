"""
Database Provider Factory

Handles provider instantiation with cascading configuration from Ecosystem 1 (admin).
Follows the same pattern as LLM, Email, and Storage providers.
"""

import logging
from typing import Optional, Dict, Any, Type
from sqlalchemy.orm import Session

from modules.models import EcosystemDatabaseConfig, DatabaseProvider
from modules.providers.database.base import BaseDatabaseProvider
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def _get_provider_class(provider_name: str) -> Optional[Type[BaseDatabaseProvider]]:
    """
    Lazily import and return provider class.

    This avoids requiring all database driver dependencies to be installed.
    """
    # PostgreSQL variants
    if provider_name in ("postgresql", "postgresql_aws_rds", "postgresql_gcp_cloudsql"):
        from modules.providers.database.postgresql import PostgreSQLDatabaseProvider
        return PostgreSQLDatabaseProvider

    # SQLite variants
    if provider_name in ("sqlite", "sqlite_memory"):
        try:
            from modules.providers.database.sqlite import SQLiteDatabaseProvider
            return SQLiteDatabaseProvider
        except ImportError as e:
            logger.warning(f"SQLite provider not available: {e}")
            return None

    # MySQL variants
    if provider_name in ("mysql", "mysql_aws_rds", "mariadb"):
        try:
            from modules.providers.database.mysql import MySQLDatabaseProvider
            return MySQLDatabaseProvider
        except ImportError as e:
            logger.warning(f"MySQL provider not available: {e}")
            return None

    # MongoDB variants
    if provider_name in ("mongodb", "mongodb_atlas"):
        try:
            from modules.providers.database.mongodb import MongoDBDatabaseProvider
            return MongoDBDatabaseProvider
        except ImportError as e:
            logger.warning(f"MongoDB provider not available: {e}")
            return None

    return None


# List of supported provider names for validation
SUPPORTED_PROVIDERS = [
    "postgresql", "postgresql_aws_rds", "postgresql_gcp_cloudsql",
    "mysql", "mysql_aws_rds", "mariadb",
    "sqlite", "sqlite_memory",
    "mongodb", "mongodb_atlas",
]


class DatabaseProviderFactory:
    """
    Factory for creating database provider instances with cascading configuration.
    
    Configuration Resolution Order:
    1. Ecosystem's own database configuration
    2. Ecosystem 1 (admin) database configuration (cascade)
    3. System default (DATABASE_URL from environment)
    
    This matches the pattern used by LLM, Email, and Storage providers.
    """
    
    @staticmethod
    def get_provider(
        ecosystem_id: int,
        db: Session,
        provider_name: Optional[str] = None,
        connection_config: Optional[Dict[str, Any]] = None
    ) -> Optional[BaseDatabaseProvider]:
        """
        Get database provider instance for an ecosystem with cascading configuration.
        
        Args:
            ecosystem_id: ID of the ecosystem
            db: Database session
            provider_name: Optional provider name (for testing/override)
            connection_config: Optional connection config (for testing/override)
            
        Returns:
            Database provider instance or None if no configuration found
            
        Resolution Logic:
        1. If provider_name and connection_config provided → Use them (testing mode)
        2. Check ecosystem's own database configuration
        3. If not found and ecosystem_id != 1 → Check Ecosystem 1's configuration (cascade)
        4. If not found → Return None (fall back to system default DATABASE_URL)
        """
        try:
            # Testing/override mode: use provided config
            if provider_name and connection_config:
                logger.info(f"Using provided config for ecosystem {ecosystem_id} (testing mode)")
                return DatabaseProviderFactory._create_provider(
                    provider_name=provider_name,
                    ecosystem_id=ecosystem_id,
                    connection_config=connection_config
                )
            
            # 1. Check ecosystem's own configuration
            config = db.query(EcosystemDatabaseConfig).filter_by(
                ecosystem_id=ecosystem_id,
                is_active=True
            ).first()
            
            if config:
                logger.info(f"Using database config for ecosystem {ecosystem_id} (own config)")
                provider = db.query(DatabaseProvider).filter_by(
                    id=config.database_provider_id
                ).first()
                
                if provider:
                    return DatabaseProviderFactory._create_provider(
                        provider_name=provider.provider_name,
                        ecosystem_id=ecosystem_id,
                        connection_config=config.connection_config
                    )
            
            # 2. Cascade from Admin Ecosystem if not found
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                logger.info(f"No database config for ecosystem {ecosystem_id}, cascading from Admin Ecosystem")

                admin_config = db.query(EcosystemDatabaseConfig).filter_by(
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                    is_active=True
                ).first()

                if admin_config:
                    logger.info(f"Using cascaded database config from Admin Ecosystem for ecosystem {ecosystem_id}")
                    provider = db.query(DatabaseProvider).filter_by(
                        id=admin_config.database_provider_id
                    ).first()
                    
                    if provider:
                        return DatabaseProviderFactory._create_provider(
                            provider_name=provider.provider_name,
                            ecosystem_id=ecosystem_id,
                            connection_config=admin_config.connection_config
                        )
            
            # 3. No configuration found - return None (system will use default DATABASE_URL)
            logger.info(f"No database config found for ecosystem {ecosystem_id}, using system default")
            return None
            
        except Exception as e:
            logger.error(f"Error getting database provider for ecosystem {ecosystem_id}: {e}", exc_info=True)
            return None
    
    @staticmethod
    def _create_provider(
        provider_name: str,
        ecosystem_id: int,
        connection_config: Dict[str, Any]
    ) -> BaseDatabaseProvider:
        """
        Create a database provider instance.
        
        Args:
            provider_name: Name of the provider (e.g., 'postgresql', 'postgresql_aws_rds')
            ecosystem_id: ID of the ecosystem
            connection_config: Connection configuration dictionary
            
        Returns:
            Database provider instance
            
        Raises:
            ValueError: If provider_name is not supported
        """
        provider_class = _get_provider_class(provider_name)

        if not provider_class:
            raise ValueError(
                f"Unsupported database provider: {provider_name}. "
                f"Supported providers: {SUPPORTED_PROVIDERS}"
            )
        
        logger.info(f"Creating {provider_name} provider for ecosystem {ecosystem_id}")
        
        return provider_class(
            ecosystem_id=ecosystem_id,
            connection_config=connection_config
        )
    
    @staticmethod
    def test_connection(
        provider_name: str,
        connection_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Test database connection without creating a persistent provider.
        
        Args:
            provider_name: Name of the provider
            connection_config: Connection configuration dictionary
            
        Returns:
            Connection test results dictionary
        """
        try:
            # Use ecosystem_id=0 for testing (not associated with any ecosystem)
            provider = DatabaseProviderFactory._create_provider(
                provider_name=provider_name,
                ecosystem_id=0,
                connection_config=connection_config
            )
            
            result = provider.test_connection()
            provider.close()
            
            return result
            
        except Exception as e:
            logger.error(f"Connection test failed: {e}", exc_info=True)
            return {
                "status": "failed",
                "error": str(e),
                "error_type": type(e).__name__
            }
    
    @staticmethod
    def get_health_status(
        ecosystem_id: int,
        db: Session
    ) -> Dict[str, Any]:
        """
        Get health status for an ecosystem's database.
        
        Args:
            ecosystem_id: ID of the ecosystem
            db: Database session
            
        Returns:
            Health status dictionary
        """
        try:
            provider = DatabaseProviderFactory.get_provider(ecosystem_id, db)
            
            if not provider:
                return {
                    "status": "unhealthy",
                    "error": "No database configuration found",
                    "ecosystem_id": ecosystem_id
                }
            
            health = provider.get_health_status()
            provider.close()
            
            return health
            
        except Exception as e:
            logger.error(f"Health check failed for ecosystem {ecosystem_id}: {e}", exc_info=True)
            return {
                "status": "unhealthy",
                "error": str(e),
                "error_type": type(e).__name__,
                "ecosystem_id": ecosystem_id
            }
