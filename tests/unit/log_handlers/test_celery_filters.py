"""Tests for the Celery WorkerRecycledFilter.

Pins the boundary between clean recycle events (demote to INFO) and real
WorkerLostError crashes (pass through at ERROR). The filter is attached to
the ``celery.worker.request`` logger in each Celery prefork child via the
``worker_process_init`` signal handler in ``modules/celery_app.py``.
"""

from __future__ import annotations

import logging

import pytest

from modules.log_handlers.celery_filters import WorkerRecycledFilter


def _make_record(level: int, msg: str, exc_info=None) -> logging.LogRecord:
    """Construct a LogRecord shaped like one Celery would emit."""
    return logging.LogRecord(
        name="celery.worker.request",
        level=level,
        pathname=__file__,
        lineno=0,
        msg=msg,
        args=None,
        exc_info=exc_info,
    )


@pytest.fixture
def filt() -> WorkerRecycledFilter:
    return WorkerRecycledFilter()


# ---- Clean recycle: demote --------------------------------------------------


def test_clean_recycle_is_demoted_to_info(filt):
    record = _make_record(
        logging.ERROR,
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 0 Job: 129.')",
        exc_info=(RuntimeError, RuntimeError("doesn't matter"), None),
    )
    keep = filt.filter(record)
    assert keep is True  # filter mutates, never drops
    assert record.levelno == logging.INFO
    assert record.levelname == "INFO"
    assert record.exc_info is None
    assert record.exc_text is None
    assert "recycled cleanly" in record.getMessage()
    assert "Job: 129" in record.getMessage()  # original info preserved


@pytest.mark.parametrize(
    "msg",
    [
        # Same shape, different job ids
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 0 Job: 1.')",
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 0 Job: 999999.')",
    ],
)
def test_clean_recycle_variants_all_demote(filt, msg):
    record = _make_record(logging.ERROR, msg)
    filt.filter(record)
    assert record.levelno == logging.INFO


# ---- Real WorkerLostError: pass through -------------------------------------


@pytest.mark.parametrize(
    "msg",
    [
        # Non-zero exitcode = real crash
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode -9 Job: 50.')",
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 1 Job: 50.')",
        "Task handler raised error: WorkerLostError('Worker exited prematurely: signal 9 (SIGKILL) Job: 50.')",
    ],
)
def test_real_worker_lost_errors_pass_through(filt, msg):
    record = _make_record(logging.ERROR, msg, exc_info=(RuntimeError, RuntimeError("real"), None))
    keep = filt.filter(record)
    assert keep is True
    assert record.levelno == logging.ERROR
    assert record.levelname == "ERROR"
    assert record.exc_info is not None


# ---- Unrelated ERROR records: pass through ---------------------------------


@pytest.mark.parametrize(
    "msg",
    [
        "Task handler raised error: SoftTimeLimitExceeded()",
        "Some other unrelated celery error",
        "Worker startup failed: connection refused",
    ],
)
def test_unrelated_errors_pass_through(filt, msg):
    record = _make_record(logging.ERROR, msg)
    keep = filt.filter(record)
    assert keep is True
    assert record.levelno == logging.ERROR


# ---- Below-ERROR records: untouched ----------------------------------------


def test_warning_records_are_not_touched(filt):
    record = _make_record(
        logging.WARNING,
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 0 Job: 129.')",
    )
    filt.filter(record)
    # Even though the message matches, level was already below ERROR so we
    # don't second-guess upstream. The filter early-returns for non-ERROR
    # records to keep the hot path cheap.
    assert record.levelno == logging.WARNING


# ---- Idempotence -----------------------------------------------------------


def test_filter_is_idempotent(filt):
    """Applying the filter to an already-demoted record should be a no-op."""
    record = _make_record(
        logging.ERROR,
        "Task handler raised error: WorkerLostError('Worker exited prematurely: exitcode 0 Job: 7.')",
    )
    filt.filter(record)
    snapshot = (record.levelno, record.msg, record.exc_info)
    filt.filter(record)  # apply twice
    assert (record.levelno, record.msg, record.exc_info) == snapshot
