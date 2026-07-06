"""
Schema Adapter Registry

Capability-driven schema adaptation for different providers' tool calling requirements.
Instead of hardcoding provider checks, this module uses the capability data system
to determine how to adapt JSON schemas for each provider/model combination.

Key concepts:
- SchemaRequirements (from capability_data) describes a model's schema limitations
- SchemaAdapter implementations handle specific transformation patterns
- SchemaAdapterRegistry routes to the correct adapter based on capabilities
"""

import copy
import logging
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Set
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class SchemaAdaptationResult:
    """Result of adapting a schema."""
    schema: Dict[str, Any]  # The adapted schema
    changes_made: List[str]  # List of changes applied
    was_modified: bool  # Whether any changes were made


class SchemaAdapter(ABC):
    """Base class for schema adapters."""

    @abstractmethod
    def adapt(
        self,
        schema: Dict[str, Any],
        strict_mode: bool = False,
        no_additional_properties: bool = False,
        no_anyof: bool = False,
        no_default_values: bool = False,
        max_schema_depth: Optional[int] = None,
    ) -> SchemaAdaptationResult:
        """
        Adapt a JSON schema based on requirements.

        Args:
            schema: The JSON Schema dict to adapt
            strict_mode: If True, set additionalProperties to false
            no_additional_properties: If True, remove additionalProperties entirely
            no_anyof: If True, remove anyOf/oneOf/allOf constructs
            no_default_values: If True, remove default values
            max_schema_depth: Maximum nesting depth allowed (None = unlimited)

        Returns:
            SchemaAdaptationResult with adapted schema and list of changes
        """
        pass


