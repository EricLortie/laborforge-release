"""Pydantic schemas for the Social Publishing Providers API.

Social-publishing accounts (Mastodon, later X/LinkedIn/...) are the outbound
syndication channels backed by ``modules/social_publishing`` — they live in the
``social_publishing_accounts`` table and are consumed by the ``syndicate_post``
task. This module gives that table a config surface mirroring the established
provider-settings paradigm (email / messaging / communication).

See ``modules/api/social_providers.py`` for the router.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SocialProviderCreate(BaseModel):
    """Connect payload — the admin picks a network and supplies its token."""

    provider: str = Field(..., description="Network, e.g. 'mastodon'.")
    config: Dict[str, Any] = Field(
        ...,
        description="Account config incl. the access token (instance_url, access_token, handle).",
    )
    enabled: bool = Field(True, description="Activate the account immediately.")
    is_default: bool = Field(True, description="Use as the default account for its network.")
    agent_id: Optional[int] = Field(
        None,
        description="Bind the account to a specific agent; omit for an ecosystem-level (shared) account.",
    )


class SocialProviderUpdate(BaseModel):
    """Patch payload — rotate the token, toggle enabled/default."""

    config: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None
    is_default: Optional[bool] = None


class SocialProviderRead(BaseModel):
    """Account row as returned to the settings UI — the token is never included."""

    id: int
    ecosystem_id: int
    provider: str
    display_name: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)  # non-secret only
    enabled: bool
    is_default: bool
    verification_status: str
    has_credentials: bool = False
    agent_id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TestSocialRequest(BaseModel):
    """Verify-or-post payload. ``dry_run`` only checks credentials; otherwise it
    publishes a real post."""

    text: str = Field(
        "✅ Test post from LaborForge.",
        description="Post body (only used when dry_run is false).",
    )
    dry_run: bool = Field(
        True,
        description="True = verify credentials only; False = publish a real post.",
    )


class TestSocialResponse(BaseModel):
    success: bool
    external_url: Optional[str] = None
    error: Optional[str] = None


class SocialProviderType(BaseModel):
    """Static catalog entry describing a connectable network for the UI form."""

    provider: str
    display_name: str
    description: str
    config_fields: List[Dict[str, Any]]
    available: bool = True


class SocialProviderTypesResponse(BaseModel):
    providers: List[SocialProviderType]
