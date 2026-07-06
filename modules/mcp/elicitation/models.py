"""
MCP Elicitation Models

Data models for MCP 2025-11-25 Elicitation feature.

Modes:
- Form: JSON Schema-based structured data collection
- URL: External URL redirection for OAuth/sensitive data
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, Dict, Any, List

# JSON-RPC error code for URL elicitation required
URL_ELICITATION_REQUIRED_ERROR = -32042


class ElicitationMode(str, Enum):
    """Elicitation modes."""

    FORM = "form"  # Structured form input
    URL = "url"  # External URL redirect


class ElicitationState(str, Enum):
    """Elicitation states."""

    PENDING = "pending"  # Waiting for user input
    COMPLETED = "completed"  # User provided input
    CANCELLED = "cancelled"  # User cancelled
    EXPIRED = "expired"  # Timed out


@dataclass
class ElicitationRequest:
    """
    Request for user input.

    Used by servers to request structured data from users.

    For form mode:
        schema: JSON Schema for the form (restricted subset)
        title: Form title
        description: Optional form description

    For URL mode:
        url: External URL to redirect to
        title: Link/button title
        description: Optional description

    Restricted JSON Schema (Form mode):
        Only these types are allowed:
        - string (with: minLength, maxLength, pattern, format, enum)
        - number/integer (with: minimum, maximum)
        - boolean
        - array (with: items, minItems, maxItems)
        - object (nested, with: properties, required)

        Supported formats:
        - email, uri, date, time, date-time
    """
    elicitation_id: str
    session_id: Optional[str] = None
    task_id: Optional[str] = None  # Associated MCP task

    mode: ElicitationMode = ElicitationMode.FORM

    # Form mode fields
    schema: Optional[Dict[str, Any]] = None
    title: Optional[str] = None
    description: Optional[str] = None

    # URL mode fields
    url: Optional[str] = None

    # State
    state: ElicitationState = ElicitationState.PENDING

    # Timestamps
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: Optional[datetime] = None

    def is_expired(self) -> bool:
        """Check if elicitation has expired."""
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    def to_mcp_request(self) -> Dict[str, Any]:
        """
        Convert to MCP elicitation/create request format.

        Returns format suitable for sending to client.
        """
        result = {
            "elicitationId": self.elicitation_id,
            "mode": self.mode.value,
        }

        if self.title:
            result["title"] = self.title
        if self.description:
            result["description"] = self.description

        if self.mode == ElicitationMode.FORM:
            result["schema"] = self.schema or {}
        elif self.mode == ElicitationMode.URL:
            result["url"] = self.url

        return result

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "elicitation_id": self.elicitation_id,
            "session_id": self.session_id,
            "task_id": self.task_id,
            "mode": self.mode.value,
            "schema": self.schema,
            "title": self.title,
            "description": self.description,
            "url": self.url,
            "state": self.state.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ElicitationRequest":
        """Create from dictionary."""
        if "mode" in data and isinstance(data["mode"], str):
            data["mode"] = ElicitationMode(data["mode"])
        if "state" in data and isinstance(data["state"], str):
            data["state"] = ElicitationState(data["state"])
        for ts_field in ["created_at", "expires_at"]:
            if ts_field in data and isinstance(data[ts_field], str):
                data[ts_field] = datetime.fromisoformat(data[ts_field])
        return cls(**data)


@dataclass
class ElicitationResult:
    """
    Result of user elicitation.

    Contains the data provided by the user (form mode) or
    completion status (URL mode).
    """
    elicitation_id: str
    state: ElicitationState
    data: Optional[Dict[str, Any]] = None  # User-provided form data
    completed_at: Optional[datetime] = None

    def to_notification(self) -> Dict[str, Any]:
        """
        Convert to MCP notification format.

        Returns format for notifications/elicitation/complete.
        """
        result = {
            "method": "notifications/elicitation/complete",
            "params": {
                "elicitationId": self.elicitation_id,
                "status": self.state.value,
            }
        }

        if self.data:
            result["params"]["data"] = self.data

        return result

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "elicitation_id": self.elicitation_id,
            "state": self.state.value,
            "data": self.data,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


@dataclass
class ElicitationInfo:
    """
    Combined elicitation request and result info.

    Used for tracking and status reporting.
    """
    request: ElicitationRequest
    result: Optional[ElicitationResult] = None

    def is_pending(self) -> bool:
        """Check if elicitation is still pending."""
        return self.request.state == ElicitationState.PENDING

    def is_completed(self) -> bool:
        """Check if elicitation was completed."""
        return self.request.state == ElicitationState.COMPLETED

    def to_status_response(self) -> Dict[str, Any]:
        """Convert to status response format."""
        response = {
            "elicitationId": self.request.elicitation_id,
            "status": self.request.state.value,
            "mode": self.request.mode.value,
        }

        if self.result and self.result.data:
            response["data"] = self.result.data

        return response


def validate_form_schema(schema: Dict[str, Any]) -> tuple[bool, Optional[str]]:
    """
    Validate that a schema follows the restricted MCP form schema rules.

    Args:
        schema: JSON Schema to validate

    Returns:
        Tuple of (is_valid, error_message)
    """
    ALLOWED_TYPES = {"string", "number", "integer", "boolean", "array", "object"}
    ALLOWED_FORMATS = {"email", "uri", "date", "time", "date-time"}
    ALLOWED_STRING_CONSTRAINTS = {"minLength", "maxLength", "pattern", "format", "enum"}
    ALLOWED_NUMBER_CONSTRAINTS = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}

    def validate_property(prop_schema: Dict[str, Any], path: str) -> tuple[bool, Optional[str]]:
        if not isinstance(prop_schema, dict):
            return False, f"{path}: Schema must be an object"

        prop_type = prop_schema.get("type")

        # Handle anyOf/oneOf (for optional fields)
        if "anyOf" in prop_schema or "oneOf" in prop_schema:
            variants = prop_schema.get("anyOf", []) or prop_schema.get("oneOf", [])
            for i, variant in enumerate(variants):
                valid, err = validate_property(variant, f"{path}.anyOf[{i}]")
                if not valid:
                    return False, err
            return True, None

        if prop_type not in ALLOWED_TYPES:
            return False, f"{path}: Type '{prop_type}' not allowed. Use: {ALLOWED_TYPES}"

        # Validate format for strings
        if prop_type == "string" and "format" in prop_schema:
            fmt = prop_schema["format"]
            if fmt not in ALLOWED_FORMATS:
                return False, f"{path}: Format '{fmt}' not allowed. Use: {ALLOWED_FORMATS}"

        # Validate array items
        if prop_type == "array" and "items" in prop_schema:
            valid, err = validate_property(prop_schema["items"], f"{path}.items")
            if not valid:
                return False, err

        # Validate object properties
        if prop_type == "object" and "properties" in prop_schema:
            for prop_name, prop_def in prop_schema["properties"].items():
                valid, err = validate_property(prop_def, f"{path}.{prop_name}")
                if not valid:
                    return False, err

        return True, None

    if not isinstance(schema, dict):
        return False, "Schema must be an object"

    if schema.get("type") != "object":
        return False, "Root schema type must be 'object'"

    properties = schema.get("properties", {})
    for prop_name, prop_schema in properties.items():
        valid, err = validate_property(prop_schema, prop_name)
        if not valid:
            return False, err

    return True, None
