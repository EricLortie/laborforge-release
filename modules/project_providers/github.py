"""
GitHub Project Provider

Implementation of the project provider interface for GitHub API.
Provides both issue management and pull request operations.

Uses the unified GitHub client from modules/providers/github for
all API operations, ensuring consistent auth, rate limiting, and error handling.

GitHub-specific features beyond base interface:
- Pull request management (list, create, review, merge)
- PR diff and file change retrieval
- Code review with line comments
- Branch and commit operations
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from modules.project_providers.base import (
    Assignee,
    BaseProjectProvider,
    CreateIssueRequest,
    Issue,
    IssueComment,
    IssueFilter,
    IssueLabel,
    IssuePriority,
    IssueStatus,
    IssueType,
    Project,
    UpdateIssueRequest,
)
from modules.providers.github import (
    GitHub,
    GitHubAPIError,
    IssueState,
    MergeMethod as UnifiedMergeMethod,
    PRState as UnifiedPRState,
    ReviewState as UnifiedReviewState,
)

logger = logging.getLogger(__name__)


# =============================================================================
# PR-SPECIFIC DATA CLASSES (for backwards compatibility with existing code)
# =============================================================================


class PRState(str, Enum):
    """Pull request state."""

    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"


class ReviewState(str, Enum):
    """Pull request review state."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    COMMENTED = "COMMENTED"
    DISMISSED = "DISMISSED"


class MergeMethod(str, Enum):
    """Pull request merge method."""

    MERGE = "merge"
    SQUASH = "squash"
    REBASE = "rebase"


@dataclass
class PRFile:
    """File changed in a pull request."""

    filename: str
    status: str  # added, removed, modified, renamed, copied, changed, unchanged
    additions: int
    deletions: int
    changes: int
    patch: Optional[str] = None
    previous_filename: Optional[str] = None
    blob_url: Optional[str] = None
    raw_url: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename": self.filename,
            "status": self.status,
            "additions": self.additions,
            "deletions": self.deletions,
            "changes": self.changes,
            "patch": self.patch,
            "previous_filename": self.previous_filename,
            "blob_url": self.blob_url,
            "raw_url": self.raw_url,
        }


@dataclass
class PRReviewComment:
    """Review comment on a pull request (line-level)."""

    id: int
    body: str
    path: str
    line: Optional[int] = None
    side: str = "RIGHT"  # LEFT or RIGHT
    commit_id: Optional[str] = None
    author_name: Optional[str] = None
    author_login: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    in_reply_to_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "body": self.body,
            "path": self.path,
            "line": self.line,
            "side": self.side,
            "commit_id": self.commit_id,
            "author_name": self.author_name,
            "author_login": self.author_login,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "in_reply_to_id": self.in_reply_to_id,
        }


@dataclass
class PRReview:
    """Pull request review."""

    id: int
    state: ReviewState
    body: Optional[str] = None
    author_name: Optional[str] = None
    author_login: Optional[str] = None
    commit_id: Optional[str] = None
    submitted_at: Optional[datetime] = None
    comments: List[PRReviewComment] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "state": (
                self.state.value if isinstance(self.state, ReviewState) else self.state
            ),
            "body": self.body,
            "author_name": self.author_name,
            "author_login": self.author_login,
            "commit_id": self.commit_id,
            "submitted_at": (
                self.submitted_at.isoformat() if self.submitted_at else None
            ),
            "comments": [c.to_dict() for c in self.comments],
        }


