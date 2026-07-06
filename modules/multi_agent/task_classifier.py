"""
Task Classification for Multi-Agent Architecture Selection

Classifies tasks based on their parallelizability to inform architecture selection.

Research findings from "Towards a Science of Scaling Agent Systems":
- Parallelizable tasks: +81% performance improvement with multi-agent
- Sequential tasks: -39% to -70% performance with multi-agent
- Task classification is critical for architecture selection

Task Types:
- PARALLELIZABLE: Independent subtasks that can run concurrently
- SEQUENTIAL: Tasks with dependencies requiring ordered execution
- HYBRID: Mix of parallel and sequential phases
- UNKNOWN: Cannot classify (default to conservative approach)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


class TaskType(str, Enum):
    """Task parallelizability classification."""
    PARALLELIZABLE = "parallelizable"  # +81% performance with multi-agent
    SEQUENTIAL = "sequential"  # -39% to -70% with multi-agent
    HYBRID = "hybrid"  # Mixed parallel/sequential phases
    UNKNOWN = "unknown"  # Cannot classify


# Performance impact from research
TASK_TYPE_PERFORMANCE_IMPACT = {
    TaskType.PARALLELIZABLE: 0.81,  # +81% improvement
    TaskType.SEQUENTIAL: -0.55,  # Average of -39% to -70%
    TaskType.HYBRID: 0.15,  # Modest improvement
    TaskType.UNKNOWN: 0.0,  # No expected change
}


@dataclass
class TaskClassification:
    """
    Result of task classification analysis.

    Contains the classified type and reasoning for transparency.
    """
    task_type: TaskType
    confidence: float  # 0-1 confidence in classification
    reasoning: str  # Explanation of classification
    indicators: List[str]  # Specific features that led to classification
    suggested_agent_count: int  # Recommended number of agents
    expected_performance_impact: float  # Expected % change with multi-agent

    @property
    def recommends_multi_agent(self) -> bool:
        """Whether classification suggests multi-agent approach."""
        return (
            self.task_type in (TaskType.PARALLELIZABLE, TaskType.HYBRID)
            and self.confidence >= 0.6
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "task_type": self.task_type.value,
            "confidence": round(self.confidence, 3),
            "reasoning": self.reasoning,
            "indicators": self.indicators,
            "suggested_agent_count": self.suggested_agent_count,
            "expected_performance_impact": round(self.expected_performance_impact, 3),
            "recommends_multi_agent": self.recommends_multi_agent,
        }


class TaskClassifier:
    """
    Classifies tasks for multi-agent architecture selection.

    Uses heuristics based on:
    - Keyword analysis
    - Task structure detection
    - Domain-specific patterns
    - Historical performance (when available)
    """

    # Keywords indicating parallelizable tasks
    PARALLEL_KEYWORDS: Set[str] = {
        "each", "all", "every", "multiple", "various", "several",
        "compare", "analyze multiple", "review all", "check each",
        "simultaneously", "concurrently", "in parallel", "batch",
        "independent", "separately", "different aspects",
    }

    # Keywords indicating sequential tasks
    SEQUENTIAL_KEYWORDS: Set[str] = {
        "then", "after", "before", "first", "next", "finally",
        "step by step", "sequentially", "in order", "depends on",
        "prerequisite", "following", "once", "when done",
        "based on the result", "using the output", "chain",
    }

    # Domain patterns for parallelizable tasks
    PARALLEL_PATTERNS: List[re.Pattern] = [
        re.compile(r"(compare|contrast|evaluate)\s+(multiple|different|various)", re.I),
        re.compile(r"(analyze|review|check)\s+(each|all|every)", re.I),
        re.compile(r"(multiple|several|various)\s+(options|approaches|solutions)", re.I),
        re.compile(r"(gather|collect|find)\s+(information|data)\s+(from|about)\s+(different|multiple)", re.I),
        re.compile(r"(research|investigate)\s+.+\s+and\s+.+\s+and", re.I),  # Multiple topics
    ]

    # Domain patterns for sequential tasks
    SEQUENTIAL_PATTERNS: List[re.Pattern] = [
        re.compile(r"(first|start by|begin with)\s+.+\s+(then|next|after)", re.I),
        re.compile(r"step\s*\d+", re.I),
        re.compile(r"(depends|dependent)\s+on", re.I),
        re.compile(r"(using|based on)\s+(the|that)\s+(result|output|response)", re.I),
        re.compile(r"(refine|improve|iterate)\s+(on|based on)", re.I),
    ]

    # Task domains that are typically parallelizable
    PARALLEL_DOMAINS: Set[str] = {
        "research", "comparison", "analysis", "brainstorming",
        "review", "audit", "evaluation", "assessment",
    }

    # Task domains that are typically sequential
    SEQUENTIAL_DOMAINS: Set[str] = {
        "debugging", "troubleshooting", "migration", "deployment",
        "tutorial", "walkthrough", "setup", "installation",
    }

    def __init__(self, min_confidence: float = 0.5):
        """
        Initialize classifier.

        Args:
            min_confidence: Minimum confidence to return non-UNKNOWN classification
        """
        self.min_confidence = min_confidence

    def classify(
        self,
        task_description: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> TaskClassification:
        """
        Classify a task based on its description and context.

        Args:
            task_description: Natural language task description
            context: Optional context (e.g., conversation history, domain hints)

        Returns:
            TaskClassification with type, confidence, and reasoning
        """
        task_lower = task_description.lower()
        context = context or {}

        # Collect evidence
        parallel_score = 0.0
        sequential_score = 0.0
        indicators: List[str] = []

        # Keyword analysis
        parallel_keywords_found = []
        for kw in self.PARALLEL_KEYWORDS:
            if kw in task_lower:
                parallel_score += 0.15
                parallel_keywords_found.append(kw)

        if parallel_keywords_found:
            indicators.append(f"Parallel keywords: {', '.join(parallel_keywords_found[:3])}")

        sequential_keywords_found = []
        for kw in self.SEQUENTIAL_KEYWORDS:
            if kw in task_lower:
                sequential_score += 0.15
                sequential_keywords_found.append(kw)

        if sequential_keywords_found:
            indicators.append(f"Sequential keywords: {', '.join(sequential_keywords_found[:3])}")

        # Pattern matching
        for pattern in self.PARALLEL_PATTERNS:
            if pattern.search(task_description):
                parallel_score += 0.25
                indicators.append(f"Parallel pattern: {pattern.pattern[:30]}...")
                break  # Only count once

        for pattern in self.SEQUENTIAL_PATTERNS:
            if pattern.search(task_description):
                sequential_score += 0.25
                indicators.append(f"Sequential pattern: {pattern.pattern[:30]}...")
                break  # Only count once

        # Domain analysis
        for domain in self.PARALLEL_DOMAINS:
            if domain in task_lower:
                parallel_score += 0.20
                indicators.append(f"Parallel domain: {domain}")
                break

        for domain in self.SEQUENTIAL_DOMAINS:
            if domain in task_lower:
                sequential_score += 0.20
                indicators.append(f"Sequential domain: {domain}")
                break

        # Subtask count heuristic (lists, numbered items)
        subtask_count = self._count_potential_subtasks(task_description)
        if subtask_count >= 3:
            parallel_score += 0.15
            indicators.append(f"Multiple subtasks detected: {subtask_count}")
        elif subtask_count == 1:
            sequential_score += 0.10
            indicators.append("Single focused task")

        # Context hints
        if context.get("explicitly_parallel"):
            parallel_score += 0.30
            indicators.append("Context: explicitly parallel")
        if context.get("explicitly_sequential"):
            sequential_score += 0.30
            indicators.append("Context: explicitly sequential")

        # Historical data (if available)
        if context.get("historical_performance"):
            hist = context["historical_performance"]
            if hist.get("multi_agent_speedup", 1.0) > 1.2:
                parallel_score += 0.20
                indicators.append("History: multi-agent effective")
            elif hist.get("multi_agent_speedup", 1.0) < 0.9:
                sequential_score += 0.20
                indicators.append("History: single-agent better")

        # Normalize scores
        total_score = parallel_score + sequential_score
        if total_score > 0:
            parallel_score /= total_score
            sequential_score /= total_score
        else:
            parallel_score = 0.5
            sequential_score = 0.5

        # Determine classification
        task_type, confidence, reasoning = self._determine_classification(
            parallel_score, sequential_score, indicators
        )

        # Suggest agent count based on classification
        suggested_count = self._suggest_agent_count(task_type, subtask_count)

        # Expected performance impact
        expected_impact = TASK_TYPE_PERFORMANCE_IMPACT.get(task_type, 0.0)

        return TaskClassification(
            task_type=task_type,
            confidence=confidence,
            reasoning=reasoning,
            indicators=indicators,
            suggested_agent_count=suggested_count,
            expected_performance_impact=expected_impact,
        )

    def _count_potential_subtasks(self, text: str) -> int:
        """Count potential independent subtasks in text."""
        count = 0

        # Numbered lists
        numbered = re.findall(r"^\s*\d+[\.\)]\s+", text, re.MULTILINE)
        count = max(count, len(numbered))

        # Bullet points
        bullets = re.findall(r"^\s*[-*•]\s+", text, re.MULTILINE)
        count = max(count, len(bullets))

        # "and" conjunctions (rough indicator of parallel items)
        ands = text.lower().count(" and ")
        if ands >= 2:
            count = max(count, ands + 1)

        return count

    def _determine_classification(
        self,
        parallel_score: float,
        sequential_score: float,
        indicators: List[str],
    ) -> tuple[TaskType, float, str]:
        """Determine final classification from scores."""
        score_diff = abs(parallel_score - sequential_score)

        if score_diff < 0.15:
            # Scores too close - likely hybrid or unknown
            if parallel_score > 0.4 and sequential_score > 0.4:
                return (
                    TaskType.HYBRID,
                    0.5 + score_diff,
                    "Task shows both parallel and sequential characteristics",
                )
            else:
                return (
                    TaskType.UNKNOWN,
                    0.3,
                    "Insufficient evidence for classification",
                )

        if parallel_score > sequential_score:
            confidence = min(0.95, 0.5 + score_diff)
            if confidence < self.min_confidence:
                return TaskType.UNKNOWN, confidence, "Low confidence in parallel classification"
            return (
                TaskType.PARALLELIZABLE,
                confidence,
                f"Task has {len([i for i in indicators if 'Parallel' in i])} parallel indicators",
            )
        else:
            confidence = min(0.95, 0.5 + score_diff)
            if confidence < self.min_confidence:
                return TaskType.UNKNOWN, confidence, "Low confidence in sequential classification"
            return (
                TaskType.SEQUENTIAL,
                confidence,
                f"Task has {len([i for i in indicators if 'Sequential' in i])} sequential indicators",
            )

    def _suggest_agent_count(self, task_type: TaskType, subtask_count: int) -> int:
        """Suggest optimal agent count based on classification."""
        if task_type == TaskType.SEQUENTIAL:
            return 1  # Sequential tasks don't benefit from multi-agent
        elif task_type == TaskType.PARALLELIZABLE:
            # Cap at reasonable number (research shows diminishing returns)
            return min(max(2, subtask_count), 5)
        elif task_type == TaskType.HYBRID:
            return min(max(2, subtask_count // 2), 4)
        else:
            return 1  # Conservative default


def classify_task(
    task_description: str,
    context: Optional[Dict[str, Any]] = None,
) -> TaskClassification:
    """
    Convenience function to classify a task.

    Args:
        task_description: Natural language task description
        context: Optional context dict

    Returns:
        TaskClassification result

    Example:
        >>> result = classify_task("Compare the pricing of AWS, GCP, and Azure")
        >>> result.task_type
        TaskType.PARALLELIZABLE
        >>> result.suggested_agent_count
        3
    """
    classifier = TaskClassifier()
    return classifier.classify(task_description, context)
