"""
Unit tests for DatabaseHandler async batch writer.

emit() builds the row on the caller's thread and hands it to a background daemon
thread for the actual INSERT+commit (a cold synchronous write was ~1.7s on prod).
These tests cover the non-DB logic: fork reset, enqueue, bounded drain, and the
fail-safe synchronous fallback (a log is never dropped). The DB write path itself
is verified end-to-end against prod.
"""

import logging
import queue


def _rec(msg, name="t", level=logging.ERROR):
    return logging.LogRecord(name, level, "f", 1, msg, None, None)


def _drain(h):
    """Empty a handler's queue so its atexit flush has no test junk to persist."""
    try:
        while True:
            h._async_queue.get_nowait()
    except queue.Empty:
        pass


class TestDatabaseHandlerAsyncWriter:
    def test_after_fork_resets_writer_state(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        h._writer_pid = 999999
        h._writer_thread = object()
        h._async_queue.put_nowait(("le", None))
        h._after_fork()
        # The inherited thread/queue are abandoned; the writer lazily restarts.
        assert h._writer_thread is None
        assert h._writer_pid is None
        assert h._async_queue.empty()

    def test_enqueue_puts_on_queue(self, monkeypatch):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        monkeypatch.setattr(h, "_ensure_writer", lambda: None)  # don't actually drain
        h._enqueue_or_write("LE", "DETAIL")
        assert h._async_queue.get_nowait() == ("LE", "DETAIL")

    def test_full_queue_falls_back_to_sync(self, monkeypatch):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        monkeypatch.setattr(h, "_ensure_writer", lambda: None)
        h._async_queue = queue.Queue(maxsize=1)
        h._async_queue.put_nowait(("filler", None))  # queue now full
        persisted = []
        monkeypatch.setattr(h, "_persist_items", lambda items: persisted.append(items))
        h._enqueue_or_write("LE2", "D2")
        # Never dropped — written synchronously, and the overflow is counted.
        assert h._overflow_sync_count == 1
        assert persisted == [[("LE2", "D2")]]
        _drain(h)

    def test_enqueue_failure_falls_back_to_sync(self, monkeypatch):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()

        def boom():
            raise RuntimeError("writer cannot start")

        monkeypatch.setattr(h, "_ensure_writer", boom)
        persisted = []
        monkeypatch.setattr(h, "_persist_items", lambda items: persisted.append(items))
        h._enqueue_or_write("LE3", None)
        assert persisted == [[("LE3", None)]]  # still written, never lost

    def test_drain_batch_is_bounded(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        h._batch_max = 3
        for i in range(10):
            h._async_queue.put_nowait((i, None))
        batch = h._drain_batch()
        assert len(batch) == 3  # one drain yields at most _batch_max items
        _drain(h)
