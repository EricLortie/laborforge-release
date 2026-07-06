"""
Provider Capability Data Management

This module provides model capability detection from the database.

The ProviderModel table is the single source of truth, populated by:
- Provider API discovery (list_models)
- Admin updates through the UI

Models must be discovered before they can be selected in the app.
If a model isn't in the database, it can't be used - that's by design.
"""

import logging
from typing import List, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class ResponseFormat:
    """
    Describes how a model formats its responses, especially chain-of-thought.

    Different models output reasoning in different formats:
    - plain: No special formatting, direct response
    - thinking_tags: Uses <thinking>...</thinking> blocks (Claude, DeepSeek)
    - structured_cot: Uses markers like analysis/assistantfinal (some OpenRouter models)
    - xml_tags: Uses custom XML tags for reasoning
    """
    format_type: str = "plain"  # "plain", "thinking_tags", "structured_cot", "xml_tags"
    cot_start_markers: Optional[List[str]] = None  # e.g., ["<thinking>", "analysis"]
    cot_end_markers: Optional[List[str]] = None    # e.g., ["</thinking>", "assistantfinal"]
    extraction_strategy: str = "none"  # "none", "strip_tags", "final_marker", "regex"


@dataclass
class SchemaRequirements:
    """
    Describes JSON Schema requirements/limitations for a model's tool calling.

    Different providers have different JSON Schema support:
    - OpenAI: Full JSON Schema support
    - Gemini: No additionalProperties, no anyOf/oneOf
    - Groq: Strict mode, no complex unions
    """
    strict_mode: bool = False  # Requires additionalProperties: false
    no_additional_properties: bool = False  # Must remove additionalProperties entirely
    no_anyof: bool = False  # Must flatten anyOf/oneOf constructs
    no_default_values: bool = False  # Must remove default values
    max_schema_depth: Optional[int] = None  # Maximum nesting depth allowed


@dataclass
class ModelCapabilityInfo:
    """Canonical model capability information."""
    model_name: str
    provider: str
    supports_function_calling: bool
    supports_streaming: bool
    supports_vision: bool
    supports_audio: bool
    context_window: Optional[int] = None
    max_output_tokens: Optional[int] = None
    source: str = "default"  # "database" or "default" (fallback)
    last_updated: Optional[str] = None
    verification_url: Optional[str] = None
    # Response processing and schema adaptation
    response_format: Optional[ResponseFormat] = None
    schema_requirements: Optional[SchemaRequirements] = None
    # Temperature constraints (None = use provider/model defaults)
    min_temperature: Optional[float] = None  # e.g., 1.0 for o1/o3 (only supports 1.0)
    max_temperature: Optional[float] = None  # e.g., 1.0 for o1/o3, 2.0 for most models
    # Token configuration
    default_max_tokens: Optional[int] = None  # Standard completion max_tokens
    reasoning_max_tokens: Optional[int] = None  # Higher limit for reasoning models


