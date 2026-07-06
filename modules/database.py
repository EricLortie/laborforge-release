# modules/database.py

import os
import logging
import shlex
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from modules.models import *  # noqa: F401
from modules.base import Base

logger = logging.getLogger(__name__)

# NO MORE load_config() - Use database only
# Get database configuration from environment or use defaults
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
ECHO = os.getenv("DATABASE_ECHO", "false").lower() == "true"


def _safe_int_env(name: str, default: int) -> int:
    """Get integer from environment variable with default fallback."""
    val = os.getenv(name, "").strip()
    if not val:
        return default
    try:
        return int(val)
    except ValueError:
        return default


# Connection pool configuration - configurable via environment variables
# These defaults are suitable for moderate load; increase for production
DB_POOL_SIZE = _safe_int_env("DATABASE_POOL_SIZE", 20)
DB_MAX_OVERFLOW = _safe_int_env("DATABASE_MAX_OVERFLOW", 40)
DB_POOL_TIMEOUT = _safe_int_env("DATABASE_POOL_TIMEOUT", 30)
DB_POOL_RECYCLE = _safe_int_env("DATABASE_POOL_RECYCLE", 3600)
DB_CONNECT_TIMEOUT = _safe_int_env("DATABASE_CONNECT_TIMEOUT", 10)
# LIFO returns most recently used connections first — better for bursty API load (SQLAlchemy 2+)
DB_POOL_USE_LIFO = os.getenv("DATABASE_POOL_USE_LIFO", "true").lower() in ("1", "true", "yes")


def get_async_db_url() -> str:
    """
    Get async database URL for asyncpg.
    
    Converts the synchronous psycopg2 URL to asyncpg format.
    
    Returns:
        Async database URL string
    """
    url = make_url(DATABASE_URL)

    if url.drivername == "postgresql+psycopg2":
        url = url.set(drivername="postgresql+asyncpg")
    elif url.drivername == "postgresql":
        url = url.set(drivername="postgresql+asyncpg")

    # asyncpg does not accept libpq's `options` query parameter. We pass
    # compatible settings through connect_args instead.
    query = dict(url.query)
    query.pop("options", None)
    return url.set(query=query).render_as_string(hide_password=False)


def get_async_connect_args() -> dict:
    """Translate sync Postgres connect args into asyncpg-compatible args."""
    url = make_url(DATABASE_URL)
    query = dict(url.query)
    options = str(query.get("options") or "").strip()

    server_settings = {}
    if options:
        for token in shlex.split(options):
            if not token.startswith("-c") or "=" not in token:
                continue
            setting = token[2:]
            key, value = setting.split("=", 1)
            server_settings[key] = value

    connect_args = {
        "timeout": DB_CONNECT_TIMEOUT,
    }
    if server_settings:
        connect_args["server_settings"] = server_settings
    return connect_args

# Create engine with database-specific parameters
if 'sqlite' in DATABASE_URL:
    # SQLite doesn't support pool_timeout, max_overflow, or connect_args
    engine = create_engine(
        DATABASE_URL,
        echo=ECHO,
        pool_pre_ping=True,
        pool_recycle=3600,
        connect_args={"check_same_thread": False}  # Allow SQLite to work with FastAPI
    )
