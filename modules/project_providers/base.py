"""
Base Project Provider

Abstract base class for all project management provider implementations.
Follows the same provider pattern as calendar, email, and storage providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Any, Optional
from enum import Enum


class IssuePriority(str, Enum):
    """Standardized issue priority levels."""
    URGENT = "urgent"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NO_PRIORITY = "no_priority"


class IssueStatus(str, Enum):
    """Standardized issue status categories."""
    BACKLOG = "backlog"
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    DONE = "done"
    CANCELLED = "cancelled"


class IssueType(str, Enum):
    """Standardized issue types."""
    BUG = "bug"
    FEATURE = "feature"
    TASK = "task"
    STORY = "story"
    EPIC = "epic"
    SUBTASK = "subtask"
    IMPROVEMENT = "improvement"
    OTHER = "other"


@dataclass
class IssueLabel:
    """Issue label/tag."""
    id: str
    name: str
    color: Optional[str] = None
    description: Optional[str] = None


@dataclass
class IssueComment:
    """Comment on an issue."""
    id: str
    body: str
    author_name: str
    author_email: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Assignee:
    """Issue assignee."""
    id: str
    name: str
    email: Optional[str] = None
    avatar_url: Optional[str] = None


@dataclass
class Project:
    """
    Standard project format across all providers.
    Normalized representation regardless of underlying provider.
    """
    id: str
    name: str
    provider: str
    key: Optional[str] = None  # Short key like "PROJ" for Jira
    description: Optional[str] = None
    url: Optional[str] = None
    is_archived: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "provider": self.provider,
            "key": self.key,
            "description": self.description,
            "url": self.url,
            "is_archived": self.is_archived,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "metadata": self.metadata,
        }


@dataclass
class Issue:
    """
    Standard issue/ticket format across all providers.
    Normalized representation regardless of underlying provider.
    """
    id: str
    title: str
    project_id: str
    provider: str
    identifier: Optional[str] = None  # Human-readable ID like "PROJ-123"
    description: Optional[str] = None
    status: IssueStatus = IssueStatus.TODO
    priority: IssuePriority = IssuePriority.MEDIUM
    issue_type: IssueType = IssueType.TASK
    assignees: List[Assignee] = field(default_factory=list)
    labels: List[IssueLabel] = field(default_factory=list)
    parent_id: Optional[str] = None  # For subtasks
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None  # Story points or hours
    url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "title": self.title,
            "project_id": self.project_id,
            "provider": self.provider,
            "identifier": self.identifier,
            "description": self.description,
            "status": self.status.value if isinstance(self.status, IssueStatus) else self.status,
            "priority": self.priority.value if isinstance(self.priority, IssuePriority) else self.priority,
            "issue_type": self.issue_type.value if isinstance(self.issue_type, IssueType) else self.issue_type,
            "assignees": [
                {"id": a.id, "name": a.name, "email": a.email}
                for a in self.assignees
            ],
            "labels": [
                {"id": l.id, "name": l.name, "color": l.color}
                for l in self.labels
            ],
            "parent_id": self.parent_id,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "estimate": self.estimate,
            "url": self.url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "metadata": self.metadata,
        }


@dataclass
class CreateProjectRequest:
    """Request to create a project."""
    name: str
    key: str  # Short key like "PROJ" for identifiers
    description: Optional[str] = None
    visibility: str = "ecosystem"  # private, ecosystem, public
    icon: Optional[str] = None
    color: Optional[str] = None


@dataclass
class CreateIssueRequest:
    """Request to create an issue."""
    title: str
    project_id: str
    description: Optional[str] = None
    status: Optional[IssueStatus] = None
    priority: Optional[IssuePriority] = None
    issue_type: IssueType = IssueType.TASK
    assignee_ids: List[str] = field(default_factory=list)
    label_ids: List[str] = field(default_factory=list)
    parent_id: Optional[str] = None
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None


@dataclass
class UpdateIssueRequest:
    """Request to update an issue."""
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[IssueStatus] = None
    priority: Optional[IssuePriority] = None
    issue_type: Optional[IssueType] = None
    assignee_ids: Optional[List[str]] = None
    label_ids: Optional[List[str]] = None
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None


@dataclass
class IssueFilter:
    """Filter for querying issues."""
    project_id: Optional[str] = None
    status: Optional[List[IssueStatus]] = None
    priority: Optional[List[IssuePriority]] = None
    issue_type: Optional[List[IssueType]] = None
    assignee_ids: Optional[List[str]] = None
    label_ids: Optional[List[str]] = None
    created_after: Optional[datetime] = None
    created_before: Optional[datetime] = None
    updated_after: Optional[datetime] = None
    query: Optional[str] = None  # Text search


class BaseProjectProvider(ABC):
    """
    Abstract base class for project management provider implementations.

    All project providers (Linear, Jira, Trello, etc.) must implement
    this interface to ensure consistent behavior across the platform.
    """

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        **kwargs
    ):
        """
        Initialize the project provider.

        Args:
            access_token: OAuth/API access token
            refresh_token: OAuth refresh token (if applicable)
            token_expiry: When the access token expires
            **kwargs: Provider-specific configuration
        """
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_expiry = token_expiry
        self.config = kwargs

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider identifier (e.g., 'linear')."""
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Return human-readable provider name (e.g., 'Linear')."""
        ...

    # =========================================================================
    # PROJECT OPERATIONS
    # =========================================================================

    @abstractmethod
    async def list_projects(self) -> List[Project]:
        """
        List all accessible projects/boards.

        Returns:
            List of Project objects
        """
        ...

    @abstractmethod
    async def get_project(self, project_id: str) -> Optional[Project]:
        """
        Get a specific project by ID.

        Args:
            project_id: The project identifier

        Returns:
            Project object or None if not found
        """
        ...

    @abstractmethod
    async def create_project(self, request: "CreateProjectRequest") -> Project:
        """
        Create a new project.

        Args:
            request: Project creation request

        Returns:
            Created Project object
        """
        ...

    # =========================================================================
    # ISSUE OPERATIONS
    # =========================================================================

    @abstractmethod
    async def list_issues(
        self,
        filter: Optional[IssueFilter] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Issue]:
        """
        List issues with optional filtering.

        Args:
            filter: Optional filter criteria
            limit: Maximum number of issues to return
            offset: Pagination offset

        Returns:
            List of Issue objects
        """
        ...

    @abstractmethod
    async def get_issue(self, issue_id: str) -> Optional[Issue]:
        """
        Get a specific issue by ID.

        Args:
            issue_id: The issue identifier

        Returns:
            Issue object or None if not found
        """
        ...

    @abstractmethod
    async def create_issue(self, request: CreateIssueRequest) -> Issue:
        """
        Create a new issue.

        Args:
            request: Issue creation request

        Returns:
            Created Issue object
        """
        ...

    @abstractmethod
    async def update_issue(
        self,
        issue_id: str,
        request: UpdateIssueRequest,
    ) -> Issue:
        """
        Update an existing issue.

        Args:
            issue_id: The issue to update
            request: Update request with fields to change

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def delete_issue(self, issue_id: str) -> bool:
        """
        Delete an issue.

        Args:
            issue_id: The issue to delete

        Returns:
            True if deleted successfully
        """
        ...

    # =========================================================================
    # STATUS OPERATIONS
    # =========================================================================

    @abstractmethod
    async def transition_issue(
        self,
        issue_id: str,
        status: IssueStatus,
    ) -> Issue:
        """
        Transition an issue to a new status.

        Args:
            issue_id: The issue to transition
            status: Target status

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def list_available_statuses(
        self,
        project_id: str,
    ) -> List[Dict[str, Any]]:
        """
        List available statuses for a project.

        Args:
            project_id: The project to get statuses for

        Returns:
            List of status definitions with id, name, and category
        """
        ...

    # =========================================================================
    # COMMENT OPERATIONS
    # =========================================================================

    @abstractmethod
    async def list_comments(self, issue_id: str) -> List[IssueComment]:
        """
        List comments on an issue.

        Args:
            issue_id: The issue to get comments for

        Returns:
            List of IssueComment objects
        """
        ...

    @abstractmethod
    async def add_comment(
        self,
        issue_id: str,
        body: str,
    ) -> IssueComment:
        """
        Add a comment to an issue.

        Args:
            issue_id: The issue to comment on
            body: Comment text (may support markdown)

        Returns:
            Created IssueComment object
        """
        ...

    # =========================================================================
    # ASSIGNEE OPERATIONS
    # =========================================================================

    @abstractmethod
    async def assign_issue(
        self,
        issue_id: str,
        assignee_ids: List[str],
    ) -> Issue:
        """
        Assign users to an issue.

        Args:
            issue_id: The issue to assign
            assignee_ids: List of user IDs to assign

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def unassign_issue(
        self,
        issue_id: str,
        assignee_ids: Optional[List[str]] = None,
    ) -> Issue:
        """
        Unassign users from an issue.

        Args:
            issue_id: The issue to unassign
            assignee_ids: Specific users to unassign, or None for all

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def list_team_members(
        self,
        project_id: Optional[str] = None,
    ) -> List[Assignee]:
        """
        List team members who can be assigned to issues.

        Args:
            project_id: Optional project to scope the list

        Returns:
            List of Assignee objects
        """
        ...

    # =========================================================================
    # LABEL OPERATIONS
    # =========================================================================

    @abstractmethod
    async def list_labels(
        self,
        project_id: Optional[str] = None,
    ) -> List[IssueLabel]:
        """
        List available labels.

        Args:
            project_id: Optional project to scope the list

        Returns:
            List of IssueLabel objects
        """
        ...

    @abstractmethod
    async def add_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """
        Add labels to an issue.

        Args:
            issue_id: The issue to label
            label_ids: Labels to add

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def remove_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """
        Remove labels from an issue.

        Args:
            issue_id: The issue to unlabel
            label_ids: Labels to remove

        Returns:
            Updated Issue object
        """
        ...

    @abstractmethod
    async def create_label(
        self,
        project_id: str,
        name: str,
        color: Optional[str] = None,
        description: Optional[str] = None,
    ) -> IssueLabel:
        """
        Create a new label in a project.

        Args:
            project_id: The project to create the label in
            name: Label name (max 50 chars)
            color: Optional hex color (e.g., "#FF5733")
            description: Optional description (max 255 chars)

        Returns:
            Created IssueLabel object
        """
        ...

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    async def refresh_access_token(self) -> Optional[str]:
        """
        Refresh the OAuth access token if expired.

        Returns:
            New access token or None if refresh failed
        """
        return None

    @abstractmethod
    def get_capabilities(self) -> Dict[str, bool]:
        """
        Return provider capabilities.

        Returns:
            Dict of capability flags
        """
        ...

    def map_priority(self, provider_priority: Any) -> IssuePriority:
        """
        Map provider-specific priority to standard priority.
        Override in provider implementations.
        """
        return IssuePriority.MEDIUM

    def map_status(self, provider_status: Any) -> IssueStatus:
        """
        Map provider-specific status to standard status.
        Override in provider implementations.
        """
        return IssueStatus.TODO
