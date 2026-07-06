"""Regression test: Celery task DB sessions are thread-isolated.

The task bases (DatabaseTask/AdminDatabaseTask/AsyncDatabaseTask) used to cache
the DB session on the SINGLETON task instance (`self._db`). Celery reuses one
instance per task across all invocations; after the prefork->threads worker
switch (#1337) concurrent threads share that instance, so they shared ONE
SQLAlchemy Session — which is not thread-safe — and corrupted it ("This session
is in 'prepared' state; no further SQL can be emitted" cascaded under reset
convergence). The fix stores per-invocation state in a `threading.local()`.

These tests assert the session is now per-thread, stable within a thread, and
reset by after_return so a reused pool thread starts clean.
"""

from __future__ import annotations

import threading

import modules.tasks.base as base


def _make_task():
    # Celery Task subclasses are directly instantiable for property-level tests
    # (app binding only matters for dispatch). We only exercise the `db` property
    # + after_return, which touch the thread-local + SessionLocal.
    return base.DatabaseTask()


def test_db_is_distinct_per_thread_and_stable_within_thread(monkeypatch):
    # Each SessionLocal() call returns a unique sentinel so we can compare identity.
    monkeypatch.setattr(base, "SessionLocal", lambda: object())
    task = _make_task()
    results: dict[str, tuple] = {}

    def worker(name: str):
        a = task.db
        b = task.db  # same thread, same invocation -> SAME session
        results[name] = (a, b)

    t1 = threading.Thread(target=worker, args=("t1",))
    t2 = threading.Thread(target=worker, args=("t2",))
    t1.start(); t2.start(); t1.join(); t2.join()

    # Stable within each thread
    assert results["t1"][0] is results["t1"][1]
    assert results["t2"][0] is results["t2"][1]
    # Distinct ACROSS threads (the core fix — no shared session)
    assert results["t1"][0] is not results["t2"][0]


def test_after_return_resets_session_for_thread_reuse(monkeypatch):
    sessions = []

    class _FakeSession:
        def __init__(self):
            sessions.append(self)
            self.closed = False
            self.rolled_back = False
        def rollback(self):
            self.rolled_back = True
        def close(self):
            self.closed = True

    monkeypatch.setattr(base, "SessionLocal", _FakeSession)
    task = _make_task()

    first = task.db
    assert first is task.db  # cached within the "invocation"
    # Simulate Celery calling after_return at the end of the task
    task.after_return("SUCCESS", None, "task-1", (), {}, None)
    assert first.rolled_back is True and first.closed is True

    # A subsequent invocation on the SAME thread must get a FRESH session,
    # not the closed one (the thread-local was reset).
    second = task.db
    assert second is not first
    assert len(sessions) == 2


def test_admin_task_also_thread_local(monkeypatch):
    # AdminDatabaseTask overrides db() to use AdminSessionLocal but must use the
    # same thread-local contract.
    import modules.database as dbmod
    monkeypatch.setattr(dbmod, "AdminSessionLocal", lambda: object())
    task = base.AdminDatabaseTask()
    results = {}

    def worker(name):
        results[name] = task.db

    t1 = threading.Thread(target=worker, args=("t1",))
    t2 = threading.Thread(target=worker, args=("t2",))
    t1.start(); t2.start(); t1.join(); t2.join()
    assert results["t1"] is not results["t2"]


def test_bases_expose_thread_local():
    assert isinstance(base.DatabaseTask._tls, threading.local)
    assert isinstance(base.AsyncDatabaseTask._tls, threading.local)
