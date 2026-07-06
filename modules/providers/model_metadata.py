"""
Model Metadata Database Helpers

Provides convenient query functions for the provider_models table.
Used throughout the application for capability checks, pricing lookups, etc.
"""

import logging
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field, asdict
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


# =============================================================================
# PRICING VALIDATION (Week 3)
# =============================================================================

# Providers that are expected to have free models (no pricing validation needed)
FREE_PROVIDERS = {"ollama", "lmstudio", "localai"}

# Threshold for suspicious price drops (90% = 0.9)
SUSPICIOUS_PRICE_DROP_THRESHOLD = 0.9


@dataclass
class SuspiciousPattern:
    """Represents a suspicious pattern detected during sync that needs investigation."""
    pattern_type: str  # "zero_pricing", "price_drop", "missing_pricing", "capability_mismatch"
    severity: str  # "low", "medium", "high", "critical"
    model_name: str
    provider: str
    details: Dict[str, Any] = field(default_factory=dict)
    suggested_action: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PricingValidationResult:
    """Result of pricing validation during sync."""
    suspicious_patterns: List[SuspiciousPattern] = field(default_factory=list)
    models_with_zero_pricing: List[str] = field(default_factory=list)
    models_with_price_drops: List[str] = field(default_factory=list)
    models_missing_pricing: List[str] = field(default_factory=list)
    confidence_score: float = 1.0  # 0.0 to 1.0, lower = more suspicious patterns

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suspicious_patterns": [p.to_dict() for p in self.suspicious_patterns],
            "models_with_zero_pricing": self.models_with_zero_pricing,
            "models_with_price_drops": self.models_with_price_drops,
            "models_missing_pricing": self.models_missing_pricing,
            "confidence_score": self.confidence_score,
            "total_suspicious": len(self.suspicious_patterns),
            "needs_investigation": len(self.suspicious_patterns) > 0,
        }


def _validate_pricing(
    model_name: str,
    provider: str,
    input_price: Optional[float],
    output_price: Optional[float],
    old_input_price: Optional[float] = None,
    old_output_price: Optional[float] = None,
) -> List[SuspiciousPattern]:
    """
    Validate pricing data and detect suspicious patterns.

    Args:
        model_name: Model name
        provider: Provider name
        input_price: New input price per 1M tokens
        output_price: New output price per 1M tokens
        old_input_price: Previous input price (for drop detection)
        old_output_price: Previous output price (for drop detection)

    Returns:
        List of suspicious patterns detected
    """
    patterns = []

    # Skip validation for known free providers
    if provider.lower() in FREE_PROVIDERS:
        return patterns

    # Check for $0 pricing on paid providers
    if input_price == 0 and output_price == 0:
        patterns.append(SuspiciousPattern(
            pattern_type="zero_pricing",
            severity="medium",
            model_name=model_name,
            provider=provider,
            details={
                "input_price": input_price,
                "output_price": output_price,
                "reason": "Both input and output pricing are $0 on a paid provider",
            },
            suggested_action=f"Research if {model_name} has a free tier or if this is an API error",
        ))
    elif input_price == 0 or output_price == 0:
        # Only one is zero - could be legitimate (some models have free input)
        patterns.append(SuspiciousPattern(
            pattern_type="zero_pricing",
            severity="low",
            model_name=model_name,
            provider=provider,
            details={
                "input_price": input_price,
                "output_price": output_price,
                "reason": "One of input/output pricing is $0",
            },
            suggested_action=f"Verify if {model_name} has asymmetric pricing",
        ))

    # Check for missing pricing (None values)
    if input_price is None and output_price is None:
        patterns.append(SuspiciousPattern(
            pattern_type="missing_pricing",
            severity="medium",
            model_name=model_name,
            provider=provider,
            details={"reason": "No pricing data available from API"},
            suggested_action=f"Research pricing for {model_name} from official documentation",
        ))

    # Check for suspicious price drops (>90%)
    if old_input_price and old_input_price > 0 and input_price is not None:
        drop_ratio = (old_input_price - input_price) / old_input_price
        if drop_ratio >= SUSPICIOUS_PRICE_DROP_THRESHOLD:
            patterns.append(SuspiciousPattern(
                pattern_type="price_drop",
                severity="high",
                model_name=model_name,
                provider=provider,
                details={
                    "old_input_price": old_input_price,
                    "new_input_price": input_price,
                    "drop_percent": round(drop_ratio * 100, 1),
                    "reason": f"Input price dropped by {round(drop_ratio * 100, 1)}%",
                },
                suggested_action=f"Verify {model_name} price drop via official announcement or documentation",
            ))

    if old_output_price and old_output_price > 0 and output_price is not None:
        drop_ratio = (old_output_price - output_price) / old_output_price
        if drop_ratio >= SUSPICIOUS_PRICE_DROP_THRESHOLD:
            patterns.append(SuspiciousPattern(
                pattern_type="price_drop",
                severity="high",
                model_name=model_name,
                provider=provider,
                details={
                    "old_output_price": old_output_price,
                    "new_output_price": output_price,
                    "drop_percent": round(drop_ratio * 100, 1),
                    "reason": f"Output price dropped by {round(drop_ratio * 100, 1)}%",
                },
                suggested_action=f"Verify {model_name} price drop via official announcement or documentation",
            ))

    return patterns

def _is_missing_api_key(provider_config: Dict[str, Any]) -> bool:
    """
    Return True if provider_config looks enabled/usable but has no real API key.
    This is intentionally generic: providers that don't require keys typically
    omit api_key entirely, in which case we do NOT block them here.
    """
    if not isinstance(provider_config, dict):
        return False

    # Prefer the normalized top-level field if present
    api_key = provider_config.get("api_key")
    if api_key is None:
        # Some older configs nest under config_data
        api_key = (provider_config.get("config_data") or {}).get("api_key")

    if api_key is None:
        return False  # no api_key field => don't assume it's required

    if not isinstance(api_key, str):
        return False

    val = api_key.strip()
    if not val:
        return True

    lowered = val.lower()
    if lowered in {"placeholder", "none", "null", "changeme"}:
        return True

    return False


def get_model_by_provider_and_name(
    db: Session,
    provider: str,
    model_name: str
) -> Optional[Any]:
    """
    Get a single model by provider and model name.
    
    Args:
        db: Database session
        provider: Provider name (e.g., "gemini", "openai")
        model_name: Model name (e.g., "gemini-2.0-flash")
    
    Returns:
        ProviderModel instance or None
    """
    from modules.models import ProviderModel
    
    from modules.providers.model_naming import provider_model_match

    # Vendor-prefix-insensitive match: agents carry the bare model id
    # ("deepseek-v4-pro") while OpenRouter-synced catalog rows store the routed
    # id ("deepseek/deepseek-v4-pro"). Scoped to the provider, so the bare-name
    # match still resolves only within that provider's own catalog. This is the
    # shared chokepoint for capability_validator, api/settings, the admin MCP
    # tools, and model_metadata's own context-window/capability/pricing getters.
    return db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        provider_model_match(model_name),
        ProviderModel.is_available == True
    ).first()


def get_all_provider_models(
    db: Session,
    provider: Optional[str] = None,
    include_deprecated: bool = False,
    include_unavailable: bool = False
) -> List[Any]:
    """
    Get all models from the database, optionally filtered by provider.
    
    Args:
        db: Database session
        provider: Optional provider name filter
        include_deprecated: Include deprecated models
        include_unavailable: Include unavailable models
    
    Returns:
        List of ProviderModel instances
    """
    from modules.models import ProviderModel
    
    query = db.query(ProviderModel)
    
    if provider:
        query = query.filter(ProviderModel.provider == provider)
    
    if not include_unavailable:
        query = query.filter(ProviderModel.is_available == True)
    
    if not include_deprecated:
        query = query.filter(ProviderModel.is_deprecated == False)
    
    return query.order_by(ProviderModel.provider, ProviderModel.model_name).all()


