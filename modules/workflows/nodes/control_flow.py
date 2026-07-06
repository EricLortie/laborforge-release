"""
Control Flow Nodes for LangGraph Workflows

These nodes control the flow of execution including conditional branching,
loops, parallel execution, delays, error handling, and retry logic.
"""

import logging
import asyncio
import re
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from modules.workflows.nodes.base import (
    WorkflowNode,
    NodeExecutionError,
    _working_state,
    _get_nested_state_value,
)

logger = logging.getLogger(__name__)


class ConditionalNode(WorkflowNode):
    """
    Conditional branching (if/else logic).
    
    This node evaluates a condition and sets a routing flag that
    can be used by LangGraph conditional edges to route to different nodes.
    
    Config:
        condition_type: "equals" | "not_equals" | "greater_than" | "less_than" | "contains" | "exists"
        left_operand_key: State key for left side of comparison
        right_operand: Value or state key for right side (use {{state.key}} for state reference)
        output_key: Key to store condition result (default: "condition_result")
        true_route: Route name if condition is true
        false_route: Route name if condition is false
    
    Output State:
        <output_key>: Boolean result of condition
        next_route: Route name to take (for conditional edge)
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "conditional", config, label)

    @staticmethod
    def _coerce_bool(value: Any) -> bool:
        """Normalize Jinja/rendered values to a boolean."""
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"", "false", "0", "no", "none", "null"}:
                return False
            if normalized in {"true", "1", "yes"}:
                return True
        return bool(value)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Check for Jinja2-based conditions (workflow pattern)
        conditions_list = self._get_config_value("conditions", required=False)
        
        if conditions_list:
            # Workflow pattern: evaluate Jinja2 conditions sequentially
            return await self._evaluate_jinja_conditions(conditions_list, state)

        # Legacy conditional config pattern used by imported workflows:
        # { condition: "<jinja>", true_target: "...", false_target: "..." }
        condition_expr = self._get_config_value("condition", required=False)
        if condition_expr is not None:
            condition_value = self._interpolate(str(condition_expr), state)
            result = self._coerce_bool(condition_value)
            true_target = self._get_config_value("true_target", default="true")
            false_target = self._get_config_value("false_target", default="false")
            next_route = true_target if result else false_target

            return {
                "state": {
                    "condition_result": result,
                    "next_route": next_route,
                },
                "logs": [
                    f"Condition evaluated: {condition_expr} -> {result} "
                    f"(route: {next_route})"
                ],
            }
        
        # Get configuration for structured condition pattern
        condition_type = self._get_config_value("condition_type", required=False)
        
        # If no condition_type, this is a pass-through conditional node
        # The compiler's conditional edges will handle routing based on edge conditions
        if not condition_type:
            return {
                "state": {},
                "logs": [f"Conditional node {self.node_id} (pass-through mode - routing handled by edges)"]
            }
        
        left_operand_key = self._get_config_value("left_operand_key", required=True)
        right_operand = self._get_config_value("right_operand", required=True)
        output_key = self._get_config_value("output_key", default="condition_result")
        true_route = self._get_config_value("true_route", default="true")
        false_route = self._get_config_value("false_route", default="false")
        
        # Get left operand from the dynamic workflow-state dict (dot-notation
        # aware). Older nodes read a phantom `data` key that never exists.
        left_value = self._get_input_value(state, left_operand_key)

        # Get right operand (could be literal or state reference)
        right_value = self._interpolate(str(right_operand), state)
        
        # Try to convert to appropriate type for comparison
        if isinstance(left_value, (int, float)):
            try:
                right_value = float(right_value)
            except:
                pass
        
        # Evaluate condition
        result = False
        
        if condition_type == "equals":
            result = left_value == right_value
        elif condition_type == "not_equals":
            result = left_value != right_value
        elif condition_type == "greater_than":
            result = left_value > right_value
        elif condition_type == "less_than":
            result = left_value < right_value
        elif condition_type == "contains":
            result = right_value in str(left_value)
        elif condition_type == "exists":
            result = left_value is not None
        else:
            raise NodeExecutionError(
                self.node_id,
                f"Unknown condition type: {condition_type}"
            )
        
        # Determine route
        next_route = true_route if result else false_route
        
        return {
            "state": {
                output_key: result,
                "next_route": next_route
            },
            "logs": [f"Condition evaluated: {condition_type} -> {result} (route: {next_route})"]
        }
    
    async def _evaluate_jinja_conditions(self, conditions_list: List[Dict[str, Any]], state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Evaluate a list of Jinja2 condition expressions sequentially.
        
        Finds the first condition that evaluates to true and returns its target route.
        This implements a case/switch-like pattern for workflow routing.
        
        Args:
            conditions_list: List of dicts with 'condition' (Jinja2 expr) and 'target' (route name)
            state: Current workflow state
            
        Returns:
            State update with next_route set
        """
        from jinja2.sandbox import SandboxedEnvironment
        from jinja2 import StrictUndefined
        
        # Create Jinja2 environment
        env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
        
        # Build template context
        context = self._build_template_context(state)
        
        # DEBUG: Log context keys and sample values
        logger.debug(f"Condition evaluation context keys: {list(context.keys())}")
        if 'input' in context:
            input_obj = context['input']
            if hasattr(input_obj, '__dict__'):
                logger.debug(f"input attributes: {input_obj.__dict__}")
            else:
                logger.debug(f"input type: {type(input_obj)}, value: {input_obj}")
        if 'chunk_count' in context:
            logger.debug(f"chunk_count in context: {context['chunk_count']}")
        if 'content_id' in context:
            logger.debug(f"content_id in context: {context['content_id']}")
        
        # Evaluate conditions in order
        for cond_config in conditions_list:
            condition_expr = cond_config.get("condition", "false")
            target = cond_config.get("target")
            label = cond_config.get("label", "")
            
            if not target:
                continue
            
            try:
                # Strip outer {{}} if present (conditions in YAML might include them)
                expr = condition_expr.strip()
                if expr.startswith('{{') and expr.endswith('}}'):
                    expr = expr[2:-2].strip()
                
                # Render the condition expression
                rendered = env.from_string("{{" + expr + "}}").render(**context)
                
                # INFO-level logging to see actual evaluation
                logger.info(f"Evaluating condition: {condition_expr} -> rendered as: '{rendered}'")
                
                # Evaluate as boolean
                # Jinja2 renders Python True/False as strings 'True'/'False'
                rendered_lower = rendered.lower().strip()
                is_true = rendered_lower in ('true', '1', 'yes') and rendered_lower not in ('false', '0', 'no', 'none', '')
                
                if is_true:
                    logger.info(f"Condition matched: {condition_expr} -> {target} ({label})")
                    return {
                        "state": {
                            "next_route": target,
                            "condition_matched": condition_expr
                        },
                        "logs": [f"Condition matched: {label or target}"]
                    }
                else:
                    logger.info(f"Condition NOT matched: {condition_expr} (rendered: '{rendered}')")
            except Exception as e:
                logger.warning(f"Failed to evaluate condition '{condition_expr}': {e}")
                continue
        
        # No condition matched - should not happen if last condition is 'true'
        logger.warning(f"No condition matched in {self.node_id}")
        return {
            "state": {
                "next_route": "end"  # Fallback
            },
            "logs": [f"No condition matched, routing to end"]
        }


