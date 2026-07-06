"""
LangGraph Checkpointer Singleton

Provides a singleton instance of AsyncPostgresSaver for checkpointing
all conversation graphs to the application's PostgreSQL database.

Uses AsyncPostgresSaver to support async graph execution (astream, ainvoke).
"""

import asyncio
import logging
import os
import threading
from typing import Any, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

logger = logging.getLogger(__name__)


# Per-THREAD checkpointer state.
#
# Celery workers run with ``--pool=threads`` (see modules/celery_app.py), so up
# to ``concurrency`` agent turns execute at once, each in its own thread calling
# ``asyncio.run()`` — i.e. its own event loop. LangGraph's AsyncPostgresSaver
# holds an ``asyncio.Lock`` bound to whichever loop created it; when a second
# thread's loop reuses a process-global saver, LangGraph raises
# "<asyncio.locks.Lock ...> is bound to a different event loop" and the agent
# turn dies (surfaced to the user as an ``[ERROR]`` message). Isolating the
# checkpointer per thread removes the cross-thread sharing; the per-loop rebind
# in ``setup_checkpointer`` still handles sequential ``asyncio.run()`` loops
# *within* one thread. Mirrors the thread-local DB Session fix in
# ``tasks/base.py`` and honours the "no shared mutable task state" contract the
# ``celery_app.py`` threads pool relies on.
class _CheckpointerState:
    __slots__ = ("checkpointer", "context", "pool", "connection_string", "loop")

    def __init__(self) -> None:
        self.checkpointer: Optional[AsyncPostgresSaver] = None
        self.context: Any = None
        self.pool: Any = None  # AsyncConnectionPool when using pooled runtime
        self.connection_string: Optional[str] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None


_tls = threading.local()


def _state() -> "_CheckpointerState":
    """Return the calling thread's checkpointer state (created on first use)."""
    st = getattr(_tls, "state", None)
    if st is None:
        st = _CheckpointerState()
        _tls.state = st
    return st


class _LangGraphCheckpointSchemaMismatch(RuntimeError):
    pass


def _resolve_checkpointer_conn_str() -> str:
    """
    Pick the right DB URL for the LangGraph checkpointer.

    The checkpointer owns its own tables (``checkpoints``, ``checkpoint_writes``,
    ``checkpoint_blobs``, ``checkpoint_migrations``) and runs ``CREATE TABLE`` +
    its own internal migrations at ``saver.setup()`` time.

    The platform's RLS isolation lives on business tables via the
    ``laborforge_app`` role. That role DELIBERATELY lacks ``CREATE`` on
    ``public`` (see ``docker/initdb/01-rls-roles.sh`` and alembic
    ``a1c7r8e5f9d2_ensure_rls_roles_exist``). Running checkpointer DDL under
    it fails with ``permission denied for schema public``.

    LangGraph checkpoints are tenant-scoped at the ``thread_id`` (conversation)
    level, not via row-level security — so using the admin role for BOTH DDL
    and runtime reads is correct. The admin role has BYPASSRLS, which is
    appropriate for infrastructure state like checkpoint rows.

    Preference order:
        1. ``LANGGRAPH_CHECKPOINTER_DATABASE_URL`` — explicit override.
        2. ``ADMIN_DATABASE_URL`` — the BYPASSRLS admin role.
        3. ``DATABASE_URL`` — last-resort fallback. Will fail at ``setup()``
           if the app role lacks ``CREATE`` on schema public; logs a warning
           so this mis-configuration is obvious.
    """
    for env in ("LANGGRAPH_CHECKPOINTER_DATABASE_URL", "ADMIN_DATABASE_URL"):
        url = os.getenv(env)
        if url:
            return _normalize_psycopg_url(url)

    fallback = os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/laborforge",
    )
    logger.warning(
        "LangGraph checkpointer: neither LANGGRAPH_CHECKPOINTER_DATABASE_URL "
        "nor ADMIN_DATABASE_URL set; falling back to DATABASE_URL. "
        "The app role cannot CREATE on schema public, so setup() will fail "
        "unless DATABASE_URL points at a role with schema DDL privilege."
    )
    return _normalize_psycopg_url(fallback)


