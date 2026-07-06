"""
Tool Schema Validator

Validates tool schemas against JSON Schema 2020-12 and checks Gemini compatibility.
"""

import logging
from typing import Dict, Any, Optional, List
from jsonschema import validate, ValidationError, Draft202012Validator
from jsonschema.exceptions import SchemaError

logger = logging.getLogger(__name__)


class SchemaValidationResult:
    """Result of schema validation."""
    
    def __init__(
        self,
        is_valid: bool,
        errors: List[str],
        warnings: List[str],
        gemini_compatible: bool,
        gemini_warnings: List[str]
    ):
        self.is_valid = is_valid
        self.errors = errors
        self.warnings = warnings
        self.gemini_compatible = gemini_compatible
        self.gemini_warnings = gemini_warnings
    
    def __repr__(self):
        return (
            f"SchemaValidationResult("
            f"is_valid={self.is_valid}, "
            f"errors={len(self.errors)}, "
            f"warnings={len(self.warnings)}, "
            f"gemini_compatible={self.gemini_compatible})"
        )


class ToolSchemaValidator:
    """Validates tool schemas for JSON Schema compliance and Gemini compatibility."""
    
    def __init__(self):
        self.validator = Draft202012Validator
    
    def validate_schema(self, schema: Dict[str, Any]) -> SchemaValidationResult:
        """
        Validate a tool schema against JSON Schema 2020-12.
        
        Args:
            schema: Tool schema dictionary (should have 'properties', 'required', etc.)
            
        Returns:
            SchemaValidationResult with validation status and errors
        """
        errors = []
        warnings = []
        
        # Check if schema is empty or missing required structure
        if not schema:
            return SchemaValidationResult(
                is_valid=False,
                errors=["Schema is empty"],
                warnings=[],
                gemini_compatible=False,
                gemini_warnings=[]
            )
        
        # Validate against JSON Schema 2020-12
        try:
            # Create validator instance
            validator = self.validator(schema)
            
            # Check schema itself is valid
            validator.check_schema(schema)
            
        except SchemaError as e:
            errors.append(f"Invalid JSON Schema: {str(e)}")
            return SchemaValidationResult(
                is_valid=False,
                errors=errors,
                warnings=warnings,
                gemini_compatible=False,
                gemini_warnings=[]
            )
        except Exception as e:
            errors.append(f"Schema validation error: {str(e)}")
            return SchemaValidationResult(
                is_valid=False,
                errors=errors,
                warnings=warnings,
                gemini_compatible=False,
                gemini_warnings=[]
            )
        
        # Check Gemini compatibility
        gemini_result = self.check_gemini_compatibility(schema)
        
        return SchemaValidationResult(
            is_valid=True,
            errors=errors,
            warnings=warnings,
            gemini_compatible=gemini_result["compatible"],
            gemini_warnings=gemini_result["warnings"]
        )
    
    def check_gemini_compatibility(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Check if a schema is compatible with Gemini models.
        
        Gemini models require:
        - No 'additionalProperties' in schema (or it must be False)
        - All properties must be explicitly defined
        - No dynamic property names
        
        Args:
            schema: Tool schema dictionary
            
        Returns:
            Dict with 'compatible' (bool) and 'warnings' (list)
        """
        warnings = []
        compatible = True
        
        # Check for additionalProperties at root level
        if "additionalProperties" in schema:
            if schema["additionalProperties"] is not False:
                warnings.append(
                    "Schema contains 'additionalProperties' that is not False. "
                    "Gemini requires additionalProperties=False or removal of the field."
                )
                compatible = False
        
        # Recursively check properties
        if "properties" in schema:
            for prop_name, prop_schema in schema["properties"].items():
                if isinstance(prop_schema, dict):
                    # Check nested additionalProperties
                    if "additionalProperties" in prop_schema:
                        if prop_schema["additionalProperties"] is not False:
                            warnings.append(
                                f"Property '{prop_name}' contains 'additionalProperties' that is not False. "
                                "Gemini requires additionalProperties=False or removal of the field."
                            )
                            compatible = False
                    
                    # Recursively check nested objects
                    nested_result = self.check_gemini_compatibility(prop_schema)
                    if not nested_result["compatible"]:
                        compatible = False
                        warnings.extend(nested_result["warnings"])
        
        return {
            "compatible": compatible,
            "warnings": warnings
        }
    
    def make_gemini_compatible(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert a schema to be Gemini-compatible by removing or setting additionalProperties=False.
        
        Args:
            schema: Original schema dictionary
            
        Returns:
            New schema dictionary with Gemini-compatible modifications
        """
        import copy
        gemini_schema = copy.deepcopy(schema)
        
        def remove_additional_properties(obj: Dict[str, Any]) -> None:
            """Recursively remove or set additionalProperties=False."""
            if "additionalProperties" in obj:
                if obj["additionalProperties"] is not False:
                    # Remove additionalProperties (Gemini doesn't support it being True)
                    del obj["additionalProperties"]
            
            if "properties" in obj:
                for prop_schema in obj["properties"].values():
                    if isinstance(prop_schema, dict):
                        remove_additional_properties(prop_schema)
        
        remove_additional_properties(gemini_schema)
        
        return gemini_schema
    
    def validate_tool_input(self, schema: Dict[str, Any], input_data: Dict[str, Any]) -> bool:
        """
        Validate input data against a schema.
        
        Args:
            schema: Tool schema dictionary
            input_data: Input data to validate
            
        Returns:
            True if valid, False otherwise
        """
        try:
            validator = self.validator(schema)
            validator.validate(input_data)
            return True
        except ValidationError as e:
            logger.warning(f"Input validation failed: {e.message}")
            return False
        except Exception as e:
            logger.error(f"Input validation error: {e}")
            return False


# Singleton instance
_validator_instance: Optional[ToolSchemaValidator] = None


def get_schema_validator() -> ToolSchemaValidator:
    """Get the singleton schema validator instance."""
    global _validator_instance
    if _validator_instance is None:
        _validator_instance = ToolSchemaValidator()
    return _validator_instance







































