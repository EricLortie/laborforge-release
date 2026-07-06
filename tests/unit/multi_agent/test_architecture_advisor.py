"""
Tests for Architecture Selection Advisor

Tests the architecture recommendation system that combines task classification,
capability saturation, and coordination metrics.
"""

import pytest

from modules.multi_agent.architecture_advisor import (
    ArchitectureType,
    ArchitectureRecommendation,
    ArchitectureAdvisor,
    ARCHITECTURE_TO_CONVERSATION_TYPE,
    CONVERSATION_TYPE_TO_ARCHITECTURE,
    recommend_architecture,
)
from modules.multi_agent.task_classifier import TaskType, TaskClassification
from modules.multi_agent.capability_tracker import (
    CapabilitySaturationTracker,
    CapabilityMetrics,
)


class TestArchitectureMapping:
    """Tests for architecture to conversation type mapping."""

    def test_all_architectures_mapped(self):
        """Test all architecture types have conversation type mappings."""
        for arch in ArchitectureType:
            assert arch in ARCHITECTURE_TO_CONVERSATION_TYPE

    def test_bidirectional_mapping(self):
        """Test mappings are bidirectional."""
        for arch, conv_type in ARCHITECTURE_TO_CONVERSATION_TYPE.items():
            assert CONVERSATION_TYPE_TO_ARCHITECTURE[conv_type] == arch

    def test_specific_mappings(self):
        """Test specific expected mappings."""
        assert ARCHITECTURE_TO_CONVERSATION_TYPE[ArchitectureType.SINGLE] == "user-agent"
        assert ARCHITECTURE_TO_CONVERSATION_TYPE[ArchitectureType.CENTRALIZED] == "supervised-group"
        assert ARCHITECTURE_TO_CONVERSATION_TYPE[ArchitectureType.DECENTRALIZED] == "network-group"
        assert ARCHITECTURE_TO_CONVERSATION_TYPE[ArchitectureType.HYBRID] == "mixed-group"


class TestArchitectureRecommendation:
    """Tests for ArchitectureRecommendation dataclass."""

    def test_conversation_type_property(self):
        """Test conversation_type property returns correct mapping."""
        rec = ArchitectureRecommendation(
            recommended_architecture=ArchitectureType.CENTRALIZED,
            confidence=0.8,
            recommended_agent_count=3,
            expected_performance=0.85,
            expected_speedup=1.5,
            task_classification=TaskClassification(
                task_type=TaskType.PARALLELIZABLE,
                confidence=0.8,
                reasoning="Test",
                indicators=[],
                suggested_agent_count=3,
                expected_performance_impact=0.81,
            ),
            capability_metrics=None,
            coordination_overhead=0.15,
            error_amplification=4.4,
            reasoning=["Test reasoning"],
            alternatives=[],
        )
        assert rec.conversation_type == "supervised-group"

    def test_is_multi_agent_property(self):
        """Test is_multi_agent property."""
        # Single agent
        rec_single = ArchitectureRecommendation(
            recommended_architecture=ArchitectureType.SINGLE,
            confidence=0.8,
            recommended_agent_count=1,
            expected_performance=0.75,
            expected_speedup=1.0,
            task_classification=TaskClassification(
                task_type=TaskType.SEQUENTIAL,
                confidence=0.8,
                reasoning="Test",
                indicators=[],
                suggested_agent_count=1,
                expected_performance_impact=-0.55,
            ),
            capability_metrics=None,
            coordination_overhead=0.0,
            error_amplification=1.0,
            reasoning=["Test"],
            alternatives=[],
        )
        assert not rec_single.is_multi_agent

        # Multi-agent
        rec_multi = ArchitectureRecommendation(
            recommended_architecture=ArchitectureType.CENTRALIZED,
            confidence=0.8,
            recommended_agent_count=3,
            expected_performance=0.85,
            expected_speedup=1.5,
            task_classification=TaskClassification(
                task_type=TaskType.PARALLELIZABLE,
                confidence=0.8,
                reasoning="Test",
                indicators=[],
                suggested_agent_count=3,
                expected_performance_impact=0.81,
            ),
            capability_metrics=None,
            coordination_overhead=0.15,
            error_amplification=4.4,
            reasoning=["Test"],
            alternatives=[],
        )
        assert rec_multi.is_multi_agent

    def test_to_dict_serialization(self):
        """Test recommendation can be serialized."""
        rec = ArchitectureRecommendation(
            recommended_architecture=ArchitectureType.CENTRALIZED,
            confidence=0.8,
            recommended_agent_count=3,
            expected_performance=0.85,
            expected_speedup=1.5,
            task_classification=TaskClassification(
                task_type=TaskType.PARALLELIZABLE,
                confidence=0.8,
                reasoning="Test",
                indicators=["indicator"],
                suggested_agent_count=3,
                expected_performance_impact=0.81,
            ),
            capability_metrics=None,
            coordination_overhead=0.15,
            error_amplification=4.4,
            reasoning=["Reason 1", "Reason 2"],
            alternatives=[{"architecture": "single", "suitability_score": 0.4}],
        )
        data = rec.to_dict()
        assert data["recommended_architecture"] == "centralized"
        assert data["conversation_type"] == "supervised-group"
        assert data["confidence"] == 0.8
        assert data["recommended_agent_count"] == 3
        assert len(data["reasoning"]) == 2
        assert len(data["alternatives"]) == 1