def _normalize_psycopg_url(url: str) -> str:
    """Strip the SQLAlchemy driver suffix — psycopg3 wants a plain libpq URL."""
    if "+psycopg2" in url:
        return url.replace("+psycopg2", "")
    if "+psycopg" in url:
        return url.replace("+psycopg", "")
    return url


def _enrich_conn_str_for_checkpointer(conn_str: str) -> str:
    """
    Add libpq TCP keepalive parameters when missing.

    LangGraph's historical ``from_conn_string`` path used one long-lived ``AsyncConnection``.
    Docker / Postgres often closes quiet TCP sessions; keepalives reduce surprise disconnects
    during long LLM waits. Still compatible with pooled mode below.
    """
    try:
        parsed = urlparse(conn_str)
        q = dict(parse_qsl(parsed.query, keep_blank_values=True))
        q.setdefault("keepalives", "1")
        q.setdefault("keepalives_idle", "30")
        q.setdefault("keepalives_interval", "10")
        q.setdefault("keepalives_count", "3")
        return urlunparse(parsed._replace(query=urlencode(q)))
    except Exception:
        return conn_str


async def _langgraph_checkpointer_pool_check(conn: Any) -> None:
    """
    psycopg_pool ``check`` callback: prove the socket is alive before LangGraph checkpoint I/O.

    Without this, a connection that Postgres or Docker networking already closed can still
    sit in the pool until ``aget_tuple`` runs, surfacing as
    ``OperationalError: consuming input failed: server closed the connection unexpectedly``.
    A cheap ``SELECT 1`` forces dead sessions to fail here so the pool opens a fresh one.
    """
    await conn.execute("SELECT 1")


async def open_pooled_checkpointer(conn_str: Optional[str] = None) -> Tuple[AsyncPostgresSaver, Any]:
    """
    Construct an ``AsyncPostgresSaver`` backed by a psycopg ``AsyncConnectionPool``.

    ``AsyncPostgresSaver.from_conn_string`` keeps a *single* connection for the whole
    process; after idle periods or DB maintenance that socket dies and checkpoint reads
    fail with ``OperationalError: server closed the connection unexpectedly``. The pool
    checks out connections per operation and retires them via ``max_idle`` / ``max_lifetime``.
    """
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    raw = conn_str or _resolve_checkpointer_conn_str()
    database_url = _enrich_conn_str_for_checkpointer(_normalize_psycopg_url(raw))

    pool = AsyncConnectionPool(
        conninfo=database_url,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
        check=_langgraph_checkpointer_pool_check,
        min_size=int(os.getenv("LANGGRAPH_CHECKPOINTER_POOL_MIN", "1")),
        max_size=int(os.getenv("LANGGRAPH_CHECKPOINTER_POOL_MAX", "32")),
        timeout=float(os.getenv("LANGGRAPH_CHECKPOINTER_POOL_TIMEOUT", "120")),
        max_idle=float(os.getenv("LANGGRAPH_CHECKPOINTER_POOL_MAX_IDLE", "90")),
        max_lifetime=float(os.getenv("LANGGRAPH_CHECKPOINTER_POOL_MAX_LIFETIME", "1800")),
        open=False,
    )
    await pool.open()
    saver = AsyncPostgresSaver(conn=pool)
    return saver, pool


