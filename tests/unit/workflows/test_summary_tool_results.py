"""Tests for MCP create_summary result parsing."""

from modules.workflows.helpers.summary_tool_results import (
    parse_summary_id_from_tool_result,
    mcp_create_summary_result_ok,
)


def test_parse_accepts_status_success():
    assert (
        parse_summary_id_from_tool_result(
            {"status": "success", "summary_id": 42, "action": "created"}
        )
        == 42
    )


def test_parse_accepts_success_true():
    assert parse_summary_id_from_tool_result({"success": True, "summary_id": 7}) == 7


def test_parse_rejects_missing_summary_id():
    assert parse_summary_id_from_tool_result({"status": "success"}) is None


def test_result_ok_action_updated():
    assert mcp_create_summary_result_ok({"action": "updated", "summary_id": 1}) is True


def test_parse_json_string_payload():
    import json

    s = json.dumps({"status": "success", "summary_id": 99, "action": "created"})
    assert parse_summary_id_from_tool_result(s) == 99
