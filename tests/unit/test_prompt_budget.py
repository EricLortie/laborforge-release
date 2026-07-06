"""
Unit Tests for Prompt Budget Management

Tests the PromptBudgetManager system that ensures agent prompts stay within
model context windows through intelligent token management and tool summarization.

Test Coverage:
- Token counting (provider-agnostic)
- Budget enforcement and truncation
- Tool summarization and prioritization
- Dynamic context window detection
- Edge cases (empty content, oversized sections, etc.)
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from typing import List, Dict, Any

from modules.conversations.prompt_budget import (
    PromptBudgetManager,
    PromptBudgetConfig,
    TokenCounter,
    _FALLBACK_CONTEXT_WINDOWS
)


# ============================================================================
# TOKEN COUNTING TESTS
# ============================================================================

def test_token_counter_openai():
    """Test token counting for OpenAI models (tiktoken)"""
    counter = TokenCounter(provider="openai", model="test-model")
    
    text = "Hello, world! This is a test."
    tokens = counter.count_tokens(text)
    
    # Should use tiktoken for OpenAI
    assert tokens > 0
    assert tokens < len(text)  # Tokens should be less than chars


def test_token_counter_approximation_fallback():
    """Test token counting falls back to char approximation for non-OpenAI"""
    counter = TokenCounter(provider="ollama", model="test-model")
    
    text = "Hello, world! This is a test."
    tokens = counter.count_tokens(text)
    
    # Should use character approximation (4 chars per token)
    expected = len(text) // 4
    assert tokens == expected


def test_token_counter_empty_text():
    """Test token counting handles empty strings"""
    counter = TokenCounter(provider="openai", model="test-model")
    
    assert counter.count_tokens("") == 0
    assert counter.count_tokens(None) == 0


def test_token_counter_unicode():
    """Test token counting handles unicode characters"""
    counter = TokenCounter(provider="openai", model="test-model")
    
    text = "Hello 世界! 🌍"
    tokens = counter.count_tokens(text)
    
    assert tokens > 0


# ============================================================================
# BUDGET INITIALIZATION TESTS
# ============================================================================

def test_budget_manager_initialization_manual():
    """Test manual budget initialization"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    assert manager.total_budget == 8000
    assert manager.provider == "openai"
    assert manager.model == "test-model"


def test_budget_manager_initialization_dynamic():
    """Test dynamic context window detection from provider_models table"""
    with patch('modules.conversations.prompt_budget.SessionLocal') as mock_session:
        # Mock database query to return a model with known context window
        mock_db = MagicMock()
        mock_session.return_value = mock_db
        
        mock_model = Mock()
        mock_model.context_window = 128000
        mock_model.data_source = "admin_agent_research"
        mock_model.last_verified = "2024-01-15"
        
        mock_query = mock_db.query.return_value
        mock_query.filter.return_value.first.return_value = mock_model
        
        manager = PromptBudgetManager(
            provider="openai",
            model="test-model",
            ecosystem_id=1
        )
        
        # Should use 70% of context window for prompt (30% for completion)
        expected_budget = int(128000 * 0.7)
        assert manager.total_budget == expected_budget


def test_budget_manager_fallback_to_default():
    """Test fallback to conservative default when context window unknown"""
    with patch('modules.conversations.prompt_budget.SessionLocal') as mock_session:
        # Mock database query to return None (model not found)
        mock_db = MagicMock()
        mock_session.return_value = mock_db
        mock_db.query.return_value.filter.return_value.first.return_value = None
        
        with patch('modules.conversations.prompt_budget.logger') as mock_logger:
            manager = PromptBudgetManager(
                provider="ollama",
                model="unknown-model",
                ecosystem_id=1
            )
            
            # Should fall back to conservative default
            expected_budget = int(_FALLBACK_CONTEXT_WINDOWS["default"] * 0.7)
            assert manager.total_budget == expected_budget
            
            # Should log warning
            mock_logger.warning.assert_called()
            warning_msg = mock_logger.warning.call_args[0][0]
            assert "Could not dynamically detect context window" in warning_msg
            assert "update_model_capabilities" in warning_msg


