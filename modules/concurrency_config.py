"""
Centralized Concurrency Configuration

Controls concurrency limits across multiple layers of the platform:
- LLM API call semaphore
- LangGraph execution
- Conversation execution
- Embedding generation
- Background scheduler

Default profile is 'cloud' optimized for cloud LLM providers (OpenRouter, OpenAI, etc).
Local profiles (conservative, balanced, aggressive) are available for self-hosted LLM setups.

Environment variables can override settings:
- CONCURRENCY_PROFILE: Profile name (cloud, production, conservative, balanced, aggressive)
- Individual overrides: LLM_SEMAPHORE_LIMIT, EMBEDDING_MAX_CONCURRENT, etc.

Usage:
    from modules.concurrency_config import get_concurrency_config

    config = get_concurrency_config()
    print(f"LLM semaphore limit: {config.llm_semaphore_limit}")
"""

import os
import logging
from dataclasses import dataclass
from typing import Optional, Dict, Any
from enum import Enum

from modules.utils import safe_int_env

logger = logging.getLogger(__name__)


class ConcurrencyProfile(Enum):
    """Predefined concurrency profiles."""
    CLOUD = "cloud"              # Cloud providers (default for dev)
    PRODUCTION = "production"    # Cloud providers at scale
    CONSERVATIVE = "conservative"  # Local: Big models, sequential
    BALANCED = "balanced"          # Local: Mixed workloads
    AGGRESSIVE = "aggressive"      # Local: Small models, high throughput


