"""
Agent Resource Management Module

Implements honor system-based resource tracking and quota management.
"""

from modules.resource_management.quota_manager import QuotaManager, ActionResult
from modules.resource_management.cost_estimator import CostEstimator
from modules.resource_management.action_costs import (
    ActionCostService,
    ActionCostResult,
    ActionType,
    get_action_cost_service,
    get_action_cost,
    is_action_exempt,
)

__all__ = [
    "QuotaManager",
    "ActionResult",
    "CostEstimator",
    "ActionCostService",
    "ActionCostResult",
    "ActionType",
    "get_action_cost_service",
    "get_action_cost",
    "is_action_exempt",
]