# ============================================================================
# BUDGET ENFORCEMENT TESTS
# ============================================================================

def test_enforce_budget_within_limits():
    """Test that content within budget passes through unchanged"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )

    result = manager.enforce_budget(
        system_prompt="Short system prompt",
        agent_instructions="Brief instructions",
        memory_context="A few memories",
        tool_descriptions="Tool 1, Tool 2"
    )

    # Should not truncate
    assert "Short system prompt" in result["system_prompt"]
    assert "Brief instructions" in result["agent_instructions"]
    assert result["truncated_sections"] == []


def test_enforce_budget_truncates_oversized_sections():
    """Test that oversized sections are truncated"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    # Create content that exceeds system_prompt budget (800 tokens)
    long_system_prompt = "A" * 10000  # Way over budget
    
    result = manager.enforce_budget(
        system_prompt=long_system_prompt,
        agent_instructions="Normal instructions",
        memory_context="",
        tool_descriptions=""
    )
    
    # Should truncate system_prompt
    assert len(result["system_prompt"]) < len(long_system_prompt)
    assert "system_prompt" in result["truncated_sections"]
    
    # Should preserve others
    assert result["agent_instructions"] == "Normal instructions"


def test_enforce_budget_handles_empty_sections():
    """Test that empty sections are handled gracefully"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    result = manager.enforce_budget(
        system_prompt="",
        agent_instructions=None,
        memory_context="",
        tool_descriptions=""
    )
    
    assert result["system_prompt"] == ""
    assert result["agent_instructions"] == ""
    assert result["truncated_sections"] == []


def test_enforce_budget_respects_section_caps():
    """Test that each section respects its individual cap"""
    config = PromptBudgetConfig(
        system_prompt=100,
        agent_instructions=100,
        memory_context=50,
        tool_descriptions=200
    )
    
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000,
        config=config
    )
    
    # Create content that exceeds individual caps
    result = manager.enforce_budget(
        system_prompt="A" * 1000,  # Exceeds 100 token cap
        agent_instructions="B" * 1000,  # Exceeds 100 token cap
        memory_context="C" * 500,  # Exceeds 50 token cap
        tool_descriptions="D" * 2000  # Exceeds 200 token cap
    )
    
    # All sections should be truncated to their caps
    assert "system_prompt" in result["truncated_sections"]
    assert "agent_instructions" in result["truncated_sections"]
    assert "memory_context" in result["truncated_sections"]
    assert "tool_descriptions" in result["truncated_sections"]
    
    # Token counts should be at or below caps
    counter = TokenCounter(provider="openai", model="test-model")
    assert counter.count_tokens(result["system_prompt"]) <= config.system_prompt + 10
    assert counter.count_tokens(result["agent_instructions"]) <= config.agent_instructions + 10


# ============================================================================
# TOOL SUMMARIZATION TESTS
# ============================================================================

def test_summarize_tools_keeps_all_when_within_budget():
    """Test that all tools are kept when descriptions fit within budget"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    tools = [
        Mock(name="tool1", description="Short description 1"),
        Mock(name="tool2", description="Short description 2"),
        Mock(name="tool3", description="Short description 3")
    ]
    
    result = manager.summarize_tools(tools, max_tokens=1500)
    
    # Should include all tools
    assert "tool1" in result
    assert "tool2" in result
    assert "tool3" in result
    assert "hidden" not in result.lower()