class DefaultSchemaAdapter(SchemaAdapter):
    """
    Default schema adapter that handles common transformations.

    Supports:
    - Removing additionalProperties or setting it to false
    - Removing anyOf/oneOf/allOf constructs
    - Removing definitions/$defs/$ref
    - Removing default values
    - Limiting schema depth
    """

    def adapt(
        self,
        schema: Dict[str, Any],
        strict_mode: bool = False,
        no_additional_properties: bool = False,
        no_anyof: bool = False,
        no_default_values: bool = False,
        max_schema_depth: Optional[int] = None,
    ) -> SchemaAdaptationResult:
        if not isinstance(schema, dict):
            return SchemaAdaptationResult(
                schema=schema,
                changes_made=[],
                was_modified=False
            )

        changes = []
        adapted = self._adapt_recursive(
            schema,
            strict_mode=strict_mode,
            no_additional_properties=no_additional_properties,
            no_anyof=no_anyof,
            no_default_values=no_default_values,
            max_schema_depth=max_schema_depth,
            current_depth=0,
            changes=changes
        )

        return SchemaAdaptationResult(
            schema=adapted,
            changes_made=changes,
            was_modified=len(changes) > 0
        )

    def _adapt_recursive(
        self,
        schema: Dict[str, Any],
        strict_mode: bool,
        no_additional_properties: bool,
        no_anyof: bool,
        no_default_values: bool,
        max_schema_depth: Optional[int],
        current_depth: int,
        changes: List[str]
    ) -> Dict[str, Any]:
        """Recursively adapt schema."""
        if not isinstance(schema, dict):
            return schema

        # Check depth limit
        if max_schema_depth is not None and current_depth > max_schema_depth:
            changes.append(f"Truncated schema at depth {current_depth}")
            return {"type": "object"}  # Replace with generic object

        adapted = {}

        for key, value in schema.items():
            # Handle fields to skip entirely
            if key in ["definitions", "$defs", "$ref"]:
                changes.append(f"Removed {key}")
                continue

            # Handle anyOf/oneOf/allOf
            if key in ["anyOf", "oneOf", "allOf"] and no_anyof:
                changes.append(f"Removed {key}")
                # Try to flatten: take first option if it's a simple type
                if isinstance(value, list) and len(value) > 0:
                    first_option = value[0]
                    if isinstance(first_option, dict):
                        # Merge first option's properties into current level
                        for k, v in first_option.items():
                            if k not in adapted:
                                adapted[k] = v
                continue

            # Handle additionalProperties
            if key == "additionalProperties":
                if no_additional_properties:
                    changes.append("Removed additionalProperties")
                    continue
                elif strict_mode:
                    adapted[key] = False
                    if value is not False:
                        changes.append("Set additionalProperties to false")
                    continue
                # Otherwise keep as-is

            # Handle default values
            if key == "default" and no_default_values:
                changes.append("Removed default value")
                continue

            # Recurse into nested structures
            if isinstance(value, dict):
                adapted[key] = self._adapt_recursive(
                    value,
                    strict_mode=strict_mode,
                    no_additional_properties=no_additional_properties,
                    no_anyof=no_anyof,
                    no_default_values=no_default_values,
                    max_schema_depth=max_schema_depth,
                    current_depth=current_depth + 1,
                    changes=changes
                )
            elif isinstance(value, list):
                adapted[key] = [
                    self._adapt_recursive(
                        item,
                        strict_mode=strict_mode,
                        no_additional_properties=no_additional_properties,
                        no_anyof=no_anyof,
                        no_default_values=no_default_values,
                        max_schema_depth=max_schema_depth,
                        current_depth=current_depth + 1,
                        changes=changes
                    ) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                adapted[key] = value

        # For object types in strict mode, ensure additionalProperties is false
        if strict_mode and adapted.get("type") == "object" and "additionalProperties" not in adapted:
            adapted["additionalProperties"] = False
            changes.append("Added additionalProperties: false to object type")

        return adapted


class SchemaAdapterRegistry:
    """
    Registry for schema adapters based on model capabilities.

    Usage:
        from modules.conversations.schema_adapters import SchemaAdapterRegistry

        # Adapt schema for a model
        result = SchemaAdapterRegistry.adapt_schema(schema, "openrouter", "google/gemini-2.0-flash")
        adapted_schema = result.schema

        # Or get requirements and adapt manually
        requirements = SchemaAdapterRegistry.get_schema_requirements("openrouter", "google/gemini-2.0-flash")
    """

    _default_adapter = DefaultSchemaAdapter()

    @classmethod
    def _get_fallback_requirements(cls, provider: str, model_name: str) -> Dict[str, Any]:
        """
        Fallback detection for models not in the database.

        This handles cases where models need schema adaptation but aren't yet
        discovered/cataloged in the ProviderModel table. Without this, tool
        calling would fail silently or produce validation errors.

        Detection logic (based on provider behavior, not arbitrary):
        - Gemini models: Reject additionalProperties entirely, reject anyOf/oneOf
        - Groq models: Require strict mode, reject anyOf/oneOf
        - OpenRouter routing to strict providers: Apply conservative settings
        """
        provider_lower = (provider or "").lower()
        model_lower = (model_name or "").lower()

        # Gemini models (direct or via OpenRouter/Vertex)
        # Gemini's function calling API has strict JSON Schema requirements
        is_gemini = (
            provider_lower in ("gemini", "google", "vertex_ai") or
            "gemini" in model_lower or
            model_lower.startswith("google/")
        )
        if is_gemini:
            logger.debug(
                "[SCHEMA_ADAPTER] Detected Gemini model %s/%s via fallback heuristics",
                provider, model_name
            )
            return {
                "strict_mode": False,  # Gemini doesn't want additionalProperties: false
                "no_additional_properties": True,  # Remove additionalProperties entirely
                "no_anyof": True,  # Remove anyOf/oneOf/allOf
                "no_default_values": False,
                "max_schema_depth": None,
            }

        # Groq models (direct provider)
        if provider_lower == "groq":
            logger.debug(
                "[SCHEMA_ADAPTER] Detected Groq model %s/%s via fallback heuristics",
                provider, model_name
            )
            return {
                "strict_mode": True,
                "no_additional_properties": False,
                "no_anyof": True,
                "no_default_values": False,
                "max_schema_depth": None,
            }

        # OpenRouter models that may route to strict providers
        if provider_lower == "openrouter":
            # These model families often route to strict providers
            strict_families = ["openai/", "meta-llama/", "mistralai/", "qwen/"]
            if any(model_lower.startswith(prefix) for prefix in strict_families):
                logger.debug(
                    "[SCHEMA_ADAPTER] Detected strict OpenRouter model %s/%s via fallback heuristics",
                    provider, model_name
                )
                return {
                    "strict_mode": True,
                    "no_additional_properties": False,
                    "no_anyof": True,
                    "no_default_values": False,
                    "max_schema_depth": None,
                }

        # No fallback needed - use permissive defaults
        return None

    @classmethod
    def get_schema_requirements(cls, provider: str, model_name: str) -> Dict[str, Any]:
        """
        Get schema requirements for a model.

        Priority:
        1. Database (ProviderModel.capability_data.schema_requirements)
        2. Fallback heuristics (for known provider patterns)
        3. Permissive defaults (no adaptation)

        Args:
            provider: Provider name (e.g., "openrouter", "gemini")
            model_name: Model name (e.g., "google/gemini-2.0-flash")

        Returns:
            Dict with requirement flags
        """
        try:
            from modules.providers.capability_data import get_capability_manager

            cap_manager = get_capability_manager()
            requirements = cap_manager.get_schema_requirements(provider, model_name)

            # Check if we got real data from database or just defaults
            has_real_data = any([
                requirements.strict_mode,
                requirements.no_additional_properties,
                requirements.no_anyof,
                requirements.no_default_values,
                requirements.max_schema_depth is not None,
            ])

            if has_real_data:
                return {
                    "strict_mode": requirements.strict_mode,
                    "no_additional_properties": requirements.no_additional_properties,
                    "no_anyof": requirements.no_anyof,
                    "no_default_values": requirements.no_default_values,
                    "max_schema_depth": requirements.max_schema_depth,
                }

            # Database returned defaults - try fallback heuristics
            fallback = cls._get_fallback_requirements(provider, model_name)
            if fallback:
                logger.info(
                    "[SCHEMA_ADAPTER] Using fallback requirements for %s/%s "
                    "(model not in database with schema_requirements)",
                    provider, model_name
                )
                return fallback

            # No database data and no fallback match - use permissive defaults
            return {
                "strict_mode": False,
                "no_additional_properties": False,
                "no_anyof": False,
                "no_default_values": False,
                "max_schema_depth": None,
            }

        except Exception as e:
            logger.warning(
                "[SCHEMA_ADAPTER] Failed to get requirements for %s/%s: %s. Trying fallback.",
                provider, model_name, e
            )
            # Try fallback even on exception
            fallback = cls._get_fallback_requirements(provider, model_name)
            if fallback:
                return fallback

            return {
                "strict_mode": False,
                "no_additional_properties": False,
                "no_anyof": False,
                "no_default_values": False,
                "max_schema_depth": None,
            }

    @classmethod
    def adapt_schema(
        cls,
        schema: Dict[str, Any],
        provider: str,
        model_name: str
    ) -> SchemaAdaptationResult:
        """
        Adapt a schema based on model capabilities.

        Args:
            schema: JSON Schema to adapt
            provider: Provider name
            model_name: Model name

        Returns:
            SchemaAdaptationResult with adapted schema and changes list
        """
        requirements = cls.get_schema_requirements(provider, model_name)

        result = cls._default_adapter.adapt(
            schema,
            strict_mode=requirements["strict_mode"],
            no_additional_properties=requirements["no_additional_properties"],
            no_anyof=requirements["no_anyof"],
            no_default_values=requirements["no_default_values"],
            max_schema_depth=requirements["max_schema_depth"],
        )

        if result.was_modified:
            logger.info(
                "[SCHEMA_ADAPTER] Adapted schema for %s/%s: %d changes (%s)",
                provider, model_name, len(result.changes_made),
                ", ".join(result.changes_made[:5]) + ("..." if len(result.changes_made) > 5 else "")
            )

        return result

    @classmethod
    def needs_schema_adaptation(cls, provider: str, model_name: str) -> bool:
        """
        Check if a model requires schema adaptation.

        This is useful for early exit when no adaptation is needed.
        """
        requirements = cls.get_schema_requirements(provider, model_name)
        return any([
            requirements["strict_mode"],
            requirements["no_additional_properties"],
            requirements["no_anyof"],
            requirements["no_default_values"],
            requirements["max_schema_depth"] is not None,
        ])


# Convenience functions for backward compatibility
def clean_tool_schema_for_provider(
    schema: Dict[str, Any],
    provider: str,
    model: str
) -> Dict[str, Any]:
    """
    Convenience function to clean a tool schema for a provider.

    This replaces the old is_gemini_model() and needs_strict_schema_cleaning()
    pattern with capability-driven adaptation.
    """
    result = SchemaAdapterRegistry.adapt_schema(schema, provider, model)
    return result.schema


def prepare_tools_for_provider_capability_driven(
    tools: List[Any],
    provider: str,
    model: str
) -> List[Any]:
    """
    Prepare tools for a provider using capability-driven schema adaptation.

    This is the new entry point that should replace prepare_tools_for_provider
    in graph_factory.py.

    Args:
        tools: List of LangChain tool objects
        provider: Provider name
        model: Model name

    Returns:
        List of tools with adapted schemas
    """
    if not tools:
        return tools

    # Check if any adaptation is needed
    if not SchemaAdapterRegistry.needs_schema_adaptation(provider, model):
        logger.debug(
            "[SCHEMA_ADAPTER] No schema adaptation needed for %s/%s",
            provider, model
        )
        return tools

    from langchain_core.tools import StructuredTool
    from pydantic import create_model, Field
    from typing import Optional

    requirements = SchemaAdapterRegistry.get_schema_requirements(provider, model)
    adapted_tools = []

    for tool in tools:
        try:
            # Get the original function - prefer .func (the underlying callable)
            # over .invoke (which has a different signature: invoke(input, config=None))
            has_func = hasattr(tool, 'func') and tool.func is not None
            original_func = tool.func if has_func else tool.invoke

            # Create wrapper that handles both dict and kwargs
            # Note: tool.invoke expects invoke(input_dict) while tool.func expects func(**kwargs)
            def make_wrapper(func, use_invoke_signature=False):
                def wrapper(**kwargs):
                    if use_invoke_signature:
                        # invoke() expects a single dict argument, not **kwargs
                        return func(kwargs)
                    try:
                        return func(**kwargs)
                    except TypeError as e:
                        # Only fall back to dict call for signature mismatches, not for
                        # unexpected keyword arguments (which indicate a real bug)
                        error_msg = str(e)
                        if "unexpected keyword argument" in error_msg:
                            # This is a real bug - don't mask it
                            logger.error(
                                f"[SCHEMA_ADAPTER] Tool function received unexpected argument: {e}. "
                                f"This likely indicates a context injection bug."
                            )
                            raise
                        # Fall back to dict call for other TypeError cases
                        # (e.g., missing positional argument)
                        return func(kwargs)
                return wrapper

            wrapped_func = make_wrapper(original_func, use_invoke_signature=not has_func)

            # Clean the args schema if present
            args_schema = None
            if hasattr(tool, 'args_schema') and tool.args_schema:
                try:
                    # Get the original schema and adapt it
                    original_schema = tool.args_schema.model_json_schema()
                    result = SchemaAdapterRegistry.adapt_schema(original_schema, provider, model)

                    if result.was_modified:
                        # Create a dynamic Pydantic model with adapted schema
                        properties = result.schema.get("properties", {})
                        required = set(result.schema.get("required", []))

                        field_definitions = {}
                        for field_name, field_info in properties.items():
                            field_type = str  # Default to string
                            field_default = ... if field_name in required else None
                            field_desc = field_info.get("description", "")

                            # Map JSON Schema types to Python types
                            json_type = field_info.get("type", "string")
                            type_map = {
                                "integer": int,
                                "number": float,
                                "boolean": bool,
                                "array": list,
                                "object": dict,
                            }
                            field_type = type_map.get(json_type, str)

                            if field_name not in required:
                                field_type = Optional[field_type]

                            field_definitions[field_name] = (
                                field_type,
                                Field(default=field_default, description=field_desc)
                            )

                        if field_definitions:
                            args_schema = create_model(f"{tool.name}Args", **field_definitions)

                except Exception as e:
                    logger.warning(
                        "[SCHEMA_ADAPTER] Failed to adapt schema for tool %s: %s",
                        tool.name, e
                    )
                    args_schema = None

            # Create the adapted tool
            adapted_tool = StructuredTool.from_function(
                func=wrapped_func,
                name=tool.name,
                description=tool.description or f"Tool: {tool.name}",
                args_schema=args_schema
            )
            adapted_tools.append(adapted_tool)
            logger.debug("[SCHEMA_ADAPTER] Adapted tool: %s", tool.name)

        except Exception as e:
            logger.error(
                "[SCHEMA_ADAPTER] Failed to adapt tool %s, using original: %s",
                tool.name, e
            )
            adapted_tools.append(tool)

    logger.info(
        "[SCHEMA_ADAPTER] Adapted %d tools for %s/%s",
        len(adapted_tools), provider, model
    )
    return adapted_tools
