"""
Artifact Registry for Structured Output Versioning

This module provides a centralized registry for all artifact types and versions,
enabling schema evolution without breaking old messages stored in the database.

Architecture:
- Registry maps {display_type}:{version} → Pydantic model
- Validates artifacts against correct schema version
- Provides type-safe loading and validation
- Enables migration paths for schema evolution

Usage:
    from modules.conversations.artifact_registry import load_artifact, ARTIFACT_REGISTRY
    
    # Load and validate an artifact
    artifact_data = {"display_type": "table", "version": "1.0", ...}
    artifact = load_artifact(artifact_data)
    
    # Check supported types
    supported = get_supported_artifact_types()
"""

from __future__ import annotations

from typing import Dict, Type, Union, List, Optional
from pydantic import BaseModel, ValidationError
import logging

from modules.conversations.response_schemas import (
    AgentResponseArtifact,
    TableArtifact,
    ChartArtifact,
    CodeArtifact,
    CardListArtifact,
    ToolOutputArtifact,
    SystemStatusArtifact,
    SummaryUpdateArtifact,
    DisplayType,
)

logger = logging.getLogger(__name__)


# ============================================================================
# ERROR TYPES
# ============================================================================

class ArtifactRegistryError(Exception):
    """Base exception for artifact registry errors"""
    pass


class ArtifactUnsupportedError(ArtifactRegistryError):
    """Raised when artifact type/version is not supported"""
    def __init__(self, display_type: str, version: str):
        self.display_type = display_type
        self.version = version
        super().__init__(f"ARTIFACT_UNSUPPORTED:{display_type}:{version}")


class ArtifactValidationError(ArtifactRegistryError):
    """Raised when artifact fails validation"""
    def __init__(self, display_type: str, version: str, errors: list):
        self.display_type = display_type
        self.version = version
        self.errors = errors
        super().__init__(f"STRUCTURE_INVALID:{display_type}:{version} - {errors}")


# ============================================================================
# ARTIFACT REGISTRY
# ============================================================================

# Registry structure: {display_type: {version: PydanticModel}}
ARTIFACT_REGISTRY: Dict[str, Dict[str, Type[BaseModel]]] = {
    # TABLE artifacts
    "table": {
        "1.0": TableArtifact,
    },
    
    # CHART artifacts
    "chart": {
        "1.0": ChartArtifact,
    },
    
    # CODE artifacts
    "code": {
        "1.0": CodeArtifact,
    },
    
    # CARD_LIST artifacts
    "card_list": {
        "1.0": CardListArtifact,
    },
    
    # TOOL_OUTPUT artifacts
    "tool_output": {
        "1.0": ToolOutputArtifact,
    },
    
    # SYSTEM_STATUS artifacts
    "system_status": {
        "1.0": SystemStatusArtifact,
    },

    # SUMMARY_UPDATE artifacts
    "summary_update": {
        "1.0": SummaryUpdateArtifact,
    },

    # Contextual artifact types (Curator)
    "definition": {
        "1.0": AgentResponseArtifact,
    },
    "content_link": {
        "1.0": AgentResponseArtifact,
    },
    "reference": {
        "1.0": AgentResponseArtifact,
    },
    "keyword_match": {
        "1.0": AgentResponseArtifact,
    },
    "related_topic": {
        "1.0": AgentResponseArtifact,
    },
    
    # Future artifact types can be added here as they're implemented
    # Example:
    # "video": {
    #     "1.0": VideoArtifactV1,
    #     "1.1": VideoArtifactV1_1,  # Schema evolution example
    # },
}


# ============================================================================
# REGISTRY OPERATIONS
# ============================================================================

