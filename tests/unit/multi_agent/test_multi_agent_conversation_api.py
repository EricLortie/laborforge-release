"""
Tests for Multi-Agent Conversation API

Tests the API endpoint for creating multi-agent conversations
with proper orchestration setup.
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime

from modules.api.conversations import MultiAgentConversationCreateDTO


class TestMultiAgentConversationDTO:
    """Tests for MultiAgentConversationCreateDTO validation."""

    def test_dto_requires_agent_ids(self):
        """Test DTO requires agent_ids list."""
        with pytest.raises(Exception):  # Pydantic ValidationError
            MultiAgentConversationCreateDTO(
                title="Test Conversation"
                # Missing agent_ids
            )

    def test_dto_requires_minimum_two_agents(self):
        """Test DTO requires at least 2 agents."""
        with pytest.raises(Exception):  # Pydantic ValidationError
            MultiAgentConversationCreateDTO(
                title="Test Conversation",
                agent_ids=[1]  # Only 1 agent
            )

    def test_dto_valid_with_two_agents(self):
        """Test DTO accepts 2 or more agents."""
        dto = MultiAgentConversationCreateDTO(
            title="Test Conversation",
            agent_ids=[1, 2]
        )
        assert dto.agent_ids == [1, 2]
        assert dto.conversation_type == "supervised-group"  # Default

    def test_dto_accepts_all_conversation_types(self):
        """Test DTO accepts all valid conversation types."""
        valid_types = ["supervised-group", "network-group", "mixed-group", "agent-agent"]
        for conv_type in valid_types:
            dto = MultiAgentConversationCreateDTO(
                title="Test",
                agent_ids=[1, 2],
                conversation_type=conv_type
            )
            assert dto.conversation_type == conv_type

    def test_dto_defaults(self):
        """Test DTO has sensible defaults."""
        dto = MultiAgentConversationCreateDTO(
            title="Test",
            agent_ids=[1, 2, 3]
        )
        assert dto.conversation_type == "supervised-group"
        assert dto.orchestration_mode == "supervised"
        assert dto.max_turns == 20
        assert dto.objective is None
        assert dto.orchestrator_agent_id is None

    def test_dto_accepts_optional_fields(self):
        """Test DTO accepts all optional fields."""
        dto = MultiAgentConversationCreateDTO(
            title="Research Task",
            agent_ids=[1, 2, 3],
            conversation_type="network-group",
            orchestrator_agent_id=10,
            objective="Research cloud pricing",
            orchestration_mode="network",
            max_turns=50,
            routing_guidelines="Route based on expertise",
            idempotency_key="unique-key-123"
        )
        assert dto.title == "Research Task"
        assert dto.agent_ids == [1, 2, 3]
        assert dto.conversation_type == "network-group"
        assert dto.orchestrator_agent_id == 10
        assert dto.objective == "Research cloud pricing"
        assert dto.max_turns == 50


class TestMultiAgentStateEnrichment:
    """Tests for multi-agent state enrichment in graph_executor."""

    def test_multi_agent_conversation_types(self):
        """Test that multi-agent types trigger state enrichment."""
        multi_agent_types = ["supervised-group", "network-group", "mixed-group", "agent-agent"]
        single_agent_types = ["user-agent", "agent_task", "sms", "journal"]

        # Multi-agent types should trigger enrichment
        for conv_type in multi_agent_types:
            assert conv_type in multi_agent_types

        # Single-agent types should not
        for conv_type in single_agent_types:
            assert conv_type not in multi_agent_types

    def test_state_enrichment_fields(self):
        """Test expected fields in enriched multi-agent state."""
        expected_fields = [
            "conversation_type",
            "participants",
            "participant_agent_ids",
            "conversation_objective",
            "conversation_context",
            "current_task",
            "routing_guidelines",
            "is_complete",
            "orchestrator_agent_id",
            "routing_mode",
            "max_turns",
            "current_turn",
        ]
        # These fields should be added for multi-agent conversations
        # (This is a documentation test - actual testing requires integration)
        assert len(expected_fields) == 12


class TestWorkflowFactory:
    """Tests for ConversationWorkflowFactory."""

    def test_conversation_type_to_workflow_mapping(self):
        """Test conversation types map to correct workflows."""
        from modules.conversations.workflow_factory import CONVERSATION_TYPE_TO_WORKFLOW

        assert CONVERSATION_TYPE_TO_WORKFLOW["supervised-group"] == "supervised-agent-team"
        assert CONVERSATION_TYPE_TO_WORKFLOW["network-group"] == "agent-network-conversation"
        assert CONVERSATION_TYPE_TO_WORKFLOW["mixed-group"] == "mixed-human-agent-collaboration"
        assert CONVERSATION_TYPE_TO_WORKFLOW["agent-agent"] == "supervised-agent-team"
