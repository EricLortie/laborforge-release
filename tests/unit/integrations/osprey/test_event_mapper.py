"""Unit tests for Osprey event mapper functions."""

from modules.integrations.osprey.event_mapper import (
    map_conversation_event,
    map_tool_event,
    map_task_event,
    map_integrity_event,
)


class TestMapConversationEvent:
    def test_basic_mapping(self):
        ev = map_conversation_event(
            event_type="conversation.turn.completed",
            ecosystem_id=42,
            agent_id=10,
            conversation_id=100,
        )
        assert ev.schema_version == "osprey_event_v1"
        assert ev.tenant.ecosystem_id == 42
        assert ev.actor.actor_type == "agent"
        assert ev.actor.agent_id == 10
        assert ev.context.conversation_id == 100
        assert ev.action.type == "conversation.turn.completed"
        assert ev.event_id  # non-empty UUID

    def test_user_actor_when_no_agent(self):
        ev = map_conversation_event(
            event_type="conversation.turn.started",
            ecosystem_id=1,
            user_id=5,
        )
        assert ev.actor.actor_type == "user"
        assert ev.actor.user_id == 5

    def test_correlation_id_propagated(self):
        ev = map_conversation_event(
            event_type="conversation.turn.started",
            ecosystem_id=1,
            correlation_id="corr-abc",
        )
        assert ev.correlation_id == "corr-abc"


class TestMapToolEvent:
    def test_basic_mapping(self):
        ev = map_tool_event(
            event_type="tool.call.completed",
            ecosystem_id=2,
            agent_id=20,
            tool_name="browser.navigate",
            risk_level="medium",
            is_side_effecting=True,
        )
        assert ev.action.name == "browser.navigate"
        assert ev.action.risk_level == "medium"
        assert ev.action.is_side_effecting is True

    def test_defaults(self):
        ev = map_tool_event(
            event_type="tool.call.requested",
            ecosystem_id=1,
        )
        assert ev.action.risk_level == "low"
        assert ev.action.is_side_effecting is False


class TestMapTaskEvent:
    def test_basic_mapping(self):
        ev = map_task_event(
            event_type="task.started",
            ecosystem_id=3,
            agent_id=30,
            task_id="task_abc",
        )
        assert ev.context.task_id == "task_abc"
        assert ev.actor.actor_type == "agent"

    def test_system_actor_when_no_agent(self):
        ev = map_task_event(
            event_type="task.failed",
            ecosystem_id=1,
        )
        assert ev.actor.actor_type == "system"


class TestMapIntegrityEvent:
    def test_basic_mapping(self):
        ev = map_integrity_event(
            event_type="integrity.report.created",
            ecosystem_id=1,
            payload={"status": "warn"},
        )
        assert ev.actor.actor_type == "system"
        assert ev.payload == {"status": "warn"}