else:
    # PostgreSQL with full connection pool configuration
    # All pool settings are configurable via DATABASE_* environment variables
    #
    # SEC-022: SSL configuration for production
    # Set DATABASE_SSLMODE to "require", "verify-ca", or "verify-full" for production
    # See: https://www.postgresql.org/docs/current/libpq-ssl.html
    db_sslmode = os.getenv("DATABASE_SSLMODE", "prefer")
    db_sslrootcert = os.getenv("DATABASE_SSLROOTCERT", "")

    # Postgres-level timeouts to prevent orphaned transactions from wedging
    # the system. Any session that sits "idle in transaction" longer than
    # this gets auto-terminated by Postgres, even if the Python worker was
    # SIGKILL'd without running rollback. This is the backstop that prevents
    # one killed worker from leaving FOR UPDATE locks pinned forever (the
    # exact mechanism that cascaded conversation-analysis into a week-long
    # outage previously).
    #
    # Coherence rule: idle_in_transaction_session_timeout MUST exceed the
    # outermost LLM request timeout, otherwise a long generation that holds
    # an open transaction gets its connection killed mid-call and surfaces
    # as "Can't reconnect until invalid transaction is rolled back". The
    # LLM ceiling is 900s (see modules/providers/litellm_unified.py
    # LLM_REQUEST_TIMEOUT_SECONDS); the idle-tx ceiling here is 1200s with
    # headroom for two back-to-back stages within a single tx.
    #
    # - idle_in_transaction_session_timeout: 1200s — exceeds the LLM
    #   request ceiling so legitimate long-running model calls don't trip
    #   it; still fatal to truly orphaned transactions.
    # - statement_timeout: 600s — no single query should run this long.
    #   Stays a runaway-plan backstop, not an LLM-call gate.
    # - lock_timeout: 10s — waiting-for-lock beyond 10s is always pathological
    #   in this codebase; fail fast and let the caller decide.
    _pg_options = (
        "-c idle_in_transaction_session_timeout=1200000 "  # 1200s — must exceed LLM_REQUEST_TIMEOUT_SECONDS
        "-c statement_timeout=600000 "                     # 600s — runaway-query backstop only
        "-c lock_timeout=10000"                            # 10s — waiting-for-lock beyond this is pathological
    )

    # connect_args["options"] OVERRIDES the URL's ?options= query parameter in
    # psycopg2, so any options carried by DATABASE_URL itself (e.g. the test
    # harness's -csearch_path=<isolated schema>) would be silently dropped.
    # Merge them in front of ours instead.
    _url_options = str(dict(make_url(DATABASE_URL).query).get("options") or "").strip()
    if _url_options:
        _pg_options = f"{_url_options} {_pg_options}"

    connect_args = {
        "connect_timeout": DB_CONNECT_TIMEOUT,  # DATABASE_CONNECT_TIMEOUT (default: 10)
        "application_name": "laborforge_api",   # Identify connections in PostgreSQL
        "sslmode": db_sslmode,                  # DATABASE_SSLMODE (default: prefer)
        "options": _pg_options,
    }

    # Add SSL root cert if specified (for verify-ca or verify-full modes)
    if db_sslrootcert:
        connect_args["sslrootcert"] = db_sslrootcert

    engine = create_engine(
        DATABASE_URL,
        echo=ECHO,
        # Connection pool configuration to prevent connection drops
        pool_size=DB_POOL_SIZE,          # DATABASE_POOL_SIZE (default: 20)
        max_overflow=DB_MAX_OVERFLOW,    # DATABASE_MAX_OVERFLOW (default: 40)
        pool_pre_ping=True,              # Validate connections before use
        pool_recycle=DB_POOL_RECYCLE,    # DATABASE_POOL_RECYCLE (default: 3600)
        pool_timeout=DB_POOL_TIMEOUT,    # DATABASE_POOL_TIMEOUT (default: 30)
        connect_args=connect_args,
        pool_use_lifo=DB_POOL_USE_LIFO,
    )

    if db_sslmode in ("require", "verify-ca", "verify-full"):
        logger.info(f"Database SSL enabled: sslmode={db_sslmode}")
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# =============================================================================
# ADMIN engine — for operations that need BYPASSRLS (migrations, seeders,
# cross-tenant reconciliation, GDPR purges, background jobs that span
# ecosystems).  Connects under the laborforge_admin role when available.
#
# Fallback: if ADMIN_DATABASE_URL is unset, reuses DATABASE_URL. This keeps
# local development simple (one URL) but production deployments should set
# ADMIN_DATABASE_URL to a BYPASSRLS role so RLS enforcement is meaningful.
# =============================================================================
ADMIN_DATABASE_URL = os.getenv("ADMIN_DATABASE_URL") or DATABASE_URL