def get_models_by_provider(
    db: Session,
    provider: str,
    include_deprecated: bool = False,
    include_beta: bool = True
) -> List[Any]:
    """
    Get all models for a specific provider.
    
    Args:
        db: Database session
        provider: Provider name
        include_deprecated: Include deprecated models
        include_beta: Include beta/preview models
    
    Returns:
        List of ProviderModel instances
    """
    from modules.models import ProviderModel
    
    query = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.is_available == True
    )
    
    if not include_deprecated:
        query = query.filter(ProviderModel.is_deprecated == False)
    
    if not include_beta:
        query = query.filter(
            ProviderModel.is_beta == False,
            ProviderModel.is_preview == False
        )
    
    return query.order_by(ProviderModel.display_name).all()


def get_models_by_capability(
    db: Session,
    capability: str,
    provider: Optional[str] = None
) -> List[Any]:
    """
    Get models that support a specific capability.
    
    Args:
        db: Database session
        capability: Capability name (e.g., "function_calling", "vision")
        provider: Optional provider filter
    
    Returns:
        List of ProviderModel instances
    """
    from modules.models import ProviderModel
    
    query = db.query(ProviderModel).filter(
        ProviderModel.is_available == True,
        ProviderModel.is_deprecated == False
    )
    
    if provider:
        query = query.filter(ProviderModel.provider == provider)
    
    # Apply capability filter
    if capability == "function_calling" or capability == "tool_calling":
        query = query.filter(ProviderModel.supports_function_calling == True)
    elif capability == "vision" or capability == "image_analysis":
        query = query.filter(ProviderModel.supports_vision == True)
    elif capability == "audio_input" or capability == "audio_transcription":
        query = query.filter(ProviderModel.supports_audio_input == True)
    elif capability == "audio_output" or capability == "audio_generation" or capability == "tts":
        query = query.filter(ProviderModel.supports_audio_output == True)
    elif capability == "video_input" or capability == "video_analysis":
        query = query.filter(ProviderModel.supports_video_input == True)
    elif capability == "image_generation":
        query = query.filter(ProviderModel.supports_image_generation == True)
    elif capability == "text_generation" or capability == "streaming":
        query = query.filter(ProviderModel.supports_streaming == True)
    
    return query.order_by(ProviderModel.display_name).all()


def supports_function_calling(
    db: Session,
    provider: str,
    model_name: str
) -> bool:
    """
    Check if a model supports function calling.
    
    Args:
        db: Database session
        provider: Provider name
        model_name: Model name
    
    Returns:
        True if model supports function calling, False if explicitly disabled, 
        True by default for unknown models (function calling is now standard)
    """
    model = get_model_by_provider_and_name(db, provider, model_name)
    
    if not model:
        logger.info(
            f"Model {provider}/{model_name} not found in database, "
            f"defaulting to function calling ENABLED (modern models support this by default)"
        )
        return True  # Changed from False - function calling is now standard
    
    return model.supports_function_calling


def get_model_context_window(
    db: Session,
    provider: str,
    model_name: str,
    default: int = 32768
) -> int:
    """
    Get context window size for a model.

    Used for dynamic history budget calculation to maximize context utilization
    while preventing overflow.

    Args:
        db: Database session
        provider: Provider name (e.g., "openrouter", "anthropic")
        model_name: Model name (may include provider prefix like "anthropic/claude-3")
        default: Default context window if model not found (32K reasonable for modern models)

    Returns:
        Context window size in tokens
    """
    # Handle model names with provider prefixes (e.g., "anthropic/claude-3-5-sonnet")
    # Strip the provider prefix if present to match database format
    clean_model_name = model_name
    if "/" in model_name:
        # Could be "openrouter/anthropic/claude-3-5-sonnet" or "anthropic/claude-3-5-sonnet"
        parts = model_name.split("/")
        if len(parts) >= 2:
            # Take the last part as model name, or last two if it looks like org/model
            clean_model_name = parts[-1]

    model = get_model_by_provider_and_name(db, provider, clean_model_name)

    # If not found with clean name, try the full name
    if not model and clean_model_name != model_name:
        model = get_model_by_provider_and_name(db, provider, model_name)

    if not model:
        logger.debug(
            f"Model {provider}/{model_name} not found in database, "
            f"using default context window: {default}"
        )
        return default

    context_window = model.context_window
    if context_window and context_window > 0:
        return context_window

    # Fallback to max_input_tokens if context_window not set
    if model.max_input_tokens and model.max_input_tokens > 0:
        return model.max_input_tokens

    return default


def get_model_pricing(
    db: Session,
    provider: str,
    model_name: str
) -> Dict[str, Optional[float]]:
    """
    Get pricing information for a model.
    
    Args:
        db: Database session
        provider: Provider name
        model_name: Model name
    
    Returns:
        Dictionary with pricing data
    """
    model = get_model_by_provider_and_name(db, provider, model_name)
    
    if not model:
        return {
            "input_per_1m": None,
            "output_per_1m": None,
            "currency": "USD"
        }
    
    return {
        "input_per_1m": float(model.input_price_per_1m_tokens) if model.input_price_per_1m_tokens else None,
        "output_per_1m": float(model.output_price_per_1m_tokens) if model.output_price_per_1m_tokens else None,
        "input_per_1k": float(model.input_price_per_1k_tokens) if model.input_price_per_1k_tokens else None,
        "output_per_1k": float(model.output_price_per_1k_tokens) if model.output_price_per_1k_tokens else None,
        "currency": model.currency
    }


def calculate_cost(
    db: Session,
    provider: str,
    model_name: str,
    input_tokens: int,
    output_tokens: int
) -> float:
    """
    Calculate cost for a conversation.
    
    Args:
        db: Database session
        provider: Provider name
        model_name: Model name
        input_tokens: Number of input tokens
        output_tokens: Number of output tokens
    
    Returns:
        Estimated cost in USD
    """
    pricing = get_model_pricing(db, provider, model_name)
    
    if not pricing["input_per_1m"] or not pricing["output_per_1m"]:
        return 0.0
    
    input_cost = (input_tokens / 1_000_000) * pricing["input_per_1m"]
    output_cost = (output_tokens / 1_000_000) * pricing["output_per_1m"]
    
    return input_cost + output_cost


def upsert_model(
    db: Session,
    model_data: Dict[str, Any],
    commit: bool = True
) -> Any:
    """
    Insert or update a model in the database.
    
    Args:
        db: Database session
        model_data: Dictionary of model attributes (must include "provider" and "model_name")
        commit: Whether to commit the transaction
    
    Returns:
        ProviderModel instance
    """
    from modules.models import ProviderModel
    
    # Extract required fields
    provider = model_data.get("provider")
    model_name = model_data.get("model_name")
    
    if not provider or not model_name:
        raise ValueError("model_data must include 'provider' and 'model_name'")
    
    # Check if model exists
    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name
    ).first()
    
    if model:
        # Update existing model
        for key, value in model_data.items():
            if hasattr(model, key) and key not in ["id", "created_at"]:
                setattr(model, key, value)
        model.updated_at = datetime.now(timezone.utc)
    else:
        # Create new model
        # Ensure model_id is set
        if "model_id" not in model_data:
            model_data["model_id"] = f"{provider}/{model_name}"
        
        model = ProviderModel(**model_data)
        db.add(model)
    
    if commit:
        db.commit()
        db.refresh(model)
    
    return model


