"""Tests for initial_behavioral_interview conversation isolation in the scheduler."""

import pytest

from modules.services.behavioral_interview_service import (
    build_interview_deferral_result,
    resolve_interview_journal_type,
)


def _journal_type_for_journal_mode_task(
    task_type: str,
    input_data: dict | None,
    conversation_mode: str = "journal",
) -> str | None:
    """Mirror scheduler journal routing for conversation_mode == 'journal'."""
    input_data = input_data or {}
    if conversation_mode != "journal":
        return None
    if task_type == "job_scheduled_work":
        return f"task_{input_data.get('schedule_key', 'default')}"
    if task_type == "initial_behavioral_interview":
        return (
            resolve_interview_journal_type(task_type, input_data)
            or input_data.get("journal_type", "reflection")
        )
    return input_data.get("journal_type", "reflection")


@pytest.mark.unit
def test_interview_uses_per_target_journal_not_reflection():
    journal_type = _journal_type_for_journal_mode_task(
        "initial_behavioral_interview",
        {"target_agent_id": 16},
    )
    assert journal_type == "interview_16"
    assert journal_type != "reflection"


@pytest.mark.unit
def test_interview_journal_types_differ_per_subject():
    a = _journal_type_for_journal_mode_task(
        "initial_behavioral_interview",
        {"target_agent_id": 4},
    )
    b = _journal_type_for_journal_mode_task(
        "initial_behavioral_interview",
        {"target_agent_id": 9},
    )
    assert a != b


@pytest.mark.unit
def test_no_response_deferral_includes_partial_tool_results():
    result = build_interview_deferral_result(
        conversation_id=13,
        target_agent_id=16,
        failure_class="no_durable_reply",
        streamed_error="graph exited without assistant row",
        system_message_id=101,
    )

    assert result["deferred"] is True
    assert result["partial"] is True
    assert result["conversation_id"] == 13
    assert result["tool_results"]["target_agent_id"] == 16
    assert result["tool_results"]["failure_class"] == "no_durable_reply"
    assert result["tool_results"]["system_message_id"] == 101
