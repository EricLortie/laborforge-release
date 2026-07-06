"""
Configuration loader for multi-agent conversations.

Loads conversation patterns and orchestration prompts from YAML files.
NO HARDCODED VALUES - all configuration comes from files.
"""

import yaml
import logging
from typing import Dict, Any
from pathlib import Path
from functools import lru_cache

from modules.import_path_resolver import get_system_file

logger = logging.getLogger(__name__)


class ConversationConfigLoader:
    """Loads conversation pattern configuration from YAML files."""

    _patterns_cache = None
    _prompts_cache = None

    @classmethod
    @lru_cache(maxsize=1)
    def load_patterns(cls) -> Dict[str, Any]:
        """Load conversation patterns with caching."""

        patterns_file = get_system_file("conversation_patterns.yaml")
        
        if not patterns_file.exists():
            raise FileNotFoundError(
                f"Conversation patterns file not found: {patterns_file}. "
                f"Copy conversation_patterns.yaml.example to conversation_patterns.yaml"
            )
        
        try:
            with open(patterns_file, 'r') as f:
                config = yaml.safe_load(f)
            
            if not config or "conversation_patterns" not in config:
                raise ValueError(
                    "Invalid conversation_patterns.yaml structure. "
                    "Expected root key 'conversation_patterns'"
                )
            
            logger.info(
                f"Loaded {len(config['conversation_patterns'])} conversation patterns"
            )
            return config["conversation_patterns"]
            
        except yaml.YAMLError as e:
            logger.error(f"Failed to parse conversation_patterns.yaml: {e}")
            raise
    
    @classmethod
    @lru_cache(maxsize=1)
    def load_prompts(cls) -> Dict[str, Any]:
        """Load orchestration prompts with caching."""
        
        prompts_file = get_system_file("orchestration_prompts.yaml")
        
        if not prompts_file.exists():
            raise FileNotFoundError(
                f"Orchestration prompts file not found: {prompts_file}. "
                f"Copy orchestration_prompts.yaml.example to orchestration_prompts.yaml"
            )
        
        try:
            with open(prompts_file, 'r') as f:
                config = yaml.safe_load(f)
            
            if not config or "orchestration_prompts" not in config:
                raise ValueError(
                    "Invalid orchestration_prompts.yaml structure. "
                    "Expected root key 'orchestration_prompts'"
                )
            
            logger.info(
                f"Loaded {len(config['orchestration_prompts'])} orchestration prompts"
            )
            return config["orchestration_prompts"]
            
        except yaml.YAMLError as e:
            logger.error(f"Failed to parse orchestration_prompts.yaml: {e}")
            raise
    
    @classmethod
    def get_pattern(cls, pattern_type: str) -> Dict[str, Any]:
        """Get specific conversation pattern."""
        
        patterns = cls.load_patterns()
        
        if pattern_type not in patterns:
            available = list(patterns.keys())
            raise ValueError(
                f"Unknown conversation pattern: {pattern_type}. "
                f"Available patterns: {available}"
            )
        
        return patterns[pattern_type]
    
    @classmethod
    def get_prompt(cls, prompt_key: str) -> Dict[str, Any]:
        """Get specific orchestration prompt."""
        
        prompts = cls.load_prompts()
        
        if prompt_key not in prompts:
            available = list(prompts.keys())
            raise ValueError(
                f"Unknown orchestration prompt: {prompt_key}. "
                f"Available prompts: {available}"
            )
        
        return prompts[prompt_key]
    
    @classmethod
    def validate_pattern_config(cls, pattern_config: Dict[str, Any]) -> bool:
        """Validate conversation pattern configuration."""
        
        required_fields = [
            "display_name", "description", "participants",
            "orchestration", "routing", "prompts", "settings"
        ]
        
        for field in required_fields:
            if field not in pattern_config:
                raise ValueError(
                    f"Missing required field in pattern config: {field}"
                )
        
        # Validate orchestration config
        orch_config = pattern_config["orchestration"]
        if "system_agent" not in orch_config:
            raise ValueError("Orchestration config missing 'system_agent'")
        
        # Validate participants config
        part_config = pattern_config["participants"]
        required_part_fields = ["min", "max", "allowed_types"]
        for field in required_part_fields:
            if field not in part_config:
                raise ValueError(
                    f"Participants config missing '{field}'"
                )
        
        return True
    
    @classmethod
    def validate_prompt_references(cls, pattern_config: Dict[str, Any]) -> bool:
        """Validate that all prompt references in a pattern exist."""
        
        prompts = cls.load_prompts()
        prompt_config = pattern_config.get("prompts", {})
        
        for prompt_key, prompt_ref in prompt_config.items():
            if prompt_ref not in prompts:
                raise ValueError(
                    f"Pattern references unknown prompt: {prompt_ref}"
                )
        
        return True


# Convenience functions for easy importing
def load_conversation_patterns() -> Dict[str, Any]:
    """Load all conversation patterns."""
    return ConversationConfigLoader.load_patterns()


def load_conversation_pattern(pattern_type: str) -> Dict[str, Any]:
    """Load specific conversation pattern."""
    return ConversationConfigLoader.get_pattern(pattern_type)


def load_orchestration_prompts() -> Dict[str, Any]:
    """Load all orchestration prompts."""
    return ConversationConfigLoader.load_prompts()


def load_orchestration_prompt(prompt_key: str) -> Dict[str, Any]:
    """Load specific orchestration prompt."""
    return ConversationConfigLoader.get_prompt(prompt_key)


def get_available_patterns() -> list[str]:
    """Get list of available conversation pattern types."""
    patterns = ConversationConfigLoader.load_patterns()
    return list(patterns.keys())


def get_pattern_description(pattern_type: str) -> str:
    """Get description of a specific conversation pattern."""
    pattern = ConversationConfigLoader.get_pattern(pattern_type)
    return pattern.get("description", "No description available")


def clear_pattern_cache() -> None:
    """Clear the pattern and prompt caches."""
    ConversationConfigLoader.load_patterns.cache_clear()
    ConversationConfigLoader.load_prompts.cache_clear()



