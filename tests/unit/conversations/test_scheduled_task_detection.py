"""
Tests for explicit-tool-prompt detection in graph_factory.py

Covers:
- Detection of scheduled task context from conversation metadata
- Agent onboarding conversations (purpose=agent_onboarding)
- Conditions that trigger list_available_tools exclusion

The explicit-tool-prompt detection logic prevents agents from calling diagnostic tools
like list_available_tools during scheduled task execution or onboarding, which would
trigger "discovery mode" behavior instead of actually doing the work.
"""

import pytest
from types import SimpleNamespace

from modules.conversations.graph_factory import _conversation_uses_explicit_tool_prompt


def _is_scheduled_task_context(conversation_metadata: dict) -> bool:
    """Test helper wrapping production detection for metadata-only cases."""
    conversation = SimpleNamespace(
        conversation_type="user-agent",
        conversation_metadata=conversation_metadata,
    )
    return _conversation_uses_explicit_tool_prompt(conversation)


class TestScheduledTaskDetection:
    """Tests for the scheduled task detection logic."""

    @pytest.mark.unit
    def test_scheduled_run_flag_triggers_detection(self):
        """scheduled_run=True triggers scheduled task detection."""
        metadata = {"scheduled_run": True}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_scheduled_run_false_does_not_trigger(self):
        """scheduled_run=False does not trigger detection."""
        metadata = {"scheduled_run": False}
        assert _is_scheduled_task_context(metadata) is False

    @pytest.mark.unit
    def test_scheduled_job_work_flag_triggers_detection(self):
        """scheduled_job_work=True triggers scheduled task detection."""
        metadata = {"scheduled_job_work": True}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_task_type_job_scheduled_work_triggers_detection(self):
        """task_type='job_scheduled_work' triggers scheduled task detection."""
        metadata = {"task_type": "job_scheduled_work"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_task_type_agent_check_in_triggers_detection(self):
        """task_type='agent_check_in' triggers scheduled task detection."""
        metadata = {"task_type": "agent_check_in"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_task_type_agent_autonomy_moment_triggers_detection(self):
        """task_type='agent_autonomy_moment' triggers scheduled task detection."""
        metadata = {"task_type": "agent_autonomy_moment"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_task_type_conversation_analysis_triggers_detection(self):
        """task_type='conversation_analysis' triggers explicit tool prompt detection."""
        metadata = {"task_type": "conversation_analysis"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_source_workflow_agent_call_node_triggers_detection(self):
        """source='workflow_agent_call_node' triggers explicit tool prompt detection."""
        metadata = {"source": "workflow_agent_call_node"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_source_agent_task_executor_triggers_detection(self):
        """source='agent_task_executor' triggers explicit tool prompt detection."""
        metadata = {"source": "agent_task_executor"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_task_type_other_does_not_trigger(self):
        """Other task_type values do not trigger detection."""
        metadata = {"task_type": "user_initiated"}
        assert _is_scheduled_task_context(metadata) is False

    @pytest.mark.unit
    def test_empty_metadata_does_not_trigger(self):
        """Empty metadata does not trigger detection."""
        metadata = {}
        assert _is_scheduled_task_context(metadata) is False

    @pytest.mark.unit
    def test_none_metadata_does_not_trigger(self):
        """None metadata does not trigger detection."""
        conversation = SimpleNamespace(
            conversation_type="user-agent",
            conversation_metadata=None,
        )
        assert _conversation_uses_explicit_tool_prompt(conversation) is False

    @pytest.mark.unit
    def test_non_dict_metadata_does_not_trigger(self):
        """Non-dict metadata does not trigger detection."""
        conversation = SimpleNamespace(
            conversation_type="user-agent",
            conversation_metadata="not a dict",
        )
        assert _conversation_uses_explicit_tool_prompt(conversation) is False

    @pytest.mark.unit
    def test_multiple_flags_trigger_detection(self):
        """Multiple scheduled task flags still trigger detection."""
        metadata = {
            "scheduled_run": True,
            "scheduled_job_work": True,
            "task_type": "job_scheduled_work",
        }
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_unrelated_metadata_does_not_trigger(self):
        """Unrelated metadata keys do not trigger detection."""
        metadata = {
            "is_journal": True,
            "conversation_type": "journal",
            "owner_agent_id": 123,
        }
        assert _is_scheduled_task_context(metadata) is False

    @pytest.mark.unit
    def test_journal_with_scheduled_run_triggers_detection(self):
        """Journal conversation with scheduled_run flag triggers detection."""
        metadata = {
            "is_journal": True,
            "journal_type": "task_daily_entity_extraction",
            "scheduled_run": True,
        }
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_agent_onboarding_purpose_triggers_detection(self):
        """purpose='agent_onboarding' triggers explicit tool prompt detection."""
        metadata = {"purpose": "agent_onboarding"}
        assert _is_scheduled_task_context(metadata) is True

    @pytest.mark.unit
    def test_unrelated_purpose_does_not_trigger(self):
        """Unrelated purpose values do not trigger detection."""
        metadata = {"purpose": "user_support"}
        assert _is_scheduled_task_context(metadata) is False


class TestConversationMetadataSimulation:
    """Tests using simulated Conversation objects like graph_factory uses."""

    @pytest.mark.unit
    def test_conversation_with_scheduled_metadata(self):
        """Conversation object with scheduled task metadata is detected."""
        conversation = SimpleNamespace(
            id=123,
            conversation_type="journal",
            conversation_metadata={
                "scheduled_run": True,
                "task_type": "job_scheduled_work",
            }
        )

        assert _conversation_uses_explicit_tool_prompt(conversation) is True

    @pytest.mark.unit
    def test_conversation_with_regular_metadata(self):
        """Conversation object with regular metadata is not detected as scheduled."""
        conversation = SimpleNamespace(
            id=124,
            conversation_type="user-agent",
            conversation_metadata={
                "initiated_by": "user",
            }
        )

        assert _conversation_uses_explicit_tool_prompt(conversation) is False

    @pytest.mark.unit
    def test_conversation_with_none_metadata(self):
        """Conversation with None metadata is not detected as scheduled."""
        conversation = SimpleNamespace(
            id=125,
            conversation_type="user-agent",
            conversation_metadata=None,
        )

        assert _conversation_uses_explicit_tool_prompt(conversation) is False

    @pytest.mark.unit
    def test_journal_task_type_prefix_triggers_detection(self):
        """Journal conversations with task_* journal_type trigger detection."""
        conversation = SimpleNamespace(
            id=126,
            conversation_type="journal",
            conversation_metadata={"journal_type": "task_daily_entity_extraction"},
        )
        assert _conversation_uses_explicit_tool_prompt(conversation) is True

    @pytest.mark.unit
    def test_agent_task_conversation_with_task_id_triggers_detection(self):
        """agent-task conversations with task_id trigger detection."""
        conversation = SimpleNamespace(
            id=127,
            conversation_type="agent-task",
            conversation_metadata={"task_id": "abc-123"},
        )
        assert _conversation_uses_explicit_tool_prompt(conversation) is True


class TestScheduledTaskMetadataKeys:
    """Document the expected metadata keys for scheduled task detection."""

    @pytest.mark.unit
    def test_all_trigger_keys_documented(self):
        """All metadata keys that trigger scheduled task detection are documented."""
        trigger_keys = {
            "scheduled_run",
            "scheduled_job_work",
        }

        trigger_task_types = {
            "job_scheduled_work",
            "agent_check_in",
            "agent_autonomy_moment",
            "conversation_analysis",
        }

        for key in trigger_keys:
            assert _is_scheduled_task_context({key: True}) is True, \
                f"Key '{key}' should trigger detection"

        for task_type in trigger_task_types:
            assert _is_scheduled_task_context({"task_type": task_type}) is True, \
                f"task_type '{task_type}' should trigger detection"
