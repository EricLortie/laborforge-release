"""GA4 Data API read client — the audience/traffic read path (Option A).

Wraps the Analytics Data API (``run_report``) behind Application Default
Credentials / a service account that has *Viewer* on the GA4 property. See
docs/features/GA4_ANALYTICS_READPATH.md.

Design notes:
- ``google-analytics-data`` is imported **lazily** (inside the call), so this
  module imports cleanly even when the optional dependency isn't installed yet
  (e.g. before an image rebuild). Callers get ``available=False`` with an error,
  never an ``ImportError``.
- The response-parsing logic is split into **pure** helpers (``_parse_totals`` /
  ``_parse_dimension``) that take plain row objects, so it is unit-testable
  without the library, GCP credentials, or a network.
- Reads are intended to be driven by a periodic snapshot task (Phase 2), never
  on a user request — the Data API is quota-limited.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Core audience metrics we snapshot (GA4 Data API metric names).
DEFAULT_METRICS: tuple[str, ...] = (
    "sessions",
    "activeUsers",
    "newUsers",
    "screenPageViews",
    "engagementRate",
    "averageSessionDuration",
)

# Supported rolling windows -> GA4 relative start date ("today" is the end).
WINDOWS: Dict[str, str] = {
    "7d": "7daysAgo",
    "28d": "28daysAgo",
    "30d": "30daysAgo",
}


@dataclass
class AudienceReport:
    """A normalized, serialization-ready audience report for one property/window."""

    available: bool
    property_id: Optional[str] = None
    window: Optional[str] = None
    metrics: Dict[str, float] = field(default_factory=dict)
    top_pages: List[Dict[str, Any]] = field(default_factory=list)
    top_countries: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    fetch_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "propertyId": self.property_id,
            "window": self.window,
            "metrics": self.metrics,
            "topPages": self.top_pages,
            "topCountries": self.top_countries,
            "error": self.error,
            "fetchMs": self.fetch_ms,
        }


def _normalize_property(property_id: str) -> str:
    pid = str(property_id).strip()
    return pid if pid.startswith("properties/") else f"properties/{pid}"


def _parse_totals(rows: Sequence[Any], metric_names: Sequence[str]) -> Dict[str, float]:
    """Parse the single-row totals report into ``{metric: value}`` (pure)."""
    if not rows:
        return {m: 0.0 for m in metric_names}
    values = getattr(rows[0], "metric_values", None) or []
    out: Dict[str, float] = {}
    for i, name in enumerate(metric_names):
        try:
            out[name] = float(values[i].value)
        except (IndexError, ValueError, AttributeError, TypeError):
            out[name] = 0.0
    return out


def _parse_dimension(rows: Sequence[Any]) -> List[Dict[str, Any]]:
    """Parse a ``(dimension, metric)`` report into ``[{key, value}]`` (pure)."""
    out: List[Dict[str, Any]] = []
    for r in rows or []:
        try:
            key = r.dimension_values[0].value
            value = float(r.metric_values[0].value)
        except (IndexError, ValueError, AttributeError, TypeError):
            continue
        out.append({"key": key, "value": value})
    return out


def _build_client():
    """Construct a BetaAnalyticsDataClient via ADC (lazy import)."""
    from google.analytics.data_v1beta import BetaAnalyticsDataClient

    return BetaAnalyticsDataClient()


def fetch_audience(
    property_id: str,
    window: str = "28d",
    *,
    metrics: Sequence[str] = DEFAULT_METRICS,
    top_n: int = 10,
    ecosystem: Optional[str] = None,
    ecosystem_dimension: str = "customEvent:ecosystem",
) -> AudienceReport:
    """Read core audience metrics + top pages/countries for one GA4 property.

    When ``ecosystem`` is given, every report is filtered to that tenant via the
    ``ecosystem_dimension`` custom dimension (multi-tenant "model A" — one
    property sliced per tenant); ``None`` means platform-wide.

    Fail-soft: returns ``available=False`` (with an ``error``) on missing config,
    missing dependency, missing credentials, or any API error — never raises.
    """
    if not property_id:
        return AudienceReport(available=False, error="no property_id configured")
    start = WINDOWS.get(window)
    if not start:
        return AudienceReport(available=False, property_id=str(property_id), window=window,
                              error=f"unsupported window: {window}")

    t0 = time.time()
    try:
        from google.analytics.data_v1beta.types import (
            DateRange,
            Dimension,
            Filter,
            FilterExpression,
            Metric,
            OrderBy,
            RunReportRequest,
        )

        client = _build_client()
        prop = _normalize_property(property_id)
        date_range = DateRange(start_date=start, end_date="today")

        # Per-tenant slice (model A): filter on the ecosystem custom dimension.
        dimension_filter = None
        if ecosystem:
            dimension_filter = FilterExpression(
                filter=Filter(
                    field_name=ecosystem_dimension,
                    string_filter=Filter.StringFilter(value=ecosystem),
                )
            )

        totals = client.run_report(
            RunReportRequest(
                property=prop,
                date_ranges=[date_range],
                metrics=[Metric(name=m) for m in metrics],
                dimension_filter=dimension_filter,
            )
        )
        metric_values = _parse_totals(getattr(totals, "rows", None) or [], metrics)

        def _dim_report(dimension: str, metric: str, limit: int) -> List[Dict[str, Any]]:
            resp = client.run_report(
                RunReportRequest(
                    property=prop,
                    date_ranges=[date_range],
                    dimensions=[Dimension(name=dimension)],
                    metrics=[Metric(name=metric)],
                    order_bys=[OrderBy(metric=OrderBy.MetricOrderBy(metric_name=metric), desc=True)],
                    limit=limit,
                    dimension_filter=dimension_filter,
                )
            )
            return _parse_dimension(getattr(resp, "rows", None) or [])

        top_pages = _dim_report("pagePath", "screenPageViews", top_n)
        top_countries = _dim_report("country", "activeUsers", min(top_n, 8))

        return AudienceReport(
            available=True,
            property_id=prop,
            window=window,
            metrics=metric_values,
            top_pages=top_pages,
            top_countries=top_countries,
            fetch_ms=int((time.time() - t0) * 1000),
        )
    except Exception as exc:  # pragma: no cover - exercised via the unavailable-path test
        logger.warning("GA Data API read failed for property %s: %s", property_id, exc)
        return AudienceReport(
            available=False,
            property_id=_normalize_property(property_id),
            window=window,
            error=str(exc),
            fetch_ms=int((time.time() - t0) * 1000),
        )
