"""
Tool Prompt Manager
Handles tool-specific prompts and configurations for the prompt builder and chat system.

Supports per-agent tool prompt customization through the AgentToolConfig model,
which stores custom when-to-use, how-to-use, and system prompt additions for each
agent's use of a specific tool.
"""

from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from modules.models import Agent, AgentToolConfig
import logging

logger = logging.getLogger(__name__)

class ToolPromptManager:
    """Manages tool-specific prompts and configurations."""
    
    # Default tool definitions with prompts
    DEFAULT_TOOL_DEFINITIONS = {
        'tavily_search_tool': {
            'name': 'Tavily Search',
            'description': 'Search the web for current information, news, weather, and real-time data',
            'category': 'Search & Information',
            'provider': 'Tavily',
            'implemented': True,
            'async_support': True,
            'streaming_support': False,
            'capabilities': ['web_search', 'real_time_data', 'news_search'],
            'when_to_use_prompt': 'Use this tool when you need current information, news, weather, or real-time data from the web.',
            'how_to_use_prompt': 'search_web(query: string) - Search the web for current information',
            'system_prompt_addition': 'You have access to real-time web search via Tavily. Use this when you need current information.',
            'config_schema': {
                'api_key': {'type': 'string', 'required': True},
                'search_depth': {'type': 'string', 'enum': ['basic', 'advanced'], 'default': 'basic'},
                'max_results': {'type': 'number', 'default': 5}
            }
        },
        'browser_tool': {
            'name': 'Web Browser',
            'description': 'Browse and read content from specific websites',
            'category': 'Web & Content',
            'provider': 'System',
            'implemented': True,
            'async_support': True,
            'streaming_support': False,
            'capabilities': ['web_browsing', 'content_extraction', 'link_following'],
            'when_to_use_prompt': 'Use this tool when you need to read specific content from a website or follow links.',
            'how_to_use_prompt': 'browse_web(url: string) - Browse and read content from a specific website',
            'system_prompt_addition': 'You can browse specific websites to get detailed information from web pages.',
            'config_schema': {
                'timeout': {'type': 'number', 'default': 15},
                'max_content_length': {'type': 'number', 'default': 3000},
                'follow_redirects': {'type': 'boolean', 'default': True}
            }
        },
        'wikipedia_tool': {
            'name': 'Wikipedia Search',
            'description': 'Search Wikipedia for factual information',
            'category': 'Search & Information',
            'provider': 'Wikipedia',
            'implemented': True,
            'async_support': False,
            'streaming_support': False,
            'capabilities': ['factual_search', 'encyclopedic_knowledge', 'reference_lookup'],
            'when_to_use_prompt': 'Use this tool when you need factual, encyclopedic information or references.',
            'how_to_use_prompt': 'search_wikipedia(query: string) - Search Wikipedia for factual information',
            'system_prompt_addition': 'You have access to Wikipedia for factual, encyclopedic information and references.',
            'config_schema': {
                'language': {'type': 'string', 'default': 'en'},
                'max_results': {'type': 'number', 'default': 3},
                'include_summary': {'type': 'boolean', 'default': True}
            }
        }
    }
    
    @staticmethod
    def get_tool_definition(tool_id: str) -> Optional[Dict[str, Any]]:
        """Get tool definition by ID."""
        return ToolPromptManager.DEFAULT_TOOL_DEFINITIONS.get(tool_id)
    
    @staticmethod
    def get_all_tool_definitions() -> Dict[str, Any]:
        """Get all tool definitions."""
        return ToolPromptManager.DEFAULT_TOOL_DEFINITIONS.copy()
    
    @staticmethod
    def get_agent_tools_with_prompts(agent_id: int, db_session: Session) -> List[Dict[str, Any]]:
        """Get agent's tools with their prompts and configurations."""
        try:
            # Get agent's enabled tools
            agent = db_session.query(Agent).filter(Agent.id == agent_id).first()
            if not agent or not agent.tools:
                return []
            
            tools = []
            for tool_id in agent.tools:
                tool_def = ToolPromptManager.get_tool_definition(tool_id)
                if tool_def:
                    # Get database configuration if it exists
                    db_config = db_session.query(AgentToolConfig).filter(
                        AgentToolConfig.agent_id == agent_id,
                        AgentToolConfig.tool_name == tool_id,
                        AgentToolConfig.is_enabled == True
                    ).first()
                    
                    tool_data = tool_def.copy()
                    tool_data['id'] = tool_id
                    tool_data['tool_id'] = tool_id
                    
                    # Override with database values if they exist
                    if db_config:
                        if db_config.when_to_use_prompt:
                            tool_data['when_to_use_prompt'] = db_config.when_to_use_prompt
                        if db_config.how_to_use_prompt:
                            tool_data['how_to_use_prompt'] = db_config.how_to_use_prompt
                        if db_config.system_prompt_addition:
                            tool_data['system_prompt_addition'] = db_config.system_prompt_addition
                    
                    tools.append(tool_data)
            
            return tools
        except Exception as e:
            logger.error(f"Error getting agent tools with prompts: {e}")
            return []
    
    @staticmethod
    def save_tool_configuration(agent_id: int, tool_id: str, config: Dict[str, Any], db_session: Session) -> bool:
        """Save tool configuration to database."""
        try:
            # Check if configuration exists
            existing_config = db_session.query(AgentToolConfig).filter(
                AgentToolConfig.agent_id == agent_id,
                AgentToolConfig.tool_name == tool_id
            ).first()
            
            if existing_config:
                # Update existing configuration
                if 'when_to_use_prompt' in config:
                    existing_config.when_to_use_prompt = config['when_to_use_prompt']
                if 'how_to_use_prompt' in config:
                    existing_config.how_to_use_prompt = config['how_to_use_prompt']
                if 'system_prompt_addition' in config:
                    existing_config.system_prompt_addition = config['system_prompt_addition']
                existing_config.is_enabled = config.get('is_enabled', True)
            else:
                # Create new configuration
                new_config = AgentToolConfig(
                    agent_id=agent_id,
                    tool_name=tool_id,
                    is_enabled=config.get('is_enabled', True),
                    when_to_use_prompt=config.get('when_to_use_prompt'),
                    how_to_use_prompt=config.get('how_to_use_prompt'),
                    system_prompt_addition=config.get('system_prompt_addition')
                )
                db_session.add(new_config)
            
            db_session.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving tool configuration: {e}")
            db_session.rollback()
            return False
    
    @staticmethod
    def assemble_tool_prompts_for_system_prompt(agent_id: int, db_session: Session) -> str:
        """Assemble tool-specific prompts for inclusion in system prompt."""
        tools = ToolPromptManager.get_agent_tools_with_prompts(agent_id, db_session)
        
        if not tools:
            return ""
        
        prompt_sections = []
        prompt_sections.append("TOOL-SPECIFIC INSTRUCTIONS:")
        
        for tool in tools:
            prompt_sections.append(f"\n--- {tool['name']} ---")
            
            if tool.get('when_to_use_prompt'):
                prompt_sections.append(f"When to use: {tool['when_to_use_prompt']}")
            
            if tool.get('how_to_use_prompt'):
                prompt_sections.append(f"How to use: {tool['how_to_use_prompt']}")
            
            if tool.get('system_prompt_addition'):
                prompt_sections.append(f"System Note: {tool['system_prompt_addition']}")
            
            if tool.get('capabilities'):
                prompt_sections.append(f"Capabilities: {', '.join(tool['capabilities'])}")
        
        return "\n".join(prompt_sections)
    
    @staticmethod
    def get_tool_prompt_template(tool_id: str) -> Optional[Dict[str, str]]:
        """Get the prompt template for a specific tool."""
        tool_def = ToolPromptManager.get_tool_definition(tool_id)
        if tool_def:
            return {
                'when_to_use_prompt': tool_def.get('when_to_use_prompt', ''),
                'how_to_use_prompt': tool_def.get('how_to_use_prompt', ''),
                'system_prompt_addition': tool_def.get('system_prompt_addition', '')
            }
        return None 