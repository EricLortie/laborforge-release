"""
Workflow Simulation Engine

Simulates workflow execution failures and tests resilience mechanisms:
- Execution flow and node transitions
- Checkpointing and state persistence
- Conditional routing decisions
- State merging from parallel branches
- Validation and schema compliance
"""

import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)


class WorkflowFailureMode(Enum):
    """Types of workflow failures to simulate."""
    NONE = "none"
    NODE_EXECUTION_ERROR = "node_execution_error"
    CHECKPOINT_FAILURE = "checkpoint_failure"
    ROUTING_ERROR = "routing_error"
    STATE_CORRUPTION = "state_corruption"
    TIMEOUT = "timeout"
    VALIDATION_ERROR = "validation_error"
    SCHEMA_MISMATCH = "schema_mismatch"


@dataclass
class SimulatedWorkflowNode:
    """A simulated workflow node for testing."""
    id: str
    type: str  # function_call, agent_call, conditional, parallel
    failure_mode: WorkflowFailureMode = WorkflowFailureMode.NONE
    latency_ms: int = 50
    outputs: Dict[str, Any] = None

    def __post_init__(self):
        if self.outputs is None:
            self.outputs = {}

    def execute(self, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """Simulate node execution."""
        time.sleep(self.latency_ms / 1000.0)

        if self.failure_mode == WorkflowFailureMode.NODE_EXECUTION_ERROR:
            raise RuntimeError(f"Node {self.id} execution failed")

        if self.failure_mode == WorkflowFailureMode.TIMEOUT:
            time.sleep(10)  # Would timeout
            return {"error": "timeout"}

        if self.failure_mode == WorkflowFailureMode.VALIDATION_ERROR:
            return {"error": "validation_failed", "missing_fields": ["required_field"]}

        return {**self.outputs, "node_id": self.id, "inputs_received": list(inputs.keys())}


@register_engine
class WorkflowSimulationEngine(SimulationEngine):
    """
    Workflow simulation engine.

    Tests:
    - Execution flow through multi-step workflows
    - Checkpoint persistence and recovery
    - Conditional routing correctness
    - State merging from parallel branches
    - Input/output validation
    """

    SCENARIOS = [
        "execution",
        "checkpointing",
        "routing",
        "state_merging",
        "validation",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.WORKFLOW

    @property
    def name(self) -> str:
        return "Workflow Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests workflow execution resilience: node execution, checkpointing, "
            "conditional routing, parallel state merging, and validation."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a workflow scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "execution":
            results = self._test_execution()
        elif scenario == "checkpointing":
            results = self._test_checkpointing()
        elif scenario == "routing":
            results = self._test_routing()
        elif scenario == "state_merging":
            results = self._test_state_merging()
        elif scenario == "validation":
            results = self._test_validation()

        return self._create_summary(scenario, results, started_at)

    def _test_execution(self) -> List[SimulationResult]:
        """Test workflow execution flow."""
        results = []

        # Test sequential execution
        def test_sequential():
            nodes = [
                SimulatedWorkflowNode("node1", "function_call"),
                SimulatedWorkflowNode("node2", "function_call"),
                SimulatedWorkflowNode("node3", "function_call"),
            ]
            state = {}
            for node in nodes:
                state = node.execute(state)
            return (True, "Sequential execution completed", {"nodes_executed": 3})

        results.append(self._run_test("sequential_execution", test_sequential))

        # Test execution with failure recovery
        def test_failure_recovery():
            nodes = [
                SimulatedWorkflowNode("node1", "function_call"),
                SimulatedWorkflowNode("node2", "function_call", WorkflowFailureMode.NODE_EXECUTION_ERROR),
                SimulatedWorkflowNode("node3", "function_call"),
            ]

            executed = 0
            failed = False
            for node in nodes:
                try:
                    node.execute({})
                    executed += 1
                except RuntimeError:
                    failed = True
                    break

            return (
                failed and executed == 1,
                "Execution stops on node failure as expected",
                {"executed": executed, "failed_at": "node2"},
            )

        results.append(self._run_test("failure_recovery", test_failure_recovery))

        # Test empty workflow
        def test_empty_workflow():
            nodes = []
            state = {"initial": True}
            for node in nodes:
                state = node.execute(state)
            return (state.get("initial") is True, "Empty workflow preserves state", {"state": state})

        results.append(self._run_test("empty_workflow", test_empty_workflow))

        return results

    def _test_checkpointing(self) -> List[SimulationResult]:
        """Test checkpoint persistence and recovery."""
        results = []

        # Simulate checkpoint state
        checkpoints = {}

        def save_checkpoint(execution_id: str, state: Dict) -> bool:
            checkpoints[execution_id] = state.copy()
            return True

        def load_checkpoint(execution_id: str) -> Optional[Dict]:
            return checkpoints.get(execution_id)

        # Test checkpoint save/load
        def test_checkpoint_save_load():
            exec_id = f"exec_{random.randint(1000, 9999)}"
            state = {"step": 2, "data": {"key": "value"}}

            saved = save_checkpoint(exec_id, state)
            loaded = load_checkpoint(exec_id)

            return (
                saved and loaded == state,
                "Checkpoint save and load successful",
                {"execution_id": exec_id},
            )

        results.append(self._run_test("checkpoint_save_load", test_checkpoint_save_load))

        # Test recovery from checkpoint
        def test_checkpoint_recovery():
            exec_id = f"exec_{random.randint(1000, 9999)}"
            initial_state = {"step": 1, "data": {"partial": True}}

            # Simulate crash after checkpoint
            save_checkpoint(exec_id, initial_state)

            # Recover and continue
            recovered_state = load_checkpoint(exec_id)
            if recovered_state:
                recovered_state["step"] = 2
                recovered_state["data"]["resumed"] = True

            return (
                recovered_state.get("data", {}).get("resumed") is True,
                "Recovery from checkpoint successful",
                {"recovered_step": recovered_state.get("step")},
            )

        results.append(self._run_test("checkpoint_recovery", test_checkpoint_recovery))

        # Test checkpoint not found
        def test_checkpoint_missing():
            loaded = load_checkpoint("nonexistent_exec")
            return (
                loaded is None,
                "Missing checkpoint returns None as expected",
                {},
            )

        results.append(self._run_test("checkpoint_missing", test_checkpoint_missing))

        return results

    def _test_routing(self) -> List[SimulationResult]:
        """Test conditional routing decisions."""
        results = []

        # Test basic conditional
        def test_basic_conditional():
            condition_value = True
            next_node = "true_branch" if condition_value else "false_branch"
            return (
                next_node == "true_branch",
                "Conditional routing to correct branch",
                {"condition": condition_value, "branch": next_node},
            )

        results.append(self._run_test("basic_conditional", test_basic_conditional))

        # Test routing with state evaluation
        def test_state_based_routing():
            state = {"score": 75, "threshold": 50}
            route = "pass" if state["score"] >= state["threshold"] else "fail"
            return (
                route == "pass",
                "State-based routing correct",
                {"score": state["score"], "route": route},
            )

        results.append(self._run_test("state_based_routing", test_state_based_routing))

        # Test default route fallback
        def test_default_route():
            routes = {"high": "score > 90", "low": "score < 10"}
            state = {"score": 50}  # No condition matches

            # Check conditions
            matched = None
            for route_name, condition in routes.items():
                # Simple evaluation simulation
                if route_name == "high" and state["score"] > 90:
                    matched = route_name
                elif route_name == "low" and state["score"] < 10:
                    matched = route_name

            final_route = matched or "default"
            return (
                final_route == "default",
                "Default route used when no condition matches",
                {"final_route": final_route},
            )

        results.append(self._run_test("default_route", test_default_route))

        return results

    def _test_state_merging(self) -> List[SimulationResult]:
        """Test parallel branch state merging."""
        results = []

        # Test simple merge
        def test_simple_merge():
            branch_a = {"result_a": 10, "source": "branch_a"}
            branch_b = {"result_b": 20, "source": "branch_b"}

            # Merge strategy: combine all keys
            merged = {**branch_a, **branch_b}

            return (
                merged.get("result_a") == 10 and merged.get("result_b") == 20,
                "Simple merge combines results",
                {"merged_keys": list(merged.keys())},
            )

        results.append(self._run_test("simple_merge", test_simple_merge))

        # Test merge with conflict (last write wins)
        def test_merge_conflict():
            branch_a = {"status": "completed_a", "shared": "from_a"}
            branch_b = {"status": "completed_b", "shared": "from_b"}

            # Last write wins
            merged = {**branch_a, **branch_b}

            return (
                merged.get("shared") == "from_b",
                "Merge conflict resolved with last-write-wins",
                {"final_shared": merged.get("shared")},
            )

        results.append(self._run_test("merge_conflict", test_merge_conflict))

        # Test merge with aggregation
        def test_merge_aggregation():
            branches = [
                {"count": 5, "items": ["a", "b"]},
                {"count": 3, "items": ["c"]},
                {"count": 2, "items": ["d", "e"]},
            ]

            # Custom aggregation
            merged = {
                "total_count": sum(b["count"] for b in branches),
                "all_items": [item for b in branches for item in b["items"]],
            }

            return (
                merged["total_count"] == 10 and len(merged["all_items"]) == 5,
                "Aggregation merge combines values correctly",
                {"total_count": merged["total_count"], "item_count": len(merged["all_items"])},
            )

        results.append(self._run_test("merge_aggregation", test_merge_aggregation))

        return results

    def _test_validation(self) -> List[SimulationResult]:
        """Test input/output validation."""
        results = []

        # Define simple validation
        def validate_output(output: Dict, schema: Dict) -> tuple[bool, str]:
            required = schema.get("required", [])
            for field in required:
                if field not in output:
                    return False, f"Missing required field: {field}"
            return True, "Validation passed"

        # Test valid output
        def test_valid_output():
            output = {"result": "success", "data": {"id": 123}}
            schema = {"required": ["result"]}
            valid, msg = validate_output(output, schema)
            return (valid, msg, {"output_keys": list(output.keys())})

        results.append(self._run_test("valid_output", test_valid_output))

        # Test missing required field
        def test_missing_field():
            output = {"data": {"id": 123}}
            schema = {"required": ["result", "data"]}
            valid, msg = validate_output(output, schema)
            return (
                not valid,
                "Missing field detected correctly",
                {"validation_message": msg},
            )

        results.append(self._run_test("missing_field", test_missing_field))

        # Test empty schema (no validation)
        def test_empty_schema():
            output = {"anything": "goes"}
            schema = {}
            valid, msg = validate_output(output, schema)
            return (valid, "Empty schema accepts any output", {})

        results.append(self._run_test("empty_schema", test_empty_schema))

        return results
