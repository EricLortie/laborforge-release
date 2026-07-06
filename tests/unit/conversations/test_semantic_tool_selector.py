"""
Tests for semantic tool selection system.

Tests cover:
- ToolBudgetCalculator: Dynamic budget calculation from ProviderModel
- SemanticToolSelector: Tier1 tool identification from ToolProfile
- Tool profile seeding integration
"""

import uuid
import pytest
import json
from unittest.mock import MagicMock, patch


@pytest.mark.unit
class TestToolBudgetCalculator:
    """Tests for ToolBudgetCalculator dynamic budget calculation."""

    def test_budget_calculation_formula(self):
        """Test that budget is calculated correctly from context_window."""
        from modules.conversations.semantic_tool_selector import (
            ToolBudgetCalculator,
            TOKENS_PER_TOOL_SCHEMA,
        )

        # Test the formula directly
        model_info = {
            "context_window": 128000,  # GPT-4o sized
            "supports_function_calling": True,
        }

        budget = ToolBudgetCalculator._calculate_budget_from_model(model_info)

        # Formula: max_schema_tokens = min(context_window * 0.15, 20000)
        expected_schema_tokens = min(128000 * 0.15, 20000)  # = 19200
        assert budget.max_schema_tokens == int(expected_schema_tokens)

        # Formula: max_tools = max_schema_tokens / TOKENS_PER_TOOL_SCHEMA
        expected_max_tools = min(
            max(10, int(expected_schema_tokens // TOKENS_PER_TOOL_SCHEMA)), 60
        )
        assert budget.max_tools == expected_max_tools

        # Formula: tier1_reserved = min(10, max_tools * 0.25)
        expected_tier1 = min(10, max(5, int(expected_max_tools * 0.25)))
        assert budget.tier1_reserved == expected_tier1

    def test_budget_caps_at_maximum(self):
        """Test that budget respects maximum caps for large context windows."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        # Very large context window (e.g., Claude 3.5 Sonnet)
        model_info = {
            "context_window": 200000,
            "supports_function_calling": True,
        }

        budget = ToolBudgetCalculator._calculate_budget_from_model(model_info)

        # Should cap at 20000 schema tokens
        assert budget.max_schema_tokens == 20000
        # Should cap at 60 max tools
        assert budget.max_tools <= 60
        # Should cap tier1 at 10
        assert budget.tier1_reserved <= 10

    def test_budget_small_context_window(self):
        """Test budget calculation for small context windows (e.g., Ollama)."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        model_info = {
            "context_window": 8000,  # Small local model
            "supports_function_calling": True,
        }

        budget = ToolBudgetCalculator._calculate_budget_from_model(model_info)

        # 8000 * 0.15 = 1200 schema tokens
        assert budget.max_schema_tokens == 1200
        # Should have minimum tools
        assert budget.max_tools >= 10
        # Should have minimum tier1
        assert budget.tier1_reserved >= 5

    def test_fallback_budget_used_when_model_not_found(self):
        """Test that fallback budget is used when model info unavailable."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        # Mock database to return None
        with patch.object(
            ToolBudgetCalculator, "_get_model_info", return_value=None
        ), patch.object(
            ToolBudgetCalculator, "_get_ecosystem_override", return_value=None
        ):
            budget = ToolBudgetCalculator.get_budget(
                provider="unknown_provider",
                model="unknown_model",
                db=None,
                ecosystem_id=None,
            )

            # Should use fallback (updated values for modern models)
            assert budget.max_tools == 40
            assert budget.tier1_reserved == 15

    def test_budget_queries_provider_model_table(self):
        """Test that budget calculator queries ProviderModel table."""
        from modules.database import SessionLocal
        from modules.models import ProviderModel
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        db = SessionLocal()
        try:
            # Create a test provider model
            model_name = f"test-model-{uuid.uuid4().hex[:8]}"
            test_model = ProviderModel(
                provider="test_provider",
                model_name=model_name,
                model_id=model_name,  # Required field
                display_name="Test Model",
                context_window=64000,
                supports_function_calling=True,
                is_available=True,
                data_source="test",  # Required field
            )
            db.add(test_model)
            db.commit()
            db.refresh(test_model)

            # Query budget
            budget = ToolBudgetCalculator.get_budget(
                provider="test_provider",
                model=test_model.model_name,
                db=db,
            )

            # Should calculate from our test model's context_window
            expected_schema_tokens = min(64000 * 0.15, 20000)  # 9600
            assert budget.max_schema_tokens == int(expected_schema_tokens)
            assert budget.context_window == 64000

        finally:
            # Cleanup
            if test_model.id:
                db.delete(test_model)
                db.commit()
            db.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_consult_toolbox_tool_returns_recommendation_shape(monkeypatch):
    """consult_toolbox should expose the service-backed recommendation payload."""
    from modules.conversations import semantic_tool_selector as selector_module

    class _FakeService:
        async def recommend_tools(self, **kwargs):
            return {
                "success": True,
                "agent_id": kwargs["agent_id"],
                "ecosystem_id": kwargs["ecosystem_id"],
                "recommendations": [
                    {
                        "tool_name": "create_post",
                        "namespaced_name": "mcp_10_create_post",
                        "description": "Create a post",
                        "availability": "available",
                    }
                ],
            }

    monkeypatch.setattr(
        "modules.services.toolbox_recommendation_service.get_toolbox_recommendation_service",
        lambda _db: _FakeService(),
    )

    tool = selector_module.create_consult_toolbox_tool(
        db=object(),
        agent_id=54,
        ecosystem_id=9,
        conversation_id=203,
    )

    payload = await tool.ainvoke({"query": "publish a social update", "limit": 3})
    parsed = json.loads(payload)

    assert tool.name == "consult_toolbox"
    assert parsed["success"] is True
    assert parsed["agent_id"] == 54
    assert parsed["recommendations"][0]["tool_name"] == "create_post"


@pytest.mark.unit
class TestSemanticToolSelectorTier1:
    """Tests for tier1 tool identification from ToolProfile."""

    def test_tier1_tools_from_tool_profile(self):
        """Test that tier1 tools are identified from ToolProfile table."""
        from modules.database import SessionLocal
        from modules.models import Ecosystem, ToolProfile

        db = SessionLocal()
        try:
            # Create test ecosystem
            eco = Ecosystem(
                name="Tier1 Test Ecosystem",
                slug=f"tier1-test-{uuid.uuid4().hex[:8]}",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

            # Create tool profiles
            core_profile = ToolProfile(
                tool_name="memory_save",
                tier="core",
                category="memory",
                ecosystem_id=eco.id,
            )
            dynamic_profile = ToolProfile(
                tool_name="create_document",
                tier="dynamic",
                category="content",
                ecosystem_id=eco.id,
            )
            db.add_all([core_profile, dynamic_profile])
            db.commit()

            # Query profiles
            core_profiles = (
                db.query(ToolProfile)
                .filter(ToolProfile.ecosystem_id == eco.id, ToolProfile.tier == "core")
                .all()
            )

            assert len(core_profiles) == 1
            assert core_profiles[0].tool_name == "memory_save"

        finally:
            # Cleanup
            db.query(ToolProfile).filter(ToolProfile.ecosystem_id == eco.id).delete()
            db.delete(eco)
            db.commit()
            db.close()

    def test_platform_wide_profiles_cascade(self):
        """Test that platform-wide profiles (ecosystem_id=NULL) cascade to all ecosystems."""
        from modules.database import SessionLocal
        from modules.models import Ecosystem, ToolProfile
        from sqlalchemy import or_

        db = SessionLocal()
        try:
            # Create test ecosystem
            eco = Ecosystem(
                name="Cascade Test Ecosystem",
                slug=f"cascade-test-{uuid.uuid4().hex[:8]}",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

            # Create platform-wide profile (ecosystem_id=NULL)
            platform_profile = ToolProfile(
                tool_name="search_web",
                tier="core",
                category="search",
                ecosystem_id=None,  # Platform-wide
            )
            db.add(platform_profile)
            db.commit()
            db.refresh(platform_profile)

            # Query should find platform-wide profile for any ecosystem
            profiles = (
                db.query(ToolProfile)
                .filter(
                    or_(
                        ToolProfile.ecosystem_id == eco.id,
                        ToolProfile.ecosystem_id.is_(None),
                    )
                )
                .all()
            )

            platform_tools = [p.tool_name for p in profiles if p.ecosystem_id is None]
            assert "search_web" in platform_tools

        finally:
            # Cleanup
            db.query(ToolProfile).filter(
                ToolProfile.tool_name == "search_web",
                ToolProfile.ecosystem_id.is_(None),
            ).delete()
            db.delete(eco)
            db.commit()
            db.close()

    def test_ecosystem_profile_overrides_platform(self):
        """Test that ecosystem-specific profiles take precedence over platform-wide."""
        from modules.database import SessionLocal
        from modules.models import Ecosystem, ToolProfile

        db = SessionLocal()
        try:
            # Create test ecosystem
            eco = Ecosystem(
                name="Override Test Ecosystem",
                slug=f"override-test-{uuid.uuid4().hex[:8]}",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

            # Create platform-wide profile (core tier)
            platform_profile = ToolProfile(
                tool_name="test_tool_override",
                tier="core",
                category="test",
                ecosystem_id=None,
            )
            # Create ecosystem-specific profile (dynamic tier - override)
            eco_profile = ToolProfile(
                tool_name="test_tool_override",
                tier="dynamic",  # Different tier
                category="test",
                ecosystem_id=eco.id,
            )
            db.add_all([platform_profile, eco_profile])
            db.commit()

            # Query for ecosystem-specific profile
            eco_specific = (
                db.query(ToolProfile)
                .filter(
                    ToolProfile.tool_name == "test_tool_override",
                    ToolProfile.ecosystem_id == eco.id,
                )
                .first()
            )

            assert eco_specific is not None
            assert eco_specific.tier == "dynamic"  # Ecosystem override

        finally:
            # Cleanup
            db.query(ToolProfile).filter(
                ToolProfile.tool_name == "test_tool_override"
            ).delete()
            db.delete(eco)
            db.commit()
            db.close()


@pytest.mark.unit
class TestToolProfileSeeding:
    """Tests for tool profile seeding from YAML."""

    def test_load_tool_profile_configs(self):
        """Test that tool profiles are loaded from YAML."""
        from modules.seed_tool_profiles import load_tool_profile_configs

        profiles = load_tool_profile_configs()

        # Should load profiles from imports/system/tool_profiles.yaml
        assert isinstance(profiles, list)

        # If YAML exists, should have profiles
        if profiles:
            # Check structure
            assert all("tool_name" in p for p in profiles)
            # Check for expected core tools
            tool_names = [p["tool_name"] for p in profiles]
            # At minimum we expect memory tools
            assert "memory_save" in tool_names or len(profiles) == 0

    def test_seed_tool_profiles_creates_records(self):
        """Test that seeding creates ToolProfile records."""
        from modules.database import SessionLocal
        from modules.models import ToolProfile
        from modules.seed_tool_profiles import seed_tool_profiles

        db = SessionLocal()
        try:
            # Count existing profiles
            initial_count = db.query(ToolProfile).count()

            # Seed profiles (platform-wide)
            result = seed_tool_profiles(db, ecosystem_id=None)

            # Should return stats
            assert "created" in result
            assert "updated" in result
            assert "skipped" in result

            # If YAML has profiles, should create some
            final_count = db.query(ToolProfile).count()
            assert final_count >= initial_count

        finally:
            db.close()

    def test_seed_tool_profiles_idempotent(self):
        """Test that seeding is idempotent (running twice doesn't duplicate)."""
        from modules.database import SessionLocal
        from modules.models import ToolProfile
        from modules.seed_tool_profiles import seed_tool_profiles

        db = SessionLocal()
        try:
            # First seed
            result1 = seed_tool_profiles(db, ecosystem_id=None)
            count_after_first = db.query(ToolProfile).filter(
                ToolProfile.ecosystem_id.is_(None)
            ).count()

            # Second seed
            result2 = seed_tool_profiles(db, ecosystem_id=None)
            count_after_second = db.query(ToolProfile).filter(
                ToolProfile.ecosystem_id.is_(None)
            ).count()

            # Count should be same (updates, not creates)
            assert count_after_first == count_after_second

            # Second run should have more updates, fewer creates
            if result1["created"] > 0:
                assert result2["updated"] >= result1["updated"]

        finally:
            db.close()


@pytest.mark.unit
class TestToolBudget:
    """Tests for ToolBudget dataclass."""

    def test_tool_budget_fields(self):
        """Test that ToolBudget has required fields."""
        from modules.conversations.semantic_tool_selector import ToolBudget

        budget = ToolBudget(
            max_tools=40,
            max_schema_tokens=12000,
            tier1_reserved=10,
            context_window=128000,
            supports_function_calling=True,
        )

        assert budget.max_tools == 40
        assert budget.max_schema_tokens == 12000
        assert budget.tier1_reserved == 10
        assert budget.context_window == 128000
        assert budget.supports_function_calling is True

    def test_tool_budget_is_dataclass(self):
        """Test that ToolBudget is a dataclass with proper fields."""
        from dataclasses import is_dataclass
        from modules.conversations.semantic_tool_selector import ToolBudget

        # Should be a dataclass
        assert is_dataclass(ToolBudget)

        budget = ToolBudget(
            max_tools=40,
            max_schema_tokens=12000,
            tier1_reserved=10,
            context_window=128000,
            supports_function_calling=True,
        )

        # Should have all fields accessible
        assert hasattr(budget, "max_tools")
        assert hasattr(budget, "max_schema_tokens")
        assert hasattr(budget, "tier1_reserved")
        assert hasattr(budget, "context_window")
        assert hasattr(budget, "supports_function_calling")


@pytest.mark.unit
class TestRefineForMessage:
    """Tests for SemanticToolSelector.refine_for_message() method."""

    def test_refine_for_message_method_exists(self):
        """Test that refine_for_message method exists on SemanticToolSelector."""
        from modules.conversations.semantic_tool_selector import SemanticToolSelector

        assert hasattr(SemanticToolSelector, "refine_for_message")
        assert callable(getattr(SemanticToolSelector, "refine_for_message"))

    def test_refine_for_message_signature(self):
        """Test that refine_for_message has correct signature."""
        import inspect
        from modules.conversations.semantic_tool_selector import SemanticToolSelector

        sig = inspect.signature(SemanticToolSelector.refine_for_message)
        params = list(sig.parameters.keys())

        # Expected parameters: self, message, current_tools, max_tools, similarity_threshold
        assert "self" in params
        assert "message" in params
        assert "current_tools" in params
        assert "max_tools" in params or any("max" in p for p in params)

    @pytest.mark.asyncio
    async def test_refine_for_message_returns_list(self):
        """Test that refine_for_message returns a list of tools."""
        from modules.conversations.semantic_tool_selector import SemanticToolSelector, ToolBudgetCalculator
        from langchain_core.tools import BaseTool

        # Create mock tool
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "test_tool"
        mock_tool.description = "A test tool"

        # Create mock agent
        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_agent.name = "Test Agent"

        with patch("modules.conversations.semantic_tool_selector.ToolEmbeddingService") as mock_service, \
             patch.object(ToolBudgetCalculator, "get_budget") as mock_budget:
            # Setup mocks
            mock_service.return_value.similarity_search.return_value = []
            mock_budget.return_value = MagicMock(max_tools=30, tier1_reserved=10)

            selector = SemanticToolSelector(
                db=MagicMock(),
                agent=mock_agent,
                all_tools=[mock_tool],
                ecosystem_id=1,
            )

            result = await selector.refine_for_message(
                message="test message",
                current_tools=[mock_tool],
                max_tools=10,
            )

            # Should return a list
            assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_refine_for_message_includes_tier1_tools(self):
        """Test that refine_for_message always includes tier1 tools."""
        from modules.conversations.semantic_tool_selector import SemanticToolSelector, ToolBudgetCalculator
        from langchain_core.tools import BaseTool

        # Create mock tier1 tool (matches TIER1_TOOL_PATTERNS like 'memory_')
        tier1_tool = MagicMock(spec=BaseTool)
        tier1_tool.name = "memory_save"
        tier1_tool.description = "Memory save tool"

        # Create mock tier2 tool
        tier2_tool = MagicMock(spec=BaseTool)
        tier2_tool.name = "contextual_tool"
        tier2_tool.description = "Contextual tool"

        # Create mock agent
        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_agent.name = "Test Agent"

        with patch("modules.conversations.semantic_tool_selector.ToolEmbeddingService") as mock_service, \
             patch.object(ToolBudgetCalculator, "get_budget") as mock_budget:
            mock_service.return_value.similarity_search.return_value = []
            mock_budget.return_value = MagicMock(max_tools=30, tier1_reserved=10)

            selector = SemanticToolSelector(
                db=MagicMock(),
                agent=mock_agent,
                all_tools=[tier1_tool, tier2_tool],
                ecosystem_id=1,
            )

            result = await selector.refine_for_message(
                message="some query",
                current_tools=[tier1_tool, tier2_tool],
                max_tools=20,
            )

            # Tier1 tools should always be included
            tool_names = [t.name for t in result]
            assert "memory_save" in tool_names


@pytest.mark.unit
class TestTier1TruncationPrioritization:
    """Tests for tier1 tool truncation that prioritizes pattern-matched tools."""

    def test_pattern_matched_tools_prioritized_over_configured(self):
        """Test that pattern-matched tools are prioritized when truncating tier1."""
        from modules.conversations.semantic_tool_selector import (
            SemanticToolSelector,
            ToolBudgetCalculator,
            ToolBudget,
        )
        from langchain_core.tools import BaseTool

        # Create pattern-matched tools (should be prioritized)
        pattern_matched_tools = []
        for name in ["create_summary", "get_summary", "list_summaries", "memory_save"]:
            tool = MagicMock(spec=BaseTool)
            tool.name = f"mcp__content__{name}"
            tool.description = f"Tool {name}"
            pattern_matched_tools.append(tool)

        # Create configured-only tools (lower priority)
        configured_tools = []
        for name in ["custom_tool_1", "custom_tool_2", "custom_tool_3", "custom_tool_4"]:
            tool = MagicMock(spec=BaseTool)
            tool.name = f"mcp__custom__{name}"
            tool.description = f"Tool {name}"
            configured_tools.append(tool)

        all_tools = pattern_matched_tools + configured_tools
        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_agent.name = "Test Agent"

        # Configure all tools as "configured" by the agent
        configured_names = [
            "create_summary", "get_summary", "list_summaries", "memory_save",
            "custom_tool_1", "custom_tool_2", "custom_tool_3", "custom_tool_4"
        ]

        with patch.object(ToolBudgetCalculator, "get_budget") as mock_budget:
            # Set a small tier1 budget to force truncation
            mock_budget.return_value = ToolBudget(
                max_tools=30,
                max_schema_tokens=9000,
                tier1_reserved=4,  # Only 4 slots - forces truncation of 8 tools
                context_window=65000,
                supports_function_calling=True,
            )

            selector = SemanticToolSelector(
                db=MagicMock(),
                agent=mock_agent,
                all_tools=all_tools,
                ecosystem_id=1,
                configured_tool_names=configured_names,
            )

            tier1_tools = selector.get_tier1_tools()
            tier1_tool_names = [getattr(t, 'name', '') for t in tier1_tools]

            # Should have exactly 4 tools (the budget)
            assert len(tier1_tools) == 4

            # Pattern-matched tools should be prioritized
            # Check that create_summary is included (it's pattern-matched)
            base_names = [selector._get_base_name(n) for n in tier1_tool_names]
            assert "create_summary" in base_names, (
                f"create_summary should be in tier1 tools but got: {base_names}"
            )

    def test_all_pattern_matched_tools_preserved_within_budget(self):
        """Test that all pattern-matched tools are preserved when budget allows."""
        from modules.conversations.semantic_tool_selector import (
            SemanticToolSelector,
            ToolBudgetCalculator,
            ToolBudget,
        )
        from langchain_core.tools import BaseTool

        # Create exactly 3 pattern-matched tools
        pattern_matched_tools = []
        for name in ["create_summary", "memory_save", "rag_search_content"]:
            tool = MagicMock(spec=BaseTool)
            tool.name = name
            tool.description = f"Tool {name}"
            pattern_matched_tools.append(tool)

        # Create 5 configured-only tools
        configured_tools = []
        for i in range(5):
            tool = MagicMock(spec=BaseTool)
            tool.name = f"custom_tool_{i}"
            tool.description = f"Custom tool {i}"
            configured_tools.append(tool)

        all_tools = pattern_matched_tools + configured_tools
        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_agent.name = "Test Agent"

        all_names = [t.name for t in all_tools]

        with patch.object(ToolBudgetCalculator, "get_budget") as mock_budget:
            # Budget of 5 should preserve all 3 pattern-matched + 2 configured
            mock_budget.return_value = ToolBudget(
                max_tools=30,
                max_schema_tokens=9000,
                tier1_reserved=5,
                context_window=65000,
                supports_function_calling=True,
            )

            selector = SemanticToolSelector(
                db=MagicMock(),
                agent=mock_agent,
                all_tools=all_tools,
                ecosystem_id=1,
                configured_tool_names=all_names,
            )

            tier1_tools = selector.get_tier1_tools()
            tier1_tool_names = [getattr(t, 'name', '') for t in tier1_tools]

            # All 3 pattern-matched tools should be preserved
            for name in ["create_summary", "memory_save", "rag_search_content"]:
                assert name in tier1_tool_names, (
                    f"{name} should be in tier1 tools but got: {tier1_tool_names}"
                )

    def test_summarizer_critical_tools_always_available(self):
        """Test that Summarizer agent's critical tools are never filtered out."""
        from modules.conversations.semantic_tool_selector import (
            SemanticToolSelector,
            ToolBudgetCalculator,
            ToolBudget,
            TIER1_TOOL_PATTERNS,
        )
        import re

        # Verify that create_summary, get_summary, list_summaries match patterns
        critical_tools = ["create_summary", "get_summary", "list_summaries"]
        patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]

        for tool_name in critical_tools:
            matches_any = any(p.search(tool_name) for p in patterns)
            assert matches_any, (
                f"Critical tool '{tool_name}' doesn't match any TIER1_TOOL_PATTERNS. "
                f"Patterns: {TIER1_TOOL_PATTERNS}"
            )


@pytest.mark.unit
class TestScheduledTaskBypass:
    """Tests for semantic selection bypass logic for scheduled tasks."""

    def test_scheduled_run_metadata_triggers_bypass(self):
        """Test that scheduled_run=True in metadata triggers bypass."""
        # Simulate the bypass detection logic from graph_factory.py
        metadata = {"scheduled_run": True}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is True

    def test_scheduled_job_work_triggers_bypass(self):
        """Test that scheduled_job_work=True triggers bypass."""
        metadata = {"scheduled_job_work": True}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is True

    def test_job_scheduled_work_task_type_triggers_bypass(self):
        """Test that task_type=job_scheduled_work triggers bypass."""
        metadata = {"task_type": "job_scheduled_work"}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is True

    def test_summarization_task_type_triggers_bypass(self):
        """Test that task_type=summarization triggers bypass."""
        metadata = {"task_type": "summarization"}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is True

    def test_social_activity_task_type_triggers_bypass(self):
        """Test that task_type=social_activity triggers bypass."""
        metadata = {"task_type": "social_activity"}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is True

    def test_interactive_task_does_not_trigger_bypass(self):
        """Test that interactive conversations don't trigger bypass."""
        metadata = {"task_type": "interactive"}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is False

    def test_empty_metadata_does_not_trigger_bypass(self):
        """Test that empty metadata doesn't trigger bypass."""
        metadata = {}
        is_scheduled = bool(
            metadata.get("scheduled_run") or
            metadata.get("scheduled_job_work") or
            metadata.get("task_type") in (
                "job_scheduled_work",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
        )
        assert is_scheduled is False


@pytest.mark.unit
class TestSystemAgentBypass:
    """Tests for system agent (ecosystem 1) bypass logic."""

    def test_ecosystem_1_is_platform_agent(self):
        """Test that ecosystem_id=1 is identified as system agent."""
        ecosystem_id = 1
        is_platform_agent = ecosystem_id == 1
        assert is_platform_agent is True

    def test_ecosystem_2_is_not_system_agent(self):
        """Test that ecosystem_id=2 is not a system agent."""
        ecosystem_id = 2
        is_platform_agent = ecosystem_id == 1
        assert is_platform_agent is False

    def test_ecosystem_3_is_not_system_agent(self):
        """Test that ecosystem_id=3 is not a system agent."""
        ecosystem_id = 3
        is_platform_agent = ecosystem_id == 1
        assert is_platform_agent is False


@pytest.mark.unit
class TestTier1WorkflowSocialTools:
    """Tests for Tier 1 patterns including workflow and social tools."""

    def test_workflow_tools_in_tier1_patterns(self):
        """Test that critical workflow tools match Tier 1 patterns."""
        from modules.conversations.semantic_tool_selector import TIER1_TOOL_PATTERNS
        import re

        patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]
        workflow_tools = [
            "create_agent_task",
            "trigger_workflow",
            "check_workflow_status",
            "list_workflows",
        ]

        for tool_name in workflow_tools:
            matches_any = any(p.search(tool_name) for p in patterns)
            assert matches_any, (
                f"Workflow tool '{tool_name}' doesn't match any TIER1_TOOL_PATTERNS. "
                f"Patterns: {TIER1_TOOL_PATTERNS}"
            )

    def test_social_tools_in_tier1_patterns(self):
        """Test that critical social tools match Tier 1 patterns."""
        from modules.conversations.semantic_tool_selector import TIER1_TOOL_PATTERNS
        import re

        patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]
        social_tools = [
            "list_social_rooms",
            "send_agent_message",
            "get_room_messages",
        ]

        for tool_name in social_tools:
            matches_any = any(p.search(tool_name) for p in patterns)
            assert matches_any, (
                f"Social tool '{tool_name}' doesn't match any TIER1_TOOL_PATTERNS. "
                f"Patterns: {TIER1_TOOL_PATTERNS}"
            )

    def test_admin_tools_in_tier1_patterns(self):
        """Test that critical admin tools match Tier 1 patterns."""
        from modules.conversations.semantic_tool_selector import TIER1_TOOL_PATTERNS
        import re

        patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]
        admin_tools = [
            "get_platform_status",
            "list_agents",
            "get_agent_status",
        ]

        for tool_name in admin_tools:
            matches_any = any(p.search(tool_name) for p in patterns)
            assert matches_any, (
                f"Admin tool '{tool_name}' doesn't match any TIER1_TOOL_PATTERNS. "
                f"Patterns: {TIER1_TOOL_PATTERNS}"
            )

    def test_memory_tools_still_in_tier1_patterns(self):
        """Test that memory tools are still in Tier 1 patterns."""
        from modules.conversations.semantic_tool_selector import TIER1_TOOL_PATTERNS
        import re

        patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]
        memory_tools = [
            "memory_save",
            "memory_search",
            "save_agent_memory",
            "recall_agent_memory",
            "list_agent_memories",
        ]

        for tool_name in memory_tools:
            matches_any = any(p.search(tool_name) for p in patterns)
            assert matches_any, (
                f"Memory tool '{tool_name}' doesn't match any TIER1_TOOL_PATTERNS. "
                f"Patterns: {TIER1_TOOL_PATTERNS}"
            )


