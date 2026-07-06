"""
Shared HTTP Client Mixin for Campaign Providers

Provides common HTTP utilities for REST API providers (Jira, Asana).
"""

import logging
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)


class AsyncHTTPClientMixin:
    """
    Shared HTTP client mixin for REST API providers.

    Provides common functionality for making HTTP requests,
    handling pagination, and managing errors.

    Requires:
        - self.access_token: OAuth access token
        - self.base_url: Base URL for API calls
    """

    _http_client: Optional[httpx.AsyncClient] = None

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with auth headers."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                headers=self._get_auth_headers(),
                timeout=30.0,
            )
        return self._http_client

    def _get_auth_headers(self) -> Dict[str, str]:
        """
        Get authorization headers for HTTP requests.

        Override in subclasses for different auth schemes.
        """
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Make an HTTP request with error handling.

        Args:
            method: HTTP method (GET, POST, PUT, DELETE, PATCH)
            url: Full URL or path (will be joined with base_url if relative)
            params: Query parameters
            json: JSON body for POST/PUT/PATCH
            headers: Additional headers

        Returns:
            Parsed JSON response

        Raises:
            httpx.HTTPStatusError: For 4xx/5xx responses
            Exception: For other errors
        """
        # Handle relative URLs
        if not url.startswith("http"):
            url = f"{self.base_url}{url}"

        try:
            response = await self.http_client.request(
                method=method,
                url=url,
                params=params,
                json=json,
                headers=headers,
            )
            response.raise_for_status()

            # Handle empty responses
            if response.status_code == 204:
                return {}

            return response.json()

        except httpx.HTTPStatusError as e:
            logger.error(
                f"HTTP error {e.response.status_code} for {method} {url}: "
                f"{e.response.text[:500]}"
            )
            raise
        except Exception as e:
            logger.error(f"Request failed for {method} {url}: {e}")
            raise

    async def _get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make a GET request."""
        return await self._request("GET", url, params=params)

    async def _post(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make a POST request."""
        return await self._request("POST", url, json=json, params=params)

    async def _put(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make a PUT request."""
        return await self._request("PUT", url, json=json)

    async def _patch(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make a PATCH request."""
        return await self._request("PATCH", url, json=json)

    async def _delete(self, url: str) -> Dict[str, Any]:
        """Make a DELETE request."""
        return await self._request("DELETE", url)

    async def _paginate(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        data_key: str = "values",
        limit_key: str = "maxResults",
        offset_key: str = "startAt",
        limit: int = 50,
        max_pages: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Paginate through API results.

        Args:
            url: API endpoint URL
            params: Base query parameters
            data_key: Key containing the array of results in response
            limit_key: Query param name for page size
            offset_key: Query param name for offset
            limit: Number of results per page
            max_pages: Maximum pages to fetch (safety limit)

        Returns:
            List of all results across pages
        """
        params = params or {}
        params[limit_key] = limit

        all_results = []
        offset = 0

        for _ in range(max_pages):
            params[offset_key] = offset

            response = await self._get(url, params=params)

            # Extract results
            results = response.get(data_key, [])
            if not results:
                break

            all_results.extend(results)

            # Check if there are more pages
            total = response.get("total", len(all_results))
            if offset + len(results) >= total:
                break

            offset += limit

        return all_results

    async def _paginate_cursor(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        data_key: str = "data",
        cursor_key: str = "next_page",
        cursor_param: str = "offset",
        limit: int = 50,
        max_pages: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Paginate using cursor-based pagination.

        Some APIs (like Asana) use cursor/offset tokens instead of numeric offsets.

        Args:
            url: API endpoint URL
            params: Base query parameters
            data_key: Key containing the array of results
            cursor_key: Response key containing next page cursor
            cursor_param: Query param name for cursor
            limit: Number of results per page
            max_pages: Maximum pages to fetch (safety limit)

        Returns:
            List of all results across pages
        """
        params = params or {}
        params["limit"] = limit

        all_results = []

        for _ in range(max_pages):
            response = await self._get(url, params=params)

            # Extract results
            results = response.get(data_key, [])
            all_results.extend(results)

            # Check for next page
            next_page = response.get(cursor_key)
            if not next_page:
                break

            # Handle different cursor formats
            if isinstance(next_page, dict):
                cursor = next_page.get("offset")
            else:
                cursor = next_page

            if not cursor:
                break

            params[cursor_param] = cursor

        return all_results

    async def close(self):
        """Close the HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
