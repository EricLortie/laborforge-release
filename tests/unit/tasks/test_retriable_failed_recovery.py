"""Tests for generalized retriable failed-task recovery."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def failed_interview_task():
    return SimpleNamespace(
        id=59,
        task_id="initial_interview:1:16",
        task_type="initial_behavioral_interview",
        status="failed",
        retry_count=1,
        max_retries=3,
        retry_delay=300,
        last_error="no durable reply",
        function_name="execute_agent_task",
        action_type="agent_task",
        circuit_breaker_status="closed",
        input_data={"target_agent_id": 16},
        tool_results={"conversation_id": 13, "partial": True},
        task_metadata={},
    )


@pytest.fixture
def failed_generic_task():
    return SimpleNamespace(
        id=70,
        task_id="generic-task-1",
        task_type="rag_document_processing",
        status="failed",
        retry_count=1,
        max_retries=3,
        retry_delay=120,
        last_error="timeout",
        function_name="rag_document_processing",
        action_type="content",
        circuit_breaker_status="closed",
        input_data={"content_id": 5},
        tool_results=None,
        task_metadata={},
    )


@patch("modules.tasks._llm_gate.skip_if_backbone_down", return_value=None)
@patch("modules.services.behavioral_interview_service.has_completed_assessment", return_value=False)
def test_recover_retriable_failed_tasks_batch_reschedules_interview(
    _assessment,
    _backbone,
    failed_interview_task,
):
    from modules.models import Conversation, Task
    from modules.tasks.task_recovery import recover_retriable_failed_tasks_batch

    conversation = SimpleNamespace(id=13, langgraph_thread_id="old-thread")
    task_query = MagicMock()
    task_query.filter.return_value = task_query
    task_query.order_by.return_value = task_query
    task_query.limit.return_value = task_query
    task_query.all.return_value = [failed_interview_task]

    conv_query = MagicMock()
    conv_query.filter.return_value = conv_query
    conv_query.first.return_value = conversation

    db = MagicMock()

    def _query_side_effect(model):
        if model is Task:
            return task_query
        if model is Conversation:
            return conv_query
        return MagicMock()

    db.query.side_effect = _query_side_effect

    result = recover_retriable_failed_tasks_batch(db)

    assert result["recovered"] == 1
    assert failed_interview_task.status == "scheduled"
    assert failed_interview_task.scheduled_for is not None
    assert conversation.langgraph_thread_id != "old-thread"
    db.commit.assert_called_once()


@patch("modules.tasks._llm_gate.skip_if_backbone_down", return_value=None)
def test_recover_retriable_failed_tasks_batch_reschedules_generic_task(
    _backbone,
    failed_generic_task,
):
    from modules.models import Task
    from modules.tasks.task_recovery import recover_retriable_failed_tasks_batch

    task_query = MagicMock()
    task_query.filter.return_value = task_query
    task_query.order_by.return_value = task_query
    task_query.limit.return_value = task_query
    task_query.all.return_value = [failed_generic_task]

    db = MagicMock()
    db.query.side_effect = lambda model: task_query if model is Task else MagicMock()

    result = recover_retriable_failed_tasks_batch(db)

    assert result["recovered"] == 1
    assert failed_generic_task.status == "scheduled"
    db.commit.assert_called_once()


@patch("modules.tasks._llm_gate.skip_if_backbone_down", return_value=None)
@patch("modules.services.behavioral_interview_service.has_completed_assessment", return_value=True)
def test_recover_retriable_failed_tasks_batch_skips_completed_interview(
    _assessment,
    _backbone,
    failed_interview_task,
):
    from modules.models import Task
    from modules.tasks.task_recovery import recover_retriable_failed_tasks_batch

    task_query = MagicMock()
    task_query.filter.return_value = task_query
    task_query.order_by.return_value = task_query
    task_query.limit.return_value = task_query
    task_query.all.return_value = [failed_interview_task]

    db = MagicMock()
    db.query.side_effect = lambda model: task_query if model is Task else MagicMock()

    result = recover_retriable_failed_tasks_batch(db)

    assert result["recovered"] == 0
    assert result["skipped"] == 1
    assert failed_interview_task.status == "failed"
    db.commit.assert_not_called()
