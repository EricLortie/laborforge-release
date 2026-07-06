"""
Base Celery task classes with database session management and logging context.

This ensures proper cleanup of database connections in worker processes
and automatic propagation of relational IDs (ecosystem_id, agent_id, etc.)
to all log entries created during task execution.

Logging Context Integration:
- Tasks automatically set LoggingContext based on kwargs (ecosystem_id, agent_id, etc.)
- All logs within task execution include these relational IDs
- Distributed tracing is integrated via trace_id/span_id propagation
"""
import random
import threading
from typing import Any, Optional, Dict
from contextvars import ContextVar

from celery import Task
from modules.database import SessionLocal, get_async_session_local
import logging
import asyncio

logger = logging.getLogger(__name__)

# Context variable to track current task context for signal handlers
_current_task_context: ContextVar[Optional[Dict[str, Any]]] = ContextVar(
    'celery_task_context', default=None
)


def get_current_task_context() -> Optional[Dict[str, Any]]:
    """Get the current task's logging context (for use in signal handlers)."""
    return _current_task_context.get()


def _extract_context_from_kwargs(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract logging context fields from task kwargs.

    Looks for common relational ID fields that should be propagated to logs.
    """
    context = {}

    # Common relational ID fields that tasks receive
    context_fields = [
        'ecosystem_id',
        'agent_id',
        'user_id',
        'conversation_id',
        'workflow_id',
        'task_id',  # LaborForge Task ID (not Celery task_id)
        'content_id',
        'document_id',
    ]

    for field in context_fields:
        if field in kwargs and kwargs[field] is not None:
            context[field] = kwargs[field]

    return context


def acquire_task_lock(task_name: str, lock_suffix: str = "", ttl: int = 300) -> tuple[bool, str]:
    """
    Acquire a distributed lock for a task.

    Args:
        task_name: Name of the task (used as lock key prefix)
        lock_suffix: Optional suffix for lock key (e.g., ecosystem_id)
        ttl: Lock TTL in seconds (default 5 minutes)

    Returns:
        tuple: (acquired: bool, lock_key: str)
    """
    try:
        from modules.cache_manager import cache_manager

        lock_key = f"task_lock:{task_name}"
        if lock_suffix:
            lock_key = f"{lock_key}:{lock_suffix}"

        # Use SET with NX and EX for atomic lock acquisition
        acquired = cache_manager.redis_client.set(lock_key, "1", nx=True, ex=ttl)
        return bool(acquired), lock_key
    except Exception as e:
        logger.warning(f"Failed to acquire task lock for {task_name}: {e}")
        return False, ""


def release_task_lock(lock_key: str) -> bool:
    """
    Release a distributed lock.

    Args:
        lock_key: The lock key to release

    Returns:
        bool: True if released successfully
    """
    if not lock_key:
        return False

    try:
        from modules.cache_manager import cache_manager
        cache_manager.redis_client.delete(lock_key)
        return True
    except Exception as e:
        logger.warning(f"Failed to release task lock {lock_key}: {e}")
        return False


class DatabaseTask(Task):
    """
    Base task class that provides a database session and automatic logging context.

    Features:
    - Automatically creates and cleans up database sessions for each task
    - Automatically sets LoggingContext from task kwargs (ecosystem_id, agent_id, etc.)
    - Integrates with distributed tracing (trace_id, span_id)
    - Propagates context to all logs during task execution

    Usage:
        @celery_app.task(base=DatabaseTask, bind=True)
        def my_task(self, content_id, ecosystem_id):
            # All logs automatically include ecosystem_id
            logger.info("Processing content")  # Has ecosystem_id in LogEntry
            # Use get_system_user() helper for system user lookup
            from modules.constants import get_system_user
            user = get_system_user(self.db)
            ...
    """
    # Per-invocation state is THREAD-LOCAL, never stored on the (singleton) task
    # instance. Celery reuses ONE instance per task across all invocations; with
    # thread-pool workers (prefork->threads, #1337) concurrent threads share that
    # instance, so storing the DB session / logging context / trace span on
    # `self` shares them across threads. SQLAlchemy Sessions are NOT thread-safe,
    # so concurrent use corrupts the session ("This session is in 'prepared'
    # state; no further SQL can be emitted" cascaded across tasks under reset
    # convergence — one error even surfaced as an agent's chat reply). A
    # thread-local gives each worker thread its own session + context;
    # after_return resets it so a reused pool thread starts clean.
    _tls = threading.local()

    # Retry policy defaults (can be overridden per task via decorator args).
    # These apply only when callers do `raise self.retry(...)` without specifying
    # `countdown` or `eta`.
    retry_backoff_max_seconds: int = 1800  # 30 minutes cap
    retry_jitter_ratio: float = 0.2  # +/-20%

    def __call__(self, *args, **kwargs):
        """
        Override __call__ to set up logging context before task execution.
        """
        tls = self._tls

        # Extract context from kwargs
        tls.logging_context_dict = _extract_context_from_kwargs(kwargs)

        # Add Celery task metadata
        if self.request:
            tls.logging_context_dict['celery_task_id'] = self.request.id
            tls.logging_context_dict['celery_task_name'] = self.name

        # Store in context var for signal handlers
        tls.context_token = _current_task_context.set(tls.logging_context_dict)

        # Set up LoggingContext
        try:
            from modules.log_handlers.database_handler import LoggingContext

            tls.logging_context = LoggingContext(
                ecosystem_id=tls.logging_context_dict.get('ecosystem_id'),
                agent_id=tls.logging_context_dict.get('agent_id'),
                user_id=tls.logging_context_dict.get('user_id'),
                conversation_id=tls.logging_context_dict.get('conversation_id'),
                workflow_id=str(tls.logging_context_dict.get('workflow_id'))
                if tls.logging_context_dict.get('workflow_id') else None,
                task_id=str(tls.logging_context_dict.get('task_id'))
                if tls.logging_context_dict.get('task_id') else None,
            )
            tls.logging_context.__enter__()
        except Exception as e:
            logger.debug(f"Could not set up LoggingContext for task {self.name}: {e}")
            tls.logging_context = None

        # Set up distributed tracing span
        try:
            from modules.log_handlers.tracing import create_span

            tls.trace_span = create_span(
                operation_name=f"celery:{self.name}",
                attributes={
                    'celery.task_id': self.request.id if self.request else None,
                    'celery.task_name': self.name,
                    **{k: v for k, v in tls.logging_context_dict.items()
                       if k not in ('celery_task_id', 'celery_task_name')}
                }
            )
            tls.trace_span.__enter__()
        except Exception as e:
            logger.debug(f"Could not set up tracing span for task {self.name}: {e}")
            tls.trace_span = None

        try:
            result = super().__call__(*args, **kwargs)
            # Celery's Task.__call__ returns whatever run() returns. For an
            # `async def` task that's an UN-AWAITED coroutine, which Celery then
            # fails to serialize ("Object of type coroutine is not JSON
            # serializable"). Run it to completion here so async tasks on this
            # base actually execute. Sync tasks return a plain value and pass
            # through unchanged (guarded by iscoroutine).
            if asyncio.iscoroutine(result):
                result = asyncio.run(result)
            return result
        finally:
            # Clean up tracing span
            if getattr(tls, "trace_span", None) is not None:
                try:
                    tls.trace_span.__exit__(None, None, None)
                except Exception:
                    pass
                tls.trace_span = None

            # Clean up logging context
            if getattr(tls, "logging_context", None) is not None:
                try:
                    tls.logging_context.__exit__(None, None, None)
                except Exception:
                    pass
                tls.logging_context = None

            # Clear context var
            if getattr(tls, "context_token", None) is not None:
                try:
                    _current_task_context.reset(tls.context_token)
                except Exception:
                    pass
                tls.context_token = None

    def after_return(self, status, retval, task_id, args, kwargs, einfo):
        """
        Called after the task returns (success or failure).

        Ensures the database session is closed AND its underlying connection
        is returned to the pool in a clean state. ``Session.close()`` alone
        is not enough: a session that has a *failed flush* sitting in its
        transaction must be rolled back explicitly before its connection
        can be reused, otherwise the connection comes out of the pool in
        ``INVALID_TRANSACTION`` state and the next task using it sees
        ``Can't reconnect until invalid transaction is rolled back.``

        We observed this exact failure mode starve worker capacity in
        prod-shape dev: a poisoned connection from a failed task caused
        the next task to raise ``PendingRollbackError`` on its first
        query, that task retried, and the retry inherited another bad
        connection from the same pool. With 4 concurrent prefork workers
        and ~10 second retries the pool kept churning the same bad
        connections, eventually crowding out every other scheduled
        task — including ``check_and_execute_due_tasks``, which is
        what dispatches the platform Task table.

        ``Session.rollback()`` is a safe no-op on a session with no
        pending transaction, so we can call it unconditionally.
        """
        db = getattr(self._tls, "db", None)
        if db is not None:
            try:
                # Rollback any pending or failed transaction so the
                # connection returns to the pool reset rather than
                # poisoned. Wrap in its own try/except so a rollback
                # failure (e.g. broken connection) doesn't prevent
                # close() from running.
                try:
                    db.rollback()
                except Exception as rollback_exc:
                    logger.debug(
                        "Rollback before close in task %s raised (continuing to close): %s",
                        task_id, rollback_exc,
                    )
                db.close()
            except Exception as e:
                logger.error(f"Error closing database session in task {task_id}: {e}")
            finally:
                self._tls.db = None

    def retry(  # type: ignore[override]
        self,
        args: Optional[tuple] = None,
        kwargs: Optional[dict] = None,
        exc: Optional[BaseException] = None,
        throw: bool = True,
        eta: Any = None,
        countdown: Optional[int] = None,
        max_retries: Optional[int] = None,
        **options: Any,
    ):
        """
        Override Celery's default retry behavior to be more forgiving and stable in alpha:
        - If no countdown/eta is provided, apply exponential backoff based on `default_retry_delay`
          and the current attempt number.
        - Add jitter to avoid thundering-herd retry storms during upstream outages.
        """
        if countdown is None and eta is None:
            base_delay = int(getattr(self, "default_retry_delay", 60) or 60)
            attempt = int(getattr(self.request, "retries", 0) or 0)
            backoff = base_delay * (2 ** max(attempt, 0))
            backoff = min(backoff, int(getattr(self, "retry_backoff_max_seconds", 1800) or 1800))

            jitter_ratio = float(getattr(self, "retry_jitter_ratio", 0.2) or 0.0)
            if jitter_ratio > 0:
                # Jitter in range [1-j, 1+j]
                jitter_multiplier = 1.0 + (random.random() * 2.0 - 1.0) * jitter_ratio
                backoff = max(0, int(backoff * jitter_multiplier))

            countdown = backoff

        return super().retry(
            args=args,
            kwargs=kwargs,
            exc=exc,
            throw=throw,
            eta=eta,
            countdown=countdown,
            max_retries=max_retries,
            **options,
        )
    
    @property
    def db(self):
        """
        Lazy, THREAD-LOCAL database session.
        Creates a session on first access per worker thread, reuses it for that
        thread's task invocation, and after_return resets it. Never shared across
        concurrent threads (see the _tls rationale on the class).
        """
        db = getattr(self._tls, "db", None)
        if db is None:
            db = SessionLocal()
            self._tls.db = db
        return db


class AdminDatabaseTask(DatabaseTask):
    """
    DatabaseTask variant for tasks that legitimately need cross-tenant
    visibility: memory metric aggregation, cost reconciliation, cross-tenant
    cleanup, seeding, GDPR purges.

    Uses AdminSessionLocal (the `laborforge_admin` role with BYPASSRLS) instead
    of the RLS-enforced app session. Tasks that are tenant-scoped should stay
    on DatabaseTask and wrap their work in `rls_ecosystem_context(ecosystem_id)`;
    tasks that iterate across tenants or act on NULL-ecosystem rows
    (purge_audit, memory_eval_runs, degradation_state platform-scope) should
    use this class instead.

    If ADMIN_DATABASE_URL is not set, AdminSessionLocal falls back to the same
    engine as SessionLocal — so on single-role dev setups this class is a
    no-op relative to DatabaseTask.
    """
    @property
    def db(self):
        # Thread-local AdminSessionLocal (laborforge_admin / BYPASSRLS), same
        # thread-isolation contract as the parent — see DatabaseTask._tls.
        db = getattr(self._tls, "db", None)
        if db is None:
            from modules.database import AdminSessionLocal
            db = AdminSessionLocal()
            self._tls.db = db
        return db


class AsyncDatabaseTask(Task):
    """
    Base task class that provides an async database session and automatic logging context.

    Features:
    - Automatically creates and cleans up async database sessions for async tasks
    - Automatically sets LoggingContext from task kwargs (ecosystem_id, agent_id, etc.)
    - Integrates with distributed tracing (trace_id, span_id)
    - Propagates context to all logs during task execution

    Usage:
        @celery_app.task(base=AsyncDatabaseTask, bind=True)
        async def my_async_task(self, content_id, ecosystem_id):
            # All logs automatically include ecosystem_id
            logger.info("Processing async")  # Has ecosystem_id in LogEntry
            # Use SYSTEM_USER_ID constant for system user lookup
            from modules.constants import SYSTEM_USER_ID
            result = await self.db.execute(select(User).filter(User.id == SYSTEM_USER_ID))
            user = result.scalar_one_or_none()
            ...
    """
    # _async_session_factory is a shareable factory (set once per process). The
    # per-invocation async session + logging/trace/context state live in a
    # thread-local — same rationale as DatabaseTask._tls: a Celery singleton
    # instance is shared by concurrent thread-pool workers (#1337), so anything
    # stored on `self` is clobbered/corrupted across threads.
    _async_session_factory = None
    _tls = threading.local()

    # Keep retry behavior consistent with DatabaseTask.
    retry_backoff_max_seconds: int = 1800  # 30 minutes cap
    retry_jitter_ratio: float = 0.2  # +/-20%

    def __init__(self):
        super().__init__()
        # Initialize async session factory once per worker process
        if AsyncDatabaseTask._async_session_factory is None:
            AsyncDatabaseTask._async_session_factory = get_async_session_local()

    def __call__(self, *args, **kwargs):
        """
        Override __call__ to set up logging context before task execution.
        """
        tls = self._tls

        # Extract context from kwargs
        tls.logging_context_dict = _extract_context_from_kwargs(kwargs)

        # Add Celery task metadata
        if self.request:
            tls.logging_context_dict['celery_task_id'] = self.request.id
            tls.logging_context_dict['celery_task_name'] = self.name

        # Store in context var for signal handlers
        tls.context_token = _current_task_context.set(tls.logging_context_dict)

        # Set up LoggingContext
        try:
            from modules.log_handlers.database_handler import LoggingContext

            tls.logging_context = LoggingContext(
                ecosystem_id=tls.logging_context_dict.get('ecosystem_id'),
                agent_id=tls.logging_context_dict.get('agent_id'),
                user_id=tls.logging_context_dict.get('user_id'),
                conversation_id=tls.logging_context_dict.get('conversation_id'),
                workflow_id=str(tls.logging_context_dict.get('workflow_id'))
                if tls.logging_context_dict.get('workflow_id') else None,
                task_id=str(tls.logging_context_dict.get('task_id'))
                if tls.logging_context_dict.get('task_id') else None,
            )
            tls.logging_context.__enter__()
        except Exception as e:
            logger.debug(f"Could not set up LoggingContext for async task {self.name}: {e}")
            tls.logging_context = None

        # Set up distributed tracing span
        try:
            from modules.log_handlers.tracing import create_span

            tls.trace_span = create_span(
                operation_name=f"celery:{self.name}",
                attributes={
                    'celery.task_id': self.request.id if self.request else None,
                    'celery.task_name': self.name,
                    **{k: v for k, v in tls.logging_context_dict.items()
                       if k not in ('celery_task_id', 'celery_task_name')}
                }
            )
            tls.trace_span.__enter__()
        except Exception as e:
            logger.debug(f"Could not set up tracing span for async task {self.name}: {e}")
            tls.trace_span = None

        try:
            result = super().__call__(*args, **kwargs)
            # Celery's Task.__call__ returns whatever run() returns. For an
            # `async def` task that's an UN-AWAITED coroutine, which Celery then
            # fails to serialize ("Object of type coroutine is not JSON
            # serializable"). Run it to completion here so async tasks on this
            # base actually execute. Sync tasks return a plain value and pass
            # through unchanged (guarded by iscoroutine).
            if asyncio.iscoroutine(result):
                result = asyncio.run(result)
            return result
        finally:
            # Clean up tracing span
            if getattr(tls, "trace_span", None) is not None:
                try:
                    tls.trace_span.__exit__(None, None, None)
                except Exception:
                    pass
                tls.trace_span = None

            # Clean up logging context
            if getattr(tls, "logging_context", None) is not None:
                try:
                    tls.logging_context.__exit__(None, None, None)
                except Exception:
                    pass
                tls.logging_context = None

            # Clear context var
            if getattr(tls, "context_token", None) is not None:
                try:
                    _current_task_context.reset(tls.context_token)
                except Exception:
                    pass
                tls.context_token = None

    def after_return(self, status, retval, task_id, args, kwargs, einfo):
        """
        Called after the task returns (success or failure).
        Ensures async database session is closed.
        """
        db = getattr(self._tls, "db", None)
        if db is not None:
            try:
                # Close async session synchronously (it's safe, just releases resources)
                asyncio.run(self._close_db(db))
            except Exception as e:
                logger.error(f"Error closing async database session in task {task_id}: {e}")
            finally:
                self._tls.db = None

    def retry(  # type: ignore[override]
        self,
        args: Optional[tuple] = None,
        kwargs: Optional[dict] = None,
        exc: Optional[BaseException] = None,
        throw: bool = True,
        eta: Any = None,
        countdown: Optional[int] = None,
        max_retries: Optional[int] = None,
        **options: Any,
    ):
        """
        Async task retry policy: same backoff + jitter as DatabaseTask.
        """
        if countdown is None and eta is None:
            base_delay = int(getattr(self, "default_retry_delay", 60) or 60)
            attempt = int(getattr(self.request, "retries", 0) or 0)
            backoff = base_delay * (2 ** max(attempt, 0))
            backoff = min(backoff, int(getattr(self, "retry_backoff_max_seconds", 1800) or 1800))

            jitter_ratio = float(getattr(self, "retry_jitter_ratio", 0.2) or 0.0)
            if jitter_ratio > 0:
                jitter_multiplier = 1.0 + (random.random() * 2.0 - 1.0) * jitter_ratio
                backoff = max(0, int(backoff * jitter_multiplier))

            countdown = backoff

        return super().retry(
            args=args,
            kwargs=kwargs,
            exc=exc,
            throw=throw,
            eta=eta,
            countdown=countdown,
            max_retries=max_retries,
            **options,
        )
    
    async def _close_db(self, db=None):
        """Helper to close an async db session (the thread-local one for this
        invocation, passed in by after_return)."""
        if db is None:
            db = getattr(self._tls, "db", None)
        if db is not None:
            await db.close()
    
    @property
    def db(self):
        """
        Lazy async database session property.
        Creates session on first access, reuses for task lifetime.
        
        IMPORTANT: This returns an AsyncSession. Use with 'await':
            result = await self.db.execute(query)
        """
        db = getattr(self._tls, "db", None)
        if db is None:
            db = self._async_session_factory()
            self._tls.db = db
        return db

