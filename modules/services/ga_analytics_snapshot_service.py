"""Snapshot service for the analytics read path.

Precomputes audience/traffic snapshots from the configured analytics provider
(GA4 today) into ``ga_analytics_snapshots``, so the /stats Audience surface +
endpoints read from the DB instead of calling the Data API per request. Mirrors
``DashboardSnapshotService``. Fail-soft: only successful fetches are persisted,
so ``get_latest`` always returns the last GOOD data.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import GaAnalyticsSnapshot
from modules.providers.analytics import AnalyticsProvider

logger = logging.getLogger(__name__)


class GaAnalyticsSnapshotService:
    def __init__(self, db: Session):
        self.db = db

    def generate_and_save(
        self,
        provider: AnalyticsProvider,
        *,
        scope: str,
        window: str = "28d",
        ecosystem_id: Optional[int] = None,
        ecosystem_slug: Optional[str] = None,
    ) -> Optional[GaAnalyticsSnapshot]:
        """Fetch one audience report + persist it.

        Returns None (no write) on a failed/unavailable fetch — that keeps the
        last good snapshot as the latest, instead of clobbering it with an error.
        """
        report = provider.fetch_audience(window, ecosystem_slug=ecosystem_slug)
        if not report.available:
            logger.warning(
                "[GA_SNAPSHOT] fetch unavailable scope=%s eco=%s window=%s: %s",
                scope, ecosystem_id, window, report.error,
            )
            return None

        snapshot = GaAnalyticsSnapshot(
            scope=scope,
            ecosystem_id=ecosystem_id,
            property_id=report.property_id or getattr(provider, "property_id", None),
            window=window,
            metrics=report.metrics or {},
            breakdowns={
                "topPages": report.top_pages or [],
                "topCountries": report.top_countries or [],
            },
            captured_at=datetime.now(timezone.utc),
            generation_ms=report.fetch_ms,
        )
        self.db.add(snapshot)
        self.db.commit()
        logger.info(
            "[GA_SNAPSHOT] saved scope=%s eco=%s window=%s id=%s",
            scope, ecosystem_id, window, snapshot.id,
        )
        return snapshot

    def get_latest(
        self,
        *,
        scope: str,
        window: str = "28d",
        ecosystem_id: Optional[int] = None,
    ) -> Optional[GaAnalyticsSnapshot]:
        """Most recent snapshot for a scope/window (the read-path lookup)."""
        q = self.db.query(GaAnalyticsSnapshot).filter(
            GaAnalyticsSnapshot.scope == scope,
            GaAnalyticsSnapshot.window == window,
        )
        if ecosystem_id is not None:
            q = q.filter(GaAnalyticsSnapshot.ecosystem_id == ecosystem_id)
        else:
            q = q.filter(GaAnalyticsSnapshot.ecosystem_id.is_(None))
        return q.order_by(GaAnalyticsSnapshot.captured_at.desc()).first()

    def cleanup_old_snapshots(self, keep_last_n: int = 30) -> int:
        """Keep the most recent N per (scope, ecosystem_id, window)."""
        deleted = 0
        combos = (
            self.db.query(
                GaAnalyticsSnapshot.scope,
                GaAnalyticsSnapshot.ecosystem_id,
                GaAnalyticsSnapshot.window,
            )
            .distinct()
            .all()
        )
        for scope, ecosystem_id, window in combos:
            keep_q = self.db.query(GaAnalyticsSnapshot.id).filter(
                GaAnalyticsSnapshot.scope == scope,
                GaAnalyticsSnapshot.window == window,
            )
            keep_q = (
                keep_q.filter(GaAnalyticsSnapshot.ecosystem_id == ecosystem_id)
                if ecosystem_id is not None
                else keep_q.filter(GaAnalyticsSnapshot.ecosystem_id.is_(None))
            )
            keep_ids = [
                r.id
                for r in keep_q.order_by(GaAnalyticsSnapshot.captured_at.desc())
                .limit(keep_last_n)
                .all()
            ]
            if not keep_ids:
                continue
            del_q = self.db.query(GaAnalyticsSnapshot).filter(
                GaAnalyticsSnapshot.scope == scope,
                GaAnalyticsSnapshot.window == window,
                GaAnalyticsSnapshot.id.notin_(keep_ids),
            )
            del_q = (
                del_q.filter(GaAnalyticsSnapshot.ecosystem_id == ecosystem_id)
                if ecosystem_id is not None
                else del_q.filter(GaAnalyticsSnapshot.ecosystem_id.is_(None))
            )
            deleted += del_q.delete(synchronize_session=False)
        self.db.commit()
        return deleted
