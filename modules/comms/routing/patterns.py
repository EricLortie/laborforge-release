"""Concrete routing patterns + factory.

The factory keeps the channel-specific call site one line:

    router = build_router(
        channel="email",
        ecosystem_id=eco.id,
        prefs=tenant_prefs,
        breaker=shared_breaker,
    )
    candidates = router.resolve(purpose="transactional")
"""

from __future__ import annotations

from typing import List, Optional

from modules.comms.reliability.circuit_breaker import ProviderCircuitBreaker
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


class PrimaryFallbackRouter(BaseProviderRouter):
    """Send via primary; on hard failure caller may try fallback.

    The router doesn't perform the failover itself — it returns
    ``[primary, fallback]`` and the call site walks the list. This keeps
    the per-attempt error handling (retry counter, DLQ enqueue) co-located
    with the provider-call code.
    """

    def _resolve_candidates(
        self, *, purpose: Optional[str]
    ) -> List[ResolvedProvider]:
        out: List[ResolvedProvider] = []
        if self.spec.primary:
            out.append(ResolvedProvider(name=self.spec.primary, rank=0))
        if self.spec.fallback:
            out.append(ResolvedProvider(name=self.spec.fallback, rank=1))
        return out


class PurposeRoutedRouter(BaseProviderRouter):
    """Pick one provider for the requested purpose; no implicit fallback.

    If the purpose is missing from the map, falls back to ``default`` if
    set; otherwise raises NoProviderAvailable.
    """

    def _resolve_candidates(
        self, *, purpose: Optional[str]
    ) -> List[ResolvedProvider]:
        if purpose and purpose in self.spec.by_purpose:
            return [ResolvedProvider(name=self.spec.by_purpose[purpose], rank=0)]
        if self.spec.default:
            return [ResolvedProvider(name=self.spec.default, rank=0)]
        return []


class FanOutRouter(BaseProviderRouter):
    """Send to every configured provider.

    The breaker filter still applies — a circuit-broken provider is silently
    excluded and the others continue. Call sites should treat the returned
    list as "best effort across all of these".
    """

    def _resolve_candidates(
        self, *, purpose: Optional[str]
    ) -> List[ResolvedProvider]:
        return [
            ResolvedProvider(name=name, rank=idx)
            for idx, name in enumerate(self.spec.providers)
        ]


_PATTERN_TO_ROUTER: dict = {
    RoutePattern.PRIMARY_FALLBACK: PrimaryFallbackRouter,
    RoutePattern.PURPOSE_ROUTED: PurposeRoutedRouter,
    RoutePattern.FANOUT: FanOutRouter,
}


def build_router(
    *,
    channel: str,
    ecosystem_id: int,
    prefs: TenantCommsPreferences,
    breaker: Optional[ProviderCircuitBreaker] = None,
) -> BaseProviderRouter:
    """Construct the right router subclass for the tenant's preferences.

    Raises NoProviderAvailable (with reason='channel_unconfigured') if the
    tenant has no preferences for this channel — the caller is expected to
    surface this as a 4xx-shaped error to the agent rather than silently
    no-op.
    """
    spec = prefs.by_channel.get(channel)
    if spec is None:
        raise NoProviderAvailable(
            f"ecosystem has no comms_preferences entry for channel {channel!r}",
            reason="channel_unconfigured",
        )
    router_cls = _PATTERN_TO_ROUTER[spec.pattern]
    return router_cls(
        channel=channel,
        ecosystem_id=ecosystem_id,
        spec=spec,
        breaker=breaker,
    )
