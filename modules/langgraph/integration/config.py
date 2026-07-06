"""
Configuration integration for LangGraph agents.
"""

from typing import Dict, Any
from modules.cascading_config import CascadingConfigManager
from modules.settings_manager import SettingsManager

class LangGraphConfigManager:
    """Manages LangGraph-specific configuration."""
    
    def __init__(self):
        self.cascading_config = CascadingConfigManager()
        self.settings_manager = SettingsManager()
    
    def get_agent_config(self, ecosystem_id: int, agent_id: int) -> Dict[str, Any]:
        """Get agent configuration with cascading fallback."""
        # Get ecosystem-specific configuration
        ecosystem_config = self.cascading_config.get_ecosystem_config(ecosystem_id)
        
        # Get agent-specific configuration
        agent_config = self.cascading_config.get_agent_config(ecosystem_id, agent_id)
        
        # Merge configurations with proper precedence
        config = {
            **ecosystem_config.get('langgraph', {}),
            **agent_config.get('langgraph', {}),
            'ecosystem_id': ecosystem_id,
            'agent_id': agent_id
        }
        
        return config
    
    def get_tool_config(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
        """Get tool configuration."""
        return self.cascading_config.get_tool_config(ecosystem_id, tool_name)
    
    def get_llm_config(self, ecosystem_id: int, provider: str) -> Dict[str, Any]:
        """Get LLM configuration."""
        return self.settings_manager.get_provider_config(ecosystem_id, provider) 