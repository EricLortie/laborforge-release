"""
ReactFlow to LangGraph Compiler

This module compiles ReactFlow visual workflow definitions into executable
LangGraph StateGraph instances.
"""

import logging
from typing import Dict, Any, List, Optional, Tuple, Type
from datetime import datetime

from langgraph.graph import StateGraph, START, END
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


# Lazy-loaded node registry to avoid eager imports and memory issues
# This prevents loading all 23 node classes and their dependencies at import time
_NODE_REGISTRY_CACHE: Optional[Dict[str, Type]] = None


def _get_node_registry() -> Dict[str, Type]:
    """
    Lazy-load the node registry on first use.
    
    This prevents eager loading of all node classes at module import time,
    which was causing Docker memory issues (4GB+ spike) during API startup.
    
    Returns:
        Dictionary mapping node type strings to node classes
    """
    global _NODE_REGISTRY_CACHE
    
    if _NODE_REGISTRY_CACHE is not None:
        return _NODE_REGISTRY_CACHE
    
    logger.info("Lazy-loading workflow node registry (55 node types)...")

    # Import node classes only when needed
    from modules.workflows.nodes import (
        # Triggers
        ScheduleTriggerNode,
        ManualTriggerNode,
        WebhookTriggerNode,
        EventTriggerNode,
        # Function Call
        FunctionCallNode,
        # Skill Call
        SkillCallNode,
        # Agents
        AgentCallNode,
        AgentStreamNode,
        MultiAgentDebateNode,
        # Multi-Agent
        OrchestratorNode,
        ParticipantNode,
        JudgeNode,
        MentionBasedOrchestratorNode,
        # Agent Discovery & Collaboration
        AgentDiscoveryNode,
        TaskSpawnerNode,
        # Data Sources
        HTTPRequestNode,
        DatabaseQueryNode,
        FileReadNode,
        VectorSearchNode,
        VectorUpsertNode,
        DocumentProcessNode,
        MCPToolCallNode,
        # Transformations
        JSONTransformNode,
        TextProcessNode,
        DataMergeNode,
        TemplateRenderNode,
        # I/O
        FileWriteNode,
        HTTPResponseNode,
        EmailSendNode,
        NotificationNode,
        # Control Flow
        ConditionalNode,
        LoopNode,
        ParallelNode,
        WaitNode,
        # Advanced Control Flow (Phase 6)
        SwitchNode,
        TryCatchNode,
        RetryNode,
        ErrorHandlerNode,
        # System
        TaskCreateNode,
        LogNode,
        MetricsNode,
        ReflectionNode,
        # AI Services
        WebSearchNode,
        TextToSpeechNode,
        SpeechToTextNode,
        SlackNotificationNode,
        CodeExecutionNode,
        ImageGenerationNode,
        UpdateDatabaseFieldNode,
        # Avatars
        GenerateAvatarNode,
        ApplyAvatarToAgentNode,
        UpdateAvatarConfigNode,
        AgentSelfDesignNode,
        # Parallel Execution (Send API)
        ParallelMapNode,
        ParallelAgentsNode,
        ParallelAgentWorkerNode,
        SubworkflowNode,
        FanInNode,
        # Memory
        MemoryRecallNode,
        MemorySaveNode,
        MemoryContextNode,
        # Cache Operations
        CacheGetNode,
        CacheSetNode,
        CacheInvalidateNode,
        # Validation
        ValidateSchemaNode,
        # Evaluation
        LLMEvaluateNode,
        # Approval Gates
        ApprovalGateNode,
        # Batch Processing
        BatchProcessNode,
        # Checkpoints
        CheckpointNode,
        RestoreNode,
        # Events & Queues
        EventEmitNode,
        QueuePublishNode,
    )
    
    _NODE_REGISTRY_CACHE = {
        # Triggers
        "schedule_trigger": ScheduleTriggerNode,
        "manual_trigger": ManualTriggerNode,
        "webhook_trigger": WebhookTriggerNode,
        "event_trigger": EventTriggerNode,
        # Function Call
        "function_call": FunctionCallNode,
        # Skill Call
        "skill_call": SkillCallNode,
        # Agents
        "agent_call": AgentCallNode,
        "agent_stream": AgentStreamNode,
        "multi_agent_debate": MultiAgentDebateNode,
        # Multi-Agent
        "multi_agent_orchestrator": OrchestratorNode,
        "mention_based_orchestrator": MentionBasedOrchestratorNode,
        "multi_agent_participant": ParticipantNode,
        "multi_agent_judge": JudgeNode,
        # Agent Discovery & Collaboration
        "agent_discovery": AgentDiscoveryNode,
        "task_spawner": TaskSpawnerNode,
        # Data Sources
        "http_request": HTTPRequestNode,
        "database_query": DatabaseQueryNode,
        "file_read": FileReadNode,
        "vector_search": VectorSearchNode,
        "vector_upsert": VectorUpsertNode,
        "document_process": DocumentProcessNode,
        "mcp_tool_call": MCPToolCallNode,
        # Transformations
        "json_transform": JSONTransformNode,
        "text_process": TextProcessNode,
        "data_merge": DataMergeNode,
        "template_render": TemplateRenderNode,
        # I/O
        "file_write": FileWriteNode,
        "http_response": HTTPResponseNode,
        "email_send": EmailSendNode,
        "notification": NotificationNode,
        # Control Flow
        "conditional": ConditionalNode,
        "loop": LoopNode,
        "parallel": ParallelNode,
        "wait": WaitNode,
        # Advanced Control Flow (Phase 6)
        "switch": SwitchNode,
        "try_catch": TryCatchNode,
        "retry": RetryNode,
        "error_handler": ErrorHandlerNode,
        # System
        "task_create": TaskCreateNode,
        "log": LogNode,
        "metrics": MetricsNode,
        "reflection": ReflectionNode,
        # AI Services
        "web_search": WebSearchNode,
        "text_to_speech": TextToSpeechNode,
        "speech_to_text": SpeechToTextNode,
        "slack_notification": SlackNotificationNode,
        "code_execution": CodeExecutionNode,
        "image_generation": ImageGenerationNode,
        # System (additional)
        "update_database_field": UpdateDatabaseFieldNode,
        # Avatars
        "generate_avatar": GenerateAvatarNode,
        "apply_avatar_to_agent": ApplyAvatarToAgentNode,
        "update_avatar_config": UpdateAvatarConfigNode,
        "agent_self_design": AgentSelfDesignNode,
        # Parallel Execution (Send API)
        "parallel_map": ParallelMapNode,
        "parallel_agents": ParallelAgentsNode,
        "__parallel_agent_worker": ParallelAgentWorkerNode,
        "call_subworkflow": SubworkflowNode,
        "fan_in": FanInNode,
        # Memory
        "memory_recall": MemoryRecallNode,
        "memory_save": MemorySaveNode,
        "memory_context": MemoryContextNode,
        # Cache Operations
        "cache_get": CacheGetNode,
        "cache_set": CacheSetNode,
        "cache_invalidate": CacheInvalidateNode,
        # Validation
        "validate_schema": ValidateSchemaNode,
        # Evaluation
        "llm_evaluate": LLMEvaluateNode,
        # Approval Gates
        "approval_gate": ApprovalGateNode,
        # Batch Processing
        "batch_process": BatchProcessNode,
        # Checkpoints
        "checkpoint": CheckpointNode,
        "restore": RestoreNode,
        # Events & Queues
        "event_emit": EventEmitNode,
        "queue_publish": QueuePublishNode,
    }
    
    logger.info(f"Node registry loaded successfully ({len(_NODE_REGISTRY_CACHE)} node types)")
    return _NODE_REGISTRY_CACHE