def load_artifact(payload: dict) -> BaseModel:
    """
    Load and validate an artifact against its registered schema.
    
    This function looks up the appropriate Pydantic model based on display_type
    and version, then validates the payload against that schema.
    
    Args:
        payload: Raw artifact dict with display_type and version fields
        
    Returns:
        Validated Pydantic model instance
        
    Raises:
        ArtifactUnsupportedError: If display_type or version not in registry
        ArtifactValidationError: If payload fails validation
        
    Example:
        >>> artifact_data = {
        ...     "artifact_id": "test-1",
        ...     "display_type": "table",
        ...     "version": "1.0",
        ...     "title": "Test",
        ...     "data": {"headers": ["A"], "rows": [["1"]]}
        ... }
        >>> artifact = load_artifact(artifact_data)
        >>> assert isinstance(artifact, TableArtifact)
    """
    display_type = payload.get("display_type")
    version = payload.get("version", "1.0")  # Default to 1.0 for backward compat
    
    # Look up model class in registry
    try:
        model_class = ARTIFACT_REGISTRY[display_type][version]
    except KeyError:
        logger.error(
            f"Unsupported artifact: display_type={display_type}, version={version}",
            extra={
                "display_type": display_type,
                "version": version,
                "available_types": list(ARTIFACT_REGISTRY.keys()),
                "error_code": "ARTIFACT_UNSUPPORTED"
            }
        )
        raise ArtifactUnsupportedError(display_type, version)
    
    # Validate payload against schema
    try:
        validated_artifact = model_class.model_validate(payload)
        logger.debug(
            f"Successfully loaded artifact: {display_type}:{version}",
            extra={
                "artifact_id": payload.get("artifact_id"),
                "display_type": display_type,
                "version": version
            }
        )
        return validated_artifact
        
    except ValidationError as e:
        logger.error(
            f"Artifact validation failed: {display_type}:{version}",
            extra={
                "display_type": display_type,
                "version": version,
                "validation_errors": e.errors(),
                "error_code": "STRUCTURE_INVALID"
            }
        )
        raise ArtifactValidationError(display_type, version, e.errors())


def load_agent_response(payload: dict) -> 'AgentResponse':
    """
    Load and validate a complete AgentResponse with all artifacts.
    
    This function validates the top-level response and then validates each
    artifact individually using the registry. This provides precise error
    reporting per artifact.
    
    Args:
        payload: Raw response dict with schema_version, message, artifacts
        
    Returns:
        Validated AgentResponse with all artifacts validated
        
    Raises:
        ArtifactValidationError: If response or any artifact fails validation
        
    Example:
        >>> response_data = {
        ...     "schema_version": "1.0",
        ...     "message": "Here's the data:",
        ...     "artifacts": [
        ...         {
        ...             "artifact_id": "table-1",
        ...             "display_type": "table",
        ...             "version": "1.0",
        ...             "title": "Data",
        ...             "data": {"headers": ["A"], "rows": [["1"]]}
        ...         }
        ...     ]
        ... }
        >>> response = load_agent_response(response_data)
        >>> assert len(response.artifacts) == 1
    """
    from modules.conversations.response_schemas import AgentResponse
    
    try:
        # First, validate the overall structure
        response = AgentResponse.model_validate(payload)
        
        # Then, validate each artifact individually for precise error reporting
        validated_artifacts = []
        for i, artifact_dict in enumerate(payload.get("artifacts", [])):
            try:
                # Convert artifact dict to model if not already
                if isinstance(artifact_dict, dict):
                    validated_artifact = load_artifact(artifact_dict)
                else:
                    validated_artifact = artifact_dict
                validated_artifacts.append(validated_artifact)
            except (ArtifactUnsupportedError, ArtifactValidationError) as e:
                logger.warning(
                    f"Skipping invalid artifact at index {i}: {e}",
                    extra={
                        "artifact_index": i,
                        "error": str(e),
                        "artifact_id": artifact_dict.get("artifact_id")
                    }
                )
                # Continue processing other artifacts (graceful degradation)
                continue
        
        # Return response with validated artifacts
        response.artifacts = validated_artifacts
        logger.info(
            f"Loaded AgentResponse with {len(validated_artifacts)} valid artifacts",
            extra={
                "schema_version": response.schema_version,
                "artifact_count": len(validated_artifacts),
                "total_submitted": len(payload.get("artifacts", []))
            }
        )
        return response
        
    except ValidationError as e:
        logger.error(
            "AgentResponse validation failed",
            extra={
                "validation_errors": e.errors(),
                "error_code": "STRUCTURE_INVALID"
            }
        )
        raise ArtifactValidationError("AgentResponse", 
                                     payload.get("schema_version", "unknown"), 
                                     e.errors())


