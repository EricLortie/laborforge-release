"""
Unit Tests for UnifiedPromptBuilder

Tests the unified prompt assembly system that provides a single source of truth
for all prompt construction across single-agent conversations.

Test Coverage:
- Canonical assembly order (22 sections, cache-first layout)
- Protected vs truncatable sections
- Individual section builders (including new ecosystem_resources, tool_strategy, conversation_stage)
- Integration with PromptBudgetManager
- Debugging helpers
- Enhanced scratchpad with pending work tracking
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from typing import Dict, Any

from modules.conversations.unified_prompt_builder import (
    UnifiedPromptBuilder,
    PromptSections,
)
from modules.conversations.prompt_budget import PromptBudgetManager, PromptBudgetConfig


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    return db


@pytest.fixture
def mock_agent():
    """Create a mock agent."""
    agent = Mock()
    agent.id = 1
    agent.name = "Test Agent"
    agent.ecosystem_id = 1
    agent.instructions = "You are a helpful assistant."
    agent.persona = None
    agent.provider = "openai"
    agent.model = "gpt-4"
    agent.settings = {}
    agent.use_structured_output = False
    agent.focus_status = None
    return agent


@pytest.fixture
def mock_conversation():
    """Create a mock conversation."""
    conversation = Mock()
    conversation.id = 1
    conversation.agent_id = 1
    conversation.ecosystem_id = 1
    conversation.conversation_type = "user-agent"
    conversation.conversation_metadata = {
        "source": "chat_interface",
    }
    return conversation


@pytest.fixture
def mock_budget_manager():
    """Create a mock budget manager."""
    manager = MagicMock(spec=PromptBudgetManager)
    manager.config = PromptBudgetConfig()

    def mock_enforce_budget(**kwargs):
        # Return sections as-is with metadata
        result = dict(kwargs)
        result["total_tokens"] = 1000
        result["budget_used_pct"] = 25.0
        result["truncated_sections"] = []
        return result

    manager.enforce_budget.side_effect = mock_enforce_budget
    manager.summarize_tools.return_value = "## Tools\n- tool1\n- tool2"
    return manager


@pytest.fixture
def mock_state():
    """Create a mock agent state."""
    return {
        "messages": [],
        "scratchpad": [],
        "todos": [],
        "iteration_count": 0,
        "max_iterations": 10,
        "ecosystem_id": 1,
        "user_id": 1,
        "interaction_context": None,
    }


# ============================================================================
# PROMPT SECTIONS TESTS
# ============================================================================

def test_prompt_sections_to_dict():
    """Test PromptSections converts to dictionary correctly."""
    sections = PromptSections(
        modality_context="Voice mode active",
        alerts="## Alerts\n- Test alert",
        platform_prompt="Platform base prompt",
        agent_instructions="Agent instructions",
        agent_voice_contract="## Agent Voice Contract",
        ecosystem_resources="## Resources",
        tool_strategy="## Tool Strategy",
    )

    result = sections.to_dict()

    assert result["modality_context"] == "Voice mode active"
    assert result["alerts"] == "## Alerts\n- Test alert"
    assert result["platform_prompt"] == "Platform base prompt"
    assert result["agent_instructions"] == "Agent instructions"
    assert result["agent_voice_contract"] == "## Agent Voice Contract"
    assert result["ecosystem_resources"] == "## Resources"
    assert result["tool_strategy"] == "## Tool Strategy"
    assert len(result) == 24  # All 24 sections in the cache-first layout (added resumption_context + operating_mode_posture)


def test_prompt_sections_defaults_to_empty():
    """Test PromptSections defaults all fields to empty strings."""
    sections = PromptSections()
    result = sections.to_dict()

    for key, value in result.items():
        assert value == "", f"Expected {key} to be empty string"


# ============================================================================
# ASSEMBLY ORDER TESTS
# ============================================================================

def test_assembly_order_is_canonical():
    """Test that assembly order follows the canonical cache-first 23-section layout."""
    expected_order = [
        # PLATFORM PREFIX (cross-agent stable)
        "platform_prompt",
        "instance_context",
        # AGENT PREFIX (stable per agent)
        "agent_identity",
        "agent_instructions",
        "agent_voice_contract",
        # ECOSYSTEM CONTEXT (stable per ecosystem)
        "ecosystem_prompt",
        "ecosystem_system_delta",
        "ecosystem_resources",
        "agent_capabilities",
        # PLATFORM TEMPLATES (stable)
        "behavior_guidelines",
        "tool_strategy",
        "tool_descriptions",
        "structured_output_instructions",
        # STABLE MEMORY (cache-stable within a conversation)
        "memory_stable",
        # CONVERSATION-STABLE
        "audience_context",
        "modality_context",
        "interaction_context",
        "conversation_context",
        # TURN-DYNAMIC (no cache)
        "alerts",
        "security_context",
        "memory_context",
        "operating_mode_posture",
        "resumption_context",
        "scratchpad",
    ]

    assert UnifiedPromptBuilder.ASSEMBLY_ORDER == expected_order


def test_analyzer_expected_assembly_order_matches_builder():
    """The package analyzer keeps a DB-free duplicate of ASSEMBLY_ORDER
    (analyzer.EXPECTED_ASSEMBLY_ORDER) for its composition drift check. Guard the
    mirror in CI so it can't silently drift from the builder — previously a drift
    surfaced only as a seed-time ASSEMBLY_ORDER_DRIFT escalate (and as a stale
    mirror missing operating_mode_posture)."""
    from modules.import_package.analyzer import EXPECTED_ASSEMBLY_ORDER

    assert UnifiedPromptBuilder.ASSEMBLY_ORDER == EXPECTED_ASSEMBLY_ORDER


def test_get_assembly_order_returns_copy(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that get_assembly_order returns a copy, not the original list."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    order1 = builder.get_assembly_order()
    order2 = builder.get_assembly_order()

    assert order1 == order2
    assert order1 is not order2  # Should be different objects


# ============================================================================
# SECTION BUILDER TESTS
# ============================================================================

def test_build_agent_instructions_uses_instructions(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that agent instructions come from agent.instructions."""
    mock_agent.instructions = "Custom instructions"
    mock_agent.persona = "Fallback persona"

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_instructions()
    assert "Custom instructions" in result


