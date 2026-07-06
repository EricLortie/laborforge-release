"""
Model Capability Validator

Validates that models support required capabilities before use.
Prevents runtime errors when a model doesn't support expected features.

This module is a THIN WRAPPER around existing capability systems:
- capability_data.CapabilityDataManager - for capability lookup
- capability_detector.CapabilityDetector - for alias normalization  
- model_metadata - for database queries

It adds:
- Validation result structure (warnings, missing, sources)
- API endpoint support for frontend validation
- Agent-context validation (tools requirement detection)

IMPORTANT: Do NOT duplicate capability detection logic here.
Use the existing systems and add only validation-specific functionality.
"""

import logging
from typing import Dict, Any, Optional, List, Set
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Import existing capability systems - don't duplicate their logic
from .capability_detector import CapabilityDetector


def normalize_capability(capability: str) -> str:
    """
    Normalize a capability name using existing CapabilityDetector.
    
    This delegates to the existing alias system rather than duplicating it.
    """
    return CapabilityDetector.standardize_capability_name(capability)


# Map standard capability names to database field names
# This is the ONLY mapping we maintain - for DB lookups
DB_CAPABILITY_FIELDS = {
    "function_calling": "supports_function_calling",
    "tools": "supports_function_calling",  # alias
    "streaming": "supports_streaming",
    "vision": "supports_vision", 
    "audio_input": "supports_audio_input",
    "audio_output": "supports_audio_output",
    "image_generation": "supports_image_generation",
    "code_execution": "supports_code_execution",
}


@dataclass
class CapabilityValidationResult:
    """
    Result of a capability validation check.
    
    This is the NEW functionality this module provides - a structured
    validation result that the frontend can use for user feedback.
    """
    is_valid: bool
    model: str
    provider: str
    required_capabilities: List[str]
    missing_capabilities: List[str]
    warnings: List[str]
    source: str  # "capability_manager", "database", "litellm", "fallback"
    detected_capabilities: Set[str] = field(default_factory=set)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "model": self.model,
            "provider": self.provider,
            "required_capabilities": self.required_capabilities,
            "missing_capabilities": self.missing_capabilities,
            "warnings": self.warnings,
            "source": self.source,
            "detected_capabilities": list(self.detected_capabilities),
        }


def normalize_capabilities(capabilities: List[str]) -> List[str]:
    """Normalize a list of capability names using existing CapabilityDetector."""
    normalized = set()
    for cap in capabilities:
        normalized.add(normalize_capability(cap))
    return list(normalized)


def validate_model_capabilities(
    db: Session,
    provider: str,
    model: str,
    required_capabilities: List[str],
    ecosystem_id: Optional[int] = None,
    use_realtime: bool = False,
) -> CapabilityValidationResult:
    """
    Validate that a model supports all required capabilities.
    
    DELEGATES TO EXISTING SYSTEMS:
    1. CapabilityDataManager.get_model_capabilities() - hybrid detection
    2. model_metadata.supports_function_calling() - DB lookup
    3. Database ProviderModel - for staleness checks
    
    Args:
        db: Database session
        provider: Provider name (e.g., "openrouter", "openai")
        model: Model name (e.g., "openai/gpt-5-chat", "gpt-4o")
        required_capabilities: List of required capabilities
        ecosystem_id: Optional ecosystem ID for provider config lookup
        use_realtime: If True, query provider API directly (slower but accurate)
    
    Returns:
        CapabilityValidationResult with validation status
    """
    from .capability_data import get_capability_manager
    
    warnings = []
    detected_capabilities: Set[str] = set()
    
    # Normalize capability names using existing system
    normalized_required = normalize_capabilities(required_capabilities)
    
    # Use existing CapabilityDataManager for the actual capability lookup
    try:
        cap_manager = get_capability_manager()
        cap_info = cap_manager.get_model_capabilities(
            provider=provider,
            model_name=model,
            provider_api_data=None  # Let it use its own detection
        )
        
        # Extract detected capabilities from the result
        if cap_info.supports_function_calling:
            detected_capabilities.add("function_calling")
            detected_capabilities.add("tools")  # alias
        if cap_info.supports_streaming:
            detected_capabilities.add("streaming")
        if cap_info.supports_vision:
            detected_capabilities.add("vision")
        if cap_info.supports_audio:
            detected_capabilities.add("audio_input")
            detected_capabilities.add("audio_output")
        
        source = cap_info.source  # "curated", "provider_api", "agent_research"
        
    except Exception as e:
        logger.warning(f"CapabilityDataManager failed for {provider}/{model}: {e}")
        # Fall back to direct database check
        source = "database_fallback"
        result = _validate_with_database_direct(db, provider, model, normalized_required)
        if result:
            return result
        # Ultimate fallback
        return _validate_with_litellm(provider, model, normalized_required)
    
    # Check for missing capabilities
    missing = []
    for cap in normalized_required:
        # Normalize the required capability for comparison
        normalized_cap = normalize_capability(cap)
        if normalized_cap not in detected_capabilities:
            missing.append(cap)
            logger.debug(f"Model {provider}/{model} missing capability: {cap}")
    
    # Add staleness warning from database record
    _add_staleness_warnings(db, provider, model, warnings)
    
    return CapabilityValidationResult(
        is_valid=len(missing) == 0,
        model=model,
        provider=provider,
        required_capabilities=normalized_required,
        missing_capabilities=missing,
        warnings=warnings,
        source=f"capability_manager:{source}",
        detected_capabilities=detected_capabilities,
    )


