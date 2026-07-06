"""
Row-Level Security plumbing.

Every transaction begins with a `SET LOCAL app.ecosystem_id = '<id>'` statement
when the calling context has a tenant set. RLS policies defined in the Phase 1
memory-launch migration (7a1e9c0b2d4f) read that session variable to decide
which rows are visible.

Wire points:
- FastAPI: `RLSMiddleware` (modules/api/middleware/rls.py) resolves the ecosystem
  per request and sets the ContextVar. The event listener below catches every
  transaction start on that request's DB session.
- Celery: wrap task bodies in `rls_ecosystem_context(ecosystem_id)` when the
  task operates within a tenant. Tasks that deliberately cross tenants (cost
  reconciliation, model sync, etc.) should connect under a BYPASSRLS role.
- Scripts / CLI: use `rls_ecosystem_context(ecosystem_id)` the same way.

Design choices:
- ContextVar (not thread-local) — works with asyncio and ThreadPoolExecutor.
- Event on `after_begin`, not `engine_connect` — we want this scoped to a
  transaction so `SET LOCAL` auto-resets on commit/rollback.
- If the ContextVar is unset, we issue `SET LOCAL app.ecosystem_id = '0'`.
  Tenant IDs are positive integers, so this is cross-tenant-safe (no tenant
  rows match) and avoids cast errors in legacy policies that do not wrap
  `current_setting(...)` with `NULLIF`. Superuser / BYPASSRLS roles sidestep
  RLS entirely.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Optional, Iterator

from sqlalchemy import event
from sqlalchemy.engine import Engine, Connection
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# ContextVar — the single source of truth for "what tenant am I acting as"
# -----------------------------------------------------------------------------
_current_ecosystem_id: ContextVar[Optional[int]] = ContextVar(
    "rls_current_ecosystem_id",
    default=None,
)


def get_current_ecosystem_id() -> Optional[int]:
    """Read the tenant bound to the current execution context."""
    return _current_ecosystem_id.get()


def set_current_ecosystem_id(ecosystem_id: Optional[int]) -> Token:
    """
    Bind an ecosystem to the current context. Returns a token; pass it back to
    `reset_current_ecosystem_id` to restore the previous value. Prefer the
    `rls_ecosystem_context` context manager over manual set/reset.
    """
    return _current_ecosystem_id.set(ecosystem_id)


def reset_current_ecosystem_id(token: Token) -> None:
    """Restore the previous ContextVar value."""
    _current_ecosystem_id.reset(token)


@contextmanager
def rls_ecosystem_context(ecosystem_id: Optional[int]) -> Iterator[None]:
    """
    Bind an ecosystem for the duration of the `with` block. Intended for Celery
    tasks and scripts that need tenant context outside the FastAPI request
    lifecycle.

    Usage:
        @celery_app.task
        def my_task(ecosystem_id: int, ...):
            with rls_ecosystem_context(ecosystem_id):
                # all DB work inside this block carries the tenant filter
                ...
    """
    token = _current_ecosystem_id.set(ecosystem_id)
    try:
        yield
    finally:
        _current_ecosystem_id.reset(token)


# -----------------------------------------------------------------------------
# SQLAlchemy event listener — issues SET LOCAL at the start of each transaction
# -----------------------------------------------------------------------------

# We keep a single installed flag so that the event listener is registered once,
# even if this module is imported multiple times (Celery autodiscover can do that).
_LISTENER_INSTALLED = False


def _set_local_app_ecosystem_id_raw(connection: Connection, ecosystem_id: Optional[int]) -> None:
    """
    Issue SET LOCAL app.ecosystem_id for the current transaction.

    Used from after_begin and from mid-transaction refresh when row tenancy
    (e.g. conversation.ecosystem_id) differs from the task/request tenant.

    Connection-drop tolerance: if Postgres has closed the connection
    between the pool's pre-ping and our SET LOCAL (we observed this
    after long Ollama LLM calls — agent generates for 60-90 s while the
    SQLAlchemy connection sits idle in the pool), invalidate the
    connection so SQLAlchemy reconnects on the next checkout, instead
    of leaving the task to retry blind. The ``after_begin`` hook can't
    "re-acquire" the connection it was handed, so the value we set
    won't apply on this attempt; the task that issued the transaction
    will see the OperationalError shortly anyway and our log line
    points the operator at the root cause.
    """
    try:
        # Use a numeric sentinel instead of an empty string. Some RLS policies
        # still cast current_setting('app.ecosystem_id') directly to integer.
        value = str(ecosystem_id) if ecosystem_id is not None else "0"
        if value and not value.isdigit():
            logger.warning(
                "RLS ecosystem_id is non-integer (%r); skipping SET LOCAL",
                ecosystem_id,
            )
            value = "0"
        cursor = connection.connection.cursor()
        try:
            cursor.execute(f"SET LOCAL app.ecosystem_id = '{value}'")
            cursor.execute("SET LOCAL app.admin_ecosystem_id = '1'")
        finally:
            cursor.close()
    except Exception as e:  # noqa: BLE001 — logging path, never raise
        # Detect the disconnect class so we can invalidate the connection
        # and emit a clearer log message. psycopg2.OperationalError with
        # "server closed the connection" / "connection already closed" /
        # "could not receive data from server" all fall in this bucket.
        msg = str(e)
        is_disconnect = any(
            phrase in msg
            for phrase in (
                "server closed the connection",
                "connection already closed",
                "could not receive data from server",
                "Connection refused",
                "EOF detected",
            )
        )
        if is_disconnect:
            try:
                connection.invalidate()
            except Exception as inv_err:
                logger.debug("RLS: invalidate after disconnect failed: %s", inv_err)
            logger.warning(
                "RLS: connection dropped before SET LOCAL (likely idle-after-LLM-call). "
                "Invalidated; SQLAlchemy will reconnect on next checkout. "
                "ecosystem_id=%s, error=%s",
                ecosystem_id, msg[:200],
                extra={"category": "rls"},
            )
        else:
            logger.error(
                "Failed to set RLS session var app.ecosystem_id: %s",
                e,
                extra={"category": "rls"},
            )


def refresh_rls_ecosystem_for_session(session: Session, ecosystem_id: Optional[int]) -> None:
    """
    Re-apply SET LOCAL for this connection inside an already-open transaction.

    `after_begin` only runs once per transaction; background work that writes
    rows for a *different* ecosystem than the Celery task tenant (e.g.
    summarization conversations under admin while task.ecosystem_id is the
    subject tenant) must refresh before touching RLS-protected tables.
    """
    try:
        _set_local_app_ecosystem_id_raw(session.connection(), ecosystem_id)
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Failed to refresh RLS session var app.ecosystem_id: %s",
            e,
            extra={"category": "rls"},
        )


def _apply_rls_to_session(session: Session, transaction, connection: Connection) -> None:
    """
    Event callback for SQLAlchemy's `after_begin`. Runs once per transaction start.
    Issues a SET LOCAL on the underlying DBAPI connection so subsequent queries
    in the same transaction enforce the RLS policy.

    Errors are logged but never raised — a failure to set the var would be
    catastrophic if it silently dropped queries, but conversely, raising here
    would break every DB-touching code path. We prefer the safe default: if the
    SET LOCAL fails, the policy will evaluate NULL on the session var and the
    row will be hidden, which is fail-closed behavior.
    """
    _set_local_app_ecosystem_id_raw(connection, _current_ecosystem_id.get())


def install_rls_listener(engine: Optional[Engine] = None) -> None:
    """
    Install the `after_begin` event listener globally. Safe to call multiple times.

    Call once at application startup (API, Celery, CLI). The listener attaches
    to every Session instance, so no per-session wiring is needed downstream.
    """
    global _LISTENER_INSTALLED
    if _LISTENER_INSTALLED:
        return
    event.listen(Session, "after_begin", _apply_rls_to_session)
    _LISTENER_INSTALLED = True
    logger.info("RLS session listener installed (after_begin)")
