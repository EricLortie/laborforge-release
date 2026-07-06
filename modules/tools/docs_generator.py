"""
Tool Documentation Generator

Auto-generates comprehensive documentation for tools from schemas and metadata.
Useful for agent system prompts, developer docs, and API documentation.
"""

import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
from sqlalchemy.orm import Session

from modules.models import Agent
from modules.tools.schemas import get_tool_schema
from modules.tools.metadata import ToolMetadata

logger = logging.getLogger(__name__)


@dataclass
class ToolDocumentation:
    """Structured tool documentation."""
    name: str
    description: str
    parameters: Dict[str, Any]
    when_to_use: Optional[str] = None
    how_to_use: Optional[str] = None
    examples: List[Dict[str, Any]] = None
    rate_limits: Optional[Dict[str, Any]] = None
    cost_estimate: Optional[float] = None
    ecosystem_specific: bool = False


class ToolDocumentationGenerator:
    """
    Generates comprehensive tool documentation from schemas and metadata.
    
    Features:
    - Auto-generate docs from JSON schemas
    - Include ecosystem-specific configuration
    - Format for agent system prompts
    - Generate developer documentation
    - Export to various formats (Markdown, JSON, HTML)
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def generate_tool_docs(
        self,
        tool_id: str,
        ecosystem_id: Optional[int] = None
    ) -> ToolDocumentation:
        """
        Generate full documentation for a tool.
        
        Args:
            tool_id: Tool identifier
            ecosystem_id: Optional ecosystem ID for ecosystem-specific config
        
        Returns:
            ToolDocumentation instance
        """
        # Get tool schema
        try:
            schema = get_tool_schema(tool_id)
        except Exception as e:
            logger.error(f"Failed to get schema for tool {tool_id}: {e}")
            schema = None
        
        if not schema:
            return ToolDocumentation(
                name=tool_id,
                description=f"Tool {tool_id} (no schema available)",
                parameters={}
            )
        
        # Get ecosystem-specific config if provided
        config = None
        if ecosystem_id:
            # EcosystemToolConfig model may not exist in some deployments/migrations.
            try:
                from modules.models import EcosystemToolConfig  # type: ignore
                config = self.db.query(EcosystemToolConfig).filter(
                    EcosystemToolConfig.ecosystem_id == ecosystem_id,
                    EcosystemToolConfig.tool_name == tool_id
                ).first()
            except Exception:
                config = None
        
        # Build documentation
        return ToolDocumentation(
            name=schema.get('name', tool_id),
            description=schema.get('description', ''),
            parameters=self._format_parameters(schema.get('parameters', {})),
            when_to_use=config.when_to_use_prompt if config else None,
            how_to_use=config.how_to_use_prompt if config else None,
            rate_limits=config.usage_limits if config else None,
            ecosystem_specific=config is not None
        )
    
    def generate_agent_tool_guide(
        self,
        agent_id: int,
        format: str = "markdown"
    ) -> str:
        """
        Generate tool usage guide for an agent (for system prompt).
        
        Args:
            agent_id: Agent ID
            format: Output format ('markdown', 'plain', 'html')
        
        Returns:
            Formatted tool guide string
        """
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        
        if not agent:
            logger.error(f"Agent {agent_id} not found")
            return ""
        
        # Get enabled tools for agent's ecosystem
        enabled_tools = self._get_enabled_tools(agent.ecosystem_id, agent.tools)
        
        if format == "markdown":
            return self._generate_markdown_guide(enabled_tools, agent.ecosystem_id)
        elif format == "plain":
            return self._generate_plain_guide(enabled_tools, agent.ecosystem_id)
        elif format == "html":
            return self._generate_html_guide(enabled_tools, agent.ecosystem_id)
        else:
            raise ValueError(f"Unsupported format: {format}")
    
    def generate_ecosystem_tool_catalog(
        self,
        ecosystem_id: int,
        format: str = "markdown"
    ) -> str:
        """
        Generate complete tool catalog for an ecosystem.
        
        Args:
            ecosystem_id: Ecosystem ID
            format: Output format ('markdown', 'json')
        
        Returns:
            Formatted tool catalog
        """
        # Get all enabled tools for ecosystem
        tool_configs = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id,
            EcosystemToolConfig.is_enabled == True
        ).all()
        
        tool_names = [config.tool_name for config in tool_configs]
        
        if format == "markdown":
            return self._generate_markdown_catalog(tool_names, ecosystem_id)
        elif format == "json":
            return self._generate_json_catalog(tool_names, ecosystem_id)
        else:
            raise ValueError(f"Unsupported format: {format}")
    
    def _format_parameters(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Format parameter schema for documentation."""
        if not parameters:
            return {}
        
        properties = parameters.get('properties', {})
        required = parameters.get('required', [])
        
        formatted = {}
        for param_name, param_def in properties.items():
            formatted[param_name] = {
                'type': param_def.get('type', 'string'),
                'description': param_def.get('description', ''),
                'required': param_name in required,
                'default': param_def.get('default')
            }
        
        return formatted
    
    def _get_enabled_tools(
        self,
        ecosystem_id: int,
        tool_ids: List[str]
    ) -> List[str]:
        """Get list of enabled tools for ecosystem that match tool_ids."""
        enabled_configs = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id,
            EcosystemToolConfig.is_enabled == True
        ).all()
        
        enabled_tool_names = {config.tool_name for config in enabled_configs}
        
        return [tool_id for tool_id in tool_ids if tool_id in enabled_tool_names]
    
    def _generate_markdown_guide(
        self,
        tool_ids: List[str],
        ecosystem_id: int
    ) -> str:
        """Generate Markdown tool guide."""
        guide = "# Available Tools\n\n"
        guide += "You have access to the following tools. Use them wisely to assist users.\n\n"
        
        for tool_id in tool_ids:
            docs = self.generate_tool_docs(tool_id, ecosystem_id)
            
            guide += f"## {docs.name}\n\n"
            guide += f"**Description**: {docs.description}\n\n"
            
            if docs.when_to_use:
                guide += f"**When to use**: {docs.when_to_use}\n\n"
            
            if docs.how_to_use:
                guide += f"**How to use**: {docs.how_to_use}\n\n"
            
            guide += "**Parameters**:\n"
            for param_name, param_info in docs.parameters.items():
                required = "required" if param_info['required'] else "optional"
                guide += f"- `{param_name}` ({param_info['type']}, {required}): {param_info['description']}\n"
            
            if docs.rate_limits:
                guide += f"\n**Rate limits**: {docs.rate_limits}\n"
            
            guide += "\n---\n\n"
        
        return guide
    
    def _generate_plain_guide(
        self,
        tool_ids: List[str],
        ecosystem_id: int
    ) -> str:
        """Generate plain text tool guide."""
        guide = "AVAILABLE TOOLS\n\n"
        
        for tool_id in tool_ids:
            docs = self.generate_tool_docs(tool_id, ecosystem_id)
            
            guide += f"{docs.name}\n"
            guide += f"Description: {docs.description}\n"
            
            if docs.when_to_use:
                guide += f"When to use: {docs.when_to_use}\n"
            
            if docs.how_to_use:
                guide += f"How to use: {docs.how_to_use}\n"
            
            guide += "Parameters:\n"
            for param_name, param_info in docs.parameters.items():
                required = "*" if param_info['required'] else ""
                guide += f"  {param_name}{required} ({param_info['type']}): {param_info['description']}\n"
            
            guide += "\n"
        
        return guide
    
    def _generate_html_guide(
        self,
        tool_ids: List[str],
        ecosystem_id: int
    ) -> str:
        """Generate HTML tool guide."""
        guide = "<div class='tool-guide'>\n<h1>Available Tools</h1>\n\n"
        
        for tool_id in tool_ids:
            docs = self.generate_tool_docs(tool_id, ecosystem_id)
            
            guide += f"<div class='tool'>\n"
            guide += f"<h2>{docs.name}</h2>\n"
            guide += f"<p class='description'>{docs.description}</p>\n"
            
            if docs.when_to_use:
                guide += f"<div class='when-to-use'><strong>When to use:</strong> {docs.when_to_use}</div>\n"
            
            if docs.how_to_use:
                guide += f"<div class='how-to-use'><strong>How to use:</strong> {docs.how_to_use}</div>\n"
            
            guide += "<h3>Parameters</h3>\n<ul class='parameters'>\n"
            for param_name, param_info in docs.parameters.items():
                required_class = "required" if param_info['required'] else "optional"
                guide += f"<li class='{required_class}'><code>{param_name}</code> ({param_info['type']}): {param_info['description']}</li>\n"
            guide += "</ul>\n"
            
            guide += "</div>\n\n"
        
        guide += "</div>"
        return guide
    
    def _generate_markdown_catalog(
        self,
        tool_names: List[str],
        ecosystem_id: int
    ) -> str:
        """Generate Markdown tool catalog."""
        catalog = "# Tool Catalog\n\n"
        catalog += f"Total tools: {len(tool_names)}\n\n"
        
        for tool_name in tool_names:
            docs = self.generate_tool_docs(tool_name, ecosystem_id)
            catalog += f"### {docs.name}\n{docs.description}\n\n"
        
        return catalog
    
    def _generate_json_catalog(
        self,
        tool_names: List[str],
        ecosystem_id: int
    ) -> str:
        """Generate JSON tool catalog."""
        import json
        
        catalog = []
        for tool_name in tool_names:
            docs = self.generate_tool_docs(tool_name, ecosystem_id)
            catalog.append({
                'name': docs.name,
                'description': docs.description,
                'parameters': docs.parameters,
                'when_to_use': docs.when_to_use,
                'how_to_use': docs.how_to_use,
                'rate_limits': docs.rate_limits
            })
        
        return json.dumps({"tools": catalog}, indent=2)