class LoopNode(WorkflowNode):
    """
    Iterate over a list of items.
    
    This node processes each item in a list, storing the current item
    and index in state for subsequent nodes to use.
    
    Config:
        items_key: State key containing list to iterate over
        max_iterations: Maximum iterations (safety limit, default: 100)
        current_item_key: Key to store current item (default: "loop_item")
        current_index_key: Key to store current index (default: "loop_index")
        output_key: Key to store loop results (default: "loop_results")
    
    Output State:
        <current_item_key>: Current item being processed
        <current_index_key>: Current iteration index
        loop_complete: True when all items processed
        loop_count: Total iterations completed
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "loop", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        items_key = self._get_config_value("items_key", required=True)
        max_iterations = self._get_config_value("max_iterations", default=100)
        current_item_key = self._get_config_value("current_item_key", default="loop_item")
        current_index_key = self._get_config_value("current_index_key", default="loop_index")
        
        # Get items to iterate. Workflow nodes read from the dynamic state dict
        # (state.state), and items_key may be dot-notation addressing a nested
        # function-call output (e.g. "parsed_outline.sections").
        working = _working_state(state)
        items = _get_nested_state_value(working, items_key)
        if items is None:
            raise NodeExecutionError(
                self.node_id,
                f"Items key '{items_key}' not found in state"
            )

        if not isinstance(items, list):
            raise NodeExecutionError(
                self.node_id,
                f"Items must be a list, got {type(items).__name__}"
            )

        # Get current index (for resuming loops). The counter lives at the top
        # level of the working state under current_index_key.
        current_index = working.get(current_index_key, 0)

        # Check if loop is complete. Results are returned under "state" so the
        # workflow reducer merges them into state.state where downstream nodes
        # (and conditional edges, e.g. `condition: loop_complete`) can read them.
        if current_index >= len(items) or current_index >= max_iterations:
            return {
                "state": {
                    "loop_complete": True,
                    "loop_count": current_index
                },
                "logs": [f"Loop completed: {current_index} iterations"]
            }

        # Get current item
        current_item = items[current_index]

        return {
            "state": {
                current_item_key: current_item,
                current_index_key: current_index + 1,  # Increment for next iteration
                "loop_complete": False,
                "loop_total": len(items)
            },
            "logs": [f"Loop iteration {current_index + 1}/{len(items)}"]
        }


class ParallelNode(WorkflowNode):
    """
    Execute multiple operations in parallel.
    
    This node triggers parallel execution of multiple branches using
    LangGraph's Send API. The actual parallelization is handled by
    the workflow engine.
    
    Config:
        branches: List of branch configurations
            - node_id: Target node to execute
            - input_data: Data to pass to that node
        wait_for_all: Whether to wait for all branches (default: true)
        output_key: Key to store parallel results (default: "parallel_results")
    
    Output State:
        <output_key>: Dict mapping branch names to results
        parallel_complete: True when all branches done
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "parallel", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        branches = self._get_config_value("branches", required=True)
        if not isinstance(branches, list) or len(branches) < 2:
            raise NodeExecutionError(
                self.node_id,
                "branches must be a list with at least 2 branches"
            )
        
        wait_for_all = self._get_config_value("wait_for_all", default=True)
        output_key = self._get_config_value("output_key", default="parallel_results")

        # Store parallel execution metadata. Results are returned under "state"
        # (not the phantom "data" key) so the workflow reducer merges them into
        # state.state where downstream nodes and conditional edges can read them.
        # The actual parallel execution would be handled by the workflow engine
        # using LangGraph's Send API.
        return {
            "state": {
                "parallel_branches": [b.get("node_id") for b in branches],
                "parallel_wait_all": wait_for_all,
                output_key: {}  # Will be populated by workflow engine
            },
            "logs": [f"Parallel execution initiated: {len(branches)} branches"]
        }


