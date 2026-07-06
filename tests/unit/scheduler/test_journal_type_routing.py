"""
Tests for journal type routing in scheduler/__init__.py

Covers:
- Journal type selection based on task type
- Task-specific journal isolation for job_scheduled_work
- Dynamic journal type generation from schedule_key

The journal type routing ensures:
- agent_check_in tasks use "reflection" journals
- agent_autonomy_moment tasks use "autonomy" journals
- job_scheduled_work tasks use task-specific journals (task_{schedule_key})
  to prevent different scheduled tasks from accumulating in shared journals
"""

import pytest


def _get_journal_type_for_task(task_type: str, schedule_key: str = None, input_data: dict = None) -> tuple:
    """
    Test helper that replicates the journal type routing logic from scheduler/__init__.py.

    This mirrors the logic at scheduler/__init__.py lines ~2685-2710:

    if task.task_type in ("agent_check_in", "agent_autonomy_moment"):
        use_journal = True
        journal_type = "reflection" if task.task_type == "agent_check_in" else "autonomy"
    elif task.task_type == "job_scheduled_work":
        schedule_key = input_data.get("schedule_key", "default")
        use_journal = True
        journal_type = f"task_{schedule_key}"

    Returns:
        Tuple of (use_journal, journal_type)
    """
    input_data = input_data or {}

    if task_type in ("agent_check_in", "agent_autonomy_moment"):
        use_journal = True
        journal_type = "reflection" if task_type == "agent_check_in" else "autonomy"
        return use_journal, journal_type

    if task_type == "job_scheduled_work":
        schedule_key = input_data.get("schedule_key", "default")
        use_journal = True
        journal_type = f"task_{schedule_key}"
        return use_journal, journal_type

    # Default: no journal for other task types (in "auto" mode)
    return False, None


class TestJournalTypeRouting:
    """Tests for journal type selection based on task type."""

    @pytest.mark.unit
    def test_agent_check_in_uses_reflection_journal(self):
        """agent_check_in tasks use reflection journal."""
        use_journal, journal_type = _get_journal_type_for_task("agent_check_in")

        assert use_journal is True
        assert journal_type == "reflection"

    @pytest.mark.unit
    def test_agent_autonomy_moment_uses_autonomy_journal(self):
        """agent_autonomy_moment tasks use autonomy journal."""
        use_journal, journal_type = _get_journal_type_for_task("agent_autonomy_moment")

        assert use_journal is True
        assert journal_type == "autonomy"

    @pytest.mark.unit
    def test_job_scheduled_work_uses_task_specific_journal(self):
        """job_scheduled_work tasks use task-specific journals."""
        input_data = {"schedule_key": "daily_entity_extraction"}
        use_journal, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data=input_data,
        )

        assert use_journal is True
        assert journal_type == "task_daily_entity_extraction"

    @pytest.mark.unit
    def test_job_scheduled_work_with_different_schedule_keys(self):
        """Different schedule_keys produce different journal types."""
        keys = [
            "daily_entity_extraction",
            "weekly_ontology_audit",
            "monthly_consolidation",
        ]

        journal_types = set()
        for key in keys:
            _, journal_type = _get_journal_type_for_task(
                "job_scheduled_work",
                input_data={"schedule_key": key},
            )
            journal_types.add(journal_type)

        # All should be unique
        assert len(journal_types) == len(keys)
        assert journal_types == {
            "task_daily_entity_extraction",
            "task_weekly_ontology_audit",
            "task_monthly_consolidation",
        }

    @pytest.mark.unit
    def test_job_scheduled_work_missing_schedule_key_uses_default(self):
        """Missing schedule_key defaults to 'default'."""
        use_journal, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={},  # No schedule_key
        )

        assert use_journal is True
        assert journal_type == "task_default"

    @pytest.mark.unit
    def test_job_scheduled_work_none_input_data_uses_default(self):
        """None input_data defaults to 'default'."""
        use_journal, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data=None,
        )

        assert use_journal is True
        assert journal_type == "task_default"

    @pytest.mark.unit
    def test_other_task_types_do_not_use_journal(self):
        """Other task types don't use journals in auto mode."""
        other_types = [
            "user_task",
            "workflow_step",
            "notification",
            "unknown_type",
        ]

        for task_type in other_types:
            use_journal, journal_type = _get_journal_type_for_task(task_type)
            assert use_journal is False, f"Task type '{task_type}' should not use journal"
            assert journal_type is None


class TestTaskIsolation:
    """Tests verifying task isolation via separate journals."""

    @pytest.mark.unit
    def test_different_tasks_get_different_journals(self):
        """Different scheduled tasks get isolated journal types."""
        task1_input = {"schedule_key": "daily_entity_extraction"}
        task2_input = {"schedule_key": "weekly_ontology_audit"}

        _, journal1 = _get_journal_type_for_task("job_scheduled_work", input_data=task1_input)
        _, journal2 = _get_journal_type_for_task("job_scheduled_work", input_data=task2_input)

        assert journal1 != journal2
        assert journal1 == "task_daily_entity_extraction"
        assert journal2 == "task_weekly_ontology_audit"

    @pytest.mark.unit
    def test_same_task_same_journal(self):
        """Same scheduled task always gets same journal type."""
        input_data = {"schedule_key": "daily_metrics"}

        results = [
            _get_journal_type_for_task("job_scheduled_work", input_data=input_data)
            for _ in range(5)
        ]

        # All should be identical
        journal_types = [r[1] for r in results]
        assert all(jt == "task_daily_metrics" for jt in journal_types)

    @pytest.mark.unit
    def test_check_in_and_scheduled_work_use_different_journals(self):
        """Check-in and scheduled work don't share journals."""
        _, checkin_journal = _get_journal_type_for_task("agent_check_in")
        _, work_journal = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={"schedule_key": "some_task"},
        )

        assert checkin_journal == "reflection"
        assert work_journal == "task_some_task"
        assert checkin_journal != work_journal


class TestScheduleKeyFormats:
    """Tests for various schedule_key formats."""

    @pytest.mark.unit
    def test_schedule_key_with_underscores(self):
        """Schedule keys with underscores work correctly."""
        _, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={"schedule_key": "daily_entity_extraction"},
        )
        assert journal_type == "task_daily_entity_extraction"

    @pytest.mark.unit
    def test_schedule_key_with_hyphens(self):
        """Schedule keys with hyphens work correctly."""
        _, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={"schedule_key": "daily-entity-extraction"},
        )
        assert journal_type == "task_daily-entity-extraction"

    @pytest.mark.unit
    def test_schedule_key_simple(self):
        """Simple single-word schedule keys work correctly."""
        _, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={"schedule_key": "cleanup"},
        )
        assert journal_type == "task_cleanup"

    @pytest.mark.unit
    def test_schedule_key_with_numbers(self):
        """Schedule keys with numbers work correctly."""
        _, journal_type = _get_journal_type_for_task(
            "job_scheduled_work",
            input_data={"schedule_key": "hourly_check_v2"},
        )
        assert journal_type == "task_hourly_check_v2"