if ADMIN_DATABASE_URL == DATABASE_URL:
    # Same URL: share the engine. Avoids holding two pools against the same role.
    admin_engine = engine
    logger.debug(
        "Admin DB engine shares app engine (ADMIN_DATABASE_URL unset). "
        "For RLS isolation, set ADMIN_DATABASE_URL to a BYPASSRLS role."
    )
else:
    _admin_connect_args = dict(connect_args) if 'connect_args' in locals() else {}
    _admin_connect_args["application_name"] = "laborforge_admin"
    admin_engine = create_engine(
        ADMIN_DATABASE_URL,
        echo=ECHO,
        pool_size=max(2, DB_POOL_SIZE // 4),       # Admin path is lower-traffic
        max_overflow=max(2, DB_MAX_OVERFLOW // 4),
        pool_pre_ping=True,
        pool_recycle=DB_POOL_RECYCLE,
        pool_timeout=DB_POOL_TIMEOUT,
        connect_args=_admin_connect_args,
        pool_use_lifo=DB_POOL_USE_LIFO,
    )
    logger.info("Admin DB engine created (separate from app engine).")

AdminSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=admin_engine)

# Async engine and session factory for async operations (lazy-loaded)
_async_engine = None
_async_session_local = None

def get_async_engine():
    """
    Get or create async engine (lazy-loaded).
    
    For Celery workers using asyncio.run(), uses NullPool to avoid 
    "Future attached to different loop" errors.
    
    Returns:
        AsyncEngine instance
    """
    from sqlalchemy.pool import NullPool
    import sys
    
    global _async_engine
    if _async_engine is None:
        # Detect if running in Celery worker context
        is_celery_worker = 'celery' in sys.argv[0] and 'worker' in sys.argv
        is_test_mode = os.getenv("TEST_MODE", "").lower() == "true"
        
        if is_celery_worker or is_test_mode:
            # NullPool: No connection pooling for Celery workers
            # and pytest's per-test event loops.
            _async_engine = create_async_engine(
                get_async_db_url(),
                echo=ECHO,
                poolclass=NullPool,  # No pooling for workers
                pool_pre_ping=True,
                connect_args=get_async_connect_args(),
            )
        else:
            # Standard pooling for long-running async processes (API server)
            # Uses same pool configuration as sync engine
            _async_engine = create_async_engine(
                get_async_db_url(),
                echo=ECHO,
                pool_size=DB_POOL_SIZE,
                max_overflow=DB_MAX_OVERFLOW,
                pool_pre_ping=True,
                pool_recycle=DB_POOL_RECYCLE,
                pool_timeout=DB_POOL_TIMEOUT,
                connect_args=get_async_connect_args(),
                pool_use_lifo=DB_POOL_USE_LIFO,
            )
    return _async_engine

def get_async_session_local():
    """
    Get async session factory for async operations (lazy-loaded).
    
    Returns:
        async_sessionmaker instance
    """
    global _async_session_local
    if _async_session_local is None:
        engine = get_async_engine()
        _async_session_local = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False
        )
    return _async_session_local

async def get_async_db_session():
    """
    Async context manager for database sessions.
    
    Usage:
        async for db in get_async_db_session():
            # Use db session
            result = await db.execute(...)
    
    Yields:
        AsyncSession: Database session
    """
    session_factory = get_async_session_local()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

#  Paths 

# Where the application SQLite DB lives
APP_DB_PATH = os.getenv(
    "APP_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "app.db"),
)

# Where the RLHF-signals SQLite DB (or file) lives
SIGNALS_PATH = os.getenv(
    "SIGNALS_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "rlhf_signals.db"),
)