async def bootstrap_langgraph_checkpointer_schema(conn_str: Optional[str] = None) -> None:
    """
    Bootstrap LangGraph's internal Postgres checkpointer schema.

    Why this exists:
    - LangGraph manages its own checkpoint tables via internal migrations.
    - Those tables are NOT part of our Alembic migrations.
    - In this repo (pre-launch, frequent wipes), we want the database to be created/reset
      with the correct checkpointer schema "from the jump", so runtime code does not need
      to self-heal or carry fallback logic.

    This function is intended to be called by reset/seeding tooling (not hot paths).
    It is allowed to perform DDL and, if needed, destructively reset LangGraph checkpoint
    tables because they store runtime state, not business data.
    """
    # Resolve the right DB URL. The checkpointer owns its own tables and
    # needs CREATE privilege — so prefer ADMIN_DATABASE_URL over the
    # RLS-restricted app DATABASE_URL. See _resolve_checkpointer_conn_str
    # for the full preference chain.
    database_url = _normalize_psycopg_url(conn_str) if conn_str else _resolve_checkpointer_conn_str()

    from modules.utils.postgres_advisory_lock import postgres_advisory_lock

    import asyncio
    import time

    started = time.monotonic()

    # Use a fresh context for bootstrap so this doesn't depend on global singleton state.
    ctx = AsyncPostgresSaver.from_conn_string(database_url)
    logger.info("LangGraph bootstrap: entering AsyncPostgresSaver context")
    saver = await asyncio.wait_for(ctx.__aenter__(), timeout=30)
    try:
        for attempt in range(2):
            logger.info("LangGraph bootstrap: attempt=%s acquiring advisory lock", attempt + 1)
            async with postgres_advisory_lock(
                conn_str=database_url,
                lock_name="laborforge_langgraph_checkpointer_setup",
                timeout_s=60,
            ):
                logger.info("LangGraph bootstrap: attempt=%s running saver.setup()", attempt + 1)
                # NOTE:
                # On a fresh Postgres volume (common during resets), LangGraph's internal
                # migrations can occasionally take >120s on Windows/Docker Desktop due to IO.
                # We keep a hard timeout to prevent hangs, but allow more time to avoid
                # cancelling mid-migration during normal resets.
                # Keep this short: reset should never “work for minutes then fail”.
                # The reset tooling runs this with its own timeout and prints DB heartbeats.
                try:
                    await asyncio.wait_for(saver.setup(), timeout=60)
                    logger.info("LangGraph bootstrap: attempt=%s saver.setup() complete", attempt + 1)
                except Exception as e:
                    # LangGraph can throw "duplicate checkpoint_migrations_pkey" if setup is retried
                    # after partial completion or multiple processes race on internal migrations.
                    # Treat as non-fatal and proceed to schema verification below.
                    from modules.utils.postgres_advisory_lock import is_checkpointer_duplicate_migration_error

                    if is_checkpointer_duplicate_migration_error(e):
                        logger.warning(
                            "LangGraph bootstrap: attempt=%s saver.setup() hit duplicate migration key; "
                            "continuing to schema verification",
                            attempt + 1,
                        )
                    else:
                        raise

            logger.info("LangGraph bootstrap: verifying schema (checkpoint_writes.task_path)")
            if await asyncio.wait_for(_langgraph_checkpoint_schema_has_task_path(database_url), timeout=10):
                logger.info("LangGraph checkpointer schema bootstrapped successfully")
                logger.info("LangGraph bootstrap: total_s=%.2f", time.monotonic() - started)
                return

            # Pre-launch / wipe-heavy dev: reset and retry once.
            logger.warning(
                "LangGraph checkpointer schema mismatch after setup; resetting checkpoint tables and retrying"
            )
            logger.info("LangGraph bootstrap: dropping checkpoint tables")
            await asyncio.wait_for(_drop_langgraph_checkpoint_tables(database_url), timeout=30)

            if attempt >= 1:
                raise _LangGraphCheckpointSchemaMismatch(
                    "LangGraph checkpointer schema mismatch: checkpoint_writes.task_path is missing after bootstrap"
                )
    finally:
        logger.info("LangGraph bootstrap: exiting AsyncPostgresSaver context")
        try:
            await asyncio.wait_for(ctx.__aexit__(None, None, None), timeout=30)
        except Exception as e:
            logger.warning("LangGraph bootstrap: ctx.__aexit__ failed: %s", e)


async def _langgraph_checkpoint_schema_has_task_path(conn_str: str) -> bool:
    """
    Verify the LangGraph checkpointer schema matches what the runtime expects.

    This is intentionally strict: if the schema is wrong, agent execution should not proceed,
    and (since we're pre-launch) we can safely reset the LangGraph checkpoint tables.
    """
    import psycopg  # psycopg3

    conn = await psycopg.AsyncConnection.connect(conn_str)  # type: ignore[attr-defined]
    try:
        try:
            conn.autocommit = True  # type: ignore[attr-defined]
        except Exception:
            pass

        row = await conn.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = 'public' "
            "AND table_name = 'checkpoint_writes' "
            "AND column_name = 'task_path'"
        )
        return (await row.fetchone()) is not None
    finally:
        await conn.close()


