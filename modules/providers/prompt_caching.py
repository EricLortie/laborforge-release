"""
Provider-Aware Prompt Caching for LaborForge

This module adds LLM-level prompt caching support by injecting cache_control
markers into messages. Different providers have different caching mechanisms:

- Anthropic/Claude: Explicit cache_control blocks with ephemeral or TTL-based caching
- OpenRouter: Passes through cache_control to underlying provider (Anthropic, etc.)
- OpenAI: Automatic prefix caching (no explicit markers needed, but safe to include)
- Google/Gemini: Context caching via LiteLLM (supports cache_control, min 2048 tokens)
- Others: Ignore cache_control (safe no-op)

Usage:
    from modules.providers.prompt_caching import apply_prompt_caching

    # Transform messages before sending to LLM
    cached_messages = apply_prompt_caching(
        messages=messages,
        provider="openrouter",
        model="anthropic/claude-3-5-sonnet",
        cache_system_prompt=True,
    )

References:
- LiteLLM Prompt Caching: https://docs.litellm.ai/docs/completion/prompt_caching
- OpenRouter Caching: https://openrouter.ai/docs/guides/best-practices/prompt-caching
- Anthropic Caching: https://docs.anthropic.com/en/docs/build-with-claude/prompt-caching
"""

import logging
from typing import Any, Dict, List, Optional, Union
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class CachingStrategy(Enum):
    """Caching strategies supported by different providers."""
    NONE = "none"                    # No caching support
    ANTHROPIC = "anthropic"          # Explicit cache_control blocks (used by Anthropic, Gemini via LiteLLM)
    OPENAI_AUTO = "openai_auto"      # Automatic prefix caching (no explicit markers needed)


@dataclass
class ProviderCachingConfig:
    """Configuration for a provider's caching capabilities."""
    strategy: CachingStrategy
    supports_cache_control: bool = False
    supports_ttl: bool = False
    default_ttl: Optional[str] = None  # "ephemeral" or specific TTL
    min_cacheable_tokens: int = 1024   # Minimum tokens to benefit from caching
    max_cache_blocks: int = 4          # Max content blocks with cache_control

    # Cost modifiers (for logging/metrics)
    cache_write_multiplier: float = 1.25  # Cost multiplier for cache writes
    cache_read_multiplier: float = 0.1    # Cost multiplier for cache reads


# Provider caching configurations
# These define how each provider handles prompt caching
PROVIDER_CACHING_CONFIG: Dict[str, ProviderCachingConfig] = {
    # Anthropic - explicit cache_control with ephemeral caching
    "anthropic": ProviderCachingConfig(
        strategy=CachingStrategy.ANTHROPIC,
        supports_cache_control=True,
        supports_ttl=True,
        default_ttl="ephemeral",
        min_cacheable_tokens=1024,
        max_cache_blocks=4,
        cache_write_multiplier=1.25,
        cache_read_multiplier=0.1,
    ),

    # OpenRouter - passes through to underlying provider
    # For Anthropic models via OpenRouter, cache_control works
    "openrouter": ProviderCachingConfig(
        strategy=CachingStrategy.ANTHROPIC,  # Uses Anthropic-style for Claude models
        supports_cache_control=True,
        supports_ttl=True,
        default_ttl="ephemeral",
        min_cacheable_tokens=1024,
        max_cache_blocks=4,
        cache_write_multiplier=1.25,
        cache_read_multiplier=0.1,
    ),

    # OpenAI - automatic prefix caching (no explicit markers needed)
    "openai": ProviderCachingConfig(
        strategy=CachingStrategy.OPENAI_AUTO,
        supports_cache_control=False,  # Ignored but safe to include
        supports_ttl=False,
        min_cacheable_tokens=1024,
        cache_write_multiplier=1.0,  # No write cost
        cache_read_multiplier=0.5,   # 50% discount
    ),

    # Google/Gemini - supports cache_control (direct or via OpenRouter)
    # Direct Gemini: min 2048 tokens, 90% discount on 2.5+
    # Via OpenRouter: min 4096 tokens, 75% discount
    "gemini": ProviderCachingConfig(
        strategy=CachingStrategy.ANTHROPIC,  # Same cache_control syntax
        supports_cache_control=True,
        supports_ttl=True,
        default_ttl="ephemeral",
        min_cacheable_tokens=2048,  # Direct Gemini minimum
        max_cache_blocks=1,  # Gemini only allows 1 continuous block
        cache_write_multiplier=1.25,  # 1.25x for 5-min TTL
        cache_read_multiplier=0.25,   # 75% discount
    ),
    "google": ProviderCachingConfig(
        strategy=CachingStrategy.ANTHROPIC,  # Same cache_control syntax
        supports_cache_control=True,
        supports_ttl=True,
        default_ttl="ephemeral",
        min_cacheable_tokens=2048,
        max_cache_blocks=1,
        cache_write_multiplier=1.25,
        cache_read_multiplier=0.25,
    ),

    # Ollama - no caching support
    "ollama": ProviderCachingConfig(
        strategy=CachingStrategy.NONE,
        supports_cache_control=False,
    ),

    # Other providers - default to no caching
    "huggingface": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "mistral": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "cohere": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "together": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "perplexity": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "groq": ProviderCachingConfig(strategy=CachingStrategy.NONE),
    "deepseek": ProviderCachingConfig(strategy=CachingStrategy.NONE),
}


