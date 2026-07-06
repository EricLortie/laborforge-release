# laborforge/modules/utils.py

#!/usr/bin/env python3
"""
Utility functions: config loader, embedding tools, and vector DB setup.
"""

import os
import json
import logging
import yaml
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError, Field
from modules.base import utc_now
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Import moved to function to avoid circular import

# --------------------------------------------------------------------------
# COMMON UTILITIES
# --------------------------------------------------------------------------
def utcnow() -> datetime:
    """Return current UTC datetime (timezone-aware).

    Deprecated alias — use modules.base.utc_now.
    """
    return utc_now()


def safe_str(v: Any) -> str:
    """
    Safely convert any value to string.

    Returns empty string for None or on conversion failure.
    """
    if v is None:
        return ""
    try:
        return str(v)
    except Exception:
        return ""


def clip(s: str, max_len: int) -> str:
    """
    Truncate string to max length, adding ellipsis if needed.

    Args:
        s: String to truncate
        max_len: Maximum length (including ellipsis)

    Returns:
        Truncated string with "..." suffix if it was truncated
    """
    s = (s or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 3].rstrip() + "..."


def safe_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    """
    Safely convert any value to int.

    Args:
        value: Value to convert
        default: Default value if conversion fails (None if not specified)

    Returns:
        Integer value or default if conversion fails

    Examples:
        >>> safe_int("42")
        42
        >>> safe_int("not a number")
        None
        >>> safe_int("not a number", 0)
        0
        >>> safe_int(None, 10)
        10
    """
    if value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def safe_image_url(value: Any) -> Optional[str]:
    """
    Validate a URL for use as an image src.

    Accept:
    - absolute http(s) URLs
    - site-relative URLs beginning with "/"

    Reject everything else (including javascript:, data:, and bare relative paths).

    Args:
        value: URL string to validate

    Returns:
        Validated URL string or None if invalid
    """
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v:
        return None
    if v.startswith(("https://", "http://", "/")):
        return v
    return None


def parse_csv_list(
    value: Optional[str],
    lowercase: bool = False,
) -> List[str]:
    """
    Parse a comma-separated string into a list of cleaned strings.

    Args:
        value: Comma-separated string (e.g., "a, b, c")
        lowercase: Whether to lowercase all items

    Returns:
        List of stripped, non-empty strings

    Examples:
        >>> parse_csv_list("a, b, c")
        ['a', 'b', 'c']
        >>> parse_csv_list("A, B", lowercase=True)
        ['a', 'b']
        >>> parse_csv_list("")
        []
    """
    if not value:
        return []
    items = []
    for part in str(value).split(","):
        cleaned = part.strip()
        if cleaned:
            items.append(cleaned.lower() if lowercase else cleaned)
    return items


def format_display_name(
    name: str,
    remove_prefixes: bool = True,
    remove_npm_scope: bool = False,
    split_on_slash: bool = False,
) -> str:
    """
    Format a name into a human-readable display name.

    Useful for MCP servers, packages, and model names.

    Args:
        name: Raw name to format
        remove_prefixes: Remove common prefixes like "mcp-server-", "server-", "mcp-"
        remove_npm_scope: Remove npm scope prefix like "@scope/"
        split_on_slash: Take only the last part when split by "/"

    Returns:
        Formatted display name in title case
    """
    import re

    if not name:
        return ""

    # Split on slash and take last part (for model names like "provider/model")
    if split_on_slash and "/" in name:
        name = name.split("/")[-1]

    # Remove npm scope (@scope/)
    if remove_npm_scope:
        name = re.sub(r"^(@[^/]+/)?", "", name)

    # Remove common prefixes
    if remove_prefixes:
        name = re.sub(r"^(mcp-server-|server-|mcp-)", "", name, flags=re.IGNORECASE)

    # Convert dashes and underscores to spaces, then title case
    name = re.sub(r"[-_]", " ", name)
    return name.title()


