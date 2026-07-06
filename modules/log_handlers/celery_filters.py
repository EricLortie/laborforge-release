"""Logging filters for Celery framework log records.

These run on the ``celery.worker.request`` logger inside each worker process.
Purpose: keep the term ``WorkerLostError`` available for what it sounds like
(an actual lost task with a crashing worker) by reclassifying the much more
common case where the worker child simply recycled mid-task — clean exit,
``acks_late`` re-queues the task, no work lost.

Before this filter, every worker recycle produced a log record like:

    ERROR celery.worker.request  Task handler raised error:
        WorkerLostError('Worker exited prematurely: exitcode 0 Job: 129.')

…which auto-classified as ``error_type=WorkerLostError`` in ``log_entries``
because the DB handler extracts the exception class name on ERROR+ records
with ``exc_info``. On the dev stack that produced ~1545 events/24h of
indistinguishable "errors" that weren't actually losing any work — they
were ``--max-tasks-per-child=1000`` rotations under sustained throughput.

After this filter:
  - **Exitcode 0** (clean child exit) → demote to INFO, replace message with
    an honest "worker recycled" line, clear ``exc_info`` so the DB handler
    doesn't auto-extract ``WorkerLostError`` as the error_type. The DB
    handler in development logs at WARNING+ so these don't even land in
    ``log_entries`` — they're stdout-only signal.
  - **Non-zero exitcode** (segfault, OOM kill, signal kill, etc.) → pass
    through unchanged. These are *real* lost-work events worth alerting on.

The filter is attached in ``modules/celery_app.py`` from the
``worker_process_init`` signal handler, alongside the database handler
attachment, so every prefork child gets it independently of master.
"""

from __future__ import annotations

import logging
import re


# Matches Celery's billiard message verbatim. Anchored to the start to avoid
# accidentally matching a similar string in a task's own error output.
_CLEAN_RECYCLE_RE = re.compile(
    r"^Task handler raised error: WorkerLostError\("
    r"'Worker exited prematurely: exitcode 0 Job: \d+\.'\)$"
)


class WorkerRecycledFilter(logging.Filter):
    """Reclassify clean Celery worker recycles from ERROR/WorkerLostError to INFO.

    See module docstring for the why. Filter is idempotent — applying it to
    an already-rewritten record is a no-op.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.ERROR:
            return True
        msg = record.getMessage()
        if _CLEAN_RECYCLE_RE.match(msg):
            # Replace the human-facing message with something honest about
            # what happened — a worker child hitting max-tasks-per-child
            # while a task was in flight. acks_late means the task is
            # re-queued to another worker; no work is lost.
            record.levelno = logging.INFO
            record.levelname = "INFO"
            record.msg = (
                "Celery worker child recycled cleanly (exitcode 0) mid-task; "
                "acks_late re-queues the task to another worker. "
                f"Original: {msg}"
            )
            record.args = None
            # Clear the WorkerLostError exc_info so the DB handler does not
            # auto-extract `error_type=WorkerLostError`. The exception is
            # incidental to the lifecycle event, not the substance.
            record.exc_info = None
            record.exc_text = None
        return True
