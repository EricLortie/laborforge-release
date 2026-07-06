"""
Base Metrics Collector

Provides the interface and common utilities for all metric collectors.
Collectors aggregate data from database models into pre-computed metrics
for dashboard snapshots.
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class BaseMetricsCollector(ABC):
    """
    Base class for all metrics collectors.

    Collectors are responsible for:
    1. Querying database models for metrics
    2. Computing aggregations (counts, rates, averages)
    3. Filtering data for public-safe consumption

    Usage:
        collector = MyMetricsCollector(db)
        full_metrics = collector.collect()
        public_metrics = collector.get_public_metrics(full_metrics)
    """

    def __init__(self, db: Session):
        self.db = db

    @abstractmethod
    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect and compute metrics.

        Args:
            time_range: Time window for temporal metrics (1d, 7d, 30d, 90d)

        Returns:
            Dictionary of computed metrics
        """
        raise NotImplementedError

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter metrics to public-safe subset.

        Override in subclasses to redact sensitive data (costs, PII, etc.)

        Args:
            full_metrics: Full metrics from collect()

        Returns:
            Public-safe subset of metrics
        """
        return full_metrics

    def _cutoff_for_window(self, time_range: str) -> datetime:
        """
        Calculate cutoff datetime for a time window.

        Args:
            time_range: Time window string (1d, 7d, 30d, 90d)

        Returns:
            datetime representing the start of the window
        """
        mapping = {
            "1d": timedelta(days=1),
            "24h": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90),
        }
        delta = mapping.get(time_range, timedelta(days=1))
        return datetime.now(timezone.utc) - delta

    def _safe_count(self, label: str, fn) -> int:
        """
        Execute a count query with error handling and rollback.

        Args:
            label: Description for logging
            fn: Callable that returns a count

        Returns:
            Count result, or 0 on error
        """
        try:
            return int(fn() or 0)
        except Exception as e:
            logger.warning("Metrics collector: %s unavailable (%s)", label, str(e)[:100])
            try:
                self.db.rollback()
            except Exception:
                pass
            return 0

    def _safe_float(self, label: str, fn, default: float = 0.0) -> float:
        """
        Execute a float aggregation query with error handling.

        Args:
            label: Description for logging
            fn: Callable that returns a float
            default: Default value on error

        Returns:
            Float result, or default on error
        """
        try:
            result = fn()
            return float(result) if result is not None else default
        except Exception as e:
            logger.warning("Metrics collector: %s unavailable (%s)", label, str(e)[:100])
            try:
                self.db.rollback()
            except Exception:
                pass
            return default

    def _calculate_rate(self, numerator: int, denominator: int) -> float:
        """
        Calculate a rate/percentage safely.

        Args:
            numerator: Top of the fraction
            denominator: Bottom of the fraction

        Returns:
            Rate as decimal (0.0 to 1.0), or 0.0 if denominator is 0
        """
        if denominator == 0:
            return 0.0
        return round(numerator / denominator, 4)
