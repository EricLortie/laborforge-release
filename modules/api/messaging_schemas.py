"""
Pydantic schemas for the Messaging Providers API.

Messaging providers (Telegram, and later Twilio SMS / WhatsApp / RCS) are
the agent-facing *outbound* channels backed by the Phase 0/1 comms layer:
they live in the ``comms_provider_instances`` table and are consumed by the
``send_message`` MCP tool. This module gives that table a config surface
that mirrors the established provider-settings paradigm (email / phone /
communication) without forcing ``CommsProviderInstance`` into the
``_provider_kinds`` factory (whose model contract — ``provider_config`` /
``is_default`` — does not match this table's ``config`` / ``enabled`` shape).

See ``modules/api/messaging_providers.py`` for the router.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class MessagingProviderCreate(BaseModel):
    """Create payload — the admin picks a channel and supplies its secrets."""

    channel: str = Field(..., description="Messaging channel, e.g. 'telegram'.")
    provider_name: Optional[str] = Field(
        None,
        description="Provider implementation name; defaults to the channel.",
    )
    config: Dict[str, Any] = Field(
        ...,
        description="Provider config including the bot token / API credentials.",
    )
    enabled: bool = Field(
        True,
        description="Activate immediately if validation succeeds.",
    )
    responder_agent_id: Optional[int] = Field(
        None,
        description="Agent that answers inbound messages on this channel. "
        "Defaults to the ecosystem's first agent if omitted.",
    )


class MessagingProviderUpdate(BaseModel):
    """Patch payload — rotate credentials, toggle enabled, change responder."""

    config: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None
    responder_agent_id: Optional[int] = None


class MessagingProviderRead(BaseModel):
    """Provider row as returned to the settings UI — secrets are masked."""

    id: int
    ecosystem_id: int
    channel: str
    provider_name: str
    display_name: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    state: str
    enabled: bool
    responder_agent_id: Optional[int] = None
    responder_agent_name: Optional[str] = None
    available_capabilities: List[str] = Field(default_factory=list)
    declared_capabilities: List[str] = Field(default_factory=list)
    last_error: Optional[str] = None
    last_health_check: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TestMessagingRequest(BaseModel):
    """Send-a-test payload."""

    to: str = Field(
        ...,
        description="Recipient address (Telegram chat ID, phone number, etc.).",
    )
    body: str = Field(
        "✅ Test message from LaborForge.",
        description="Message text.",
    )


class TestMessagingResponse(BaseModel):
    success: bool
    provider_message_id: Optional[str] = None
    error: Optional[str] = None


class DetectRecipientResponse(BaseModel):
    """Candidate recipients detected from inbound activity (Telegram getUpdates)."""

    candidates: List[Dict[str, Any]] = Field(default_factory=list)
    hint: Optional[str] = None


class MessagingChannelType(BaseModel):
    """Static catalog entry describing a configurable channel for the UI form."""

    channel: str
    provider_name: str
    display_name: str
    description: str
    config_fields: List[Dict[str, Any]]
    recipient_label: str
    supports_detect_recipient: bool = False
    available: bool = True


class MessagingChannelTypesResponse(BaseModel):
    channels: List[MessagingChannelType]
