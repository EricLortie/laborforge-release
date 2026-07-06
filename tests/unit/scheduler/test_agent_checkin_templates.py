"""
Tests for agent_checkin_templates.py

Covers:
- build_scheduled_job_prompt() function
- Scheduled job work templates
- Followup prompt generation
"""

import pytest

from modules.scheduler.agent_checkin_templates import (
    build_scheduled_job_prompt,
    SCHEDULED_JOB_WORK_WRAPPER,
    SCHEDULED_JOB_WORK_FOLLOWUP,
)


class TestBuildScheduledJobPrompt:
    """Tests for build_scheduled_job_prompt() function."""

    @pytest.mark.unit
    def test_basic_prompt_structure(self):
        """Basic prompt includes task name and task prompt."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Daily Entity Extraction",
            task_prompt="Extract entities from recent conversations.",
            tool_names=["get_ontology_stats", "recall_agent_memory"],
        )

        assert "## Scheduled Task: Daily Entity Extraction" in prompt
        assert "Extract entities from recent conversations." in prompt

    @pytest.mark.unit
    def test_tool_names_included_as_preferred_tools(self):
        """Tool names are surfaced as a preferred-tools hint in the prompt."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="Do something.",
            tool_names=["zebra_tool", "alpha_tool"],
        )

        # Tool names are intentionally surfaced as a preference hint; the bound
        # tool schemas themselves still arrive via LangGraph bind_tools().
        assert "Preferred tools for this task:" in prompt
        assert "zebra_tool" in prompt
        assert "alpha_tool" in prompt

    @pytest.mark.unit
    def test_empty_tool_list_works(self):
        """Empty tool list doesn't cause issues."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="Do something.",
            tool_names=[],
        )

        assert "## Scheduled Task: Test Task" in prompt
        assert "Do something." in prompt

    @pytest.mark.unit
    def test_none_tool_list_works(self):
        """None tool list doesn't cause issues."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="Do something.",
            tool_names=None,
        )

        assert "## Scheduled Task: Test Task" in prompt

    @pytest.mark.unit
    def test_task_prompt_is_stripped(self):
        """Task prompt whitespace is stripped."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="  \n  Do something with whitespace.  \n  ",
            tool_names=["tool1"],
        )

        assert "Do something with whitespace." in prompt
        assert "  \n  Do something" not in prompt

    @pytest.mark.unit
    def test_followup_differs_from_initial(self):
        """Followup re-states the task under a continuation framing, distinct from the first run."""
        initial = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="Do something detailed with many instructions.",
            tool_names=["tool1", "tool2", "tool3"],
            is_followup=False,
        )

        followup = build_scheduled_job_prompt(
            task_display_name="Test Task",
            task_prompt="Do something detailed with many instructions.",
            tool_names=["tool1", "tool2", "tool3"],
            is_followup=True,
        )

        # Both carry the task itself; the followup deliberately re-states it so
        # the agent doesn't drift into meta-audit / status-report mode.
        assert "Do something detailed with many instructions." in initial
        assert "Do something detailed with many instructions." in followup

        # First run frames as a fresh task; the followup frames as a continuation.
        assert "## Scheduled Task:" in initial
        assert "## Continuing:" in followup
        assert "meta-audit" in followup
        assert "meta-audit" not in initial

    @pytest.mark.unit
    def test_followup_prompt_structure(self):
        """Followup prompt has the continuation structure and carries the task."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Weekly Audit",
            task_prompt="Audit everything.",
            tool_names=["audit_tool"],
            is_followup=True,
        )

        assert "## Continuing: Weekly Audit" in prompt
        # The task itself is re-stated (not replaced by a generic status report)
        assert "Audit everything." in prompt
        # ...and the followup closes with its execute-or-blocker guidance
        assert "structured blocker" in prompt

    @pytest.mark.unit
    def test_followup_includes_tool_names(self):
        """Followup prompt also surfaces preferred tool names when provided."""
        prompt = build_scheduled_job_prompt(
            task_display_name="Test",
            task_prompt="Task content",
            tool_names=["tool1", "tool2"],
            is_followup=True,
        )

        assert "Preferred tools for this task:" in prompt
        assert "tool1" in prompt
        assert "tool2" in prompt

    @pytest.mark.unit
    def test_multiline_task_prompt_preserved(self):
        """Multiline task prompts are preserved."""
        task_prompt = """Step 1: Do this.

Step 2: Do that.

Step 3: Report results."""

        prompt = build_scheduled_job_prompt(
            task_display_name="Multi-step Task",
            task_prompt=task_prompt,
            tool_names=["tool1"],
        )

        assert "Step 1: Do this." in prompt
        assert "Step 2: Do that." in prompt
        assert "Step 3: Report results." in prompt


class TestScheduledJobTemplates:
    """Tests for the template constants."""

    @pytest.mark.unit
    def test_wrapper_template_has_placeholders(self):
        """Wrapper template has required placeholders."""
        assert "{task_display_name}" in SCHEDULED_JOB_WORK_WRAPPER
        assert "{task_prompt}" in SCHEDULED_JOB_WORK_WRAPPER

    @pytest.mark.unit
    def test_followup_template_has_placeholder(self):
        """Followup template has task_display_name placeholder."""
        assert "{task_display_name}" in SCHEDULED_JOB_WORK_FOLLOWUP

    @pytest.mark.unit
    def test_wrapper_is_formattable(self):
        """Wrapper template can be formatted with the full placeholder set."""
        formatted = SCHEDULED_JOB_WORK_WRAPPER.format(
            task_display_name="Test",
            task_prompt="Do something.",
            tool_guidance="Preferred tools for this task: alpha",
            contract_guidance="",
        )
        assert "Test" in formatted
        assert "Do something." in formatted
        assert "Preferred tools for this task: alpha" in formatted

    @pytest.mark.unit
    def test_followup_is_formattable(self):
        """Followup template can be formatted with the full placeholder set."""
        formatted = SCHEDULED_JOB_WORK_FOLLOWUP.format(
            task_display_name="Test",
            task_prompt="Continue the work.",
            tool_guidance="",
            contract_guidance="",
        )
        assert "Test" in formatted
        assert "Continue the work." in formatted

    @pytest.mark.unit
    def test_templates_are_concise(self):
        """Templates stay bounded (modern approach) — not walls of text.

        The followup is intentionally longer than the wrapper: it re-states the
        task and adds anti-meta-audit continuation guidance (see
        build_scheduled_job_prompt). These bounds guard against runaway bloat,
        not the deliberate expansion.
        """
        assert len(SCHEDULED_JOB_WORK_WRAPPER) < 500
        assert len(SCHEDULED_JOB_WORK_FOLLOWUP) < 600
