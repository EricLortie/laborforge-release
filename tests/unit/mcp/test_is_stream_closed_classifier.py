"""Unit tests for the stdio-stream-closed classifier in mcp.client_manager.

The 2026-05-12 investigation surfaced 5 ``Unexpected error discovering
resources`` entries per hour for a single MCP server (playwright @ id=50)
whose stdio process wasn't starting. Each cycle re-classified the same
``anyio.ClosedResourceError`` as ERROR, polluting the error stream with
known-unhealthy-server noise that drowned out actionable signals.

The classifier draws a line between:

- ``anyio.ClosedResourceError`` / ``BrokenResourceError`` / ``EndOfStream`` —
  transport-layer "the server isn't there anymore" → WARNING (server health
  is tracked separately via the tool-discovery health check).
- Everything else → ERROR (real bugs that warrant investigation).

These tests pin the classifier so a future refactor that drops one of the
anyio exception types still catches the symptom.
"""

from __future__ import annotations

import pytest

from modules.mcp.client_manager import _is_method_not_found, _is_stream_closed


def _fake_exception(module: str, name: str, msg: str = ""):
    """Create an exception type at runtime with chosen ``__module__`` + ``__name__``."""
    cls = type(name, (Exception,), {"__module__": module})
    return cls(msg)


# ---------------------------------------------------------------------------
# Stream-closed family — known transport-dead signals
# ---------------------------------------------------------------------------


def test_anyio_closed_resource_error_classified_as_stream_closed():
    """The exact exception type observed in the 2026-05-12 playwright case."""
    exc = _fake_exception("anyio", "ClosedResourceError")
    assert _is_stream_closed(exc)


def test_anyio_broken_resource_error_classified_as_stream_closed():
    """BrokenResourceError fires when the pipe is half-closed and a write fails."""
    exc = _fake_exception("anyio", "BrokenResourceError")
    assert _is_stream_closed(exc)


def test_anyio_end_of_stream_classified_as_stream_closed():
    """EndOfStream surfaces when the child process exited cleanly mid-read."""
    exc = _fake_exception("anyio", "EndOfStream")
    assert _is_stream_closed(exc)


def test_anyio_incomplete_read_classified_as_stream_closed():
    """IncompleteRead is the variant when partial bytes arrived before EOF."""
    exc = _fake_exception("anyio", "IncompleteRead")
    assert _is_stream_closed(exc)


def test_anyio_streams_qualified_name_also_matches():
    """Submodule paths like ``anyio.streams.X.ClosedResourceError`` should match.

    Defensive: future anyio versions may move the class under a deeper
    module path. The suffix match prevents that from silently downgrading
    handling back to ERROR.
    """
    exc = _fake_exception("anyio.streams.memory", "ClosedResourceError")
    assert _is_stream_closed(exc)


# ---------------------------------------------------------------------------
# Non-matches — anything else should still be ERROR
# ---------------------------------------------------------------------------


def test_method_not_found_is_not_stream_closed():
    """Optional-capability response is its own thing — different classifier."""
    exc = _fake_exception("mcp.shared.exceptions", "McpError", "Method not found")
    # We do NOT want method-not-found to leak into the stream-closed bucket.
    assert not _is_stream_closed(exc)
    assert _is_method_not_found(exc)


def test_value_error_is_not_stream_closed():
    """Random non-transport exceptions stay in the ERROR path."""
    assert not _is_stream_closed(ValueError("bad input"))


def test_connection_refused_oserror_is_not_stream_closed():
    """ECONNREFUSED is a *connect-time* failure, not a stream-closed mid-session.

    Different code path handles ConnectionError above the stream-closed
    check; classifying it here would mis-bucket startup failures.
    """
    e = OSError(111, "Connection refused")
    assert not _is_stream_closed(e)


def test_bare_exception_is_not_stream_closed():
    """The classifier must be a strict allowlist — anything unknown stays ERROR."""
    assert not _is_stream_closed(Exception("generic"))


# ---------------------------------------------------------------------------
# Defensive
# ---------------------------------------------------------------------------


def test_none_input_does_not_raise():
    """Be defensive about callers passing weird inputs."""
    # We can't actually pass None to BaseException-typed param, but we can
    # pass a sentinel object that lacks the expected attrs.
    class Weird:
        pass

    # _is_stream_closed reads __module__ + __name__ off type(exc); a plain
    # object's type has those, so it shouldn't raise.
    assert not _is_stream_closed(Weird())  # type: ignore[arg-type]