def test_summarize_tools_truncates_when_over_budget():
    """Test that tools are summarized when descriptions exceed budget"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    # Create tools with long descriptions
    tools = [
        Mock(name=f"tool{i}", description="A" * 500)
        for i in range(20)
    ]
    
    result = manager.summarize_tools(tools, max_tokens=200)
    
    # Should truncate and show summary
    assert "hidden" in result.lower() or "more tools" in result.lower()


def test_summarize_tools_prioritizes_relevant_tools():
    """Test that relevant tools are kept when summarizing"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    tools = [
        Mock(name="memory_store", description="Store important memories"),
        Mock(name="web_search", description="Search the web"),
        Mock(name="calculate", description="Perform calculations"),
        Mock(name="rare_tool", description="Rarely used tool"),
    ]
    
    # Pass conversation context about memory
    result = manager.summarize_tools(
        tools, 
        max_tokens=150,
        conversation_context="I need to remember this important information"
    )
    
    # Should prioritize memory_store over rare_tool
    assert "memory_store" in result


def test_summarize_tools_empty_list():
    """Test that empty tool list is handled"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    result = manager.summarize_tools([], max_tokens=1500)
    assert result == ""


# ============================================================================
# INTEGRATION TESTS
# ============================================================================

def test_full_prompt_assembly_stays_within_budget():
    """Integration test: Ensure full prompt respects total budget"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=4000  # Small budget to force truncation
    )
    
    # Create realistic prompt sections
    result = manager.enforce_budget(
        system_prompt="You are a helpful AI assistant. " * 100,
        agent_instructions="You specialize in Python and web development. " * 50,
        memory_context="User prefers TypeScript. User is working on React project. " * 20,
        tool_descriptions="search_web: Search the internet. " * 30
    )
    
    # Calculate total tokens
    counter = TokenCounter(provider="openai", model="test-model")
    total_tokens = (
        counter.count_tokens(result["system_prompt"]) +
        counter.count_tokens(result["agent_instructions"]) +
        counter.count_tokens(result["memory_context"]) +
        counter.count_tokens(result["tool_descriptions"])
    )
    
    # Should stay within budget
    assert total_tokens <= manager.total_budget
    
    # Should have truncated something
    assert len(result["truncated_sections"]) > 0


def test_prompt_budget_config_total():
    """Test that PromptBudgetConfig calculates total correctly"""
    config = PromptBudgetConfig(
        system_prompt=800,
        ecosystem_prompt=600,
        agent_instructions=1000,
        memory_context=500,
        tool_descriptions=1500,
        structured_output_instructions=400,
        buffer=200
    )
    
    assert config.total == 5000


def test_prompt_assembly_with_structured_output():
    """Test prompt assembly with structured output instructions"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    result = manager.enforce_budget(
        system_prompt="System context",
        agent_instructions="Agent instructions",
        memory_context="Memory context",
        tool_descriptions="Tool descriptions",
        structured_output_instructions="Output format: JSON with artifacts"
    )
    
    assert "structured_output_instructions" in result
    assert "JSON with artifacts" in result["structured_output_instructions"]


# ============================================================================
# ERROR HANDLING TESTS
# ============================================================================

def test_handles_none_provider():
    """Test that None provider falls back to approximation"""
    manager = PromptBudgetManager(
        provider=None,
        model="unknown",
        total_budget=4000
    )
    
    result = manager.enforce_budget(
        system_prompt="Test prompt",
        agent_instructions="Test instructions",
        memory_context="",
        tool_descriptions=""
    )
    
    # Should not crash
    assert "system_prompt" in result
    assert result["system_prompt"] == "Test prompt"


def test_handles_invalid_model_gracefully():
    """Test that invalid models fall back to defaults"""
    with patch('modules.conversations.prompt_budget.SessionLocal') as mock_session:
        mock_db = MagicMock()
        mock_session.return_value = mock_db
        mock_db.query.return_value.filter.return_value.first.return_value = None
        
        # Should not crash
        manager = PromptBudgetManager(
            provider="invalid_provider",
            model="invalid_model",
            ecosystem_id=1
        )
        
        # Should use fallback budget
        assert manager.total_budget > 0


def test_truncation_doesnt_produce_invalid_text():
    """Test that truncation produces valid text (no broken sentences mid-word)"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    long_text = "This is a very long sentence that should be truncated cleanly. " * 100
    
    result = manager.enforce_budget(
        system_prompt=long_text,
        agent_instructions="",
        memory_context="",
        tool_descriptions=""
    )
    
    # Should end with complete word/sentence
    truncated = result["system_prompt"]
    assert not truncated.endswith(" a ")  # No broken articles
    assert not truncated.endswith(" the ")


