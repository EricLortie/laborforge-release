"""
Tool Schema Converter

Converts MCP tool schemas and native tool schemas to a unified JSON Schema 2020-12 format.
"""

import logging
from typing import Dict, Any, Optional
from copy import deepcopy

logger = logging.getLogger(__name__)


class SchemaConverter:
    """Converts tool schemas to unified JSON Schema 2020-12 format."""
    
    @staticmethod
    def convert_to_unified_schema(
        schema: Dict[str, Any],
        source_type: str = "unknown"
    ) -> Dict[str, Any]:
        """
        Convert a tool schema to unified JSON Schema 2020-12 format.
        
        Args:
            schema: Original schema (MCP format, Pydantic format, or custom format)
            source_type: Source type ("mcp", "pydantic", "native", "unknown")
            
        Returns:
            Unified JSON Schema 2020-12 compliant schema
        """
        if not schema:
            return {
                "type": "object",
                "properties": {},
                "required": []
            }
        
        unified = deepcopy(schema)
        
        # Ensure schema has required structure
        if "type" not in unified:
            unified["type"] = "object"
        
        if "properties" not in unified:
            unified["properties"] = {}
        
        if "required" not in unified:
            unified["required"] = []
        
        # Normalize property schemas
        if "properties" in unified:
            for prop_name, prop_schema in unified["properties"].items():
                if isinstance(prop_schema, dict):
                    unified["properties"][prop_name] = SchemaConverter._normalize_property_schema(
                        prop_schema, source_type
                    )
        
        # Ensure required is a list
        if not isinstance(unified.get("required"), list):
            unified["required"] = []
        
        # Remove non-standard fields
        SchemaConverter._remove_non_standard_fields(unified)
        
        return unified
    
    @staticmethod
    def _normalize_property_schema(
        prop_schema: Dict[str, Any],
        source_type: str
    ) -> Dict[str, Any]:
        """Normalize a single property schema."""
        normalized = deepcopy(prop_schema)
        
        # Ensure type is present
        if "type" not in normalized:
            # Infer type from other fields
            if "enum" in normalized:
                normalized["type"] = "string"
            elif "items" in normalized:
                normalized["type"] = "array"
            else:
                normalized["type"] = "string"  # Default
        
        # Normalize array items
        if normalized.get("type") == "array" and "items" in normalized:
            if isinstance(normalized["items"], dict):
                normalized["items"] = SchemaConverter._normalize_property_schema(
                    normalized["items"], source_type
                )
        
        # Normalize object properties
        if normalized.get("type") == "object" and "properties" in normalized:
            for nested_prop_name, nested_prop_schema in normalized["properties"].items():
                if isinstance(nested_prop_schema, dict):
                    normalized["properties"][nested_prop_name] = SchemaConverter._normalize_property_schema(
                        nested_prop_schema, source_type
                    )
        
        # Remove non-standard fields
        SchemaConverter._remove_non_standard_fields(normalized)
        
        return normalized
    
    @staticmethod
    def _remove_non_standard_fields(schema: Dict[str, Any]) -> None:
        """Remove non-JSON Schema 2020-12 standard fields."""
        # Fields to remove (not part of JSON Schema 2020-12 core)
        fields_to_remove = [
            "$defs",  # Use definitions instead (but we'll keep it simple)
            "definitions",  # Can be kept but normalized
            "$ref",  # References - can be kept but should be resolved
            "allOf",  # Can be kept but should be resolved
            "anyOf",  # Can be kept but should be resolved
            "oneOf",  # Can be kept but should be resolved
        ]
        
        # Remove top-level non-standard fields (but keep them in nested schemas for now)
        # This is a conservative approach - we only remove at top level
        for field in fields_to_remove:
            if field in schema and schema[field] is None:
                del schema[field]
        
        # For Gemini compatibility, remove additionalProperties if not False
        if "additionalProperties" in schema:
            if schema["additionalProperties"] is not False:
                # Remove it (Gemini doesn't support True or object)
                del schema["additionalProperties"]
    
    @staticmethod
    def convert_mcp_schema(mcp_schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert MCP tool schema to unified format.
        
        MCP schemas are already JSON Schema compliant, but may need normalization.
        
        Args:
            mcp_schema: MCP tool input schema
            
        Returns:
            Unified JSON Schema 2020-12 schema
        """
        return SchemaConverter.convert_to_unified_schema(mcp_schema, source_type="mcp")
    
    @staticmethod
    def convert_pydantic_schema(pydantic_schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert Pydantic-generated schema to unified format.
        
        Pydantic schemas may include additionalProperties and other fields
        that need to be normalized for JSON Schema 2020-12.
        
        Args:
            pydantic_schema: Pydantic model schema
            
        Returns:
            Unified JSON Schema 2020-12 schema
        """
        unified = SchemaConverter.convert_to_unified_schema(pydantic_schema, source_type="pydantic")
        
        # Pydantic-specific normalization
        # Remove Pydantic-specific fields if present
        pydantic_fields = ["title", "extra"]
        for field in pydantic_fields:
            if field in unified:
                del unified[field]
        
        return unified


# Singleton instance
_converter_instance: Optional[SchemaConverter] = None


def get_schema_converter() -> SchemaConverter:
    """Get the singleton schema converter instance."""
    global _converter_instance
    if _converter_instance is None:
        _converter_instance = SchemaConverter()
    return _converter_instance







































