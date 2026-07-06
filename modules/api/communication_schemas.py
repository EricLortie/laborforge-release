"""
Pydantic schemas for the communication provider router.

Extracted from ``modules/api/communication_providers.py`` as part of
the integration-providers initiative (PR 3 — communication migration).
Field definitions are byte-equal to the originals so the generated
OpenAPI spec and frontend client codegen stay stable.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CommunicationProviderBase(BaseModel):
    provider_name: str = Field(
        ..., description="Provider type (slack, node, etc.)"
    )
    provider_config: Dict[str, Any] = Field(default_factory=dict)
    is_default: bool = Field(default=False)
    is_active: bool = Field(default=True)
    agent_id: Optional[int] = Field(
        default=None, description="Optional agent-specific provider"
    )
    oauth_status: Optional[str] = Field(default="needs_auth")
    oauth_scopes: Optional[List[str]] = Field(default_factory=list)
    capabilities: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CommunicationProviderCreate(CommunicationProviderBase):
    pass


class CommunicationProviderUpdate(BaseModel):
    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None
    agent_id: Optional[int] = None
    oauth_status: Optional[str] = None
    oauth_scopes: Optional[List[str]] = None
    capabilities: Optional[Dict[str, Any]] = None


class CommunicationProviderRead(CommunicationProviderBase):
    id: int
    ecosystem_id: int
    binding_count: int = 0
    dependent_agent_count: int = 0
    blocked_agent_count: int = 0
    watch_strategy: str = "deferred"
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


class TestCommunicationRequest(BaseModel):
    channel_id: str = Field(..., description="Channel ID or DM ID")
    message: str = Field(
        default="LaborForge communication provider test.",
        description="Message to send",
    )
