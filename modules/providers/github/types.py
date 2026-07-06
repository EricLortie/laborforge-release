"""
GitHub API Types

Shared data classes for GitHub API operations across issues, PRs, contents, and actions.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Dict, Any, Optional


# =============================================================================
# COMMON TYPES
# =============================================================================

@dataclass
class GitHubUser:
    """GitHub user representation."""
    id: int
    login: str
    name: Optional[str] = None
    email: Optional[str] = None
    avatar_url: Optional[str] = None
    html_url: Optional[str] = None
    type: str = "User"  # User, Organization, Bot

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubUser":
        return cls(
            id=data.get("id", 0),
            login=data.get("login", ""),
            name=data.get("name"),
            email=data.get("email"),
            avatar_url=data.get("avatar_url"),
            html_url=data.get("html_url"),
            type=data.get("type", "User"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "login": self.login,
            "name": self.name,
            "email": self.email,
            "avatar_url": self.avatar_url,
            "html_url": self.html_url,
            "type": self.type,
        }


@dataclass
class GitHubLabel:
    """GitHub label."""
    id: int
    name: str
    color: Optional[str] = None
    description: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubLabel":
        return cls(
            id=data.get("id", 0),
            name=data.get("name", ""),
            color=data.get("color"),
            description=data.get("description"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "description": self.description,
        }


@dataclass
class GitHubMilestone:
    """GitHub milestone."""
    id: int
    number: int
    title: str
    description: Optional[str] = None
    state: str = "open"
    due_on: Optional[datetime] = None
    open_issues: int = 0
    closed_issues: int = 0
    html_url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubMilestone":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            number=data.get("number", 0),
            title=data.get("title", ""),
            description=data.get("description"),
            state=data.get("state", "open"),
            due_on=parse_datetime(data.get("due_on")),
            open_issues=data.get("open_issues", 0),
            closed_issues=data.get("closed_issues", 0),
            html_url=data.get("html_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            closed_at=parse_datetime(data.get("closed_at")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "title": self.title,
            "description": self.description,
            "state": self.state,
            "due_on": self.due_on.isoformat() if self.due_on else None,
            "open_issues": self.open_issues,
            "closed_issues": self.closed_issues,
            "html_url": self.html_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
        }


@dataclass
class GitHubRepository:
    """GitHub repository."""
    id: int
    name: str
    full_name: str
    owner: Optional["GitHubUser"] = None
    description: Optional[str] = None
    private: bool = False
    fork: bool = False
    archived: bool = False
    default_branch: str = "main"
    html_url: Optional[str] = None
    clone_url: Optional[str] = None
    language: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubRepository":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            name=data.get("name", ""),
            full_name=data.get("full_name", ""),
            owner=GitHubUser.from_api(data["owner"]) if data.get("owner") else None,
            description=data.get("description"),
            private=data.get("private", False),
            fork=data.get("fork", False),
            archived=data.get("archived", False),
            default_branch=data.get("default_branch", "main"),
            html_url=data.get("html_url"),
            clone_url=data.get("clone_url"),
            language=data.get("language"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "full_name": self.full_name,
            "owner": self.owner.to_dict() if self.owner else None,
            "description": self.description,
            "private": self.private,
            "fork": self.fork,
            "archived": self.archived,
            "default_branch": self.default_branch,
            "html_url": self.html_url,
            "clone_url": self.clone_url,
            "language": self.language,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


# =============================================================================
# ISSUE TYPES
# =============================================================================

class IssueState(str, Enum):
    """Issue state."""
    OPEN = "open"
    CLOSED = "closed"


@dataclass
class GitHubIssue:
    """GitHub issue."""
    id: int
    number: int
    title: str
    body: Optional[str]
    state: IssueState
    user: Optional[GitHubUser] = None
    assignees: List[GitHubUser] = field(default_factory=list)
    labels: List[GitHubLabel] = field(default_factory=list)
    milestone: Optional[GitHubMilestone] = None
    locked: bool = False
    comments_count: int = 0
    html_url: Optional[str] = None
    state_reason: Optional[str] = None  # completed, not_planned, reopened
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    closed_by: Optional[GitHubUser] = None
    is_pull_request: bool = False

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubIssue":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            number=data.get("number", 0),
            title=data.get("title", ""),
            body=data.get("body"),
            state=IssueState(data.get("state", "open")),
            user=GitHubUser.from_api(data["user"]) if data.get("user") else None,
            assignees=[GitHubUser.from_api(a) for a in data.get("assignees", [])],
            labels=[GitHubLabel.from_api(l) for l in data.get("labels", [])],
            milestone=GitHubMilestone.from_api(data["milestone"]) if data.get("milestone") else None,
            locked=data.get("locked", False),
            comments_count=data.get("comments", 0),
            html_url=data.get("html_url"),
            state_reason=data.get("state_reason"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            closed_at=parse_datetime(data.get("closed_at")),
            closed_by=GitHubUser.from_api(data["closed_by"]) if data.get("closed_by") else None,
            is_pull_request="pull_request" in data,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "title": self.title,
            "body": self.body,
            "state": self.state.value,
            "user": self.user.to_dict() if self.user else None,
            "assignees": [a.to_dict() for a in self.assignees],
            "labels": [l.to_dict() for l in self.labels],
            "milestone": self.milestone.to_dict() if self.milestone else None,
            "locked": self.locked,
            "comments_count": self.comments_count,
            "html_url": self.html_url,
            "state_reason": self.state_reason,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "closed_by": self.closed_by.to_dict() if self.closed_by else None,
            "is_pull_request": self.is_pull_request,
        }


@dataclass
class GitHubComment:
    """GitHub issue/PR comment."""
    id: int
    body: str
    user: Optional[GitHubUser] = None
    html_url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubComment":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            body=data.get("body", ""),
            user=GitHubUser.from_api(data["user"]) if data.get("user") else None,
            html_url=data.get("html_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "body": self.body,
            "user": self.user.to_dict() if self.user else None,
            "html_url": self.html_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


# =============================================================================
# PULL REQUEST TYPES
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
    status: str  # added, removed, modified, renamed, copied, changed
    additions: int
    deletions: int
    changes: int
    sha: Optional[str] = None
    patch: Optional[str] = None
    previous_filename: Optional[str] = None
    blob_url: Optional[str] = None
    raw_url: Optional[str] = None
    contents_url: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "PRFile":
        return cls(
            filename=data.get("filename", ""),
            status=data.get("status", ""),
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changes=data.get("changes", 0),
            sha=data.get("sha"),
            patch=data.get("patch"),
            previous_filename=data.get("previous_filename"),
            blob_url=data.get("blob_url"),
            raw_url=data.get("raw_url"),
            contents_url=data.get("contents_url"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename": self.filename,
            "status": self.status,
            "additions": self.additions,
            "deletions": self.deletions,
            "changes": self.changes,
            "sha": self.sha,
            "patch": self.patch,
            "previous_filename": self.previous_filename,
            "blob_url": self.blob_url,
            "raw_url": self.raw_url,
            "contents_url": self.contents_url,
        }


@dataclass
class PRReviewComment:
    """Review comment on a pull request (line-level)."""
    id: int
    body: str
    path: Optional[str] = None
    line: Optional[int] = None
    side: Optional[str] = None
    commit_id: Optional[str] = None
    user: Optional[GitHubUser] = None
    in_reply_to_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    pull_request_review_id: Optional[int] = None
    diff_hunk: Optional[str] = None
    position: Optional[int] = None
    original_position: Optional[int] = None
    original_commit_id: Optional[str] = None
    html_url: Optional[str] = None
    start_line: Optional[int] = None
    original_start_line: Optional[int] = None
    original_line: Optional[int] = None
    start_side: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "PRReviewComment":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            body=data.get("body", ""),
            path=data.get("path"),
            line=data.get("line"),
            side=data.get("side"),
            commit_id=data.get("commit_id"),
            user=GitHubUser.from_api(data["user"]) if data.get("user") else None,
            in_reply_to_id=data.get("in_reply_to_id"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            pull_request_review_id=data.get("pull_request_review_id"),
            diff_hunk=data.get("diff_hunk"),
            position=data.get("position"),
            original_position=data.get("original_position"),
            original_commit_id=data.get("original_commit_id"),
            html_url=data.get("html_url"),
            start_line=data.get("start_line"),
            original_start_line=data.get("original_start_line"),
            original_line=data.get("original_line"),
            start_side=data.get("start_side"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "body": self.body,
            "path": self.path,
            "line": self.line,
            "side": self.side,
            "commit_id": self.commit_id,
            "user": self.user.to_dict() if self.user else None,
            "in_reply_to_id": self.in_reply_to_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "pull_request_review_id": self.pull_request_review_id,
            "diff_hunk": self.diff_hunk,
            "position": self.position,
            "original_position": self.original_position,
            "original_commit_id": self.original_commit_id,
            "html_url": self.html_url,
            "start_line": self.start_line,
            "original_start_line": self.original_start_line,
            "original_line": self.original_line,
            "start_side": self.start_side,
        }


@dataclass
class PRReview:
    """Pull request review."""
    id: int
    state: ReviewState
    body: Optional[str] = None
    user: Optional[GitHubUser] = None
    commit_id: Optional[str] = None
    submitted_at: Optional[datetime] = None
    comments: List[PRReviewComment] = field(default_factory=list)
    html_url: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "PRReview":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            state=ReviewState(data.get("state", "COMMENTED")),
            body=data.get("body"),
            user=GitHubUser.from_api(data["user"]) if data.get("user") else None,
            commit_id=data.get("commit_id"),
            submitted_at=parse_datetime(data.get("submitted_at")),
            html_url=data.get("html_url"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "state": self.state.value,
            "body": self.body,
            "user": self.user.to_dict() if self.user else None,
            "commit_id": self.commit_id,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "comments": [c.to_dict() for c in self.comments],
            "html_url": self.html_url,
        }


@dataclass
class PullRequest:
    """Pull request representation."""
    id: int
    number: int
    title: str
    body: Optional[str]
    state: PRState
    draft: bool = False

    # Branch info
    head_ref: Optional[str] = None
    head_sha: Optional[str] = None
    base_ref: Optional[str] = None
    base_sha: Optional[str] = None

    # Repository info
    repo_owner: Optional[str] = None
    repo_name: Optional[str] = None

    # URLs
    html_url: Optional[str] = None
    diff_url: Optional[str] = None
    patch_url: Optional[str] = None

    # Author
    user: Optional[GitHubUser] = None

    # Assignees and reviewers
    assignees: List[GitHubUser] = field(default_factory=list)
    reviewers: List[GitHubUser] = field(default_factory=list)
    requested_reviewers: List[GitHubUser] = field(default_factory=list)
    labels: List[GitHubLabel] = field(default_factory=list)

    # Stats
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    commits: int = 0
    commits_count: int = 0
    comments_count: int = 0
    review_comments_count: int = 0

    # Merge info
    merged: bool = False
    mergeable: Optional[bool] = None
    mergeable_state: Optional[str] = None
    merged_by: Optional[GitHubUser] = None
    merged_at: Optional[datetime] = None

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "PullRequest":
        from modules.providers.github.client import parse_datetime

        head = data.get("head", {})
        base = data.get("base", {})

        # Determine state
        if data.get("merged"):
            state = PRState.MERGED
        elif data.get("state") == "closed":
            state = PRState.CLOSED
        else:
            state = PRState.OPEN

        return cls(
            id=data.get("id", 0),
            number=data.get("number", 0),
            title=data.get("title", ""),
            body=data.get("body"),
            state=state,
            draft=data.get("draft", False),
            head_ref=head.get("ref"),
            head_sha=head.get("sha"),
            base_ref=base.get("ref"),
            base_sha=base.get("sha"),
            repo_owner=base.get("repo", {}).get("owner", {}).get("login"),
            repo_name=base.get("repo", {}).get("name"),
            html_url=data.get("html_url"),
            diff_url=data.get("diff_url"),
            patch_url=data.get("patch_url"),
            user=GitHubUser.from_api(data["user"]) if data.get("user") else None,
            assignees=[GitHubUser.from_api(a) for a in data.get("assignees", [])],
            reviewers=[GitHubUser.from_api(r) for r in data.get("requested_reviewers", [])],
            requested_reviewers=[GitHubUser.from_api(r) for r in data.get("requested_reviewers", [])],
            labels=[GitHubLabel.from_api(l) for l in data.get("labels", [])],
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changed_files=data.get("changed_files", 0),
            commits=data.get("commits", 0),
            commits_count=data.get("commits", 0),
            comments_count=data.get("comments", 0),
            review_comments_count=data.get("review_comments", 0),
            merged=data.get("merged", False),
            mergeable=data.get("mergeable"),
            mergeable_state=data.get("mergeable_state"),
            merged_by=GitHubUser.from_api(data["merged_by"]) if data.get("merged_by") else None,
            merged_at=parse_datetime(data.get("merged_at")),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            closed_at=parse_datetime(data.get("closed_at")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "title": self.title,
            "body": self.body,
            "state": self.state.value,
            "draft": self.draft,
            "head_ref": self.head_ref,
            "head_sha": self.head_sha,
            "base_ref": self.base_ref,
            "base_sha": self.base_sha,
            "repo_owner": self.repo_owner,
            "repo_name": self.repo_name,
            "html_url": self.html_url,
            "diff_url": self.diff_url,
            "patch_url": self.patch_url,
            "user": self.user.to_dict() if self.user else None,
            "assignees": [a.to_dict() for a in self.assignees],
            "reviewers": [r.to_dict() for r in self.reviewers],
            "requested_reviewers": [r.to_dict() for r in self.requested_reviewers],
            "labels": [l.to_dict() for l in self.labels],
            "additions": self.additions,
            "deletions": self.deletions,
            "changed_files": self.changed_files,
            "commits": self.commits,
            "commits_count": self.commits_count,
            "comments_count": self.comments_count,
            "review_comments_count": self.review_comments_count,
            "merged": self.merged,
            "mergeable": self.mergeable,
            "mergeable_state": self.mergeable_state,
            "merged_by": self.merged_by.to_dict() if self.merged_by else None,
            "merged_at": self.merged_at.isoformat() if self.merged_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
        }


# =============================================================================
# CONTENTS (FILE STORAGE) TYPES
# =============================================================================

class ContentType(str, Enum):
    """GitHub content type."""
    FILE = "file"
    DIR = "dir"
    DIRECTORY = "dir"  # Alias for DIR
    SYMLINK = "symlink"
    SUBMODULE = "submodule"


@dataclass
class GitHubContent:
    """GitHub repository content (file or directory)."""
    type: ContentType
    name: str = ""
    path: str = ""
    sha: Optional[str] = None
    size: Optional[int] = None
    content: Optional[str] = None  # Base64 encoded for files
    encoding: Optional[str] = None
    url: Optional[str] = None
    html_url: Optional[str] = None
    git_url: Optional[str] = None
    download_url: Optional[str] = None
    target: Optional[str] = None  # For symlinks
    submodule_git_url: Optional[str] = None  # For submodules

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubContent":
        return cls(
            type=ContentType(data.get("type", "file")),
            name=data.get("name", ""),
            path=data.get("path", ""),
            sha=data.get("sha"),
            size=data.get("size"),
            content=data.get("content"),
            encoding=data.get("encoding"),
            url=data.get("url"),
            html_url=data.get("html_url"),
            git_url=data.get("git_url"),
            download_url=data.get("download_url"),
            target=data.get("target"),
            submodule_git_url=data.get("submodule_git_url"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type.value,
            "name": self.name,
            "path": self.path,
            "sha": self.sha,
            "size": self.size,
            "content": self.content,
            "encoding": self.encoding,
            "url": self.url,
            "html_url": self.html_url,
            "git_url": self.git_url,
            "download_url": self.download_url,
            "target": self.target,
            "submodule_git_url": self.submodule_git_url,
        }

    def get_decoded_content(self) -> Optional[str]:
        """Decode base64 content to string."""
        if self.content and self.encoding == "base64":
            import base64
            return base64.b64decode(self.content).decode("utf-8")
        return self.content


@dataclass
class GitHubCommit:
    """GitHub commit."""
    sha: str
    message: str = ""
    author: Optional[GitHubUser] = None
    committer: Optional[GitHubUser] = None
    author_name: Optional[str] = None
    author_email: Optional[str] = None
    author_date: Optional[datetime] = None
    committer_name: Optional[str] = None
    committer_email: Optional[str] = None
    committer_date: Optional[datetime] = None
    html_url: Optional[str] = None
    parents: List[str] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubCommit":
        from modules.providers.github.client import parse_datetime
        commit = data.get("commit", {})
        author_info = commit.get("author", {})
        committer_info = commit.get("committer", {})
        return cls(
            sha=data.get("sha", ""),
            message=commit.get("message", ""),
            author=GitHubUser.from_api(data["author"]) if data.get("author") else None,
            committer=GitHubUser.from_api(data["committer"]) if data.get("committer") else None,
            author_name=author_info.get("name"),
            author_email=author_info.get("email"),
            author_date=parse_datetime(author_info.get("date")),
            committer_name=committer_info.get("name"),
            committer_email=committer_info.get("email"),
            committer_date=parse_datetime(committer_info.get("date")),
            html_url=data.get("html_url"),
            parents=[p.get("sha", "") for p in data.get("parents", [])],
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sha": self.sha,
            "message": self.message,
            "author": self.author.to_dict() if self.author else None,
            "committer": self.committer.to_dict() if self.committer else None,
            "author_name": self.author_name,
            "author_email": self.author_email,
            "author_date": self.author_date.isoformat() if self.author_date else None,
            "committer_name": self.committer_name,
            "committer_email": self.committer_email,
            "committer_date": self.committer_date.isoformat() if self.committer_date else None,
            "html_url": self.html_url,
            "parents": self.parents,
        }


# =============================================================================
# ACTIONS (WORKFLOW) TYPES
# =============================================================================

class WorkflowRunStatus(str, Enum):
    """Workflow run status."""
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    WAITING = "waiting"
    REQUESTED = "requested"
    PENDING = "pending"


class WorkflowRunConclusion(str, Enum):
    """Workflow run conclusion."""
    SUCCESS = "success"
    FAILURE = "failure"
    NEUTRAL = "neutral"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"
    ACTION_REQUIRED = "action_required"


@dataclass
class GitHubWorkflow:
    """GitHub Actions workflow."""
    id: int
    name: str
    path: str
    state: str = "active"  # active, disabled, etc.
    html_url: Optional[str] = None
    badge_url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubWorkflow":
        from modules.providers.github.client import parse_datetime
        return cls(
            id=data.get("id", 0),
            name=data.get("name", ""),
            path=data.get("path", ""),
            state=data.get("state", "active"),
            html_url=data.get("html_url"),
            badge_url=data.get("badge_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "path": self.path,
            "state": self.state,
            "html_url": self.html_url,
            "badge_url": self.badge_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


@dataclass
class GitHubWorkflowRun:
    """GitHub Actions workflow run."""
    id: int
    name: Optional[str] = None
    workflow_id: Optional[int] = None
    status: Optional[WorkflowRunStatus] = None
    conclusion: Optional[WorkflowRunConclusion] = None
    head_branch: Optional[str] = None
    head_sha: Optional[str] = None
    run_number: int = 0
    event: Optional[str] = None  # push, pull_request, workflow_dispatch, etc.
    html_url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    run_started_at: Optional[datetime] = None
    jobs_url: Optional[str] = None
    logs_url: Optional[str] = None
    artifacts_url: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "GitHubWorkflowRun":
        from modules.providers.github.client import parse_datetime
        status = data.get("status")
        conclusion = data.get("conclusion")
        return cls(
            id=data.get("id", 0),
            name=data.get("name"),
            workflow_id=data.get("workflow_id"),
            status=WorkflowRunStatus(status) if status else None,
            conclusion=WorkflowRunConclusion(conclusion) if conclusion else None,
            head_branch=data.get("head_branch"),
            head_sha=data.get("head_sha"),
            run_number=data.get("run_number", 0),
            event=data.get("event"),
            html_url=data.get("html_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            run_started_at=parse_datetime(data.get("run_started_at")),
            jobs_url=data.get("jobs_url"),
            logs_url=data.get("logs_url"),
            artifacts_url=data.get("artifacts_url"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "workflow_id": self.workflow_id,
            "status": self.status.value if self.status else None,
            "conclusion": self.conclusion.value if self.conclusion else None,
            "head_branch": self.head_branch,
            "head_sha": self.head_sha,
            "run_number": self.run_number,
            "event": self.event,
            "html_url": self.html_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "run_started_at": self.run_started_at.isoformat() if self.run_started_at else None,
            "jobs_url": self.jobs_url,
            "logs_url": self.logs_url,
            "artifacts_url": self.artifacts_url,
        }


# =============================================================================
# SEARCH TYPES
# =============================================================================

@dataclass
class CodeSearchResult:
    """GitHub code search result."""
    name: str
    path: str
    sha: str
    html_url: Optional[str] = None
    git_url: Optional[str] = None
    repository: Optional[GitHubRepository] = None
    score: float = 0.0
    text_matches: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "CodeSearchResult":
        return cls(
            name=data.get("name", ""),
            path=data.get("path", ""),
            sha=data.get("sha", ""),
            html_url=data.get("html_url"),
            git_url=data.get("git_url"),
            repository=GitHubRepository.from_api(data["repository"]) if data.get("repository") else None,
            score=data.get("score", 0.0),
            text_matches=data.get("text_matches", []),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "sha": self.sha,
            "html_url": self.html_url,
            "git_url": self.git_url,
            "repository": self.repository.to_dict() if self.repository else None,
            "score": self.score,
            "text_matches": self.text_matches,
        }


@dataclass
class CommitSearchResult:
    """GitHub commit search result."""
    sha: str
    commit_message: str
    commit_url: Optional[str] = None
    html_url: Optional[str] = None
    repository: Optional[GitHubRepository] = None
    author: Optional[GitHubUser] = None
    committer: Optional[GitHubUser] = None
    commit_date: Optional[datetime] = None
    score: float = 0.0

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "CommitSearchResult":
        from modules.providers.github.client import parse_datetime
        commit = data.get("commit", {})
        return cls(
            sha=data.get("sha", ""),
            commit_message=commit.get("message", ""),
            commit_url=commit.get("url"),
            html_url=data.get("html_url"),
            repository=GitHubRepository.from_api(data["repository"]) if data.get("repository") else None,
            author=GitHubUser.from_api(data["author"]) if data.get("author") else None,
            committer=GitHubUser.from_api(data["committer"]) if data.get("committer") else None,
            commit_date=parse_datetime(commit.get("author", {}).get("date")),
            score=data.get("score", 0.0),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sha": self.sha,
            "commit_message": self.commit_message,
            "commit_url": self.commit_url,
            "html_url": self.html_url,
            "repository": self.repository.to_dict() if self.repository else None,
            "author": self.author.to_dict() if self.author else None,
            "committer": self.committer.to_dict() if self.committer else None,
            "commit_date": self.commit_date.isoformat() if self.commit_date else None,
            "score": self.score,
        }


@dataclass
class Comparison:
    """GitHub commit comparison result."""
    base_commit: Optional[GitHubCommit] = None
    merge_base_commit: Optional[GitHubCommit] = None
    status: str = ""  # ahead, behind, identical, diverged
    ahead_by: int = 0
    behind_by: int = 0
    total_commits: int = 0
    commits: List[GitHubCommit] = field(default_factory=list)
    files: List["PRFile"] = field(default_factory=list)
    html_url: Optional[str] = None
    permalink_url: Optional[str] = None
    diff_url: Optional[str] = None
    patch_url: Optional[str] = None

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "Comparison":
        return cls(
            base_commit=GitHubCommit.from_api(data["base_commit"]) if data.get("base_commit") else None,
            merge_base_commit=GitHubCommit.from_api(data["merge_base_commit"]) if data.get("merge_base_commit") else None,
            status=data.get("status", ""),
            ahead_by=data.get("ahead_by", 0),
            behind_by=data.get("behind_by", 0),
            total_commits=data.get("total_commits", 0),
            commits=[GitHubCommit.from_api(c) for c in data.get("commits", [])],
            files=[PRFile.from_api(f) for f in data.get("files", [])],
            html_url=data.get("html_url"),
            permalink_url=data.get("permalink_url"),
            diff_url=data.get("diff_url"),
            patch_url=data.get("patch_url"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "base_commit": self.base_commit.to_dict() if self.base_commit else None,
            "merge_base_commit": self.merge_base_commit.to_dict() if self.merge_base_commit else None,
            "status": self.status,
            "ahead_by": self.ahead_by,
            "behind_by": self.behind_by,
            "total_commits": self.total_commits,
            "commits": [c.to_dict() for c in self.commits],
            "files": [f.to_dict() for f in self.files],
            "html_url": self.html_url,
            "permalink_url": self.permalink_url,
            "diff_url": self.diff_url,
            "patch_url": self.patch_url,
        }