async def _drop_langgraph_checkpoint_tables(conn_str: str) -> None:
    """
    Destructively reset LangGraph checkpoint tables.

    This is acceptable pre-launch because these tables store runtime checkpoint state,
    not business data. A mismatch here causes broken agent/task execution.
    """
    import psycopg  # psycopg3

    conn = await psycopg.AsyncConnection.connect(conn_str)  # type: ignore[attr-defined]
    try:
        try:
            conn.autocommit = True  # type: ignore[attr-defined]
        except Exception:
            pass

        await conn.execute(
            "DROP TABLE IF EXISTS "
            "checkpoint_writes, checkpoints, checkpoint_blobs, checkpoint_migrations "
            "CASCADE"
        )
    finally:
        await conn.close()


def checkpointer_saver_backend_is_closed(saver: Any) -> bool:
    """
    Return True if the saver's database backend is definitely closed and should be recycled.

    ``AsyncPostgresSaver`` may use either a raw ``AsyncConnection`` (historical
    ``from_conn_string`` path) or an ``AsyncConnectionPool`` (``open_pooled_checkpointer``)
    as ``saver.conn``. For a pool, only a fully closed pool is treated as unusable; idle
    TCP drops are handled by checking out fresh connections from the pool.
    """
    conn = getattr(saver, "conn", None)
    if conn is None:
        return True
    try:
        from psycopg_pool import AsyncConnectionPool
    except ImportError:  # pragma: no cover
        AsyncConnectionPool = ()  # type: ignore[misc, assignment]

    if isinstance(conn, AsyncConnectionPool):
        return bool(conn.closed)

    closed = getattr(conn, "closed", None)
    if closed is None:
        return False
    return bool(closed)


def get_checkpointer() -> AsyncPostgresSaver:
    """
    Get the global AsyncPostgresSaver instance.
    
    This checkpointer is used by all conversation graphs to persist
    state, enabling conversation history, time-travel debugging, and
    durable execution.
    
    Uses AsyncPostgresSaver to support async graph operations (astream, ainvoke).
    
    Note: Must call setup_checkpointer() from an async context before first use.
    
    Returns:
        AsyncPostgresSaver instance connected to application database
    """
    st = _state()
    if st.checkpointer is None:
        raise RuntimeError(
            "Checkpointer not initialized. Call setup_checkpointer() from an async context first."
        )

    return st.checkpointer


