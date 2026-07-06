"""
Extended Metrics Collectors

This package provides modular metric collectors that aggregate data from
database models into pre-computed metrics for dashboard snapshots.

Usage:
    from modules.services.metrics import (
        VoiceMetricsCollector,
        FederationMetricsCollector,
        CostMetricsCollector,
        HealthMetricsCollector,
        ComputerControlMetricsCollector,
        VMMetricsCollector,
    )

    db = SessionLocal()
    voice_metrics = VoiceMetricsCollector(db).collect()
    public_voice = VoiceMetricsCollector(db).get_public_metrics(voice_metrics)
"""

from modules.services.metrics.base import BaseMetricsCollector
from modules.services.metrics.voice import VoiceMetricsCollector
from modules.services.metrics.federation import FederationMetricsCollector
from modules.services.metrics.costs import CostMetricsCollector
from modules.services.metrics.health import HealthMetricsCollector
from modules.services.metrics.computer_control import ComputerControlMetricsCollector
from modules.services.metrics.vm_provisioning import VMMetricsCollector, VMHealthChecker
from modules.services.metrics.conversations import ConversationMetricsCollector

__all__ = [
    "BaseMetricsCollector",
    "VoiceMetricsCollector",
    "FederationMetricsCollector",
    "CostMetricsCollector",
    "HealthMetricsCollector",
    "ComputerControlMetricsCollector",
    "VMMetricsCollector",
    "VMHealthChecker",
    "ConversationMetricsCollector",
]