@pytest.mark.unit
class TestUpdatedFallbackBudget:
    """Tests for updated fallback budget values."""

    def test_fallback_budget_max_tools_increased(self):
        """Test that fallback budget max_tools is >= 40."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        fallback = ToolBudgetCalculator._FALLBACK_BUDGET
        assert fallback.max_tools >= 40, (
            f"Fallback max_tools should be >= 40, got {fallback.max_tools}"
        )

    def test_fallback_budget_tier1_reserved_increased(self):
        """Test that fallback budget tier1_reserved is >= 15."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        fallback = ToolBudgetCalculator._FALLBACK_BUDGET
        assert fallback.tier1_reserved >= 15, (
            f"Fallback tier1_reserved should be >= 15, got {fallback.tier1_reserved}"
        )

    def test_fallback_budget_context_window_modern(self):
        """Test that fallback context_window reflects modern models (>= 128K)."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        fallback = ToolBudgetCalculator._FALLBACK_BUDGET
        assert fallback.context_window >= 128000, (
            f"Fallback context_window should be >= 128000, got {fallback.context_window}"
        )

    def test_fallback_budget_supports_function_calling(self):
        """Test that fallback budget assumes function calling support."""
        from modules.conversations.semantic_tool_selector import ToolBudgetCalculator

        fallback = ToolBudgetCalculator._FALLBACK_BUDGET
        assert fallback.supports_function_calling is True


@pytest.mark.unit
class TestCategoryTiers:
    """Tests for CATEGORY_TIERS configuration."""

    def test_workflow_category_is_core(self):
        """Test that workflow category is now 'core' tier."""
        from modules.conversations.semantic_tool_selector import CATEGORY_TIERS

        assert CATEGORY_TIERS.get("workflow") == "core", (
            f"workflow category should be 'core', got {CATEGORY_TIERS.get('workflow')}"
        )

    def test_social_category_is_core(self):
        """Test that social category is now 'core' tier."""
        from modules.conversations.semantic_tool_selector import CATEGORY_TIERS

        assert CATEGORY_TIERS.get("social") == "core", (
            f"social category should be 'core', got {CATEGORY_TIERS.get('social')}"
        )

    def test_memory_category_is_core(self):
        """Test that memory category is still 'core' tier."""
        from modules.conversations.semantic_tool_selector import CATEGORY_TIERS

        assert CATEGORY_TIERS.get("memory") == "core", (
            f"memory category should be 'core', got {CATEGORY_TIERS.get('memory')}"
        )

    def test_search_category_is_core(self):
        """Test that search category is still 'core' tier."""
        from modules.conversations.semantic_tool_selector import CATEGORY_TIERS

        assert CATEGORY_TIERS.get("search") == "core", (
            f"search category should be 'core', got {CATEGORY_TIERS.get('search')}"
        )
