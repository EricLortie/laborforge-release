"""
Function Call Node - Execute arbitrary Python functions from workflows.

Enables workflows to call helper functions, business logic, and custom operations
without requiring a dedicated node type for each operation.
"""

import logging
import importlib
import asyncio
from typing import Dict, Any, List
from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


class FunctionCallNode(WorkflowNode):
    """
    Execute Python functions from workflows.
    
    This node enables workflows to call arbitrary Python functions, allowing
    complex business logic and custom operations to be integrated into workflow
    definitions without creating dedicated node types.
    
    Config:
        function: Fully qualified function path (e.g., "modules.content.content_loader.fetch_document_for_analysis")
        arguments: Dict of function arguments (supports {{state.key}} interpolation)
        output_key: Key to store function result (default: "function_result")
        allowed_modules: List of module prefixes allowed (default: ["modules."])
    
    Security:
        - Only allows functions from whitelisted modules (default: modules/*)
        - Can be restricted further via allowed_modules config
        - No eval() or exec() - uses importlib only
    
    Output State:
        <output_key>: Return value from the function
        function_name: Name of the executed function
        execution_time_ms: Function execution time
    
    Example:
        ```yaml
        - id: fetch_doc
          type: function_call
          config:
            function: "modules.content.content_loader.fetch_document_for_analysis"
            arguments:
              content_id: "{{state.content_id}}"
              ecosystem_id: "{{state.ecosystem_id}}"
              include_uploader: true
            output_key: "document_data"
        ```
    """
    
    # Required config keys for compiler validation
    required_config_keys = ["function"]
    
    @classmethod
    def validate_config(cls, config: Dict[str, Any]) -> List[str]:
        """
        Validate node configuration.
        
        Args:
            config: Node configuration dictionary
            
        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []
        
        # Validate function path format
        function = config.get("function")
        if function:
            if not isinstance(function, str):
                errors.append("'function' must be a string")
            elif "." not in function:
                errors.append("'function' must be a fully qualified path (e.g., 'modules.mymodule.myfunction')")
        
        # Validate arguments if provided
        arguments = config.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            errors.append("'arguments' must be a dictionary")
        
        # Validate output_key if provided
        output_key = config.get("output_key")
        if output_key is not None and not isinstance(output_key, str):
            errors.append("'output_key' must be a string")
        
        return errors
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "function_call", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import time
        
        # Get configuration
        function_path = self._get_config_value("function", required=True)
        arguments = self._get_config_value("arguments", default={})
        output_key = self._get_config_value("output_key", default="function_result")

        # Interpolate arguments from state
        interpolated_args = self._interpolate_dict(arguments, state)

        # Plugin backend: "plugin:<slug>.<entry_point>" computes via a tenant
        # plugin sandbox (PluginRuntime) instead of importing a host function —
        # the same runtime that backs plugin-backed skills. See
        # docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
        if isinstance(function_path, str) and function_path.startswith("plugin:"):
            result, execution_time_ms = await self._execute_plugin(
                function_path, interpolated_args, state
            )
            return {
                "state": {
                    output_key: result,
                    "function_name": function_path,
                    "execution_time_ms": execution_time_ms,
                },
                "logs": [f"Plugin {function_path} executed in {execution_time_ms}ms"],
            }

        allowed_modules = self._get_config_value("allowed_modules", default=["modules."])

        # Security check: validate function path
        if not any(function_path.startswith(prefix) for prefix in allowed_modules):
            raise NodeExecutionError(
                self.node_id,
                f"Function '{function_path}' not in allowed modules: {allowed_modules}"
            )
        
        try:
            # Import module and get function
            module_path, func_name = function_path.rsplit(".", 1)
            
            logger.debug(f"Importing module: {module_path}")
            module = importlib.import_module(module_path)
            
            logger.debug(f"Getting function: {func_name}")
            func = getattr(module, func_name)
            
            # Execute function (handle async/sync)
            start_time = time.time()
            
            if asyncio.iscoroutinefunction(func):
                logger.debug(f"Calling async function {func_name} with args: {list(interpolated_args.keys())}")
                result = await func(**interpolated_args)
            else:
                logger.debug(f"Calling sync function {func_name} with args: {list(interpolated_args.keys())}")
                result = func(**interpolated_args)
            
            execution_time_ms = int((time.time() - start_time) * 1000)
            
            logger.info(f"Function {func_name} executed successfully in {execution_time_ms}ms")
            
            return {
                "state": {
                    output_key: result,
                    "function_name": func_name,
                    "execution_time_ms": execution_time_ms
                },
                "logs": [f"Function {func_name} executed in {execution_time_ms}ms"]
            }
        
        except ImportError as e:
            raise NodeExecutionError(
                self.node_id,
                f"Failed to import module '{module_path}': {str(e)}",
                original_error=e
            )
        
        except AttributeError as e:
            raise NodeExecutionError(
                self.node_id,
                f"Function '{func_name}' not found in module '{module_path}': {str(e)}",
                original_error=e
            )
        
        except TypeError as e:
            raise NodeExecutionError(
                self.node_id,
                f"Invalid arguments for function '{func_name}': {str(e)}. "
                f"Expected signature may not match provided args: {list(interpolated_args.keys())}",
                original_error=e
            )
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Function '{func_name}' execution failed: {str(e)}",
                original_error=e
            )

    async def _execute_plugin(self, function_path: str, args: Dict[str, Any], state: Dict[str, Any]):
        """Compute via a tenant plugin: 'plugin:<slug>.<entry_point>'.

        The interpolated ``arguments`` become the plugin's typed input; the plugin
        runs sandboxed and its output is returned to workflow state. Returns
        (output, execution_time_ms).
        """
        import time

        from modules.database import SessionLocal
        from modules.services.plugin_runtime import PluginRuntime

        spec = function_path[len("plugin:"):]
        if "." not in spec:
            raise NodeExecutionError(
                self.node_id,
                f"invalid plugin function '{function_path}' "
                "(expected 'plugin:<slug>.<entry_point>')",
            )
        plugin_slug, entry_point = spec.split(".", 1)
        ecosystem_id = state.get("ecosystem_id") if isinstance(state, dict) else None

        start = time.time()
        db = SessionLocal()
        try:
            result = PluginRuntime(db).invoke(
                plugin_slug, entry_point, args, ecosystem_id=ecosystem_id
            )
        finally:
            db.close()
        execution_time_ms = int((time.time() - start) * 1000)

        if not result.ok:
            raise NodeExecutionError(
                self.node_id,
                f"plugin '{function_path}' failed: {result.error}",
            )
        return result.output, execution_time_ms