class WaitNode(WorkflowNode):
    """
    Wait/delay execution.
    
    Config:
        duration_seconds: Number of seconds to wait
        duration_key: State key containing duration (alternative to duration_seconds)
        wait_until_key: State key containing timestamp to wait until (alternative)
        output_key: Key to store wait info (default: "wait_info")
    
    Output State:
        <output_key>: Dict with wait_duration, waited_until
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "wait", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        duration_seconds = self._get_config_value("duration_seconds")
        duration_key = self._get_config_value("duration_key")
        wait_until_key = self._get_config_value("wait_until_key")
        output_key = self._get_config_value("output_key", default="wait_info")
        
        # Determine wait duration. State-driven keys are read from the dynamic
        # state dict (state.state), not the phantom "data" key -- the latter
        # never exists in WorkflowState, so the old reads always resolved None
        # and raised below for any wait_until_key / duration_key workflow.
        working = _working_state(state)
        if wait_until_key:
            wait_until = working.get(wait_until_key)
            if wait_until:
                # Calculate duration until target time
                target_time = datetime.fromisoformat(wait_until)
                duration = (target_time - datetime.now(timezone.utc)).total_seconds()
                duration = max(0, duration)  # Don't wait if time has passed
            else:
                raise NodeExecutionError(
                    self.node_id,
                    f"Wait until key '{wait_until_key}' not found in state"
                )
        elif duration_key:
            duration = working.get(duration_key)
            if duration is None:
                raise NodeExecutionError(
                    self.node_id,
                    f"Duration key '{duration_key}' not found in state"
                )
        elif duration_seconds is not None:
            duration = duration_seconds
        else:
            raise NodeExecutionError(
                self.node_id,
                "Must specify duration_seconds, duration_key, or wait_until_key"
            )
        
        # Wait
        start_time = datetime.now(timezone.utc)
        await asyncio.sleep(duration)
        end_time = datetime.now(timezone.utc)
        
        actual_duration = (end_time - start_time).total_seconds()

        # Return under "state" (not the phantom "data" key) so the workflow
        # reducer merges wait_info into state.state for downstream nodes.
        return {
            "state": {
                output_key: {
                    "requested_duration": duration,
                    "actual_duration": actual_duration,
                    "waited_until": end_time.isoformat()
                }
            },
            "logs": [f"Waited {actual_duration:.2f} seconds"]
        }


class SwitchNode(WorkflowNode):
    """
    Multi-target routing based on value matching (switch/case pattern).

    This node evaluates a state value against multiple cases and routes
    to the matching target. Supports exact match, regex, and range-based routing.

    Config:
        value_key: State key containing value to switch on
        cases: List of case configurations
            - match: Value or pattern to match
            - match_type: "exact" | "regex" | "range" | "contains" (default: "exact")
            - target: Route name if matched
            - label: Optional label for logging
        default_target: Route if no case matches (default: "end")
        output_key: Key to store match info (default: "switch_result")

    Output State:
        <output_key>: Dict with matched_case, matched_value
        next_route: Target route based on match
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "switch", config, label)

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        value_key = self._get_config_value("value_key", required=True)
        cases = self._get_config_value("cases", required=True)
        default_target = self._get_config_value("default_target", default="end")
        output_key = self._get_config_value("output_key", default="switch_result")

        if not isinstance(cases, list):
            raise NodeExecutionError(
                self.node_id,
                "cases must be a list of case configurations"
            )

        # Get value to switch on (supports dot notation)
        value = self._get_nested_value(state, value_key)

        # Evaluate cases
        for case in cases:
            match_value = case.get("match")
            match_type = case.get("match_type", "exact")
            target = case.get("target")
            label = case.get("label", str(match_value))

            if not target:
                continue

            matched = self._evaluate_case(value, match_value, match_type, state)

            if matched:
                logger.info(f"Switch matched case '{label}' -> {target}")
                return {
                    "state": {
                        output_key: {
                            "matched_case": label,
                            "matched_value": str(match_value),
                            "actual_value": str(value),
                            "match_type": match_type
                        },
                        "next_route": target
                    },
                    "logs": [f"Switch matched: {label} -> {target}"]
                }

        # No match - use default
        logger.info(f"Switch no match, using default: {default_target}")
        return {
            "state": {
                output_key: {
                    "matched_case": None,
                    "actual_value": str(value),
                    "default_used": True
                },
                "next_route": default_target
            },
            "logs": [f"Switch no match, routing to default: {default_target}"]
        }

    def _get_nested_value(self, state: Dict[str, Any], key: str) -> Any:
        """Get a value from state using dot notation (e.g., 'data.user.name')."""
        parts = key.split(".")
        current = state

        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif hasattr(current, part):
                current = getattr(current, part)
            else:
                return None

            if current is None:
                return None

        return current

    def _evaluate_case(
        self,
        value: Any,
        match_value: Any,
        match_type: str,
        state: Dict[str, Any]
    ) -> bool:
        """Evaluate if value matches the case."""
        # Interpolate match_value if it's a string template
        if isinstance(match_value, str) and "{{" in match_value:
            match_value = self._interpolate(match_value, state)

        if match_type == "exact":
            return str(value) == str(match_value)

        elif match_type == "regex":
            if value is None:
                return False
            try:
                return bool(re.match(match_value, str(value)))
            except re.error:
                logger.warning(f"Invalid regex pattern: {match_value}")
                return False

        elif match_type == "range":
            # Range format: "min:max" or "min:" or ":max"
            if value is None:
                return False
            try:
                range_parts = str(match_value).split(":")
                min_val = float(range_parts[0]) if range_parts[0] else float("-inf")
                max_val = float(range_parts[1]) if len(range_parts) > 1 and range_parts[1] else float("inf")
                num_value = float(value)
                return min_val <= num_value <= max_val
            except (ValueError, IndexError):
                return False

        elif match_type == "contains":
            if value is None:
                return False
            return str(match_value).lower() in str(value).lower()

        elif match_type == "in_list":
            # Check if value is in a list of values
            if isinstance(match_value, list):
                return value in match_value or str(value) in [str(v) for v in match_value]
            return False

        else:
            logger.warning(f"Unknown match_type: {match_type}")
            return False