@dataclass
class ConcurrencyConfig:
    """
    Centralized concurrency configuration.

    Attributes:
        profile_name: Name of the active profile
        llm_semaphore_limit: Max concurrent LLM API calls
        langgraph_max_concurrency: Max parallel nodes in LangGraph execution
        conversation_max_concurrent: Max simultaneous conversation executions
        embedding_max_concurrent: Max concurrent embedding generations
        scheduler_max_concurrent: Max concurrent background jobs
        description: Human-readable description of the profile
    """
    profile_name: str
    llm_semaphore_limit: int
    langgraph_max_concurrency: int
    conversation_max_concurrent: int
    embedding_max_concurrent: int
    scheduler_max_concurrent: int
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert config to dictionary for serialization/logging."""
        return {
            "profile_name": self.profile_name,
            "llm_semaphore_limit": self.llm_semaphore_limit,
            "langgraph_max_concurrency": self.langgraph_max_concurrency,
            "conversation_max_concurrent": self.conversation_max_concurrent,
            "embedding_max_concurrent": self.embedding_max_concurrent,
            "scheduler_max_concurrent": self.scheduler_max_concurrent,
            "description": self.description,
        }

    def __str__(self) -> str:
        return (
            f"ConcurrencyConfig(profile={self.profile_name}, "
            f"llm_sem={self.llm_semaphore_limit}, "
            f"langgraph={self.langgraph_max_concurrency}, "
            f"conv={self.conversation_max_concurrent}, "
            f"embed={self.embedding_max_concurrent}, "
            f"sched={self.scheduler_max_concurrent})"
        )


# Predefined profiles
CONCURRENCY_PROFILES: Dict[str, ConcurrencyConfig] = {
    # Cloud: Default for cloud LLM providers (OpenRouter, OpenAI, Anthropic, etc)
    ConcurrencyProfile.CLOUD.value: ConcurrencyConfig(
        profile_name="cloud",
        llm_semaphore_limit=10,
        langgraph_max_concurrency=10,
        conversation_max_concurrent=5,
        embedding_max_concurrent=4,
        scheduler_max_concurrent=40,
        description="Cloud providers - development/staging (default)"
    ),

    # Production: High-scale cloud deployment with generous limits
    ConcurrencyProfile.PRODUCTION.value: ConcurrencyConfig(
        profile_name="production",
        llm_semaphore_limit=25,
        langgraph_max_concurrency=20,
        conversation_max_concurrent=20,
        embedding_max_concurrent=8,
        scheduler_max_concurrent=100,
        description="Cloud providers - production scale deployment"
    ),

    # Conservative: For local big models (32B+) on limited VRAM
    ConcurrencyProfile.CONSERVATIVE.value: ConcurrencyConfig(
        profile_name="conservative",
        llm_semaphore_limit=1,
        langgraph_max_concurrency=2,
        conversation_max_concurrent=2,
        embedding_max_concurrent=1,
        scheduler_max_concurrent=4,
        description="Local: Big models (32B+), sequential execution"
    ),

    # Balanced: For local medium-sized models (13B-30B)
    ConcurrencyProfile.BALANCED.value: ConcurrencyConfig(
        profile_name="balanced",
        llm_semaphore_limit=2,
        langgraph_max_concurrency=4,
        conversation_max_concurrent=3,
        embedding_max_concurrent=1,
        scheduler_max_concurrent=8,
        description="Local: Mixed workloads, moderate parallelism"
    ),

    # Aggressive: For local small models (7B-8B) that fit in VRAM
    ConcurrencyProfile.AGGRESSIVE.value: ConcurrencyConfig(
        profile_name="aggressive",
        llm_semaphore_limit=4,
        langgraph_max_concurrency=8,
        conversation_max_concurrent=4,
        embedding_max_concurrent=2,
        scheduler_max_concurrent=16,
        description="Local: Small models (7B-8B), high throughput"
    ),
}

# Default profile
DEFAULT_PROFILE = ConcurrencyProfile.CLOUD.value

# Global singleton instance
_global_config: Optional[ConcurrencyConfig] = None


def _default_profile_for_environment() -> str:
    """The default concurrency profile when none is explicitly configured.

    Production runs the high-concurrency ``cloud`` profile; any non-production
    environment defaults to a local profile so a single box -- especially one
    driving local models on a single GPU -- is not handed production
    concurrency. (The old blanket ``cloud`` default meant a fully-local reset
    ran with a 10-wide LLM semaphore against one GPU.) An explicit
    ``CONCURRENCY_PROFILE`` (or individual override) always wins over this.
    Fail-closed to ``cloud`` so production is never accidentally throttled.
    """
    try:
        from modules.mcp_environment_profiles import get_current_environment
        env = get_current_environment()
    except Exception:
        return ConcurrencyProfile.CLOUD.value
    if env == "prod":
        return ConcurrencyProfile.CLOUD.value
    if env == "dev":
        return ConcurrencyProfile.BALANCED.value
    if env in ("local", "minimal", "admin_only"):
        return ConcurrencyProfile.CONSERVATIVE.value
    return ConcurrencyProfile.CLOUD.value  # unknown -> safe for prod


def _load_config_from_env() -> ConcurrencyConfig:
    """
    Load concurrency configuration from environment variables.

    Environment variables (in order of precedence):
    1. Individual overrides (LLM_SEMAPHORE_LIMIT, etc.)
    2. Profile selection (CONCURRENCY_PROFILE)
    3. Environment-aware default (prod->cloud, dev->balanced, local->conservative)

    Legacy support: LOCAL_OLLAMA_MODE and LOCAL_CONCURRENCY_PROFILE still work
    but CONCURRENCY_PROFILE takes precedence.

    Returns:
        ConcurrencyConfig instance
    """
    # Check for new env var first, then legacy
    profile_name = os.getenv("CONCURRENCY_PROFILE", "").strip().lower()

    # Legacy support: check old env vars if new one not set
    if not profile_name:
        legacy_profile = os.getenv("LOCAL_CONCURRENCY_PROFILE", "").strip().lower()
        legacy_local_mode = os.getenv("LOCAL_OLLAMA_MODE", "false").lower() in ("true", "1", "yes")

        if legacy_profile:
            profile_name = legacy_profile
        elif legacy_local_mode:
            profile_name = "conservative"
        else:
            profile_name = _default_profile_for_environment()

    # Get base profile
    if profile_name in CONCURRENCY_PROFILES:
        base_config = CONCURRENCY_PROFILES[profile_name]
    else:
        env_default = _default_profile_for_environment()
        logger.warning(
            f"Unknown concurrency profile '{profile_name}', using '{env_default}'"
        )
        base_config = CONCURRENCY_PROFILES[env_default]

    # Apply individual overrides from environment
    config = ConcurrencyConfig(
        profile_name=f"{base_config.profile_name}_custom" if _has_env_overrides() else base_config.profile_name,
        llm_semaphore_limit=safe_int_env("LLM_SEMAPHORE_LIMIT", base_config.llm_semaphore_limit),
        langgraph_max_concurrency=safe_int_env("LANGGRAPH_MAX_CONCURRENCY", base_config.langgraph_max_concurrency),
        conversation_max_concurrent=safe_int_env("CONVERSATION_MAX_CONCURRENT", base_config.conversation_max_concurrent),
        embedding_max_concurrent=safe_int_env("EMBEDDING_MAX_CONCURRENT", base_config.embedding_max_concurrent),
        scheduler_max_concurrent=safe_int_env("SCHEDULER_MAX_CONCURRENT_JOBS", base_config.scheduler_max_concurrent),
        description=base_config.description,
    )

    return config


def _has_env_overrides() -> bool:
    """Check if any individual override env vars are set (non-empty)."""
    override_vars = [
        "LLM_SEMAPHORE_LIMIT",
        "LANGGRAPH_MAX_CONCURRENCY",
        "CONVERSATION_MAX_CONCURRENT",
        "EMBEDDING_MAX_CONCURRENT",
    ]
    return any(os.getenv(var, '').strip() != '' for var in override_vars)


def get_concurrency_config() -> ConcurrencyConfig:
    """
    Get the global concurrency configuration.

    Loads from environment on first call, then returns cached instance.

    Returns:
        ConcurrencyConfig instance
    """
    global _global_config

    if _global_config is None:
        _global_config = _load_config_from_env()
        logger.info(f"Loaded concurrency config: {_global_config}")

    return _global_config


def initialize_concurrency_config(profile: Optional[str] = None) -> ConcurrencyConfig:
    """
    Initialize or reinitialize the global concurrency configuration.

    Call this at application startup to ensure config is loaded.
    Can also be used to switch profiles at runtime (for testing).

    Args:
        profile: Optional profile name to force (ignores env vars)

    Returns:
        ConcurrencyConfig instance
    """
    global _global_config

    if profile:
        if profile in CONCURRENCY_PROFILES:
            _global_config = CONCURRENCY_PROFILES[profile]
        else:
            raise ValueError(f"Unknown profile: {profile}. Available: {list(CONCURRENCY_PROFILES.keys())}")
        logger.info(f"Initialized concurrency config with forced profile: {_global_config}")
    else:
        _global_config = _load_config_from_env()
        logger.info(f"Initialized concurrency config from environment: {_global_config}")

    return _global_config


def get_profile_names() -> list:
    """Get list of available profile names."""
    return list(CONCURRENCY_PROFILES.keys())


def get_profile_info() -> Dict[str, Dict[str, Any]]:
    """Get information about all available profiles."""
    return {name: config.to_dict() for name, config in CONCURRENCY_PROFILES.items()}


# Legacy compatibility - these properties were used when ollama_num_parallel was tracked
# Keep the attribute access working for any code that references it
@property
def ollama_num_parallel(self) -> int:
    """Legacy: Returns llm_semaphore_limit for backward compatibility."""
    return self.llm_semaphore_limit

# Patch the dataclass to support legacy attribute
ConcurrencyConfig.ollama_num_parallel = property(lambda self: self.llm_semaphore_limit)
