"""
Database-Aware Query Service

Handles routing of queries to the correct database (system vs ecosystem-specific)
in the multi-database architecture.
"""

import os
from typing import Optional, Callable, List, Any, Dict

from sqlalchemy import create_engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from modules.models import EcosystemDatabaseConfig, Ecosystem
from modules.database import SessionLocal
from modules.log_handlers_utils import get_logger

logger = get_logger("database_aware_query_service")


def _system_database_url_defaults() -> Dict[str, Any]:
    """
    Defaults for ecosystem DB URLs when YAML omits fields.

    Historically this service defaulted database name to ``laborforge``, while
    dev/prod compose and ``modules.database`` use ``DATABASE_URL`` (e.g. ``app_db``).
    Missing keys should follow the same Postgres the API already uses unless
    the ecosystem config explicitly overrides them.
    """
    defaults: Dict[str, Any] = {
        "provider": "postgresql",
        "host": os.getenv("POSTGRES_HOST", "localhost"),
        "port": int(os.getenv("POSTGRES_PORT", "5432")),
        "database": os.getenv("POSTGRES_DB", "app_db"),
        "username": "postgres",
        "password": "",
    }
    for env_key in ("DATABASE_URL", "ADMIN_DATABASE_URL"):
        raw = os.environ.get(env_key)
        if not raw:
            continue
        try:
            u = make_url(raw)
        except Exception:
            continue
        if u.drivername:
            # Strip SQLAlchemy dialect (+psycopg2, +asyncpg) for simple URL string.
            driver = u.drivername.split("+", 1)[0]
            if driver:
                defaults["provider"] = driver
        if u.host:
            defaults["host"] = u.host
        if u.port:
            defaults["port"] = int(u.port)
        if u.database:
            defaults["database"] = u.database
        if u.username is not None:
            defaults["username"] = u.username
        if u.password is not None:
            defaults["password"] = u.password
        break
    return defaults


