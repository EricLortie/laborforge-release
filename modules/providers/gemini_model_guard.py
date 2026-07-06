"""
Gemini Model Guard with Decision-Based Normalization

This module provides Gemini-specific model normalization with explicit
decision tracking and structured validation.
"""

import logging
import re
from typing import Dict, Optional, Tuple

from .normalize_decision import (
    NormalizeDecision, Provider, Capability,
    create_decision_id, create_timestamp,
    normalize_provider_string, normalize_capability_string
)

log = logging.getLogger(__name__)

# Suffixes that imply "realtime/live" SKUs. No model hardcoding; pattern-only.
_REALTIME_HINT = re.compile(r"-(live(?:-preview)?|realtime)(?:-[\w\d]+)?$", re.IGNORECASE)

def _is_vertex(provider: Optional[str]) -> bool:
    p = (provider or "").lower()
    return p in {"vertex_ai", "vertex", "google_vertex_ai", "google-vertex-ai", "vertex_ai_gemini"}

def _wants_realtime(capability: Optional[str], kwargs: Dict) -> bool:
    """
    Decide if the caller intends realtime. Treat 'streaming' here as normal streaming tokens,
    NOT realtime. True realtime usually has explicit flags or a distinct agent mode.
    Expose a knob via kwargs: `realtime=True` if you add it upstream.
    """
    if kwargs.get("realtime") is True:
        return True
    cap = (capability or "").lower()
    return cap in {"realtime", "audio_realtime", "vision_realtime"}

def _strip_realtime_suffix(model: str) -> Tuple[str, bool]:
    """
    Remove only the '-live'/'-live-preview'/'-realtime' suffix (and any trailing flavor),
    keeping the rest of the model family intact. Returns (new_model, changed?)
    """
    new_model = _REALTIME_HINT.sub("", model)
    return new_model, (new_model != model)

def normalize_gemini_model_decision(
    *,
    provider: str,
    requested_model: str,
    capability: str,
    allow_fallback: bool,
    kwargs: Dict,
    ecosystem_id: int = 1,
    agent_id: Optional[int] = None
) -> NormalizeDecision:
    """
    Normalize Gemini model with explicit decision tracking.
    
    Returns a NormalizeDecision object instead of mutating kwargs.
    """
    # Normalize inputs to canonical enums
    provider_enum = normalize_provider_string(provider)
    capability_enum = normalize_capability_string(capability)
    
    actions = []
    warnings = []
    final_model = requested_model
    reason = None
    
    # Only apply Gemini-specific logic for Gemini providers
    if not _is_vertex(provider) and provider_enum not in [Provider.VERTEX_AI, Provider.GEMINI]:
        # Non-Gemini provider, pass through unchanged
        return NormalizeDecision(
            provider=provider_enum.value,
            capability=capability_enum.value,
            requested_model=requested_model,
            final_model=final_model,
            actions=actions,
            reason=reason,
            warnings=warnings,
            decision_id=create_decision_id(),
            timestamp=create_timestamp(),
            metadata={
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
                "gemini_specific": False
            }
        )
    
    # Rule 1: Vertex AI API version normalization
    if provider_enum == Provider.VERTEX_AI:
        api_version = kwargs.get("api_version", "").lower()
        if not api_version or api_version == "v1beta":
            actions.append("set_api_version_v1")
            if api_version == "v1beta":
                warnings.append("Upgraded from deprecated v1beta to v1 API")
    
    # Rule 2: Vertex AI location/project validation
    if provider_enum == Provider.VERTEX_AI:
        location = kwargs.get("location") or kwargs.get("vertex_location")
        project = kwargs.get("project") or kwargs.get("vertex_project")
        
        if not location:
            warnings.append("Vertex AI location not specified - may cause 404 errors")
        if not project:
            warnings.append("Vertex AI project not specified - may cause 404 errors")
    
    # Rule 3: Gemini realtime model handling
    is_realtime_model = bool(_REALTIME_HINT.search(requested_model))
    wants_rt = capability_enum == Capability.REALTIME
    
    if is_realtime_model and not wants_rt:
        # Using a realtime SKU with a non-realtime path (generateContent). Prevent 404.
        if allow_fallback:
            fallback, changed = _strip_realtime_suffix(requested_model)
            if changed:
                final_model = fallback
                actions.append("strip_realtime_suffix")
                reason = f"Realtime SKU '{requested_model}' not valid for {capability_enum.value}; using '{fallback}'"
        else:
            # No fallback? Then raise a clear error *before* the network call.
            raise ValueError(
                f"Model '{requested_model}' is a realtime/live SKU and is not supported by the non-realtime "
                f"generateContent path. Switch to a realtime capability or enable fallback."
            )
    elif not is_realtime_model and wants_rt:
        # Error: trying to use non-realtime model for realtime capability
        warnings.append(f"Model '{requested_model}' is not a realtime model but capability is {capability_enum.value}")
    
    # Ensure we always have at least one action
    if not actions:
        actions.append("no_change")
    
    return NormalizeDecision(
        provider=provider_enum.value,
        capability=capability_enum.value,
        requested_model=requested_model,
        final_model=final_model,
        actions=actions,
        reason=reason,
        warnings=warnings,
        decision_id=create_decision_id(),
        timestamp=create_timestamp(),
        metadata={
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "gemini_specific": True,
            "is_realtime_model": is_realtime_model,
            "wants_realtime": wants_rt
        }
    )

def normalize_gemini_model(
    *,
    provider: Optional[str],
    requested_model: str,
    capability: Optional[str],
    allow_fallback: bool,
    kwargs: Dict,
) -> Tuple[str, Optional[str]]:
    """
    Legacy function for backward compatibility.
    
    Returns (final_model, reason). Mutates kwargs for version when Vertex.
    """
    decision = normalize_gemini_model_decision(
        provider=provider or "gemini",
        requested_model=requested_model,
        capability=capability or "text_generation",
        allow_fallback=allow_fallback,
        kwargs=kwargs
    )
    
    # Apply API version changes to kwargs (legacy behavior)
    if decision.was_changed() and "set_api_version_v1" in decision.actions:
        kwargs["api_version"] = "v1"
    
    return decision.final_model, decision.reason