def test_build_agent_instructions_falls_back_to_persona(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that agent instructions fall back to persona when instructions is empty."""
    mock_agent.instructions = None
    mock_agent.persona = "Agent persona"

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_instructions()
    assert "Agent persona" in result


def test_build_agent_instructions_default_fallback(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that agent instructions have a default fallback."""
    mock_agent.instructions = None
    mock_agent.persona = None

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_instructions()
    assert "helpful AI assistant" in result


def test_build_audience_context_for_social_room(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Social rooms are not private internal conversations."""
    mock_conversation.conversation_type = "social-room"

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_audience_context()

    assert "Social room participants" in result
    assert "Preserve speaker identity" in result


def test_build_audience_context_for_mixed_group(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Mixed groups need explicit speaker identity guidance."""
    mock_conversation.conversation_type = "mixed-group"

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_audience_context()

    assert "Mixed human and agent group" in result
    assert "do not collapse agent voices into your own" in result


def test_build_agent_voice_contract_from_settings(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test that agent voice profile settings produce a stable voice contract."""
    mock_agent.settings = {
        "voice_profile": {
            "archetype": "laconic_engineer",
            "tone": {"directness": "high", "warmth": "low"},
            "diction": {"prefer": ["fixed", "implemented"], "avoid": ["certainly"]},
            "examples": [
                {"user": "Can you check the bug?", "assistant": "Found it. Null guard fails before validation."}
            ],
        }
    }

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_voice_contract(mock_state)
    assert "Agent Voice Contract" in result
    assert "laconic_engineer" in result
    assert "directness" in result


def test_prompt_budget_tracks_voice_contract_truncation():
    """Voice contract must participate in budget caps and truncation telemetry."""
    config = PromptBudgetConfig(agent_voice_contract=1)
    manager = PromptBudgetManager(
        provider="unknown",
        model="unknown",
        total_budget=1,
        custom_config=config,
    )

    result = manager.enforce_budget(
        agent_voice_contract="This is a long voice profile contract that should exceed the tiny cap.",
    )

    assert "agent_voice_contract" in result["section_token_counts"]
    assert "agent_voice_contract" in result["truncated_sections"]


def test_build_audience_context_for_public(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test audience context for public conversations."""
    mock_conversation.conversation_metadata = {"is_public": True}

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_audience_context()
    assert "Public" in result or "public" in result.lower()


def test_build_interaction_context_with_authenticated_user(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test interaction context for authenticated users."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {
        "interaction_context": {
            "conversation": {"access_level": "private"},
            "speaker": {
                "kind": "authenticated",
                "display_name": "Test User",
                "user_id": 123,
            },
        }
    }

    result = builder._build_interaction_context(state)
    assert "Test User" in result
    assert "123" in result or "User ID" in result


def test_build_interaction_context_with_guest(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test interaction context for guest users."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {
        "interaction_context": {
            "speaker": {
                "kind": "guest",
                "display_name": "Anonymous",
            },
        }
    }

    result = builder._build_interaction_context(state)
    assert "guest" in result.lower()


def test_build_interaction_context_empty_state(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test interaction context returns empty when no conversation type and no speaker state."""
    # Clear the default conversation_type so only state-driven content can appear.
    mock_conversation.conversation_type = None

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_interaction_context({})
    assert result == ""


# ============================================================================
# ALERT CONTEXT TESTS
# ============================================================================

def test_build_alert_context_calls_service(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that alert context calls AlertContextService."""
    with patch("modules.services.alert_context_service.AlertContextService") as mock_service_class:
        mock_service = MagicMock()
        mock_service.get_alert_context_for_agent.return_value = "## Alerts\n- Critical issue"
        mock_service_class.return_value = mock_service

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_alert_context()

        mock_service.get_alert_context_for_agent.assert_called_once()
        assert "Critical issue" in result


def test_build_alert_context_handles_errors(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test that alert context handles service errors gracefully."""
    with patch("modules.services.alert_context_service.AlertContextService") as mock_service_class:
        mock_service_class.side_effect = Exception("Service unavailable")

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_alert_context()
        assert result == ""  # Should return empty on error


# ============================================================================
# SCRATCHPAD TESTS
# ============================================================================

def test_build_scratchpad_context_with_todos(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test scratchpad context includes todos."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {
        "todos": [
            {"id": "1", "content": "First task", "status": "pending"},
            {"id": "2", "content": "Second task", "status": "completed"},
        ],
        "scratchpad": [],
    }

    result = builder._build_scratchpad_context(state)
    assert "First task" in result
    assert "Second task" in result


def test_build_scratchpad_context_empty(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test scratchpad context with empty state."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {"todos": [], "scratchpad": []}
    result = builder._build_scratchpad_context(state)
    assert result == ""


def test_build_scratchpad_context_with_work_status_summary(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test scratchpad context includes work status summary."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {
        "todos": [
            {"id": "1", "content": "Task 1", "status": "pending"},
            {"id": "2", "content": "Task 2", "status": "in_progress"},
            {"id": "3", "content": "Task 3", "status": "pending"},
            {"id": "4", "content": "Task 4", "status": "blocked"},
        ],
        "scratchpad": [],
    }

    result = builder._build_scratchpad_context(state)
    assert "1 in progress" in result
    assert "2 pending" in result
    assert "1 blocked" in result


# ============================================================================
# ECOSYSTEM RESOURCES TESTS
# ============================================================================

def test_build_ecosystem_resources_with_documents(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test ecosystem resources includes document count."""
    # Mock the Content query (doc_count = 25)
    mock_content_query = MagicMock()
    mock_content_query.filter.return_value.filter.return_value.count.return_value = 25

    # Mock the EcosystemVectorCollection query
    mock_collection_query = MagicMock()
    mock_collection_query.filter.return_value.all.return_value = [Mock(), Mock()]

    # Mock the Agent query for peer_count (no peers in this test)
    mock_agent_query = MagicMock()
    mock_agent_query.filter.return_value.filter.return_value.filter.return_value.count.return_value = 0
    mock_agent_query.filter.return_value.filter.return_value.filter.return_value.order_by.return_value.all.return_value = []

    def mock_query(model):
        if model.__name__ == "Content":
            return mock_content_query
        elif model.__name__ == "EcosystemVectorCollection":
            return mock_collection_query
        elif model.__name__ == "Agent":
            return mock_agent_query
        return MagicMock()

    mock_db.query.side_effect = mock_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_ecosystem_resources()

    assert "Ecosystem Resources" in result
    assert "25" in result or "indexed documents" in result.lower()


def test_build_ecosystem_resources_with_other_agents(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test ecosystem resources lists other agents for collaboration awareness.

    Under the JIT peer-inline threshold (≤5 peers render inline); above that the
    prompt collapses to a count + discovery-handle guidance.
    """
    # Mock other agents with slug attributes (code renders `(@slug)`)
    other_agent1 = Mock()
    other_agent1.name = "Helper Agent"
    other_agent1.slug = "helper-agent"
    other_agent1.role = "assistant"

    other_agent2 = Mock()
    other_agent2.name = "Researcher"
    other_agent2.slug = "researcher"
    other_agent2.role = "researcher"

    # Setup query mocks
    mock_content_query = MagicMock()
    mock_content_query.filter.return_value.filter.return_value.count.return_value = 0

    mock_collection_query = MagicMock()
    mock_collection_query.filter.return_value.all.return_value = []

    # Peer_count is 2 (<= JIT threshold 5), so peers render inline.
    mock_agent_query = MagicMock()
    mock_agent_query.filter.return_value.filter.return_value.filter.return_value.count.return_value = 2
    mock_agent_query.filter.return_value.filter.return_value.filter.return_value.order_by.return_value.all.return_value = [
        other_agent1, other_agent2
    ]

    def mock_query(model):
        if model.__name__ == "Content":
            return mock_content_query
        elif model.__name__ == "EcosystemVectorCollection":
            return mock_collection_query
        elif model.__name__ == "Agent":
            return mock_agent_query
        return MagicMock()

    mock_db.query.side_effect = mock_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_ecosystem_resources()

    assert "Helper Agent" in result
    assert "Researcher" in result


def test_build_ecosystem_resources_empty_ecosystem(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test ecosystem resources returns empty for ecosystem with no resources."""
    mock_agent.ecosystem_id = None

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_ecosystem_resources()
    assert result == ""


def test_build_ecosystem_resources_handles_errors(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test ecosystem resources handles database errors gracefully."""
    mock_db.query.side_effect = Exception("Database error")

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_ecosystem_resources()
    assert result == ""


# ============================================================================
# TOOL STRATEGY TESTS
# ============================================================================

def test_build_tool_strategy_returns_template(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test tool strategy returns the template content."""
    with patch("modules.conversations.prompt_templates.get_tool_strategy") as mock_get:
        mock_get.return_value = "## Tool Usage Strategy\n- Use tools wisely"

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_tool_strategy()

        mock_get.assert_called_once_with(
            ecosystem_id=mock_agent.ecosystem_id,
            concise=False,
        )
        assert "Tool Usage Strategy" in result


def test_build_tool_strategy_handles_errors(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test tool strategy handles import/call errors gracefully."""
    with patch("modules.conversations.prompt_templates.get_tool_strategy") as mock_get:
        mock_get.side_effect = Exception("Template not found")

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_tool_strategy()
        assert result == ""


# ============================================================================
# CONVERSATION STAGE TESTS
# ============================================================================

def test_build_conversation_stage_opening(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test conversation stage identifies opening phase (0-2 messages)."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    # Create proper mock messages with content attribute
    mock_msg1 = Mock()
    mock_msg1.content = "Hello"
    mock_msg1.tool_calls = []
    mock_msg2 = Mock()
    mock_msg2.content = "Hi there"
    mock_msg2.tool_calls = []

    state = {"messages": [mock_msg1, mock_msg2]}  # 2 messages
    result = builder._build_conversation_stage(state)

    assert "Opening" in result
    assert "2" in result  # Message count


def _create_mock_message(content: str = "Test message", tool_calls: list = None):
    """Helper to create properly structured mock messages for conversation stage tests."""
    msg = Mock()
    msg.content = content
    msg.tool_calls = tool_calls or []
    return msg


def test_build_conversation_stage_exploration(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test conversation stage identifies exploration phase (3-10 messages)."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {"messages": [_create_mock_message(f"msg {i}") for i in range(5)]}  # 5 messages
    result = builder._build_conversation_stage(state)

    assert "Exploration" in result
    assert "5" in result  # Message count


def test_build_conversation_stage_established(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test conversation stage identifies established phase (>10 messages)."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {"messages": [_create_mock_message(f"msg {i}") for i in range(15)]}  # 15 messages
    result = builder._build_conversation_stage(state)

    assert "Established" in result
    assert "15" in result  # Message count


def test_build_conversation_stage_empty_messages(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test conversation stage returns empty for no messages."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    state = {"messages": []}
    result = builder._build_conversation_stage(state)

    assert result == ""


def test_build_conversation_stage_detects_recent_errors(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test conversation stage detects recent errors in messages."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    # Create mock messages with error content
    msg1 = _create_mock_message("Normal message")
    msg2 = _create_mock_message("[ERROR] Something failed")  # Use [ERROR] format
    msg3 = _create_mock_message("Another message")

    state = {"messages": [msg1, msg2, msg3]}
    result = builder._build_conversation_stage(state)

    assert "error" in result.lower() or "potential" in result.lower()


# ============================================================================
# BEHAVIOR GUIDELINES TESTS
# ============================================================================

def test_build_behavior_guidelines_calls_template(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test behavior guidelines calls the template function."""
    with patch("modules.conversations.prompt_templates.get_behavior_guidelines") as mock_guidelines:
        with patch("modules.conversations.prompt_templates.get_response_format_hint") as mock_format:
            mock_guidelines.return_value = "## Response Guidelines\n- Be helpful"
            mock_format.return_value = ""

            builder = UnifiedPromptBuilder(
                db=mock_db,
                agent=mock_agent,
                conversation=mock_conversation,
                budget_manager=mock_budget_manager,
            )

            state = {}
            result = builder._build_behavior_guidelines(state)

            mock_guidelines.assert_called_once()
            assert "Response Guidelines" in result


def test_build_behavior_guidelines_adds_format_hint_for_social(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test behavior guidelines adds format hint for social context."""
    mock_conversation.conversation_metadata = {
        "conversation_context": {"mode": "social"}
    }

    with patch("modules.conversations.prompt_templates.get_behavior_guidelines") as mock_guidelines:
        with patch("modules.conversations.prompt_templates.get_response_format_hint") as mock_format:
            mock_guidelines.return_value = "Guidelines"
            mock_format.return_value = "Keep it social and casual"

            builder = UnifiedPromptBuilder(
                db=mock_db,
                agent=mock_agent,
                conversation=mock_conversation,
                budget_manager=mock_budget_manager,
            )

            state = {}
            result = builder._build_behavior_guidelines(state)

            mock_format.assert_called_with("social")
            assert "social" in result.lower() or "casual" in result.lower()


# ============================================================================
# AGENT CAPABILITIES TESTS
# ============================================================================

@pytest.mark.skip(reason="Test uses incorrect model names and needs rewrite for AgentJobAssignment->JobInstall->JobRelease->JobTemplate chain")
def test_build_agent_capabilities_with_jobs(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test agent capabilities lists assigned job templates."""
    # Mock job assignment
    mock_assignment = Mock()
    mock_assignment.job_template_id = 1

    # Mock job template
    mock_template = Mock()
    mock_template.id = 1
    mock_template.display_name = "Memory Manager"
    mock_template.slug = "memory-manager"
    mock_template.description = "Manages agent memory and recall"

    # Setup query mocks
    mock_assignment_query = MagicMock()
    mock_assignment_query.filter.return_value.order_by.return_value.all.return_value = [mock_assignment]

    mock_template_query = MagicMock()
    mock_template_query.filter.return_value.all.return_value = [mock_template]

    def mock_query(model):
        if model.__name__ == "JobAssignment":
            return mock_assignment_query
        elif model.__name__ == "JobTemplate":
            return mock_template_query
        return MagicMock()

    mock_db.query.side_effect = mock_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_capabilities()

    assert "Your Capabilities" in result
    assert "Memory Manager" in result
    assert "memory" in result.lower()


def test_build_agent_capabilities_no_jobs(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test agent capabilities returns empty when no jobs assigned."""
    mock_assignment_query = MagicMock()
    mock_assignment_query.filter.return_value.order_by.return_value.all.return_value = []

    mock_db.query.return_value = mock_assignment_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_capabilities()
    assert result == ""


@pytest.mark.skip(reason="Test uses incorrect model names and needs rewrite for AgentJobAssignment->JobInstall->JobRelease->JobTemplate chain")
def test_build_agent_capabilities_truncates_long_descriptions(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test agent capabilities truncates descriptions over 150 chars."""
    mock_assignment = Mock()
    mock_assignment.job_template_id = 1

    mock_template = Mock()
    mock_template.id = 1
    mock_template.display_name = "Test Job"
    mock_template.slug = "test-job"
    mock_template.description = "A" * 200  # 200 characters

    mock_assignment_query = MagicMock()
    mock_assignment_query.filter.return_value.order_by.return_value.all.return_value = [mock_assignment]

    mock_template_query = MagicMock()
    mock_template_query.filter.return_value.all.return_value = [mock_template]

    def mock_query(model):
        if model.__name__ == "JobAssignment":
            return mock_assignment_query
        elif model.__name__ == "JobTemplate":
            return mock_template_query
        return MagicMock()

    mock_db.query.side_effect = mock_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_agent_capabilities()

    # Should be truncated with "..."
    assert "..." in result
    # Should not contain all 200 characters
    assert "A" * 200 not in result


# ============================================================================
# FULL BUILD TESTS
# ============================================================================

def test_build_calls_budget_manager(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test that build() calls budget manager with all sections."""
    with patch.object(UnifiedPromptBuilder, "_build_modality_context", return_value=""):
        with patch.object(UnifiedPromptBuilder, "_build_alert_context", return_value=""):
            with patch.object(UnifiedPromptBuilder, "_load_platform_prompt", return_value="system"):
                with patch.object(UnifiedPromptBuilder, "_load_ecosystem_prompt", return_value="ecosystem"):
                    with patch.object(UnifiedPromptBuilder, "_load_ecosystem_system_delta", return_value=""):
                        builder = UnifiedPromptBuilder(
                            db=mock_db,
                            agent=mock_agent,
                            conversation=mock_conversation,
                            budget_manager=mock_budget_manager,
                        )

                        builder.build(mock_state)

                        mock_budget_manager.enforce_budget.assert_called_once()


def test_build_returns_assembled_prompt(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test that build() returns assembled prompt string."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    with patch.object(builder, "_build_modality_context", return_value=""):
        with patch.object(builder, "_build_alert_context", return_value="## Alerts"):
            with patch.object(builder, "_load_platform_prompt", return_value="System"):
                with patch.object(builder, "_load_ecosystem_prompt", return_value=""):
                    with patch.object(builder, "_load_ecosystem_system_delta", return_value=""):
                        with patch.object(builder, "_build_audience_context", return_value=""):
                            with patch.object(builder, "_build_interaction_context", return_value=""):
                                with patch.object(builder, "_build_agent_instructions", return_value="Instructions"):
                                    with patch.object(builder, "_build_conversation_context", return_value=""):
                                        with patch.object(builder, "_build_memory_context", return_value=""):
                                            result = builder.build(mock_state)

    assert isinstance(result, str)
    assert len(result) > 0


def test_build_includes_scratchpad_when_enabled(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test that build includes scratchpad when enabled."""
    mock_state["todos"] = [{"id": "1", "content": "Test todo", "status": "pending"}]

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    with patch.object(builder, "_build_modality_context", return_value=""):
        with patch.object(builder, "_build_alert_context", return_value=""):
            with patch.object(builder, "_load_platform_prompt", return_value=""):
                with patch.object(builder, "_load_ecosystem_prompt", return_value=""):
                    with patch.object(builder, "_load_ecosystem_system_delta", return_value=""):
                        result = builder.build(mock_state, include_scratchpad=True)

    # Check that scratchpad was included in the budget call
    call_kwargs = mock_budget_manager.enforce_budget.call_args[1]
    assert "scratchpad" in call_kwargs


def test_build_excludes_scratchpad_when_disabled(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test that build excludes scratchpad when disabled."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    with patch.object(builder, "_build_modality_context", return_value=""):
        with patch.object(builder, "_build_alert_context", return_value=""):
            with patch.object(builder, "_load_platform_prompt", return_value=""):
                with patch.object(builder, "_load_ecosystem_prompt", return_value=""):
                    with patch.object(builder, "_load_ecosystem_system_delta", return_value=""):
                        result = builder.build(mock_state, include_scratchpad=False)

    # Check that scratchpad was empty in the budget call
    call_kwargs = mock_budget_manager.enforce_budget.call_args[1]
    assert call_kwargs.get("scratchpad", "") == ""


# ============================================================================
# DEBUGGING HELPER TESTS
# ============================================================================

def test_get_raw_sections_before_build(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test get_raw_sections returns None before build."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    assert builder.get_raw_sections() is None


def test_get_budgeted_sections_before_build(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test get_budgeted_sections returns None before build."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    assert builder.get_budgeted_sections() is None


def test_get_raw_sections_after_build(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test get_raw_sections returns sections after build."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    with patch.object(builder, "_build_modality_context", return_value=""):
        with patch.object(builder, "_build_alert_context", return_value=""):
            with patch.object(builder, "_load_platform_prompt", return_value="test"):
                with patch.object(builder, "_load_ecosystem_prompt", return_value=""):
                    with patch.object(builder, "_load_ecosystem_system_delta", return_value=""):
                        builder.build(mock_state)

    raw = builder.get_raw_sections()
    assert raw is not None
    assert isinstance(raw, dict)
    assert "platform_prompt" in raw


def test_get_budgeted_sections_after_build(mock_db, mock_agent, mock_conversation, mock_budget_manager, mock_state):
    """Test get_budgeted_sections returns budget result after build."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    with patch.object(builder, "_build_modality_context", return_value=""):
        with patch.object(builder, "_build_alert_context", return_value=""):
            with patch.object(builder, "_load_platform_prompt", return_value=""):
                with patch.object(builder, "_load_ecosystem_prompt", return_value=""):
                    with patch.object(builder, "_load_ecosystem_system_delta", return_value=""):
                        builder.build(mock_state)

    budgeted = builder.get_budgeted_sections()
    assert budgeted is not None
    assert "total_tokens" in budgeted
    assert "budget_used_pct" in budgeted


# ============================================================================
# PROTECTED SECTIONS TESTS
# ============================================================================

def test_protected_sections_in_config():
    """Test that PromptBudgetConfig has protected section properties."""
    config = PromptBudgetConfig()

    # Check protected sections exist
    assert hasattr(config, "modality_context")
    assert hasattr(config, "alerts")
    assert hasattr(config, "audience_context")
    assert hasattr(config, "interaction_context")
    assert hasattr(config, "instance_context")  # env/capabilities, protected as factual
    assert hasattr(config, "agent_identity")
    assert hasattr(config, "security_context")

    # Check protected_total property. Must enumerate every protected section
    # (mirrors PromptBudgetManager.enforce_budget's protected_counts), including
    # operating_mode_posture — a protected section added after this test was
    # first written.
    assert config.protected_total > 0
    assert config.protected_total == (
        config.modality_context +
        config.alerts +
        config.resumption_context +
        config.operating_mode_posture +
        config.audience_context +
        config.interaction_context +
        config.instance_context +
        config.agent_identity +
        config.security_context
    )


def test_truncatable_sections_in_config():
    """Test that PromptBudgetConfig has truncatable section properties."""
    config = PromptBudgetConfig()

    # Check truncatable sections exist. Under Option A, the platform base prompt
    # lives in the admin ecosystem's `system_prompt` column but is loaded into
    # the `platform_prompt` budget slot (not a renamed config field).
    assert hasattr(config, "platform_prompt")
    assert hasattr(config, "ecosystem_prompt")
    assert hasattr(config, "scratchpad")

    # Check truncatable_total property
    assert config.truncatable_total > 0


# ============================================================================
# RESUMPTION CONTEXT TESTS (Capability B / B1a — resume-after-bug)
# ============================================================================

def test_resumption_context_empty_on_clean_turn(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """No resumption notice when the conversation has no recorded error."""
    mock_conversation.consecutive_errors = 0
    mock_conversation.last_execution_error = None
    builder = UnifiedPromptBuilder(
        db=mock_db, agent=mock_agent, conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )
    assert builder._build_resumption_context({}) == ""


def test_resumption_context_rendered_after_error(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """When resuming after a recorded error, the agent is told it is resuming and why."""
    mock_conversation.consecutive_errors = 1
    mock_conversation.last_execution_error = "rate_limited: 429 Too Many Requests"
    builder = UnifiedPromptBuilder(
        db=mock_db, agent=mock_agent, conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )
    out = builder._build_resumption_context({})
    assert "## Resumption Context" in out
    assert "resuming this task" in out.lower()
    assert "rate_limited: 429 Too Many Requests" in out


def test_resumption_context_plural_attempts(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Repeated interruptions are surfaced with their count."""
    mock_conversation.consecutive_errors = 3
    mock_conversation.last_execution_error = "transient: connection reset"
    builder = UnifiedPromptBuilder(
        db=mock_db, agent=mock_agent, conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )
    out = builder._build_resumption_context({})
    assert "3 consecutive" in out


def test_resumption_context_in_assembly_order_and_dynamic():
    """resumption_context is wired into assembly, sits before scratchpad, and is NOT cache-stable."""
    from modules.conversations.prompt_contract import STABLE_SEGMENT_KEYS

    order = UnifiedPromptBuilder.ASSEMBLY_ORDER
    assert "resumption_context" in order
    assert order.index("resumption_context") < order.index("scratchpad")
    assert "resumption_context" in PromptSections().to_dict()
    # Dynamic: must never join the cached stable prefix (it changes with error state).
    assert "resumption_context" not in STABLE_SEGMENT_KEYS


def test_resumption_context_budget_registered_as_protected():
    """The section has a protected budget entry that counts toward protected_total."""
    config = PromptBudgetConfig()
    assert config.resumption_context == 400
    # `base` is the protected set excluding the two mode/resume-only sections.
    # protected_total adds BOTH resumption_context and operating_mode_posture
    # (the latter added as a protected section after this test was written).
    base = (
        config.modality_context + config.alerts + config.audience_context
        + config.interaction_context + config.instance_context
        + config.agent_identity + config.security_context
    )
    assert config.protected_total == base + config.resumption_context + config.operating_mode_posture


# ============================================================================
# INTEGRATION CONTEXT TESTS (Dynamic Binding System)
# ============================================================================

def test_build_integration_context_empty_when_no_jobs(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test integration context is empty when agent has no integration jobs."""
    # Mock empty job assignments
    mock_job_query = MagicMock()
    mock_job_query.filter.return_value.all.return_value = []
    mock_db.query.return_value.join.return_value = mock_job_query

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_integration_context()
    assert result == ""


def test_build_integration_context_uses_registry(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test integration context iterates over BindingRegistry."""
    with patch("modules.models.BindingRegistry") as mock_registry:
        # Setup mock registry to return empty
        mock_registry.get_all.return_value = {}

        # Mock job query
        mock_job_query = MagicMock()
        mock_job_query.filter.return_value.all.return_value = []
        mock_db.query.return_value.join.return_value = mock_job_query

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        builder._build_integration_context()

        # Verify registry was queried
        mock_registry.get_all.assert_called_once()


def test_build_integration_context_handles_errors_gracefully(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test integration context returns empty on database errors."""
    mock_db.query.side_effect = Exception("Database connection failed")

    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    result = builder._build_integration_context()
    assert result == ""


def test_build_binding_section_returns_empty_for_missing_metadata(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test _build_binding_section returns empty when metadata is incomplete."""
    builder = UnifiedPromptBuilder(
        db=mock_db,
        agent=mock_agent,
        conversation=mock_conversation,
        budget_manager=mock_budget_manager,
    )

    # Metadata missing provider_model
    metadata = {
        "provider_model": None,
        "provider_id_column": "test_provider_id",
    }

    mock_binding_class = MagicMock()
    result = builder._build_binding_section(mock_binding_class, metadata)
    assert result == []


@pytest.mark.skip(reason="Test patches non-existent 'models_module' attribute - needs rewrite")
def test_build_binding_section_returns_empty_for_no_bindings(mock_db, mock_agent, mock_conversation, mock_budget_manager):
    """Test _build_binding_section returns empty when no bindings exist."""
    # Mock empty binding query
    mock_query = MagicMock()
    mock_query.join.return_value.filter.return_value.all.return_value = []
    mock_db.query.return_value = mock_query

    with patch("modules.conversations.unified_prompt_builder.models_module") as mock_models:
        mock_models.TestProvider = MagicMock()
        mock_models.TestProvider.is_active = True
        mock_models.TestProvider.id = MagicMock()

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        mock_binding_class = MagicMock()
        mock_binding_class.agent_id = 1
        mock_binding_class.test_provider_id = MagicMock()

        metadata = {
            "provider_model": "TestProvider",
            "provider_id_column": "test_provider_id",
            "requires_oauth": False,
            "prompt_section_title": "Test Access",
            "prompt_instructions": "Use test tools.",
        }

        result = builder._build_binding_section(mock_binding_class, metadata)
        assert result == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
