"""
Integration Provider Kind registry + router factory.

See ``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md`` for the
multi-PR plan this module is part of.

This PR (the foundation): lays down ``ProviderKindConfig``,
``AdminPolicy``, ``SensitiveFieldPolicy``, ``ExtraEndpoint``, the
``make_provider_router`` factory, and the supporting policy helpers.
No existing router has been migrated yet — that starts in PR 2.

Public surface:

>>> from modules.api._provider_kinds import (
...     ProviderKindConfig,
...     AdminPolicy,
...     SensitiveFieldPolicy,
...     ExtraEndpoint,
...     make_provider_router,
... )
"""

from modules.api._provider_kinds.kind_config import (
    AdminPolicy,
    ExtraEndpoint,
    ProviderKindConfig,
    SensitiveFieldPolicy,
)
from modules.api._provider_kinds.policy_helpers import (
    mask_sensitive_config,
    require_admin_or_superuser,
)
from modules.api._provider_kinds.router_factory import make_provider_router

__all__ = [
    "AdminPolicy",
    "ExtraEndpoint",
    "ProviderKindConfig",
    "SensitiveFieldPolicy",
    "make_provider_router",
    "mask_sensitive_config",
    "require_admin_or_superuser",
]