class TestArchitectureAdvisor:
    """Tests for ArchitectureAdvisor."""

    @pytest.fixture
    def advisor(self):
        """Create an advisor with fresh tracker."""
        tracker = CapabilitySaturationTracker(window_size=50)
        return ArchitectureAdvisor(capability_tracker=tracker)

    def test_recommend_sequential_task_single_agent(self, advisor):
        """Test sequential tasks recommend single agent."""
        rec = advisor.recommend(
            task_description="First do A, then based on the result do B, finally do C",
            agent_id=1,
            ecosystem_id=1,
        )
        assert rec.recommended_architecture == ArchitectureType.SINGLE
        assert rec.recommended_agent_count == 1
        assert any("sequential" in r.lower() for r in rec.reasoning)

    def test_recommend_parallel_task_multi_agent(self, advisor):
        """Test parallelizable tasks recommend multi-agent."""
        rec = advisor.recommend(
            task_description="Compare and analyze AWS, GCP, and Azure pricing",
            agent_id=1,
            ecosystem_id=1,
        )
        # Should recommend multi-agent for parallel task
        assert rec.recommended_architecture in (
            ArchitectureType.CENTRALIZED,
            ArchitectureType.DECENTRALIZED,
        )
        assert rec.recommended_agent_count >= 2

    def test_recommend_considers_capability_saturation(self, advisor):
        """Test recommendation considers capability saturation."""
        # Record high success rate for agent
        for _ in range(30):
            advisor.capability_tracker.record_execution(
                agent_id=1,
                ecosystem_id=1,
                success=True,
            )

        rec = advisor.recommend(
            task_description="Process some data",
            agent_id=1,
            ecosystem_id=1,
        )
        # With high capability, should lean toward single agent
        # unless task is highly parallelizable
        assert any(
            "saturation" in r.lower() or "threshold" in r.lower()
            for r in rec.reasoning
        )

    def test_recommend_with_available_agents(self, advisor):
        """Test recommendation considers available agents."""
        rec = advisor.recommend(
            task_description="Compare multiple data sources",
            agent_id=1,
            ecosystem_id=1,
            available_agents=[1, 2, 3, 4, 5],
        )
        # Should cap at available agents
        assert rec.recommended_agent_count <= 5

    def test_recommend_includes_alternatives(self, advisor):
        """Test recommendation includes alternatives."""
        rec = advisor.recommend(
            task_description="Analyze the data",
            agent_id=1,
            ecosystem_id=1,
        )
        assert isinstance(rec.alternatives, list)
        # Should have alternatives (excluding recommended)
        assert len(rec.alternatives) >= 1

    def test_recommend_includes_expected_metrics(self, advisor):
        """Test recommendation includes expected performance metrics."""
        rec = advisor.recommend(
            task_description="Compare different approaches",
            agent_id=1,
            ecosystem_id=1,
        )
        assert 0 <= rec.expected_performance <= 1
        assert rec.expected_speedup >= 0.5
        assert rec.coordination_overhead >= 0
        # Error amplification is calculated from base error rate * amplification factor
        # Can be <1 if base error rate is low
        assert rec.error_amplification >= 0

    def test_recommend_confidence_reflects_classification(self, advisor):
        """Test confidence reflects task classification confidence."""
        rec = advisor.recommend(
            task_description="Analyze each item in the list and compare results",
            agent_id=1,
            ecosystem_id=1,
        )
        # Clear parallel task should have reasonable confidence
        assert rec.confidence > 0.3

    def test_decentralized_with_many_agents(self, advisor):
        """Test decentralized recommended with many available agents."""
        rec = advisor.recommend(
            task_description="Research multiple topics in parallel independently",
            agent_id=1,
            ecosystem_id=1,
            available_agents=[1, 2, 3, 4, 5],
        )
        # With many agents and highly parallel task, may recommend decentralized
        assert rec.recommended_architecture in (
            ArchitectureType.CENTRALIZED,
            ArchitectureType.DECENTRALIZED,
        )


