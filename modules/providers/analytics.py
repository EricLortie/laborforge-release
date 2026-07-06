"""Analytics read-provider factory — the provider / capability / config layer.

Analytics is a provider TYPE (like llm / voice / storage), not a GA/GCP feature.
GA4 is the first adapter. An instance with no analytics provider configured
resolves to None, so the audience surfaces simply don't appear — graceful, not
broken. A future Plausible / Matomo / Umami instance adds an adapter and nothing
downstream changes. See docs/features/GA4_ANALYTICS_READPATH.md.
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from modules.services.ga_analytics_client import AudienceReport, fetch_audience

logger = logging.getLogger(__name__)


class AnalyticsProvider:
    """Read interface for audience/traffic data. Adapters implement fetch_audience."""

    name = "base"

    def fetch_audience(self, window: str = "28d", *, ecosystem_slug: Optional[str] = None) -> AudienceReport:
        raise NotImplementedError


class GoogleAnalyticsProvider(AnalyticsProvider):
    """GA4 adapter — wraps the GA4 Data API client for one configured property."""

    name = "google_analytics"

    def __init__(self, property_id: str, ecosystem_dimension: str = "customEvent:ecosystem") -> None:
        self.property_id = property_id
        self.ecosystem_dimension = ecosystem_dimension

    def fetch_audience(self, window: str = "28d", *, ecosystem_slug: Optional[str] = None) -> AudienceReport:
        # ecosystem_slug filters via the custom dimension (model A); None = platform-wide.
        return fetch_audience(
            self.property_id,
            window,
            ecosystem=ecosystem_slug,
            ecosystem_dimension=self.ecosystem_dimension,
        )


def get_analytics_provider(db: Session, ecosystem_id: Optional[int] = None) -> Optional[AnalyticsProvider]:
    """Resolve the configured analytics read provider for a scope, or None.

    Today GA4 is the only adapter: present iff a GA4 numeric property ID is
    configured (cascading admin → ecosystem, via the api_keys.yaml seed path).
    A non-GA / unconfigured instance gets None, and callers render no audience
    surface — the graceful-absence contract that lets instances without GA/GCP
    lose nothing.
    """
    try:
        from modules.seed_gcp_analytics import get_ga_property_id

        property_id = get_ga_property_id(db, ecosystem_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("analytics provider resolve failed: %s", exc)
        return None

    if property_id:
        return GoogleAnalyticsProvider(property_id)
    return None
