"""
MCP Tool Annotations

Provides the ToolAnnotations dataclass for MCP 2025-11-25 tool behavior hints.
Annotations help clients understand tool characteristics and display appropriate UI.

Features:
- Progress tracking hints
- Confirmation requirements
- Duration estimates
- Read-only vs destructive hints
- Idempotency indicators

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools
"""

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional, Dict, Any, List


class DurationEstimate(str, Enum):
    """
    Estimated duration for tool execution.

    Used by clients to set appropriate timeouts and display progress indicators.
    """

    INSTANT = "instant"  # < 1 second
    FAST = "fast"  # 1-5 seconds
    MODERATE = "moderate"  # 5-30 seconds
    SLOW = "slow"  # 30 seconds - 5 minutes
    LONG = "long"  # > 5 minutes (should use Tasks primitive)


class AudienceType(str, Enum):
    """
    Target audience for content.

    Helps clients filter content based on user role.
    """

    USER = "user"  # End users
    ASSISTANT = "assistant"  # AI assistants
    DEVELOPER = "developer"  # Developers/technical users


class PriorityLevel(str, Enum):
    """
    Priority level for resources and notifications.
    """

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


@dataclass
class ToolAnnotations:
    """
    Annotations for MCP tool behavior hints.

    These help clients:
    - Show progress indicators for long-running tools
    - Display confirmation dialogs for destructive operations
    - Set appropriate timeouts based on expected duration
    - Optimize retry strategies for idempotent operations

    Attributes:
        progress: Whether tool reports progress updates
        confirmationRequired: Whether to show confirmation before execution
        estimatedDuration: Expected execution duration
        readOnly: Whether tool only reads data (no side effects)
        destructive: Whether tool has destructive side effects
        idempotent: Whether repeated calls with same args produce same result
        cacheable: Whether results can be cached
        category: Tool category for grouping in UI
        tags: Additional tags for filtering/organization

    Example:
        annotations = ToolAnnotations(
            progress=True,
            confirmationRequired=True,
            estimatedDuration=DurationEstimate.SLOW,
            destructive=True,
        )
    """

    # Progress and timing
    progress: bool = False
    estimatedDuration: DurationEstimate = DurationEstimate.FAST

    # Safety
    confirmationRequired: bool = False
    readOnly: bool = False
    destructive: bool = False

    # Optimization hints
    idempotent: bool = False
    cacheable: bool = False
    cacheMaxAge: Optional[int] = None  # Cache TTL in seconds

    # Organization
    category: Optional[str] = None
    tags: List[str] = field(default_factory=list)

    # Rate limiting hints
    rateLimit: Optional[int] = None  # Max calls per minute
    concurrencyLimit: Optional[int] = None  # Max concurrent calls

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert to dictionary for MCP protocol.

        Only includes non-default values to minimize payload size.
        """
        result = {}

        # Always include these if True
        if self.progress:
            result["progress"] = True
        if self.confirmationRequired:
            result["confirmationRequired"] = True
        if self.readOnly:
            result["readOnly"] = True
        if self.destructive:
            result["destructive"] = True
        if self.idempotent:
            result["idempotent"] = True
        if self.cacheable:
            result["cacheable"] = True

        # Include duration if not default
        if self.estimatedDuration != DurationEstimate.FAST:
            result["estimatedDuration"] = self.estimatedDuration.value

        # Include optional values if set
        if self.cacheMaxAge is not None:
            result["cacheMaxAge"] = self.cacheMaxAge
        if self.category:
            result["category"] = self.category
        if self.tags:
            result["tags"] = self.tags
        if self.rateLimit is not None:
            result["rateLimit"] = self.rateLimit
        if self.concurrencyLimit is not None:
            result["concurrencyLimit"] = self.concurrencyLimit

        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ToolAnnotations":
        """Create from dictionary."""
        # Handle duration enum
        if "estimatedDuration" in data:
            data["estimatedDuration"] = DurationEstimate(data["estimatedDuration"])
        return cls(**data)


@dataclass
class ResourceAnnotations:
    """
    Annotations for MCP resource hints.

    Provides metadata about resources to help clients
    display and prioritize content appropriately.

    Attributes:
        audience: Target audience for the resource
        priority: Priority level for display ordering
        lastModified: Last modification timestamp (ISO format)
        size: Resource size in bytes (for progress display)
        contentType: Detailed content type info
        thumbnail: URI to thumbnail image
        preview: Short preview text
    """

    audience: Optional[List[AudienceType]] = None
    priority: PriorityLevel = PriorityLevel.NORMAL
    lastModified: Optional[str] = None  # ISO timestamp
    size: Optional[int] = None  # bytes
    contentType: Optional[str] = None
    thumbnail: Optional[str] = None  # URI
    preview: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for MCP protocol."""
        result = {}

        if self.audience:
            result["audience"] = [a.value for a in self.audience]
        if self.priority != PriorityLevel.NORMAL:
            result["priority"] = self.priority.value
        if self.lastModified:
            result["lastModified"] = self.lastModified
        if self.size is not None:
            result["size"] = self.size
        if self.contentType:
            result["contentType"] = self.contentType
        if self.thumbnail:
            result["thumbnail"] = self.thumbnail
        if self.preview:
            result["preview"] = self.preview

        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResourceAnnotations":
        """Create from dictionary."""
        if "audience" in data:
            data["audience"] = [AudienceType(a) for a in data["audience"]]
        if "priority" in data:
            data["priority"] = PriorityLevel(data["priority"])
        return cls(**data)


# Common annotation presets for convenience
ANNOTATIONS_READ_ONLY = ToolAnnotations(
    readOnly=True,
    idempotent=True,
    cacheable=True,
)

ANNOTATIONS_WRITE = ToolAnnotations(
    readOnly=False,
    confirmationRequired=False,
)

ANNOTATIONS_DESTRUCTIVE = ToolAnnotations(
    destructive=True,
    confirmationRequired=True,
    idempotent=False,
)

ANNOTATIONS_LONG_RUNNING = ToolAnnotations(
    progress=True,
    estimatedDuration=DurationEstimate.SLOW,
)

ANNOTATIONS_ASYNC = ToolAnnotations(
    progress=True,
    estimatedDuration=DurationEstimate.LONG,
)
