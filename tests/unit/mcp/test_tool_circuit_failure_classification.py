import pytest

from modules.mcp.tool_execution import classify_tool_circuit_failure


@pytest.mark.parametrize(
    ("message", "expected_type"),
    [
        ("Concurrency limit reached: 1/1", "throttle"),
        ("Action blocked: Rate limit exceeded: 10 actions/minute", "throttle"),
        ("Entity 1000 not found", "not_found"),
        ("Conversation 99 not found", "not_found"),
        ("Validation error: field content is required", "validation"),
        ("Permission denied: missing scope", "permission"),
    ],
)
def test_business_failures_do_not_open_tool_circuit(message, expected_type):
    should_record, error_type = classify_tool_circuit_failure(message)

    assert should_record is False
    assert error_type == expected_type


@pytest.mark.parametrize(
    ("message", "expected_type"),
    [
        ("Connection refused while calling MCP server", "connection"),
        ("Tool execution timed out after 120 seconds", "timeout"),
        ("Unhandled server exception", "unknown"),
    ],
)
def test_infrastructure_failures_still_open_tool_circuit(message, expected_type):
    should_record, error_type = classify_tool_circuit_failure(message)

    assert should_record is True
    assert error_type == expected_type
