"""
Parallel Execution Nodes for LangGraph Workflows

These nodes enable parallel execution patterns using LangGraph's Send API:
- ParallelMapNode: Process list items concurrently
- ParallelAgentsNode: Query multiple agents simultaneously
- SubworkflowNode: Call another workflow as a subgraph
- FanOutFanInNode: Fan-out to parallel workers and fan-in results

All nodes leverage LangGraph's Send command for dynamic subgraph spawning.
"""

import logging
import asyncio
from typing import Dict, Any, List, Optional, Union
from datetime import datetime, timezone

from langgraph.types import Command, Send
from langgraph.graph import END

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class ParallelMapNode(WorkflowNode):
    """
    Map-reduce style parallel processing node using LangGraph Send API.

    Takes a list of items from state and spawns parallel worker nodes for each.
    Results are collected and aggregated back into state.

    Config:
        items_key: State key containing list of items to process
        worker_node: Node ID to spawn for each item
        result_key: State key to store aggregated results (default: "parallel_results")
        max_parallel: Maximum concurrent workers (default: 10)
        timeout_per_item_seconds: Timeout per item (default: 60)

    Output:
        Returns Send commands to spawn parallel worker nodes.

    Usage in workflow definition:
        {
            "type": "parallel_map",
            "config": {
                "items_key": "documents",
                "worker_node": "process_document",
                "result_key": "processed_docs"
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "parallel_map", config, label)

    async def execute(self, state: WorkflowState) -> Union[Dict[str, Any], List[Send]]:
        """Spawn parallel workers for each item in the list."""

        items_key = self._get_config_value("items_key", required=True)
        worker_node = self._get_config_value("worker_node", required=True)
        max_parallel = self._get_config_value("max_parallel", default=10)

        # Get items from state
        items = state.state.get(items_key, [])

        if not items:
            logger.info(f"[{self.node_id}] No items to process in '{items_key}'")
            return {
                "state": {
                    "parallel_status": "empty",
                    "parallel_count": 0,
                },
                "logs": [f"No items found in '{items_key}'"],
            }

        if not isinstance(items, list):
            items = [items]  # Wrap single item in list

        # Limit parallel workers
        items_to_process = items[:max_parallel]
        if len(items) > max_parallel:
            logger.warning(
                f"[{self.node_id}] Limiting parallel workers from {len(items)} to {max_parallel}"
            )

        logger.info(f"[{self.node_id}] Spawning {len(items_to_process)} parallel workers to '{worker_node}'")

        # Create Send commands for each item
        # Each Send creates a separate execution branch
        sends = [
            Send(
                worker_node,
                {
                    # Preserve execution context
                    "workflow_id": state.workflow_id,
                    "execution_id": state.execution_id,
                    "ecosystem_id": state.ecosystem_id,
                    # Item-specific data
                    "state": {
                        "parallel_item": item,
                        "parallel_index": i,
                        "parallel_total": len(items_to_process),
                        "parallel_source_node": self.node_id,
                    },
                }
            )
            for i, item in enumerate(items_to_process)
        ]

        return sends


class ParallelAgentsNode(WorkflowNode):
    """
    Query multiple agents in parallel and merge results.

    Spawns parallel agent calls and aggregates responses for comparison,
    consensus building, or ensemble processing.

    Config:
        agent_ids: List of agent IDs to query (can be dynamic: "{{state.selected_agents}}")
        prompt: Prompt to send to all agents (can be dynamic)
        result_key: State key to store responses (default: "agent_responses")
        merge_strategy: How to handle results - "list", "first", "consensus" (default: "list")
        timeout_seconds: Timeout for all agents (default: 120)

    Output:
        Returns Send commands to spawn parallel agent query nodes.

    Usage:
        {
            "type": "parallel_agents",
            "config": {
                "agent_ids": [1, 2, 3],
                "prompt": "{{state.question}}",
                "merge_strategy": "list"
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "parallel_agents", config, label)

    async def execute(self, state: WorkflowState) -> Union[Dict[str, Any], List[Send]]:
        """Spawn parallel agent queries."""

        agent_ids_raw = self._get_config_value("agent_ids", required=True)
        prompt_template = self._get_config_value("prompt", required=True)
        worker_node = self._get_config_value("worker_node", default="__parallel_agent_worker")

        # Interpolate agent_ids if it's a template
        agent_ids = self._interpolate(agent_ids_raw, state)
        if isinstance(agent_ids, str):
            # Try to parse as comma-separated list
            agent_ids = [int(x.strip()) for x in agent_ids.split(",") if x.strip().isdigit()]

        if not agent_ids:
            logger.warning(f"[{self.node_id}] No agent IDs provided")
            return {
                "state": {"agent_responses": []},
                "logs": ["No agents to query"],
            }

        # Interpolate prompt
        prompt = self._interpolate(prompt_template, state)

        logger.info(f"[{self.node_id}] Querying {len(agent_ids)} agents in parallel")

        # Create Send commands for each agent
        sends = [
            Send(
                worker_node,
                {
                    "workflow_id": state.workflow_id,
                    "execution_id": state.execution_id,
                    "ecosystem_id": state.ecosystem_id,
                    "state": {
                        "parallel_agent_id": agent_id,
                        "parallel_prompt": prompt,
                        "parallel_index": i,
                        "parallel_source_node": self.node_id,
                    },
                }
            )
            for i, agent_id in enumerate(agent_ids)
        ]

        return sends


class ParallelAgentWorkerNode(WorkflowNode):
    """
    Internal worker node for parallel agent queries.

    This is automatically created as a target for ParallelAgentsNode.
    It executes a single agent query and returns the result.

    Config:
        (Inherited from Send payload)

    Output State:
        parallel_result: Agent's response
        parallel_agent_id: ID of the agent that responded
        parallel_index: Index in the parallel batch
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "parallel_agent_worker", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute a single agent query."""

        from modules.database import SessionLocal
        from modules.workflows.nodes.multi_agent import _run_canonical_agent_turn, ProviderUnavailableError

        agent_id = state.state.get("parallel_agent_id")
        prompt = state.state.get("parallel_prompt")
        index = state.state.get("parallel_index", 0)
        ecosystem_id = state.ecosystem_id

        if not agent_id or not prompt:
            return {
                "state": {
                    "parallel_result": None,
                    "parallel_error": "Missing agent_id or prompt",
                    "parallel_index": index,
                },
            }

        db = SessionLocal()
        try:
            start_time = datetime.now(timezone.utc)

            try:
                response = await _run_canonical_agent_turn(
                    db=db,
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    prompt_override=None,
                    user_message=prompt,
                    disable_tools=False,
                    metadata={
                        "node_id": self.node_id,
                        "parallel_source": state.state.get("parallel_source_node"),
                        "parallel_index": index,
                        # Pass through outer-conversation id when the
                        # workflow set one, so cost records re-anchor
                        # rather than land with NULL conversation_id.
                        "workflow_conversation_id": state.state.get("conversation_id"),
                    },
                    # Parallel worker output is captured in workflow
                    # state and returned to the parent workflow — the
                    # inner conversation is throwaway.
                    persist_conversation=False,
                )
            except ProviderUnavailableError as e:
                return {
                    "state": {
                        "parallel_result": None,
                        "parallel_error": str(e),
                        "parallel_agent_id": agent_id,
                        "parallel_index": index,
                    },
                    "logs": [f"Agent {agent_id} skipped: provider unavailable"],
                }

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            return {
                "state": {
                    "parallel_result": response,
                    "parallel_agent_id": agent_id,
                    "parallel_index": index,
                    "parallel_duration_ms": duration_ms,
                },
                "logs": [f"Agent {agent_id} responded in {duration_ms}ms"],
            }

        finally:
            db.close()


class SubworkflowNode(WorkflowNode):
    """
    Call another workflow as a subworkflow.

    Enables hierarchical workflow composition by executing another workflow
    and returning its results to the parent workflow.

    Config:
        workflow_id: ID of workflow to call (can be dynamic)
        workflow_slug: Slug of workflow to call (alternative to workflow_id)
        input_mapping: Map parent state keys to subworkflow input keys
        output_mapping: Map subworkflow output keys to parent state keys
        wait_for_completion: Whether to wait for result (default: True)
        timeout_seconds: Execution timeout (default: 3600)

    Output State:
        subworkflow_result: Result from subworkflow
        subworkflow_execution_id: Execution ID of the subworkflow
        subworkflow_status: Completion status

    Usage:
        {
            "type": "call_subworkflow",
            "config": {
                "workflow_slug": "document-processor",
                "input_mapping": {
                    "document_id": "{{state.doc_id}}"
                },
                "output_mapping": {
                    "processed_content": "document_content"
                }
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "call_subworkflow", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute a subworkflow and return its results."""

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        workflow_id_raw = self._get_config_value("workflow_id")
        workflow_slug = self._get_config_value("workflow_slug")
        input_mapping = self._get_config_value("input_mapping", default={})
        output_mapping = self._get_config_value("output_mapping", default={})
        timeout = self._get_config_value("timeout_seconds", default=3600)

        db = SessionLocal()
        try:
            # Resolve workflow
            if workflow_id_raw:
                workflow_id = int(self._interpolate(str(workflow_id_raw), state))
                workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.id == workflow_id,
                    LangGraphWorkflow.is_active == True,
                ).first()
            elif workflow_slug:
                slug = self._interpolate(workflow_slug, state)
                workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.slug == slug,
                    LangGraphWorkflow.is_active == True,
                    LangGraphWorkflow.can_be_called_as_subworkflow == True,
                ).first()
            else:
                raise NodeExecutionError(
                    self.node_id,
                    "Either workflow_id or workflow_slug must be provided"
                )

            if not workflow:
                raise NodeExecutionError(
                    self.node_id,
                    f"Subworkflow not found or not callable as subworkflow"
                )

            # Build subworkflow input from parent state
            subworkflow_input = {}
            for target_key, source_expr in input_mapping.items():
                subworkflow_input[target_key] = self._interpolate(source_expr, state)

            # Add execution context metadata
            subworkflow_input["__parent_execution_id"] = state.execution_id
            subworkflow_input["__parent_workflow_id"] = state.workflow_id
            subworkflow_input["__parent_node_id"] = self.node_id
            subworkflow_input["ecosystem_id"] = state.ecosystem_id

            logger.info(
                f"[{self.node_id}] Executing subworkflow '{workflow.slug}' (id={workflow.id})"
            )

            # Execute subworkflow using the standalone function
            start_time = datetime.now(timezone.utc)

            # Collect results from the async generator
            final_result = None
            from modules.workflows.executor import WorkflowExecutor

            # Create executor without passing sync session (it will create its own async session)
            executor = WorkflowExecutor()

            async for event in executor.execute_workflow(
                workflow=workflow,
                input_state=subworkflow_input,
                trigger_type="subworkflow",
                triggered_by_user_id=None,
                config_overrides={"recursion_limit": 50, "timeout_seconds": timeout},
                parent_execution_id=state.execution_id,
                is_subworkflow=True,
            ):
                # Keep track of the final result
                if event.get("completed"):
                    final_result = event

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            # Map output to parent state
            output_state = {}
            subworkflow_output = final_result.get("output_state", {}) if final_result else {}

            for parent_key, subworkflow_key in output_mapping.items():
                if subworkflow_key in subworkflow_output:
                    output_state[parent_key] = subworkflow_output[subworkflow_key]

            # Include full subworkflow result
            output_state["subworkflow_result"] = subworkflow_output
            output_state["subworkflow_execution_id"] = final_result.get("execution_id") if final_result else None
            output_state["subworkflow_status"] = final_result.get("status", "unknown") if final_result else "error"

            return {
                "state": output_state,
                "logs": [
                    f"Subworkflow '{workflow.slug}' completed in {duration_ms}ms",
                    f"Status: {output_state['subworkflow_status']}",
                ],
            }

        except Exception as e:
            logger.error(f"[{self.node_id}] Subworkflow execution failed: {e}", exc_info=True)
            return {
                "state": {
                    "subworkflow_result": None,
                    "subworkflow_error": str(e),
                    "subworkflow_status": "error",
                },
                "errors": [{
                    "node_id": self.node_id,
                    "error": str(e),
                    "error_type": type(e).__name__,
                }],
                "logs": [f"Subworkflow execution failed: {e}"],
            }
        finally:
            db.close()


