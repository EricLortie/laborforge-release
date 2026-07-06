"""
Project Providers Module

Provides unified interface for project management integrations
(Linear, Jira, Trello, Asana, GitHub Issues, etc.) following the
same provider pattern as calendar, email, and storage providers.

Usage:
    from modules.project_providers import get_project_client, get_internal_project_client

    # OAuth-based providers (Linear, Jira, etc.)
    client = get_project_client(
        provider_name="linear",
        ecosystem_id=ecosystem_id,
        db=db
    )
    issues = await client.list_issues(project_id="proj_123")

    # Internal provider (PostgreSQL-backed)
    internal = get_internal_project_client(
        ecosystem_id=ecosystem_id,
        db=db,
        user_id=current_user.id
    )
    projects = await internal.list_projects()
"""

from modules.project_providers.base import (
    BaseProjectProvider,
    Issue,
    Project,
    IssueComment,
    IssueLabel,
    IssuePriority,
    IssueStatus,
    IssueType,
    Assignee,
    CreateIssueRequest,
    UpdateIssueRequest,
    IssueFilter,
)
from modules.project_providers.factory import (
    get_project_client,
    get_internal_project_client,
)

__all__ = [
    "BaseProjectProvider",
    "Issue",
    "Project",
    "IssueComment",
    "IssueLabel",
    "IssuePriority",
    "IssueStatus",
    "IssueType",
    "Assignee",
    "CreateIssueRequest",
    "UpdateIssueRequest",
    "IssueFilter",
    "get_project_client",
    "get_internal_project_client",
]