def parse_time_range(time_range: str, default_days: int = 7) -> "timedelta":
    """
    Parse time range string to timedelta.

    Supports multiple formats:
    - Hours: "1h", "6h", "24h"
    - Days: "7d", "30d", "90d"
    - Weeks: "1w" (converts to 7 days)
    - Months: "1m", "3m" (converts to 30/90 days)

    Args:
        time_range: Time range string (e.g., "7d", "1w", "24h")
        default_days: Default days if parsing fails

    Returns:
        timedelta object
    """
    from datetime import timedelta

    if not time_range:
        return timedelta(days=default_days)

    time_range = time_range.lower().strip()

    # Static mappings for common values
    static_mapping = {
        "1w": timedelta(days=7),
        "7d": timedelta(days=7),
        "1m": timedelta(days=30),
        "30d": timedelta(days=30),
        "3m": timedelta(days=90),
        "90d": timedelta(days=90),
    }

    if time_range in static_mapping:
        return static_mapping[time_range]

    # Dynamic parsing for arbitrary values
    try:
        if time_range.endswith('h'):
            hours = int(time_range[:-1])
            return timedelta(hours=hours)
        elif time_range.endswith('d'):
            days = int(time_range[:-1])
            return timedelta(days=days)
        elif time_range.endswith('w'):
            weeks = int(time_range[:-1])
            return timedelta(days=weeks * 7)
        elif time_range.endswith('m'):
            months = int(time_range[:-1])
            return timedelta(days=months * 30)
    except (ValueError, TypeError):
        pass

    return timedelta(days=default_days)


def safe_int_env(env_var: str, default: int) -> int:
    """
    Safely get an integer from an environment variable.

    Handles the case where an env var is SET but EMPTY (e.g., VAR='' or VAR=)
    which causes os.getenv() to return '' instead of None.

    Args:
        env_var: Environment variable name
        default: Default value if not set or empty

    Returns:
        Integer value from env var or default
    """
    import os
    value = os.getenv(env_var)
    if value is None or value.strip() == '':
        return default
    try:
        return int(value)
    except ValueError:
        return default


# --------------------------------------------------------------------------
# ENVIRONMENT
# --------------------------------------------------------------------------
# load any .env keys (e.g. OPENAI_API_KEY, ANTHROPIC_API_KEY)
load_dotenv()

# --------------------------------------------------------------------------
# PROVIDER UTILITIES
# --------------------------------------------------------------------------
def extract_provider_from_model(model_name: str) -> str:
    """
    Extract the provider name from a model string.
    
    Args:
        model_name: Model string in format 'provider:model_name' or just 'model_name'
        
    Returns:
        Provider name (e.g., 'huggingface', 'openai', 'anthropic')
        
    Examples:
        >>> extract_provider_from_model('huggingface:BAAI/bge-small-en-v1.5')
        'huggingface'
        >>> extract_provider_from_model('gpt-4')
        'openai'  # Default fallback
    """
    if not model_name or model_name == 'unknown':
        return 'unknown'
    
    # Handle different model naming patterns
    if model_name.startswith('huggingface:'):
        return 'huggingface'
    elif model_name.startswith('openai:'):
        return 'openai'
    elif model_name.startswith('anthropic:'):
        return 'anthropic'
    elif model_name.startswith('gemini:'):
        return 'gemini'
    elif model_name.startswith('ollama:'):
        return 'ollama'
    elif model_name.startswith('groq:'):
        return 'groq'
    elif model_name.startswith('cohere:'):
        return 'cohere'
    elif model_name.startswith('together:'):
        return 'together'
    elif model_name.startswith('perplexity:'):
        return 'perplexity'
    else:
        # Default to huggingface for models without explicit provider prefix
        # This is a reasonable default since most open-source models are on HuggingFace
        return 'huggingface'

# --------------------------------------------------------------------------
# CONFIG SCHEMA (Pydantic)
# --------------------------------------------------------------------------
class ProviderConfig(BaseModel):
    api_key_env: str
    client_class: str
    chat_model: Optional[str] = None
    embedding_model: Optional[str] = None

class ModelInfo(BaseModel):
    name: str
    display_name: str
    capabilities: List[str]
    input_types: List[str]
    output_types: List[str]

class DatabaseConfig(BaseModel):
    url: str
    echo: bool = False

class APISettings(BaseModel):
    host: str
    port: int
    reload: bool
    timeout_s: int

class ContentSettings(BaseModel):
    allowed_extensions: List[str]
    max_size_mb: int

class TasksConfig(BaseModel):
    default_poll_interval: int
    require_approval_by_default: bool
    approval_threshold: float

class AgentDefaults(BaseModel):
    default_confidence: float
    default_memory_scope: str

class UIConfig(BaseModel):
    page_size: int
    theme: str
    language: str

class LoggingConfig(BaseModel):
    level: str
    langchain_tracing: bool

