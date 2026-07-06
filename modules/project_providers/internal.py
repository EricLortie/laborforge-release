"""
Internal Project Provider

PostgreSQL-backed implementation of the BaseProjectProvider interface.
Supports internal project management without external API dependencies.

Key features:
- Same interface as Linear/Jira for consistent MCP tool usage
- Supports agent assignees (unique capability)
- Public visibility for discoverable project cards
- Activity audit trail for compliance
"""

import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from sqlalchemy.orm import Session

from modules.project_providers.base import (
    BaseProjectProvider,
    Project,
    Issue,
    IssueComment,
    IssueLabel,
    Assignee,
    IssuePriority,
    IssueStatus,
    IssueType,
    CreateProjectRequest,
    CreateIssueRequest,
    UpdateIssueRequest,
    IssueFilter,
)

logger = logging.getLogger(__name__)


class InternalProjectProvider(BaseProjectProvider):
    """
    Internal project provider backed by PostgreSQL.

    Unlike OAuth-based providers, this uses a database session directly.
    Supports all standard operations plus unique features like agent assignees.
    """

    DISPLAY_NAME = "Internal Projects"
    DESCRIPTION = "PostgreSQL-backed internal project management"

    CAPABILITIES = {
        "supports_projects": True,
        "supports_issues": True,
        "supports_comments": True,
        "supports_labels": True,
        "supports_assignees": True,
        "supports_agent_assignees": True,  # Unique capability
        "supports_priorities": True,
        "supports_estimates": True,
        "supports_due_dates": True,
        "supports_subtasks": True,
        "supports_links": True,
        "supports_watchers": True,
        "supports_activity_log": True,
        "supports_cycles": False,
        "supports_roadmaps": False,
    }

    # Status mapping
    STATUS_MAP = {
        "backlog": IssueStatus.BACKLOG,
        "todo": IssueStatus.TODO,
        "in_progress": IssueStatus.IN_PROGRESS,
        "in_review": IssueStatus.IN_REVIEW,
        "done": IssueStatus.DONE,
        "cancelled": IssueStatus.CANCELLED,
    }

    PRIORITY_MAP = {
        "urgent": IssuePriority.URGENT,
        "high": IssuePriority.HIGH,
        "medium": IssuePriority.MEDIUM,
        "low": IssuePriority.LOW,
        "no_priority": IssuePriority.NO_PRIORITY,
    }

    TYPE_MAP = {
        "bug": IssueType.BUG,
        "feature": IssueType.FEATURE,
        "task": IssueType.TASK,
        "story": IssueType.STORY,
        "epic": IssueType.EPIC,
        "subtask": IssueType.SUBTASK,
        "improvement": IssueType.IMPROVEMENT,
        "other": IssueType.OTHER,
    }

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        access_token: str = "",  # Not used but required by base class
        **kwargs
    ):
        """
        Initialize internal project provider.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Ecosystem to scope projects to
            user_id: Current user ID (for audit trail)
            agent_id: Current agent ID (for audit trail)
            access_token: Not used, but required by base class
        """
        super().__init__(access_token=access_token, **kwargs)
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id

    @property
    def provider_name(self) -> str:
        return "internal"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    def _get_models(self):
        """Lazy import models to avoid circular imports."""
        from modules.models import (
            InternalProject,
            InternalIssue,
            InternalIssueComment,
            InternalIssueLabel,
            InternalIssueLabelAssignment,
            InternalIssueAssignee,
            InternalIssueActivity,
            User,
            Agent,
        )
        return {
            "InternalProject": InternalProject,
            "InternalIssue": InternalIssue,
            "InternalIssueComment": InternalIssueComment,
            "InternalIssueLabel": InternalIssueLabel,
            "InternalIssueLabelAssignment": InternalIssueLabelAssignment,
            "InternalIssueAssignee": InternalIssueAssignee,
            "InternalIssueActivity": InternalIssueActivity,
            "User": User,
            "Agent": Agent,
        }

    def _parse_project(self, project) -> Project:
        """Convert InternalProject model to standard Project format."""
        return Project(
            id=str(project.id),
            name=project.name,
            provider=self.provider_name,
            key=project.key,
            description=project.description,
            url=None,  # Internal projects don't have external URLs
            is_archived=project.is_archived,
            created_at=project.created_at,
            updated_at=project.updated_at,
            metadata={
                "ecosystem_id": project.ecosystem_id,
                "visibility": project.visibility,
                "icon": project.icon,
                "color": project.color,
                "issue_counter": project.issue_counter,
                "settings": project.settings,
            },
        )

    def _parse_issue(self, issue) -> Issue:
        """Convert InternalIssue model to standard Issue format."""
        # Parse assignees
        assignees = []
        for assignee in (issue.assignees or []):
            if assignee.user:
                name = f"{assignee.user.first_name or ''} {assignee.user.last_name or ''}".strip()
                if not name:
                    name = assignee.user.username
                assignees.append(Assignee(
                    id=f"user:{assignee.user_id}",
                    name=name,
                    email=assignee.user.email,
                    avatar_url=assignee.user.avatar_url,
                ))
            elif assignee.agent:
                assignees.append(Assignee(
                    id=f"agent:{assignee.agent_id}",
                    name=assignee.agent.name,
                    avatar_url=assignee.agent.avatar_url,
                ))

        # Parse labels
        labels = []
        for la in (issue.label_assignments or []):
            if la.label:
                labels.append(IssueLabel(
                    id=str(la.label.id),
                    name=la.label.name,
                    color=la.label.color,
                    description=la.label.description,
                ))

        return Issue(
            id=str(issue.id),
            title=issue.title,
            project_id=str(issue.project_id),
            provider=self.provider_name,
            identifier=issue.identifier,
            description=issue.description,
            status=self.STATUS_MAP.get(issue.status, IssueStatus.TODO),
            priority=self.PRIORITY_MAP.get(issue.priority, IssuePriority.MEDIUM),
            issue_type=self.TYPE_MAP.get(issue.issue_type, IssueType.TASK),
            assignees=assignees,
            labels=labels,
            parent_id=str(issue.parent_id) if issue.parent_id else None,
            due_date=datetime.combine(issue.due_date, datetime.min.time()) if issue.due_date else None,
            estimate=issue.estimate,
            url=None,
            created_at=issue.created_at,
            updated_at=issue.updated_at,
            closed_at=issue.closed_at,
            metadata={
                "reporter_user_id": issue.reporter_user_id,
                "reporter_agent_id": issue.reporter_agent_id,
                "started_at": issue.started_at.isoformat() if issue.started_at else None,
                "custom_fields": issue.custom_fields,
                "attachments": issue.attachments_metadata,
                "sort_order": issue.sort_order,
            },
        )

    def _parse_comment(self, comment) -> IssueComment:
        """Convert InternalIssueComment model to standard IssueComment format."""
        author_name = "Unknown"
        author_email = None

        if comment.author_user:
            author_name = f"{comment.author_user.first_name or ''} {comment.author_user.last_name or ''}".strip()
            if not author_name:
                author_name = comment.author_user.username
            author_email = comment.author_user.email
        elif comment.author_agent:
            author_name = f"Agent: {comment.author_agent.name}"

        return IssueComment(
            id=str(comment.id),
            body=comment.body,
            author_name=author_name,
            author_email=author_email,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
            metadata={
                "author_user_id": comment.author_user_id,
                "author_agent_id": comment.author_agent_id,
                "edited_at": comment.edited_at.isoformat() if comment.edited_at else None,
            },
        )

    def _log_activity(
        self,
        issue_id: int,
        activity_type: str,
        field_name: Optional[str] = None,
        old_value: Optional[str] = None,
        new_value: Optional[str] = None,
        metadata: Optional[Dict] = None,
    ) -> None:
        """Log an activity to the audit trail."""
        models = self._get_models()
        activity = models["InternalIssueActivity"](
            issue_id=issue_id,
            activity_type=activity_type,
            field_name=field_name,
            old_value=old_value,
            new_value=new_value,
            actor_user_id=self.user_id,
            actor_agent_id=self.agent_id,
            metadata=metadata or {},
        )
        self.db.add(activity)

    # =========================================================================
    # PROJECT OPERATIONS
    # =========================================================================

    async def list_projects(self) -> List[Project]:
        """List all projects in the ecosystem."""
        models = self._get_models()
        projects = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
            models["InternalProject"].is_archived == False,
        ).order_by(models["InternalProject"].name).all()

        return [self._parse_project(p) for p in projects]

    async def get_project(self, project_id: str) -> Optional[Project]:
        """Get a specific project by ID."""
        models = self._get_models()
        try:
            pid = int(project_id)
        except ValueError:
            return None

        project = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].id == pid,
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        return self._parse_project(project) if project else None

    async def get_project_by_key(self, key: str) -> Optional[Project]:
        """Get a project by its key."""
        models = self._get_models()
        project = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
            models["InternalProject"].key == key.upper(),
        ).first()

        return self._parse_project(project) if project else None

    async def create_project(self, request: CreateProjectRequest) -> Project:
        """Create a new internal project."""
        models = self._get_models()

        # Validate key is unique within ecosystem
        existing = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
            models["InternalProject"].key == request.key.upper(),
        ).first()

        if existing:
            raise ValueError(f"Project with key '{request.key}' already exists in this ecosystem")

        # Create the project
        # Note: InternalProject only has created_by_user_id, no agent_id column
        project = models["InternalProject"](
            ecosystem_id=self.ecosystem_id,
            name=request.name,
            key=request.key.upper(),
            description=request.description,
            visibility=request.visibility or "ecosystem",
            icon=request.icon,
            color=request.color,
            created_by_user_id=self.user_id,
        )
        self.db.add(project)
        self.db.commit()
        self.db.refresh(project)

        logger.info(f"Created project '{request.name}' ({request.key}) in ecosystem {self.ecosystem_id}")

        return self._parse_project(project)

    # =========================================================================
    # ISSUE OPERATIONS
    # =========================================================================

    async def list_issues(
        self,
        filter: Optional[IssueFilter] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Issue]:
        """List issues with optional filtering."""
        models = self._get_models()
        query = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        )

        if filter:
            if filter.project_id:
                query = query.filter(models["InternalIssue"].project_id == int(filter.project_id))

            if filter.status:
                status_values = [s.value for s in filter.status]
                query = query.filter(models["InternalIssue"].status.in_(status_values))

            if filter.priority:
                priority_values = [p.value for p in filter.priority]
                query = query.filter(models["InternalIssue"].priority.in_(priority_values))

            if filter.issue_type:
                type_values = [t.value for t in filter.issue_type]
                query = query.filter(models["InternalIssue"].issue_type.in_(type_values))

            if filter.created_after:
                query = query.filter(models["InternalIssue"].created_at >= filter.created_after)

            if filter.created_before:
                query = query.filter(models["InternalIssue"].created_at <= filter.created_before)

            if filter.updated_after:
                query = query.filter(models["InternalIssue"].updated_at >= filter.updated_after)

            if filter.query:
                search = f"%{filter.query}%"
                query = query.filter(
                    (models["InternalIssue"].title.ilike(search)) |
                    (models["InternalIssue"].description.ilike(search)) |
                    (models["InternalIssue"].identifier.ilike(search))
                )

        issues = query.order_by(
            models["InternalIssue"].updated_at.desc()
        ).offset(offset).limit(limit).all()

        return [self._parse_issue(i) for i in issues]

    async def get_issue(self, issue_id: str) -> Optional[Issue]:
        """Get a specific issue by ID."""
        models = self._get_models()
        try:
            iid = int(issue_id)
        except ValueError:
            return None

        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == iid,
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        return self._parse_issue(issue) if issue else None

    async def get_issue_by_identifier(self, identifier: str) -> Optional[Issue]:
        """Get an issue by its human-readable identifier (e.g., 'LF-123')."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].identifier == identifier.upper(),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        return self._parse_issue(issue) if issue else None

    async def create_issue(self, request: CreateIssueRequest) -> Issue:
        """Create a new issue."""
        models = self._get_models()

        # Get project to generate identifier
        project = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].id == int(request.project_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not project:
            raise ValueError(f"Project {request.project_id} not found")

        # Generate identifier
        issue_number = project.get_next_issue_number()
        identifier = f"{project.key}-{issue_number}"

        # Create issue
        issue = models["InternalIssue"](
            project_id=int(request.project_id),
            identifier=identifier,
            title=request.title,
            description=request.description,
            status=request.status.value if request.status else project.default_status,
            priority=request.priority.value if request.priority else project.default_priority,
            issue_type=request.issue_type.value if request.issue_type else "task",
            parent_id=int(request.parent_id) if request.parent_id else None,
            due_date=request.due_date.date() if request.due_date else None,
            estimate=request.estimate,
            reporter_user_id=self.user_id,
            reporter_agent_id=self.agent_id,
        )
        self.db.add(issue)
        self.db.flush()

        # Add assignees
        if request.assignee_ids:
            for assignee_id in request.assignee_ids:
                if assignee_id.startswith("user:"):
                    uid = int(assignee_id.split(":")[1])
                    assignee = models["InternalIssueAssignee"](
                        issue_id=issue.id,
                        user_id=uid,
                        assigned_by_user_id=self.user_id,
                        assigned_by_agent_id=self.agent_id,
                    )
                elif assignee_id.startswith("agent:"):
                    aid = int(assignee_id.split(":")[1])
                    assignee = models["InternalIssueAssignee"](
                        issue_id=issue.id,
                        agent_id=aid,
                        assigned_by_user_id=self.user_id,
                        assigned_by_agent_id=self.agent_id,
                    )
                else:
                    # Assume user ID if no prefix
                    try:
                        uid = int(assignee_id)
                        assignee = models["InternalIssueAssignee"](
                            issue_id=issue.id,
                            user_id=uid,
                            assigned_by_user_id=self.user_id,
                            assigned_by_agent_id=self.agent_id,
                        )
                    except ValueError:
                        continue
                self.db.add(assignee)

        # Add labels
        if request.label_ids:
            for label_id in request.label_ids:
                la = models["InternalIssueLabelAssignment"](
                    issue_id=issue.id,
                    label_id=int(label_id),
                    assigned_by_user_id=self.user_id,
                    assigned_by_agent_id=self.agent_id,
                )
                self.db.add(la)

        # Log activity
        self._log_activity(issue.id, "created")

        self.db.commit()
        self.db.refresh(issue)

        return self._parse_issue(issue)

    async def update_issue(
        self,
        issue_id: str,
        request: UpdateIssueRequest,
    ) -> Issue:
        """Update an existing issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        # Track changes for activity log
        changes = []

        if request.title is not None and request.title != issue.title:
            changes.append(("title", issue.title, request.title))
            issue.title = request.title

        if request.description is not None and request.description != issue.description:
            changes.append(("description", issue.description[:100] if issue.description else None, request.description[:100] if request.description else None))
            issue.description = request.description

        if request.status is not None and request.status.value != issue.status:
            changes.append(("status", issue.status, request.status.value))
            issue.status = request.status.value
            # Set closed_at if transitioning to done/cancelled
            if request.status in (IssueStatus.DONE, IssueStatus.CANCELLED):
                issue.closed_at = datetime.now(timezone.utc)
            elif issue.closed_at:
                issue.closed_at = None

        if request.priority is not None and request.priority.value != issue.priority:
            changes.append(("priority", issue.priority, request.priority.value))
            issue.priority = request.priority.value

        if request.issue_type is not None and request.issue_type.value != issue.issue_type:
            changes.append(("issue_type", issue.issue_type, request.issue_type.value))
            issue.issue_type = request.issue_type.value

        if request.due_date is not None:
            new_due = request.due_date.date() if request.due_date else None
            if new_due != issue.due_date:
                changes.append(("due_date", str(issue.due_date) if issue.due_date else None, str(new_due) if new_due else None))
                issue.due_date = new_due

        if request.estimate is not None and request.estimate != issue.estimate:
            changes.append(("estimate", str(issue.estimate) if issue.estimate else None, str(request.estimate)))
            issue.estimate = request.estimate

        # Handle assignees
        if request.assignee_ids is not None:
            # Remove existing assignees
            for assignee in issue.assignees[:]:
                self.db.delete(assignee)

            # Add new assignees
            for assignee_id in request.assignee_ids:
                if assignee_id.startswith("user:"):
                    uid = int(assignee_id.split(":")[1])
                    assignee = models["InternalIssueAssignee"](
                        issue_id=issue.id,
                        user_id=uid,
                        assigned_by_user_id=self.user_id,
                        assigned_by_agent_id=self.agent_id,
                    )
                elif assignee_id.startswith("agent:"):
                    aid = int(assignee_id.split(":")[1])
                    assignee = models["InternalIssueAssignee"](
                        issue_id=issue.id,
                        agent_id=aid,
                        assigned_by_user_id=self.user_id,
                        assigned_by_agent_id=self.agent_id,
                    )
                else:
                    try:
                        uid = int(assignee_id)
                        assignee = models["InternalIssueAssignee"](
                            issue_id=issue.id,
                            user_id=uid,
                            assigned_by_user_id=self.user_id,
                            assigned_by_agent_id=self.agent_id,
                        )
                    except ValueError:
                        continue
                self.db.add(assignee)

            changes.append(("assignees", None, ",".join(request.assignee_ids)))

        # Handle labels
        if request.label_ids is not None:
            # Remove existing labels
            for la in issue.label_assignments[:]:
                self.db.delete(la)

            # Add new labels
            for label_id in request.label_ids:
                la = models["InternalIssueLabelAssignment"](
                    issue_id=issue.id,
                    label_id=int(label_id),
                    assigned_by_user_id=self.user_id,
                    assigned_by_agent_id=self.agent_id,
                )
                self.db.add(la)

            changes.append(("labels", None, ",".join(request.label_ids)))

        # Log all changes
        for field_name, old_value, new_value in changes:
            self._log_activity(
                issue.id,
                "updated",
                field_name=field_name,
                old_value=old_value,
                new_value=new_value,
            )

        self.db.commit()
        self.db.refresh(issue)

        return self._parse_issue(issue)

    async def delete_issue(self, issue_id: str) -> bool:
        """Delete an issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            return False

        self.db.delete(issue)
        self.db.commit()
        return True

    # =========================================================================
    # STATUS OPERATIONS
    # =========================================================================

    async def transition_issue(
        self,
        issue_id: str,
        status: IssueStatus,
    ) -> Issue:
        """Transition an issue to a new status."""
        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(status=status)
        )

    async def list_available_statuses(
        self,
        project_id: str,
    ) -> List[Dict[str, Any]]:
        """List available statuses for a project."""
        return [
            {"id": "backlog", "name": "Backlog", "category": IssueStatus.BACKLOG.value},
            {"id": "todo", "name": "To Do", "category": IssueStatus.TODO.value},
            {"id": "in_progress", "name": "In Progress", "category": IssueStatus.IN_PROGRESS.value},
            {"id": "in_review", "name": "In Review", "category": IssueStatus.IN_REVIEW.value},
            {"id": "done", "name": "Done", "category": IssueStatus.DONE.value},
            {"id": "cancelled", "name": "Cancelled", "category": IssueStatus.CANCELLED.value},
        ]

    # =========================================================================
    # COMMENT OPERATIONS
    # =========================================================================

    async def list_comments(self, issue_id: str) -> List[IssueComment]:
        """List comments on an issue."""
        models = self._get_models()
        comments = self.db.query(models["InternalIssueComment"]).filter(
            models["InternalIssueComment"].issue_id == int(issue_id),
        ).order_by(models["InternalIssueComment"].created_at).all()

        return [self._parse_comment(c) for c in comments]

    async def add_comment(
        self,
        issue_id: str,
        body: str,
    ) -> IssueComment:
        """Add a comment to an issue."""
        models = self._get_models()

        # Verify issue exists and belongs to ecosystem
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        comment = models["InternalIssueComment"](
            issue_id=int(issue_id),
            body=body,
            author_user_id=self.user_id,
            author_agent_id=self.agent_id,
        )
        self.db.add(comment)

        # Log activity
        self._log_activity(
            int(issue_id),
            "commented",
            metadata={"comment_preview": body[:100] if body else ""}
        )

        self.db.commit()
        self.db.refresh(comment)

        return self._parse_comment(comment)

    # =========================================================================
    # ASSIGNEE OPERATIONS
    # =========================================================================

    async def _notify_assigned_agents(self, issue, agent_ids: List[int]) -> None:
        """Best-effort in-app notification to newly-assigned AGENTS.

        Assignment previously only wrote the InternalIssueAssignee row + an
        "assigned" timeline activity, so the assignee agent learned of the work
        only by pulling its open-work surface. This pushes a per-agent
        Notification (deduped per issue+agent) so assignment is event-driven, not
        poll-only. Never raises — a notify failure must not fail the assignment.
        """
        if not agent_ids:
            return
        try:
            from modules.services.notification_service import NotificationService

            svc = NotificationService(self.db, self.ecosystem_id)
            ident = issue.identifier or str(issue.id)
            for aid in agent_ids:
                await svc.create_notification(
                    agent_id=int(aid),
                    notification_type="issue_assigned",
                    title=f"Assigned: {ident}",
                    message=f"You were assigned issue {ident}: {issue.title}",
                    data={
                        "issue_id": issue.id,
                        "identifier": ident,
                        "project_id": issue.project_id,
                        "assigned_by_agent_id": self.agent_id,
                        "assigned_by_user_id": self.user_id,
                    },
                    action_url=f"/discover/projects/issues/{issue.id}",
                    priority="normal",
                    dedupe_key=f"issue_assigned:{issue.id}:agent:{int(aid)}",
                )
        except Exception as e:  # never fail the assignment on a notify error
            logger.warning(
                "issue %s assignment notify failed: %s", getattr(issue, "id", "?"), e
            )

    async def assign_issue(
        self,
        issue_id: str,
        assignee_ids: List[str],
    ) -> Issue:
        """Assign users/agents to an issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        existing_ids = set()
        for a in issue.assignees:
            if a.user_id:
                existing_ids.add(f"user:{a.user_id}")
            elif a.agent_id:
                existing_ids.add(f"agent:{a.agent_id}")

        newly_assigned_agent_ids: List[int] = []
        for assignee_id in assignee_ids:
            if assignee_id in existing_ids:
                continue

            if assignee_id.startswith("user:"):
                uid = int(assignee_id.split(":")[1])
                assignee = models["InternalIssueAssignee"](
                    issue_id=issue.id,
                    user_id=uid,
                    assigned_by_user_id=self.user_id,
                    assigned_by_agent_id=self.agent_id,
                )
            elif assignee_id.startswith("agent:"):
                aid = int(assignee_id.split(":")[1])
                assignee = models["InternalIssueAssignee"](
                    issue_id=issue.id,
                    agent_id=aid,
                    assigned_by_user_id=self.user_id,
                    assigned_by_agent_id=self.agent_id,
                )
                newly_assigned_agent_ids.append(aid)
            else:
                try:
                    uid = int(assignee_id)
                    assignee = models["InternalIssueAssignee"](
                        issue_id=issue.id,
                        user_id=uid,
                        assigned_by_user_id=self.user_id,
                        assigned_by_agent_id=self.agent_id,
                    )
                except ValueError:
                    continue

            self.db.add(assignee)
            self._log_activity(
                issue.id,
                "assigned",
                new_value=assignee_id,
            )

        self.db.commit()
        self.db.refresh(issue)

        # Push an in-app notification to newly-assigned agents — assignment was
        # otherwise silent beyond the timeline activity + the open-work pull.
        await self._notify_assigned_agents(issue, newly_assigned_agent_ids)

        return self._parse_issue(issue)

    async def unassign_issue(
        self,
        issue_id: str,
        assignee_ids: Optional[List[str]] = None,
    ) -> Issue:
        """Unassign users/agents from an issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        for assignee in issue.assignees[:]:
            assignee_key = f"user:{assignee.user_id}" if assignee.user_id else f"agent:{assignee.agent_id}"

            if assignee_ids is None or assignee_key in assignee_ids:
                self.db.delete(assignee)
                self._log_activity(
                    issue.id,
                    "unassigned",
                    old_value=assignee_key,
                )

        self.db.commit()
        self.db.refresh(issue)

        return self._parse_issue(issue)

    async def list_team_members(
        self,
        project_id: Optional[str] = None,
    ) -> List[Assignee]:
        """List team members who can be assigned to issues."""
        from modules.models import UserEcosystemMembership, User, Agent

        members = []

        # Get ecosystem members (users)
        user_memberships = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
        ).all()

        for membership in user_memberships:
            user = self.db.query(User).filter(User.id == membership.user_id).first()
            if user:
                name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                if not name:
                    name = user.username
                members.append(Assignee(
                    id=f"user:{user.id}",
                    name=name,
                    email=user.email,
                    avatar_url=user.avatar_url,
                ))

        # Get ecosystem agents
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
        ).all()

        for agent in agents:
            members.append(Assignee(
                id=f"agent:{agent.id}",
                name=f"Agent: {agent.name}",
                avatar_url=agent.avatar_url,
            ))

        return members

    # =========================================================================
    # LABEL OPERATIONS
    # =========================================================================

    async def list_labels(
        self,
        project_id: Optional[str] = None,
    ) -> List[IssueLabel]:
        """List available labels."""
        models = self._get_models()
        query = self.db.query(models["InternalIssueLabel"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        )

        if project_id:
            query = query.filter(models["InternalIssueLabel"].project_id == int(project_id))

        labels = query.order_by(models["InternalIssueLabel"].name).all()

        return [
            IssueLabel(
                id=str(label.id),
                name=label.name,
                color=label.color,
                description=label.description,
            )
            for label in labels
        ]

    async def add_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """Add labels to an issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        existing_label_ids = {str(la.label_id) for la in issue.label_assignments}

        for label_id in label_ids:
            if label_id in existing_label_ids:
                continue

            la = models["InternalIssueLabelAssignment"](
                issue_id=issue.id,
                label_id=int(label_id),
                assigned_by_user_id=self.user_id,
                assigned_by_agent_id=self.agent_id,
            )
            self.db.add(la)

        self._log_activity(
            issue.id,
            "labels_added",
            new_value=",".join(label_ids),
        )

        self.db.commit()
        self.db.refresh(issue)

        return self._parse_issue(issue)

    async def remove_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """Remove labels from an issue."""
        models = self._get_models()
        issue = self.db.query(models["InternalIssue"]).join(
            models["InternalProject"]
        ).filter(
            models["InternalIssue"].id == int(issue_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not issue:
            raise ValueError(f"Issue {issue_id} not found")

        for la in issue.label_assignments[:]:
            if str(la.label_id) in label_ids:
                self.db.delete(la)

        self._log_activity(
            issue.id,
            "labels_removed",
            old_value=",".join(label_ids),
        )

        self.db.commit()
        self.db.refresh(issue)

        return self._parse_issue(issue)

    async def create_label(
        self,
        project_id: str,
        name: str,
        color: Optional[str] = None,
        description: Optional[str] = None,
    ) -> IssueLabel:
        """Create a new label in a project."""
        models = self._get_models()

        # Verify project belongs to ecosystem
        project = self.db.query(models["InternalProject"]).filter(
            models["InternalProject"].id == int(project_id),
            models["InternalProject"].ecosystem_id == self.ecosystem_id,
        ).first()

        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Create the label
        label = models["InternalIssueLabel"](
            project_id=project.id,
            name=name[:50],  # Enforce max length
            color=color[:7] if color else None,  # Enforce hex format length
            description=description[:255] if description else None,
        )

        self.db.add(label)
        self.db.commit()
        self.db.refresh(label)

        return IssueLabel(
            id=str(label.id),
            name=label.name,
            color=label.color,
            description=label.description,
        )

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    def get_capabilities(self) -> Dict[str, bool]:
        """Return provider capabilities."""
        return self.CAPABILITIES.copy()

    async def close(self):
        """Close the provider (no-op for internal provider)."""
        pass