async def setup_checkpointer(max_retries: int = 3, base_delay: float = 1.0):
    """
    Setup checkpointer database tables and enter the async context manager.
    
    Must be called from an async context before first use.
    Creates the checkpoints, checkpoint_writes, and checkpoint_blobs tables.
    
    Uses a psycopg ``AsyncConnectionPool`` (not ``from_conn_string``'s single connection)
    so checkpoint traffic survives idle TCP drops and concurrent turns safely.
    
    Includes retry with exponential backoff for transient database issues.
    
    Args:
        max_retries: Maximum number of retry attempts (default: 3)
        base_delay: Base delay in seconds for exponential backoff (default: 1.0)
    """
    st = _state()

    if st.checkpointer is not None:
        current_loop = asyncio.get_running_loop()
        if st.loop is current_loop:
            logger.debug("Checkpointer already initialized for current event loop")
            return
        logger.warning(
            "LangGraph checkpointer event loop changed; recycling before graph execution"
        )
        await reset_checkpointer()
    
    # Resolve the right DB URL. Same reasoning as
    # bootstrap_langgraph_checkpointer_schema: LangGraph owns its tables and
    # needs CREATE privilege, which the RLS-restricted app role deliberately
    # lacks. Prefer ADMIN_DATABASE_URL; see _resolve_checkpointer_conn_str
    # for the full preference chain.
    st.connection_string = _resolve_checkpointer_conn_str()
    database_url = st.connection_string
    
    logger.info(f"Initializing LangGraph async checkpointer with database: {database_url.split('@')[1] if '@' in database_url else 'unknown'}")

    last_error = None
    for attempt in range(max_retries):
        try:
            # Runtime init:
            # - LangGraph checkpoint tables are library-managed (not Alembic).
            # - We perform an idempotent `setup()` here under an advisory lock to ensure the
            #   application starts in a usable state even after frequent wipes/resets.
            # - We still verify schema strictly and fail fast if it's mismatched.
            st.context = None
            st.checkpointer, st.pool = await open_pooled_checkpointer(st.connection_string)

            try:
                from modules.utils.postgres_advisory_lock import (
                    is_checkpointer_duplicate_type_error,
                    postgres_advisory_lock,
                )

                async with postgres_advisory_lock(
                    conn_str=st.connection_string,
                    lock_name="laborforge_langgraph_checkpointer_setup",
                    timeout_s=60,
                ):
                    try:
                        await asyncio.wait_for(st.checkpointer.setup(), timeout=60)
                    except Exception as e:
                        # Safety net: tolerate the known DDL race error; otherwise propagate.
                        from modules.utils.postgres_advisory_lock import is_checkpointer_duplicate_migration_error

                        if is_checkpointer_duplicate_type_error(e) or is_checkpointer_duplicate_migration_error(e):
                            logger.info(
                                "LangGraph checkpointer setup hit known setup race; continuing"
                            )
                        else:
                            raise

                if not await _langgraph_checkpoint_schema_has_task_path(st.connection_string):
                    raise _LangGraphCheckpointSchemaMismatch(
                        "LangGraph checkpointer schema mismatch: checkpoint_writes.task_path is missing. "
                        "LangGraph setup ran but schema is still mismatched."
                    )
                st.loop = asyncio.get_running_loop()
                logger.info("LangGraph checkpointer ready (schema verified)")
                return  # Success - exit retry loop
                
            except Exception:
                # Never leave a partially-initialized global checkpointer around.
                await close_checkpointer()
                raise
                
        except Exception as e:
            last_error = e
            
            # Check if this is a transient error worth retrying
            error_str = str(e).lower()
            is_transient = any(keyword in error_str for keyword in [
                "connection refused", "connection reset", "timeout", 
                "connection timed out", "temporary failure", "too many connections",
                "connection pool exhausted", "cannot connect"
            ])
            
            if not is_transient:
                # Non-transient error (schema mismatch, auth error, etc.) - fail fast
                logger.error(f"Checkpointer setup failed with non-transient error: {e}")
                raise
            
            if attempt < max_retries - 1:
                # Calculate backoff delay: base_delay * 2^attempt (1s, 2s, 4s, ...)
                delay = base_delay * (2 ** attempt)
                logger.warning(
                    f"Checkpointer setup failed (attempt {attempt + 1}/{max_retries}): {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                await asyncio.sleep(delay)
            else:
                logger.error(
                    f"Checkpointer setup failed after {max_retries} attempts. Last error: {e}"
                )
    
    # All retries exhausted
    if last_error:
        raise RuntimeError(
            f"LangGraph checkpointer initialization failed after {max_retries} attempts. "
            f"Last error: {last_error}"
        ) from last_error


async def close_checkpointer():
    """
    Close the global checkpointer connection pool.
    
    This should be called on application shutdown.
    Exits the async context manager properly.
    """
    st = _state()

    if st.pool is not None:
        try:
            await st.pool.close()
            logger.info("LangGraph checkpointer pool closed successfully")
        except Exception as e:
            logger.warning("Error closing LangGraph checkpointer pool: %s", e)
        finally:
            st.pool = None
            st.checkpointer = None

    if st.context is not None and st.checkpointer is not None:
        try:
            # Exit the context manager
            await st.context.__aexit__(None, None, None)
            logger.info("LangGraph checkpointer connection closed successfully")
        except Exception as e:
            logger.warning(f"Error closing checkpointer: {e}")
        finally:
            st.checkpointer = None
            st.context = None
    st.connection_string = None
    st.loop = None


async def reset_checkpointer():
    """
    Reset the checkpointer instance.
    
    Useful for testing or reconfiguration.
    """
    await close_checkpointer()
    st = _state()
    st.checkpointer = None
    st.context = None
    st.pool = None
    st.connection_string = None
    st.loop = None