class TestRecommendArchitectureFunction:
    """Tests for the convenience recommend_architecture function."""

    def test_recommend_architecture_basic(self):
        """Test basic recommendation via convenience function."""
        rec = recommend_architecture(
            task_description="Compare different approaches",
            agent_id=1,
            ecosystem_id=1,
        )
        assert isinstance(rec, ArchitectureRecommendation)
        assert rec.recommended_architecture in ArchitectureType

    def test_recommend_architecture_with_context(self):
        """Test recommendation with context."""
        rec = recommend_architecture(
            task_description="Process data",
            agent_id=1,
            ecosystem_id=1,
            context={"task_complexity": 0.8},
        )
        assert isinstance(rec, ArchitectureRecommendation)


class TestIntegrationScenarios:
    """Integration tests for realistic scenarios."""

    @pytest.fixture
    def advisor_with_history(self):
        """Create advisor with some execution history."""
        tracker = CapabilitySaturationTracker(window_size=100)

        # Agent 1: High performer (70% success)
        for i in range(50):
            tracker.record_execution(agent_id=1, ecosystem_id=1, success=i < 35)

        # Agent 2: Low performer (30% success)
        for i in range(50):
            tracker.record_execution(agent_id=2, ecosystem_id=1, success=i < 15)

        return ArchitectureAdvisor(capability_tracker=tracker)

    def test_high_performer_parallel_task(self, advisor_with_history):
        """Test high performer with parallel task."""
        rec = advisor_with_history.recommend(
            task_description="Compare different cloud providers",
            agent_id=1,  # High performer
            ecosystem_id=1,
        )
        # High performer above saturation may still get multi-agent for parallel
        # or single agent if saturation dominates
        assert rec.recommended_architecture in (
            ArchitectureType.SINGLE,
            ArchitectureType.CENTRALIZED,
        )

    def test_low_performer_simple_task(self, advisor_with_history):
        """Test low performer with simple task."""
        rec = advisor_with_history.recommend(
            task_description="Process the data",
            agent_id=2,  # Low performer
            ecosystem_id=1,
        )
        # Low performer below saturation - multi-agent could help
        # but task may be simple
        assert isinstance(rec, ArchitectureRecommendation)

    def test_code_review_scenario(self, advisor_with_history):
        """Test realistic code review scenario."""
        rec = advisor_with_history.recommend(
            task_description=(
                "Review each of the pull requests for security issues, "
                "code quality, and test coverage"
            ),
            agent_id=1,
            ecosystem_id=1,
            available_agents=[1, 2, 3],
        )
        # Multi-file review is parallelizable
        assert rec.task_classification.task_type in (
            TaskType.PARALLELIZABLE,
            TaskType.HYBRID,
        )

    def test_debugging_scenario(self, advisor_with_history):
        """Test realistic debugging scenario."""
        rec = advisor_with_history.recommend(
            task_description=(
                "First reproduce the bug, then identify the root cause, "
                "implement a fix, and verify it works"
            ),
            agent_id=1,
            ecosystem_id=1,
        )
        # Debugging is sequential
        assert rec.task_classification.task_type == TaskType.SEQUENTIAL
        assert rec.recommended_architecture == ArchitectureType.SINGLE