def get_caching_config(provider: str) -> ProviderCachingConfig:
    """
    Get caching configuration for a provider.

    Args:
        provider: Provider name (e.g., "openrouter", "anthropic")

    Returns:
        ProviderCachingConfig for the provider
    """
    return PROVIDER_CACHING_CONFIG.get(
        provider.lower(),
        ProviderCachingConfig(strategy=CachingStrategy.NONE)
    )


def should_use_anthropic_caching(provider: str, model: Optional[str] = None) -> bool:
    """
    Determine if cache_control syntax should be used for prompt caching.

    LiteLLM has unified cache_control support across providers:
    - Anthropic/Claude: Native cache_control support
    - Google/Gemini: LiteLLM translates cache_control to Gemini's context caching
    - OpenAI: Automatic prefix caching (cache_control ignored but safe)

    For OpenRouter, we check if the model supports cache_control.

    Args:
        provider: Provider name
        model: Model name (optional, used to detect supported models on OpenRouter)

    Returns:
        True if cache_control syntax should be used
    """
    config = get_caching_config(provider)

    if config.strategy != CachingStrategy.ANTHROPIC:
        return False

    # For OpenRouter, check if the underlying model supports cache_control
    if provider.lower() == "openrouter" and model:
        model_lower = model.lower()
        # Models that support cache_control via LiteLLM:
        # - Claude/Anthropic: Native support
        # - Gemini/Google: LiteLLM translates to context caching API
        supported_prefixes = [
            "claude", "anthropic",  # Anthropic models
            "gemini", "google/gemini",  # Google Gemini models
        ]
        return any(x in model_lower for x in supported_prefixes)

    return config.supports_cache_control


def _convert_to_cached_content_blocks(
    content: Union[str, List[Dict[str, Any]]],
    cache_control: Dict[str, str],
    max_blocks: int = 4,
) -> List[Dict[str, Any]]:
    """
    Convert message content to content blocks with cache_control.

    The cache_control is added to the LAST content block per Anthropic's spec.

    Args:
        content: String content or list of content blocks
        cache_control: Cache control dict (e.g., {"type": "ephemeral"})
        max_blocks: Maximum blocks that can have cache_control

    Returns:
        List of content blocks with cache_control on the last block
    """
    if isinstance(content, str):
        # Convert string to single content block with cache_control
        return [
            {
                "type": "text",
                "text": content,
                "cache_control": cache_control,
            }
        ]

    elif isinstance(content, list):
        # Content is already blocks - add cache_control to the last block
        if not content:
            return content

        # Deep copy to avoid mutating original
        blocks = [dict(block) for block in content]

        # Add cache_control to the last block
        if blocks:
            blocks[-1]["cache_control"] = cache_control

        return blocks

    else:
        # Unknown format - return as-is
        logger.warning(f"Unknown content format: {type(content)}")
        return content


