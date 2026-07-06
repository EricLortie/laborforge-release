"""Tests for task priority scoring."""

from modules.tasks.priority_scores import (
    LAUNCH_CRITICAL_TASK_TYPES,
    priority_score_for_task,
)


def test_priority_score_for_task_label():
    assert priority_score_for_task("high") == 75.0
    assert priority_score_for_task("normal") == 50.0


def test_priority_score_for_task_interview_floor():
    assert priority_score_for_task("normal", "initial_behavioral_interview") == 90.0
    assert priority_score_for_task("high", "initial_behavioral_interview") == 90.0
    assert priority_score_for_task("critical", "initial_behavioral_interview") == 100.0


def test_launch_critical_task_types_includes_interviews():
    assert "initial_behavioral_interview" in LAUNCH_CRITICAL_TASK_TYPES


def test_launch_critical_task_types_includes_job_schedule_runner():
    assert "job_schedule_runner" in LAUNCH_CRITICAL_TASK_TYPES


def test_priority_score_for_job_schedule_runner_floor():
    assert priority_score_for_task("normal", "job_schedule_runner") == 78.0
    assert priority_score_for_task("low", "job_schedule_runner") == 78.0
