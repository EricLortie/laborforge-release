"""
Shared GraphQL Client Mixin for Campaign Providers

Provides common GraphQL utilities for GitHub and Linear providers.
"""

import logging
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)


class GraphQLClientMixin:
    """
    Shared GraphQL client mixin for GraphQL API providers.

    Provides common functionality for making GraphQL requests,
    handling cursor-based pagination, and managing errors.

    Requires:
        - self.access_token: OAuth access token
        - self.graphql_endpoint: GraphQL API endpoint URL
    """

    _graphql_client: Optional[httpx.AsyncClient] = None

    @property
    def graphql_client(self) -> httpx.AsyncClient:
        """Get or create GraphQL client with auth headers."""
        if self._graphql_client is None:
            self._graphql_client = httpx.AsyncClient(
                headers=self._get_graphql_headers(),
                timeout=30.0,
            )
        return self._graphql_client

    def _get_graphql_headers(self) -> Dict[str, str]:
        """
        Get authorization headers for GraphQL requests.

        Override in subclasses for different auth schemes.
        """
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    async def _graphql(
        self,
        query: str,
        variables: Optional[Dict[str, Any]] = None,
        operation_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute a GraphQL query or mutation.

        Args:
            query: GraphQL query or mutation string
            variables: Query variables
            operation_name: Optional operation name

        Returns:
            The 'data' portion of the GraphQL response

        Raises:
            Exception: For GraphQL errors or HTTP errors
        """
        try:
            payload = {
                "query": query,
                "variables": variables or {},
            }
            if operation_name:
                payload["operationName"] = operation_name

            response = await self.graphql_client.post(
                self.graphql_endpoint,
                json=payload,
            )
            response.raise_for_status()

            result = response.json()

            # Check for GraphQL errors
            if "errors" in result:
                errors = result["errors"]
                error_messages = [e.get("message", str(e)) for e in errors]
                logger.error(f"GraphQL errors: {error_messages}")
                raise Exception(f"GraphQL error: {error_messages[0]}")

            return result.get("data", {})

        except httpx.HTTPStatusError as e:
            logger.error(
                f"GraphQL HTTP error {e.response.status_code}: "
                f"{e.response.text[:500]}"
            )
            raise
        except Exception as e:
            logger.error(f"GraphQL request failed: {e}")
            raise

    async def _graphql_paginate(
        self,
        query: str,
        data_path: List[str],
        variables: Optional[Dict[str, Any]] = None,
        cursor_var: str = "after",
        first_var: str = "first",
        page_size: int = 50,
        max_pages: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Paginate through GraphQL connection results.

        Handles standard Relay-style pagination with nodes and pageInfo.

        Args:
            query: GraphQL query with pagination variables
            data_path: Path to the connection in response
                      (e.g., ["organization", "projectsV2"])
            variables: Base query variables
            cursor_var: Name of the cursor variable
            first_var: Name of the "first" (limit) variable
            page_size: Number of items per page
            max_pages: Maximum pages to fetch (safety limit)

        Returns:
            List of all nodes across pages
        """
        variables = variables or {}
        variables[first_var] = page_size

        all_nodes = []
        cursor = None

        for _ in range(max_pages):
            if cursor:
                variables[cursor_var] = cursor
            else:
                # Remove cursor var for first request
                variables.pop(cursor_var, None)

            data = await self._graphql(query, variables)

            # Navigate to connection using data_path
            connection = data
            for key in data_path:
                if not connection:
                    break
                connection = connection.get(key)

            if not connection:
                break

            # Extract nodes
            nodes = connection.get("nodes", [])
            if not nodes:
                # Try "edges" pattern
                edges = connection.get("edges", [])
                nodes = [edge.get("node") for edge in edges if edge.get("node")]

            all_nodes.extend(nodes)

            # Check for next page
            page_info = connection.get("pageInfo", {})
            if not page_info.get("hasNextPage", False):
                break

            cursor = page_info.get("endCursor")
            if not cursor:
                break

        return all_nodes

    async def close(self):
        """Close the GraphQL client."""
        if self._graphql_client:
            await self._graphql_client.aclose()
            self._graphql_client = None


# GraphQL query fragments for common patterns

# GitHub-style fragments
GITHUB_PAGE_INFO_FRAGMENT = """
fragment PageInfoFragment on PageInfo {
    hasNextPage
    hasPreviousPage
    startCursor
    endCursor
}
"""

# Linear-style fragments
LINEAR_PAGE_INFO_FRAGMENT = """
fragment PageInfoFragment on PageInfo {
    hasNextPage
    endCursor
}
"""
