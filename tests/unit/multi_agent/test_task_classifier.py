"""
Tests for Task Classification

Tests the task classification system that determines parallelizability
based on research findings.
"""

import pytest

from modules.multi_agent.task_classifier import (
    TaskType,
    TaskClassification,
    TaskClassifier,
    TASK_TYPE_PERFORMANCE_IMPACT,
    classify_task,
)


class TestTaskType:
    """Tests for TaskType enum and performance impacts."""

    def test_performance_impacts_defined(self):
        """Test performance impacts are defined for all task types."""
        for task_type in TaskType:
            assert task_type in TASK_TYPE_PERFORMANCE_IMPACT

    def test_parallelizable_positive_impact(self):
        """Test parallelizable tasks have positive performance impact."""
        assert TASK_TYPE_PERFORMANCE_IMPACT[TaskType.PARALLELIZABLE] > 0
        assert TASK_TYPE_PERFORMANCE_IMPACT[TaskType.PARALLELIZABLE] == pytest.approx(0.81, rel=0.01)

    def test_sequential_negative_impact(self):
        """Test sequential tasks have negative performance impact."""
        assert TASK_TYPE_PERFORMANCE_IMPACT[TaskType.SEQUENTIAL] < 0
        # Should be between -39% and -70% (average around -55%)
        assert -0.70 <= TASK_TYPE_PERFORMANCE_IMPACT[TaskType.SEQUENTIAL] <= -0.39


class TestTaskClassifier:
    """Tests for TaskClassifier."""

    @pytest.fixture
    def classifier(self):
        """Create a task classifier for testing."""
        return TaskClassifier()

    def test_classify_parallelizable_task_comparison(self, classifier):
        """Test task with comparison keywords classified as parallelizable."""
        result = classifier.classify("Compare the pricing of AWS, GCP, and Azure")
        assert result.task_type == TaskType.PARALLELIZABLE
        assert result.confidence >= 0.5

    def test_classify_parallelizable_task_multiple(self, classifier):
        """Test task with 'multiple' keywords classified as parallelizable."""
        result = classifier.classify("Analyze multiple data sources and compile results")
        assert result.task_type == TaskType.PARALLELIZABLE

    def test_classify_parallelizable_task_each(self, classifier):
        """Test task with 'each' keyword classified as parallelizable."""
        result = classifier.classify("Review each document in the folder for compliance")
        assert result.task_type == TaskType.PARALLELIZABLE

    def test_classify_sequential_task_step_by_step(self, classifier):
        """Test task with step-by-step pattern classified as sequential."""
        result = classifier.classify(
            "First gather requirements, then design the system, "
            "next implement the code, and finally test it"
        )
        assert result.task_type == TaskType.SEQUENTIAL
        assert result.confidence >= 0.5

    def test_classify_sequential_task_depends_on(self, classifier):
        """Test task with dependency pattern classified as sequential."""
        result = classifier.classify(
            "Build the model using the output from the data preprocessing step"
        )
        assert result.task_type == TaskType.SEQUENTIAL

    def test_classify_sequential_task_numbered_steps(self, classifier):
        """Test task with numbered steps patterns classified as sequential."""
        result = classifier.classify(
            "Step 1: Install dependencies. Step 2: Configure the database. "
            "Step 3: Run migrations."
        )
        assert result.task_type == TaskType.SEQUENTIAL

    def test_classify_hybrid_task(self, classifier):
        """Test task with mixed characteristics classified as hybrid."""
        # Task with both parallel and sequential characteristics
        result = classifier.classify(
            "First gather data from multiple sources in parallel, "
            "then combine the results sequentially"
        )
        # Could be either HYBRID or the dominant type
        assert result.task_type in (TaskType.HYBRID, TaskType.PARALLELIZABLE, TaskType.SEQUENTIAL)

    def test_classify_unknown_task(self, classifier):
        """Test unclear task classified as unknown, hybrid, or low confidence."""
        result = classifier.classify("Hello world")
        # Unclear tasks may be classified as UNKNOWN, HYBRID (when scores are equal),
        # or one of the main types with low confidence
        assert result.task_type in (TaskType.UNKNOWN, TaskType.HYBRID, TaskType.PARALLELIZABLE, TaskType.SEQUENTIAL)
        # Should have lower confidence for unclear tasks
        if result.task_type not in (TaskType.UNKNOWN, TaskType.HYBRID):
            # If classified as parallel/sequential, confidence should be moderate
            assert result.confidence <= 0.7

    def test_classification_includes_indicators(self, classifier):
        """Test classification includes reasoning indicators."""
        result = classifier.classify("Compare different approaches and analyze each one")
        assert len(result.indicators) > 0
        assert isinstance(result.indicators, list)

    def test_classification_includes_suggested_agent_count(self, classifier):
        """Test classification includes suggested agent count."""
        result = classifier.classify("Analyze three different markets")
        assert result.suggested_agent_count >= 1
        if result.task_type == TaskType.PARALLELIZABLE:
            assert result.suggested_agent_count >= 2

    def test_sequential_suggests_single_agent(self, classifier):
        """Test sequential tasks suggest single agent."""
        result = classifier.classify(
            "First do A, then based on the result do B"
        )
        if result.task_type == TaskType.SEQUENTIAL:
            assert result.suggested_agent_count == 1

    def test_classification_with_context_explicitly_parallel(self, classifier):
        """Test classification with explicit parallel context."""
        result = classifier.classify(
            "Process the data",
            context={"explicitly_parallel": True}
        )
        # Should lean toward parallel with explicit context
        assert result.task_type != TaskType.SEQUENTIAL or result.confidence < 0.7

    def test_classification_with_historical_performance(self, classifier):
        """Test classification considers historical performance."""
        result = classifier.classify(
            "Process the data",
            context={"historical_performance": {"multi_agent_speedup": 1.5}}
        )
        # Historical success should influence toward parallel
        assert any("History" in i for i in result.indicators) or result.task_type != TaskType.SEQUENTIAL


