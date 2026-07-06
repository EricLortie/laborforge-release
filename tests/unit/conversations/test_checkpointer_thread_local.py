"""Checkpointer state is per-thread (the asyncio-Lock-across-loops fix).

Celery runs with ``--pool=threads``, so concurrent agent turns each get their own
thread + ``asyncio.run()`` loop. A process-global ``AsyncPostgresSaver`` carries
an ``asyncio.Lock`` bound to the first loop, so a second thread's loop reusing it
raises "<asyncio.locks.Lock ...> is bound to a different event loop" and kills the
turn. The fix isolates the checkpointer per thread; these tests pin that invariant
without needing a DB or a running loop.
"""

from __future__ import annotations

import sys
import threading
import types

# Stub LangGraph's postgres saver so the module imports on a bare host too.
if "langgraph.checkpoint.postgres.aio" not in sys.modules:
    try:  # pragma: no cover - environment dependent
        import langgraph.checkpoint.postgres.aio  # noqa: F401
    except Exception:  # pragma: no cover - environment dependent
        for _pkg in ("langgraph", "langgraph.checkpoint", "langgraph.checkpoint.postgres"):
            sys.modules.setdefault(_pkg, types.ModuleType(_pkg))
        _m = types.ModuleType("langgraph.checkpoint.postgres.aio")

        class AsyncPostgresSaver:  # minimal stand-in
            pass

        _m.AsyncPostgresSaver = AsyncPostgresSaver
        sys.modules["langgraph.checkpoint.postgres.aio"] = _m

from modules.conversations import checkpointer as cp


def test_get_checkpointer_raises_before_setup():
    """A thread that never set up the checkpointer gets a clear error, not a stale one."""
    captured = {}

    def run():
        try:
            cp.get_checkpointer()
        except RuntimeError as e:
            captured["err"] = str(e)

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert "not initialized" in captured.get("err", "").lower()


def test_state_is_isolated_per_thread():
    """Two threads must each see their OWN checkpointer — never each other's."""
    results = {}
    ready = threading.Barrier(2)
    sentinel_a, sentinel_b = object(), object()

    def worker(name: str, sentinel: object):
        st = cp._state()
        st.checkpointer = sentinel
        ready.wait()  # ensure both threads have assigned before either reads
        results[name] = cp.get_checkpointer()

    ta = threading.Thread(target=worker, args=("A", sentinel_a))
    tb = threading.Thread(target=worker, args=("B", sentinel_b))
    ta.start(); tb.start(); ta.join(); tb.join()

    assert results["A"] is sentinel_a
    assert results["B"] is sentinel_b
    assert results["A"] is not results["B"]


def test_state_persists_within_a_thread():
    """Repeated _state() calls on one thread return the same object (idempotent)."""
    assert cp._state() is cp._state()