# ============================================================================
# CACHING TESTS (if prompt_cache is integrated)
# ============================================================================

def test_budget_manager_uses_cache():
    """Test that repeated calls leverage caching"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=8000
    )
    
    # First call
    result1 = manager.enforce_budget(
        system_prompt="Same prompt",
        agent_instructions="Same instructions",
        memory_context="",
        tool_descriptions=""
    )
    
    # Second call with same content
    result2 = manager.enforce_budget(
        system_prompt="Same prompt",
        agent_instructions="Same instructions",
        memory_context="",
        tool_descriptions=""
    )
    
    # Results should be identical
    assert result1["system_prompt"] == result2["system_prompt"]
    assert result1["agent_instructions"] == result2["agent_instructions"]


# ============================================================================
# NEW SECTIONS TESTS (16-section architecture)
# ============================================================================

def test_prompt_budget_config_includes_ecosystem_resources():
    """Test that PromptBudgetConfig includes ecosystem_resources section"""
    config = PromptBudgetConfig()

    assert hasattr(config, "ecosystem_resources")
    assert config.ecosystem_resources > 0
    assert config.ecosystem_resources == 400  # Default value


def test_prompt_budget_config_includes_tool_strategy():
    """Test that PromptBudgetConfig includes tool_strategy section"""
    config = PromptBudgetConfig()

    assert hasattr(config, "tool_strategy")
    assert config.tool_strategy > 0
    assert config.tool_strategy == 400  # Default value


def test_prompt_budget_config_includes_behavior_guidelines():
    """Test that PromptBudgetConfig includes behavior_guidelines section"""
    config = PromptBudgetConfig()

    assert hasattr(config, "behavior_guidelines")
    assert config.behavior_guidelines > 0
    assert config.behavior_guidelines == 400  # Default value


def test_prompt_budget_config_includes_agent_capabilities():
    """Test that PromptBudgetConfig includes agent_capabilities section"""
    config = PromptBudgetConfig()

    assert hasattr(config, "agent_capabilities")
    assert config.agent_capabilities > 0
    assert config.agent_capabilities == 500  # Default value


def test_enforce_budget_includes_ecosystem_resources():
    """Test that enforce_budget accepts and returns ecosystem_resources"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=12000
    )

    result = manager.enforce_budget(
        system_prompt="System",
        ecosystem_resources="## Ecosystem Resources\n- 25 documents indexed",
        agent_instructions="Instructions",
        memory_context="",
        tool_descriptions=""
    )

    assert "ecosystem_resources" in result
    assert "Ecosystem Resources" in result["ecosystem_resources"]


def test_enforce_budget_includes_tool_strategy():
    """Test that enforce_budget accepts and returns tool_strategy"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=12000
    )

    result = manager.enforce_budget(
        system_prompt="System",
        tool_strategy="## Tool Strategy\n- Use tools wisely",
        agent_instructions="Instructions",
        memory_context="",
        tool_descriptions=""
    )

    assert "tool_strategy" in result
    assert "Tool Strategy" in result["tool_strategy"]


def test_enforce_budget_includes_behavior_guidelines():
    """Test that enforce_budget accepts and returns behavior_guidelines"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=12000
    )

    result = manager.enforce_budget(
        system_prompt="System",
        behavior_guidelines="## Response Guidelines\n- Be helpful",
        agent_instructions="Instructions",
        memory_context="",
        tool_descriptions=""
    )

    assert "behavior_guidelines" in result
    assert "Response Guidelines" in result["behavior_guidelines"]


