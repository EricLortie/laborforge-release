"""
Validatable Mixin for Workflow Nodes

Provides JSON Schema validation capabilities for node inputs and outputs.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from .base import NodeMixin

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


@dataclass
class ValidationError:
    """Represents a single validation error."""
    path: str
    message: str
    value: Any = None
    schema_path: Optional[str] = None


@dataclass
class ValidationResult:
    """Result of a validation operation."""
    valid: bool
    errors: List[ValidationError] = field(default_factory=list)
    warnings: List[ValidationError] = field(default_factory=list)
    sanitized_data: Optional[Any] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for state storage."""
        return {
            "valid": self.valid,
            "errors": [
                {"path": e.path, "message": e.message, "value": e.value}
                for e in self.errors
            ],
            "warnings": [
                {"path": w.path, "message": w.message, "value": w.value}
                for w in self.warnings
            ],
            "sanitized_data": self.sanitized_data,
        }


class ValidatableMixin(NodeMixin):
    """
    Mixin that provides JSON Schema validation capabilities.

    Validates data against JSON Schema with support for type coercion,
    custom error messages, and sanitization.

    Configuration (under 'validate' namespace):
        input_schema: Dict = None
            JSON Schema to validate input data against

        output_schema: Dict = None
            JSON Schema to validate output data against

        strict: bool = True
            If True, fail on unknown properties (additionalProperties: false)

        coerce_types: bool = False
            If True, attempt to coerce values to match schema types

        remove_additional: bool = False
            If True, remove properties not defined in schema

        fill_defaults: bool = True
            If True, fill missing properties with schema defaults

    Usage:
        class MyNode(WorkflowNode, ValidatableMixin):
            async def execute(self, state):
                # Validate input
                input_data = state.state.get("input_data")
                validation = self._validate(input_data)
                if not validation.valid:
                    return {
                        "errors": [{"node_id": self.node_id, "validation_errors": validation.errors}],
                        "should_stop": True
                    }

                # Use validated/sanitized data
                data = validation.sanitized_data or input_data
                result = await self._process(data)

                # Validate output
                output_validation = self._validate_output(result)
                if not output_validation.valid:
                    self._log_mixin("warning", f"Output validation warnings: {output_validation.warnings}")

                return {"state": {"result": result}}
    """

    CONFIG_NAMESPACE = "validate"

    def _get_validator(self):
        """
        Get jsonschema validator.

        Returns:
            jsonschema Draft7Validator class or None
        """
        try:
            from jsonschema import Draft7Validator, ValidationError as JsonSchemaError
            return Draft7Validator, JsonSchemaError
        except ImportError:
            logger.warning("jsonschema not installed, validation disabled")
            return None, None

    def _validate(
        self,
        data: Any,
        schema: Optional[Dict] = None,
        strict: Optional[bool] = None,
        coerce: Optional[bool] = None,
    ) -> ValidationResult:
        """
        Validate data against a JSON Schema.

        Args:
            data: Data to validate
            schema: JSON Schema (defaults to input_schema from config)
            strict: Override strict mode from config
            coerce: Override type coercion from config

        Returns:
            ValidationResult with validation status and any errors
        """
        # Get schema from config if not provided
        if schema is None:
            schema = self._get_mixin_config("input_schema")

        if schema is None:
            # No schema, data is valid by default
            return ValidationResult(valid=True, sanitized_data=data)

        # Get options
        use_strict = strict if strict is not None else self._get_mixin_config_bool("strict", True)
        use_coerce = coerce if coerce is not None else self._get_mixin_config_bool("coerce_types", False)
        remove_additional = self._get_mixin_config_bool("remove_additional", False)
        fill_defaults = self._get_mixin_config_bool("fill_defaults", True)

        # Apply strict mode
        if use_strict and "additionalProperties" not in schema:
            schema = {**schema, "additionalProperties": False}

        Draft7Validator, JsonSchemaError = self._get_validator()
        if Draft7Validator is None:
            # No validator available, assume valid
            return ValidationResult(valid=True, sanitized_data=data)

        errors = []
        warnings = []
        sanitized_data = data

        # Coerce types if requested
        if use_coerce and isinstance(data, dict):
            sanitized_data = self._coerce_types(data, schema)

        # Remove additional properties if requested
        if remove_additional and isinstance(sanitized_data, dict):
            sanitized_data = self._remove_additional_properties(sanitized_data, schema)

        # Fill defaults if requested
        if fill_defaults and isinstance(sanitized_data, dict):
            sanitized_data = self._fill_defaults(sanitized_data, schema)

        # Validate
        validator = Draft7Validator(schema)
        for error in validator.iter_errors(sanitized_data):
            path = ".".join(str(p) for p in error.absolute_path) or "$"
            errors.append(ValidationError(
                path=path,
                message=error.message,
                value=error.instance,
                schema_path=".".join(str(p) for p in error.absolute_schema_path),
            ))

        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            sanitized_data=sanitized_data,
        )

    def _validate_output(self, data: Any, schema: Optional[Dict] = None) -> ValidationResult:
        """
        Validate output data against output schema.

        Args:
            data: Output data to validate
            schema: JSON Schema (defaults to output_schema from config)

        Returns:
            ValidationResult with validation status
        """
        if schema is None:
            schema = self._get_mixin_config("output_schema")

        return self._validate(data, schema, strict=False, coerce=False)

    def _coerce_types(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """
        Attempt to coerce data types to match schema.

        Args:
            data: Data dictionary
            schema: JSON Schema

        Returns:
            Data with coerced types
        """
        if not isinstance(data, dict):
            return data

        properties = schema.get("properties", {})
        result = dict(data)

        for key, prop_schema in properties.items():
            if key not in result:
                continue

            value = result[key]
            target_type = prop_schema.get("type")

            if target_type is None:
                continue

            try:
                if target_type == "string" and not isinstance(value, str):
                    result[key] = str(value)
                elif target_type == "integer" and not isinstance(value, int):
                    result[key] = int(float(value))
                elif target_type == "number" and not isinstance(value, (int, float)):
                    result[key] = float(value)
                elif target_type == "boolean" and not isinstance(value, bool):
                    if isinstance(value, str):
                        result[key] = value.lower() in ("true", "1", "yes", "on")
                    else:
                        result[key] = bool(value)
                elif target_type == "array" and not isinstance(value, list):
                    if isinstance(value, str):
                        result[key] = [v.strip() for v in value.split(",")]
                    else:
                        result[key] = [value]
                elif target_type == "object" and isinstance(value, str):
                    import json
                    result[key] = json.loads(value)
            except (ValueError, TypeError, json.JSONDecodeError) as e:
                self._log_mixin("debug", f"Failed to coerce {key} to {target_type}: {e}")

        return result

    def _remove_additional_properties(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """
        Remove properties not defined in schema.

        Args:
            data: Data dictionary
            schema: JSON Schema

        Returns:
            Data with only defined properties
        """
        if not isinstance(data, dict):
            return data

        properties = schema.get("properties", {})
        pattern_properties = schema.get("patternProperties", {})

        if not properties and not pattern_properties:
            return data

        result = {}
        for key, value in data.items():
            # Check if key is in properties
            if key in properties:
                result[key] = value
                continue

            # Check pattern properties
            import re
            for pattern in pattern_properties:
                if re.match(pattern, key):
                    result[key] = value
                    break

        return result

    def _fill_defaults(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """
        Fill missing properties with schema defaults.

        Args:
            data: Data dictionary
            schema: JSON Schema

        Returns:
            Data with defaults filled in
        """
        if not isinstance(data, dict):
            return data

        properties = schema.get("properties", {})
        result = dict(data)

        for key, prop_schema in properties.items():
            if key not in result and "default" in prop_schema:
                result[key] = prop_schema["default"]

        return result
