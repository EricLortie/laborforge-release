"""
Campaign/Sprint Provider System

Provides a unified interface for campaign management across internal
PostgreSQL storage and external providers like Linear, Jira, and GitHub.

Usage:
    from modules.campaign_providers import get_campaign_client, get_internal_campaign_client

    # Get internal PostgreSQL-backed provider
    client = get_internal_campaign_client(ecosystem_id=1, db=session)

    # Get provider by name
    client = get_campaign_client("linear", ecosystem_id=1, db=session)
"""

from modules.campaign_providers.base import (
    BaseCampaignProvider,
    CampaignStatus,
    PhaseStatus,
    CampaignType,
    GateType,
    TriggerType,
    CampaignData,
    PhaseData,
    CreateCampaignRequest,
    CreatePhaseRequest,
    AgentAssignmentRole,
    ArtifactType,
    ArtifactStatus,
)
from modules.campaign_providers.factory import (
    get_campaign_client,
    get_internal_campaign_client,
    register_campaign_provider,
    get_available_campaign_providers,
)

__all__ = [
    # Base classes
    "BaseCampaignProvider",
    # Enums
    "CampaignStatus",
    "PhaseStatus",
    "CampaignType",
    "GateType",
    "TriggerType",
    "AgentAssignmentRole",
    "ArtifactType",
    "ArtifactStatus",
    # Data classes
    "CampaignData",
    "PhaseData",
    "CreateCampaignRequest",
    "CreatePhaseRequest",
    # Factory functions
    "get_campaign_client",
    "get_internal_campaign_client",
    "register_campaign_provider",
    "get_available_campaign_providers",
]