# ============================================================================
# REGISTRY INTROSPECTION
# ============================================================================

def get_supported_artifact_types() -> Dict[str, List[str]]:
    """
    Get all supported artifact types and their versions.
    
    Returns:
        Dict mapping display_type → list of supported versions
        
    Example:
        >>> supported = get_supported_artifact_types()
        >>> assert "table" in supported
        >>> assert "1.0" in supported["table"]
    """
    return {
        display_type: list(versions.keys())
        for display_type, versions in ARTIFACT_REGISTRY.items()
    }


def is_artifact_supported(display_type: str, version: str = "1.0") -> bool:
    """
    Check if a specific artifact type/version is supported.
    
    Args:
        display_type: Artifact display type (e.g., "table")
        version: Schema version (default: "1.0")
        
    Returns:
        True if supported, False otherwise
        
    Example:
        >>> assert is_artifact_supported("table", "1.0") == True
        >>> assert is_artifact_supported("unknown", "1.0") == False
    """
    return (display_type in ARTIFACT_REGISTRY and 
            version in ARTIFACT_REGISTRY[display_type])


def get_latest_version(display_type: str) -> Optional[str]:
    """
    Get the latest version for an artifact type.
    
    Args:
        display_type: Artifact display type
        
    Returns:
        Latest version string, or None if type not found
        
    Example:
        >>> latest = get_latest_version("table")
        >>> assert latest == "1.0"  # Current latest
    """
    if display_type not in ARTIFACT_REGISTRY:
        return None
    
    versions = ARTIFACT_REGISTRY[display_type].keys()
    # Simple version comparison (works for X.Y format)
    return max(versions, key=lambda v: tuple(map(int, v.split('.'))))


def register_artifact_type(
    display_type: str,
    version: str,
    model_class: Type[BaseModel]
) -> None:
    """
    Register a new artifact type/version.
    
    This allows dynamic registration of artifact types at runtime,
    useful for plugins or custom extensions.
    
    Args:
        display_type: Display type key (e.g., "custom_viz")
        version: Version string (e.g., "1.0")
        model_class: Pydantic model class for validation
        
    Example:
        >>> class CustomArtifact(AgentResponseArtifact):
        ...     display_type: Literal["custom"] = "custom"
        ...     version: Literal["1.0"] = "1.0"
        >>> register_artifact_type("custom", "1.0", CustomArtifact)
    """
    if display_type not in ARTIFACT_REGISTRY:
        ARTIFACT_REGISTRY[display_type] = {}
    
    ARTIFACT_REGISTRY[display_type][version] = model_class
    logger.info(
        f"Registered artifact type: {display_type}:{version}",
        extra={
            "display_type": display_type,
            "version": version,
            "model_class": model_class.__name__
        }
    )


# ============================================================================
# GRACEFUL FALLBACK
# ============================================================================

def try_load_artifact_with_fallback(
    payload: dict,
    fallback_to_base: bool = True
) -> Union[BaseModel, AgentResponseArtifact]:
    """
    Try to load artifact with fallback to base AgentResponseArtifact.
    
    This provides maximum compatibility by falling back to the untyped
    base model if the specific typed model fails.
    
    Args:
        payload: Raw artifact dict
        fallback_to_base: If True, fall back to AgentResponseArtifact on error
        
    Returns:
        Validated model or base artifact
        
    Example:
        >>> artifact_data = {"artifact_id": "x", "display_type": "unknown", ...}
        >>> artifact = try_load_artifact_with_fallback(artifact_data)
        >>> assert isinstance(artifact, AgentResponseArtifact)
    """
    try:
        return load_artifact(payload)
    except (ArtifactUnsupportedError, ArtifactValidationError) as e:
        if fallback_to_base:
            logger.warning(
                f"Falling back to base AgentResponseArtifact: {e}",
                extra={"payload": payload}
            )
            try:
                return AgentResponseArtifact.model_validate(payload)
            except ValidationError as base_error:
                logger.error(
                    f"Even base validation failed: {base_error}",
                    extra={"payload": payload}
                )
                raise
        else:
            raise


