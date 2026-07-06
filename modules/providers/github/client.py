"""
GitHub API Client

Unified HTTP client for GitHub API with authentication, rate limiting,
and common request handling. Used by all GitHub modules.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

import httpx

logger = logging.getLogger(__name__)


def parse_datetime(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse GitHub's ISO 8601 datetime format."""
    if not dt_str:
        return None
    return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))


class GitHubAPIError(Exception):
    """GitHub API error with response details."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        response_body: Optional[str] = None,
        documentation_url: Optional[str] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body
        self.documentation_url = documentation_url


class GitHubRateLimitError(GitHubAPIError):
    """Rate limit exceeded error."""

    def __init__(
        self,
        message: str,
        reset_at: Optional[datetime] = None,
        remaining: int = 0,
        limit: int = 0,
    ):
        super().__init__(message, status_code=403)
        self.reset_at = reset_at
        self.remaining = remaining
        self.limit = limit


class GitHubClient:
    """
    Unified GitHub API client.

    Handles authentication, rate limiting, pagination, and common HTTP patterns.
    All GitHub modules (issues, PRs, contents, actions) use this client.
    """

    API_URL = "https://api.github.com"
    API_VERSION = "2022-11-28"

    def __init__(
        self,
        access_token: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
    ):
        """
        Initialize GitHub client.

        Args:
            access_token: GitHub personal access token or OAuth token
            owner: Default repository owner
            repo: Default repository name
            base_url: Custom API URL (for GitHub Enterprise)
            timeout: Request timeout in seconds
        """
        self.access_token = access_token
        self.default_owner = owner
        self.default_repo = repo
        self.base_url = base_url or self.API_URL
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

        # Rate limit tracking
        self._rate_limit: Optional[int] = None
        self._rate_remaining: Optional[int] = None
        self._rate_reset: Optional[datetime] = None

    @property
    def client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with auth headers."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": self.API_VERSION,
                    "User-Agent": "LaborForge-GitHub-Provider/1.0",
                },
                timeout=self.timeout,
            )
        return self._client

    def get_repo_path(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """Get repository path (owner/repo)."""
        owner = owner or self.default_owner
        repo = repo or self.default_repo
        if not owner or not repo:
            raise ValueError("Repository owner and name are required")
        return f"{owner}/{repo}"

    def _update_rate_limits(self, response: httpx.Response) -> None:
        """Update rate limit tracking from response headers."""
        if "X-RateLimit-Limit" in response.headers:
            self._rate_limit = int(response.headers["X-RateLimit-Limit"])
        if "X-RateLimit-Remaining" in response.headers:
            self._rate_remaining = int(response.headers["X-RateLimit-Remaining"])
        if "X-RateLimit-Reset" in response.headers:
            reset_timestamp = int(response.headers["X-RateLimit-Reset"])
            self._rate_reset = datetime.fromtimestamp(reset_timestamp, tz=timezone.utc)

    async def request(
        self,
        method: str,
        endpoint: str,
        json: Optional[Dict] = None,
        params: Optional[Dict] = None,
        accept: Optional[str] = None,
        raw_response: bool = False,
    ) -> Any:
        """
        Make an API request.

        Args:
            method: HTTP method (GET, POST, PATCH, PUT, DELETE)
            endpoint: API endpoint (e.g., "/repos/owner/repo/issues")
            json: JSON body for POST/PATCH/PUT
            params: Query parameters
            accept: Custom Accept header
            raw_response: Return raw response text instead of JSON

        Returns:
            Parsed JSON response or raw text

        Raises:
            GitHubAPIError: On API errors
            GitHubRateLimitError: On rate limit exceeded
        """
        url = f"{self.base_url}{endpoint}"
        headers = {}
        if accept:
            headers["Accept"] = accept

        try:
            response = await self.client.request(
                method,
                url,
                json=json,
                params=params,
                headers=headers if headers else None,
            )

            # Update rate limit tracking
            self._update_rate_limits(response)

            # Handle rate limiting
            if response.status_code == 403:
                if self._rate_remaining == 0:
                    raise GitHubRateLimitError(
                        f"Rate limit exceeded. Resets at {self._rate_reset}",
                        reset_at=self._rate_reset,
                        remaining=0,
                        limit=self._rate_limit or 0,
                    )

            # Handle errors
            if response.status_code >= 400:
                error_data = {}
                try:
                    error_data = response.json()
                except Exception:
                    pass

                message = error_data.get("message", response.text)
                raise GitHubAPIError(
                    f"GitHub API error ({response.status_code}): {message}",
                    status_code=response.status_code,
                    response_body=response.text,
                    documentation_url=error_data.get("documentation_url"),
                )

            # Handle 204 No Content
            if response.status_code == 204:
                return None

            # Return raw response if requested
            if raw_response:
                return response.text

            return response.json()

        except httpx.HTTPStatusError as e:
            logger.error(f"GitHub API HTTP error: {e.response.status_code} - {e.response.text}")
            raise GitHubAPIError(
                f"GitHub API error: {e.response.status_code}",
                status_code=e.response.status_code,
                response_body=e.response.text,
            )
        except httpx.RequestError as e:
            logger.error(f"GitHub API request failed: {e}")
            raise GitHubAPIError(f"GitHub API request failed: {e}")

    async def get(
        self,
        endpoint: str,
        params: Optional[Dict] = None,
        accept: Optional[str] = None,
    ) -> Any:
        """Make a GET request."""
        return await self.request("GET", endpoint, params=params, accept=accept)

    async def post(
        self,
        endpoint: str,
        json: Optional[Dict] = None,
        params: Optional[Dict] = None,
    ) -> Any:
        """Make a POST request."""
        return await self.request("POST", endpoint, json=json, params=params)

    async def patch(
        self,
        endpoint: str,
        json: Optional[Dict] = None,
    ) -> Any:
        """Make a PATCH request."""
        return await self.request("PATCH", endpoint, json=json)

    async def put(
        self,
        endpoint: str,
        json: Optional[Dict] = None,
    ) -> Any:
        """Make a PUT request."""
        return await self.request("PUT", endpoint, json=json)

    async def delete(
        self,
        endpoint: str,
        json: Optional[Dict] = None,
    ) -> Any:
        """Make a DELETE request."""
        return await self.request("DELETE", endpoint, json=json)

    async def paginate(
        self,
        endpoint: str,
        params: Optional[Dict] = None,
        per_page: int = 100,
        max_pages: Optional[int] = None,
        items_key: Optional[str] = None,
    ) -> list:
        """
        Paginate through all results.

        Args:
            endpoint: API endpoint
            params: Query parameters
            per_page: Results per page (max 100)
            max_pages: Maximum pages to fetch (None for all)
            items_key: Key to extract items from response (auto-detects if None)

        Returns:
            List of all items across pages
        """
        params = params or {}
        params["per_page"] = min(per_page, 100)
        params["page"] = 1

        all_items = []
        pages_fetched = 0

        while True:
            data = await self.get(endpoint, params=params)

            if isinstance(data, list):
                all_items.extend(data)
                if len(data) < per_page:
                    break
            else:
                # Extract items from response dict
                items = []
                if items_key:
                    items = data.get(items_key, [])
                else:
                    # Auto-detect common keys
                    for key in ["items", "workflows", "workflow_runs", "jobs", "artifacts"]:
                        if key in data:
                            items = data[key]
                            break
                all_items.extend(items)
                if len(items) < per_page:
                    break

            pages_fetched += 1
            if max_pages and pages_fetched >= max_pages:
                break

            params["page"] += 1

        return all_items

    async def get_rate_limit(self) -> Dict[str, Any]:
        """Get current rate limit status."""
        data = await self.get("/rate_limit")
        return data

    async def get_authenticated_user(self) -> Dict[str, Any]:
        """Get the authenticated user's info."""
        return await self.get("/user")

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None

    @property
    def rate_limit_remaining(self) -> Optional[int]:
        """Get remaining rate limit."""
        return self._rate_remaining

    @property
    def rate_limit_reset(self) -> Optional[datetime]:
        """Get rate limit reset time."""
        return self._rate_reset


class GitHubClientMixin:
    """
    Mixin for classes that use GitHubClient.

    Provides common repository path handling and client access.
    """

    client: GitHubClient

    def _repo_path(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """Get repository path."""
        return self.client.get_repo_path(owner, repo)
