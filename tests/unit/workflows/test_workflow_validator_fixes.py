# tests/unit/workflows/test_workflow_validator_fixes.py
"""
Unit tests for workflow validator fixes:
- Cyclic pattern allowlist for multi-agent workflows
"""

import pytest
from unittest.mock import Mock, patch

from modules.workflows.validator import WorkflowValidator


class TestCyclicPatternAllowlist:
    """Test cyclic pattern detection with allowlist."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def validator(self, mock_db):
        """Create a validator instance."""
        return WorkflowValidator(mock_db)

    def test_detects_simple_cycle_as_error(self, validator):
        """Simple cycles without multi-agent nodes should be errors."""
        reactflow_def = {
            "nodes": [
                {"id": "node1", "type": "log"},
                {"id": "node2", "type": "log"},
                {"id": "node3", "type": "log"},
            ],
            "edges": [
                {"source": "node1", "target": "node2"},
                {"source": "node2", "target": "node3"},
                {"source": "node3", "target": "node1"},  # Creates cycle
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 1
        assert "Circular dependency detected" in errors[0]

    def test_allows_multi_agent_orchestrator_cycle(self, validator):
        """Cycles with multi_agent_orchestrator should be allowed."""
        reactflow_def = {
            "nodes": [
                {"id": "orchestrator", "type": "multi_agent_orchestrator"},
                {"id": "participant", "type": "multi_agent_participant"},
                {"id": "log", "type": "log"},
            ],
            "edges": [
                {"source": "orchestrator", "target": "participant"},
                {"source": "participant", "target": "log"},
                {"source": "log", "target": "orchestrator"},  # Cycle back to orchestrator
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0  # Should not report error for multi-agent cycle

    def test_allows_participant_judge_cycle(self, validator):
        """Cycles with participant and judge nodes should be allowed."""
        reactflow_def = {
            "nodes": [
                {"id": "orchestrator", "type": "multi_agent_orchestrator"},
                {"id": "participant", "type": "multi_agent_participant"},
                {"id": "judge", "type": "multi_agent_judge"},
            ],
            "edges": [
                {"source": "orchestrator", "target": "participant"},
                {"source": "participant", "target": "judge"},
                {"source": "judge", "target": "orchestrator"},  # Cycle
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0

    def test_can_disable_multi_agent_cycle_allowlist(self, validator):
        """Should report error when allowlist is disabled."""
        reactflow_def = {
            "nodes": [
                {"id": "orchestrator", "type": "multi_agent_orchestrator"},
                {"id": "participant", "type": "multi_agent_participant"},
            ],
            "edges": [
                {"source": "orchestrator", "target": "participant"},
                {"source": "participant", "target": "orchestrator"},
            ]
        }

        errors = validator._detect_circular_dependencies(
            reactflow_def,
            allow_multi_agent_cycles=False
        )
        assert len(errors) == 1
        assert "Circular dependency detected" in errors[0]

    def test_no_cycle_returns_no_errors(self, validator):
        """Linear workflows should pass."""
        reactflow_def = {
            "nodes": [
                {"id": "start", "type": "manual_trigger"},
                {"id": "process", "type": "agent_call"},
                {"id": "end", "type": "log"},
            ],
            "edges": [
                {"source": "start", "target": "process"},
                {"source": "process", "target": "end"},
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0

    def test_empty_workflow_returns_no_errors(self, validator):
        """Empty workflows should pass."""
        reactflow_def = {"nodes": [], "edges": []}
        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0

    def test_missing_nodes_key_returns_no_errors(self, validator):
        """Missing nodes key should not crash."""
        reactflow_def = {"edges": []}
        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0

    def test_mixed_cycle_with_one_multi_agent_node(self, validator):
        """Cycle with at least one multi-agent node should be allowed."""
        reactflow_def = {
            "nodes": [
                {"id": "orchestrator", "type": "multi_agent_orchestrator"},
                {"id": "log1", "type": "log"},
                {"id": "log2", "type": "log"},
            ],
            "edges": [
                {"source": "orchestrator", "target": "log1"},
                {"source": "log1", "target": "log2"},
                {"source": "log2", "target": "orchestrator"},  # Cycle
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0  # Allowed because orchestrator is in cycle

    def test_disconnected_cycle_detected(self, validator):
        """Disconnected cycles should still be detected."""
        reactflow_def = {
            "nodes": [
                {"id": "start", "type": "manual_trigger"},
                {"id": "end", "type": "log"},
                # Disconnected cycle
                {"id": "cycle1", "type": "log"},
                {"id": "cycle2", "type": "log"},
            ],
            "edges": [
                {"source": "start", "target": "end"},
                {"source": "cycle1", "target": "cycle2"},
                {"source": "cycle2", "target": "cycle1"},  # Disconnected cycle
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 1

    def test_supervised_agent_team_pattern(self, validator):
        """Real supervised-agent-team workflow pattern should pass."""
        # This matches the actual workflow definition from workflows.yaml
        reactflow_def = {
            "nodes": [
                {"id": "trigger_1", "type": "manual_trigger"},
                {"id": "orchestrator_1", "type": "multi_agent_orchestrator"},
                {"id": "participant_1", "type": "multi_agent_participant"},
                {"id": "log_1", "type": "log"},
                {"id": "end_1", "type": "log"},
            ],
            "edges": [
                {"id": "e_start", "source": "start", "target": "trigger_1"},
                {"id": "e1", "source": "trigger_1", "target": "orchestrator_1"},
                {"id": "e2", "source": "orchestrator_1", "target": "participant_1"},
                {"id": "e3", "source": "participant_1", "target": "log_1"},
                {"id": "e4", "source": "log_1", "target": "orchestrator_1"},  # Cycle back
                {"id": "e_end", "source": "end_1", "target": "end"},
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0

    def test_multi_agent_judge_cycle_pattern(self, validator):
        """Multi-agent orchestrator/participant/judge cycle should pass."""
        reactflow_def = {
            "nodes": [
                {"id": "trigger_1", "type": "manual_trigger"},
                {"id": "orchestrator_1", "type": "multi_agent_orchestrator"},
                {"id": "participant_1", "type": "multi_agent_participant"},
                {"id": "judge_1", "type": "multi_agent_judge"},
                {"id": "log_1", "type": "log"},
            ],
            "edges": [
                {"source": "trigger_1", "target": "orchestrator_1"},
                {"source": "orchestrator_1", "target": "participant_1"},
                {"source": "participant_1", "target": "judge_1"},
                {"source": "judge_1", "target": "log_1"},
                {"source": "log_1", "target": "orchestrator_1"},  # Cycle
            ]
        }

        errors = validator._detect_circular_dependencies(reactflow_def)
        assert len(errors) == 0


class TestCyclicPatternNodeTypes:
    """Test that the correct node types are in the allowlist."""

    def test_allowlist_contains_expected_types(self):
        """Verify the allowlist contains all expected multi-agent node types."""
        expected_types = {
            "multi_agent_orchestrator",
            "multi_agent_participant",
            "multi_agent_judge",
            "orchestrator",
            "participant",
        }

        assert WorkflowValidator.CYCLIC_PATTERN_NODE_TYPES == expected_types


class TestFunctionReferenceValidation:
    """Test validation for function_call node references."""

    @pytest.fixture
    def validator(self):
        return WorkflowValidator(Mock())

    def test_detects_missing_function_reference(self, validator):
        reactflow_def = {
            "nodes": [
                {
                    "id": "calc_period",
                    "type": "function_call",
                    "data": {
                        "config": {
                            "function": "modules.services.report_generation_service.not_a_real_function"
                        }
                    },
                }
            ],
            "edges": [],
        }
        errors = validator.validate_function_references(reactflow_def)
        assert len(errors) == 1
        assert "missing function" in errors[0]

    def test_accepts_valid_function_reference(self, validator):
        reactflow_def = {
            "nodes": [
                {
                    "id": "calc_period",
                    "type": "function_call",
                    "data": {
                        "config": {
                            "function": "modules.services.report_generation_service.calculate_report_period"
                        }
                    },
                }
            ],
            "edges": [],
        }
        errors = validator.validate_function_references(reactflow_def)
        assert errors == []
