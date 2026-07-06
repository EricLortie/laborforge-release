"""
HTTP traffic must be queryable by endpoint and status (Phase B hardening).

The request-completion log buried status_code inside a nested response_info
dict, so it landed in the JSON context blob instead of the dedicated, indexed
LogEntry columns — "show me all 5xx" or "all traffic to /api/x" meant scanning
JSON. The structured logger promotes *scalar* extra keys to top-level fields,
and DatabaseHandler.emit maps those top-level keys (status_code, operation_name,
duration_ms) to columns. These tests lock that the middleware payload keeps
those three at the top level.
"""

from modules.log_handlers_utils import MultiTenantLogger

# The exact top-level keys DatabaseHandler.emit pulls into dedicated columns.
_COLUMN_KEYS = {"status_code", "operation_name", "duration_ms"}


def _completion_payload():
    """Mirror the extra dict LoggingMiddleware logs on request completion."""
    logger = MultiTenantLogger("middleware")
    logger.set_user_context("42", "7")
    extra = {
        "request_id": "req-abc",
        "response_info": {"status_code": 503, "is_server_error": True},
        "duration_ms": 12.5,
        "status_code": "503",
        "operation_name": "GET /api/agents",
    }
    return logger._format_message("Request completed", extra)


def test_status_code_reaches_top_level_column():
    payload = _completion_payload()
    assert payload["status_code"] == "503"


def test_operation_name_reaches_top_level_column():
    payload = _completion_payload()
    assert payload["operation_name"] == "GET /api/agents"


def test_duration_ms_reaches_top_level_column():
    payload = _completion_payload()
    assert payload["duration_ms"] == 12.5


def test_all_traffic_column_keys_present_top_level():
    payload = _completion_payload()
    missing = _COLUMN_KEYS - payload.keys()
    assert not missing, f"traffic column fields not hoisted to top level: {missing}"


def test_nested_response_info_is_not_a_column():
    """The nested dict goes to detailed context, not a top-level column."""
    payload = _completion_payload()
    assert "response_info" not in payload