@dataclass
class PullRequest:
    """Pull request representation."""

    id: int
    number: int
    title: str
    body: Optional[str]
    state: PRState
    draft: bool

    # Branch info
    head_ref: str  # Source branch
    head_sha: str
    base_ref: str  # Target branch
    base_sha: str

    # Repository info
    repo_owner: str
    repo_name: str

    # URLs
    url: str
    html_url: str
    diff_url: str

    # Author
    author_login: Optional[str] = None
    author_name: Optional[str] = None

    # Assignees and reviewers
    assignees: List[Assignee] = field(default_factory=list)
    requested_reviewers: List[Assignee] = field(default_factory=list)
    labels: List[IssueLabel] = field(default_factory=list)

    # Stats
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    commits: int = 0

    # Merge info
    merged: bool = False
    mergeable: Optional[bool] = None
    mergeable_state: Optional[str] = None
    merged_by: Optional[str] = None
    merged_at: Optional[datetime] = None

    # Linked issue
    linked_issue_numbers: List[int] = field(default_factory=list)

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    # Metadata
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "title": self.title,
            "body": self.body,
            "state": self.state.value if isinstance(self.state, PRState) else self.state,
            "draft": self.draft,
            "head_ref": self.head_ref,
            "head_sha": self.head_sha,
            "base_ref": self.base_ref,
            "base_sha": self.base_sha,
            "repo_owner": self.repo_owner,
            "repo_name": self.repo_name,
            "url": self.url,
            "html_url": self.html_url,
            "diff_url": self.diff_url,
            "author_login": self.author_login,
            "author_name": self.author_name,
            "assignees": [
                {"id": a.id, "name": a.name, "email": a.email} for a in self.assignees
            ],
            "requested_reviewers": [
                {"id": r.id, "name": r.name} for r in self.requested_reviewers
            ],
            "labels": [
                {"id": l.id, "name": l.name, "color": l.color} for l in self.labels
            ],
            "additions": self.additions,
            "deletions": self.deletions,
            "changed_files": self.changed_files,
            "commits": self.commits,
            "merged": self.merged,
            "mergeable": self.mergeable,
            "mergeable_state": self.mergeable_state,
            "merged_by": self.merged_by,
            "merged_at": self.merged_at.isoformat() if self.merged_at else None,
            "linked_issue_numbers": self.linked_issue_numbers,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "metadata": self.metadata,
        }


@dataclass
class CreatePRRequest:
    """Request to create a pull request."""

    title: str
    head: str  # Source branch (or owner:branch for cross-repo)
    base: str  # Target branch
    body: Optional[str] = None
    draft: bool = False
    maintainer_can_modify: bool = True


@dataclass
class CreateReviewRequest:
    """Request to create a PR review."""

    event: ReviewState  # APPROVE, REQUEST_CHANGES, COMMENT
    body: Optional[str] = None
    comments: List[Dict[str, Any]] = field(default_factory=list)
    # Each comment: {path, line, side, body}


# =============================================================================
# GITHUB PROVIDER
# =============================================================================


