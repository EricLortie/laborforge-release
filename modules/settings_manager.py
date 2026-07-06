"""
Settings Manager for LaborForge

This module provides a simple integration layer for existing systems to access
cascading settings without modifying their core logic. It works with the existing
database structure:
- ecosystems.settings (JSON field for general settings)
- ecosystems.system_prompt (global system prompt)
- ecosystems.ecosystem_prompt (ecosystem-specific prompt)
- ecosystem_tool_configs (tool-specific configurations)
- ecosystem_api_keys (API key management)
"""

from typing import Dict, Any, Optional
from modules.cascading_config import CascadingConfigManager


class SettingsManager:
    """
    Simple integration layer for existing systems to access cascading settings.
    This provides a clean interface without requiring changes to existing code.
    """
    
    def __init__(self):
        self.config_manager = CascadingConfigManager()
    
    def get_system_prompt(self, ecosystem_id: int) -> str:
        """Get the system prompt for an ecosystem with cascading fallback."""
        return self.config_manager.get_system_prompt(ecosystem_id)
    
    def get_ecosystem_prompt(self, ecosystem_id: int) -> str:
        """Get the ecosystem prompt with cascading fallback."""
        return self.config_manager.get_ecosystem_prompt(ecosystem_id)
    
    def get_tool_config(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
        """Get tool configuration with cascading fallback."""
        return self.config_manager.get_tool_config(ecosystem_id, tool_name)
    
    def get_api_key(self, ecosystem_id: int, provider: str) -> Optional[str]:
        """Get API key for a provider with cascading fallback."""
        return self.config_manager.get_api_key(ecosystem_id, provider)
    
    def get_setting(self, ecosystem_id: int, setting_name: str, default: Any = None) -> Any:
        """Get a general setting from ecosystems.settings JSON field with cascading fallback."""
        return self.config_manager.get_setting(ecosystem_id, setting_name, default)
    
    def assemble_system_prompt(self, ecosystem_id: int, agent_instructions: str = "") -> str:
        """
        Assemble the complete system prompt for an agent in an ecosystem.
        This combines system prompt + ecosystem prompt + agent instructions.
        """
        system_prompt = self.get_system_prompt(ecosystem_id)
        ecosystem_prompt = self.get_ecosystem_prompt(ecosystem_id)
        
        # Combine prompts
        full_prompt = system_prompt
        if ecosystem_prompt:
            full_prompt += f"\n\n{ecosystem_prompt}"
        if agent_instructions:
            full_prompt += f"\n\n{agent_instructions}"
        
        return full_prompt
    
    def get_tool_prompts(self, ecosystem_id: int, tool_name: str) -> Dict[str, str]:
        """Get tool-specific prompts for an ecosystem."""
        tool_config = self.get_tool_config(ecosystem_id, tool_name)
        
        return {
            'when_to_use': tool_config.get('when_to_use_prompt', ''),
            'how_to_use': tool_config.get('how_to_use_prompt', ''),
            'system_prompt_addition': tool_config.get('system_prompt_addition', '')
        }
    
    def get_tool_config_data(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
        """Get tool configuration data for an ecosystem."""
        tool_config = self.get_tool_config(ecosystem_id, tool_name)
        
        return {
            'config_data': tool_config.get('config_data', {}),
            'usage_limits': tool_config.get('usage_limits', {}),
            'is_enabled': tool_config.get('is_enabled', True)
        }
    
    def get_ecosystem_api_keys(self, ecosystem_id: int) -> Dict[str, str]:
        """Get all API keys for an ecosystem."""
        providers = ['openai', 'anthropic', 'gemini', 'tavily']
        api_keys = {}
        
        for provider in providers:
            api_key = self.get_api_key(ecosystem_id, provider)
            if api_key:
                api_keys[provider] = api_key
        
        return api_keys
    
    def is_tool_enabled(self, ecosystem_id: int, tool_name: str) -> bool:
        """Check if a tool is enabled for an ecosystem."""
        tool_config = self.get_tool_config(ecosystem_id, tool_name)
        return tool_config.get('is_enabled', True)
    
    def get_ecosystem_settings_summary(self, ecosystem_id: int) -> Dict[str, Any]:
        """Get a summary of all settings for an ecosystem."""
        return {
            'system_prompt': self.get_system_prompt(ecosystem_id),
            'ecosystem_prompt': self.get_ecosystem_prompt(ecosystem_id),
            'api_keys': self.get_ecosystem_api_keys(ecosystem_id),
            'general_settings': {
                'default_model': self.get_setting(ecosystem_id, 'default_model'),
                'default_provider': self.get_setting(ecosystem_id, 'default_provider'),
                'max_tokens': self.get_setting(ecosystem_id, 'max_tokens', 4000),
                'temperature': self.get_setting(ecosystem_id, 'temperature', 0.7)
            }
        }


# Global instance for easy access
settings_manager = SettingsManager() 