def apply_cache_control_to_message(
    message: Dict[str, Any],
    cache_control: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Apply cache_control to a single message.

    Args:
        message: Message dict with "role" and "content"
        cache_control: Cache control dict (defaults to {"type": "ephemeral"})

    Returns:
        Message with cache_control applied to content
    """
    if cache_control is None:
        cache_control = {"type": "ephemeral"}

    content = message.get("content")
    if content is None:
        return message

    # Create new message with cached content
    cached_message = dict(message)
    cached_message["content"] = _convert_to_cached_content_blocks(
        content, cache_control
    )

    return cached_message


def apply_prompt_caching(
    messages: List[Dict[str, Any]],
    provider: str,
    model: Optional[str] = None,
    cache_system_prompt: bool = True,
    cache_first_user_message: bool = False,
    cache_control: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """
    Apply provider-appropriate prompt caching to messages.

    This is the main entry point for adding cache_control markers.

    Args:
        messages: List of message dicts
        provider: Provider name (e.g., "openrouter", "anthropic")
        model: Model name (used to detect Claude models on OpenRouter)
        cache_system_prompt: Whether to cache system prompts (recommended)
        cache_first_user_message: Whether to cache the first user message
        cache_control: Custom cache_control dict (defaults to {"type": "ephemeral"})

    Returns:
        Messages with cache_control applied where appropriate
    """
    # Check if this provider/model supports Anthropic-style caching
    if not should_use_anthropic_caching(provider, model):
        # No caching support or different caching mechanism
        # Return messages unchanged (safe no-op)
        logger.debug(
            f"Prompt caching not applicable for provider={provider}, model={model}"
        )
        return messages

    if cache_control is None:
        cache_control = {"type": "ephemeral"}

    config = get_caching_config(provider)

    # Track how many blocks we've added cache_control to
    cache_blocks_used = 0
    cached_messages = []

    for i, message in enumerate(messages):
        role = message.get("role", "")

        # Determine if this message should be cached
        should_cache = False

        if role == "system" and cache_system_prompt:
            should_cache = True
        elif role == "user" and i == 1 and cache_first_user_message:
            # First user message (after system)
            should_cache = True

        if should_cache and cache_blocks_used < config.max_cache_blocks:
            cached_message = apply_cache_control_to_message(message, cache_control)
            cached_messages.append(cached_message)
            cache_blocks_used += 1
            logger.debug(
                f"Applied cache_control to {role} message "
                f"(block {cache_blocks_used}/{config.max_cache_blocks})"
            )
        else:
            cached_messages.append(message)

    if cache_blocks_used > 0:
        logger.info(
            f"Prompt caching enabled: {cache_blocks_used} blocks marked for caching "
            f"(provider={provider}, model={model})"
        )

    return cached_messages


def apply_prompt_caching_to_langchain_messages(
    messages: List[Any],
    provider: str,
    model: Optional[str] = None,
    cache_system_prompt: bool = True,
) -> List[Any]:
    """
    Apply prompt caching to LangChain message objects.

    This converts LangChain messages to the dict format needed for cache_control,
    applies caching, then returns the modified messages.

    Note: LangChain's ChatLiteLLM may convert these back. For full control,
    use the dict-based approach with litellm.completion() directly.

    Args:
        messages: List of LangChain BaseMessage objects
        provider: Provider name
        model: Model name
        cache_system_prompt: Whether to cache system prompts

    Returns:
        List of messages with cache_control applied
    """
    from langchain_core.messages import (
        SystemMessage,
        HumanMessage,
        AIMessage,
        BaseMessage,
    )

    if not should_use_anthropic_caching(provider, model):
        return messages

    cached_messages = []
    cache_control = {"type": "ephemeral"}

    for i, msg in enumerate(messages):
        if isinstance(msg, SystemMessage) and cache_system_prompt:
            # Convert SystemMessage to use content blocks with cache_control
            content = msg.content
            if isinstance(content, str):
                # Create new SystemMessage with content blocks
                cached_content = [
                    {
                        "type": "text",
                        "text": content,
                        "cache_control": cache_control,
                    }
                ]
                # Create new message with modified content
                # Note: We need to preserve any additional kwargs
                new_msg = SystemMessage(content=cached_content)
                cached_messages.append(new_msg)
                logger.debug("Applied cache_control to SystemMessage")
            else:
                # Already has content blocks or unknown format
                cached_messages.append(msg)
        else:
            cached_messages.append(msg)

    return cached_messages


def estimate_cache_savings(
    prompt_tokens: int,
    provider: str,
    cache_hit: bool = True,
) -> Dict[str, float]:
    """
    Estimate cost savings from prompt caching.

    Args:
        prompt_tokens: Number of prompt tokens
        provider: Provider name
        cache_hit: Whether this was a cache hit (True) or cache write (False)

    Returns:
        Dict with estimated savings metrics
    """
    config = get_caching_config(provider)

    if config.strategy == CachingStrategy.NONE:
        return {
            "savings_percent": 0.0,
            "effective_multiplier": 1.0,
            "cached_tokens": 0,
        }

    if cache_hit:
        # Cache read - significant savings
        multiplier = config.cache_read_multiplier
        savings = (1.0 - multiplier) * 100
    else:
        # Cache write - slight cost increase
        multiplier = config.cache_write_multiplier
        savings = -(multiplier - 1.0) * 100  # Negative savings for writes

    return {
        "savings_percent": savings,
        "effective_multiplier": multiplier,
        "cached_tokens": prompt_tokens if cache_hit else 0,
    }


# Convenience function for LiteLLM integration
def get_litellm_cache_params(
    provider: str,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Get LiteLLM-specific caching parameters.

    Returns parameters that can be passed to litellm.completion()
    for optimal caching behavior.

    Args:
        provider: Provider name
        model: Model name

    Returns:
        Dict of LiteLLM parameters for caching
    """
    params = {}

    # Note: LiteLLM handles cache_control in messages, not as separate params
    # This function is for future extensibility if LiteLLM adds caching params

    return params
