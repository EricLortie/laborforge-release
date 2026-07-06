"""Router base class — channel-agnostic resolution of provider candidates.

The router does NOT call providers itself. It returns a list of resolved
provider names that the channel-specific call site should iterate. Keeping
the router independent of provider classes lets the same router be used
across email/sms/whatsapp/etc. without dragging in their dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from modules.comms.reliability.circuit_breaker import ProviderCircuitBreaker
from modules.comms.routing.config import ChannelRouteSpec


class NoProviderAvailable(RuntimeError):
    """Raised when the router can't resolve any usable provider.

    Reasons (carried in ``reason``):
        - tenant has no preferences for this channel
        - all candidate providers are circuit-broken
        - explicit override targets a provider not in this channel
    """

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class ResolvedProvider:
    """One provider the caller should attempt.

    ``rank`` indicates order — for primary_fallback the primary is rank=0,
    fallback rank=1; for fanout each provider has its position; for
    purpose_routed the resolved provider is rank=0 and is alone in the list.
    """
    name: str
    rank: int


class BaseProviderRouter:
    """Shared logic for resolving provider candidates.

    Subclasses implement :meth:`resolve` per pattern. The base class owns
    the override-and-breaker filtering so every pattern behaves the same
    way wrt the circuit breaker.
    """

    channel: str = ""  # set by caller via __init__

    def __init__(
        self,
        *,
        channel: str,
        ecosystem_id: int,
        spec: ChannelRouteSpec,
        breaker: Optional[ProviderCircuitBreaker] = None,
    ) -> None:
        self.channel = channel
        self.ecosystem_id = int(ecosystem_id)
        self.spec = spec
        self.breaker = breaker

    # ----- subclass contract -----------------------------------------------

    def resolve(
        self,
        *,
        purpose: Optional[str] = None,
        provider_override: Optional[str] = None,
    ) -> List[ResolvedProvider]:
        """Return ordered provider candidates to attempt.

        Subclasses implement :meth:`_resolve_candidates` and the base class
        applies override + breaker filtering uniformly.
        """
        if provider_override:
            override_filtered = self._filter_breaker(
                [ResolvedProvider(name=provider_override, rank=0)]
            )
            if not override_filtered:
                raise NoProviderAvailable(
                    f"explicit override {provider_override!r} for {self.channel!r} "
                    f"is currently circuit-broken",
                    reason="override_breaker_open",
                )
            return override_filtered

        candidates = self._resolve_candidates(purpose=purpose)
        if not candidates:
            raise NoProviderAvailable(
                f"no providers configured for {self.channel!r} "
                f"(purpose={purpose!r}) in this ecosystem",
                reason="no_candidates",
            )
        filtered = self._filter_breaker(candidates)
        if not filtered:
            raise NoProviderAvailable(
                f"all configured providers for {self.channel!r} "
                f"(purpose={purpose!r}) are circuit-broken",
                reason="all_breakers_open",
            )
        return filtered

    def _resolve_candidates(
        self, *, purpose: Optional[str]
    ) -> List[ResolvedProvider]:
        raise NotImplementedError

    # ----- helpers ---------------------------------------------------------

    def _filter_breaker(
        self, candidates: Sequence[ResolvedProvider]
    ) -> List[ResolvedProvider]:
        if self.breaker is None:
            return list(candidates)
        kept: List[ResolvedProvider] = []
        for c in candidates:
            if not self.breaker.is_open(
                ecosystem_id=self.ecosystem_id,
                channel=self.channel,
                provider_name=c.name,
            ):
                kept.append(c)
        return kept
