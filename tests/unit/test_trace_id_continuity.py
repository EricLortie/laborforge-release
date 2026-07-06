"""
Trace-id continuity across the request lifecycle (Phase A hardening).

A security-audit row and the request-log row for the same inbound request must
share one trace_id, so a reviewer can pull the full correlated chain from any
event. Previously the security-audit path minted a `uuid4` (truncated to 32
chars, dash-containing, non-hex) while the request log minted a separate
32-hex OTEL id — they could never match. These tests lock the fix: one
canonical hex id per request, adopted everywhere, with the spoofable/echoable
inbound X-Trace-ID header ignored.
"""

import re

from starlette.requests import Request

from modules.log_handlers.tracing import (
    create_trace,
    generate_trace_id,
    get_current_trace_id,
    _is_valid_trace_id,
)
from modules.security.audit_service import AuditContext

_HEX_32 = re.compile(r"^[0-9a-f]{32}$")
_HEX_16 = re.compile(r"^[0-9a-f]{16}$")


def _make_request(headers=None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/agents",
        "headers": raw_headers,
        "state": {},
    }
    return Request(scope)


def test_create_trace_generates_otel_format():
    tid = create_trace()
    assert _HEX_32.match(tid), f"expected 32-hex OTEL id, got {tid!r}"


def test_create_trace_adopts_valid_id():
    canonical = generate_trace_id()
    assert create_trace(canonical) == canonical
    # ...and it becomes the current trace context.
    assert get_current_trace_id() == canonical


def test_create_trace_ignores_malformed_id():
    """A dash-containing uuid or junk must not be adopted as a trace id."""
    assert not _is_valid_trace_id("not-a-trace")
    assert not _is_valid_trace_id("12345678-1234-1234-1234-123456789abc")
    generated = create_trace("not-a-trace")
    assert _HEX_32.match(generated)


def test_audit_context_uses_explicit_canonical_id():
    """The middleware passes the canonical id; from_request must honor it."""
    canonical = generate_trace_id()
    ctx = AuditContext.from_request(_make_request(), trace_id=canonical)
    assert ctx.trace_id == canonical
    assert _HEX_16.match(ctx.span_id), "span id must be 16-hex"
    assert ctx.parent_span_id is None


def test_audit_context_ignores_inbound_trace_header():
    """A client-supplied X-Trace-ID must NOT seed the trace (trace-collapse)."""
    create_trace()  # clear any adopted id from a prior test
    request = _make_request(headers={"X-Trace-ID": "deadbeefdeadbeefdeadbeefdeadbeef"})
    ctx = AuditContext.from_request(request)
    assert ctx.trace_id != "deadbeefdeadbeefdeadbeefdeadbeef"
    assert _HEX_32.match(ctx.trace_id)


def test_audit_context_adopts_current_trace_context():
    """Inside a request, from_request(no explicit id) joins the active trace."""
    canonical = generate_trace_id()
    create_trace(canonical)  # simulate LoggingMiddleware having set the trace
    ctx = AuditContext.from_request(_make_request())
    assert ctx.trace_id == canonical


def test_audit_trace_id_fits_logentry_column_without_damage():
    """trace_id[:32] (the _write_to_db truncation) must be a no-op for our ids."""
    ctx = AuditContext.from_request(_make_request(), trace_id=generate_trace_id())
    assert ctx.trace_id[:32] == ctx.trace_id
    assert ctx.span_id[:16] == ctx.span_id
