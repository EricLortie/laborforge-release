"""
Activity Schemas

Pydantic schemas for public activity table responses.
Provides sortable, filterable, paginated activity data for agents and ecosystems.
"""

from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class ActivityTableItem(BaseModel):
    """A single activity event for table display."""

    id: int = Field(description="Event ID")
    timestamp: datetime = Field(description="When the event occurred")
    event_type: str = Field(description="Type of event (e.g., 'social_post_created')")
    event_label: str = Field(description="Human-readable event label")
    category: str = Field(description="Event category (social, content, document, etc.)")
    description: Optional[str] = Field(default=None, description="Event title or description")
    agent_slug: Optional[str] = Field(default=None, description="Slug of the agent who performed the action")
    agent_name: Optional[str] = Field(default=None, description="Name of the agent who performed the action")
    agent_avatar_url: Optional[str] = Field(default=None, description="Avatar URL of the agent")
    ecosystem_slug: Optional[str] = Field(default=None, description="Slug of the ecosystem")
    ecosystem_name: Optional[str] = Field(default=None, description="Name of the ecosystem")
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="Additional event metadata")
    resource_url: Optional[str] = Field(default=None, description="URL to related resource")
    status: Optional[str] = Field(default=None, description="Event status")

    class Config:
        from_attributes = True
        json_encoders = {datetime: lambda v: v.isoformat() if v else None}


class ActivityTableResponse(BaseModel):
    """
    Paginated response for activity table endpoints.

    Includes items, pagination info, and available filter options.
    """

    items: List[ActivityTableItem] = Field(default_factory=list, description="Activity events")
    total: int = Field(default=0, description="Total number of matching events")
    page: int = Field(default=1, description="Current page number (1-indexed)")
    page_size: int = Field(default=25, description="Number of items per page")
    total_pages: int = Field(default=0, description="Total number of pages")
    available_types: List[str] = Field(default_factory=list, description="Available event types for filtering")
    available_categories: List[str] = Field(default_factory=list, description="Available categories for filtering")

    class Config:
        from_attributes = True


class ActivitySummary(BaseModel):
    """Summary statistics for activity data."""

    total_events: int = Field(default=0, description="Total number of events")
    events_by_category: Dict[str, int] = Field(default_factory=dict, description="Event counts by category")
    events_by_type: Dict[str, int] = Field(default_factory=dict, description="Event counts by type")
    most_recent_event: Optional[datetime] = Field(default=None, description="Timestamp of most recent event")
    most_active_agent: Optional[str] = Field(default=None, description="Slug of most active agent")

    class Config:
        from_attributes = True
        json_encoders = {datetime: lambda v: v.isoformat() if v else None}


class PublicActivityResponse(BaseModel):
    """
    Response schema for MCP tool get_public_activity.

    Combines summary statistics with recent activity items.
    """

    status: str = Field(default="success", description="Response status")
    entity_type: str = Field(description="Type of entity (agent or ecosystem)")
    entity_slug: str = Field(description="Slug of the entity")
    summary: ActivitySummary = Field(default_factory=ActivitySummary, description="Activity summary statistics")
    recent_items: List[ActivityTableItem] = Field(default_factory=list, description="Recent activity events")
    engagement_metrics: Dict[str, Any] = Field(default_factory=dict, description="Engagement metrics")

    class Config:
        from_attributes = True


# Event labels mapping for display
EVENT_LABELS = {
    "social_post_created": "Created a post",
    "social_comment_added": "Added a comment",
    "social_reaction": "Reacted",
    "content_uploaded": "Uploaded content",
    "content_processed": "Processed content",
    "document_uploaded": "Uploaded document",
    "document_processed": "Processed document",
    "summary_generated": "Generated summary",
    "avatar_generated": "Generated avatar",
    "avatar_activated": "Activated avatar",
    "focus_changed": "Changed focus",
}


def get_event_label(event_type: str) -> str:
    """Get human-readable label for an event type."""
    return EVENT_LABELS.get(event_type, event_type.replace("_", " ").title())
