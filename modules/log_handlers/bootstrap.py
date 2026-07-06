"""
Logging bootstrap helpers.

Goal: ensure *all* Python processes (API, Celery, MCP servers, scripts) can persist
ERROR+ logs into the database-backed Logging UI, without increasing log verbosity.

This module is intentionally small and safe:
- Never throws (won't break process startup)
- Avoids duplicate handler attachment
- Respects TEST_MODE=true (skip DB logging in tests)
"""

from __future__ import annotations

import logging
import os
from typing import Optional


_LEVEL_NAME_TO_INT = {
    "CRITICAL": logging.CRITICAL,
    "ERROR": logging.ERROR,
    "WARNING": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
}


def _get_db_log_level() -> int:
    """
    Determine the DB-backed logging threshold.

    Defaults:
    - production: ERROR+
    - non-production (development/local): WARNING+

    Override:
    - LABORFORGE_DB_LOG_LEVEL=ERROR|WARNING|INFO|DEBUG|CRITICAL
    """
    override = (os.getenv("LABORFORGE_DB_LOG_LEVEL") or "").strip().upper()
    if override:
        return _LEVEL_NAME_TO_INT.get(override, logging.ERROR)

    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if env == "production":
        return logging.ERROR
    return logging.WARNING


# Third-party loggers that produce repetitive, non-actionable noise.
# Each entry is (logger_name, level_to_set, rationale).
#
# These get bumped to a higher level on bootstrap to keep the DB-backed
# Logging UI focused on signals we can act on. The third party still
# logs internally; we just keep its junk out of our error/warning feed.
_NOISY_THIRD_PARTY_LOGGERS: tuple[tuple[str, int, str], ...] = (
    (
        "chromadb.telemetry.product.posthog",
        logging.CRITICAL,
        # chromadb 0.5.4 ships a phone-home that doesn't honor
        # `anonymized_telemetry=False` in all code paths. The posthog
        # SDK in our deps tree has a kwargs-only `capture()` signature,
        # so every emit raises `capture() takes 1 positional argument
        # but 3 were given` and logs an error. Observed live:
        # 4 ERROR rows / 1 h doing nothing useful.
        "chromadb 0.5.4 + posthog signature mismatch (privacy phone-home)",
    ),
)


def silence_noisy_third_party_loggers() -> None:
    """Bump known-noisy third-party loggers to CRITICAL so they stop polluting
    the DB-backed Logging UI.

    Idempotent. Safe to call multiple times across worker forks / FastAPI
    lifespan / MCP container startup.

    Honors an explicit DEBUG override: if a developer has turned DB-log
    verbosity all the way up with ``LABORFORGE_DB_LOG_LEVEL=DEBUG`` they want to
    see *everything* — including third-party phone-home noise — so we leave the
    noisy loggers untouched in that case rather than ratcheting them back up.
    """
    # Respect an intentional "show me everything" override. Reuses the same env
    # var that drives the DB handler threshold (see ``_get_db_log_level``); when
    # it is DEBUG, silencing these loggers would hide output the developer
    # explicitly asked for.
    if (os.getenv("LABORFORGE_DB_LOG_LEVEL") or "").strip().upper() == "DEBUG":
        return

    for logger_name, level, _rationale in _NOISY_THIRD_PARTY_LOGGERS:
        try:
            lg = logging.getLogger(logger_name)
            # Only ratchet UP — never lower a logger that is already at or above
            # our target level (e.g. already CRITICAL from a prior call).
            if lg.level == logging.NOTSET or lg.level < level:
                lg.setLevel(level)
        except Exception:
            # Never fail startup for telemetry-silence.
            pass


def attach_database_handler_if_possible(*, level: int | None = None, process_name: Optional[str] = None) -> None:
    """
    Attach DatabaseHandler to the root logger if it isn't already attached.

    Intended use: call once at startup in non-API processes (Celery, MCP servers),
    or anywhere else that wants DB-backed visibility of failures.

    Also silences known-noisy third-party loggers (see
    ``_NOISY_THIRD_PARTY_LOGGERS``) so the DB logging UI doesn't fill with
    repetitive non-actionable warnings. Safe to call multiple times.
    """
    # Silence noisy third-party loggers first, BEFORE attaching the DB
    # handler — otherwise their warnings get into the DB on this very call.
    silence_noisy_third_party_loggers()

    if os.getenv("TEST_MODE") == "true":
        return

    try:
        from modules.log_handlers.database_handler import DatabaseHandler

        root_logger = logging.getLogger()
        if any(isinstance(h, DatabaseHandler) for h in root_logger.handlers):
            return

        resolved_level = _get_db_log_level() if level is None else level
        root_logger.addHandler(DatabaseHandler(level=resolved_level))

        # Use a normal logger so this message itself can be captured by whatever handlers exist.
        level_name = logging.getLevelName(resolved_level)
        msg = f"Attached DatabaseHandler ({level_name}+) for process"
        if process_name:
            msg = f"{msg}: {process_name}"
        logging.getLogger(__name__).info(msg)
    except Exception:
        # Do not break process startup; stdout logs still exist in Docker.
        logging.getLogger(__name__).error("Failed to attach DatabaseHandler", exc_info=True)


