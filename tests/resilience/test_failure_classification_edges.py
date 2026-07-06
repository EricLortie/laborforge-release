"""Edge-case regression tests for `classify_tool_circuit_failure`.

The base happy-path tests (case-by-case classification) live at
`tests/unit/mcp/test_tool_circuit_failure_classification.py`. This file pins
the function's behavior at the boundaries where misclassification has the
worst consequences:

  - **Business failures over infrastructure.** If a message mentions BOTH
    a business marker (rate limit, not found) and an infrastructure marker
    (connection, timeout), the business marker must win. Otherwise a
    healthy server that's politely returning "rate limit exceeded" will
    have its tools hidden from agents.
  - **Empty / None inputs.** When upstream loses the error message
    entirely, we fail safe by recording the failure as a circuit-tripping
    "unknown" — pinned here so a change to this fallback is conscious.
  - **Case and substring robustness.** Markers must match regardless of
    case, and must match inside longer error messages (real errors are
    rarely the marker string alone).
  - **Sub-category ordering.** When multiple business markers appear,
    the if/elif order in the source determines the label —
    permission > validation > throttle > not_found > business.
"""

from __future__ import annotations

import pytest

from modules.mcp.tool_execution import classify_tool_circuit_failure


# ---- Empty / missing inputs --------------------------------------------------


@pytest.mark.parametrize("empty_input", [None, "", "   ", "\n\t  \n"])
def test_empty_or_missing_error_records_unknown(empty_input):
    """Upstream lost the error message; we fail safe by recording the
    failure. The circuit might trip on real broken servers — preferable to
    silently swallowing the failure."""
    should_record, error_type = classify_tool_circuit_failure(empty_input)
    assert should_record is True
    assert error_type == "unknown"


# ---- Case-insensitivity ------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected_type"),
    [
        ("RATE LIMIT EXCEEDED", "throttle"),
        ("Rate Limit Exceeded: 100/min", "throttle"),
        ("CONCURRENCY LIMIT REACHED: 1/1", "throttle"),
        ("Validation Error: field is required", "validation"),
        ("PERMISSION DENIED", "permission"),
        ("Not Found: entity 42", "not_found"),
    ],
)
def test_business_classification_is_case_insensitive(message, expected_type):
    should_record, error_type = classify_tool_circuit_failure(message)
    assert should_record is False
    assert error_type == expected_type


@pytest.mark.parametrize(
    ("message", "expected_type"),
    [
        ("TIMED OUT after 30s", "timeout"),
        ("Connection Refused: backend unreachable", "connection"),
    ],
)
def test_infrastructure_classification_is_case_insensitive(message, expected_type):
    should_record, error_type = classify_tool_circuit_failure(message)
    assert should_record is True
    assert error_type == expected_type


# ---- Substring matching in real-world error strings --------------------------


def test_business_marker_matches_when_buried_in_long_message():
    """Real error messages rarely arrive as the marker alone. Verify the
    classifier picks up markers from inside a longer payload."""
    long_msg = (
        "Tool execution failed at step 3 of 5: the upstream API returned "
        "HTTP 429 with body {\"error\": \"rate limit exceeded\", \"retry_after\": 30}. "
        "Aborting after 2 retries."
    )
    should_record, error_type = classify_tool_circuit_failure(long_msg)
    assert should_record is False
    assert error_type == "throttle"


def test_infrastructure_marker_matches_when_buried_in_long_message():
    long_msg = (
        "Tool execution failed: backend returned a fatal error after 12s "
        "of waiting. Connection was reset by peer mid-stream."
    )
    should_record, error_type = classify_tool_circuit_failure(long_msg)
    assert should_record is True
    assert error_type == "connection"


# ---- Marker priority: business wins when both kinds present -----------------


def test_business_marker_wins_over_infrastructure_marker():
    """A message that says both "rate limit exceeded" (business) and
    "connection" (infrastructure) must classify as business — otherwise a
    politely-rate-limiting server gets its tools hidden, which is the bug
    `NON_CIRCUIT_FAILURE_MARKERS` exists to prevent."""
    msg = "Rate limit exceeded; check your connection retry policy."
    should_record, error_type = classify_tool_circuit_failure(msg)
    assert should_record is False
    assert error_type == "throttle"


def test_permission_wins_over_other_business_markers():
    """Within the business-failure path, the order of sub-classification
    matters. Permission keywords are checked first, so a message that
    matches multiple kinds labels as permission. Pinned because reordering
    these branches would change the metric stream that callers aggregate
    on."""
    msg = "Validation failed: permission denied for this field."
    should_record, error_type = classify_tool_circuit_failure(msg)
    assert should_record is False
    assert error_type == "permission"


def test_throttle_wins_over_not_found():
    """Pinned for the same reason as above: when both throttle and not_found
    markers appear, throttle wins because it's checked first in the source."""
    msg = "Rate limit exceeded while looking up entity (entity 42 not found)."
    should_record, error_type = classify_tool_circuit_failure(msg)
    assert should_record is False
    assert error_type == "throttle"


# ---- Unrecognized but non-trivial error --------------------------------------


def test_unrecognized_substantive_error_records_unknown():
    """A real-looking error message that doesn't match any marker — neither
    business nor infrastructure — defaults to circuit-tripping unknown.
    This is the right fail-safe direction: better to over-record (the
    breaker has its own threshold) than to silently swallow."""
    msg = "Backend returned 502: upstream returned an error response."
    should_record, error_type = classify_tool_circuit_failure(msg)
    assert should_record is True
    assert error_type == "unknown"
