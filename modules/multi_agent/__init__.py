"""
Multi-Agent Coordination Module

Implements coordination metrics, task classification, and architecture selection
based on research findings from "Towards a Science of Scaling Agent Systems"
(Google/MIT Research, 2024).

Key concepts:
- 45% Capability Saturation Threshold: When single agent accuracy > 45%,
  multi-agent coordination adds diminishing returns
- Error Amplification: Independent agents 17.2x vs Centralized 4.4x
- Task-Dependent Performance: Parallelizable +81%, Sequential -39% to -70%
- Four Coordination Metrics: Efficiency, Overhead, Error Amplification, Redundancy
"""

from modules.multi_agent.coordination_metrics import (
    CoordinationMetrics,
    CoordinationEfficiency,
    calculate_coordination_efficiency,
    calculate_error_amplification,
    calculate_coordination_overhead,
    calculate_redundancy_factor,
)

from modules.multi_agent.task_classifier import (
    TaskType,
    TaskClassification,
    TaskClassifier,
    classify_task,
)

from modules.multi_agent.capability_tracker import (
    CapabilityMetrics,
    CapabilitySaturationTracker,
    SATURATION_THRESHOLD,
)

from modules.multi_agent.architecture_advisor import (
    ArchitectureType,
    ArchitectureRecommendation,
    ArchitectureAdvisor,
    recommend_architecture,
)

__all__ = [
    # Coordination Metrics
    "CoordinationMetrics",
    "CoordinationEfficiency",
    "calculate_coordination_efficiency",
    "calculate_error_amplification",
    "calculate_coordination_overhead",
    "calculate_redundancy_factor",
    # Task Classification
    "TaskType",
    "TaskClassification",
    "TaskClassifier",
    "classify_task",
    # Capability Tracking
    "CapabilityMetrics",
    "CapabilitySaturationTracker",
    "SATURATION_THRESHOLD",
    # Architecture Selection
    "ArchitectureType",
    "ArchitectureRecommendation",
    "ArchitectureAdvisor",
    "recommend_architecture",
]
