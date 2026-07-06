"""
GitHub Pull Requests Module

Pull request operations including reviews, comments, and merge functionality.
"""

import logging
from typing import Any, Dict, List, Optional

from .client import GitHubClient, GitHubClientMixin, parse_datetime
from .types import (
    GitHubComment,
    GitHubLabel,
    GitHubUser,
    MergeMethod,
    PRFile,
    PRReview,
    PRReviewComment,
    PRState,
    PullRequest,
    ReviewState,
)

logger = logging.getLogger(__name__)


class GitHubPullRequestsClient(GitHubClientMixin):
    """
    GitHub Pull Requests API client.

    Handles PR CRUD, reviews, review comments, files, and merge operations.
    """

    def __init__(self, client: GitHubClient):
        """
        Initialize pull requests client.

        Args:
            client: Authenticated GitHubClient instance
        """
        self.client = client

    def _parse_user(self, data: Optional[Dict]) -> Optional[GitHubUser]:
        """Parse user data."""
        if not data:
            return None
        return GitHubUser(
            id=data["id"],
            login=data["login"],
            avatar_url=data.get("avatar_url"),
            html_url=data.get("html_url"),
            type=data.get("type", "User"),
        )

    def _parse_label(self, data: Dict) -> GitHubLabel:
        """Parse label data."""
        return GitHubLabel(
            id=data["id"],
            name=data["name"],
            color=data.get("color"),
            description=data.get("description"),
        )

    def _parse_pull_request(self, data: Dict) -> PullRequest:
        """Parse pull request data."""
        return PullRequest(
            id=data["id"],
            number=data["number"],
            title=data["title"],
            body=data.get("body"),
            state=PRState(data["state"]),
            draft=data.get("draft", False),
            user=self._parse_user(data.get("user")),
            head_ref=data.get("head", {}).get("ref"),
            head_sha=data.get("head", {}).get("sha"),
            base_ref=data.get("base", {}).get("ref"),
            base_sha=data.get("base", {}).get("sha"),
            merged=data.get("merged", False),
            mergeable=data.get("mergeable"),
            mergeable_state=data.get("mergeable_state"),
            merged_by=self._parse_user(data.get("merged_by")),
            merged_at=parse_datetime(data.get("merged_at")),
            assignees=[self._parse_user(a) for a in data.get("assignees", []) if a],
            reviewers=[
                self._parse_user(r) for r in data.get("requested_reviewers", []) if r
            ],
            labels=[self._parse_label(l) for l in data.get("labels", [])],
            comments_count=data.get("comments", 0),
            review_comments_count=data.get("review_comments", 0),
            commits_count=data.get("commits", 0),
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changed_files=data.get("changed_files", 0),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            closed_at=parse_datetime(data.get("closed_at")),
            html_url=data.get("html_url"),
            diff_url=data.get("diff_url"),
            patch_url=data.get("patch_url"),
        )

    def _parse_review(self, data: Dict) -> PRReview:
        """Parse review data."""
        return PRReview(
            id=data["id"],
            user=self._parse_user(data.get("user")),
            body=data.get("body"),
            state=ReviewState(data["state"]),
            submitted_at=parse_datetime(data.get("submitted_at")),
            commit_id=data.get("commit_id"),
            html_url=data.get("html_url"),
        )

    def _parse_review_comment(self, data: Dict) -> PRReviewComment:
        """Parse review comment data."""
        return PRReviewComment(
            id=data["id"],
            pull_request_review_id=data.get("pull_request_review_id"),
            diff_hunk=data.get("diff_hunk"),
            path=data.get("path"),
            position=data.get("position"),
            original_position=data.get("original_position"),
            commit_id=data.get("commit_id"),
            original_commit_id=data.get("original_commit_id"),
            user=self._parse_user(data.get("user")),
            body=data.get("body", ""),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            html_url=data.get("html_url"),
            in_reply_to_id=data.get("in_reply_to_id"),
            start_line=data.get("start_line"),
            original_start_line=data.get("original_start_line"),
            line=data.get("line"),
            original_line=data.get("original_line"),
            side=data.get("side"),
            start_side=data.get("start_side"),
        )

    def _parse_file(self, data: Dict) -> PRFile:
        """Parse PR file data."""
        return PRFile(
            sha=data.get("sha"),
            filename=data["filename"],
            status=data.get("status", "modified"),
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changes=data.get("changes", 0),
            patch=data.get("patch"),
            blob_url=data.get("blob_url"),
            raw_url=data.get("raw_url"),
            contents_url=data.get("contents_url"),
            previous_filename=data.get("previous_filename"),
        )

    def _parse_comment(self, data: Dict) -> GitHubComment:
        """Parse general comment data."""
        return GitHubComment(
            id=data["id"],
            body=data.get("body", ""),
            user=self._parse_user(data.get("user")),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            html_url=data.get("html_url"),
        )

    # -------------------------------------------------------------------------
    # Pull Request Operations
    # -------------------------------------------------------------------------

    async def list_pull_requests(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        state: PRState = PRState.OPEN,
        head: Optional[str] = None,
        base: Optional[str] = None,
        sort: str = "created",
        direction: str = "desc",
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[PullRequest]:
        """
        List repository pull requests.

        Args:
            owner: Repository owner
            repo: Repository name
            state: Filter by state (open, closed, all)
            head: Filter by head branch (format: "user:branch")
            base: Filter by base branch name
            sort: Sort by (created, updated, popularity, long-running)
            direction: Sort direction (asc, desc)
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of pull requests
        """
        repo_path = self._repo_path(owner, repo)
        params: Dict[str, Any] = {
            "state": state.value,
            "sort": sort,
            "direction": direction,
        }

        if head:
            params["head"] = head
        if base:
            params["base"] = base

        data = await self.client.paginate(
            f"/repos/{repo_path}/pulls",
            params=params,
            per_page=per_page,
            max_pages=max_pages,
        )

        return [self._parse_pull_request(item) for item in data]

    async def get_pull_request(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """
        Get a specific pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            Pull request details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/pulls/{pr_number}")
        return self._parse_pull_request(data)

    async def create_pull_request(
        self,
        title: str,
        head: str,
        base: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        body: Optional[str] = None,
        draft: bool = False,
        maintainer_can_modify: bool = True,
    ) -> PullRequest:
        """
        Create a pull request.

        Args:
            title: PR title
            head: Branch containing changes
            base: Branch to merge into
            owner: Repository owner
            repo: Repository name
            body: PR description (markdown)
            draft: Create as draft PR
            maintainer_can_modify: Allow maintainer edits

        Returns:
            Created pull request
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {
            "title": title,
            "head": head,
            "base": base,
            "draft": draft,
            "maintainer_can_modify": maintainer_can_modify,
        }

        if body:
            payload["body"] = body

        data = await self.client.post(f"/repos/{repo_path}/pulls", json=payload)
        return self._parse_pull_request(data)

    async def update_pull_request(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        title: Optional[str] = None,
        body: Optional[str] = None,
        state: Optional[PRState] = None,
        base: Optional[str] = None,
        maintainer_can_modify: Optional[bool] = None,
    ) -> PullRequest:
        """
        Update a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            title: New title
            body: New body
            state: New state (open, closed)
            base: New base branch
            maintainer_can_modify: Allow maintainer edits

        Returns:
            Updated pull request
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {}

        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        if state is not None:
            payload["state"] = state.value
        if base is not None:
            payload["base"] = base
        if maintainer_can_modify is not None:
            payload["maintainer_can_modify"] = maintainer_can_modify

        data = await self.client.patch(
            f"/repos/{repo_path}/pulls/{pr_number}", json=payload
        )
        return self._parse_pull_request(data)

    async def close_pull_request(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """
        Close a pull request without merging.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            Closed pull request
        """
        return await self.update_pull_request(
            pr_number, owner=owner, repo=repo, state=PRState.CLOSED
        )

    async def convert_to_draft(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> bool:
        """
        Convert PR to draft (GraphQL API).

        Note: This uses GraphQL as REST API doesn't support this.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            True if successful
        """
        # Get the node ID first
        pr = await self.get_pull_request(pr_number, owner, repo)

        # GraphQL mutation requires the node_id
        # For now, we'll need to fetch it via the REST API
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/pulls/{pr_number}")
        node_id = data.get("node_id")

        if not node_id:
            raise ValueError("Could not get PR node ID")

        mutation = """
        mutation($pullRequestId: ID!) {
          convertPullRequestToDraft(input: {pullRequestId: $pullRequestId}) {
            pullRequest { isDraft }
          }
        }
        """

        await self.client.post(
            "/graphql",
            json={"query": mutation, "variables": {"pullRequestId": node_id}},
        )
        return True

    async def mark_ready_for_review(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> bool:
        """
        Mark draft PR as ready for review (GraphQL API).

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            True if successful
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/pulls/{pr_number}")
        node_id = data.get("node_id")

        if not node_id:
            raise ValueError("Could not get PR node ID")

        mutation = """
        mutation($pullRequestId: ID!) {
          markPullRequestReadyForReview(input: {pullRequestId: $pullRequestId}) {
            pullRequest { isDraft }
          }
        }
        """

        await self.client.post(
            "/graphql",
            json={"query": mutation, "variables": {"pullRequestId": node_id}},
        )
        return True

    # -------------------------------------------------------------------------
    # Merge Operations
    # -------------------------------------------------------------------------

    async def merge_pull_request(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        commit_title: Optional[str] = None,
        commit_message: Optional[str] = None,
        sha: Optional[str] = None,
        merge_method: MergeMethod = MergeMethod.MERGE,
    ) -> Dict[str, Any]:
        """
        Merge a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            commit_title: Commit title (squash/merge only)
            commit_message: Extra commit message
            sha: SHA to verify (must match HEAD)
            merge_method: Merge method (merge, squash, rebase)

        Returns:
            Merge result with sha, merged status
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {
            "merge_method": merge_method.value,
        }

        if commit_title:
            payload["commit_title"] = commit_title
        if commit_message:
            payload["commit_message"] = commit_message
        if sha:
            payload["sha"] = sha

        return await self.client.put(
            f"/repos/{repo_path}/pulls/{pr_number}/merge", json=payload
        )

    async def check_mergeable(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Check if PR is mergeable.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            Dict with mergeable, mergeable_state, and merge_commit_sha
        """
        pr = await self.get_pull_request(pr_number, owner, repo)
        return {
            "mergeable": pr.mergeable,
            "mergeable_state": pr.mergeable_state,
            "merged": pr.merged,
            "state": pr.state.value,
        }

    async def update_branch(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        expected_head_sha: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Update PR branch with base branch.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            expected_head_sha: Expected HEAD SHA for validation

        Returns:
            Update result with message and url
        """
        repo_path = self._repo_path(owner, repo)
        payload = {}
        if expected_head_sha:
            payload["expected_head_sha"] = expected_head_sha

        return await self.client.put(
            f"/repos/{repo_path}/pulls/{pr_number}/update-branch",
            json=payload if payload else None,
        )

    # -------------------------------------------------------------------------
    # Review Operations
    # -------------------------------------------------------------------------

    async def list_reviews(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[PRReview]:
        """
        List reviews on a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of reviews
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.paginate(
            f"/repos/{repo_path}/pulls/{pr_number}/reviews",
            per_page=per_page,
            max_pages=max_pages,
        )
        return [self._parse_review(item) for item in data]

    async def get_review(
        self,
        pr_number: int,
        review_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReview:
        """
        Get a specific review.

        Args:
            pr_number: PR number
            review_id: Review ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Review details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(
            f"/repos/{repo_path}/pulls/{pr_number}/reviews/{review_id}"
        )
        return self._parse_review(data)

    async def create_review(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        body: Optional[str] = None,
        event: ReviewState = ReviewState.PENDING,
        commit_id: Optional[str] = None,
        comments: Optional[List[Dict[str, Any]]] = None,
    ) -> PRReview:
        """
        Create a review.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            body: Review body
            event: Review event (APPROVE, REQUEST_CHANGES, COMMENT, PENDING)
            commit_id: Commit SHA to review
            comments: List of review comments with path, position/line, body

        Returns:
            Created review
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {}

        if body:
            payload["body"] = body
        if event != ReviewState.PENDING:
            payload["event"] = event.value
        if commit_id:
            payload["commit_id"] = commit_id
        if comments:
            payload["comments"] = comments

        data = await self.client.post(
            f"/repos/{repo_path}/pulls/{pr_number}/reviews", json=payload
        )
        return self._parse_review(data)

    async def submit_review(
        self,
        pr_number: int,
        review_id: int,
        event: ReviewState,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        body: Optional[str] = None,
    ) -> PRReview:
        """
        Submit a pending review.

        Args:
            pr_number: PR number
            review_id: Review ID
            event: Submit event (APPROVE, REQUEST_CHANGES, COMMENT)
            owner: Repository owner
            repo: Repository name
            body: Optional body

        Returns:
            Submitted review
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {"event": event.value}

        if body:
            payload["body"] = body

        data = await self.client.post(
            f"/repos/{repo_path}/pulls/{pr_number}/reviews/{review_id}/events",
            json=payload,
        )
        return self._parse_review(data)

    async def dismiss_review(
        self,
        pr_number: int,
        review_id: int,
        message: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReview:
        """
        Dismiss a review.

        Args:
            pr_number: PR number
            review_id: Review ID
            message: Dismissal message
            owner: Repository owner
            repo: Repository name

        Returns:
            Dismissed review
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.put(
            f"/repos/{repo_path}/pulls/{pr_number}/reviews/{review_id}/dismissals",
            json={"message": message},
        )
        return self._parse_review(data)

    # -------------------------------------------------------------------------
    # Review Comment Operations
    # -------------------------------------------------------------------------

    async def list_review_comments(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        sort: str = "created",
        direction: str = "desc",
        since: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[PRReviewComment]:
        """
        List review comments on a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            sort: Sort by (created, updated)
            direction: Sort direction
            since: Only comments after this ISO 8601 timestamp
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of review comments
        """
        repo_path = self._repo_path(owner, repo)
        params: Dict[str, Any] = {
            "sort": sort,
            "direction": direction,
        }

        if since:
            params["since"] = since

        data = await self.client.paginate(
            f"/repos/{repo_path}/pulls/{pr_number}/comments",
            params=params,
            per_page=per_page,
            max_pages=max_pages,
        )
        return [self._parse_review_comment(item) for item in data]

    async def create_review_comment(
        self,
        pr_number: int,
        body: str,
        commit_id: str,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        line: Optional[int] = None,
        side: str = "RIGHT",
        start_line: Optional[int] = None,
        start_side: Optional[str] = None,
        in_reply_to: Optional[int] = None,
    ) -> PRReviewComment:
        """
        Create a review comment.

        Args:
            pr_number: PR number
            body: Comment body
            commit_id: Commit SHA
            path: File path
            owner: Repository owner
            repo: Repository name
            line: Line number in diff (for single-line)
            side: Side of diff (LEFT or RIGHT)
            start_line: Start line (for multi-line)
            start_side: Start side (for multi-line)
            in_reply_to: Reply to comment ID

        Returns:
            Created comment
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {
            "body": body,
            "commit_id": commit_id,
            "path": path,
        }

        if in_reply_to:
            payload["in_reply_to"] = in_reply_to
        else:
            if line:
                payload["line"] = line
                payload["side"] = side
            if start_line:
                payload["start_line"] = start_line
            if start_side:
                payload["start_side"] = start_side

        data = await self.client.post(
            f"/repos/{repo_path}/pulls/{pr_number}/comments", json=payload
        )
        return self._parse_review_comment(data)

    async def reply_to_review_comment(
        self,
        pr_number: int,
        comment_id: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReviewComment:
        """
        Reply to a review comment.

        Args:
            pr_number: PR number
            comment_id: Comment ID to reply to
            body: Reply body
            owner: Repository owner
            repo: Repository name

        Returns:
            Created reply
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.post(
            f"/repos/{repo_path}/pulls/{pr_number}/comments/{comment_id}/replies",
            json={"body": body},
        )
        return self._parse_review_comment(data)

    async def update_review_comment(
        self,
        comment_id: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PRReviewComment:
        """
        Update a review comment.

        Args:
            comment_id: Comment ID
            body: New body
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated comment
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.patch(
            f"/repos/{repo_path}/pulls/comments/{comment_id}",
            json={"body": body},
        )
        return self._parse_review_comment(data)

    async def delete_review_comment(
        self,
        comment_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete a review comment.

        Args:
            comment_id: Comment ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(f"/repos/{repo_path}/pulls/comments/{comment_id}")

    # -------------------------------------------------------------------------
    # Issue Comments on PRs
    # -------------------------------------------------------------------------

    async def list_comments(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        since: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubComment]:
        """
        List issue-style comments on a PR (non-review comments).

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            since: Only comments after this ISO 8601 timestamp
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of comments
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if since:
            params["since"] = since

        data = await self.client.paginate(
            f"/repos/{repo_path}/issues/{pr_number}/comments",
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )
        return [self._parse_comment(item) for item in data]

    async def create_comment(
        self,
        pr_number: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubComment:
        """
        Create an issue-style comment on a PR.

        Args:
            pr_number: PR number
            body: Comment body
            owner: Repository owner
            repo: Repository name

        Returns:
            Created comment
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.post(
            f"/repos/{repo_path}/issues/{pr_number}/comments",
            json={"body": body},
        )
        return self._parse_comment(data)

    # -------------------------------------------------------------------------
    # File Operations
    # -------------------------------------------------------------------------

    async def list_files(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        per_page: int = 100,
        max_pages: Optional[int] = None,
    ) -> List[PRFile]:
        """
        List files changed in a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of changed files with diffs
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.paginate(
            f"/repos/{repo_path}/pulls/{pr_number}/files",
            per_page=per_page,
            max_pages=max_pages,
        )
        return [self._parse_file(item) for item in data]

    async def get_diff(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Get the diff for a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            Unified diff as string
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.request(
            "GET",
            f"/repos/{repo_path}/pulls/{pr_number}",
            accept="application/vnd.github.v3.diff",
            raw_response=True,
        )

    async def get_patch(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Get the patch for a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name

        Returns:
            Patch as string
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.request(
            "GET",
            f"/repos/{repo_path}/pulls/{pr_number}",
            accept="application/vnd.github.v3.patch",
            raw_response=True,
        )

    # -------------------------------------------------------------------------
    # Reviewer Operations
    # -------------------------------------------------------------------------

    async def request_reviewers(
        self,
        pr_number: int,
        reviewers: Optional[List[str]] = None,
        team_reviewers: Optional[List[str]] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """
        Request reviewers for a pull request.

        Args:
            pr_number: PR number
            reviewers: List of user logins
            team_reviewers: List of team slugs
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated pull request
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {}

        if reviewers:
            payload["reviewers"] = reviewers
        if team_reviewers:
            payload["team_reviewers"] = team_reviewers

        data = await self.client.post(
            f"/repos/{repo_path}/pulls/{pr_number}/requested_reviewers",
            json=payload,
        )
        return self._parse_pull_request(data)

    async def remove_reviewers(
        self,
        pr_number: int,
        reviewers: Optional[List[str]] = None,
        team_reviewers: Optional[List[str]] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> PullRequest:
        """
        Remove requested reviewers from a pull request.

        Args:
            pr_number: PR number
            reviewers: List of user logins
            team_reviewers: List of team slugs
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated pull request
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {}

        if reviewers:
            payload["reviewers"] = reviewers
        if team_reviewers:
            payload["team_reviewers"] = team_reviewers

        data = await self.client.delete(
            f"/repos/{repo_path}/pulls/{pr_number}/requested_reviewers",
            json=payload,
        )
        return self._parse_pull_request(data)

    async def list_commits(
        self,
        pr_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        per_page: int = 100,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        List commits in a pull request.

        Args:
            pr_number: PR number
            owner: Repository owner
            repo: Repository name
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of commit objects
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.paginate(
            f"/repos/{repo_path}/pulls/{pr_number}/commits",
            per_page=per_page,
            max_pages=max_pages,
        )
