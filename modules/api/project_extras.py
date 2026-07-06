"""
Project-specific lifecycle hooks + non-CRUD endpoint handlers.

Wired in by
``imports/packages/platform/system/provider_kinds/project.yaml`` as the
kind's ``oauth_status_resolver``, lifecycle hooks, custom
serializer, and ``extra_endpoints``.

All behaviours here are byte-equal to the original
``modules/api/project_providers.py`` so the migration is a no-op for
clients.

Two conventions worth noting:

1. The non-CRUD endpoints all require an ``authenticated`` OR
   ``not_required`` provider — the ``"internal"`` provider type doesn't
   need OAuth, and the legacy router's ``_require_provider_connection``
   reflected that. The helper ``_require_provider_connection`` here
   matches it byte-equal.
2. Backend domain objects (Issue, Comment, etc.) come back from
   ``modules.project_providers.factory.get_project_client`` clients
   with rich types (enums, Assignee/Label objects). The schema → dict
   conversions are hoisted into private converters
   (``_issue_to_read``, ``_comment_to_read``) so the 5 issue-shaped
   handlers don't each carry a 22-line schema-shape block.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import AdminPolicy
from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.project_schemas import (
    AssigneeRead,
    CommentCreate,
    CommentRead,
    IssueCreate,
    IssueRead,
    IssueUpdate,
    LabelRead,
    ProjectRead,
    StatusRead,
)
from modules.database import get_db
from modules.models import (
    ProjectProvider as ProjectProviderModel,
    User,
)

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# OAuth status resolver (factory uses this at create + the pre_update
# hook below uses it at update)
# ──────────────────────────────────────────────────────────────────────


def resolve_oauth_status(
    provider_name: Optional[str],
    provider_config: Dict[str, Any],
    current_status: Optional[str] = None,
) -> str:
    """``internal`` providers don't need OAuth; everything else defaults
    to whatever the factory passed in (typically ``"needs_auth"``).

    Byte-equal to the legacy create-endpoint logic:
        oauth_status = "needs_auth" if provider_name != "internal" else "not_required"
    """
    if provider_name == "internal":
        return "not_required"
    return current_status or "needs_auth"


# ──────────────────────────────────────────────────────────────────────
# Lifecycle hooks
# ──────────────────────────────────────────────────────────────────────


def pre_create_project_provider(
    provider: ProjectProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Seed default capabilities from the project-providers factory.

    The legacy create endpoint pulls these from
    ``modules.project_providers.factory.list_available_providers()`` for
    the matching provider type. If the caller passed no capabilities,
    we honor whatever the factory says.
    """
    if not getattr(provider, "capabilities", None):
        from modules.project_providers.factory import list_available_providers

        available = list_available_providers()
        provider.capabilities = (
            available.get(provider.provider_name, {}).get("capabilities", {})
        )