# Public accessor function for the node registry (lazy-loaded)
def get_node_registry() -> Dict[str, Type]:
    """Get the node registry (lazy-loaded on first access)"""
    return _get_node_registry()


def get_node_metadata(node_type: str) -> Dict[str, Any]:
    """
    Get security and capability metadata for a node type.
    
    Args:
        node_type: The node type identifier (e.g., "code_execution")
    
    Returns:
        Dictionary with metadata:
        - restricted: bool - Whether node requires special permissions
        - required_role: str - Required user role ("superuser", "admin", etc.)
        - security_level: str - Security level ("high", "medium", "low")
    """
    registry = get_node_registry()
    node_class = registry.get(node_type)
    
    if not node_class:
        return {}
    
    # Check for class-level security metadata
    return {
        "restricted": getattr(node_class, "RESTRICTED", False),
        "required_role": getattr(node_class, "REQUIRED_ROLE", None),
        "security_level": getattr(node_class, "SECURITY_LEVEL", "low"),
    }


# Backward compatibility: NODE_REGISTRY as a function call
# Note: This is now a function, not a dict. Call get_node_registry() or NODE_REGISTRY() to access.
NODE_REGISTRY = get_node_registry


class CompilationError(Exception):
    """Raised when workflow compilation fails"""
    pass


