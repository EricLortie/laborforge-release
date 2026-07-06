"""
Validation Nodes for LangGraph Workflows

Provides nodes for JSON Schema validation of workflow data.
"""

import json
import logging
from typing import Dict, Any, List, Optional

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class ValidateSchemaNode(WorkflowNode):
    """
    Validate data against a JSON Schema.

    Config:
        data_key: str (required)
            State key containing the data to validate.

        schema: Dict = None
            Inline JSON Schema definition.

        schema_key: str = None
            Alternatively, state key containing the schema.
            If both schema and schema_key provided, schema takes precedence.

        strict: bool = True
            If True, fail on unknown properties (additionalProperties: false).

        coerce: bool = False
            If True, attempt to coerce values to match schema types.

        remove_additional: bool = False
            If True, remove properties not defined in schema.

        fill_defaults: bool = True
            If True, fill missing properties with schema defaults.

        fail_on_error: bool = True
            If True, set should_stop=True when validation fails.

        output_key: str = "validation"
            State key where the validation result will be stored.

    Output State:
        {output_key}:
            valid: bool
            errors: [{path, message, value}]
            warnings: [{path, message}]
            sanitized_data: Any (if coerce or remove_additional is True)
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "validate_schema", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        data_key = self._get_config_value("data_key", required=True)
        schema = self._get_config_value("schema")
        schema_key = self._get_config_value("schema_key")
        strict = self._get_config_value("strict", True)
        coerce = self._get_config_value("coerce", False)
        remove_additional = self._get_config_value("remove_additional", False)
        fill_defaults = self._get_config_value("fill_defaults", True)
        fail_on_error = self._get_config_value("fail_on_error", True)
        output_key = self._get_config_value("output_key", "validation")

        # Get data to validate
        if hasattr(state, 'state') and isinstance(state.state, dict):
            data = state.state.get(data_key)
        else:
            data = None

        if data is None:
            return {
                "state": {
                    output_key: {
                        "valid": False,
                        "errors": [{"path": "$", "message": f"Data not found at key '{data_key}'"}],
                        "warnings": [],
                    }
                },
                "errors": [{"node_id": self.node_id, "error": f"Data not found at key '{data_key}'"}],
                "should_stop": fail_on_error,
            }

        # Get schema
        if schema is None and schema_key:
            if hasattr(state, 'state') and isinstance(state.state, dict):
                schema = state.state.get(schema_key)

        if schema is None:
            return {
                "state": {
                    output_key: {
                        "valid": True,
                        "errors": [],
                        "warnings": [{"path": "$", "message": "No schema provided, validation skipped"}],
                        "sanitized_data": data,
                    }
                },
                "logs": ["No schema provided, validation skipped"],
            }

        # Apply strict mode
        if strict and isinstance(schema, dict) and "additionalProperties" not in schema:
            schema = {**schema, "additionalProperties": False}

        # Try to import jsonschema
        try:
            from jsonschema import Draft7Validator, ValidationError as JsonSchemaError
        except ImportError:
            logger.warning("jsonschema not installed, validation skipped")
            return {
                "state": {
                    output_key: {
                        "valid": True,
                        "errors": [],
                        "warnings": [{"path": "$", "message": "jsonschema not installed"}],
                        "sanitized_data": data,
                    }
                },
                "logs": ["jsonschema not installed, validation skipped"],
            }

        # Process data (coerce, remove additional, fill defaults)
        sanitized_data = data

        if coerce and isinstance(data, dict):
            sanitized_data = self._coerce_types(sanitized_data, schema)

        if remove_additional and isinstance(sanitized_data, dict):
            sanitized_data = self._remove_additional_properties(sanitized_data, schema)

        if fill_defaults and isinstance(sanitized_data, dict):
            sanitized_data = self._fill_defaults(sanitized_data, schema)

        # Validate
        errors = []
        validator = Draft7Validator(schema)

        for error in validator.iter_errors(sanitized_data):
            path = ".".join(str(p) for p in error.absolute_path) or "$"
            errors.append({
                "path": path,
                "message": error.message,
                "value": error.instance if not isinstance(error.instance, (dict, list)) else str(type(error.instance)),
            })

        is_valid = len(errors) == 0

        result = {
            "valid": is_valid,
            "errors": errors,
            "warnings": [],
            "sanitized_data": sanitized_data,
        }

        log_message = f"Validation {'passed' if is_valid else 'failed'} for '{data_key}'"
        if not is_valid:
            log_message += f" ({len(errors)} errors)"

        response = {
            "state": {output_key: result},
            "logs": [log_message],
        }

        if not is_valid and fail_on_error:
            response["errors"] = [{"node_id": self.node_id, "validation_errors": errors}]
            response["should_stop"] = True

        return response

    def _coerce_types(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """Attempt to coerce data types to match schema."""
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
                    result[key] = json.loads(value)
            except (ValueError, TypeError, json.JSONDecodeError):
                pass  # Keep original value if coercion fails

        return result

    def _remove_additional_properties(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """Remove properties not defined in schema."""
        if not isinstance(data, dict):
            return data

        properties = schema.get("properties", {})
        pattern_properties = schema.get("patternProperties", {})

        if not properties and not pattern_properties:
            return data

        import re
        result = {}

        for key, value in data.items():
            if key in properties:
                result[key] = value
                continue

            for pattern in pattern_properties:
                if re.match(pattern, key):
                    result[key] = value
                    break

        return result

    def _fill_defaults(self, data: Dict[str, Any], schema: Dict) -> Dict[str, Any]:
        """Fill missing properties with schema defaults."""
        if not isinstance(data, dict):
            return data

        properties = schema.get("properties", {})
        result = dict(data)

        for key, prop_schema in properties.items():
            if key not in result and "default" in prop_schema:
                result[key] = prop_schema["default"]

        return result