class GitHubIssuesProvider(BaseProjectProvider):
    """
    GitHub API provider implementation.

    Supports both issue management and pull request operations.
    Uses the unified GitHub client for all API operations.
    """

    DISPLAY_NAME = "GitHub"
    DESCRIPTION = "GitHub issues and pull requests via GitHub REST API"

    CAPABILITIES = {
        "supports_projects": True,
        "supports_issues": True,
        "supports_comments": True,
        "supports_labels": True,
        "supports_assignees": True,
        "supports_priorities": False,  # GitHub uses labels for priority
        "supports_estimates": False,
        "supports_due_dates": False,  # GitHub uses milestones
        "supports_subtasks": False,
        "supports_pull_requests": True,
        "supports_reviews": True,
        "supports_merge": True,
        "supports_draft_prs": True,
    }

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        **kwargs,
    ):
        """
        Initialize GitHub provider.

        Args:
            access_token: GitHub personal access token or OAuth token
            refresh_token: OAuth refresh token (if using GitHub App)
            token_expiry: Token expiration time
            owner: Default repository owner
            repo: Default repository name
        """
        super().__init__(access_token, refresh_token, token_expiry, **kwargs)
        self.default_owner = owner or kwargs.get("default_owner")
        self.default_repo = repo or kwargs.get("default_repo")

        # Use unified GitHub client
        self._github = GitHub(
            access_token=access_token,
            owner=self.default_owner,
            repo=self.default_repo,
        )

    @property
    def provider_name(self) -> str:
        return "github_issues"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    def _get_repo_path(
        self, owner: Optional[str] = None, repo: Optional[str] = None
    ) -> str:
        """Get repository path (owner/repo)."""
        owner = owner or self.default_owner
        repo = repo or self.default_repo
        if not owner or not repo:
            raise ValueError("Repository owner and name are required")
        return f"{owner}/{repo}"

    # =========================================================================
    # CONVERSION HELPERS
    # =========================================================================

    def _parse_assignee(self, user: Any) -> Assignee:
        """Parse GitHub user to Assignee (supports dict or GitHubUser)."""
        if hasattr(user, "login"):
            # GitHubUser dataclass
            return Assignee(
                id=str(user.id),
                name=user.login,
                email=None,
                avatar_url=user.avatar_url,
            )
        # Dict format
        return Assignee(
            id=str(user.get("id", "")),
            name=user.get("name") or user.get("login", ""),
            email=user.get("email"),
            avatar_url=user.get("avatar_url"),
        )

    def _parse_label(self, label: Any) -> IssueLabel:
        """Parse GitHub label (supports dict or GitHubLabel)."""
        if hasattr(label, "name"):
            # GitHubLabel dataclass
            return IssueLabel(
                id=str(label.id),
                name=label.name,
                color=label.color,
                description=label.description,
            )
        # Dict format
        return IssueLabel(
            id=str(label.get("id", "")),
            name=label.get("name", ""),
            color=label.get("color"),
            description=label.get("description"),
        )

    def _map_issue_state(
        self, state: IssueState, state_reason: Optional[str] = None
    ) -> IssueStatus:
        """Map GitHub issue state to standard status."""
        if state == IssueState.OPEN:
            return IssueStatus.TODO
        elif state == IssueState.CLOSED:
            if state_reason == "completed":
                return IssueStatus.DONE
            elif state_reason == "not_planned":
                return IssueStatus.CANCELLED
            return IssueStatus.DONE
        return IssueStatus.TODO

    def _extract_issue_type(self, labels: List[Any]) -> IssueType:
        """Extract issue type from labels."""
        label_names = []
        for l in labels:
            if hasattr(l, "name"):
                label_names.append(l.name.lower())
            else:
                label_names.append(l.get("name", "").lower())

        if "bug" in label_names:
            return IssueType.BUG
        elif "enhancement" in label_names or "feature" in label_names:
            return IssueType.FEATURE
        elif "documentation" in label_names:
            return IssueType.OTHER

        return IssueType.TASK

    def _convert_github_issue(self, issue: Any, repo_path: str) -> Issue:
        """Convert GitHubIssue to standard Issue format."""
        owner, repo = repo_path.split("/")

        assignees = [self._parse_assignee(a) for a in (issue.assignees or [])]
        labels = [self._parse_label(l) for l in (issue.labels or [])]

        return Issue(
            id=str(issue.id),
            title=issue.title,
            project_id=repo_path,
            provider=self.provider_name,
            identifier=f"#{issue.number}",
            description=issue.body,
            status=self._map_issue_state(issue.state, issue.state_reason),
            priority=IssuePriority.MEDIUM,  # GitHub doesn't have native priority
            issue_type=self._extract_issue_type(issue.labels or []),
            assignees=assignees,
            labels=labels,
            parent_id=None,  # GitHub doesn't have native parent-child
            due_date=None,  # Would need to check milestone
            estimate=None,
            url=issue.html_url,
            created_at=issue.created_at,
            updated_at=issue.updated_at,
            closed_at=issue.closed_at,
            metadata={
                "number": issue.number,
                "state_reason": issue.state_reason,
                "comments_count": issue.comments_count,
                "author_login": issue.user.login if issue.user else None,
                "milestone": issue.milestone.title if issue.milestone else None,
                "repo_owner": owner,
                "repo_name": repo,
            },
        )

    def _convert_github_pr(self, pr: Any) -> PullRequest:
        """Convert unified PullRequest to local PullRequest format."""
        # Determine state
        if pr.merged:
            state = PRState.MERGED
        elif pr.state == UnifiedPRState.CLOSED:
            state = PRState.CLOSED
        else:
            state = PRState.OPEN

        # Extract linked issues from body
        linked_issues = []
        body = pr.body or ""
        issue_refs = re.findall(r"(?:fixes|closes|resolves)\s*#(\d+)", body.lower())
        linked_issues = [int(num) for num in issue_refs]

        assignees = [self._parse_assignee(a) for a in (pr.assignees or [])]
        reviewers = [self._parse_assignee(r) for r in (pr.reviewers or [])]
        labels = [self._parse_label(l) for l in (pr.labels or [])]

        # Get repo info from head/base refs
        repo_owner = self.default_owner or ""
        repo_name = self.default_repo or ""

        return PullRequest(
            id=pr.id,
            number=pr.number,
            title=pr.title,
            body=pr.body,
            state=state,
            draft=pr.draft,
            head_ref=pr.head_ref or "",
            head_sha=pr.head_sha or "",
            base_ref=pr.base_ref or "",
            base_sha=pr.base_sha or "",
            repo_owner=repo_owner,
            repo_name=repo_name,
            url=pr.html_url or "",
            html_url=pr.html_url or "",
            diff_url=pr.diff_url or "",
            author_login=pr.user.login if pr.user else None,
            author_name=None,
            assignees=assignees,
            requested_reviewers=reviewers,
            labels=labels,
            additions=pr.additions,
            deletions=pr.deletions,
            changed_files=pr.changed_files,
            commits=pr.commits_count,
            merged=pr.merged,
            mergeable=pr.mergeable,
            mergeable_state=pr.mergeable_state,
            merged_by=pr.merged_by.login if pr.merged_by else None,
            merged_at=pr.merged_at,
            linked_issue_numbers=linked_issues,
            created_at=pr.created_at,
            updated_at=pr.updated_at,
            closed_at=pr.closed_at,
            metadata={},
        )

    def _convert_github_review(self, review: Any) -> PRReview:
        """Convert unified PRReview to local format."""
        return PRReview(
            id=review.id,
            state=ReviewState(review.state.value),
            body=review.body,
            author_name=None,
            author_login=review.user.login if review.user else None,
            commit_id=review.commit_id,
            submitted_at=review.submitted_at,
        )

    def _convert_github_comment(self, comment: Any) -> IssueComment:
        """Convert unified GitHubComment to IssueComment."""
        return IssueComment(
            id=str(comment.id),
            body=comment.body,
            author_name=comment.user.login if comment.user else "Unknown",
            author_email=None,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
            metadata={
                "user_id": comment.user.id if comment.user else None,
                "user_login": comment.user.login if comment.user else None,
            },
        )

    def _convert_github_file(self, file: Any) -> PRFile:
        """Convert unified PRFile to local format."""
        return PRFile(
            filename=file.filename,
            status=file.status,
            additions=file.additions,
            deletions=file.deletions,
            changes=file.changes,
            patch=file.patch,
            previous_filename=file.previous_filename,
            blob_url=file.blob_url,
            raw_url=file.raw_url,
        )

    def _convert_github_review_comment(self, comment: Any) -> PRReviewComment:
        """Convert unified PRReviewComment to local format."""
        return PRReviewComment(
            id=comment.id,
            body=comment.body,
            path=comment.path or "",
            line=comment.line,
            side=comment.side or "RIGHT",
            commit_id=comment.commit_id,
            author_name=None,
            author_login=comment.user.login if comment.user else None,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
            in_reply_to_id=comment.in_reply_to_id,
        )

    # =========================================================================
    # PROJECT OPERATIONS
    # =========================================================================

    async def list_projects(self) -> List[Project]:
        """List accessible repositories."""
        data = await self._github.client.get("/user/repos", params={"per_page": 100})

        return [
            Project(
                id=str(repo["id"]),
                name=repo["full_name"],
                provider=self.provider_name,
                key=repo["name"],
                description=repo.get("description"),
                url=repo.get("html_url"),
                is_archived=repo.get("archived", False),
                created_at=self._github.client._rate_reset,  # dummy
                updated_at=None,
                metadata={
                    "owner": repo.get("owner", {}).get("login"),
                    "private": repo.get("private", False),
                    "fork": repo.get("fork", False),
                    "default_branch": repo.get("default_branch"),
                    "language": repo.get("language"),
                    "open_issues_count": repo.get("open_issues_count", 0),
                },
            )
            for repo in data
        ]

    async def get_project(self, project_id: str) -> Optional[Project]:
        """Get a specific repository."""
        try:
            repo = await self._github.client.get(f"/repos/{project_id}")
            return Project(
                id=str(repo["id"]),
                name=repo["full_name"],
                provider=self.provider_name,
                key=repo["name"],
                description=repo.get("description"),
                url=repo.get("html_url"),
                is_archived=repo.get("archived", False),
                created_at=None,
                updated_at=None,
                metadata={
                    "owner": repo.get("owner", {}).get("login"),
                    "private": repo.get("private", False),
                    "fork": repo.get("fork", False),
                    "default_branch": repo.get("default_branch"),
                },
            )
        except Exception:
            return None

    # =========================================================================
    # ISSUE OPERATIONS
    # =========================================================================

    async def list_issues(
        self,
        filter: Optional[IssueFilter] = None,
        limit: int = 50,
        offset: int = 0,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[Issue]:
        """List issues with optional filtering."""
        repo_path = self._get_repo_path(owner, repo)

        # Build filter parameters
        state = IssueState.OPEN
        labels = None
        assignee = None

        if filter:
            if filter.status:
                states = set()
                for status in filter.status:
                    if status in [IssueStatus.DONE, IssueStatus.CANCELLED]:
                        states.add("closed")
                    else:
                        states.add("open")
                if "closed" in states and "open" in states:
                    state = IssueState.ALL
                elif "closed" in states:
                    state = IssueState.CLOSED

            if filter.assignee_ids:
                assignee = filter.assignee_ids[0]

            if filter.label_ids:
                labels = filter.label_ids

        # Use unified client
        issues = await self._github.issues.list_issues(
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            state=state,
            labels=labels,
            assignee=assignee,
            per_page=min(limit, 100),
        )

        return [self._convert_github_issue(issue, repo_path) for issue in issues]

    async def get_issue(
        self,
        issue_id: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Optional[Issue]:
        """Get a specific issue by number."""
        repo_path = self._get_repo_path(owner, repo)
        try:
            issue = await self._github.issues.get_issue(
                int(issue_id),
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
            )
            return self._convert_github_issue(issue, repo_path)
        except Exception:
            return None

    async def create_issue(
        self,
        request: CreateIssueRequest,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Create a new issue."""
        repo_path = self._get_repo_path(owner, repo)

        issue = await self._github.issues.create_issue(
            title=request.title,
            body=request.description,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            assignees=request.assignee_ids,
            labels=request.label_ids,
        )

        return self._convert_github_issue(issue, repo_path)

    async def update_issue(
        self,
        issue_id: str,
        request: UpdateIssueRequest,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Update an existing issue."""
        repo_path = self._get_repo_path(owner, repo)

        state = None
        state_reason = None
        if request.status is not None:
            if request.status in [IssueStatus.DONE, IssueStatus.CANCELLED]:
                state = IssueState.CLOSED
                state_reason = (
                    "completed" if request.status == IssueStatus.DONE else "not_planned"
                )
            else:
                state = IssueState.OPEN

        issue = await self._github.issues.update_issue(
            int(issue_id),
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            title=request.title,
            body=request.description,
            state=state,
            state_reason=state_reason,
            assignees=request.assignee_ids,
            labels=request.label_ids,
        )

        return self._convert_github_issue(issue, repo_path)

    async def delete_issue(
        self,
        issue_id: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> bool:
        """Close an issue (GitHub doesn't allow deletion via API)."""
        try:
            await self._github.issues.close_issue(
                int(issue_id),
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
            )
            return True
        except Exception:
            return False

    # =========================================================================
    # STATUS OPERATIONS
    # =========================================================================

    async def transition_issue(
        self,
        issue_id: str,
        status: IssueStatus,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Transition an issue to a new status."""
        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(status=status),
            owner,
            repo,
        )

    async def list_available_statuses(
        self,
        project_id: str,
    ) -> List[Dict[str, Any]]:
        """List available statuses (GitHub only has open/closed)."""
        return [
            {"id": "open", "name": "Open", "category": IssueStatus.TODO.value},
            {"id": "closed", "name": "Closed", "category": IssueStatus.DONE.value},
        ]

    # =========================================================================
    # COMMENT OPERATIONS
    # =========================================================================

    async def list_comments(
        self,
        issue_id: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[IssueComment]:
        """List comments on an issue."""
        comments = await self._github.issues.list_comments(
            int(issue_id),
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return [self._convert_github_comment(c) for c in comments]

    async def add_comment(
        self,
        issue_id: str,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> IssueComment:
        """Add a comment to an issue."""
        comment = await self._github.issues.create_comment(
            int(issue_id),
            body,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return self._convert_github_comment(comment)

    # =========================================================================
    # ASSIGNEE OPERATIONS
    # =========================================================================

    async def assign_issue(
        self,
        issue_id: str,
        assignee_ids: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Assign users to an issue."""
        await self._github.issues.add_assignees(
            int(issue_id),
            assignee_ids,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return await self.get_issue(issue_id, owner, repo)

    async def unassign_issue(
        self,
        issue_id: str,
        assignee_ids: Optional[List[str]] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Unassign users from an issue."""
        if assignee_ids:
            await self._github.issues.remove_assignees(
                int(issue_id),
                assignee_ids,
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
            )
        else:
            # Unassign all by setting empty list
            await self._github.issues.update_issue(
                int(issue_id),
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
                assignees=[],
            )

        return await self.get_issue(issue_id, owner, repo)

    async def list_team_members(
        self,
        project_id: Optional[str] = None,
    ) -> List[Assignee]:
        """List collaborators who can be assigned."""
        repo_path = project_id or self._get_repo_path()
        data = await self._github.client.get(
            f"/repos/{repo_path}/collaborators", params={"per_page": 100}
        )
        return [self._parse_assignee(user) for user in data]

    # =========================================================================
    # LABEL OPERATIONS
    # =========================================================================

    async def list_labels(
        self,
        project_id: Optional[str] = None,
    ) -> List[IssueLabel]:
        """List available labels."""
        owner = None
        repo = None
        if project_id:
            parts = project_id.split("/")
            if len(parts) == 2:
                owner, repo = parts

        labels = await self._github.issues.list_labels(
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return [self._parse_label(l) for l in labels]

    async def add_labels(
        self,
        issue_id: str,
        label_ids: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Add labels to an issue."""
        await self._github.issues.add_labels(
            int(issue_id),
            label_ids,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return await self.get_issue(issue_id, owner, repo)

    async def remove_labels(
        self,
        issue_id: str,
        label_ids: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Issue:
        """Remove labels from an issue."""
        for label in label_ids:
            try:
                await self._github.issues.remove_label(
                    int(issue_id),
                    label,
                    owner=owner or self.default_owner,
                    repo=repo or self.default_repo,
                )
            except Exception:
                pass  # Label might not exist
        return await self.get_issue(issue_id, owner, repo)

    # =========================================================================
    # PULL REQUEST OPERATIONS
    # =========================================================================

    async def list_pull_requests(
        self,
        state: str = "open",
        head: Optional[str] = None,
        base: Optional[str] = None,
        sort: str = "created",
        direction: str = "desc",
        limit: int = 30,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[PullRequest]:
        """List pull requests."""
        pr_state = UnifiedPRState(state) if state in ["open", "closed", "all"] else UnifiedPRState.OPEN

        prs = await self._github.pull_requests.list_pull_requests(
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            state=pr_state,
            head=head,
            base=base,
            sort=sort,
            direction=direction,
            per_page=min(limit, 100),
        )

        return [self._convert_github_pr(pr) for pr in prs]

    async def get_pull_request(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Optional[PullRequest]:
        """Get a specific pull request."""
        try:
            pr = await self._github.pull_requests.get_pull_request(
                pr_number,
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
            )
            return self._convert_github_pr(pr)
        except Exception:
            return None

    async def create_pull_request(
        self,
        request: CreatePRRequest,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """Create a new pull request."""
        pr = await self._github.pull_requests.create_pull_request(
            title=request.title,
            head=request.head,
            base=request.base,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            body=request.body,
            draft=request.draft,
            maintainer_can_modify=request.maintainer_can_modify,
        )
        return self._convert_github_pr(pr)

    async def update_pull_request(
        self,
        pr_number: int,
        title: Optional[str] = None,
        body: Optional[str] = None,
        state: Optional[str] = None,
        base: Optional[str] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """Update a pull request."""
        pr_state = None
        if state:
            pr_state = UnifiedPRState(state) if state in ["open", "closed"] else None

        pr = await self._github.pull_requests.update_pull_request(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            title=title,
            body=body,
            state=pr_state,
            base=base,
        )
        return self._convert_github_pr(pr)

    async def get_pull_request_diff(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """Get the diff for a pull request."""
        return await self._github.pull_requests.get_diff(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )

    async def get_pull_request_files(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[PRFile]:
        """Get files changed in a pull request."""
        files = await self._github.pull_requests.list_files(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return [self._convert_github_file(f) for f in files]

    async def get_pull_request_commits(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Get commits in a pull request."""
        return await self._github.pull_requests.list_commits(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )

    # =========================================================================
    # PR REVIEW OPERATIONS
    # =========================================================================

    async def list_reviews(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[PRReview]:
        """List reviews on a pull request."""
        reviews = await self._github.pull_requests.list_reviews(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return [self._convert_github_review(r) for r in reviews]

    async def get_review(
        self,
        pr_number: int,
        review_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Optional[PRReview]:
        """Get a specific review."""
        try:
            review = await self._github.pull_requests.get_review(
                pr_number,
                review_id,
                owner=owner or self.default_owner,
                repo=repo or self.default_repo,
            )
            return self._convert_github_review(review)
        except Exception:
            return None

    async def create_review(
        self,
        pr_number: int,
        request: CreateReviewRequest,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReview:
        """Create a pull request review."""
        # Map local ReviewState to unified
        event = UnifiedReviewState(request.event.value)

        review = await self._github.pull_requests.create_review(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            body=request.body,
            event=event,
            comments=request.comments if request.comments else None,
        )
        return self._convert_github_review(review)

    async def submit_review(
        self,
        pr_number: int,
        review_id: int,
        event: ReviewState,
        body: Optional[str] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReview:
        """Submit a pending review."""
        unified_event = UnifiedReviewState(event.value)

        review = await self._github.pull_requests.submit_review(
            pr_number,
            review_id,
            unified_event,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            body=body,
        )
        return self._convert_github_review(review)

    async def dismiss_review(
        self,
        pr_number: int,
        review_id: int,
        message: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReview:
        """Dismiss a review."""
        review = await self._github.pull_requests.dismiss_review(
            pr_number,
            review_id,
            message,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return self._convert_github_review(review)

    async def list_review_comments(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[PRReviewComment]:
        """List all review comments on a pull request."""
        comments = await self._github.pull_requests.list_review_comments(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return [self._convert_github_review_comment(c) for c in comments]

    async def add_review_comment(
        self,
        pr_number: int,
        body: str,
        path: str,
        line: int,
        commit_id: Optional[str] = None,
        side: str = "RIGHT",
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReviewComment:
        """Add a review comment to a specific line."""
        # Get the latest commit if not specified
        if not commit_id:
            pr = await self.get_pull_request(pr_number, owner, repo)
            if pr:
                commit_id = pr.head_sha

        comment = await self._github.pull_requests.create_review_comment(
            pr_number,
            body=body,
            commit_id=commit_id or "",
            path=path,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            line=line,
            side=side,
        )
        return self._convert_github_review_comment(comment)

    async def reply_to_review_comment(
        self,
        pr_number: int,
        comment_id: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReviewComment:
        """Reply to a review comment."""
        comment = await self._github.pull_requests.reply_to_review_comment(
            pr_number,
            comment_id,
            body,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return self._convert_github_review_comment(comment)

    # =========================================================================
    # MERGE OPERATIONS
    # =========================================================================

    async def merge_pull_request(
        self,
        pr_number: int,
        commit_title: Optional[str] = None,
        commit_message: Optional[str] = None,
        merge_method: MergeMethod = MergeMethod.MERGE,
        sha: Optional[str] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Merge a pull request."""
        unified_method = UnifiedMergeMethod(merge_method.value)

        return await self._github.pull_requests.merge_pull_request(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
            commit_title=commit_title,
            commit_message=commit_message,
            sha=sha,
            merge_method=unified_method,
        )

    async def check_mergeable(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Check if a PR is mergeable."""
        result = await self._github.pull_requests.check_mergeable(
            pr_number,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )

        pr = await self.get_pull_request(pr_number, owner, repo)
        result["draft"] = pr.draft if pr else False

        return result

    # =========================================================================
    # REVIEWER OPERATIONS
    # =========================================================================

    async def request_reviewers(
        self,
        pr_number: int,
        reviewers: Optional[List[str]] = None,
        team_reviewers: Optional[List[str]] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """Request reviewers for a pull request."""
        pr = await self._github.pull_requests.request_reviewers(
            pr_number,
            reviewers=reviewers,
            team_reviewers=team_reviewers,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return self._convert_github_pr(pr)

    async def remove_reviewers(
        self,
        pr_number: int,
        reviewers: Optional[List[str]] = None,
        team_reviewers: Optional[List[str]] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """Remove requested reviewers from a pull request."""
        pr = await self._github.pull_requests.remove_reviewers(
            pr_number,
            reviewers=reviewers,
            team_reviewers=team_reviewers,
            owner=owner or self.default_owner,
            repo=repo or self.default_repo,
        )
        return self._convert_github_pr(pr)

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    def get_capabilities(self) -> Dict[str, bool]:
        """Return provider capabilities."""
        return self.CAPABILITIES.copy()

    async def close(self):
        """Close the HTTP client."""
        await self._github.close()

    async def get_authenticated_user(self) -> Dict[str, Any]:
        """Get the authenticated user's info."""
        return await self._github.get_authenticated_user()

    async def get_rate_limit(self) -> Dict[str, Any]:
        """Get current rate limit status."""
        return await self._github.get_rate_limit()