class FanInNode(WorkflowNode):
    """
    Collect and aggregate results from parallel workers.

    This node is used as the convergence point for parallel execution.
    It waits for all parallel branches to complete and merges results.

    Config:
        result_key: State key to store aggregated results (default: "parallel_results")
        merge_strategy: How to merge results - "list", "dict", "concat" (default: "list")
        source_key: State key containing individual results (default: "parallel_result")

    Output State:
        <result_key>: Aggregated results from all parallel branches
        parallel_count: Number of results collected
        parallel_errors: Any errors from parallel workers
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "fan_in", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Aggregate results from parallel workers."""

        result_key = self._get_config_value("result_key", default="parallel_results")
        merge_strategy = self._get_config_value("merge_strategy", default="list")
        source_key = self._get_config_value("source_key", default="parallel_result")

        # Collect results from node_outputs (where parallel workers store their results)
        results = []
        errors = []

        # Check node_outputs for parallel worker results
        node_outputs = state.node_outputs or {}
        for node_id, output in node_outputs.items():
            if "parallel_" in node_id or output.get("result", {}).get("state", {}).get(source_key):
                result_data = output.get("result", {}).get("state", {})
                if result_data.get("parallel_error"):
                    errors.append({
                        "node_id": node_id,
                        "error": result_data["parallel_error"],
                        "index": result_data.get("parallel_index"),
                    })
                elif source_key in result_data:
                    results.append({
                        "value": result_data[source_key],
                        "index": result_data.get("parallel_index", 0),
                        "agent_id": result_data.get("parallel_agent_id"),
                        "duration_ms": result_data.get("parallel_duration_ms"),
                    })

        # Also check state directly (for single-level parallelism)
        if source_key in state.state:
            if not results:
                results.append({
                    "value": state.state[source_key],
                    "index": state.state.get("parallel_index", 0),
                })

        # Sort by index
        results.sort(key=lambda x: x.get("index", 0))

        # Merge based on strategy
        if merge_strategy == "list":
            merged = [r["value"] for r in results]
        elif merge_strategy == "dict":
            merged = {str(r.get("index", i)): r["value"] for i, r in enumerate(results)}
        elif merge_strategy == "concat":
            merged = "\n\n".join(str(r["value"]) for r in results if r["value"])
        else:
            merged = results

        logger.info(f"[{self.node_id}] Aggregated {len(results)} parallel results")

        return {
            "state": {
                result_key: merged,
                "parallel_count": len(results),
                "parallel_errors": errors if errors else None,
            },
            "logs": [
                f"Collected {len(results)} results from parallel workers",
                f"Errors: {len(errors)}" if errors else "No errors",
            ],
        }


