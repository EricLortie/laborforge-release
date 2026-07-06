"""
Tests for extended state helper functions.

Tests cover:
- get_working_memory() - Extract working memory from state
- get_context() - Extract context from state
- get_reflection() - Extract reflection from state
- create_namespaced_state_update() - Create state updates with namespacing
"""

import pytest
from unittest.mock import Mock
from langchain_core.messages import HumanMessage, AIMessage


class TestGetWorkingMemory:
    """Tests for get_working_memory() helper function."""

    def test_returns_working_memory_when_present(self):
        """Test that working memory is returned when present in state."""
        from modules.conversations.extended_state import get_working_memory

        state = {
            "messages": [],
            "working_memory": {
                "scratchpad": ["note1", "note2"],
                "todos": [{"id": 1, "task": "Test task"}],
                "active_tools": ["tool1", "tool2"],
            },
        }

        result = get_working_memory(state)

        assert result["scratchpad"] == ["note1", "note2"]
        assert result["todos"] == [{"id": 1, "task": "Test task"}]
        assert result["active_tools"] == ["tool1", "tool2"]

    def test_returns_default_values_when_missing(self):
        """Test that default values are returned when working_memory is missing."""
        from modules.conversations.extended_state import get_working_memory

        state = {"messages": []}

        result = get_working_memory(state)

        # Should return default values from legacy field fallback
        assert result["scratchpad"] == []
        assert result["todos"] == []
        assert result["todo_applied_ops"] == []
        assert result["active_tools"] == []

    def test_returns_default_values_when_none(self):
        """Test that default values are returned when working_memory is None."""
        from modules.conversations.extended_state import get_working_memory

        state = {"messages": [], "working_memory": None}

        result = get_working_memory(state)

        # Should return default values from legacy field fallback
        assert result["scratchpad"] == []
        assert result["todos"] == []


class TestGetContext:
    """Tests for get_context() helper function."""

    def test_returns_context_when_present(self):
        """Test that context is returned when present in state."""
        from modules.conversations.extended_state import get_context

        state = {
            "messages": [],
            "context": {
                "ecosystem_id": 1,
                "user_id": 42,
                "agent_id": 10,
                "conversation_id": 100,
            },
        }

        result = get_context(state)

        assert result["ecosystem_id"] == 1
        assert result["user_id"] == 42
        assert result["agent_id"] == 10
        assert result["conversation_id"] == 100

    def test_returns_default_values_when_missing(self):
        """Test that default values are returned when context is missing."""
        from modules.conversations.extended_state import get_context

        state = {"messages": []}

        result = get_context(state)

        # Should return default values from legacy field fallback
        assert result["ecosystem_id"] == 0
        assert result["user_id"] == -1
        assert result["memory_scope"] == "all"

    def test_returns_default_values_when_none(self):
        """Test that default values are returned when context is None."""
        from modules.conversations.extended_state import get_context

        state = {"messages": [], "context": None}

        result = get_context(state)

        # Should return default values from legacy field fallback
        assert result["ecosystem_id"] == 0
        assert result["user_id"] == -1


class TestGetReflection:
    """Tests for get_reflection() helper function."""

    def test_returns_reflection_when_present(self):
        """Test that reflection is returned when present in state."""
        from modules.conversations.extended_state import get_reflection

        state = {
            "messages": [],
            "reflection": {
                "quality_score": 0.85,
                "should_retry": False,
                "reflection_count": 1,
            },
        }

        result = get_reflection(state)

        assert result["quality_score"] == 0.85
        assert result["should_retry"] is False
        assert result["reflection_count"] == 1

    def test_returns_default_values_when_missing(self):
        """Test that default values are returned when reflection is missing."""
        from modules.conversations.extended_state import get_reflection

        state = {"messages": []}

        result = get_reflection(state)

        # Should return default values from legacy field fallback
        assert result["quality_score"] is None
        assert result["reflection_count"] == 0
        assert result["should_retry"] is False
        assert result["reflection_enabled"] is False
        assert result["quality_threshold"] == 0.7

    def test_returns_default_values_when_none(self):
        """Test that default values are returned when reflection is None."""
        from modules.conversations.extended_state import get_reflection

        state = {"messages": [], "reflection": None}

        result = get_reflection(state)

        # Should return default values from legacy field fallback
        assert result["quality_score"] is None
        assert result["should_retry"] is False


class TestCreateNamespacedStateUpdate:
    """Tests for create_namespaced_state_update() helper function."""

    def test_creates_update_with_working_memory(self):
        """Test creating update with working_memory namespace."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update(
            working_memory={"todos": [{"id": 1, "task": "Test"}]}
        )

        assert "working_memory" in result
        assert result["working_memory"]["todos"] == [{"id": 1, "task": "Test"}]
        # Legacy field should also be set
        assert "todos" in result
        assert result["todos"] == [{"id": 1, "task": "Test"}]

    def test_creates_update_with_context(self):
        """Test creating update with context namespace."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update(
            context={"ecosystem_id": 1, "user_id": 42}
        )

        assert "context" in result
        assert result["context"]["ecosystem_id"] == 1
        assert result["context"]["user_id"] == 42
        # Legacy fields should also be set
        assert "ecosystem_id" in result
        assert result["ecosystem_id"] == 1

    def test_creates_update_with_reflection(self):
        """Test creating update with reflection namespace."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update(
            reflection={"quality_score": 0.9, "should_retry": True}
        )

        assert "reflection" in result
        assert result["reflection"]["quality_score"] == 0.9
        # Legacy fields should also be set
        assert "quality_score" in result
        assert result["quality_score"] == 0.9

    def test_creates_update_with_multiple_namespaces(self):
        """Test creating update with multiple namespaces."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update(
            working_memory={"active_tools": ["tool1"]},
            context={"ecosystem_id": 1},
            reflection={"quality_score": 0.8},
        )

        assert "working_memory" in result
        assert "context" in result
        assert "reflection" in result
        assert result["working_memory"]["active_tools"] == ["tool1"]
        assert result["context"]["ecosystem_id"] == 1
        assert result["reflection"]["quality_score"] == 0.8

    def test_returns_empty_dict_when_no_args(self):
        """Test that empty dict is returned when no arguments provided."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update()

        assert result == {}

    def test_handles_none_values(self):
        """Test that None values are skipped."""
        from modules.conversations.extended_state import create_namespaced_state_update

        result = create_namespaced_state_update(
            working_memory=None,
            context={"ecosystem_id": 1},
        )

        assert "working_memory" not in result
        assert "context" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
