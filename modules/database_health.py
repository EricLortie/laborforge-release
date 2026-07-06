"""
Database Health Check Module

Provides utilities for checking database migration status and schema health
without modifying the database schema. This module ensures that the database
is properly migrated before the application starts.

CRITICAL: This module should NEVER call Base.metadata.create_all() or modify
the database schema. All schema changes must go through Alembic migrations.
"""

import logging
import time
from typing import Optional, Dict, Any, Tuple
from enum import Enum

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import ProgrammingError
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext

logger = logging.getLogger(__name__)


class MigrationStatus(Enum):
    """Migration status enumeration."""
    UP_TO_DATE = "up_to_date"
    PENDING = "pending_migrations"
    UNINITIALIZED = "uninitialized"
    ERROR = "error"


# Module-level TTL cache for ``check_migration_status``.
#
# Migration status changes only on:
#   1. Api process restart (new code may carry new alembic revisions)
#   2. An operator running ``alembic upgrade head``
#
# Neither happens between probe intervals (Docker healthcheck fires every
# 10 s by default, with multiple services probing the API in parallel).
# Without caching, every probe walks the alembic script directory and opens
# a fresh transaction — a 10+ s op under cold caches, ~500 ms warm — which
# can saturate the worker thread and trip the 30 s probe timeout. PR #251
# split liveness from readiness so the docker healthcheck doesn't run this
# at all; this cache protects the /health/ready and /ready endpoints from
# the same compounding-cost problem when polled by orchestration / dashboards.
#
# Key on ``id(engine)`` so test fixtures with throwaway engines don't share
# state with the prod engine. Value is ``(captured_at_monotonic, result)``.
_MIGRATION_STATUS_CACHE: Dict[int, Tuple[float, Dict[str, Any]]] = {}
DEFAULT_MIGRATION_STATUS_CACHE_TTL = 30.0  # seconds


def clear_migration_status_cache() -> None:
    """Clear the module-level migration status cache.

    Call between tests or after applying migrations in-process if you need
    the next ``cached_check_migration_status`` call to compute fresh.
    """
    _MIGRATION_STATUS_CACHE.clear()


def is_undefined_table_error(exc: BaseException) -> bool:
    """True iff ``exc`` was caused by a missing relation (e.g. table).

    Hit during the brief startup window between Postgres availability and
    Alembic ``upgrade head`` completing. Multiple background hooks
    (queue_processor re-enqueue, platform_chat seed, credential_preloader,
    event-bridge) try to read tables before they exist; the resulting noise
    (full ERROR stack traces) buries actual problems in the startup log.

    Use this to demote those known transient cases to INFO::

        try:
            ...
        except Exception as exc:
            if is_undefined_table_error(exc):
                logger.info(
                    "[X] skipped — schema not ready yet (table missing). "
                    "Will succeed after `alembic upgrade head`.",
                )
            else:
                logger.warning("[X] failed (non-fatal): %s", exc, exc_info=True)

    Both psycopg2 (sync) and asyncpg (async) surface this as SQLAlchemy
    ``ProgrammingError`` wrapping a driver-specific exception. We classify
    by inner class name rather than importing the driver-specific types so
    we don't grow new imports for each driver in use.
    """
    if not isinstance(exc, ProgrammingError):
        return False
    inner = getattr(exc, "orig", None)
    if inner is None:
        return False
    # psycopg2.errors.UndefinedTable  /  asyncpg.exceptions.UndefinedTableError
    return type(inner).__name__ in ("UndefinedTable", "UndefinedTableError")


