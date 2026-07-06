"""
Coding Agent Backend Factory

Creates and manages coding agent backend instances based on configuration.
"""

import logging
from typing import Dict, Optional, Type

from modules.providers.coding_agents.base import (
    BaseCodingAgentBackend,
    CodingAgentConfig,
)

logger = logging.getLogger(__name__)

# Registry of available backends
_backend_registry: Dict[str, Type[BaseCodingAgentBackend]] = {}

# Singleton instances
_backend_instances: Dict[str, BaseCodingAgentBackend] = {}


def register_backend(
    backend_id: str,
    backend_class: Type[BaseCodingAgentBackend],
) -> None:
    """
    Register a coding agent backend.

    Args:
        backend_id: Unique identifier for the backend
        backend_class: Backend implementation class
    """
    _backend_registry[backend_id] = backend_class
    logger.debug(f"Registered coding agent backend: {backend_id}")


def get_available_backends() -> Dict[str, Type[BaseCodingAgentBackend]]:
    """Get all registered backends."""
    return _backend_registry.copy()


def get_coding_agent_backend(
    backend_id: str = "claude_code",
    config: Optional[CodingAgentConfig] = None,
    force_new: bool = False,
) -> BaseCodingAgentBackend:
    """
    Get a coding agent backend instance.

    Args:
        backend_id: Backend identifier (default: claude_code)
        config: Optional configuration override
        force_new: Force creation of new instance

    Returns:
        Configured backend instance

    Raises:
        ValueError: If backend is not registered
    """
    if backend_id not in _backend_registry:
        available = list(_backend_registry.keys())
        raise ValueError(
            f"Unknown coding agent backend: {backend_id}. "
            f"Available: {available}"
        )

    # Return cached instance if available
    if not force_new and backend_id in _backend_instances:
        return _backend_instances[backend_id]

    # Create new instance
    backend_class = _backend_registry[backend_id]

    if config is None:
        config = _get_default_config(backend_id)

    instance = backend_class(config)
    _backend_instances[backend_id] = instance

    logger.info(f"Created coding agent backend: {backend_id}")
    return instance


def _get_default_config(backend_id: str) -> CodingAgentConfig:
    """Get default configuration for a backend."""
    from modules.providers.coding_agents.base import CodingCapability

    # Default configurations per backend
    defaults = {
        "claude_code": CodingAgentConfig(
            backend_id="claude_code",
            display_name="Claude Code",
            gateway_url="http://claude-code:8090",
            max_turns=25,
            timeout_seconds=600,
            capabilities=[
                CodingCapability.CODE_GENERATION,
                CodingCapability.CODE_REVIEW,
                CodingCapability.BUG_FIXING,
                CodingCapability.REFACTORING,
                CodingCapability.TESTING,
                CodingCapability.DOCUMENTATION,
                CodingCapability.GIT_CLONE,
                CodingCapability.GIT_COMMIT,
                CodingCapability.GIT_PUSH,
                CodingCapability.GIT_PR,
                CodingCapability.DOCKER_BUILD,
                CodingCapability.CODEBASE_ANALYSIS,
                CodingCapability.MULTI_TURN_SESSIONS,
            ],
        ),
        "aider": CodingAgentConfig(
            backend_id="aider",
            display_name="Aider",
            max_turns=10,
            timeout_seconds=300,
            capabilities=[
                CodingCapability.CODE_GENERATION,
                CodingCapability.BUG_FIXING,
                CodingCapability.REFACTORING,
                CodingCapability.GIT_COMMIT,
                CodingCapability.MULTI_TURN_SESSIONS,
            ],
        ),
        "cursor": CodingAgentConfig(
            backend_id="cursor",
            display_name="Cursor",
            max_turns=20,
            timeout_seconds=600,
            capabilities=[
                CodingCapability.CODE_GENERATION,
                CodingCapability.CODE_REVIEW,
                CodingCapability.BUG_FIXING,
                CodingCapability.REFACTORING,
                CodingCapability.CODEBASE_ANALYSIS,
            ],
        ),
    }

    return defaults.get(
        backend_id,
        CodingAgentConfig(
            backend_id=backend_id,
            display_name=backend_id.replace("_", " ").title(),
        ),
    )


def reset_backends() -> None:
    """Reset all backend instances (for testing)."""
    global _backend_instances
    _backend_instances = {}


# Auto-register backends on import
def _auto_register_backends():
    """Auto-register available backends."""
    try:
        from modules.providers.coding_agents.backends.claude_code import (
            ClaudeCodeBackend,
        )
        register_backend("claude_code", ClaudeCodeBackend)
    except ImportError:
        logger.debug("Claude Code backend not available")

    # Future backends can be registered here
    # try:
    #     from modules.providers.coding_agents.backends.aider import AiderBackend
    #     register_backend("aider", AiderBackend)
    # except ImportError:
    #     pass


_auto_register_backends()