class FeaturesConfig(BaseModel):
    enable_debates: bool
    enable_rlhf: bool

class LocalDevConfig(BaseModel):
    enabled: bool = False
    provider: str = ""
    endpoint: str = ""
    models_path: str | None = None


class ProviderSettings(BaseModel):
    enabled: bool = False
    api_key: Optional[str] = None
    endpoint: Optional[str] = None
    # Add other fields as needed

class Settings(BaseModel):
    #  General defaults 
    default_agent: str
    llm_provider: str

    # Default models for different interaction types
    default_model_text_generation: str | None = None
    default_model_embedding: str | None = None
    default_model_image_gen: str | None = None
    default_model_multimodal_input: str | None = None
    default_model_reasoning: str | None = None
    
    # New capability-based default models
    default_model_image_analysis: str | None = None
    default_model_audio_gen: str | None = None
    default_model_audio_transcription: str | None = None
    default_model_video_gen: str | None = None
    default_model_video_analysis: str | None = None
    default_model_code_gen: str | None = None

    #  Providers & models 
    providers: Dict[str, ProviderConfig]
    available_models: Dict[str, List[ModelInfo]]

    local_dev: LocalDevConfig = Field(default_factory=LocalDevConfig)

    # New: Per-provider config for toggles and API keys
    providers_config: Dict[str, ProviderSettings] = Field(default_factory=dict)

    vector_store: str
    vector_store_config: Dict[str, Any]

    database: DatabaseConfig
    api: APISettings
    content: ContentSettings

    approval_required_actions: List[str]
    tasks: TasksConfig
    agents: AgentDefaults

    ui: UIConfig
    logging: LoggingConfig
    features: FeaturesConfig

    class Config:
        from_attributes = True

# --------------------------------------------------------------------------
# DEFAULT MODEL SELECTION
# --------------------------------------------------------------------------
def get_default_model(interaction_type: str, config: Dict[str, Any]) -> tuple[str, str]:
    """
    Get the default provider and model for a given interaction type.
    
    Args:
        interaction_type: One of 'text_generation', 'embedding', 'image_gen', 
                        'multimodal_input', 'reasoning'
        config: The loaded configuration
    
    Returns:
        Tuple of (provider, model_name)
    """
    settings = Settings.model_validate(config)
    
    # Get the default provider
    default_provider = settings.llm_provider
    
    # Map interaction type to the corresponding default model field
    model_field_map = {
        'text_generation': 'default_model_text_generation',
        'embedding': 'default_model_embedding', 
        'image_gen': 'default_model_image_gen',
        'multimodal_input': 'default_model_multimodal_input',
        'reasoning': 'default_model_reasoning'
    }
    
    if interaction_type not in model_field_map:
        raise ValueError(f"Unknown interaction type: {interaction_type}")
    
    model_field = model_field_map[interaction_type]
    default_model = getattr(settings, model_field)
    
    if not default_model:
        # Fallback to provider's default model if no specific default is set
        provider_config = settings.providers.get(default_provider)
        if provider_config:
            if interaction_type == 'embedding':
                default_model = provider_config.embedding_model
            elif interaction_type == 'reasoning':
                # reasoning_model might not exist, fallback to chat_model
                default_model = getattr(provider_config, 'reasoning_model', None) or provider_config.chat_model
            else:
                default_model = provider_config.chat_model
    
    if not default_model:
        raise RuntimeError(f"No default model configured for {interaction_type} with provider {default_provider}")
    
    return default_provider, default_model


