"""
Top-level bootstrap for the platform chat feature.

Single entrypoint that:
  1. Runs the seeder so the two admin-ecosystem rooms exist (idempotent).
  2. Starts the MonitoringEventBus subscriber.

Wired into FastAPI startup (``runtime/api.py``) and the Celery worker
init signal (``modules/celery_app.py``) so that events emitted in either
process surface to operators.

The function is split into a sync seed step + an async bridge step so
callers in either context can mix-and-match. The ``bootstrap_platform_chat``
helper handles both — pass an existing event loop or let it create one.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.database import SessionLocal

logger = logging.getLogger(__name__)


def bootstrap_platform_chat(db: Optional[Session] = None) -> Dict[str, Any]:
    """Seed rooms + start the bridge. Safe to call multiple times.

    Returns:
        {
          "seed":   {... seeder summary ...},
          "bridge": {... bridge status ...},
        }

    Failures in either phase are caught and reported in the result so the
    caller can log+continue (we don't want platform-chat startup hiccups
    to crash the API). Operators can re-run by calling this helper again
    or via the hourly self-heal beat task.
    """
    result: Dict[str, Any] = {"seed": None, "bridge": None}

    # Phase 1 — seed rooms (sync DB work).
    own_session = db is None
    session: Session = db or SessionLocal()
    try:
        from modules.conversations.platform_chat_rooms_seeder import (
            seed_platform_chat_rooms,
        )

        result["seed"] = seed_platform_chat_rooms(session)
    except Exception as e:
        # See database_health.is_undefined_table_error — the api can
        # fire this startup hook before Alembic creates the ecosystems /
        # conversations tables. Pre-fix that path wrote a full ERROR
        # traceback for a known-transient cause; now it's one INFO line.
        # All other failures keep loud logging.
        from modules.database_health import is_undefined_table_error
        if is_undefined_table_error(e):
            logger.info(
                "platform_chat: seed skipped — schema not ready yet "
                "(table missing). Will succeed after migrations complete.",
            )
        else:
            logger.exception("platform_chat: seed phase failed: %s", e)
        result["seed"] = {"error": str(e)}
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass

    # Phase 2 — start bridge. The bridge is async; this sync helper only
    # works when called from a context with NO running loop (most common
    # case: a Celery task using asyncio.run, a CLI script, a manual
    # docker-exec session). Async callers should use
    # ``abootstrap_platform_chat`` instead — calling this from inside a
    # running loop raises a clear error rather than silently scheduling
    # a fire-and-forget task that the caller can't observe.
    try:
        from modules.services.platform_chat.bridge import start_platform_chat_bridge

        try:
            asyncio.get_running_loop()
            # We are inside a running loop. Refuse — the caller almost
            # certainly wants the async variant.
            raise RuntimeError(
                "bootstrap_platform_chat called from inside a running "
                "event loop; use abootstrap_platform_chat instead."
            )
        except RuntimeError as run_err:
            if str(run_err).startswith("bootstrap_platform_chat"):
                raise
            # No running loop — safe to spin one up for the subscribe.
            result["bridge"] = asyncio.run(start_platform_chat_bridge())
    except Exception as e:
        logger.exception("platform_chat: bridge phase failed: %s", e)
        result["bridge"] = {"error": str(e)}

    return result


async def abootstrap_platform_chat(db: Optional[Session] = None) -> Dict[str, Any]:
    """Async variant — preferred from inside FastAPI startup tasks.

    Awaits the bridge subscription so the returned status dict reflects
    the actual subscribe outcome (vs. ``bootstrap_platform_chat`` which
    schedules-and-returns inside an existing loop).
    """
    result: Dict[str, Any] = {"seed": None, "bridge": None}

    own_session = db is None
    session: Session = db or SessionLocal()
    try:
        from modules.conversations.platform_chat_rooms_seeder import (
            seed_platform_chat_rooms,
        )

        result["seed"] = seed_platform_chat_rooms(session)
    except Exception as e:
        # See database_health.is_undefined_table_error — the api can
        # fire this startup hook before Alembic creates the ecosystems /
        # conversations tables. Pre-fix that path wrote a full ERROR
        # traceback for a known-transient cause; now it's one INFO line.
        # All other failures keep loud logging.
        from modules.database_health import is_undefined_table_error
        if is_undefined_table_error(e):
            logger.info(
                "platform_chat: seed skipped — schema not ready yet "
                "(table missing). Will succeed after migrations complete.",
            )
        else:
            logger.exception("platform_chat: seed phase failed: %s", e)
        result["seed"] = {"error": str(e)}
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass

    try:
        from modules.services.platform_chat.bridge import start_platform_chat_bridge

        result["bridge"] = await start_platform_chat_bridge()
    except Exception as e:
        logger.exception("platform_chat: bridge phase failed: %s", e)
        result["bridge"] = {"error": str(e)}

    return result