class DatabaseAwareQueryService:
    """
    Service for routing queries to the correct database.
    
    Handles both system DB and ecosystem DB queries, with automatic fallback
    to system DB when ecosystem doesn't have a custom database configured.
    """
    
    def __init__(self, system_db: Session):
        """
        Initialize service with system database session.
        
        Args:
            system_db: Session connected to the system database (always PostgreSQL)
        """
        self.system_db = system_db
        self._session_cache: Dict[int, Session] = {}
        self._engine_cache: Dict[int, Any] = {}
    
    def get_ecosystem_session(self, ecosystem_id: int, use_cache: bool = True) -> Session:
        """
        Get database session for a specific ecosystem.
        
        If ecosystem has custom database configuration, returns session to that database.
        Otherwise, returns system database session.
        
        Args:
            ecosystem_id: ID of the ecosystem
            use_cache: Whether to use cached sessions (default: True)
        
        Returns:
            Session connected to the appropriate database
        """
        # Check cache first
        if use_cache and ecosystem_id in self._session_cache:
            return self._session_cache[ecosystem_id]
        
        # Check if ecosystem has custom database configuration
        config = self.system_db.query(EcosystemDatabaseConfig).filter(
            EcosystemDatabaseConfig.ecosystem_id == ecosystem_id,
            EcosystemDatabaseConfig.is_active == True
        ).first()
        
        if config:
            logger.info(f"Using custom database for ecosystem {ecosystem_id}")
            # Create engine and session for ecosystem database
            session = self._create_ecosystem_session(config)
            
            if use_cache:
                self._session_cache[ecosystem_id] = session
            
            return session
        else:
            logger.info(f"Using system database for ecosystem {ecosystem_id} (no custom config)")
            # Use system database as fallback
            return self.system_db
    
    def _create_ecosystem_session(self, config: EcosystemDatabaseConfig) -> Session:
        """
        Create database session from ecosystem database configuration.
        
        Args:
            config: Ecosystem database configuration
        
        Returns:
            Session connected to the ecosystem database
        """
        # Get connection string from config
        connection_config = config.connection_config
        
        # Build connection string based on provider
        if "connection_string" in connection_config:
            connection_string = connection_config["connection_string"]
        else:
            # Build from individual fields; align omitted keys with system DATABASE_URL
            # so dev (app_db + laborforge_app) does not fall back to bogus laborforge/laborforge.
            d = _system_database_url_defaults()
            provider = connection_config.get("provider", d["provider"])
            host = connection_config.get("host", d["host"])
            port = int(connection_config.get("port", d["port"]))
            database = connection_config.get("database", d["database"])
            username = connection_config.get("username", d["username"])
            password = connection_config.get("password", d["password"])
            if password is None:
                password = ""

            connection_string = f"{provider}://{username}:{password}@{host}:{port}/{database}"
        
        # Create engine
        if config.id in self._engine_cache:
            engine = self._engine_cache[config.id]
        else:
            engine = create_engine(
                connection_string,
                pool_size=5,
                max_overflow=10,
                pool_pre_ping=True,
                pool_recycle=3600
            )
            self._engine_cache[config.id] = engine
        
        # Create session
        SessionFactory = sessionmaker(bind=engine)
        return SessionFactory()
    
    def aggregate_across_ecosystems(
        self,
        query_func: Callable[[Session, int], Any],
        ecosystems: Optional[List[Ecosystem]] = None,
        active_only: bool = True
    ) -> List[Any]:
        """
        Execute a query function across all ecosystem databases and return aggregated results.
        
        Args:
            query_func: Function that takes (session, ecosystem_id) and returns query result
            ecosystems: List of ecosystems to query (if None, queries all)
            active_only: Whether to only query active ecosystems (default: True)
        
        Returns:
            List of results from each ecosystem
        
        Example:
            def get_conversation_count(session, ecosystem_id):
                return session.query(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id
                ).count()
            
            counts = service.aggregate_across_ecosystems(get_conversation_count)
            total = sum(counts)
        """
        # Get ecosystems to query
        if ecosystems is None:
            query = self.system_db.query(Ecosystem)
            if active_only:
                query = query.filter(Ecosystem.is_active == True)
            ecosystems = query.all()
        
        results = []
        for ecosystem in ecosystems:
            try:
                # Get session for this ecosystem
                ecosystem_db = self.get_ecosystem_session(ecosystem.id)
                
                # Execute query function
                result = query_func(ecosystem_db, ecosystem.id)
                results.append(result)
                
                # Close session if it's not the system DB
                if ecosystem_db != self.system_db:
                    ecosystem_db.close()
                    
            except Exception as e:
                logger.error(f"Error querying ecosystem {ecosystem.id}: {e}", exc_info=True)
                # Continue with other ecosystems
                continue
        
        return results
    
    def aggregate_metric(
        self,
        query_func: Callable[[Session, int], int],
        ecosystems: Optional[List[Ecosystem]] = None,
        active_only: bool = True
    ) -> int:
        """
        Aggregate a numeric metric across all ecosystems.
        
        Convenience method that sums the results from aggregate_across_ecosystems.
        
        Args:
            query_func: Function that returns a numeric value
            ecosystems: List of ecosystems to query (if None, queries all)
            active_only: Whether to only query active ecosystems
        
        Returns:
            Sum of all metric values
        
        Example:
            total_conversations = service.aggregate_metric(
                lambda session, ecosystem_id: session.query(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id
                ).count()
            )
        """
        results = self.aggregate_across_ecosystems(query_func, ecosystems, active_only)
        return sum(results)
    
    def close_all(self):
        """Close all cached database sessions and engines."""
        for session in self._session_cache.values():
            if session != self.system_db:
                session.close()
        
        for engine in self._engine_cache.values():
            engine.dispose()
        
        self._session_cache.clear()
        self._engine_cache.clear()
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - closes all sessions."""
        self.close_all()


# Helper function for dependency injection
def get_database_aware_service(db: Session = None) -> DatabaseAwareQueryService:
    """
    Get DatabaseAwareQueryService instance.
    
    Args:
        db: System database session (if None, creates new session)
    
    Returns:
        DatabaseAwareQueryService instance
    
    Usage:
        @router.get("/some-endpoint")
        async def endpoint(
            db: Session = Depends(get_db),
            query_service: DatabaseAwareQueryService = Depends(get_database_aware_service)
        ):
            ecosystem_db = query_service.get_ecosystem_session(ecosystem_id)
            # ...
    """
    if db is None:
        db = SessionLocal()
    
    return DatabaseAwareQueryService(db)

