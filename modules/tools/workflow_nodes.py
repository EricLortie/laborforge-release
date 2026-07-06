# modules/tools/workflow_nodes.py
# Clean LangGraph nodes for tool orchestration

from langgraph.graph import StateGraph, END
from typing import Dict, Any, List, Optional
import logging

logger = logging.getLogger(__name__)

class ToolWorkflowNodes:
    """Clean LangGraph nodes for tool orchestration."""

    def __init__(self, ecosystem_id: int, agent_id: Optional[int] = None):
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
    
    def create_tool_execution_node(self) -> callable:
        """Create clean tool execution node."""
        def execute_tools(state: Dict[str, Any]) -> Dict[str, Any]:
            """Execute tools based on state."""
            try:
                tools_to_execute = state.get("tools_to_execute", [])
                if not tools_to_execute:
                    return state
                
                results = []
                
                for tool_request in tools_to_execute:
                    tool_id = tool_request.get("tool_id")
                    tool_input = tool_request.get("input")
                    
                    if not tool_id or tool_input is None:
                        logger.warning(f"Invalid tool request: {tool_request}")
                        continue
                    
                    # Direct execution using existing tool system
                    result = self._execute_tool(tool_id, tool_input)
                    
                    results.append({
                        "tool_id": tool_id,
                        "input": tool_input,
                        "result": result
                    })
                
                # Update state
                state["tool_results"] = results
                state["tools_to_execute"] = []
                
                logger.info(f"Executed {len(results)} tools for ecosystem {self.ecosystem_id}")
                return state
                
            except Exception as e:
                logger.error(f"Tool execution failed: {e}")
                state["tool_error"] = str(e)
                return state
        
        return execute_tools
    
    def _execute_tool(self, tool_id: str, tool_input: str) -> str:
        """Execute MCP tool using MCP infrastructure."""
        try:
            # Import MCP tool execution
            from modules.mcp.tool_execution import get_mcp_tool_factory

            factory = get_mcp_tool_factory()

            # Find the tool among all accessible MCP tools
            # Use provided agent_id or fall back to ecosystem admin (agent_id=1)
            agent_id = self.agent_id if self.agent_id else 1

            all_tools = factory.create_tools_for_agent(
                agent_id=agent_id,
                ecosystem_id=self.ecosystem_id
            )
            
            # Find the tool by:
            # - namespaced tool name (preferred): mcp__<definition>__<tool>
            # - base tool name (fallback): <tool> (e.g., "generate_image")
            tool = next((t for t in all_tools if getattr(t, "name", None) == tool_id), None)
            if not tool:
                tool = next((t for t in all_tools if getattr(t, "tool_name", None) == tool_id), None)
            if not tool:
                return f"MCP tool {tool_id} not found for ecosystem {self.ecosystem_id}"
            
            # Execute the tool
            # Parse tool_input as JSON if possible, otherwise build a best-effort payload that
            # matches the tool's schema (e.g., generate_image expects "prompt", search expects "query").
            try:
                import json
                parsed_input = json.loads(tool_input)
            except (json.JSONDecodeError, TypeError):
                raw = tool_input if isinstance(tool_input, str) else str(tool_input)
                raw = raw.strip()

                # Prefer common field names when present.
                schema = getattr(tool, "mcp_input_schema", None)
                props = schema.get("properties", {}) if isinstance(schema, dict) else {}
                required = schema.get("required", []) if isinstance(schema, dict) else []

                # If the schema has a single required field, map the raw input to it.
                single_required = None
                if isinstance(required, list):
                    req_fields = [str(x) for x in required if isinstance(x, (str, int, float)) or x]
                    if len(req_fields) == 1:
                        single_required = req_fields[0]

                if "prompt" in props:
                    parsed_input = {"prompt": raw}
                elif "query" in props:
                    parsed_input = {"query": raw}
                elif "text" in props:
                    parsed_input = {"text": raw}
                elif single_required:
                    parsed_input = {single_required: raw}
                else:
                    # Last resort: keep previous behavior for search-like tools.
                    parsed_input = {"query": raw}

            result = tool.invoke(parsed_input)
            return str(result)
            
        except Exception as e:
            logger.error(f"MCP tool {tool_id} execution failed: {e}")
            return f"Tool {tool_id} execution failed: {str(e)}"
    
    def create_tool_selection_node(self) -> callable:
        """Create tool selection node (deprecated - tools are now pre-configured via MCP)."""
        def select_tools(state: Dict[str, Any]) -> Dict[str, Any]:
            """No-op tool selection - tools are pre-configured via agent.tools and MCP."""
            # Tools are now pre-configured via agent.tools array and loaded via MCP
            # No runtime tool selection needed
            logger.debug("Tool selection skipped - using pre-configured MCP tools")
            return state
        
        return select_tools
    
    def _select_tools_for_message(self, message: str, available_tools: List[str]) -> List[Dict]:
        """Select tools based on message content."""
        message_lower = message.lower()
        tools_to_execute = []
        
        # Clean, simple selection logic
        if any(word in message_lower for word in ["search", "find", "look up", "lookup"]):
            if "tavily_search_tool" in available_tools:
                tools_to_execute.append({
                    "tool_id": "tavily_search_tool",
                    "input": message
                })
        
        if any(word in message_lower for word in ["browse", "visit", "url", "website", "web page"]):
            if "browser_tool" in available_tools:
                tools_to_execute.append({
                    "tool_id": "browser_tool",
                    "input": message
                })
        
        if any(word in message_lower for word in ["wiki", "wikipedia", "encyclopedia"]):
            if "wikipedia_tool" in available_tools:
                tools_to_execute.append({
                    "tool_id": "wikipedia_tool",
                    "input": message
                })
        
        if any(word in message_lower for word in ["web search", "web search", "internet search"]):
            if "web_search_tool" in available_tools:
                tools_to_execute.append({
                    "tool_id": "web_search_tool",
                    "input": message
                })
        
        return tools_to_execute
    
    def get_available_tools(self) -> List[str]:
        """Get available MCP tools for ecosystem.
        
        NOTE: Tools are now served via MCP servers. This method returns MCP tool names
        that are accessible to agents in this ecosystem.
        """
        try:
            # Get MCP tools available in this ecosystem
            from modules.mcp.tool_discovery import get_tool_discovery_service
            
            discovery_service = get_tool_discovery_service()
            all_mcp_tools = discovery_service.get_all_mcp_tools(ecosystem_id=self.ecosystem_id)
            tool_names = [t['name'] for t in all_mcp_tools]
            
            logger.debug(f"Available MCP tools for ecosystem {self.ecosystem_id}: {len(tool_names)} tools")
            return tool_names
            
        except Exception as e:
            logger.error(f"Failed to get available MCP tools: {e}")
            return []
    
    def get_tool_metadata(self, tool_id: str) -> Optional[Dict[str, Any]]:
        """Get MCP tool metadata."""
        try:
            from modules.mcp.tool_discovery import get_tool_discovery_service

            discovery_service = get_tool_discovery_service()
            all_mcp_tools = discovery_service.get_all_mcp_tools(ecosystem_id=self.ecosystem_id)

            for tool in all_mcp_tools:
                if tool['name'] == tool_id:
                    return {
                        'name': tool['name'],
                        'description': tool['description'],
                        'input_schema': tool['input_schema'],
                        'output_schema': tool['output_schema'],
                        'source': 'mcp'
                    }
            return None
        except Exception as e:
            logger.error(f"Failed to get MCP metadata for tool {tool_id}: {e}")
            return None
    