class TryCatchNode(WorkflowNode):
    """
    Error handling wrapper that catches failures and routes to fallback.

    This node wraps another node's execution and catches any errors,
    allowing graceful degradation with fallback routes.

    Config:
        target_node_id: ID of the node to execute with error handling
        catch_route: Route to take if error occurs (default: "error_handler")
        finally_route: Route to always take after try/catch (optional)
        error_types: List of error types to catch (empty = catch all)
        store_error_key: Key to store error details (default: "caught_error")
        max_retries: Number of retries before routing to catch (default: 0)
        retry_delay_seconds: Delay between retries (default: 1)

    Output State:
        <store_error_key>: Dict with error details if error caught
        try_catch_success: True if no error, False if caught
        next_route: catch_route if error, else normal flow

    Note: This node works with the executor to wrap node execution.
    Configure via workflow definition, not direct instantiation.
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "try_catch", config, label)
        self._wrapped_node = None

    def set_wrapped_node(self, node: WorkflowNode):
        """Set the node to wrap with error handling."""
        self._wrapped_node = node

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        catch_route = self._get_config_value("catch_route", default="error_handler")
        finally_route = self._get_config_value("finally_route", required=False)
        store_error_key = self._get_config_value("store_error_key", default="caught_error")
        max_retries = self._get_config_value("max_retries", default=0)
        retry_delay = self._get_config_value("retry_delay_seconds", default=1)
        error_types = self._get_config_value("error_types", default=[])

        # If no wrapped node, this is just a marker for the executor
        if not self._wrapped_node:
            logger.debug(f"TryCatch {self.node_id} - no wrapped node, passing through")
            return {
                "state": {
                    "try_catch_active": True,
                    "try_catch_config": {
                        "catch_route": catch_route,
                        "finally_route": finally_route,
                        "store_error_key": store_error_key,
                        "max_retries": max_retries,
                        "retry_delay_seconds": retry_delay
                    }
                },
                "logs": [f"TryCatch wrapper configured for {self.node_id}"]
            }

        # Execute wrapped node with retry logic
        last_error = None
        attempts = 0

        while attempts <= max_retries:
            try:
                result = await self._wrapped_node.execute(state)

                # Success - route normally or to finally
                if finally_route:
                    result["state"] = result.get("state", {})
                    result["state"]["next_route"] = finally_route
                    result["state"]["try_catch_success"] = True
                else:
                    result.setdefault("state", {})["try_catch_success"] = True

                return result

            except Exception as e:
                last_error = e
                attempts += 1

                # Check if this error type should be caught
                if error_types:
                    error_type_name = type(e).__name__
                    if error_type_name not in error_types:
                        raise  # Re-raise if not in catch list

                if attempts <= max_retries:
                    logger.warning(
                        f"TryCatch {self.node_id} attempt {attempts}/{max_retries + 1} failed: {e}"
                    )
                    await asyncio.sleep(retry_delay)

        # All retries exhausted - route to catch
        error_info = {
            "error_type": type(last_error).__name__,
            "error_message": str(last_error),
            "node_id": self._wrapped_node.node_id if self._wrapped_node else self.node_id,
            "attempts": attempts,
            "caught_at": datetime.now(timezone.utc).isoformat()
        }

        logger.error(f"TryCatch {self.node_id} caught error after {attempts} attempts: {last_error}")

        return {
            "state": {
                store_error_key: error_info,
                "try_catch_success": False,
                "next_route": catch_route
            },
            "errors": [error_info],
            "logs": [f"Error caught: {type(last_error).__name__} -> routing to {catch_route}"]
        }


class RetryNode(WorkflowNode):
    """
    Retry logic with configurable backoff strategies.

    This node retries a state check or operation until success or max attempts.
    Useful for polling, waiting for external conditions, or resilient operations.

    Config:
        check_key: State key that indicates success (truthy = success)
        max_attempts: Maximum retry attempts (default: 3)
        backoff_strategy: "fixed" | "linear" | "exponential" (default: "exponential")
        initial_delay_seconds: Initial delay between retries (default: 1)
        max_delay_seconds: Maximum delay cap (default: 60)
        jitter: Add random jitter to delays (default: true)
        success_route: Route when check passes (default: "continue")
        failure_route: Route when max attempts exceeded (default: "retry_failed")
        output_key: Key to store retry info (default: "retry_info")

    Output State:
        <output_key>: Dict with attempts, total_wait, success status
        next_route: success_route or failure_route
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "retry", config, label)

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import random

        # Get configuration
        check_key = self._get_config_value("check_key", required=True)
        max_attempts = self._get_config_value("max_attempts", default=3)
        backoff = self._get_config_value("backoff_strategy", default="exponential")
        initial_delay = self._get_config_value("initial_delay_seconds", default=1)
        max_delay = self._get_config_value("max_delay_seconds", default=60)
        use_jitter = self._get_config_value("jitter", default=True)
        success_route = self._get_config_value("success_route", default="continue")
        failure_route = self._get_config_value("failure_route", default="retry_failed")
        output_key = self._get_config_value("output_key", default="retry_info")

        # Get current retry state from the dynamic workflow-state dict.
        retry_state = self._get_input_value(state, f"_retry_{self.node_id}", {})
        attempt = retry_state.get("attempt", 0)
        total_wait = retry_state.get("total_wait", 0)

        # Check the success condition
        check_value = self._get_input_value(state, check_key)

        # Evaluate as boolean
        is_success = bool(check_value)

        if is_success:
            # Success - clear retry state and route to success
            return {
                "state": {
                    output_key: {
                        "success": True,
                        "attempts": attempt + 1,
                        "total_wait_seconds": total_wait
                    },
                    f"_retry_{self.node_id}": None,  # Clear retry state
                    "next_route": success_route
                },
                "logs": [f"Retry check passed after {attempt + 1} attempts"]
            }

        # Check if we've exhausted attempts
        if attempt >= max_attempts:
            return {
                "state": {
                    output_key: {
                        "success": False,
                        "attempts": attempt,
                        "total_wait_seconds": total_wait,
                        "reason": "max_attempts_exceeded"
                    },
                    f"_retry_{self.node_id}": None,  # Clear retry state
                    "next_route": failure_route
                },
                "logs": [f"Retry exhausted after {attempt} attempts"]
            }

        # Calculate delay
        if backoff == "fixed":
            delay = initial_delay
        elif backoff == "linear":
            delay = initial_delay * (attempt + 1)
        elif backoff == "exponential":
            delay = initial_delay * (2 ** attempt)
        else:
            delay = initial_delay

        # Apply max cap
        delay = min(delay, max_delay)

        # Add jitter (±25%)
        if use_jitter:
            jitter = delay * 0.25 * (random.random() * 2 - 1)
            delay = max(0.1, delay + jitter)

        # Wait
        await asyncio.sleep(delay)

        # Update retry state for next check
        return {
            "state": {
                f"_retry_{self.node_id}": {
                    "attempt": attempt + 1,
                    "total_wait": total_wait + delay,
                    "last_delay": delay
                },
                output_key: {
                    "success": False,
                    "attempts": attempt + 1,
                    "total_wait_seconds": total_wait + delay,
                    "next_delay": delay,
                    "waiting": True
                },
                # Route back to self for another attempt
                "next_route": self.node_id
            },
            "logs": [f"Retry attempt {attempt + 1}/{max_attempts}, waiting {delay:.2f}s"]
        }


