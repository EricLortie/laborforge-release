"""Multi-provider routing for outbound comms.

Three patterns, each a subclass of :class:`BaseProviderRouter`:

    PrimaryFallbackRouter   — primary; on failure, fallback.
    PurposeRoutedRouter     — purpose key (transactional/bulk/marketing) → provider.
    FanOutRouter            — send to all configured providers.

Tenant routing config lives at ``ecosystem.settings.comms_preferences`` —
parsed by :class:`TenantCommsPreferences` into typed dataclasses so the
router doesn't ferry raw dicts around.
"""

from modules.comms.routing.base import (
    BaseProviderRouter,
    NoProviderAvailable,
    ResolvedProvider,
)
from modules.comms.routing.config import (
    ChannelRouteSpec,
    RoutePattern,
    TenantCommsPreferences,
)
from modules.comms.routing.patterns import (
    FanOutRouter,
    PrimaryFallbackRouter,
    PurposeRoutedRouter,
    build_router,
)

__all__ = [
    "BaseProviderRouter",
    "ChannelRouteSpec",
    "FanOutRouter",
    "NoProviderAvailable",
    "PrimaryFallbackRouter",
    "PurposeRoutedRouter",
    "ResolvedProvider",
    "RoutePattern",
    "TenantCommsPreferences",
    "build_router",
]