class CapabilityDataManager:
    """
    Manages model capability detection from the database.

    The ProviderModel table is the single source of truth.
    Models are discovered through provider APIs and stored there.
    """

    def __init__(self):
        # Database session will be obtained on-demand to avoid import cycles
        self._db_session = None

    def _get_db_session(self):
        """Get a database session on-demand."""
        if self._db_session is None:
            try:
                from modules.database import SessionLocal
                self._db_session = SessionLocal()
            except Exception as e:
                logger.debug(f"Could not create database session: {e}")
                return None
        return self._db_session

    def _query_database(self, provider: str, model_name: str) -> Optional[ModelCapabilityInfo]:
        """
        Query the ProviderModel table for model capabilities.

        This is the primary source of truth, populated by:
        - Provider API discovery
        - Admin agent research
        - Manual updates
        """
        db = self._get_db_session()
        if not db:
            return None

        try:
            from modules.models import ProviderModel

            # Try exact match first
            record = db.query(ProviderModel).filter(
                ProviderModel.provider == provider,
                ProviderModel.model_name == model_name,
                ProviderModel.is_available == True
            ).first()

            # If not found, try without provider prefix in model_name
            if not record and "/" in model_name:
                short_name = model_name.split("/")[-1]
                record = db.query(ProviderModel).filter(
                    ProviderModel.provider == provider,
                    ProviderModel.model_name == short_name,
                    ProviderModel.is_available == True
                ).first()

            if not record:
                return None

            # Extract response_format from extended_metadata if present
            response_format = None
            schema_requirements = None
            if record.extended_metadata:
                rf_data = record.extended_metadata.get("response_format")
                if rf_data:
                    response_format = self._parse_response_format(rf_data)
                sr_data = record.extended_metadata.get("schema_requirements")
                if sr_data:
                    schema_requirements = self._parse_schema_requirements(sr_data)

            # Determine if this is a reasoning model based on extended_metadata
            reasoning_max_tokens = None
            if record.extended_metadata:
                reasoning_max_tokens = record.extended_metadata.get("reasoning_max_tokens")

            return ModelCapabilityInfo(
                model_name=model_name,
                provider=provider,
                supports_function_calling=record.supports_function_calling or False,
                supports_streaming=record.supports_streaming if record.supports_streaming is not None else True,
                supports_vision=record.supports_vision or False,
                supports_audio=record.supports_audio_input or record.supports_audio_output or False,
                context_window=record.context_window,
                max_output_tokens=record.max_output_tokens,
                source="database",
                last_updated=record.updated_at.isoformat() if record.updated_at else None,
                verification_url=record.verification_url,
                response_format=response_format,
                schema_requirements=schema_requirements,
                min_temperature=record.min_temperature,
                max_temperature=record.max_temperature,
                default_max_tokens=record.extended_metadata.get("default_max_tokens") if record.extended_metadata else None,
                reasoning_max_tokens=reasoning_max_tokens,
            )

        except Exception as e:
            logger.debug(f"Database query failed for {provider}/{model_name}: {e}")
            return None

    def get_model_capabilities(
        self,
        provider: str,
        model_name: str,
        provider_api_data: Optional[List[str]] = None
    ) -> ModelCapabilityInfo:
        """
        Get model capabilities from the database.

        Models should exist in ProviderModel table from discovery.
        If not found, logs a warning and returns safe defaults.
        """
        db_result = self._query_database(provider, model_name)
        if db_result:
            return db_result

        # Model not in database - common after reset before model sync task runs.
        # This is NOT a breaking issue - we use safe defaults that work fine.
        # The periodic model sync task will populate this data for analytics/pricing.
        logger.info(
            f"Model {provider}/{model_name} not in analytics DB (pending sync). "
            f"Using safe defaults - functionality unaffected."
        )
        return ModelCapabilityInfo(
            model_name=model_name,
            provider=provider,
            supports_function_calling=True,
            supports_streaming=True,
            supports_vision=False,
            supports_audio=False,
            source="default"
        )

    def _parse_response_format(self, data: Optional[dict]) -> Optional[ResponseFormat]:
        """Parse response_format from capability data."""
        if not data:
            return None
        return ResponseFormat(
            format_type=data.get("type", "plain"),
            cot_start_markers=data.get("cot_start_markers"),
            cot_end_markers=data.get("cot_end_markers"),
            extraction_strategy=data.get("extraction_strategy", "none")
        )

    def _parse_schema_requirements(self, data: Optional[dict]) -> Optional[SchemaRequirements]:
        """Parse schema_requirements from capability data."""
        if not data:
            return None
        return SchemaRequirements(
            strict_mode=data.get("strict_mode", False),
            no_additional_properties=data.get("no_additional_properties", False),
            no_anyof=data.get("no_anyof", False),
            no_default_values=data.get("no_default_values", False),
            max_schema_depth=data.get("max_schema_depth")
        )

    def get_response_format(self, provider: str, model_name: str) -> ResponseFormat:
        """Get response format for a model from database."""
        caps = self.get_model_capabilities(provider, model_name)
        return caps.response_format or ResponseFormat()

    def get_schema_requirements(self, provider: str, model_name: str) -> SchemaRequirements:
        """Get schema requirements for a model from database."""
        caps = self.get_model_capabilities(provider, model_name)
        return caps.schema_requirements or SchemaRequirements()

    def is_reasoning_model(self, provider: str, model_name: str) -> bool:
        """
        Check if a model uses internal reasoning tokens (chain-of-thought).

        Reasoning models like o1, o3, deepseek-r1, gpt-oss, and qwq use internal
        tokens for reasoning before producing visible output. This affects:
        - max_tokens requirements (need higher limits)
        - Response processing (LiteLLM separates content from reasoning_content)
        - Token usage reporting (reasoning_tokens vs completion_tokens)

        Detection uses two strategies:
        1. Our capability data (response_format.format_type)
        2. LiteLLM's supports_reasoning() as fallback (catches models we haven't configured)

        Args:
            provider: The provider name (e.g., "openai", "openrouter")
            model_name: The model name (e.g., "o1", "gpt-4o")

        Returns:
            True if the model uses internal reasoning tokens
        """
        # First check our capability data
        caps = self.get_model_capabilities(provider, model_name)
        if caps.response_format and caps.response_format.format_type != "plain":
            return True

        # Fallback: use LiteLLM's built-in detection
        # This catches reasoning models we haven't explicitly configured
        try:
            import litellm
            if hasattr(litellm, 'supports_reasoning'):
                # LiteLLM expects provider/model format
                litellm_model = f"{provider}/{model_name}"
                return litellm.supports_reasoning(model=litellm_model)
        except Exception:
            pass  # Fail gracefully if LiteLLM not available

        return False

    def supports_function_calling(self, provider: str, model_name: str) -> bool:
        """
        Check if a model supports function/tool calling.

        Uses LiteLLM's native detection as primary source, falls back to our database.

        Args:
            provider: The provider name
            model_name: The model name

        Returns:
            True if the model supports function calling
        """
        # Try LiteLLM's native detection first (most up-to-date)
        try:
            import litellm
            if hasattr(litellm, 'supports_function_calling'):
                litellm_model = f"{provider}/{model_name}"
                return litellm.supports_function_calling(model=litellm_model)
        except Exception:
            pass

        # Fallback to our capability database
        caps = self.get_model_capabilities(provider, model_name)
        return caps.supports_function_calling

    def get_litellm_model_info(self, provider: str, model_name: str) -> Optional[dict]:
        """
        Get model info from LiteLLM's model registry.

        This provides access to LiteLLM's comprehensive model database including:
        - max_tokens, max_input_tokens, max_output_tokens
        - input/output cost per token
        - supports_vision, supports_function_calling
        - supports_parallel_function_calling
        - mode (chat, completion, embedding)

        Args:
            provider: The provider name
            model_name: The model name

        Returns:
            Dict with model info or None if not available
        """
        try:
            import litellm
            litellm_model = f"{provider}/{model_name}"
            return litellm.get_model_info(litellm_model)
        except Exception as e:
            logger.debug(f"Could not get LiteLLM model info for {provider}/{model_name}: {e}")
            return None

    def supports_reasoning_effort(self, provider: str, model_name: str) -> bool:
        """
        Check if a model supports the reasoning_effort parameter.

        Some models (Gemini 2.0 Flash Thinking, DeepSeek) support controlling
        reasoning intensity via reasoning_effort parameter.

        Args:
            provider: The provider name
            model_name: The model name

        Returns:
            True if the model supports reasoning_effort parameter
        """
        model_info = self.get_litellm_model_info(provider, model_name)
        if model_info:
            return model_info.get("supports_reasoning_effort", False)

        # Known models that support reasoning_effort
        known_reasoning_effort_models = {
            "gemini-2.0-flash-thinking",
            "gemini-2.5",
            "deepseek-reasoner",
            "deepseek-r1",
        }
        model_lower = model_name.lower()
        return any(known in model_lower for known in known_reasoning_effort_models)

    def get_temperature_range(self, provider: str, model_name: str) -> Tuple[float, float]:
        """
        Get the valid temperature range for a model.

        Different models have different temperature constraints:
        - o1, o3: Only temperature=1.0 is supported
        - Most models: 0.0 to 2.0
        - Claude: 0.0 to 1.0
        - Some models: Custom ranges

        Args:
            provider: The provider name
            model_name: The model name

        Returns:
            Tuple of (min_temperature, max_temperature)
        """
        caps = self.get_model_capabilities(provider, model_name)

        # Use explicit constraints if available
        min_t = caps.min_temperature if caps.min_temperature is not None else 0.0
        max_t = caps.max_temperature if caps.max_temperature is not None else 2.0

        return (min_t, max_t)

    def get_recommended_max_tokens(self, provider: str, model_name: str) -> int:
        """
        Get the recommended max_tokens for a model.

        Reasoning models need significantly higher max_tokens because they
        consume tokens for internal reasoning before producing visible output.

        Priority:
        1. reasoning_max_tokens (if model is a reasoning model)
        2. default_max_tokens (if explicitly set)
        3. max_output_tokens (capped at 8192 for safety)
        4. Default of 4096

        Args:
            provider: The provider name
            model_name: The model name

        Returns:
            Recommended max_tokens value
        """
        caps = self.get_model_capabilities(provider, model_name)

        # For reasoning models, use the higher reasoning limit
        if self.is_reasoning_model(provider, model_name):
            if caps.reasoning_max_tokens:
                return caps.reasoning_max_tokens
            # Fallback: use max_output_tokens if available, or high default
            if caps.max_output_tokens:
                return caps.max_output_tokens
            return 16384  # High default for reasoning models

        # For standard models
        if caps.default_max_tokens:
            return caps.default_max_tokens

        # Fallback to max_output_tokens (capped) or default
        if caps.max_output_tokens:
            return min(caps.max_output_tokens, 8192)

        return 4096  # Conservative default for standard models

    def validate_temperature(self, provider: str, model_name: str, temperature: float) -> float:
        """
        Validate and clamp temperature to the model's valid range.

        Args:
            provider: The provider name
            model_name: The model name
            temperature: The requested temperature

        Returns:
            Clamped temperature within the model's valid range
        """
        min_t, max_t = self.get_temperature_range(provider, model_name)

        if temperature < min_t:
            logger.warning(
                f"Temperature {temperature} below minimum {min_t} for {provider}/{model_name}. "
                f"Clamping to {min_t}."
            )
            return min_t
        elif temperature > max_t:
            logger.warning(
                f"Temperature {temperature} above maximum {max_t} for {provider}/{model_name}. "
                f"Clamping to {max_t}."
            )
            return max_t

        return temperature

    def close(self):
        """Close the database session if open."""
        if self._db_session:
            try:
                self._db_session.close()
            except Exception:
                pass
            self._db_session = None


# Global instance
_capability_manager = None


def get_capability_manager() -> CapabilityDataManager:
    """Get the global capability manager instance."""
    global _capability_manager
    if _capability_manager is None:
        _capability_manager = CapabilityDataManager()
    return _capability_manager