class ErrorHandlerNode(WorkflowNode):
    """
    Centralized error handler that processes caught errors.

    This node receives errors from TryCatchNode and determines how to handle them.
    Supports logging, notification, recovery actions, and routing decisions.

    Config:
        error_key: State key containing error info (default: "caught_error")
        log_level: Log level for errors: "debug" | "info" | "warning" | "error" (default: "error")
        notify: Whether to create notification (default: false)
        recovery_actions: List of recovery action configs
            - error_type: Error type to match (or "*" for all)
            - action: "ignore" | "log" | "retry" | "escalate" | "route"
            - route_to: Target route for "route" action
        default_action: Default action if no match (default: "log")
        default_route: Default route after handling (default: "end")
        output_key: Key to store handler result (default: "error_handled")

    Output State:
        <output_key>: Dict with action taken, recovery status
        next_route: Route based on recovery action
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "error_handler", config, label)

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        error_key = self._get_config_value("error_key", default="caught_error")
        log_level = self._get_config_value("log_level", default="error")
        notify = self._get_config_value("notify", default=False)
        recovery_actions = self._get_config_value("recovery_actions", default=[])
        default_action = self._get_config_value("default_action", default="log")
        default_route = self._get_config_value("default_route", default="end")
        output_key = self._get_config_value("output_key", default="error_handled")

        # Get error info from the dynamic workflow-state dict
        error_info = self._get_input_value(state, error_key, {})
        error_type = error_info.get("error_type", "Unknown")
        error_message = error_info.get("error_message", "No message")

        # Log the error
        log_func = getattr(logger, log_level, logger.error)
        log_func(f"Error handler processing: {error_type} - {error_message}")

        # Find matching recovery action
        action = default_action
        route_to = default_route

        for recovery in recovery_actions:
            match_type = recovery.get("error_type", "*")
            if match_type == "*" or match_type == error_type:
                action = recovery.get("action", default_action)
                route_to = recovery.get("route_to", default_route)
                break

        # Execute the action
        result_info = {
            "error_type": error_type,
            "error_message": error_message,
            "action_taken": action,
            "handled_at": datetime.now(timezone.utc).isoformat()
        }

        if action == "ignore":
            result_info["outcome"] = "ignored"
        elif action == "log":
            result_info["outcome"] = "logged"
        elif action == "retry":
            # Signal that a retry should be attempted
            result_info["outcome"] = "retry_requested"
            result_info["retry"] = True
        elif action == "escalate":
            # Could trigger notifications, create tasks, etc.
            result_info["outcome"] = "escalated"
            if notify:
                result_info["notification_sent"] = True
        elif action == "route":
            result_info["outcome"] = f"routed_to_{route_to}"

        return {
            "state": {
                output_key: result_info,
                "next_route": route_to
            },
            "logs": [f"Error handled: {action} -> {route_to}"]
        }