def track_capability_change(
    db: Session,
    model_id: int,
    field_name: str,
    old_value: Any,
    new_value: Any,
    changed_by: str,
    change_method: str = "manual",
    verification_url: Optional[str] = None,
    change_reason: Optional[str] = None,
    commit: bool = True
) -> None:
    """
    Track a capability change in the audit history.
    
    Args:
        db: Database session
        model_id: ID of the ProviderModel
        field_name: Name of the field that changed
        old_value: Previous value
        new_value: New value
        changed_by: Who made the change (e.g., "admin-agent", "user:123")
        change_method: How the change was made (e.g., "mcp_tool", "api", "manual")
        verification_url: URL to documentation
        change_reason: Reason for the change
        commit: Whether to commit the transaction
    """
    from modules.models import ProviderModelCapabilityHistory
    
    history = ProviderModelCapabilityHistory(
        model_id=model_id,
        field_name=field_name,
        old_value=str(old_value) if old_value is not None else None,
        new_value=str(new_value) if new_value is not None else None,
        changed_by=changed_by,
        change_method=change_method,
        verification_url=verification_url,
        change_reason=change_reason
    )
    
    db.add(history)
    
    if commit:
        db.commit()


def get_capability_changes(
    db: Session,
    model_id: Optional[int] = None,
    provider: Optional[str] = None,
    days: int = 30
) -> List[Any]:
    """
    Get capability change history.
    
    Args:
        db: Database session
        model_id: Optional model ID filter
        provider: Optional provider filter
        days: Number of days to look back
    
    Returns:
        List of ProviderModelCapabilityHistory instances
    """
    from modules.models import ProviderModelCapabilityHistory, ProviderModel
    from datetime import timedelta
    
    query = db.query(ProviderModelCapabilityHistory)
    
    if model_id:
        query = query.filter(ProviderModelCapabilityHistory.model_id == model_id)
    
    if provider:
        query = query.join(ProviderModel).filter(ProviderModel.provider == provider)
    
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
    query = query.filter(ProviderModelCapabilityHistory.changed_at >= cutoff_date)
    
    return query.order_by(ProviderModelCapabilityHistory.changed_at.desc()).all()


def _extract_extended_openrouter_pricing(pricing: Dict[str, Any]) -> Dict[str, Any]:
    """Pull cache-tier and per-image pricing out of an OpenRouter ``pricing`` block.

    OpenRouter's ``/api/v1/models`` returns per-token USD strings for
    ``input_cache_read`` / ``input_cache_write`` and a per-image USD string for
    ``image``. The main sync loop already maps ``prompt``/``completion`` →
    input/output ``per_1m`` columns, but historically dropped these three
    fields, which is why:

      - ``cache_read_input_price_per_1m_tokens`` /
        ``cache_write_input_price_per_1m_tokens`` were always NULL, so
        ``UnifiedCostService`` billed every ``cache_read_tokens`` at the full
        input rate and stamped the row ``pricing_status='estimated'`` instead
        of routing it to the (10-120x cheaper) cache rate; and
      - ``image_input_price`` was always NULL, so vision / image-analysis
        calls had no per-image catalog price.

    Returns only the keys it could parse: token rates are converted to per-1M
    (``× 1_000_000``); the per-image rate is passed through as raw USD. Negative
    sentinels (``-1`` = "no price") and unparseable values are skipped so a bad
    field never overwrites a good column with garbage.
    """
    out: Dict[str, Any] = {}
    if not isinstance(pricing, dict):
        return out

    def _per_million(key: str) -> Optional[float]:
        raw = pricing.get(key)
        if raw is None:
            return None
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
        return val * 1_000_000 if val >= 0 else None

    def _per_unit(key: str) -> Optional[float]:
        raw = pricing.get(key)
        if raw is None:
            return None
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
        return val if val >= 0 else None

    cache_read = _per_million("input_cache_read")
    if cache_read is not None:
        out["cache_read_input_price_per_1m_tokens"] = cache_read
    cache_write = _per_million("input_cache_write")
    if cache_write is not None:
        out["cache_write_input_price_per_1m_tokens"] = cache_write
    image_price = _per_unit("image")
    if image_price is not None:
        out["image_input_price"] = image_price
    return out


def _register_proxied_model_for_underlying_provider(
    db: Session,
    model_data: Dict[str, Any],
) -> bool:
    """Mirror an OpenRouter-proxied model into the underlying provider's catalog.

    When OpenRouter's ``/api/v1/models`` returns ``deepseek/deepseek-chat``,
    this helper writes a parallel ProviderModel row under
    ``provider="deepseek"`` / ``model_name="deepseek-chat"`` so the
    operator-facing "DeepSeek models" view reflects what OpenRouter is
    currently proxying. Without this mirror, the operator only sees what
    the YAML seed wrote at app startup (which goes stale within weeks).

    Precedence rules — preserve the more-authoritative source:

    - If the underlying-provider row already exists with
      ``data_source="provider_api"`` (a NATIVE sync from DeepSeek's own
      /v1/models, OpenAI's /v1/models, etc.), do nothing. The native row
      wins.
    - If the row exists with ``data_source="openrouter_proxy"``, refresh
      its pricing / context / capabilities from this OR snapshot.
    - If the row exists with ``data_source`` of ``"curated"`` (YAML
      seed), ``"litellm"`` (static map), or ``"manual"``, overwrite the
      stale data and re-mark as ``openrouter_proxy``.
    - Otherwise, create a new row.

    Returns True if we wrote a row (created or updated), False if we
    skipped because a more-authoritative row was already present.
    """
    from modules.models import ProviderModel

    model_id = model_data.get("id") or model_data.get("name") or ""
    if "/" not in model_id:
        # Not a slash-prefixed model (e.g. OpenRouter's own "auto" router);
        # nothing to mirror.
        return False

    underlying_vendor, _, underlying_name = model_id.partition("/")
    underlying_vendor = (underlying_vendor or "").strip().lower()
    underlying_name = (underlying_name or "").strip()
    if not underlying_vendor or not underlying_name:
        return False

    # Skip openrouter-internal route models like "openrouter/auto" — they
    # don't correspond to a real upstream provider catalog.
    if underlying_vendor == "openrouter":
        return False

    existing = db.query(ProviderModel).filter(
        ProviderModel.provider == underlying_vendor,
        ProviderModel.model_name == underlying_name,
    ).first()

    if existing and existing.data_source == "provider_api":
        # Native sync wins — never clobber it from the proxy mirror.
        return False

    # Pricing extraction (same format normalization as the main loop above:
    # OR returns per-token strings in pricing.prompt / pricing.completion).
    pricing = model_data.get("pricing") or {}
    input_per_1m: Optional[float] = None
    output_per_1m: Optional[float] = None
    try:
        if "prompt" in pricing:
            pv = float(pricing["prompt"])
            if pv >= 0:
                input_per_1m = pv * 1_000_000
        if "completion" in pricing:
            cv = float(pricing["completion"])
            if cv >= 0:
                output_per_1m = cv * 1_000_000
    except (TypeError, ValueError):
        pass

    context_window = model_data.get("context_length") or model_data.get("context_window")
    supports_function_calling = bool(model_data.get("supports_function_calling", False))
    supports_streaming = bool(model_data.get("supports_streaming", True))

    now = datetime.now(timezone.utc)

    if existing:
        # Refresh fields from OR snapshot, but only if we own this row
        # (openrouter_proxy) or the existing source is stale (curated /
        # litellm / manual). data_source == "provider_api" was already
        # filtered above.
        existing.data_source = "openrouter_proxy"
        existing.verification_method = "openrouter_api_sync"
        existing.last_verified = now
        existing.verified_by = "openrouter_proxy_sync"
        if input_per_1m is not None:
            existing.input_price_per_1m_tokens = input_per_1m
            existing.input_price_per_1k_tokens = input_per_1m / 1000.0
        if output_per_1m is not None:
            existing.output_price_per_1m_tokens = output_per_1m
            existing.output_price_per_1k_tokens = output_per_1m / 1000.0
        if context_window:
            existing.context_window = int(context_window)
        existing.supports_function_calling = supports_function_calling
        existing.supports_streaming = supports_streaming
        existing.is_available = True
        existing.is_deprecated = False
        existing.deprecation_date = None
        return True

    # Create new row
    new_row = ProviderModel(
        provider=underlying_vendor,
        model_name=underlying_name,
        model_id=f"{underlying_vendor}/{underlying_name}",
        display_name=model_data.get("display_name") or model_data.get("name") or underlying_name,
        description=model_data.get("description"),
        input_price_per_1m_tokens=input_per_1m,
        input_price_per_1k_tokens=(input_per_1m / 1000.0) if input_per_1m is not None else None,
        output_price_per_1m_tokens=output_per_1m,
        output_price_per_1k_tokens=(output_per_1m / 1000.0) if output_per_1m is not None else None,
        context_window=int(context_window) if context_window else None,
        supports_function_calling=supports_function_calling,
        supports_streaming=supports_streaming,
        data_source="openrouter_proxy",
        verification_method="openrouter_api_sync",
        last_verified=now,
        verified_by="openrouter_proxy_sync",
        confidence_score=0.85,  # Slightly lower than native ("provider_api" = 0.9)
        is_available=True,
        is_deprecated=False,
    )
    db.add(new_row)
    return True