def pre_update_project_provider(
    provider: ProjectProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """If the resulting provider is ``internal``, force
    ``oauth_status = "not_required"`` (matches legacy update behaviour)."""
    if provider.provider_name == "internal":
        provider.oauth_status = "not_required"


# ──────────────────────────────────────────────────────────────────────
# Extra serializer — project envelope diverges from the standard one
# ──────────────────────────────────────────────────────────────────────


def serialize_project_extras(
    provider: ProjectProviderModel,
    db: Session,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Provide the custom-envelope fields the standard serializer can't.

    Legacy ``_serialize_provider`` needs:
    - Binding-derived counters (``binding_count`` /
      ``dependent_agent_count`` / ``blocked_agent_count``).
    - The ``watch_strategy: "deferred"`` literal.
    - Falsy-value fallback for ``oauth_scopes`` / ``capabilities``.

    Project's ``blocked_agent_count`` formula uses the
    ``{authenticated, not_required}`` set (no ``connected`` state,
    unlike communication).
    """
    from modules.models import AgentProjectBinding

    bindings = (
        db.query(AgentProjectBinding)
        .filter(
            (AgentProjectBinding.project_provider_id == provider.id)
            | (AgentProjectBinding.provider_override_id == provider.id)
        )
        .all()
    )
    dependent_agent_ids = sorted(
        {int(b.agent_id) for b in bindings if b.agent_id is not None}
    )

    blocked_agent_count = (
        len(dependent_agent_ids)
        if provider.oauth_status not in {"authenticated", "not_required"}
        else 0
    )

    return {
        "oauth_scopes": provider.oauth_scopes or [],
        "capabilities": provider.capabilities or {},
        "binding_count": len(bindings),
        "dependent_agent_count": len(dependent_agent_ids),
        "blocked_agent_count": blocked_agent_count,
        "watch_strategy": "deferred",
    }


# ──────────────────────────────────────────────────────────────────────
# Helpers used by the extra-endpoint handlers
# ──────────────────────────────────────────────────────────────────────


async def _get_project_client(
    provider: ProjectProviderModel,
    db: Session,
    ecosystem_id: int,
):
    from modules.project_providers.factory import get_project_client

    return get_project_client(
        provider_name=provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
    )


def _require_provider_connection(
    provider: ProjectProviderModel,
    *,
    allow_not_required: bool = True,
) -> None:
    """Raise 400 unless the provider is in a usable connection state.

    Byte-equal to the legacy helper of the same name. The ``internal``
    provider type sits at ``oauth_status="not_required"`` and is
    permitted by default; setting ``allow_not_required=False`` lets
    callers be stricter when they need a real authenticated session.
    """
    valid_statuses = {"authenticated"}
    if allow_not_required:
        valid_statuses.add("not_required")
    if provider.oauth_status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Provider requires OAuth authentication. "
                f"Status: {provider.oauth_status}"
            ),
        )


def _get_provider_or_404(
    provider_id: int, ecosystem_id: int, db: Session
) -> ProjectProviderModel:
    provider = (
        db.query(ProjectProviderModel)
        .filter(
            ProjectProviderModel.id == provider_id,
            ProjectProviderModel.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not provider:
        raise HTTPException(status_code=404, detail="Project provider not found")
    return provider


def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> None:
    require_admin_or_superuser(
        user=user,
        ecosystem_id=ecosystem_id,
        db=db,
        policy=AdminPolicy.LAX_MEMBERSHIP,
    )


def _enum_value(v) -> str:
    return v.value if hasattr(v, "value") else str(v)


def _issue_to_read(issue) -> IssueRead:
    """Convert a backend project-client ``Issue`` to the API ``IssueRead``
    schema. Used by list / get / create / update / delete handlers so
    each doesn't carry its own 22-line schema-shape block."""
    return IssueRead(
        id=issue.id,
        title=issue.title,
        project_id=issue.project_id,
        provider=issue.provider,
        identifier=issue.identifier,
        description=issue.description,
        status=_enum_value(issue.status),
        priority=_enum_value(issue.priority),
        issue_type=_enum_value(issue.issue_type),
        assignees=[
            {"id": a.id, "name": a.name, "email": a.email}
            for a in issue.assignees
        ],
        labels=[
            {"id": l.id, "name": l.name, "color": l.color}
            for l in issue.labels
        ],
        parent_id=issue.parent_id,
        due_date=issue.due_date,
        estimate=issue.estimate,
        url=issue.url,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )


def _comment_to_read(comment) -> CommentRead:
    """Convert a backend project-client ``Comment`` to ``CommentRead``."""
    return CommentRead(
        id=comment.id,
        body=comment.body,
        author_name=comment.author_name,
        author_email=comment.author_email,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


# ──────────────────────────────────────────────────────────────────────
# Extra-endpoint handlers (referenced by project.yaml)
# ──────────────────────────────────────────────────────────────────────


async def list_projects(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[ProjectRead]:
    """List all projects accessible via this provider."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        projects = await client.list_projects()
        return [
            ProjectRead(
                id=p.id,
                name=p.name,
                provider=p.provider,
                key=p.key,
                description=p.description,
                url=p.url,
                is_archived=p.is_archived,
            )
            for p in projects
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing projects for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list projects")


async def list_issues(
    provider_id: int,
    project_id: Optional[str] = Query(None, description="Filter by project ID"),
    status: Optional[List[str]] = Query(
        None,
        description="Filter by status (backlog, todo, in_progress, in_review, done, cancelled)",
    ),
    priority: Optional[List[str]] = Query(
        None,
        description="Filter by priority (urgent, high, medium, low, no_priority)",
    ),
    assignee_ids: Optional[List[str]] = Query(
        None, description="Filter by assignee IDs"
    ),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[IssueRead]:
    """List issues with optional filtering."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        from modules.project_providers.base import (
            IssueFilter,
            IssuePriority,
            IssueStatus,
        )

        issue_filter = None
        if project_id or status or priority or assignee_ids:
            issue_filter = IssueFilter(
                project_id=project_id,
                status=[IssueStatus(s) for s in status] if status else None,
                priority=(
                    [IssuePriority(p) for p in priority] if priority else None
                ),
                assignee_ids=assignee_ids,
            )

        client = await _get_project_client(provider, db, ecosystem_id)
        issues = await client.list_issues(
            filter=issue_filter,
            limit=limit,
            offset=offset,
        )
        return [_issue_to_read(i) for i in issues]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing issues for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list issues")


async def get_issue(
    provider_id: int,
    issue_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> IssueRead:
    """Get details of a specific issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        issue = await client.get_issue(issue_id)
        if not issue:
            raise HTTPException(status_code=404, detail="Issue not found")
        return _issue_to_read(issue)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Error getting issue %s for provider %s: %s", issue_id, provider_id, e
        )
        raise HTTPException(status_code=500, detail="Failed to get issue")


async def create_issue(
    provider_id: int,
    payload: IssueCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> IssueRead:
    """Create a new issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        from modules.project_providers.base import (
            CreateIssueRequest,
            IssuePriority,
            IssueType,
        )

        client = await _get_project_client(provider, db, ecosystem_id)
        request = CreateIssueRequest(
            title=payload.title,
            project_id=payload.project_id,
            description=payload.description,
            priority=IssuePriority(payload.priority) if payload.priority else None,
            issue_type=(
                IssueType(payload.issue_type) if payload.issue_type else IssueType.TASK
            ),
            assignee_ids=payload.assignee_ids,
            label_ids=payload.label_ids,
            parent_id=payload.parent_id,
            due_date=payload.due_date,
            estimate=payload.estimate,
        )
        issue = await client.create_issue(request)
        logger.info("Issue created: %s (ID: %s)", issue.title, issue.id)
        return _issue_to_read(issue)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error creating issue for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to create issue")


async def update_issue(
    provider_id: int,
    issue_id: str,
    payload: IssueUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> IssueRead:
    """Update an existing issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        from modules.project_providers.base import (
            IssuePriority,
            IssueStatus,
            UpdateIssueRequest,
        )

        client = await _get_project_client(provider, db, ecosystem_id)
        request = UpdateIssueRequest(
            title=payload.title,
            description=payload.description,
            status=IssueStatus(payload.status) if payload.status else None,
            priority=IssuePriority(payload.priority) if payload.priority else None,
            assignee_ids=payload.assignee_ids,
            label_ids=payload.label_ids,
            due_date=payload.due_date,
            estimate=payload.estimate,
        )
        issue = await client.update_issue(issue_id, request)
        logger.info("Issue updated: %s (ID: %s)", issue.title, issue.id)
        return _issue_to_read(issue)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Error updating issue %s for provider %s: %s", issue_id, provider_id, e
        )
        raise HTTPException(status_code=500, detail="Failed to update issue")


async def delete_issue(
    provider_id: int,
    issue_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete (archive) an issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        await client.delete_issue(issue_id)
        logger.info("Issue deleted: %s", issue_id)
        return None
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Error deleting issue %s for provider %s: %s", issue_id, provider_id, e
        )
        raise HTTPException(status_code=500, detail="Failed to delete issue")


async def list_comments(
    provider_id: int,
    issue_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[CommentRead]:
    """List comments on an issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        comments = await client.list_comments(issue_id)
        return [_comment_to_read(c) for c in comments]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing comments for issue %s: %s", issue_id, e)
        raise HTTPException(status_code=500, detail="Failed to list comments")


async def add_comment(
    provider_id: int,
    issue_id: str,
    payload: CommentCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> CommentRead:
    """Add a comment to an issue."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        comment = await client.add_comment(issue_id, payload.body)
        logger.info("Comment added to issue %s", issue_id)
        return _comment_to_read(comment)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error adding comment to issue %s: %s", issue_id, e)
        raise HTTPException(status_code=500, detail="Failed to add comment")


async def list_statuses(
    provider_id: int,
    project_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[StatusRead]:
    """List available statuses/workflow states for a project."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        statuses = await client.list_available_statuses(project_id)
        return [
            StatusRead(
                id=s["id"],
                name=s["name"],
                category=s["category"],
                color=s.get("color"),
            )
            for s in statuses
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing statuses for project %s: %s", project_id, e)
        raise HTTPException(status_code=500, detail="Failed to list statuses")


async def list_labels(
    provider_id: int,
    project_id: Optional[str] = Query(
        None, description="Scope labels to a specific project"
    ),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[LabelRead]:
    """List available labels."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        labels = await client.list_labels(project_id)
        return [
            LabelRead(
                id=lbl.id,
                name=lbl.name,
                color=lbl.color,
                description=lbl.description,
            )
            for lbl in labels
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing labels for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list labels")


async def list_team_members(
    provider_id: int,
    project_id: Optional[str] = Query(
        None, description="Scope members to a specific project"
    ),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[AssigneeRead]:
    """List team members who can be assigned to issues."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)
    _require_provider_connection(provider)

    try:
        client = await _get_project_client(provider, db, ecosystem_id)
        members = await client.list_team_members(project_id)
        return [
            AssigneeRead(
                id=m.id,
                name=m.name,
                email=m.email,
                avatar_url=m.avatar_url,
            )
            for m in members
        ]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error listing team members for provider %s: %s", provider_id, e)
        raise HTTPException(status_code=500, detail="Failed to list team members")


async def get_available_provider_types(
    user: User = Depends(current_active_user),
):
    """Static listing of provider types supported by the project factory."""
    from modules.project_providers.factory import list_available_providers

    available = list_available_providers()
    return {
        "providers": [
            {
                "type": name,
                "name": info.get("display_name", name),
                "description": info.get("description", ""),
                "oauth_required": info.get("oauth_required", True),
                "capabilities": info.get("capabilities", {}),
            }
            for name, info in available.items()
        ]
    }