class DatabaseHealthCheck:
    """
    Database health check utilities.
    
    This class provides methods to check database migration status and schema
    health without modifying the database. It's designed to be used during
    application startup to ensure the database is in a valid state.
    
    Example:
        health_check = DatabaseHealthCheck(engine)
        status = health_check.check_migration_status()
        
        if status["status"] == MigrationStatus.PENDING:
            logger.error("Database migrations are pending!")
            raise RuntimeError("Run 'alembic upgrade head' before starting")
    """
    
    def __init__(self, engine: Engine, alembic_config_path: str = "alembic.ini"):
        """
        Initialize database health check.
        
        Args:
            engine: SQLAlchemy engine instance
            alembic_config_path: Path to alembic.ini configuration file
        """
        self.engine = engine
        self.alembic_config_path = alembic_config_path
        self.inspector = inspect(engine)
    
    def check_migration_status(self) -> Dict[str, Any]:
        """
        Check if database migrations are up to date.
        
        Returns:
            Dictionary with migration status information:
            {
                "status": MigrationStatus enum value,
                "current_revision": str or None,
                "head_revision": str or None,
                "pending_migrations": list of str,
                "message": str
            }
        """
        try:
            # Load Alembic configuration
            alembic_cfg = Config(self.alembic_config_path)
            script = ScriptDirectory.from_config(alembic_cfg)
            
            # Get current database revision
            with self.engine.begin() as connection:
                context = MigrationContext.configure(connection)
                current_rev = context.get_current_revision()
            
            # Get head revision from migration scripts
            head_rev = script.get_current_head()
            
            # Check if Alembic is initialized
            if current_rev is None:
                return {
                    "status": MigrationStatus.UNINITIALIZED,
                    "current_revision": None,
                    "head_revision": head_rev,
                    "pending_migrations": [],
                    "message": (
                        "Database is not initialized with Alembic. "
                        "Run 'alembic upgrade head' to initialize."
                    )
                }
            
            # Check if migrations are up to date
            if current_rev == head_rev:
                return {
                    "status": MigrationStatus.UP_TO_DATE,
                    "current_revision": current_rev,
                    "head_revision": head_rev,
                    "pending_migrations": [],
                    "message": f"Database migrations are up to date: {current_rev}"
                }
            
            # Get pending migrations
            pending = []
            for rev in script.iterate_revisions(head_rev, current_rev):
                if rev.revision != current_rev:
                    pending.append(rev.revision)
            
            return {
                "status": MigrationStatus.PENDING,
                "current_revision": current_rev,
                "head_revision": head_rev,
                "pending_migrations": pending,
                "message": (
                    f"Database has {len(pending)} pending migration(s). "
                    f"Current: {current_rev}, Head: {head_rev}. "
                    f"Run 'alembic upgrade head' to apply migrations."
                )
            }
            
        except Exception as e:
            logger.error(f"Error checking migration status: {e}", exc_info=True)
            return {
                "status": MigrationStatus.ERROR,
                "current_revision": None,
                "head_revision": None,
                "pending_migrations": [],
                "message": f"Error checking migration status: {str(e)}"
            }

    def cached_check_migration_status(
        self,
        ttl_seconds: float = DEFAULT_MIGRATION_STATUS_CACHE_TTL,
    ) -> Dict[str, Any]:
        """TTL-cached variant of ``check_migration_status`` for hot probes.

        The underlying call walks the Alembic script directory and opens a
        fresh transaction, which is expensive enough (10+ s cold, ~500 ms
        warm) to dominate the cost of high-frequency probes. Migration
        status only changes at process restart or after explicit ``alembic
        upgrade``, so caching for a short TTL is safe.

        Use this from ``/health/ready``, ``/ready``, and anywhere else that
        runs on every request. Use :meth:`check_migration_status` directly
        when you genuinely need a fresh read — operator tooling, deploy
        gates, integrity sweeps, in-process post-migration verification.

        ERROR responses are *not* cached so a transient failure (e.g. brief
        DB connectivity blip) doesn't pin /health/ready into a 503 loop for
        the TTL window. The next probe will recompute and recover quickly.
        """
        cache_key = id(self.engine)
        now = time.monotonic()
        cached = _MIGRATION_STATUS_CACHE.get(cache_key)
        if cached is not None:
            cached_at, cached_result = cached
            if (now - cached_at) < ttl_seconds:
                return cached_result

        result = self.check_migration_status()

        # Don't cache transient errors — see docstring.
        if result.get("status") != MigrationStatus.ERROR:
            _MIGRATION_STATUS_CACHE[cache_key] = (now, result)

        return result

    def check_database_connectivity(self) -> Dict[str, Any]:
        """
        Check if database is accessible and responsive.
        
        Returns:
            Dictionary with connectivity status:
            {
                "connected": bool,
                "message": str,
                "details": dict (optional)
            }
        """
        try:
            with self.engine.connect() as conn:
                result = conn.execute(text("SELECT 1"))
                result.fetchone()
            
            return {
                "connected": True,
                "message": "Database connection successful"
            }
            
        except Exception as e:
            logger.error(f"Database connectivity check failed: {e}", exc_info=True)
            return {
                "connected": False,
                "message": f"Database connection failed: {str(e)}"
            }
    
    def get_table_count(self) -> int:
        """
        Get the number of tables in the database.
        
        Returns:
            Number of tables in the public schema
        """
        try:
            return len(self.inspector.get_table_names())
        except Exception as e:
            logger.error(f"Error getting table count: {e}", exc_info=True)
            return 0
    
    def check_critical_tables(self, required_tables: list) -> Dict[str, Any]:
        """
        Check if critical tables exist in the database.
        
        Args:
            required_tables: List of table names that must exist
            
        Returns:
            Dictionary with table check results:
            {
                "all_present": bool,
                "missing_tables": list of str,
                "existing_tables": list of str,
                "message": str
            }
        """
        try:
            existing_tables = set(self.inspector.get_table_names())
            required_set = set(required_tables)
            
            missing = required_set - existing_tables
            present = required_set & existing_tables
            
            if not missing:
                return {
                    "all_present": True,
                    "missing_tables": [],
                    "existing_tables": list(present),
                    "message": f"All {len(required_tables)} critical tables are present"
                }
            else:
                return {
                    "all_present": False,
                    "missing_tables": list(missing),
                    "existing_tables": list(present),
                    "message": (
                        f"Missing {len(missing)} critical table(s): {', '.join(missing)}. "
                        f"Run 'alembic upgrade head' to create missing tables."
                    )
                }
                
        except Exception as e:
            logger.error(f"Error checking critical tables: {e}", exc_info=True)
            return {
                "all_present": False,
                "missing_tables": required_tables,
                "existing_tables": [],
                "message": f"Error checking tables: {str(e)}"
            }
    
    def perform_full_health_check(
        self,
        required_tables: Optional[list] = None,
        strict_mode: bool = False
    ) -> Dict[str, Any]:
        """
        Perform a comprehensive database health check.
        
        Args:
            required_tables: Optional list of critical tables to check
            strict_mode: If True, raise exception on any issues
            
        Returns:
            Dictionary with comprehensive health check results
            
        Raises:
            RuntimeError: If strict_mode=True and any checks fail
        """
        results = {
            "healthy": True,
            "checks": {}
        }
        
        # Check connectivity
        connectivity = self.check_database_connectivity()
        results["checks"]["connectivity"] = connectivity
        if not connectivity["connected"]:
            results["healthy"] = False
            if strict_mode:
                raise RuntimeError(connectivity["message"])
        
        # Check migration status
        migration_status = self.check_migration_status()
        results["checks"]["migrations"] = migration_status
        if migration_status["status"] != MigrationStatus.UP_TO_DATE:
            results["healthy"] = False
            if strict_mode:
                raise RuntimeError(migration_status["message"])
        
        # Check critical tables if provided
        if required_tables:
            table_check = self.check_critical_tables(required_tables)
            results["checks"]["critical_tables"] = table_check
            if not table_check["all_present"]:
                results["healthy"] = False
                if strict_mode:
                    raise RuntimeError(table_check["message"])
        
        # Add summary
        results["summary"] = self._generate_summary(results)
        
        return results
    
    def _generate_summary(self, results: Dict[str, Any]) -> str:
        """Generate a human-readable summary of health check results."""
        if results["healthy"]:
            return "[OK] Database is healthy and ready"
        
        issues = []
        checks = results.get("checks", {})
        
        if not checks.get("connectivity", {}).get("connected", True):
            issues.append("Database connection failed")
        
        migration_status = checks.get("migrations", {}).get("status")
        if migration_status == MigrationStatus.PENDING:
            pending_count = len(checks["migrations"].get("pending_migrations", []))
            issues.append(f"{pending_count} pending migration(s)")
        elif migration_status == MigrationStatus.UNINITIALIZED:
            issues.append("Database not initialized")
        
        if "critical_tables" in checks and not checks["critical_tables"].get("all_present", True):
            missing_count = len(checks["critical_tables"].get("missing_tables", []))
            issues.append(f"{missing_count} missing critical table(s)")
        
        return f"[!] Database health issues: {'; '.join(issues)}"