def sync_models_from_provider_api(
    db: Session,
    provider: str,
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Sync models from provider API - discover new models, update pricing for existing models,
    and mark deprecated ones. This is the permanent in-app function called by MCP tools and agents.

    This function performs four operations:
    1. Adds new models discovered from the provider API
    2. Updates pricing and metadata for existing models (detects price changes)
    3. Marks models as deprecated if they're no longer in the provider's list
    4. Validates pricing and detects suspicious patterns (Week 3 enhancement)

    Args:
        db: Database session
        provider: Provider name (e.g., "openrouter", "openai")
        ecosystem_id: Ecosystem ID for provider config

    Returns:
        Dict with sync results and statistics:
        - success: bool
        - new_models: List of newly added model names
        - deprecated_models: List of deprecated model names
        - pricing_updates: Count of models with updated pricing
        - total_new: Total count of new models
        - total_deprecated: Total count of deprecated models
        - total_updated: Total count of pricing updates
        - total_api_models: Total models from API
        - total_db_models: Total models in database before sync
        - validation: Pricing validation results with suspicious patterns (Week 3)
    """
    from modules.models import ProviderModel
    from modules.providers.factory import get_provider_client
    from modules.cascading_config import CascadingConfigManager
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    try:
        logger.info(f"Syncing models from {provider} API...")

        # Get provider configuration
        config_manager = CascadingConfigManager(db)
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        
        if not provider_config:
            return {
                "success": False,
                "message": f"Provider '{provider}' not configured",
                "synced_count": 0
            }

        api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
        effective_provider_config = dict(provider_config or {})
        if api_key:
            effective_provider_config["api_key"] = api_key

        # If the effective provider config still has a missing/placeholder key,
        # do not attempt network calls. This prevents noisy auth errors and retry loops.
        if _is_missing_api_key(effective_provider_config):
            logger.warning(
                "Skipping provider model sync for '%s' (ecosystem_id=%s): api_key is missing or placeholder",
                provider,
                ecosystem_id,
            )
            return {
                "success": False,
                "message": f"Provider '{provider}' API key not configured",
                "synced_count": 0,
            }
        
        # Get provider client
        # The factory expects ecosystem-level config with nested providers dict
        try:
            wrapped_cfg = {
                "providers_config": {provider: effective_provider_config},
                "providers": {provider: effective_provider_config}
            }
            client = get_provider_client(
                provider,
                cfg=wrapped_cfg,
                ecosystem_id=ecosystem_id,
                use_litellm=False
            )
        except Exception as e:
            return {
                "success": False,
                "message": f"Failed to create provider client: {str(e)}",
                "synced_count": 0
            }
        
        # Fetch models from API
        if not hasattr(client, 'list_models'):
            return {
                "success": False,
                "message": f"Provider {provider} does not support listing models",
                "synced_count": 0
            }
        
        api_models = client.list_models()
        
        if not api_models:
            return {
                "success": False,
                "message": "Provider returned 0 models",
                "synced_count": 0
            }
        
        # Get existing models from database
        existing_models = db.query(ProviderModel).filter(
            ProviderModel.provider == provider
        ).all()
        
        existing_model_names = {m.model_name for m in existing_models}
        api_model_names = {m.get("id") or m.get("name") for m in api_models}
        
        # Identify new and deprecated models
        new_model_names = api_model_names - existing_model_names
        deprecated_model_names = existing_model_names - api_model_names
        
        new_models_added = []
        deprecated_models_marked = []
        pricing_updates_count = 0

        # Week 3: Pricing validation tracking
        validation_result = PricingValidationResult()

        # Add new models AND update existing models
        for model_data in api_models:
            model_name = model_data.get("id") or model_data.get("name")
            
            if model_name in new_model_names:
                # Create basic model record
                new_model = {
                    "provider": provider,
                    "model_name": model_name,
                    "model_id": model_data.get("id", model_name),
                    "display_name": model_data.get("name") or model_data.get("display_name"),
                    "description": model_data.get("description"),
                    "context_window": model_data.get("context_length") or model_data.get("context_window"),
                    "data_source": "provider_api",
                    "verification_method": "api_sync",
                    "last_verified": datetime.now(timezone.utc),
                    "verified_by": "mcp_sync_tool",
                    "confidence_score": 0.90,
                    "is_available": True,
                }

                # Extract capabilities from API response
                # OpenRouter returns supports_function_calling directly
                # Other providers may use capabilities list or similar
                if "supports_function_calling" in model_data:
                    new_model["supports_function_calling"] = bool(model_data["supports_function_calling"])
                elif "capabilities" in model_data:
                    caps = model_data.get("capabilities", [])
                    new_model["supports_function_calling"] = (
                        "function_calling" in caps or
                        "tool_calling" in caps or
                        "tools" in caps
                    )
                else:
                    # Default to True for modern models (2025+)
                    # Most frontier models support function calling; safer to assume True
                    # than risk breaking agent tool flows with a False default
                    new_model["supports_function_calling"] = True
                # Extract other capabilities
                if "supports_streaming" in model_data:
                    new_model["supports_streaming"] = bool(model_data["supports_streaming"])
                if "supports_vision" in model_data:
                    new_model["supports_vision"] = bool(model_data["supports_vision"])
                
                # Extract pricing if available
                # Note: Some providers use -1 or negative values as sentinel for "no pricing"
                # Write BOTH the per-1k and per-1m columns. They drifted apart
                # historically (sync wrote only _1m, cost calculator read only
                # _1k), producing an "incomplete pricing" warning storm.
                input_price = None
                output_price = None
                if "pricing" in model_data:
                    pricing = model_data["pricing"]
                    if "prompt" in pricing:
                        prompt_val = float(pricing["prompt"])
                        if prompt_val >= 0:  # Skip negative sentinel values
                            input_price = prompt_val * 1_000_000
                            new_model["input_price_per_1m_tokens"] = input_price
                            new_model["input_price_per_1k_tokens"] = prompt_val * 1000.0
                    if "completion" in pricing:
                        completion_val = float(pricing["completion"])
                        if completion_val >= 0:  # Skip negative sentinel values
                            output_price = completion_val * 1_000_000
                            new_model["output_price_per_1m_tokens"] = output_price
                            new_model["output_price_per_1k_tokens"] = completion_val * 1000.0
                    # Cache-tier + per-image rates dropped by the prompt/completion
                    # mapping above (see _extract_extended_openrouter_pricing).
                    new_model.update(_extract_extended_openrouter_pricing(pricing))

                # Week 3: Validate pricing for new models
                suspicious = _validate_pricing(
                    model_name=model_name,
                    provider=provider,
                    input_price=input_price,
                    output_price=output_price,
                )
                validation_result.suspicious_patterns.extend(suspicious)
                if any(p.pattern_type == "zero_pricing" for p in suspicious):
                    validation_result.models_with_zero_pricing.append(model_name)
                if any(p.pattern_type == "missing_pricing" for p in suspicious):
                    validation_result.models_missing_pricing.append(model_name)

                upsert_model(db, new_model, commit=False)
                new_models_added.append(model_name)
            
            elif model_name in existing_model_names:
                # Update existing model pricing and metadata
                existing = db.query(ProviderModel).filter(
                    ProviderModel.provider == provider,
                    ProviderModel.model_name == model_name
                ).first()
                
                if not existing:
                    continue
                
                # Track if anything changed
                pricing_changed = False
                new_input_price = None
                new_output_price = None
                old_input_price = float(existing.input_price_per_1m_tokens or 0)
                old_output_price = float(existing.output_price_per_1m_tokens or 0)

                # Update pricing if available
                if "pricing" in model_data:
                    pricing = model_data["pricing"]

                    if "prompt" in pricing:
                        prompt_val = float(pricing["prompt"])
                        # Skip negative sentinel values (e.g., -1 means "no pricing")
                        if prompt_val < 0:
                            continue
                        new_input_price = prompt_val * 1_000_000

                        # Check for significant pricing change (> 1% difference)
                        if old_input_price != new_input_price and abs(new_input_price - old_input_price) > 0.01:
                            if old_input_price > 0:
                                delta_percent = ((new_input_price - old_input_price) / old_input_price) * 100
                                logger.info(
                                    f"PRICING UPDATE: {model_name} input "
                                    f"${old_input_price:.2f} → ${new_input_price:.2f} "
                                    f"({delta_percent:+.1f}%)"
                                )
                            else:
                                logger.info(
                                    f"PRICING UPDATE: {model_name} input "
                                    f"${old_input_price:.2f} → ${new_input_price:.2f} (NEW PRICING)"
                                )
                            existing.input_price_per_1m_tokens = new_input_price
                            existing.input_price_per_1k_tokens = prompt_val * 1000.0
                            pricing_changed = True

                    if "completion" in pricing:
                        completion_val = float(pricing["completion"])
                        # Skip negative sentinel values (e.g., -1 means "no pricing")
                        if completion_val < 0:
                            continue
                        new_output_price = completion_val * 1_000_000

                        # Check for significant pricing change (> 1% difference)
                        if old_output_price != new_output_price and abs(new_output_price - old_output_price) > 0.01:
                            if old_output_price > 0:
                                delta_percent = ((new_output_price - old_output_price) / old_output_price) * 100
                                logger.info(
                                    f"PRICING UPDATE: {model_name} output "
                                    f"${old_output_price:.2f} → ${new_output_price:.2f} "
                                    f"({delta_percent:+.1f}%)"
                                )
                            else:
                                logger.info(
                                    f"PRICING UPDATE: {model_name} output "
                                    f"${old_output_price:.2f} → ${new_output_price:.2f} (NEW PRICING)"
                                )
                            existing.output_price_per_1m_tokens = new_output_price
                            existing.output_price_per_1k_tokens = completion_val * 1000.0
                            pricing_changed = True

                    # Cache-tier + per-image rates OpenRouter returns alongside
                    # prompt/completion. Populating these lets the cost service
                    # route cache_read_tokens to the cheap cache rate (instead
                    # of the full input rate + 'estimated' status) and gives
                    # vision calls a per-image catalog price.
                    for _ext_field, _ext_value in _extract_extended_openrouter_pricing(pricing).items():
                        if getattr(existing, _ext_field, None) != _ext_value:
                            setattr(existing, _ext_field, _ext_value)
                            pricing_changed = True

                # Week 3: Validate pricing for updated models (detect suspicious drops)
                if pricing_changed:
                    suspicious = _validate_pricing(
                        model_name=model_name,
                        provider=provider,
                        input_price=new_input_price,
                        output_price=new_output_price,
                        old_input_price=old_input_price if old_input_price > 0 else None,
                        old_output_price=old_output_price if old_output_price > 0 else None,
                    )
                    validation_result.suspicious_patterns.extend(suspicious)
                    if any(p.pattern_type == "price_drop" for p in suspicious):
                        validation_result.models_with_price_drops.append(model_name)
                
                # Update other metadata
                if model_data.get("description"):
                    existing.description = model_data.get("description")
                
                if model_data.get("context_length") or model_data.get("context_window"):
                    new_context = model_data.get("context_length") or model_data.get("context_window")
                    if new_context and new_context != existing.context_window:
                        logger.info(
                            f"CONTEXT UPDATE: {model_name} "
                            f"{existing.context_window or 'N/A'} → {new_context}"
                        )
                        existing.context_window = new_context

                # Update capabilities from API response
                # OpenRouter returns supports_function_calling directly
                if "supports_function_calling" in model_data:
                    new_fc = bool(model_data["supports_function_calling"])
                    if existing.supports_function_calling != new_fc:
                        logger.info(
                            f"CAPABILITY UPDATE: {model_name} supports_function_calling "
                            f"{existing.supports_function_calling} → {new_fc}"
                        )
                        existing.supports_function_calling = new_fc
                elif "capabilities" in model_data:
                    caps = model_data.get("capabilities", [])
                    new_fc = (
                        "function_calling" in caps or
                        "tool_calling" in caps or
                        "tools" in caps
                    )
                    if existing.supports_function_calling != new_fc:
                        logger.info(
                            f"CAPABILITY UPDATE: {model_name} supports_function_calling "
                            f"{existing.supports_function_calling} → {new_fc}"
                        )
                        existing.supports_function_calling = new_fc

                # Update other capabilities
                if "supports_streaming" in model_data:
                    existing.supports_streaming = bool(model_data["supports_streaming"])
                if "supports_vision" in model_data:
                    existing.supports_vision = bool(model_data["supports_vision"])

                # Update verification metadata
                existing.last_verified = datetime.now(timezone.utc)
                existing.verified_by = "mcp_sync_tool"
                
                # Ensure model is marked as available (not deprecated)
                if not existing.is_available:
                    logger.info(f"RE-ENABLED: {model_name} is now available again")
                    existing.is_available = True
                    existing.is_deprecated = False
                    existing.deprecation_date = None
                
                if pricing_changed:
                    pricing_updates_count += 1
        
        # Mark deprecated models
        for existing in existing_models:
            if existing.model_name in deprecated_model_names and existing.is_available:
                existing.is_available = False
                existing.is_deprecated = True
                existing.deprecation_date = datetime.now(timezone.utc)
                deprecated_models_marked.append(existing.model_name)

        # OpenRouter proxies models from upstream providers (DeepSeek,
        # Anthropic, OpenAI, etc.). When we sync OpenRouter, also register
        # each proxied model under its underlying provider so an operator
        # picking "DeepSeek" in the UI sees the live OR-discovered catalog
        # (V4-Pro / V4-Flash) instead of just whatever the YAML seed
        # baked in months ago. This is the single biggest reason the
        # operator-facing model list goes stale: discovery worked, but it
        # only populated the openrouter provider slot.
        #
        # Precedence: a native provider sync (data_source="provider_api")
        # always wins; we never clobber it. Otherwise we own the row.
        proxied_models_registered = 0
        if provider == "openrouter":
            for model_data in api_models:
                try:
                    if _register_proxied_model_for_underlying_provider(db, model_data):
                        proxied_models_registered += 1
                except Exception as proxy_error:
                    # A single proxied registration failure shouldn't break the
                    # whole sync — log and continue with the next model.
                    logger.warning(
                        "Failed to register OpenRouter proxy for %s: %s",
                        model_data.get("id") or model_data.get("name"),
                        proxy_error,
                    )

        db.commit()

        # Week 3: Calculate confidence score based on suspicious patterns
        # Lower score = more suspicious patterns need investigation
        suspicious_count = len(validation_result.suspicious_patterns)
        high_severity_count = sum(
            1 for p in validation_result.suspicious_patterns
            if p.severity in ("high", "critical")
        )
        if suspicious_count == 0:
            validation_result.confidence_score = 1.0
        elif high_severity_count > 5:
            validation_result.confidence_score = 0.5
        elif high_severity_count > 0:
            validation_result.confidence_score = 0.7
        elif suspicious_count > 10:
            validation_result.confidence_score = 0.75
        else:
            validation_result.confidence_score = 0.85

        logger.info(
            f"Sync complete: {len(new_models_added)} new, "
            f"{pricing_updates_count} pricing updates, "
            f"{len(deprecated_models_marked)} deprecated, "
            f"{suspicious_count} suspicious patterns (confidence: {validation_result.confidence_score:.2f})"
        )

        if suspicious_count > 0:
            logger.warning(
                f"Pricing validation detected {suspicious_count} suspicious patterns "
                f"({high_severity_count} high/critical severity). Investigation recommended."
            )
            # Surface high/critical patterns individually so the
            # reset-time audit doesn't have to re-run the sync to
            # see what tripped the flag. Capped at 10 lines to avoid
            # log flood on a noisy sync; the full list is in the
            # returned validation_result dict for programmatic
            # consumers (e.g. an admin dashboard).
            high_critical = [
                p for p in validation_result.suspicious_patterns
                if p.severity in ("high", "critical")
            ]
            for pattern in high_critical[:10]:
                logger.warning(
                    "Pricing validation [%s/%s] %s %s — %s",
                    pattern.severity,
                    pattern.pattern_type,
                    pattern.provider,
                    pattern.model_name,
                    pattern.details.get("reason", "(no detail)"),
                )
            if len(high_critical) > 10:
                logger.warning(
                    "(%d additional high/critical patterns omitted; see validation_result)",
                    len(high_critical) - 10,
                )

        return {
            "success": True,
            "synced_count": len(new_models_added),
            "new_models": new_models_added,
            "deprecated_models": deprecated_models_marked,
            "pricing_updates": pricing_updates_count,
            "proxied_models_registered": proxied_models_registered,
            "total_new": len(new_models_added),
            "total_deprecated": len(deprecated_models_marked),
            "total_updated": pricing_updates_count,
            "total_api_models": len(api_models),
            "total_db_models": len(existing_models),
            # Week 3: Pricing validation results
            "validation": validation_result.to_dict(),
        }
        
    except Exception as e:
        logger.error(f"Error syncing models from {provider}: {e}")
        db.rollback()
        return {
            "success": False,
            "message": str(e),
            "synced_count": 0
        }


def get_model_stats(db: Session) -> Dict[str, Any]:
    """
    Get statistics about models in the database.
    
    Args:
        db: Database session
    
    Returns:
        Dictionary with statistics
    """
    from modules.models import ProviderModel
    from sqlalchemy import func, and_
    
    total_models = db.query(func.count(ProviderModel.id)).scalar()
    available_models = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True,
        ProviderModel.is_deprecated == False
    ).scalar()
    
    # Free models (input and output both 0)
    free_models = db.query(func.count(ProviderModel.id)).filter(
        and_(
            ProviderModel.is_available == True,
            ProviderModel.input_price_per_1m_tokens == 0.0,
            ProviderModel.output_price_per_1m_tokens == 0.0
        )
    ).scalar()
    
    models_with_function_calling = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.supports_function_calling == True,
        ProviderModel.is_available == True
    ).scalar()
    
    models_with_vision = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.supports_vision == True,
        ProviderModel.is_available == True
    ).scalar()
    
    providers = db.query(ProviderModel.provider).distinct().all()
    
    # Count models by provider
    by_provider = {}
    for provider in providers:
        count = db.query(func.count(ProviderModel.id)).filter(
            ProviderModel.provider == provider[0],
            ProviderModel.is_available == True
        ).scalar()
        by_provider[provider[0]] = count
    
    return {
        "total_models": total_models,
        "available_models": available_models,
        "free_models": free_models,
        "models_with_function_calling": models_with_function_calling,
        "models_with_vision": models_with_vision,
        "total_providers": len(providers),
        "providers": [p[0] for p in providers],
        "by_provider": by_provider
    }


# =============================================================================
# WEEK 4: INTELLIGENT SYNC ANALYSIS
# =============================================================================


def analyze_model_sync_results(
    sync_results: Dict[str, Any],
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """
    Analyze sync results and recommend follow-up actions (Week 4 enhancement).

    This function takes the output of sync_models_from_provider_api() and
    provides intelligent analysis with:
    - Spot-check samples for verification
    - High-priority models needing research
    - Suspicious changes needing investigation
    - Confidence score and recommendations

    Args:
        sync_results: Output from sync_models_from_provider_api()
        db: Optional database session for additional queries

    Returns:
        Dict with analysis results:
        - spot_check_samples: Random models to verify
        - research_priority: High-priority models missing pricing
        - suspicious_changes: Changes needing verification
        - recommendations: Action items for the agent
        - confidence_score: Overall confidence (0.0 to 1.0)
        - requires_investigation: Whether agent should investigate
    """
    import random

    analysis = {
        "spot_check_samples": [],
        "research_priority": [],
        "suspicious_changes": [],
        "recommendations": [],
        "confidence_score": 1.0,
        "requires_investigation": False,
        "summary": "",
    }

    if not sync_results.get("success"):
        analysis["summary"] = f"Sync failed: {sync_results.get('message', 'Unknown error')}"
        analysis["recommendations"].append("Investigate sync failure before proceeding")
        analysis["confidence_score"] = 0.0
        analysis["requires_investigation"] = True
        return analysis

    # Extract key metrics
    new_models = sync_results.get("new_models", [])
    deprecated_models = sync_results.get("deprecated_models", [])
    pricing_updates = sync_results.get("pricing_updates", 0)
    validation = sync_results.get("validation", {})

    # Extract validation patterns
    suspicious_patterns = validation.get("suspicious_patterns", [])
    models_with_zero_pricing = validation.get("models_with_zero_pricing", [])
    models_with_price_drops = validation.get("models_with_price_drops", [])
    models_missing_pricing = validation.get("models_missing_pricing", [])
    validation_confidence = validation.get("confidence_score", 1.0)

    # 1. Generate spot-check samples
    # Select random models for verification to ensure data quality
    all_models = new_models + deprecated_models
    if len(all_models) > 5:
        analysis["spot_check_samples"] = random.sample(all_models, min(5, len(all_models)))
    else:
        analysis["spot_check_samples"] = all_models

    # 2. Identify research priorities
    # High-priority: models missing pricing that are likely important
    for model in models_missing_pricing[:10]:  # Top 10
        analysis["research_priority"].append({
            "model": model,
            "reason": "Missing pricing data",
            "action": f"Research official pricing for {model}",
        })

    # Add zero-pricing models from paid providers
    for model in models_with_zero_pricing[:5]:
        analysis["research_priority"].append({
            "model": model,
            "reason": "$0 pricing on paid provider",
            "action": f"Verify if {model} has a free tier or if pricing is incorrect",
        })

    # 3. Flag suspicious changes
    for pattern in suspicious_patterns:
        analysis["suspicious_changes"].append({
            "model": pattern.get("model_name"),
            "type": pattern.get("pattern_type"),
            "severity": pattern.get("severity"),
            "details": pattern.get("details"),
            "action": pattern.get("suggested_action"),
        })

    # 4. Generate recommendations
    recommendations = []

    # Thresholds from Week 2 analysis
    if len(new_models) > 50:
        recommendations.append({
            "priority": "high",
            "action": "investigate_new_models",
            "reason": f"Unusually high number of new models ({len(new_models)}). "
                      "Consider researching for provider announcement or partnership.",
        })

    if pricing_updates > 100:
        recommendations.append({
            "priority": "high",
            "action": "investigate_pricing_event",
            "reason": f"Major pricing event detected ({pricing_updates} updates). "
                      "Research for provider price change announcement.",
        })

    if len(deprecated_models) > 10:
        recommendations.append({
            "priority": "medium",
            "action": "notify_deprecations",
            "reason": f"Multiple models deprecated ({len(deprecated_models)}). "
                      "Users may need to be notified of alternatives.",
        })

    if models_with_price_drops:
        recommendations.append({
            "priority": "medium",
            "action": "verify_price_drops",
            "reason": f"Suspicious price drops detected ({len(models_with_price_drops)} models). "
                      "Verify via official documentation before promoting savings.",
        })

    if len(models_missing_pricing) > 20:
        recommendations.append({
            "priority": "low",
            "action": "research_missing_pricing",
            "reason": f"Many models missing pricing ({len(models_missing_pricing)}). "
                      "Consider batch research to fill gaps.",
        })

    # Add validation-based recommendations
    if validation_confidence < 0.7:
        recommendations.append({
            "priority": "high",
            "action": "full_investigation",
            "reason": f"Low confidence score ({validation_confidence:.2f}). "
                      "Full investigation recommended before trusting results.",
        })

    analysis["recommendations"] = recommendations

    # 5. Calculate overall confidence
    # Combine validation confidence with heuristics
    overall_confidence = validation_confidence

    # Reduce confidence for unusual patterns
    if len(new_models) > 100:
        overall_confidence *= 0.9
    if len(deprecated_models) > 50:
        overall_confidence *= 0.85
    if len(suspicious_patterns) > 10:
        overall_confidence *= 0.8

    analysis["confidence_score"] = round(overall_confidence, 2)
    analysis["requires_investigation"] = overall_confidence < 0.9 or len(suspicious_patterns) > 0

    # 6. Generate summary
    summary_parts = []
    summary_parts.append(f"Synced: {len(new_models)} new, {pricing_updates} pricing updates, "
                        f"{len(deprecated_models)} deprecated")

    if len(suspicious_patterns) > 0:
        summary_parts.append(f"Suspicious: {len(suspicious_patterns)} patterns detected")

    if overall_confidence < 0.9:
        summary_parts.append(f"Confidence: {overall_confidence:.0%} - investigation needed")
    else:
        summary_parts.append(f"Confidence: {overall_confidence:.0%} - data looks reliable")

    analysis["summary"] = ". ".join(summary_parts)

    return analysis


def get_models_needing_research(
    db: Session,
    provider: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """
    Get models that are missing pricing or have suspicious data (Week 4/5).

    This helps agents identify which models need manual research or verification.

    Args:
        db: Database session
        provider: Optional provider filter
        limit: Maximum number of results

    Returns:
        List of models needing research with metadata
    """
    from modules.models import ProviderModel

    query = db.query(ProviderModel).filter(
        ProviderModel.is_available == True,
        ProviderModel.is_deprecated == False,
    )

    if provider:
        query = query.filter(ProviderModel.provider == provider)

    # Find models missing pricing or with zero pricing on paid providers
    query = query.filter(
        or_(
            # Missing pricing
            and_(
                ProviderModel.input_price_per_1m_tokens.is_(None),
                ProviderModel.output_price_per_1m_tokens.is_(None),
            ),
            # Zero pricing on non-free providers
            and_(
                ~ProviderModel.provider.in_(list(FREE_PROVIDERS)),
                ProviderModel.input_price_per_1m_tokens == 0,
                ProviderModel.output_price_per_1m_tokens == 0,
            ),
        )
    )

    models = query.limit(limit).all()

    results = []
    for model in models:
        results.append({
            "model_name": model.model_name,
            "provider": model.provider,
            "display_name": model.display_name,
            "input_price": float(model.input_price_per_1m_tokens) if model.input_price_per_1m_tokens else None,
            "output_price": float(model.output_price_per_1m_tokens) if model.output_price_per_1m_tokens else None,
            "last_verified": model.last_verified.isoformat() if model.last_verified else None,
            "research_reason": "missing_pricing" if model.input_price_per_1m_tokens is None else "zero_pricing",
        })

    return results


# =============================================================================
# WEEK 5: SELF-HEALING PRICING DATABASE
# =============================================================================


def update_model_pricing_from_research(
    db: Session,
    model_name: str,
    provider: str,
    input_price_per_1m: Optional[float] = None,
    output_price_per_1m: Optional[float] = None,
    source_url: Optional[str] = None,
    researcher: str = "admin-agent",
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Update model pricing based on research results (Week 5 self-healing).

    This function allows agents to correct pricing data after researching
    official documentation or announcements. It tracks the change with
    full audit trail.

    Args:
        db: Database session
        model_name: Model name to update
        provider: Provider name
        input_price_per_1m: New input price per 1M tokens (or None to keep existing)
        output_price_per_1m: New output price per 1M tokens (or None to keep existing)
        source_url: URL to documentation or announcement
        researcher: Who performed the research (e.g., "admin-agent")
        notes: Additional notes about the update

    Returns:
        Dict with update result:
        - success: bool
        - message: Result message
        - changes: List of changes made
    """
    from modules.models import ProviderModel

    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name,
    ).first()

    if not model:
        return {
            "success": False,
            "message": f"Model {provider}/{model_name} not found",
            "changes": [],
        }

    changes = []

    # Track old values for audit
    old_input = float(model.input_price_per_1m_tokens) if model.input_price_per_1m_tokens else None
    old_output = float(model.output_price_per_1m_tokens) if model.output_price_per_1m_tokens else None

    # Update input pricing
    if input_price_per_1m is not None and input_price_per_1m != old_input:
        # Track capability change for audit
        track_capability_change(
            db, model.id,
            field_name="input_price_per_1m_tokens",
            old_value=old_input,
            new_value=input_price_per_1m,
            changed_by=researcher,
            change_method="research",
            verification_url=source_url,
            change_reason=notes or "Pricing corrected via research",
            commit=False,
        )
        model.input_price_per_1m_tokens = input_price_per_1m
        changes.append({
            "field": "input_price_per_1m_tokens",
            "old": old_input,
            "new": input_price_per_1m,
        })
        logger.info(
            f"SELF-HEAL: {model_name} input pricing updated "
            f"${old_input or 0:.4f} → ${input_price_per_1m:.4f} "
            f"(source: {source_url or 'research'})"
        )

    # Update output pricing
    if output_price_per_1m is not None and output_price_per_1m != old_output:
        track_capability_change(
            db, model.id,
            field_name="output_price_per_1m_tokens",
            old_value=old_output,
            new_value=output_price_per_1m,
            changed_by=researcher,
            change_method="research",
            verification_url=source_url,
            change_reason=notes or "Pricing corrected via research",
            commit=False,
        )
        model.output_price_per_1m_tokens = output_price_per_1m
        changes.append({
            "field": "output_price_per_1m_tokens",
            "old": old_output,
            "new": output_price_per_1m,
        })
        logger.info(
            f"SELF-HEAL: {model_name} output pricing updated "
            f"${old_output or 0:.4f} → ${output_price_per_1m:.4f} "
            f"(source: {source_url or 'research'})"
        )

    # Update verification metadata
    model.last_verified = datetime.now(timezone.utc)
    model.verified_by = researcher
    model.verification_method = "research"
    model.data_source = "manual_research"

    # Increase confidence since it was manually verified
    if model.confidence_score is None or model.confidence_score < 0.95:
        model.confidence_score = 0.95

    if changes:
        db.commit()
        return {
            "success": True,
            "message": f"Updated {len(changes)} pricing field(s) for {model_name}",
            "changes": changes,
            "source_url": source_url,
        }
    else:
        return {
            "success": True,
            "message": f"No changes needed for {model_name}",
            "changes": [],
        }


