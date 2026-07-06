"""
Media Discovery Schemas

Pydantic models for the media discovery API endpoints.
"""

from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict, Any
from datetime import datetime


class MediaSummarySchema(BaseModel):
    """Summary information for a media item."""
    title: str
    description: Optional[str] = None
    tags: List[str] = []
    key_points: Optional[List[str]] = None

    model_config = ConfigDict(from_attributes=True)


class MediaItemSchema(BaseModel):
    """A single media item in the discovery response."""
    id: int
    filename: str
    canonical_key: str
    content_type: str
    size_bytes: int
    created_at: datetime

    # Ecosystem context
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Agent context (if applicable)
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None
    agent_name: Optional[str] = None

    # Media metadata
    lf_kind: str
    dimensions: Optional[Dict[str, int]] = None  # {"width": 1920, "height": 1080}
    duration_seconds: Optional[float] = None  # For audio/video

    # Summary (if available)
    summary: Optional[MediaSummarySchema] = None

    # Thumbnail URL for display
    thumbnail_url: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class MediaDiscoveryResponse(BaseModel):
    """Response from the media discovery endpoint."""
    total: int
    skip: int
    limit: int
    results: List[MediaItemSchema]


class MediaFilters(BaseModel):
    """Available filter options for media discovery."""
    kinds: List[str] = []  # Available lf_kind values
    ecosystems: List[Dict[str, Any]] = []  # Available ecosystems with counts