def test_enforce_budget_includes_agent_capabilities():
    """Test that enforce_budget accepts and returns agent_capabilities"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=12000
    )

    result = manager.enforce_budget(
        system_prompt="System",
        agent_capabilities="## Your Capabilities\n- Memory Manager",
        agent_instructions="Instructions",
        memory_context="",
        tool_descriptions=""
    )

    assert "agent_capabilities" in result
    assert "Your Capabilities" in result["agent_capabilities"]


def test_enforce_budget_truncates_new_sections_when_oversized():
    """Test that new sections are truncated when they exceed their caps"""
    config = PromptBudgetConfig(
        ecosystem_resources=50,  # Very small cap
        tool_strategy=50,  # Very small cap
        behavior_guidelines=50,  # Very small cap
        agent_capabilities=50,  # Very small cap
    )

    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=12000,
        config=config
    )

    result = manager.enforce_budget(
        system_prompt="System",
        ecosystem_resources="A" * 1000,  # Way over 50 token cap
        tool_strategy="B" * 1000,  # Way over 50 token cap
        behavior_guidelines="C" * 1000,  # Way over 50 token cap
        agent_capabilities="D" * 1000,  # Way over 50 token cap
        agent_instructions="Instructions",
        memory_context="",
        tool_descriptions=""
    )

    # All new sections should be truncated
    assert "ecosystem_resources" in result["truncated_sections"]
    assert "tool_strategy" in result["truncated_sections"]
    assert "behavior_guidelines" in result["truncated_sections"]
    assert "agent_capabilities" in result["truncated_sections"]


def test_truncatable_total_includes_new_sections():
    """Test that truncatable_total includes all new sections"""
    config = PromptBudgetConfig()

    # The truncatable_total should include ecosystem_resources and tool_strategy
    expected_truncatable = (
        config.system_prompt +
        config.ecosystem_prompt +
        config.ecosystem_resources +
        config.agent_instructions +
        config.behavior_guidelines +
        config.agent_capabilities +
        config.conversation_context +
        config.memory_context +
        config.scratchpad +
        config.tool_strategy +
        config.tool_descriptions +
        config.structured_output_instructions +
        config.buffer
    )

    assert config.truncatable_total == expected_truncatable


def test_prompt_budget_config_16_section_total():
    """Test that PromptBudgetConfig total includes all 16 sections"""
    config = PromptBudgetConfig()

    # Calculate expected total (protected + truncatable)
    protected = (
        config.modality_context +
        config.alerts +
        config.audience_context +
        config.interaction_context
    )

    truncatable = config.truncatable_total

    assert config.total == protected + truncatable


def test_all_16_sections_in_enforce_budget():
    """Test that all 16 sections can be passed to enforce_budget"""
    manager = PromptBudgetManager(
        provider="openai",
        model="test-model",
        total_budget=20000
    )

    result = manager.enforce_budget(
        # Protected sections
        modality_context="Voice mode",
        alerts="No alerts",
        audience_context="Public audience",
        interaction_context="User: John",
        # Truncatable sections
        system_prompt="System",
        ecosystem_prompt="Ecosystem",
        ecosystem_resources="Resources",
        agent_instructions="Instructions",
        behavior_guidelines="Guidelines",
        agent_capabilities="Capabilities",
        conversation_context="Context",
        memory_context="Memory",
        scratchpad="Notes",
        tool_strategy="Strategy",
        tool_descriptions="Tools",
        structured_output_instructions="Output format",
    )

    # Verify all sections are in result
    expected_sections = [
        "modality_context", "alerts", "audience_context", "interaction_context",
        "system_prompt", "ecosystem_prompt", "ecosystem_resources",
        "agent_instructions", "behavior_guidelines", "agent_capabilities",
        "conversation_context", "memory_context", "scratchpad",
        "tool_strategy", "tool_descriptions", "structured_output_instructions",
    ]

    for section in expected_sections:
        assert section in result, f"Missing section: {section}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