def mark_model_verified(
    db: Session,
    model_name: str,
    provider: str,
    verified_by: str = "admin-agent",
    verification_url: Optional[str] = None,
    confidence_score: float = 0.95,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Mark a model as verified after spot-checking (Week 5 self-healing).

    Use this after spot-checking confirms the data is correct, or after
    investigating a suspicious pattern and determining it's legitimate.

    Args:
        db: Database session
        model_name: Model name to verify
        provider: Provider name
        verified_by: Who verified (e.g., "admin-agent")
        verification_url: URL to documentation
        confidence_score: New confidence score (0.0 to 1.0)
        notes: Verification notes

    Returns:
        Dict with result
    """
    from modules.models import ProviderModel

    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name,
    ).first()

    if not model:
        return {
            "success": False,
            "message": f"Model {provider}/{model_name} not found",
        }

    model.last_verified = datetime.now(timezone.utc)
    model.verified_by = verified_by
    model.verification_method = "manual_verification"
    model.confidence_score = confidence_score

    # Store verification URL and notes in metadata if model has that field
    if hasattr(model, 'metadata') and model.metadata is not None:
        model.metadata = model.metadata or {}
        model.metadata["last_verification_url"] = verification_url
        model.metadata["last_verification_notes"] = notes

    db.commit()

    logger.info(
        f"VERIFIED: {model_name} marked as verified by {verified_by} "
        f"(confidence: {confidence_score:.0%})"
    )

    return {
        "success": True,
        "message": f"Model {model_name} marked as verified",
        "confidence_score": confidence_score,
        "verified_at": model.last_verified.isoformat(),
    }


def get_self_healing_status(db: Session) -> Dict[str, Any]:
    """
    Get status of the self-healing pricing database (Week 5).

    Returns metrics on data quality, verification status, and recommendations.

    Args:
        db: Database session

    Returns:
        Dict with self-healing status and metrics
    """
    from modules.models import ProviderModel
    from sqlalchemy import func

    # Total models
    total = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True
    ).scalar()

    # Models with verified pricing (confidence > 0.9)
    verified = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True,
        ProviderModel.confidence_score >= 0.9,
    ).scalar()

    # Models missing pricing
    missing_pricing = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True,
        ProviderModel.input_price_per_1m_tokens.is_(None),
        ProviderModel.output_price_per_1m_tokens.is_(None),
    ).scalar()

    # Models with zero pricing on paid providers
    zero_pricing = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True,
        ~ProviderModel.provider.in_(list(FREE_PROVIDERS)),
        ProviderModel.input_price_per_1m_tokens == 0,
        ProviderModel.output_price_per_1m_tokens == 0,
    ).scalar()

    # Models not verified recently (>30 days)
    from datetime import timedelta
    stale_date = datetime.now(timezone.utc) - timedelta(days=30)
    stale = db.query(func.count(ProviderModel.id)).filter(
        ProviderModel.is_available == True,
        or_(
            ProviderModel.last_verified.is_(None),
            ProviderModel.last_verified < stale_date,
        )
    ).scalar()

    # Calculate health score
    if total == 0:
        health_score = 1.0
    else:
        # Higher = better
        verification_rate = verified / total if total > 0 else 0
        missing_rate = 1 - (missing_pricing / total) if total > 0 else 1
        zero_rate = 1 - (zero_pricing / total) if total > 0 else 1
        freshness_rate = 1 - (stale / total) if total > 0 else 1

        health_score = (verification_rate * 0.3 +
                       missing_rate * 0.3 +
                       zero_rate * 0.2 +
                       freshness_rate * 0.2)

    # Generate recommendations
    recommendations = []
    if missing_pricing > 10:
        recommendations.append({
            "priority": "high",
            "action": "research_missing_pricing",
            "count": missing_pricing,
            "reason": f"{missing_pricing} models missing pricing data",
        })
    if zero_pricing > 5:
        recommendations.append({
            "priority": "medium",
            "action": "verify_zero_pricing",
            "count": zero_pricing,
            "reason": f"{zero_pricing} models have suspicious $0 pricing",
        })
    if stale > total * 0.5:  # More than 50% stale
        recommendations.append({
            "priority": "low",
            "action": "refresh_verification",
            "count": stale,
            "reason": f"{stale} models haven't been verified in 30+ days",
        })

    return {
        "total_models": total,
        "verified_models": verified,
        "verification_rate": round(verified / total * 100, 1) if total > 0 else 100,
        "missing_pricing": missing_pricing,
        "zero_pricing": zero_pricing,
        "stale_models": stale,
        "health_score": round(health_score, 2),
        "health_grade": (
            "A" if health_score >= 0.9 else
            "B" if health_score >= 0.8 else
            "C" if health_score >= 0.7 else
            "D" if health_score >= 0.6 else "F"
        ),
        "recommendations": recommendations,
        "last_check": datetime.now(timezone.utc).isoformat(),
    }


# =============================================================================
# WORKFLOW HELPER FUNCTIONS
# =============================================================================


def workflow_sync_all_providers(
    ecosystem_id: int = 1,
    providers: List[str] = None
) -> Dict[str, Any]:
    """
    Workflow-callable function to sync models from multiple providers.

    Args:
        ecosystem_id: Ecosystem context for API key lookup
        providers: List of provider names to sync (default: ["openrouter"])

    Returns:
        Dictionary with sync results per provider and aggregate stats
    """
    from modules.database import SessionLocal

    if providers is None:
        providers = ["openrouter"]

    db = SessionLocal()
    try:
        results = {}
        total_new = 0
        total_updated = 0
        total_deprecated = 0
        errors = []

        for provider in providers:
            try:
                result = sync_models_from_provider_api(db, provider, ecosystem_id)
                results[provider] = result

                if result.get("success"):
                    total_new += result.get("total_new", 0)
                    total_updated += result.get("total_updated", 0)
                    total_deprecated += result.get("total_deprecated", 0)
                else:
                    errors.append({
                        "provider": provider,
                        "error": result.get("message", "Unknown error")
                    })
            except Exception as e:
                logger.error(f"Failed to sync provider {provider}: {e}")
                results[provider] = {
                    "success": False,
                    "error": str(e)
                }
                errors.append({
                    "provider": provider,
                    "error": str(e)
                })

        # Get updated catalog stats
        catalog_stats = get_provider_model_stats(db)

        return {
            "success": len(errors) == 0,
            "providers_synced": len(providers),
            "providers_failed": len(errors),
            "total_new": total_new,
            "total_updated": total_updated,
            "total_deprecated": total_deprecated,
            "total_synced": total_new + total_updated,
            "results_by_provider": results,
            "errors": errors if errors else None,
            "catalog_stats": catalog_stats,
        }
    except Exception as e:
        logger.error(f"Workflow model sync failed: {e}")
        return {
            "success": False,
            "error": str(e),
            "providers_synced": 0,
            "total_synced": 0,
        }
    finally:
        db.close()