# --------------------------------------------------------------------------
# EMBEDDINGS
# --------------------------------------------------------------------------
def get_embedding(
    text: str,
    provider: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    ecosystem_id: Optional[int] = None,
    *,
    operation: Optional[str] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> List[float]:
    """Get embedding for text using the specified provider or default.

    MULTI-TENANT: Respects ecosystem-specific embedding configuration.

    Args:
        text: Text to embed
        provider: Optional provider name override
        config: Optional config dict (deprecated, use ecosystem_id instead)
        ecosystem_id: Ecosystem ID for multi-tenant config lookup.
                      Defaults to admin ecosystem for backwards compatibility.
        operation: Optional tag for cost attribution (e.g. ``"prompt_budget"``,
                   ``"ontology_lookup"``). Lands as ``request_metadata.task_id``
                   on the resulting ``UnifiedCostRecord``. Defaults to
                   ``"embedding_legacy_utils"`` — non-empty so the
                   attribution-quality integrity check accepts it.
        agent_id: Optional agent making the request — populates the cost
                  row's primary attribution. Pass it when the caller has
                  agent context.
        conversation_id: Optional conversation context for cost attribution.

    Returns:
        Embedding vector as list of floats

    Attribution
    -----------
    Before this fix, the function went straight from ``get_llm_client`` to
    ``client.embeddings(text)`` without wrapping in ``call_context``. Every
    call wrote a ``UnifiedCostRecord`` with ``request_metadata`` carrying
    only litellm's own breadcrumbs and no ``task_id``/``operation`` —
    failing the attribution-quality integrity check. Observed live: 100%
    of unattributed records over 2-hour windows came from this single
    function via embedding calls from ``prompt_budget``, ``ontology_service``,
    ``capability_detector``, and the admin/test routes.

    Callers should pass an ``operation`` tag (and ``agent_id`` /
    ``conversation_id`` when available) for the row to attribute to the
    correct subsystem instead of falling back to the default.
    """
    # NO MORE load_config() - Use database only
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.litellm_cost_callback import call_context

    try:
        # Get configuration from database
        config_manager = CascadingConfigManager()
        # Use provided ecosystem_id, or fall back to admin ecosystem for backwards compatibility
        effective_ecosystem_id = ecosystem_id if ecosystem_id is not None else ADMIN_ECOSYSTEM_ID

        # Determine provider and embedding model
        embedding_model_name = None

        if provider:
            # Caller specified a provider - use provider's default embedding model
            provider_config = config_manager.get_provider_config(effective_ecosystem_id, provider)
            embedding_model_name = provider_config.get("embedding_model") or provider_config.get("default_embedding_model")
        else:
            # Get default embedding model from ecosystem settings (capability_models.embedding)
            embedding_model = config_manager.get_vector_setting(
                effective_ecosystem_id, 'default_embedding_model', None
            )

            if embedding_model and ':' in embedding_model:
                # Extract provider from "provider:model" format (e.g., "openrouter:openai/text-embedding-3-small")
                provider, embedding_model_name = embedding_model.split(':', 1)
            else:
                raise RuntimeError(
                    f"No embedding model configured for ecosystem {effective_ecosystem_id}. "
                    "Configure it in Settings → Model Configuration → Embedding."
                )

            # Get provider config for the determined provider
            provider_config = config_manager.get_provider_config(effective_ecosystem_id, provider)

        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("chat_model"),
                    "embedding_model": embedding_model_name or provider_config.get("embedding_model"),
                    "reasoning_model": provider_config.get("reasoning_model")
                }
            }
        }

        # Get LLM client and generate embedding inside call_context so the
        # litellm cost callback writes the row with primary attribution.
        # `operation` lands as request_metadata.task_id; the
        # attribution-quality integrity check accepts that as proof the
        # call had a known subsystem origin.
        from modules.providers.factory import get_llm_client
        client = get_llm_client(provider, cfg, ecosystem_id=effective_ecosystem_id)

        if not hasattr(client, "embeddings"):
            raise RuntimeError(f"Provider {provider} does not support embeddings")

        with call_context(
            ecosystem_id=effective_ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            operation=operation or "embedding_legacy_utils",
        ):
            return client.embeddings(text)

    except Exception as e:
        logger.error(f"Failed to get embedding: {e}")
        raise

# --------------------------------------------------------------------------
# VECTOR STORE INIT
# --------------------------------------------------------------------------
def init_vector_store(persist_dir: str = "data/embeddings") -> Any:
    """
    Initialize and return a Chroma vector store client.
    """
    # lazy-import so we don't break during test collection
    try:
        from chromadb import Client as ChromaClient
        from chromadb.config import Settings as ChromaSettings
    except ImportError as e:
        raise RuntimeError("`chromadb` is required for vector store init") from e

    os.makedirs(persist_dir, exist_ok=True)
    settings = ChromaSettings(persist_directory=persist_dir)
    return ChromaClient(settings=settings)

# --------------------------------------------------------------------------
# CONTENT INGESTION (stub)
# --------------------------------------------------------------------------
def load_content(path: str = "content/source_content.json") -> List[Dict[str, Any]]:
    """
    Load structured JSON content for vector-ingest.
    """
    if not os.path.exists(path):
        print("No content source found. Using example stub.")
        return [{"title": "Welcome", "body": "This is a test content block."}]

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