# Node registry for compiler
PARALLEL_NODE_REGISTRY = {
    "parallel_map": {
        "class": ParallelMapNode,
        "category": "parallel",
        "description": "Process list items in parallel using Send API",
        "config_schema": {
            "items_key": {"type": "string", "required": True, "description": "State key containing items to process"},
            "worker_node": {"type": "string", "required": True, "description": "Node ID to spawn for each item"},
            "max_parallel": {"type": "integer", "default": 10, "description": "Maximum concurrent workers"},
            "result_key": {"type": "string", "default": "parallel_results", "description": "Key to store results"},
        },
        "outputs": ["parallel_results"],
        "uses_send_api": True,
    },
    "parallel_agents": {
        "class": ParallelAgentsNode,
        "category": "parallel",
        "description": "Query multiple agents in parallel",
        "config_schema": {
            "agent_ids": {"type": "array", "required": True, "description": "List of agent IDs to query"},
            "prompt": {"type": "string", "required": True, "description": "Prompt to send to all agents"},
            "merge_strategy": {"type": "string", "enum": ["list", "first", "consensus"], "default": "list"},
            "worker_node": {"type": "string", "default": "__parallel_agent_worker"},
        },
        "outputs": ["agent_responses"],
        "uses_send_api": True,
    },
    "parallel_agent_worker": {
        "class": ParallelAgentWorkerNode,
        "category": "parallel",
        "description": "Internal worker for parallel agent queries",
        "config_schema": {},
        "internal": True,  # Not shown in UI
    },
    "call_subworkflow": {
        "class": SubworkflowNode,
        "category": "workflow",
        "description": "Execute another workflow as a subworkflow",
        "config_schema": {
            "workflow_id": {"type": "integer", "description": "ID of workflow to call"},
            "workflow_slug": {"type": "string", "description": "Slug of workflow to call"},
            "input_mapping": {"type": "object", "default": {}, "description": "Map parent state to subworkflow input"},
            "output_mapping": {"type": "object", "default": {}, "description": "Map subworkflow output to parent state"},
            "timeout_seconds": {"type": "integer", "default": 3600},
        },
        "outputs": ["subworkflow_result", "subworkflow_execution_id", "subworkflow_status"],
    },
    "fan_in": {
        "class": FanInNode,
        "category": "parallel",
        "description": "Collect and merge results from parallel workers",
        "config_schema": {
            "result_key": {"type": "string", "default": "parallel_results"},
            "merge_strategy": {"type": "string", "enum": ["list", "dict", "concat"], "default": "list"},
            "source_key": {"type": "string", "default": "parallel_result"},
        },
        "outputs": ["parallel_results", "parallel_count", "parallel_errors"],
    },
}
