"""
Pydantic schemas for the email provider router.

Extracted from ``modules/api/email_providers.py`` as part of the
integration-providers initiative (PR 5 — email migration, the hardest
of the four hand-rolled kinds). Field definitions are byte-equal to
the originals so the generated OpenAPI spec and frontend client
codegen stay stable.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ──────────────────────────────────────────────────────────────────────
# Provider CRUD schemas (consumed by the router factory)
# ──────────────────────────────────────────────────────────────────────


class EmailProviderBase(BaseModel):
    """Base email provider schema."""

    provider_name: str = Field(
        ...,
        description="Provider type (smtp, sendgrid, aws_ses, mailgun, etc.)",
    )
    provider_config: Dict[str, Any] = Field(
        ..., description="Provider-specific configuration"
    )
    is_default: bool = Field(
        default=False, description="Whether this is the default provider"
    )
    is_active: bool = Field(
        default=True, description="Whether this provider is active"
    )
    daily_limit: Optional[int] = Field(
        default=None,
        description="Daily sending limit (null = unlimited)",
    )
    supports_inbound: bool = Field(
        default=False,
        description="Whether provider supports inbound email",
    )
    inbound_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Inbound email configuration",
    )


class EmailProviderCreate(EmailProviderBase):
    """Schema for creating an email provider."""

    # Override to make inbound fields optional for creation
    supports_inbound: bool = Field(
        default=False,
        description="Whether provider supports inbound email",
    )
    inbound_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Inbound email configuration",
    )


class EmailProviderUpdate(BaseModel):
    """Schema for updating an email provider (all fields optional)."""

    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None
    daily_limit: Optional[int] = None
    supports_inbound: Optional[bool] = None
    inbound_config: Optional[Dict[str, Any]] = None


class EmailProviderRead(EmailProviderBase):
    """Schema for reading an email provider."""

    id: int
    ecosystem_id: int
    display_name: Optional[str] = None
    connected_account_id: Optional[int] = None
    daily_sent_count: int
    last_reset_date: Optional[date]
    oauth_status: str = "needs_auth"
    oauth_user_id: Optional[int] = None
    oauth_connected_at: Optional[str] = None
    oauth_expires_at: Optional[str] = None
    oauth_scopes: List[str] = Field(default_factory=list)
    capabilities: Dict[str, Any] = Field(default_factory=dict)
    watch_id: Optional[int] = None
    watch_status: str = "unconfigured"
    watch_mode: Optional[str] = None
    watch_last_event_at: Optional[str] = None
    watch_last_polled_at: Optional[str] = None
    watch_next_sync_at: Optional[str] = None
    watch_lease_expires_at: Optional[str] = None
    watch_last_error: Optional[str] = None
    watch_delivery_count: int = 0
    watch_event_count: int = 0
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


# ──────────────────────────────────────────────────────────────────────
# Stats + test-email request schemas (used by extras handlers)
# ──────────────────────────────────────────────────────────────────────


class EmailProviderStats(BaseModel):
    """Email provider statistics."""

    provider_name: str
    is_active: bool
    is_default: bool
    daily_limit: Optional[int]
    daily_sent: int
    daily_remaining: Optional[int]


class TestEmailRequest(BaseModel):
    """Request schema for sending test email."""

    to_email: str = Field(..., description="Recipient email address")
    subject: str = Field(
        default="LaborForge Test Email", description="Email subject"
    )
    message: str = Field(
        default="This is a test email from LaborForge.",
        description="Email body",
    )
