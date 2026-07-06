"""Unit tests for behavioral interview helpers."""

from types import SimpleNamespace

from modules.services.behavioral_interview_service import (
    build_interview_deferral_result,
    get_interview_max_attempts,
    interview_attempts_exhausted,
    interview_journal_type,
    resolve_interview_journal_type,
    should_retry_interview,
)


def test_interview_journal_type_is_per_subject():
    assert interview_journal_type(42) == "interview_42"


def test_resolve_interview_journal_type_only_for_interview_tasks():
    assert resolve_interview_journal_type(
        "initial_behavioral_interview",
        {"target_agent_id": 9},
    ) == "interview_9"
    assert resolve_interview_journal_type("agent_check_in", {"target_agent_id": 9}) is None


def test_build_interview_deferral_result_includes_partial_tool_results():
    result = build_interview_deferral_result(
        conversation_id=13,
        target_agent_id=4,
        failure_class="no_durable_reply",
        streamed_error="timeout",
    )

    assert result["deferred"] is True
    assert result["conversation_id"] == 13
    assert result["tool_results"]["partial"] is True
    assert result["tool_results"]["failure_class"] == "no_durable_reply"


def test_should_retry_interview_until_max_attempts(monkeypatch):
    monkeypatch.setenv("BEHAVIORAL_INTERVIEW_MAX_ATTEMPTS", "3")
    task = SimpleNamespace(
        task_type="initial_behavioral_interview",
        max_retries=3,
        retry_count=1,
        task_metadata={"interview_attempts": 1},
    )
    assert should_retry_interview(task) is True

    task.task_metadata = {"interview_attempts": 3}
    task.retry_count = 3
    assert should_retry_interview(task) is False
    assert interview_attempts_exhausted(task) is True


def test_get_interview_max_attempts_prefers_task_max_retries():
    task = SimpleNamespace(max_retries=5)
    assert get_interview_max_attempts(task) == 5