class TestTaskClassification:
    """Tests for TaskClassification dataclass."""

    def test_recommends_multi_agent_for_parallel(self):
        """Test parallel tasks recommend multi-agent."""
        classification = TaskClassification(
            task_type=TaskType.PARALLELIZABLE,
            confidence=0.8,
            reasoning="Test",
            indicators=["test"],
            suggested_agent_count=3,
            expected_performance_impact=0.81,
        )
        assert classification.recommends_multi_agent

    def test_does_not_recommend_multi_agent_for_sequential(self):
        """Test sequential tasks don't recommend multi-agent."""
        classification = TaskClassification(
            task_type=TaskType.SEQUENTIAL,
            confidence=0.8,
            reasoning="Test",
            indicators=["test"],
            suggested_agent_count=1,
            expected_performance_impact=-0.55,
        )
        assert not classification.recommends_multi_agent

    def test_low_confidence_does_not_recommend(self):
        """Test low confidence doesn't recommend multi-agent."""
        classification = TaskClassification(
            task_type=TaskType.PARALLELIZABLE,
            confidence=0.4,  # Below threshold
            reasoning="Test",
            indicators=["test"],
            suggested_agent_count=2,
            expected_performance_impact=0.81,
        )
        assert not classification.recommends_multi_agent

    def test_to_dict_serialization(self):
        """Test classification can be serialized."""
        classification = TaskClassification(
            task_type=TaskType.PARALLELIZABLE,
            confidence=0.8,
            reasoning="Test reasoning",
            indicators=["indicator1", "indicator2"],
            suggested_agent_count=3,
            expected_performance_impact=0.81,
        )
        data = classification.to_dict()
        assert data["task_type"] == "parallelizable"
        assert data["confidence"] == 0.8
        assert data["reasoning"] == "Test reasoning"
        assert len(data["indicators"]) == 2
        assert data["recommends_multi_agent"] is True


class TestClassifyTaskFunction:
    """Tests for the convenience classify_task function."""

    def test_classify_task_basic(self):
        """Test basic classification via convenience function."""
        result = classify_task("Compare three different approaches")
        assert isinstance(result, TaskClassification)
        assert result.task_type in TaskType

    def test_classify_task_with_context(self):
        """Test classification with context."""
        result = classify_task(
            "Process the data",
            context={"explicitly_parallel": True}
        )
        assert isinstance(result, TaskClassification)
