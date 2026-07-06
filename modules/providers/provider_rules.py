"""
Provider Rules Configuration

This module defines provider-specific normalization rules and templates
for converting native model names to LiteLLM-compatible format.

Inspired by UMR (Unified Model Reference) concepts:
- Rule-based normalization instead of hardcoded if/else logic
- Declarative provider configuration
- Extensible and maintainable approach
"""

from typing import Dict, List, Any
import re
import logging

logger = logging.getLogger(__name__)

# Provider-specific normalization rules and templates
PROVIDER_RULES = {
    "huggingface": {
        "normalize_rules": [],  # No normalization - preserve organization part (e.g., "openai/gpt-oss-20b")
        "litellm_template": "huggingface/{model_id}",
        "description": "Preserves organization/model format for HuggingFace models"
    },
    "gemini": {
        "normalize_rules": [
            {"action": "strip_prefix", "prefix": "models/"}
        ],
        "litellm_template": "gemini/{model_id}",
        "description": "Strips Google's 'models/' prefix from model names"
    },
    "ollama": {
        "normalize_rules": [],  # No normalization needed - just model name
        "litellm_template": "ollama/{model_id}",
        "description": "Uses model name as-is"
    },
    "openai": {
        "normalize_rules": [],  # No normalization needed
        "litellm_template": "openai/{model_id}",
        "description": "Uses model name as-is"
    },
    "anthropic": {
        "normalize_rules": [],  # No normalization needed
        "litellm_template": "anthropic/{model_id}",
        "description": "Uses model name as-is"
    },
    "mistral": {
        "normalize_rules": [],  # No normalization needed
        "litellm_template": "mistral/{model_id}",
        "description": "Uses model name as-is"
    },
    "openrouter": {
        "normalize_rules": [],  # No normalization needed
        "litellm_template": "openrouter/{model_id}",
        "description": "Uses model name as-is"
    }
}

class ProviderRuleEngine:
    """Rule-based engine for normalizing model names per provider requirements."""
    
    def __init__(self):
        self.rules = PROVIDER_RULES
    
    def get_provider_rules(self, provider: str) -> Dict[str, Any]:
        """Get normalization rules for a specific provider."""
        return self.rules.get(provider, {
            "normalize_rules": [],
            "litellm_template": f"{provider}/{{model_id}}",
            "description": "Default rule - no normalization"
        })
    
    def normalize_model_id(self, model_id: str, rules: List[Dict[str, Any]]) -> str:
        """
        Apply normalization rules to a model ID.
        
        Args:
            model_id: The original model ID
            rules: List of normalization rules to apply
            
        Returns:
            Normalized model ID
        """
        if not rules:
            return model_id
            
        result = model_id
        logger.debug("🔍 NORMALIZATION: Starting with '%s'", model_id)
        
        for rule in rules:
            action = rule.get("action")
            logger.debug("🔍 NORMALIZATION: Applying rule '%s' to '%s'", action, result)
            
            if action == "strip_prefix":
                prefix = rule.get("prefix", "")
                if prefix and result.startswith(prefix):
                    result = result[len(prefix):]
                    logger.debug("🔍 NORMALIZATION: Stripped prefix '%s' -> '%s'", prefix, result)
                    
            elif action == "strip_suffix":
                suffix = rule.get("suffix", "")
                if suffix and result.endswith(suffix):
                    result = result[:-len(suffix)]
                    logger.debug("🔍 NORMALIZATION: Stripped suffix '%s' -> '%s'", suffix, result)
                    
            elif action == "replace_regex":
                pattern = rule.get("pattern")
                replacement = rule.get("replacement", "")
                if pattern:
                    old_result = result
                    result = re.sub(pattern, replacement, result)
                    if old_result != result:
                        logger.debug("🔍 NORMALIZATION: Regex '%s' -> '%s'", pattern, result)
                        
            elif action == "lowercase":
                result = result.lower()
                logger.debug("🔍 NORMALIZATION: Lowercased -> '%s'", result)
                
            elif action == "uppercase":
                result = result.upper()
                logger.debug("🔍 NORMALIZATION: Uppercased -> '%s'", result)
                
            else:
                logger.warning("🔍 NORMALIZATION: Unknown action '%s' in rule: %s", action, rule)
        
        logger.debug("🔍 NORMALIZATION: Final result '%s'", result)
        return result
    
    def resolve_model_name(self, provider: str, model_id: str) -> str:
        """
        Resolve a model name to LiteLLM format using provider rules.
        
        Args:
            provider: The provider name (e.g., 'huggingface', 'gemini')
            model_id: The native model ID
            
        Returns:
            LiteLLM-compatible model name
        """
        rules = self.get_provider_rules(provider)
        normalize_rules = rules.get("normalize_rules", [])
        template = rules.get("litellm_template", f"{provider}/{{model_id}}")
        
        # Apply normalization rules
        normalized_id = self.normalize_model_id(model_id, normalize_rules)
        
        # Apply template
        litellm_model = template.format(model_id=normalized_id)
        
        logger.info("🔍 RULE RESOLUTION: %s/%s -> %s", provider, model_id, litellm_model)
        return litellm_model
    
    def add_provider_rule(self, provider: str, rule_config: Dict[str, Any]) -> None:
        """Add or update rules for a provider."""
        self.rules[provider] = rule_config
        logger.info("🔍 RULE UPDATE: Added rules for provider '%s'", provider)
    
    def list_providers(self) -> List[str]:
        """List all configured providers."""
        return list(self.rules.keys())
    
    def get_provider_info(self, provider: str) -> Dict[str, Any]:
        """Get detailed information about a provider's rules."""
        rules = self.get_provider_rules(provider)
        return {
            "provider": provider,
            "rules": rules,
            "normalize_rules_count": len(rules.get("normalize_rules", [])),
            "template": rules.get("litellm_template", f"{provider}/{{model_id}}")
        }

# Global rule engine instance
rule_engine = ProviderRuleEngine()

def get_rule_engine() -> ProviderRuleEngine:
    """Get the global rule engine instance."""
    return rule_engine

def resolve_model_name(provider: str, model_id: str) -> str:
    """Convenience function to resolve a model name using the global rule engine."""
    return rule_engine.resolve_model_name(provider, model_id)