def _validate_with_database_direct(
    db: Session,
    provider: str,
    model: str,
    required_capabilities: List[str],
) -> Optional[CapabilityValidationResult]:
    """
    Direct database validation - fallback when CapabilityDataManager fails.
    
    Uses existing model_metadata helpers.
    """
    from .model_metadata import get_model_by_provider_and_name
    
    model_record = get_model_by_provider_and_name(db, provider, model)
    
    if not model_record:
        logger.debug(f"Model {provider}/{model} not in database")
        return None
    
    warnings = []
    detected: Set[str] = set()
    
    # Extract capabilities from database record
    for standard_cap, db_field in DB_CAPABILITY_FIELDS.items():
        if getattr(model_record, db_field, False):
            detected.add(standard_cap)
    
    # Check for missing capabilities
    missing = []
    for cap in required_capabilities:
        normalized = normalize_capability(cap)
        if normalized not in detected:
            missing.append(cap)
    
    # Add warnings
    if getattr(model_record, 'is_deprecated', False):
        warnings.append(f"Model {model} is deprecated")
    
    _add_staleness_warnings(db, provider, model, warnings, model_record)
    
    return CapabilityValidationResult(
        is_valid=len(missing) == 0,
        model=model,
        provider=provider,
        required_capabilities=required_capabilities,
        missing_capabilities=missing,
        warnings=warnings,
        source="database",
        detected_capabilities=detected,
    )


def _add_staleness_warnings(
    db: Session,
    provider: str,
    model: str,
    warnings: List[str],
    model_record: Any = None,
):
    """Add warnings if capability data is stale."""
    if model_record is None:
        from .model_metadata import get_model_by_provider_and_name
        model_record = get_model_by_provider_and_name(db, provider, model)
    
    if model_record and hasattr(model_record, 'updated_at') and model_record.updated_at:
        try:
            updated_at = model_record.updated_at
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - updated_at
            if age > timedelta(days=30):
                warnings.append(
                    f"Capability data is {age.days} days old - may be inaccurate"
                )
        except Exception as e:
            logger.debug(f"Could not check data staleness: {e}")


def validate_model_for_agent(
    db: Session,
    provider: str,
    model: str,
    has_tools: bool = False,
    tool_count: int = 0,
    ecosystem_id: Optional[int] = None,
    use_realtime: bool = False,
) -> CapabilityValidationResult:
    """
    Validate a model is suitable for an agent's configuration.
    
    This is the MAIN ENTRY POINT for agent model validation.
    Automatically determines required capabilities based on agent config.
    
    Args:
        db: Database session
        provider: Provider name
        model: Model name
        has_tools: Whether agent has tools enabled
        tool_count: Number of tools assigned to agent
        ecosystem_id: Optional ecosystem ID for real-time validation
        use_realtime: If True, query provider API directly
    
    Returns:
        CapabilityValidationResult
    """
    required = []
    
    # If agent has tools, model must support function calling
    if has_tools or tool_count > 0:
        required.append("function_calling")  # Use canonical name
    
    return validate_model_capabilities(
        db, provider, model, required, 
        ecosystem_id=ecosystem_id,
        use_realtime=use_realtime
    )