def get_db():
    """
    Default DB session — connects as `laborforge_app` in production.

    Row-Level Security policies apply: a request without tenant context (no
    `app.ecosystem_id` session variable set via RLSMiddleware or
    rls_ecosystem_context) sees zero memory rows — fail-closed.

    For operations that legitimately need cross-tenant visibility (migrations,
    seeders, reconciliation), use `get_admin_db()` instead.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_session():
    """Get a database session for use in non-FastAPI contexts.

    Usage patterns:
    1. With Depends() in FastAPI: db = Depends(get_db_session)
    2. With next() in non-FastAPI: db = next(get_db_session()); try: ... finally: db.close()
    3. As context manager: with contextlib.contextmanager(get_db_session)() as db:
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_admin_db():
    """
    Admin/BYPASSRLS DB session — for operations that span tenants.

    Uses `laborforge_admin` in production (grants BYPASSRLS, so RLS policies
    are ignored). When ADMIN_DATABASE_URL is unset, falls back to the same
    engine as `get_db()`.

    Use this when your code path NEEDS cross-tenant visibility:
      - Alembic migrations (CREATE TABLE, CREATE POLICY)
      - Seeders (create ecosystems + agents across tenants)
      - Cross-tenant reconciliation (model cost aggregation, provider sync)
      - GDPR purges (modules/services/memory_purge_service.py)
      - Background distill / reindex jobs

    Do NOT use this for user-request-scoped code paths; that defeats RLS.
    """
    db = AdminSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_admin_db_session():
    """Admin session helper for non-FastAPI contexts. See `get_admin_db`."""
    db = AdminSessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def safe_session():
    """
    SessionLocal context manager that rolls back before closing.

    Use this in Celery tasks, background jobs, and any code path with
    retry semantics. ``Session.close()`` alone releases the underlying
    connection back to the pool, but if the session's transaction is in
    a *failed-flush* state (e.g., a constraint violation, a connection
    drop, or any exception that escaped before ``commit()`` /
    ``rollback()``), the connection is returned poisoned. The next
    code path that checks the same connection out of the pool then
    fails immediately with::

        sqlalchemy.exc.PendingRollbackError: Can't reconnect until
        invalid transaction is rolled back. Please rollback() fully
        before proceeding

    In a prefork Celery worker pool with retries on a 30s countdown,
    a single poisoned connection cascades across the entire pool in
    seconds — that's the failure mode that wedged the
    ``check_and_execute_due_tasks`` dispatcher in the 2026-05-11
    investigation. ``Session.rollback()`` is a safe no-op on a clean
    session, so calling it unconditionally before close prevents the
    cascade without changing behavior on the happy path.

    Usage::

        with safe_session() as db:
            do_work(db)

    Prefer this over the manual ``db = SessionLocal(); try: ... finally:
    db.close()`` pattern in any code that may raise mid-flush. For
    FastAPI dependency injection, ``get_db`` is still appropriate
    because FastAPI doesn't share connections across requests the way
    Celery shares them across task executions, but you can use
    ``safe_session`` here too if you want defense-in-depth.

    See ``modules/tasks/base.py:DatabaseTask.after_return`` for the
    same pattern applied to the Celery base class — that handles
    tasks that use ``self.db`` rather than a local SessionLocal().
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            db.rollback()
        except Exception:
            # Rollback is best-effort. If the underlying connection is
            # already invalidated, close() will still release it and the
            # next pool checkout creates a fresh connection.
            pass
        db.close()


@contextmanager
def safe_admin_session():
    """
    AdminSessionLocal context manager that rolls back before closing.

    Same rollback-before-close protection as ``safe_session`` but uses
    the admin (BYPASSRLS) engine. See ``get_admin_db`` for when this
    is appropriate.
    """
    db = AdminSessionLocal()
    try:
        yield db
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


def get_database_url():
    """Get database URL from configuration."""
    # NO MORE load_config() - Use database only
    from modules.cascading_config import CascadingConfigManager
    
    try:
        config_manager = CascadingConfigManager()
        system_settings = config_manager.get_all_settings_for_ecosystem(1)
        
        if "error" in system_settings:
            # Fallback to environment variable
            return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
        
        return system_settings.get("database", {}).get("url") or os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
        
    except Exception as e:
        logger.warning(f"Failed to load database config from database: {e}")
        # Fallback to environment variable
        return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")