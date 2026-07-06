"""
Decision-Based Model Normalizer

This module provides a pure, side-effect-free approach to model normalization
with explicit decision tracking and structured validation.
"""

import re
import logging
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass

from .normalize_decision import (
    NormalizeDecision, Provider, Capability, 
    create_decision_id, create_timestamp,
    normalize_provider_string, normalize_capability_string
)

logger = logging.getLogger(__name__)

# Realtime model detection pattern
_REALTIME_HINT = re.compile(r"-(live(?:-preview)?|realtime)(?:-[\w\d]+)?$", re.IGNORECASE)

# HuggingFace host detection
HF_HOSTS = {"https://api-inference.huggingface.co", "https://huggingface.co"}

@dataclass
class NormalizeContext:
    """Context for normalization decisions."""
    provider: Provider
    capability: Capability
    requested_model: str
    kwargs: Dict[str, Any]
    ecosystem_id: int = 1
    agent_id: Optional[int] = None

class DecisionNormalizer:
    """
    Pure, side-effect-free model normalizer that produces explicit decisions.
    
    This separates validation from mutation, making the system more testable
    and debuggable.
    """
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
    
    def normalize(self, 
                 provider: str, 
                 capability: str, 
                 model: str, 
                 kwargs: Dict[str, Any],
                 ecosystem_id: int = 1,
                 agent_id: Optional[int] = None) -> NormalizeDecision:
        """
        Normalize a model request and return a structured decision.
        
        This is a pure function that does not mutate inputs.
        """
        # Normalize inputs to canonical enums
        provider_enum = normalize_provider_string(provider)
        capability_enum = normalize_capability_string(capability)
        
        # Create context
        context = NormalizeContext(
            provider=provider_enum,
            capability=capability_enum,
            requested_model=model,
            kwargs=kwargs.copy(),  # Don't mutate original
            ecosystem_id=ecosystem_id,
            agent_id=agent_id
        )
        
        # Apply normalization rules
        decision = self._apply_normalization_rules(context)
        
        # Log the decision
        decision.log_decision()
        
        return decision
    
    def _apply_normalization_rules(self, context: NormalizeContext) -> NormalizeDecision:
        """Apply all normalization rules and return decision."""
        actions = []
        warnings = []
        final_model = context.requested_model
        reason = None
        
        # Rule 1: Vertex AI API version normalization
        if context.provider == Provider.VERTEX_AI:
            api_version = context.kwargs.get("api_version", "").lower()
            if not api_version or api_version == "v1beta":
                context.kwargs["api_version"] = "v1"
                actions.append("set_api_version_v1")
                if api_version == "v1beta":
                    warnings.append("Upgraded from deprecated v1beta to v1 API")
        
        # Rule 2: Vertex AI location/project validation
        if context.provider == Provider.VERTEX_AI:
            location = context.kwargs.get("location") or context.kwargs.get("vertex_location")
            project = context.kwargs.get("project") or context.kwargs.get("vertex_project")
            
            if not location:
                warnings.append("Vertex AI location not specified - may cause 404 errors")
            if not project:
                warnings.append("Vertex AI project not specified - may cause 404 errors")
        
        # Rule 3: Gemini realtime model handling
        if (context.provider in [Provider.VERTEX_AI, Provider.GEMINI] or 
            "gemini" in context.requested_model.lower()):
            
            is_realtime_model = bool(_REALTIME_HINT.search(context.requested_model))
            wants_realtime = context.capability == Capability.REALTIME
            
            if is_realtime_model and not wants_realtime:
                # Strip realtime suffix for text generation
                stripped_model = _REALTIME_HINT.sub("", context.requested_model)
                if stripped_model != context.requested_model:
                    final_model = stripped_model
                    actions.append("strip_realtime_suffix")
                    reason = f"Realtime SKU '{context.requested_model}' not valid for {context.capability.value}; using '{stripped_model}'"
            elif not is_realtime_model and wants_realtime:
                # Error: trying to use non-realtime model for realtime capability
                warnings.append(f"Model '{context.requested_model}' is not a realtime model but capability is {context.capability.value}")
        
        # Rule 4: HuggingFace prefix normalization
        if self._looks_like_huggingface(context):
            if not final_model.startswith("huggingface/"):
                final_model = f"huggingface/{final_model}"
                actions.append("add_hf_prefix")
                reason = "Added HuggingFace prefix for LiteLLM compatibility"
        
        # Rule 5: Model name validation
        if not final_model or not final_model.strip():
            warnings.append("Empty model name provided")
        elif final_model != final_model.strip():
            final_model = final_model.strip()
            actions.append("trim_whitespace")
            warnings.append("Model name had leading/trailing whitespace")
        
        # Ensure we always have at least one action (even if it's "no_change")
        if not actions:
            actions.append("no_change")
        
        # Create decision
        return NormalizeDecision(
            provider=context.provider.value,
            capability=context.capability.value,
            requested_model=context.requested_model,
            final_model=final_model,
            actions=actions,
            reason=reason,
            warnings=warnings,
            decision_id=create_decision_id(),
            timestamp=create_timestamp(),
            metadata={
                "ecosystem_id": context.ecosystem_id,
                "agent_id": context.agent_id,
                "original_kwargs_keys": list(context.kwargs.keys())
            }
        )
    
    def _looks_like_huggingface(self, context: NormalizeContext) -> bool:
        """Check if this looks like a HuggingFace request."""
        provider = (context.kwargs.get("provider") or 
                   context.kwargs.get("custom_llm_provider") or "").lower()
        
        if provider in {"huggingface", "hf"}:
            return True
        
        base_url = (context.kwargs.get("base_url") or "").lower()
        return any(host in base_url for host in HF_HOSTS)
    
    def apply_decision(self, decision: NormalizeDecision, kwargs: Dict[str, Any]) -> None:
        """
        Apply a normalization decision to kwargs.
        
        This is the only mutation point in the system.
        """
        # Apply model change
        kwargs["model"] = decision.final_model
        
        # Apply any other changes that were made during normalization
        # (This would be expanded based on what rules modify kwargs)
        
        # Log the application
        self.logger.info("Applied normalization decision %s to kwargs", decision.decision_id)

def normalize_model_request(provider: str, 
                          capability: str, 
                          model: str, 
                          kwargs: Dict[str, Any],
                          ecosystem_id: int = 1,
                          agent_id: Optional[int] = None) -> Tuple[NormalizeDecision, Dict[str, Any]]:
    """
    Convenience function for one-shot normalization.
    
    Returns:
        Tuple of (decision, modified_kwargs)
    """
    normalizer = DecisionNormalizer()
    decision = normalizer.normalize(provider, capability, model, kwargs, ecosystem_id, agent_id)
    
    # Apply the decision to a copy of kwargs
    modified_kwargs = kwargs.copy()
    normalizer.apply_decision(decision, modified_kwargs)
    
    return decision, modified_kwargs