def _validate_with_litellm(
    provider: str,
    model: str,
    required_capabilities: List[str]
) -> CapabilityValidationResult:
    """
    Fallback validation using LiteLLM's model info.
    
    This is the LAST RESORT when:
    - CapabilityDataManager fails
    - Model not in database
    """
    missing = []
    warnings = ["Using LiteLLM fallback - model not in local systems"]
    source = "litellm"
    detected: Set[str] = set()
    
    try:
        import litellm
        
        litellm_model = f"{provider}/{model}"
        
        try:
            model_info = litellm.get_model_info(litellm_model)
            
            if model_info.get("supports_function_calling"):
                detected.add("function_calling")
                detected.add("tools")
            if model_info.get("supports_vision"):
                detected.add("vision")
            if model_info.get("supports_streaming", True):
                detected.add("streaming")
            
            # Check for missing (only critical capabilities)
            for cap in required_capabilities:
                normalized = normalize_capability(cap)
                if normalized not in detected and normalized in ("function_calling", "tools", "vision"):
                    missing.append(cap)
                    
        except Exception as e:
            logger.debug(f"LiteLLM lookup failed for {litellm_model}: {e}")
            warnings.append("Model not in LiteLLM - using optimistic fallback")
            source = "fallback"
            
    except ImportError:
        source = "fallback"
        warnings.append("LiteLLM not available - using optimistic fallback")
    
    return CapabilityValidationResult(
        is_valid=len(missing) == 0,
        model=model,
        provider=provider,
        required_capabilities=required_capabilities,
        missing_capabilities=missing,
        warnings=warnings,
        source=source,
        detected_capabilities=detected,
    )


def get_model_capabilities_summary(
    db: Session,
    provider: str,
    model: str,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Get a summary of all capabilities for a model.
    
    Uses existing CapabilityDataManager for capability lookup,
    adds DB metadata for staleness/deprecation info.
    
    Returns a dict suitable for UI display.
    """
    from .capability_data import get_capability_manager
    from .model_metadata import get_model_by_provider_and_name
    
    result = {
        "found": False,
        "provider": provider,
        "model": model,
        "display_name": model,
        "capabilities": {},
        "context_window": None,
        "is_deprecated": False,
        "last_updated": None,
        "source": "not_found",
    }
    
    # Use existing CapabilityDataManager
    try:
        cap_manager = get_capability_manager()
        cap_info = cap_manager.get_model_capabilities(
            provider=provider,
            model_name=model,
            provider_api_data=None
        )
        
        result.update({
            "found": True,
            "capabilities": {
                "function_calling": cap_info.supports_function_calling,
                "tools": cap_info.supports_function_calling,  # alias
                "streaming": cap_info.supports_streaming,
                "vision": cap_info.supports_vision,
                "audio": cap_info.supports_audio,
            },
            "context_window": cap_info.context_window,
            "source": cap_info.source,
        })
    except Exception as e:
        logger.debug(f"CapabilityDataManager failed for {provider}/{model}: {e}")
    
    # Enrich with DB metadata (deprecation, timestamps)
    model_record = get_model_by_provider_and_name(db, provider, model)
    if model_record:
        result["found"] = True
        result["display_name"] = getattr(model_record, 'display_name', None) or model
        result["is_deprecated"] = getattr(model_record, 'is_deprecated', False) or False
        result["last_updated"] = (
            model_record.updated_at.isoformat() 
            if hasattr(model_record, 'updated_at') and model_record.updated_at 
            else None
        )
        # Override context_window from DB if available
        if hasattr(model_record, 'context_window') and model_record.context_window:
            result["context_window"] = model_record.context_window
        # Add DB capability fields if not already populated
        if not result["capabilities"]:
            result["capabilities"] = {
                "function_calling": getattr(model_record, 'supports_function_calling', False),
                "tools": getattr(model_record, 'supports_function_calling', False),
                "streaming": getattr(model_record, 'supports_streaming', False),
                "vision": getattr(model_record, 'supports_vision', False),
                "audio_input": getattr(model_record, 'supports_audio_input', False),
                "audio_output": getattr(model_record, 'supports_audio_output', False),
                "image_generation": getattr(model_record, 'supports_image_generation', False),
            }
            result["source"] = "database"
    
    return result

