"""
Base Mixin Class for Workflow Nodes

This module defines the abstract base class that all node mixins inherit from.
Mixins provide reusable cross-cutting concerns that can be composed onto workflow nodes.
"""

import logging
from abc import ABC
from typing import Dict, Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class NodeMixin(ABC):
    """
    Base class for all workflow node mixins.

    Mixins provide reusable cross-cutting concerns that can be composed
    onto workflow nodes using multiple inheritance. Each mixin should:

    1. Define its own configuration namespace (e.g., cache.*, retry.*)
    2. Provide helper methods that nodes can call
    3. Be independent and composable with other mixins

    Configuration Pattern:
        Mixin configurations are nested under a namespace key in node config:

        config:
          cache:
            enabled: true
            ttl: 3600
          retry:
            max_attempts: 3

    Usage:
        class MyNode(WorkflowNode, CacheableMixin, RetryableMixin):
            async def execute(self, state):
                # Use mixin methods
                cached = await self._cache_get(state)
                if cached:
                    return cached
                result = await self._with_retry(self._do_work(state))
                await self._cache_set(state, result)
                return result

    Attributes:
        node_id: Inherited from WorkflowNode
        config: Inherited from WorkflowNode
    """

    # Configuration namespace for this mixin (override in subclass)
    CONFIG_NAMESPACE: str = ""

    def _get_mixin_config(self, key: str, default: Any = None) -> Any:
        """
        Get a configuration value from this mixin's namespace.

        Args:
            key: Configuration key (without namespace prefix)
            default: Default value if not found

        Returns:
            Configuration value or default

        Example:
            For CacheableMixin with CONFIG_NAMESPACE = "cache":
            self._get_mixin_config("ttl", 3600)
            # Looks up config.cache.ttl
        """
        if not hasattr(self, 'config'):
            return default

        namespace_config = self.config.get(self.CONFIG_NAMESPACE, {})
        if isinstance(namespace_config, dict):
            return namespace_config.get(key, default)
        return default

    def _get_mixin_config_bool(self, key: str, default: bool = False) -> bool:
        """
        Get a boolean configuration value with proper type coercion.

        Args:
            key: Configuration key
            default: Default boolean value

        Returns:
            Boolean configuration value
        """
        value = self._get_mixin_config(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in ('true', '1', 'yes', 'on')
        return bool(value)

    def _get_mixin_config_int(self, key: str, default: int = 0) -> int:
        """
        Get an integer configuration value with proper type coercion.

        Args:
            key: Configuration key
            default: Default integer value

        Returns:
            Integer configuration value
        """
        value = self._get_mixin_config(key, default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _get_mixin_config_float(self, key: str, default: float = 0.0) -> float:
        """
        Get a float configuration value with proper type coercion.

        Args:
            key: Configuration key
            default: Default float value

        Returns:
            Float configuration value
        """
        value = self._get_mixin_config(key, default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _get_mixin_config_list(self, key: str, default: Optional[list] = None) -> list:
        """
        Get a list configuration value.

        Args:
            key: Configuration key
            default: Default list value

        Returns:
            List configuration value
        """
        if default is None:
            default = []
        value = self._get_mixin_config(key, default)
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            # Try comma-separated values
            return [v.strip() for v in value.split(',') if v.strip()]
        return default

    def _log_mixin(self, level: str, message: str, **kwargs):
        """
        Log a message with mixin context.

        Args:
            level: Log level ('debug', 'info', 'warning', 'error')
            message: Log message
            **kwargs: Additional context
        """
        node_id = getattr(self, 'node_id', 'unknown')
        mixin_name = self.__class__.__name__

        full_message = f"[{node_id}:{mixin_name}] {message}"

        log_func = getattr(logger, level, logger.info)
        log_func(full_message, extra=kwargs)
