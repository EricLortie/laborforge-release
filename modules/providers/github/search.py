"""
GitHub Search Module

Code, commit, issue, and repository search capabilities.
"""

import logging
from typing import Any, Dict, List, Optional

from .client import GitHubClient, GitHubClientMixin
from .types import (
    CodeSearchResult,
    CommitSearchResult,
    GitHubIssue,
    GitHubRepository,
    IssueState,
)

logger = logging.getLogger(__name__)


class GitHubSearchClient(GitHubClientMixin):
    """
    GitHub Search API client.

    Provides code search, commit search, issue search, and repository search.
    """

    def __init__(self, client: GitHubClient):
        """
        Initialize search client.

        Args:
            client: Authenticated GitHubClient instance
        """
        self.client = client

    async def search_code(
        self,
        query: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        path: Optional[str] = None,
        extension: Optional[str] = None,
        language: Optional[str] = None,
        per_page: int = 30,
        page: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for code in repositories.

        Args:
            query: Search query string
            owner: Filter to specific owner (optional)
            repo: Filter to specific repo (optional, requires owner)
            path: Filter to specific path (e.g., "src/")
            extension: Filter by file extension (e.g., "py", "js")
            language: Filter by programming language
            per_page: Results per page (max 100)
            page: Page number

        Returns:
            Dict with total_count and items (list of CodeSearchResult)
        """
        # Build query with qualifiers
        q_parts = [query]

        if owner and repo:
            q_parts.append(f"repo:{owner}/{repo}")
        elif owner:
            q_parts.append(f"user:{owner}")
        elif self.client.default_owner and self.client.default_repo:
            q_parts.append(f"repo:{self.client.default_owner}/{self.client.default_repo}")

        if path:
            q_parts.append(f"path:{path}")
        if extension:
            q_parts.append(f"extension:{extension}")
        if language:
            q_parts.append(f"language:{language}")

        full_query = " ".join(q_parts)

        params = {
            "q": full_query,
            "per_page": min(per_page, 100),
            "page": page,
        }

        # Request with text-match for highlighted results
        data = await self.client.request(
            "GET",
            "/search/code",
            params=params,
            accept="application/vnd.github.text-match+json",
        )

        return {
            "total_count": data.get("total_count", 0),
            "incomplete_results": data.get("incomplete_results", False),
            "items": [CodeSearchResult.from_api(item) for item in data.get("items", [])],
        }

    async def search_commits(
        self,
        query: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        author: Optional[str] = None,
        committer: Optional[str] = None,
        author_date: Optional[str] = None,  # e.g., ">2023-01-01"
        committer_date: Optional[str] = None,
        merge: Optional[bool] = None,
        per_page: int = 30,
        page: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for commits.

        Args:
            query: Search query string (searches commit messages)
            owner: Filter to specific owner
            repo: Filter to specific repo (requires owner)
            author: Filter by author username
            committer: Filter by committer username
            author_date: Filter by author date (e.g., ">2023-01-01")
            committer_date: Filter by committer date
            merge: Filter to merge commits only (True) or exclude (False)
            per_page: Results per page (max 100)
            page: Page number

        Returns:
            Dict with total_count and items (list of CommitSearchResult)
        """
        q_parts = [query]

        if owner and repo:
            q_parts.append(f"repo:{owner}/{repo}")
        elif owner:
            q_parts.append(f"user:{owner}")
        elif self.client.default_owner and self.client.default_repo:
            q_parts.append(f"repo:{self.client.default_owner}/{self.client.default_repo}")

        if author:
            q_parts.append(f"author:{author}")
        if committer:
            q_parts.append(f"committer:{committer}")
        if author_date:
            q_parts.append(f"author-date:{author_date}")
        if committer_date:
            q_parts.append(f"committer-date:{committer_date}")
        if merge is not None:
            q_parts.append(f"merge:{str(merge).lower()}")

        full_query = " ".join(q_parts)

        params = {
            "q": full_query,
            "per_page": min(per_page, 100),
            "page": page,
        }

        data = await self.client.get("/search/commits", params=params)

        return {
            "total_count": data.get("total_count", 0),
            "incomplete_results": data.get("incomplete_results", False),
            "items": [CommitSearchResult.from_api(item) for item in data.get("items", [])],
        }

    async def search_issues(
        self,
        query: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        state: Optional[str] = None,  # "open", "closed"
        issue_type: Optional[str] = None,  # "issue", "pr"
        author: Optional[str] = None,
        assignee: Optional[str] = None,
        mentions: Optional[str] = None,
        label: Optional[str] = None,
        sort: str = "best-match",  # "best-match", "created", "updated", "comments"
        order: str = "desc",
        per_page: int = 30,
        page: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for issues and pull requests.

        Args:
            query: Search query string
            owner: Filter to specific owner
            repo: Filter to specific repo (requires owner)
            state: Filter by state ("open", "closed")
            issue_type: Filter type ("issue" or "pr")
            author: Filter by author username
            assignee: Filter by assignee
            mentions: Filter by mentions
            label: Filter by label
            sort: Sort field
            order: Sort order ("asc" or "desc")
            per_page: Results per page (max 100)
            page: Page number

        Returns:
            Dict with total_count and items (list of GitHubIssue)
        """
        q_parts = [query]

        if owner and repo:
            q_parts.append(f"repo:{owner}/{repo}")
        elif owner:
            q_parts.append(f"user:{owner}")
        elif self.client.default_owner and self.client.default_repo:
            q_parts.append(f"repo:{self.client.default_owner}/{self.client.default_repo}")

        if state:
            q_parts.append(f"state:{state}")
        if issue_type == "issue":
            q_parts.append("type:issue")
        elif issue_type == "pr":
            q_parts.append("type:pr")
        if author:
            q_parts.append(f"author:{author}")
        if assignee:
            q_parts.append(f"assignee:{assignee}")
        if mentions:
            q_parts.append(f"mentions:{mentions}")
        if label:
            q_parts.append(f"label:{label}")

        full_query = " ".join(q_parts)

        params = {
            "q": full_query,
            "sort": sort,
            "order": order,
            "per_page": min(per_page, 100),
            "page": page,
        }

        data = await self.client.get("/search/issues", params=params)

        return {
            "total_count": data.get("total_count", 0),
            "incomplete_results": data.get("incomplete_results", False),
            "items": [GitHubIssue.from_api(item) for item in data.get("items", [])],
        }

    async def search_repositories(
        self,
        query: str,
        owner: Optional[str] = None,
        language: Optional[str] = None,
        topic: Optional[str] = None,
        stars: Optional[str] = None,  # e.g., ">100", "10..50"
        forks: Optional[str] = None,
        size: Optional[str] = None,  # in KB
        created: Optional[str] = None,  # e.g., ">2023-01-01"
        pushed: Optional[str] = None,
        archived: Optional[bool] = None,
        is_public: Optional[bool] = None,
        sort: str = "best-match",  # "best-match", "stars", "forks", "updated"
        order: str = "desc",
        per_page: int = 30,
        page: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for repositories.

        Args:
            query: Search query string
            owner: Filter to specific owner/org
            language: Filter by primary language
            topic: Filter by topic
            stars: Filter by star count (e.g., ">100")
            forks: Filter by fork count
            size: Filter by size in KB
            created: Filter by creation date
            pushed: Filter by last push date
            archived: Filter archived repos
            is_public: Filter by visibility
            sort: Sort field
            order: Sort order
            per_page: Results per page (max 100)
            page: Page number

        Returns:
            Dict with total_count and items (list of GitHubRepository)
        """
        q_parts = [query]

        if owner:
            q_parts.append(f"user:{owner}")
        if language:
            q_parts.append(f"language:{language}")
        if topic:
            q_parts.append(f"topic:{topic}")
        if stars:
            q_parts.append(f"stars:{stars}")
        if forks:
            q_parts.append(f"forks:{forks}")
        if size:
            q_parts.append(f"size:{size}")
        if created:
            q_parts.append(f"created:{created}")
        if pushed:
            q_parts.append(f"pushed:{pushed}")
        if archived is not None:
            q_parts.append(f"archived:{str(archived).lower()}")
        if is_public is not None:
            q_parts.append(f"is:{'public' if is_public else 'private'}")

        full_query = " ".join(q_parts)

        params = {
            "q": full_query,
            "sort": sort,
            "order": order,
            "per_page": min(per_page, 100),
            "page": page,
        }

        data = await self.client.get("/search/repositories", params=params)

        return {
            "total_count": data.get("total_count", 0),
            "incomplete_results": data.get("incomplete_results", False),
            "items": [GitHubRepository.from_api(item) for item in data.get("items", [])],
        }

    async def search_code_in_repo(
        self,
        query: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        path: Optional[str] = None,
        extension: Optional[str] = None,
    ) -> List[CodeSearchResult]:
        """
        Convenience method to search code in a single repository.

        Args:
            query: Search query string
            owner: Repository owner (uses default if not specified)
            repo: Repository name (uses default if not specified)
            path: Filter to specific path
            extension: Filter by file extension

        Returns:
            List of CodeSearchResult
        """
        result = await self.search_code(
            query=query,
            owner=owner or self.client.default_owner,
            repo=repo or self.client.default_repo,
            path=path,
            extension=extension,
            per_page=100,
        )
        return result["items"]
