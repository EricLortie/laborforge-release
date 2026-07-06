"""
Workflow Validator

Validates workflow definitions before saving to prevent runtime errors.
Checks tool availability, schema correctness, and node references.

Uses Pydantic schemas from modules.schemas.workflow_schemas for type-safe
validation of ReactFlow JSON structure.
"""

import logging
import importlib
from typing import Dict, Any, List, Set, Optional
from sqlalchemy.orm import Session

from modules.models import LangGraphWorkflow, Agent
from modules.tools.schemas import get_tool_schema
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.schemas.workflow_schemas import (
    ReactFlowDefinition,
    WorkflowSchemaValidator,
    validate_workflow_definition,
)

logger = logging.getLogger(__name__)


class WorkflowValidationError(Exception):
    """Raised when workflow validation fails."""
    def __init__(self, message: str, errors: List[str]):
        self.message = message
        self.errors = errors
        super().__init__(message)


class WorkflowValidator:
    """
    Validates workflow definitions to prevent runtime failures.

    Validates:
    - Tool availability for ecosystem
    - Schema correctness (using Pydantic schemas)
    - Node references
    - Circular dependencies
    - Agent availability
    """

    def __init__(self, db: Session):
        self.db = db
        self._parsed_definition: Optional[ReactFlowDefinition] = None
    
    def validate_workflow(
        self,
        workflow: LangGraphWorkflow,
        ecosystem_id: int,
        raise_on_error: bool = True
    ) -> Dict[str, Any]:
        """
        Validate complete workflow definition.
        
        Args:
            workflow: Workflow to validate
            ecosystem_id: Ecosystem ID for tool/agent availability checks
            raise_on_error: If True, raise exception on validation failure
        
        Returns:
            Validation result with errors and warnings
        
        Raises:
            WorkflowValidationError: If validation fails and raise_on_error=True
        """
        errors = []
        warnings = []
        
        # 1. Validate ReactFlow definition structure
        reactflow_errors = self._validate_reactflow_structure(
            workflow.reactflow_definition
        )
        errors.extend(reactflow_errors)
        
        # 2. Validate LangGraph definition structure
        langgraph_errors = self._validate_langgraph_structure(
            workflow.langgraph_definition
        )
        errors.extend(langgraph_errors)
        
        # 3. Extract and validate tool references
        tool_errors, tool_warnings = self._validate_tool_availability(
            workflow.reactflow_definition,
            ecosystem_id
        )
        errors.extend(tool_errors)
        warnings.extend(tool_warnings)
        
        # 4. Extract and validate agent references
        agent_errors = self._validate_agent_availability(
            workflow.reactflow_definition,
            ecosystem_id
        )
        errors.extend(agent_errors)
        
        # 5. Validate node references in edges
        reference_errors = self._validate_node_references(
            workflow.reactflow_definition
        )
        errors.extend(reference_errors)

        # 5b. Validate Python function references used by function_call nodes
        function_ref_errors = self.validate_function_references(
            workflow.reactflow_definition
        )
        errors.extend(function_ref_errors)
        
        # 6. Check for circular dependencies
        circular_errors = self._detect_circular_dependencies(
            workflow.reactflow_definition
        )
        errors.extend(circular_errors)
        
        # 7. Validate subworkflow schema if applicable
        if workflow.can_be_called_as_subworkflow:
            schema_errors = self._validate_subworkflow_schemas(
                workflow.input_schema,
                workflow.output_schema
            )
            errors.extend(schema_errors)
        
        result = {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "workflow_id": workflow.id,
            "workflow_name": workflow.name
        }
        
        if errors and raise_on_error:
            raise WorkflowValidationError(
                f"Workflow validation failed with {len(errors)} error(s)",
                errors
            )
        
        logger.info(
            f"Workflow validation completed - "
            f"valid: {result['valid']}, "
            f"errors: {len(errors)}, "
            f"warnings: {len(warnings)}"
        )
        
        return result

    def validate_function_references(self, reactflow_def: Dict[str, Any]) -> List[str]:
        """
        Validate function_call node references are importable and present.

        Returns:
            List of validation errors for missing/invalid function paths.
        """
        errors: List[str] = []
        if "nodes" not in reactflow_def:
            return errors

        for node in reactflow_def.get("nodes", []):
            node_id = node.get("id", "unknown")
            node_type = node.get("type", "")
            data = node.get("data", {}) or {}
            config = data.get("config", {}) if isinstance(data, dict) else {}

            if node_type != "function_call":
                continue

            function_path = config.get("function")
            if not function_path:
                continue

            if not isinstance(function_path, str) or "." not in function_path:
                errors.append(
                    f"Node '{node_id}' has invalid function path: {function_path!r}"
                )
                continue

            module_path, func_name = function_path.rsplit(".", 1)
            try:
                module = importlib.import_module(module_path)
            except Exception as exc:
                errors.append(
                    f"Node '{node_id}' function import failed for '{function_path}': "
                    f"{type(exc).__name__}: {exc}"
                )
                continue

            if not hasattr(module, func_name):
                errors.append(
                    f"Node '{node_id}' references missing function '{function_path}'"
                )

        return errors
    
    def _validate_reactflow_structure(
        self,
        reactflow_def: Dict[str, Any]
    ) -> List[str]:
        """Validate ReactFlow definition structure using Pydantic schemas.

        This method uses the WorkflowSchemaValidator for type-safe validation
        of the ReactFlow JSON structure, including:
        - Node structure (id, type, position, data)
        - Edge structure (source, target, handles)
        - Graph integrity (no dangling references, no self-loops)
        - Node configuration requirements per type
        """
        errors = []

        if not reactflow_def:
            errors.append("ReactFlow definition is empty")
            return errors

        # Use Pydantic schema validation
        is_valid, schema_errors, parsed = WorkflowSchemaValidator.validate_definition(
            reactflow_def, strict=False  # Allow custom node types
        )

        if not is_valid:
            errors.extend(schema_errors)
            return errors

        # Additional node configuration validation
        if parsed:
            for node in parsed.nodes:
                node_data = node.data.model_dump(exclude_none=True)
                config_errors = WorkflowSchemaValidator.validate_node_config(
                    node.type, node_data
                )
                for err in config_errors:
                    errors.append(f"Node '{node.id}': {err}")

        # Store parsed definition for potential reuse
        self._parsed_definition = parsed

        return errors
    
    def _validate_langgraph_structure(
        self,
        langgraph_def: Dict[str, Any]
    ) -> List[str]:
        """Validate LangGraph definition structure."""
        errors = []
        
        if not langgraph_def:
            errors.append("LangGraph definition is empty")
            return errors
        
        # LangGraph definitions should have nodes and edges
        if "nodes" not in langgraph_def and "graph_type" not in langgraph_def:
            errors.append("LangGraph definition missing structure (no 'nodes' or 'graph_type')")
        
        return errors
    
    def _validate_tool_availability(
        self,
        reactflow_def: Dict[str, Any],
        ecosystem_id: int
    ) -> tuple[List[str], List[str]]:
        """
        Validate that all tools referenced in workflow are available for ecosystem.

        NOTE: MCP migration complete - all MCP tools are now universally available.
        
        Returns:
            Tuple of (errors, warnings)
        """
        errors = []
        warnings = []
        
        # In MCP-only world, all tools are available via MCP servers
        # No need to validate tool availability per ecosystem
        logger.debug("Tool availability validation skipped (MCP migration)")
        
        return errors, warnings
    
    def _validate_agent_availability(
        self,
        reactflow_def: Dict[str, Any],
        ecosystem_id: int
    ) -> List[str]:
        """Validate that all agents referenced in workflow exist."""
        errors = []
        
        if "nodes" not in reactflow_def:
            return errors
        
        # Extract agent references from nodes
        referenced_agents = set()
        for node in reactflow_def["nodes"]:
            node_type = node.get("type", "")
            node_data = node.get("data", {})
            
            # Check if node is an agent node
            if node_type == "agent" and "agent_id" in node_data:
                agent_id = node_data["agent_id"]
                if agent_id:
                    referenced_agents.add(agent_id)
        
        if not referenced_agents:
            return errors
        
        # Check that agents exist and are accessible
        for agent_id in referenced_agents:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            
            if not agent:
                errors.append(f"Agent with ID {agent_id} not found")
            elif agent.ecosystem_id != ecosystem_id and agent.ecosystem_id != ADMIN_ECOSYSTEM_ID:
                # Allow system agents (admin ecosystem) to be used by any ecosystem
                errors.append(
                    f"Agent '{agent.name}' (ID: {agent_id}) is not available in this ecosystem"
                )
        
        return errors
    
    def _validate_node_references(
        self,
        reactflow_def: Dict[str, Any]
    ) -> List[str]:
        """Validate that all edge references point to existing nodes."""
        errors = []
        
        if "nodes" not in reactflow_def or "edges" not in reactflow_def:
            return errors
        
        # Build set of valid node IDs
        node_ids = {node.get("id") for node in reactflow_def["nodes"] if "id" in node}
        
        # Check edge references
        for edge in reactflow_def["edges"]:
            source = edge.get("source")
            target = edge.get("target")
            
            if source and source not in node_ids:
                errors.append(f"Edge references non-existent source node: {source}")
            
            if target and target not in node_ids:
                errors.append(f"Edge references non-existent target node: {target}")
        
        return errors
    
    # Node types that are expected to participate in cycles (multi-agent orchestration patterns)
    CYCLIC_PATTERN_NODE_TYPES = {
        "multi_agent_orchestrator",
        "multi_agent_participant",
        "multi_agent_judge",
        "orchestrator",
        "participant",
    }

    def _detect_circular_dependencies(
        self,
        reactflow_def: Dict[str, Any],
        allow_multi_agent_cycles: bool = True
    ) -> List[str]:
        """
        Detect circular dependencies in workflow graph.

        Args:
            reactflow_def: The ReactFlow definition to validate
            allow_multi_agent_cycles: If True, cycles involving multi-agent nodes are allowed

        Returns:
            List of error messages (empty if valid or cycles are allowed)
        """
        errors = []

        if "nodes" not in reactflow_def or "edges" not in reactflow_def:
            return errors

        # Build adjacency list and node type map
        graph = {}
        node_types = {}
        for node in reactflow_def["nodes"]:
            node_id = node.get("id")
            node_type = node.get("type", "")
            if node_id:
                graph[node_id] = []
                node_types[node_id] = node_type

        for edge in reactflow_def["edges"]:
            source = edge.get("source")
            target = edge.get("target")
            if source and target and source in graph:
                graph[source].append(target)

        # Detect cycles using DFS
        visited = set()
        rec_stack = set()

        def has_cycle(node: str, path: List[str]) -> Optional[List[str]]:
            """DFS to detect cycles. Returns cycle path if found."""
            visited.add(node)
            rec_stack.add(node)
            path.append(node)

            for neighbor in graph.get(node, []):
                if neighbor not in visited:
                    cycle = has_cycle(neighbor, path.copy())
                    if cycle:
                        return cycle
                elif neighbor in rec_stack:
                    # Found cycle
                    cycle_start = path.index(neighbor)
                    return path[cycle_start:] + [neighbor]

            rec_stack.remove(node)
            return None

        for node in graph:
            if node not in visited:
                cycle = has_cycle(node, [])
                if cycle:
                    # Check if this cycle involves multi-agent nodes
                    cycle_node_types = {node_types.get(n, "") for n in cycle}
                    is_multi_agent_cycle = bool(cycle_node_types & self.CYCLIC_PATTERN_NODE_TYPES)

                    if is_multi_agent_cycle and allow_multi_agent_cycles:
                        # Multi-agent orchestration cycles are expected and valid
                        logger.debug(
                            f"Multi-agent orchestration cycle detected (allowed): "
                            f"{' -> '.join(cycle)}"
                        )
                    else:
                        cycle_str = " -> ".join(cycle)
                        errors.append(f"Circular dependency detected: {cycle_str}")
                    break  # Report first cycle found

        return errors
    
    def _validate_subworkflow_schemas(
        self,
        input_schema: Optional[Dict[str, Any]],
        output_schema: Optional[Dict[str, Any]]
    ) -> List[str]:
        """Validate subworkflow input/output schemas."""
        errors = []
        
        if not input_schema:
            errors.append("Subworkflow must define input_schema")
        elif not isinstance(input_schema, dict):
            errors.append("input_schema must be a dictionary")
        else:
            # Validate schema structure
            if "type" not in input_schema:
                errors.append("input_schema missing 'type' field")
            if "properties" not in input_schema:
                errors.append("input_schema missing 'properties' field")
        
        if not output_schema:
            errors.append("Subworkflow must define output_schema")
        elif not isinstance(output_schema, dict):
            errors.append("output_schema must be a dictionary")
        else:
            # Validate schema structure
            if "type" not in output_schema:
                errors.append("output_schema missing 'type' field")
            if "properties" not in output_schema:
                errors.append("output_schema missing 'properties' field")
        
        return errors
    
    def validate_pre_execution(
        self,
        workflow: LangGraphWorkflow,
        ecosystem_id: int,
        input_state: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Comprehensive pre-execution validation.
        
        Validates everything needed for successful execution including:
        - Workflow structure
        - Node configurations
        - State dependencies
        - Provider availability
        - Resource quotas
        
        Args:
            workflow: Workflow to validate
            ecosystem_id: Ecosystem ID
            input_state: Input state for execution
            
        Returns:
            Validation result with errors and warnings
        """
        errors = []
        warnings = []
        
        # 1. Standard workflow validation
        standard_result = self.validate_workflow(workflow, ecosystem_id, raise_on_error=False)
        errors.extend(standard_result["errors"])
        warnings.extend(standard_result["warnings"])
        
        # 2. Validate node configurations
        config_errors = self._validate_node_configurations(workflow.reactflow_definition)
        errors.extend(config_errors)
        
        # 3. Validate state dependencies
        state_errors = self._validate_state_dependencies(
            workflow.reactflow_definition,
            input_state
        )
        errors.extend(state_errors)
        
        # 4. Validate provider availability
        provider_errors, provider_warnings = self._validate_provider_availability(
            workflow.reactflow_definition,
            ecosystem_id
        )
        errors.extend(provider_errors)
        warnings.extend(provider_warnings)
        
        # 5. Validate resource quotas
        quota_warnings = self._validate_resource_quotas(ecosystem_id)
        warnings.extend(quota_warnings)
        
        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "can_execute": len(errors) == 0,
            "workflow_id": workflow.id,
            "workflow_name": workflow.name
        }
    
    def _validate_node_configurations(
        self,
        reactflow_def: Dict[str, Any]
    ) -> List[str]:
        """
        Validate that each node has required configuration fields.
        
        Returns:
            List of validation errors
        """
        errors = []
        
        if "nodes" not in reactflow_def:
            return errors
        
        # Define required fields per node type
        required_fields = {
            "agent_call": ["agent_id"],
            "http_request": ["url", "method"],
            "conditional": ["condition_type", "left_operand_key", "right_operand"],
            "loop": ["items_key"],
            "document_process": ["file_path"],
            "vector_search": ["collection_name", "query"],
            "vector_upsert": ["collection_name", "documents"],
            "file_read": ["file_path"],
            "file_write": ["file_path", "content"],
            "template_render": ["template"],
            "json_transform": ["transformation"],
            "email_send": ["to", "subject", "body"],
            "tool_call": ["tool_name"]
        }
        
        for node in reactflow_def["nodes"]:
            node_id = node.get("id", "unknown")
            node_type = node.get("type", "")
            node_data = node.get("data", {})
            
            # Skip nodes without required fields defined
            if node_type not in required_fields:
                continue
            
            # Check for required fields
            for field in required_fields[node_type]:
                if field not in node_data or not node_data[field]:
                    errors.append(
                        f"Node '{node_id}' (type: {node_type}) missing required field: {field}"
                    )
        
        return errors
    
    def _validate_state_dependencies(
        self,
        reactflow_def: Dict[str, Any],
        input_state: Dict[str, Any]
    ) -> List[str]:
        """
        Validate that state keys referenced in nodes will exist.
        
        Returns:
            List of validation errors
        """
        errors = []
        
        if "nodes" not in reactflow_def:
            return errors
        
        # Extract all state keys that will be available
        available_keys = set(input_state.keys())
        
        # Common state keys that are always available
        available_keys.update([
            "workflow_id", "execution_id", "ecosystem_id",
            "current_node", "errors", "logs"
        ])
        
        # Check each node for state references
        for node in reactflow_def["nodes"]:
            node_id = node.get("id", "unknown")
            node_data = node.get("data", {})
            
            # Check for {{state.key}} patterns in node configuration
            for key, value in node_data.items():
                if isinstance(value, str) and "{{state." in value:
                    # Extract state keys
                    import re
                    pattern = r'\{\{state\.([a-zA-Z0-9_]+)\}\}'
                    matches = re.findall(pattern, value)
                    
                    for state_key in matches:
                        if state_key not in available_keys:
                            errors.append(
                                f"Node '{node_id}' references undefined state key: {state_key}"
                            )
        
        return errors
    
    def _validate_provider_availability(
        self,
        reactflow_def: Dict[str, Any],
        ecosystem_id: int
    ) -> tuple[List[str], List[str]]:
        """
        Validate that required providers are configured and available.
        
        Returns:
            Tuple of (errors, warnings)
        """
        errors = []
        warnings = []
        
        if "nodes" not in reactflow_def:
            return errors, warnings
        
        from modules.models import ProviderModel, Ecosystem
        
        # Get ecosystem
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            errors.append(f"Ecosystem {ecosystem_id} not found")
            return errors, warnings
        
        # Check for nodes that require specific providers
        provider_requirements = {
            "agent_call": "llm",
            "image_generation": "image",
            "text_to_speech": "voice",
            "speech_to_text": "voice",
            "video_generation": "video",
            "embedding_generation": "embedding"
        }
        
        required_providers = set()
        for node in reactflow_def["nodes"]:
            node_type = node.get("type", "")
            if node_type in provider_requirements:
                required_providers.add(provider_requirements[node_type])
        
        if not required_providers:
            return errors, warnings
        
        # Check provider availability
        for provider_type in required_providers:
            providers = self.db.query(ProviderModel).filter(
                ProviderModel.ecosystem_id == ecosystem_id,
                ProviderModel.provider_type == provider_type,
                ProviderModel.is_active == True
            ).all()
            
            if not providers:
                # Check if system providers exist
                system_providers = self.db.query(ProviderModel).filter(
                    ProviderModel.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    ProviderModel.provider_type == provider_type,
                    ProviderModel.is_active == True
                ).all()
                
                if system_providers:
                    warnings.append(
                        f"No {provider_type} provider configured for this ecosystem. "
                        f"Will use system default provider."
                    )
                else:
                    errors.append(
                        f"No {provider_type} provider available. "
                        f"Configure a provider in Settings > Providers."
                    )
        
        return errors, warnings
    
    def _validate_resource_quotas(
        self,
        ecosystem_id: int
    ) -> List[str]:
        """
        Validate that ecosystem has sufficient resource quotas.
        
        Returns:
            List of warnings (not errors, as quotas are soft limits)
        """
        warnings = []
        
        try:
            from modules.resource_management.quota_manager import QuotaManager
            
            quota_manager = QuotaManager(self.db)
            
            # Check if ecosystem is approaching quota limits
            # This is a warning, not an error, as quotas may be soft limits
            quota_check = quota_manager.check_action_allowed(
                ecosystem_id=ecosystem_id,
                action_type="workflow_execution",
                context={"validation": True},
                estimated_cost=100  # Rough estimate
            )
            
            if not quota_check.allowed:
                warnings.append(
                    f"Resource quota warning: {quota_check.reason}. "
                    f"Workflow may be throttled or fail."
                )
            elif quota_check.risk_level == "high":
                warnings.append(
                    f"Resource quota approaching limit. "
                    f"Remaining: {quota_check.remaining_quota}"
                )
        
        except Exception as e:
            # Don't fail validation if quota check fails
            logger.warning(f"Could not check resource quotas: {e}")
        
        return warnings

