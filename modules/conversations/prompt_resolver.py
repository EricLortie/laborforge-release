"""
Dynamic prompt resolution for multi-agent conversations.

Resolves orchestration prompts with:
- Ecosystem-specific customization
- Variable substitution
- Cascading configuration hierarchy

NO HARDCODED PROMPTS - all come from configuration files.
"""

import logging
import re
from typing import Dict, Any, Optional
from modules.cascading_config import CascadingConfigManager
from modules.conversations.config_loader import load_orchestration_prompt

logger = logging.getLogger(__name__)


class OrchestrationPromptResolver:
    """
    Resolves orchestration prompts with ecosystem-specific customization.
    
    Resolution hierarchy:
    1. Ecosystem custom prompt override
    2. System prompt from orchestration_prompts.yaml
    3. Runtime variable substitution
    
    NO HARDCODED PROMPTS - all come from configuration.
    """
    
    def __init__(self, ecosystem_id: int, db=None):
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(db)
    
    def resolve_prompt(
        self,
        prompt_key: str,
        variables: Dict[str, Any]
    ) -> str:
        """
        Resolve prompt with ecosystem customization and variable substitution.
        
        Args:
            prompt_key: Key from orchestration_prompts.yaml
            variables: Runtime variables to substitute
        
        Returns:
            Fully resolved prompt string
        """
        
        # 1. Check for ecosystem override
        ecosystem_override = self.config_manager.get_setting(
            self.ecosystem_id,
            f"orchestration_prompts.{prompt_key}"
        )
        
        if ecosystem_override and "custom_prompt" in ecosystem_override:
            logger.info(
                f"Using ecosystem override for prompt: {prompt_key} "
                f"in ecosystem {self.ecosystem_id}"
            )
            base_prompt = ecosystem_override["custom_prompt"]
            variable_overrides = ecosystem_override.get("variables", {})
        else:
            # 2. Load from system configuration
            logger.debug(f"Loading system prompt: {prompt_key}")
            try:
                prompt_config = load_orchestration_prompt(prompt_key)
                base_prompt = prompt_config["base_prompt"]
                variable_overrides = {}
            except Exception as e:
                logger.error(f"Failed to load prompt '{prompt_key}': {e}")
                raise
        
        # 3. Merge variables (ecosystem overrides + runtime)
        final_variables = {**variables, **variable_overrides}
        
        # 4. Substitute variables
        resolved_prompt = self._substitute_variables(base_prompt, final_variables)
        
        logger.debug(
            f"Resolved prompt '{prompt_key}' with {len(final_variables)} variables"
        )
        
        return resolved_prompt
    
    def _substitute_variables(
        self,
        template: str,
        variables: Dict[str, Any]
    ) -> str:
        """
        Substitute {{variable}} placeholders in template.
        
        Handles missing variables gracefully by leaving placeholder.
        """
        
        result = template
        
        # Find all {{variable}} patterns
        pattern = r'\{\{(\w+)\}\}'
        matches = re.findall(pattern, template)
        
        for var_name in matches:
            placeholder = f"{{{{{var_name}}}}}"
            
            if var_name in variables:
                value = variables[var_name]
                # Convert to string, handling various types
                if isinstance(value, (list, dict)):
                    import json
                    value_str = json.dumps(value, indent=2)
                else:
                    value_str = str(value)
                
                result = result.replace(placeholder, value_str)
            else:
                logger.warning(
                    f"Variable '{var_name}' not provided for prompt substitution. "
                    f"Placeholder will remain in prompt."
                )
                # Leave placeholder so it's obvious something is missing
        
        return result
    
    def get_available_variables(self, prompt_key: str) -> list:
        """Get list of variables expected by a prompt."""
        
        try:
            prompt_config = load_orchestration_prompt(prompt_key)
            return prompt_config.get("variables", [])
        except Exception as e:
            logger.error(f"Error loading prompt variables: {e}")
            return []
    
    def validate_variables(
        self,
        prompt_key: str,
        provided_variables: Dict[str, Any]
    ) -> tuple[bool, list]:
        """
        Validate that all required variables are provided.
        
        Returns:
            (is_valid, missing_variables)
        """
        
        expected_vars = self.get_available_variables(prompt_key)
        provided_vars = set(provided_variables.keys())
        expected_set = set(expected_vars)
        
        missing = expected_set - provided_vars
        
        if missing:
            logger.warning(
                f"Prompt '{prompt_key}' missing variables: {missing}"
            )
            return False, list(missing)
        
        return True, []



