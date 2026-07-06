from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional
import asyncio
import time

logger = logging.getLogger(__name__)

try:
    import psycopg  # psycopg3

    _HAS_PSYCOPG = True
except Exception:
    psycopg = None  # type: ignore
    _HAS_PSYCOPG = False


def is_checkpointer_duplicate_type_error(err: Exception) -> bool:
    """
    Detect the known LangGraph checkpointer setup race:
    duplicate key value violates unique constraint \"pg_type_typname_nsp_index\".

    This is a DDL race creating the implicit row-type for `checkpoints`.
    """
    msg = str(err) or ""
    return ("pg_type_typname_nsp_index" in msg) or ("Key (typname, typnamespace)=(checkpoints" in msg)


def is_checkpointer_duplicate_migration_error(err: Exception) -> bool:
    """
    Detect the LangGraph checkpointer setup race/redo case:
    duplicate key value violates unique constraint "checkpoint_migrations_pkey".

    This typically occurs when multiple processes run LangGraph's internal migration
    sequence in close succession (or a retry runs after partial completion) and the
    library attempts to insert an already-applied migration version into
    `checkpoint_migrations`.
    """
    msg = str(err) or ""
    return ("checkpoint_migrations_pkey" in msg) and ("duplicate key value violates unique constraint" in msg)


@asynccontextmanager
async def postgres_advisory_lock(
    *,
    conn_str: str,
    lock_name: str,
    timeout_s: Optional[int] = None,
) -> AsyncIterator[None]:
    """
    Acquire a Postgres advisory lock by name for the duration of the context.

    Notes:
    - Uses `pg_advisory_lock(hashtext(lock_name))` for stable cross-process locking.
    - Requires psycopg3. If psycopg isn't available, this becomes a no-op.
    - `timeout_s` is optional; when provided, we set a `lock_timeout` for this connection.
    """
    if not _HAS_PSYCOPG:
        yield
        return

    conn = None
    acquired = False

    # IMPORTANT:
    # This asynccontextmanager must yield exactly once. Do not yield from exception handlers,
    # otherwise `__aexit__` can crash with "generator didn't stop after athrow()".
    try:
        try:
            conn = await psycopg.AsyncConnection.connect(conn_str)  # type: ignore[attr-defined]
            try:
                conn.autocommit = True  # type: ignore[attr-defined]
            except Exception:
                pass

            if timeout_s is None:
                # Block until acquired (process crash releases the lock; safe default).
                await conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (lock_name,))
                acquired = True
                # Ensure we do not leave an open transaction that can block CONCURRENT index creation.
                # Advisory locks are session-scoped, not transaction-scoped.
                try:
                    await conn.execute("COMMIT")
                except Exception:
                    pass
            else:
                # Poll try-lock to avoid statement timeout spam.
                deadline = time.monotonic() + float(timeout_s)
                while time.monotonic() < deadline:
                    row = await conn.execute(
                        "SELECT pg_try_advisory_lock(hashtext(%s))",
                        (lock_name,),
                    )
                    try:
                        got = (await row.fetchone())[0]  # type: ignore[index]
                    except Exception:
                        got = False
                    # Avoid holding an open transaction while polling.
                    try:
                        await conn.execute("COMMIT")
                    except Exception:
                        pass
                    if bool(got):
                        acquired = True
                        break
                    await asyncio.sleep(0.5)

                if not acquired:
                    logger.warning(
                        "Advisory lock timed out after %ss for %s; proceeding without lock",
                        timeout_s,
                        lock_name,
                    )

        except Exception as e:
            logger.warning("Advisory lock failed for %s: %s", lock_name, e)

        # Enter the protected section regardless; if we failed to acquire we simply proceed unlocked.
        try:
            yield
        finally:
            if conn is not None:
                try:
                    if acquired:
                        await conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (lock_name,))
                except Exception:
                    pass
    finally:
        try:
            if conn is not None:
                await conn.close()
        except Exception:
            pass