def check_database_health_on_startup(
    engine: Engine,
    strict_mode: bool = False,
    required_tables: Optional[list] = None
) -> bool:
    """
    Convenience function to check database health during application startup.
    
    This function performs a comprehensive health check and logs the results.
    In strict mode, it will raise an exception if any issues are found.
    
    Args:
        engine: SQLAlchemy engine instance
        strict_mode: If True, raise exception on any issues (recommended for production)
        required_tables: Optional list of critical tables to check
        
    Returns:
        True if database is healthy, False otherwise
        
    Raises:
        RuntimeError: If strict_mode=True and any checks fail
        
    Example:
        # Development (warnings only)
        check_database_health_on_startup(engine, strict_mode=False)
        
        # Production (fail fast)
        check_database_health_on_startup(engine, strict_mode=True)
    """
    health_check = DatabaseHealthCheck(engine)
    
    try:
        results = health_check.perform_full_health_check(
            required_tables=required_tables,
            strict_mode=strict_mode
        )
        
        # Log results
        if results["healthy"]:
            logger.info(results["summary"])
        else:
            logger.warning(results["summary"])
            
            # Log detailed issues
            checks = results.get("checks", {})
            
            if "migrations" in checks:
                migration_info = checks["migrations"]
                if migration_info["status"] != MigrationStatus.UP_TO_DATE:
                    logger.warning(f"  - Migrations: {migration_info['message']}")
            
            if "critical_tables" in checks:
                table_info = checks["critical_tables"]
                if not table_info["all_present"]:
                    logger.warning(f"  - Tables: {table_info['message']}")
        
        return results["healthy"]
        
    except Exception as e:
        logger.error(f"Database health check failed: {e}", exc_info=True)
        if strict_mode:
            raise
        return False