class WorkflowCompiler:
    """
    Compile ReactFlow definitions into executable LangGraph StateGraphs.
    
    The compiler performs the following steps:
    1. Validate the ReactFlow definition
    2. Instantiate node classes from the node registry
    3. Build a LangGraph StateGraph with nodes and edges
    4. Handle conditional edges for routing
    5. Compile the graph for execution
    """
    
    def __init__(self, reactflow_definition: Dict[str, Any], user_role: str = None):
        """
        Initialize compiler with ReactFlow definition.
        
        Args:
            reactflow_definition: ReactFlow JSON with nodes and edges
            user_role: User role for security checks (e.g., "superuser", "admin", "user")
        """
        self.reactflow_def = reactflow_definition
        self.nodes = reactflow_definition.get("nodes", [])
        self.edges = reactflow_definition.get("edges", [])
        self.node_instances = {}  # Map of node_id -> node instance
        self.user_role = user_role
        
    def validate(self) -> List[str]:
        """
        Validate workflow definition.
        
        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []
        
        # Check for nodes
        if not self.nodes:
            errors.append("Workflow must have at least one node")
            return errors
        
        # Check for edges
        if not self.edges:
            errors.append("Workflow must have at least one edge")
            return errors
        
        # Check for start edge
        start_edges = [e for e in self.edges if e.get("source") == "start"]
        if not start_edges:
            errors.append("Workflow must have a start edge (source: 'start')")
        
        # Check node types
        for node in self.nodes:
            node_id = node.get("id")
            node_data = node.get("data", {})
            node_type = node_data.get("type")
            
            if not node_id:
                errors.append("Node missing 'id' field")
                continue
            
            if not node_type:
                errors.append(f"Node '{node_id}' missing 'type' field")
                continue
            
            if node_type not in get_node_registry():
                errors.append(f"Node '{node_id}' has unknown type: '{node_type}'")
                continue
            
            # Check for required config
            config = node_data.get("config", {})
            if not isinstance(config, dict):
                errors.append(f"Node '{node_id}' config must be a dictionary")
                continue
            
            # Validate node-specific config requirements
            try:
                node_class = get_node_registry()[node_type]
                
                # Check if node defines required config keys
                if hasattr(node_class, 'required_config_keys'):
                    required_keys = node_class.required_config_keys
                    missing_keys = [key for key in required_keys if key not in config]
                    if missing_keys:
                        errors.append(
                            f"Node '{node_id}' ({node_type}) missing required config keys: {missing_keys}"
                        )
                
                # Check if node defines a validate_config class method
                if hasattr(node_class, 'validate_config') and callable(getattr(node_class, 'validate_config')):
                    try:
                        node_errors = node_class.validate_config(config)
                        if node_errors:
                            for error in node_errors:
                                errors.append(f"Node '{node_id}' ({node_type}): {error}")
                    except Exception as e:
                        logger.warning(f"Config validation failed for node '{node_id}': {e}")
            except Exception as e:
                logger.warning(f"Could not validate config for node '{node_id}': {e}")
        
        # Check edge validity
        node_ids = {n.get("id") for n in self.nodes}
        for edge in self.edges:
            source = edge.get("source")
            target = edge.get("target")
            
            if not source:
                errors.append("Edge missing 'source' field")
                continue
            
            if not target:
                errors.append("Edge missing 'target' field")
                continue
            
            # Validate source (except 'start')
            if source != "start" and source not in node_ids:
                errors.append(f"Edge source '{source}' does not exist")
            
            # Validate target (except 'end')
            if target != "end" and target not in node_ids:
                errors.append(f"Edge target '{target}' does not exist")
        
        # Check for cycles (basic check - LangGraph will do more thorough validation)
        if not errors:
            if self._has_simple_cycle():
                errors.append("Workflow contains a cycle without conditional edges")
        
        return errors
    
    def validate_security(self) -> List[str]:
        """
        Validate user permissions for restricted nodes.
        
        Returns:
            List of security error messages (empty if authorized)
        """
        errors = []
        
        if not self.user_role:
            # If no user role provided, skip security checks (backward compatibility)
            return errors
        
        for node in self.nodes:
            node_id = node.get("id")
            node_data = node.get("data", {})
            node_type = node_data.get("type")
            
            if not node_type:
                continue
            
            # Get node security metadata
            metadata = get_node_metadata(node_type)
            
            if metadata.get("restricted"):
                required_role = metadata.get("required_role")
                security_level = metadata.get("security_level", "unknown")
                
                # Check if user has required role
                if required_role and self.user_role != required_role:
                    errors.append(
                        f"Node '{node_id}' (type: '{node_type}') requires '{required_role}' role. "
                        f"Security level: {security_level}. Current role: '{self.user_role}'."
                    )
        
        return errors
    
    def _has_simple_cycle(self) -> bool:
        """
        Check for simple cycles (cycles without conditional edges or conditional nodes).
        
        Multi-agent workflows NEED cycles for orchestration (orchestrator → participant → back to orchestrator).
        These are valid as long as they contain conditional nodes that can break the loop.
        
        Returns:
            True if a simple cycle is detected (unconditional infinite loop)
        """
        # Get conditional node types (nodes that can break loops)
        conditional_node_types = {
            "conditional",
            "multi_agent_orchestrator",  # Orchestrator decides when to stop
            "loop",
            "switch",
            "router"
        }
        
        # Build node type map
        node_types = {}
        for node in self.nodes:
            node_id = node.get("id")
            node_data = node.get("data", {})
            node_type = node_data.get("type")
            if node_id and node_type:
                node_types[node_id] = node_type
        
        # Build adjacency list
        graph = {}
        for edge in self.edges:
            source = edge.get("source")
            target = edge.get("target")
            
            # Skip start/end
            if source == "start" or target == "end":
                continue
            
            # Skip edges with explicit conditions
            if edge.get("condition"):
                continue
            
            # Skip edges FROM conditional nodes (they can break the cycle)
            if source in node_types and node_types[source] in conditional_node_types:
                continue
            
            if source not in graph:
                graph[source] = []
            graph[source].append(target)
        
        # DFS to detect cycles
        visited = set()
        rec_stack = set()
        
        def has_cycle(node):
            visited.add(node)
            rec_stack.add(node)
            
            for neighbor in graph.get(node, []):
                if neighbor not in visited:
                    if has_cycle(neighbor):
                        return True
                elif neighbor in rec_stack:
                    return True
            
            rec_stack.remove(node)
            return False
        
        for node_id in graph:
            if node_id not in visited:
                if has_cycle(node_id):
                    return True
        
        return False
    
    def compile(self, checkpointer: Any = None) -> StateGraph:
        """
        Compile ReactFlow definition to LangGraph StateGraph.
        
        Returns:
            Compiled StateGraph ready for execution
            
        Raises:
            CompilationError: If validation fails or compilation errors occur
        """
        # Validate first
        errors = self.validate()
        if errors:
            error_msg = "Workflow validation failed:\n" + "\n".join(f"- {e}" for e in errors)
            raise CompilationError(error_msg)
        
        logger.info(f"Compiling workflow with {len(self.nodes)} nodes and {len(self.edges)} edges")
        
        try:
            # Create StateGraph
            graph_builder = StateGraph(WorkflowState)
            
            # Instantiate and add nodes
            for node_data in self.nodes:
                node_id = node_data["id"]
                node_type = node_data["data"]["type"]
                node_config = node_data["data"].get("config", {})
                node_label = node_data["data"].get("label", node_id)
                
                # Get node class from registry (lazy-loaded)
                registry = get_node_registry()
                node_class = registry[node_type]
                
                # Instantiate node
                node_instance = node_class(
                    node_id=node_id,
                    config=node_config,
                    label=node_label
                )
                self.node_instances[node_id] = node_instance
                
                # Add to graph
                graph_builder.add_node(node_id, node_instance.to_langgraph_node())
                logger.debug(f"Added node: {node_id} (type: {node_type})")
            
            # Add edges
            conditional_edges = []
            for edge in self.edges:
                source = edge["source"]
                target = edge["target"]
                condition = edge.get("condition")
                
                if condition:
                    # Conditional edge - store for later processing
                    conditional_edges.append(edge)
                elif source == "start":
                    graph_builder.add_edge(START, target)
                    logger.debug(f"Added edge: START -> {target}")
                elif target == "end":
                    graph_builder.add_edge(source, END)
                    logger.debug(f"Added edge: {source} -> END")
                else:
                    graph_builder.add_edge(source, target)
                    logger.debug(f"Added edge: {source} -> {target}")
            
            # Add conditional edges (group by source to avoid duplicate branch errors)
            processed_sources = set()
            for edge in conditional_edges:
                source = edge["source"]
                
                # Skip if we've already processed conditional edges for this source
                if source in processed_sources:
                    continue
                processed_sources.add(source)
                
                condition = edge["condition"]
                
                # Build routing function
                routing_func = self._build_routing_function(source, condition)

                # Get possible targets from edges with this source
                # Include both default targets and conditional targets (true_target, false_target)
                targets = set()
                for e in self.edges:
                    if e["source"] == source:
                        # Add the default target
                        targets.add(e["target"])
                        # Add conditional targets if present
                        if "condition" in e:
                            cond = e["condition"]
                            if "true_target" in cond:
                                targets.add(cond["true_target"])
                            if "false_target" in cond:
                                targets.add(cond["false_target"])

                # Normalize the special "end" token to LangGraph's END constant.
                # Plain edges already do this at lines 583-585, but conditional
                # edges historically didn't, which caused workflows like
                # `conversation-analysis` (where the `check_escalation`
                # conditional routes to `end` for skip cases) to fail at compile
                # with "found unknown target 'end'". Treat "end" the same way in
                # both edge styles.
                targets = [END if t == "end" else t for t in targets]

                # Add conditional edge
                graph_builder.add_conditional_edges(
                    source,
                    routing_func,
                    targets
                )
                logger.debug(f"Added conditional edge: {source} -> {targets}")
            
            # Compile graph with optional durable checkpointer support.
            compile_kwargs: Dict[str, Any] = {}
            if checkpointer is not None:
                compile_kwargs["checkpointer"] = checkpointer

            compiled_graph = graph_builder.compile(**compile_kwargs)
            
            logger.info("Workflow compiled successfully")
            return compiled_graph
        
        except Exception as e:
            logger.error(f"Compilation failed: {str(e)}", exc_info=True)
            raise CompilationError(f"Failed to compile workflow: {str(e)}")
    
    def _build_routing_function(self, source_node_id: str, condition: Any):
        """
        Build a routing function for conditional edges.
        
        Args:
            source_node_id: ID of the source node
            condition: Condition configuration from edge
            
        Returns:
            Function that takes state and returns next node ID
        """
        def route(state: WorkflowState) -> str:
            """Route based on condition"""
            try:
                # Debug: log state type
                logger.debug(f"Routing from {source_node_id}, state type: {type(state)}")
                
                # Get the routing decision from state
                # ConditionalNode sets 'next_route' in state.state
                if hasattr(state, 'state'):
                    next_route = state.state.get("next_route")
                else:
                    # State might be a dict directly
                    next_route = state.get("next_route") if isinstance(state, dict) else None
                
                if next_route:
                    logger.debug(f"Routing to {next_route} based on next_route")
                    # Match the plain-edge behavior: "end" is the workflow's
                    # logical end, not a node name.
                    return END if next_route == "end" else next_route

                # Fallback: use condition field if specified
                condition_field = "condition_result"
                true_target = "end"
                false_target = "end"
                if isinstance(condition, dict):
                    condition_field = condition.get("field", "condition_result")
                    true_target = condition.get("true_target", "end")
                    false_target = condition.get("false_target", "end")

                if hasattr(state, 'state'):
                    condition_value = state.state.get(condition_field)
                else:
                    condition_value = state.get(condition_field) if isinstance(state, dict) else None

                target = true_target if condition_value else false_target
                logger.debug(f"Routing to {target} based on condition_field={condition_field}, value={condition_value}")
                return END if target == "end" else target
            except Exception as e:
                logger.error(f"Routing error from {source_node_id}: {e}, state type: {type(state)}")
                raise
        
        return route
    
    def get_node_instance(self, node_id: str):
        """
        Get instantiated node by ID.
        
        Args:
            node_id: Node identifier
            
        Returns:
            Node instance or None if not found
        """
        return self.node_instances.get(node_id)
    
    def list_node_types(self) -> List[str]:
        """
        List all registered node types.
        
        Returns:
            List of node type strings
        """
        return list(get_node_registry().keys())
    
    def get_workflow_info(self) -> Dict[str, Any]:
        """
        Get information about the compiled workflow.
        
        Returns:
            Dict with workflow statistics and structure
        """
        node_types = {}
        for node in self.nodes:
            node_type = node["data"]["type"]
            node_types[node_type] = node_types.get(node_type, 0) + 1
        
        return {
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "node_types": node_types,
            "has_conditional_edges": any(e.get("condition") for e in self.edges),
            "entry_points": [e["target"] for e in self.edges if e["source"] == "start"],
            "exit_points": [e["source"] for e in self.edges if e["target"] == "end"]
        }
