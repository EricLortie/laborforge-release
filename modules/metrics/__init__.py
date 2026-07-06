"""Metric definitions — the single source of truth for what public counts mean.

Public surfaces expose many raw numbers (an ecosystem's ``tool_count``, the
platform's ``agents_total``, …) but nothing previously *defined* them, so an
agent reading ``tool_count: 1015`` had to guess. This package holds the
canonical, human- and machine-readable definitions, co-located by reference with
the code that computes each value. Surfaces (``/concepts/metrics``, llms-full)
project these definitions rather than restating them, so they cannot drift.
"""

from modules.metrics.definitions import (
    METRIC_DEFINITIONS,
    MetricDefinition,
    get_metric_definition,
    metric_definitions_by_scope,
)

__all__ = [
    "METRIC_DEFINITIONS",
    "MetricDefinition",
    "get_metric_definition",
    "metric_definitions_by_scope",
]
