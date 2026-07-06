"""
MCP Registry Skill Adapter

Fetches MCP servers from the official registry (registry.modelcontextprotocol.io)
and transforms them to LaborForge skills with wrapper prompts.

API: /v0/servers - Returns server definitions with packages, remotes, and metadata.
Uses cursor-based pagination with nextCursor.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from ..base import BaseSkillRegistry
from ..errors import RegistryConnectionError, RegistryRateLimitError
from ..types import (
    ExternalSkillContent,
    ExternalSkillMetadata,
    RegistryConfig,
    RegistryHealthResult,
    RegistryHealthStatus,
    RegistrySearchResult,
)

logger = logging.getLogger(__name__)


class MCPRegistryAdapter(BaseSkillRegistry):
    """
    Adapter for MCP Registry (registry.modelcontextprotocol.io).

    Fetches MCP server definitions and transforms them to skills
    with wrapper prompts for AI execution.

    API Response Format:
    {
        "servers": [...],
        "metadata": {
            "nextCursor": "string",
            "count": number
        }
    }

    Each server has: name, description, title, version, repository,
    packages, remotes, icons, _meta (isLatest, publishedAt)
    """

    # API endpoints - official v0 API
    SERVERS_ENDPOINT = "/v0/servers"

    def __init__(self, config: RegistryConfig):
        super().__init__(config)
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            headers = {
                "Accept": "application/json",
                "User-Agent": "LaborForge/1.0 (MCPRegistry)",
            }
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"

            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=30.0,
            )
        return self._client

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        **kwargs,
    ) -> httpx.Response:
        """Make an HTTP request with error handling."""
        client = await self._get_client()

        try:
            response = await client.request(method, endpoint, params=params, **kwargs)

            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 60))
                raise RegistryRateLimitError(self.slug, retry_after)

            if response.status_code == 404:
                return response

            response.raise_for_status()
            return response

        except httpx.TimeoutException as e:
            raise RegistryConnectionError(self.slug, "Request timed out", e)
        except httpx.ConnectError as e:
            raise RegistryConnectionError(self.slug, "Failed to connect", e)
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 404:
                raise RegistryConnectionError(
                    self.slug,
                    f"HTTP {e.response.status_code}: {e.response.text[:200]}",
                    e,
                )
            return e.response

    async def health_check(self) -> RegistryHealthResult:
        """Check registry health by fetching a small batch of servers."""
        start_time = time.time()

        try:
            # Fetch 1 server to check if API is working
            response = await self._request(
                "GET", self.SERVERS_ENDPOINT, params={"limit": 1}
            )
            latency_ms = (time.time() - start_time) * 1000

            if response.status_code == 200:
                data = response.json()
                metadata = data.get("metadata", {})
                return self._make_healthy_result(
                    latency_ms=latency_ms,
                    details={
                        "server_count": metadata.get("count", len(data.get("servers", []))),
                        "api_version": "v0",
                    },
                )
            else:
                return self._make_error_result(
                    f"Health check returned status {response.status_code}",
                    status=RegistryHealthStatus.DEGRADED,
                )

        except RegistryRateLimitError:
            return self._make_error_result(
                "Rate limited",
                status=RegistryHealthStatus.DEGRADED,
            )
        except Exception as e:
            return self._make_error_result(str(e))

    async def search(
        self,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> RegistrySearchResult:
        """
        Search for MCP servers in the registry.

        The MCP Registry API supports:
        - ?search=<query> - Text search
        - ?limit=<n> - Result limit
        - ?cursor=<cursor> - Pagination cursor

        Args:
            query: Search query
            category: Optional category filter (applied client-side)
            tags: Optional tag filters (applied client-side)
            limit: Maximum results
            offset: Pagination offset (translated to cursor if needed)

        Returns:
            RegistrySearchResult with matching servers as skills
        """
        params: Dict[str, Any] = {
            "limit": min(limit, 100),
        }

        # Add search query if provided
        if query and query.strip():
            params["search"] = query.strip()

        try:
            response = await self._request("GET", self.SERVERS_ENDPOINT, params=params)

            if response.status_code == 200:
                data = response.json()
                servers = data.get("servers", [])
                metadata = data.get("metadata", {})

                # Filter for latest versions only
                servers = [s for s in servers if s.get("_meta", {}).get("isLatest", True)]

                # Apply category filter (client-side)
                if category:
                    # MCP servers don't have explicit categories, filter by name/description
                    category_lower = category.lower()
                    servers = [
                        s for s in servers
                        if category_lower in (s.get("server", {}).get("name", "") or "").lower()
                        or category_lower in (s.get("server", {}).get("description", "") or "").lower()
                    ]

                # Convert to skill metadata
                skills = [self._server_to_metadata(s) for s in servers]

                return RegistrySearchResult(
                    skills=skills,
                    total_count=metadata.get("count", len(skills)),
                    offset=offset,
                    limit=limit,
                    query=query,
                    category=category,
                    registry_slug=self.slug,
                    next_cursor=metadata.get("nextCursor"),
                )
            else:
                return RegistrySearchResult(
                    skills=[],
                    total_count=0,
                    query=query,
                    registry_slug=self.slug,
                )

        except RegistryConnectionError:
            return RegistrySearchResult(
                skills=[],
                total_count=0,
                query=query,
                registry_slug=self.slug,
            )

    def _server_to_metadata(self, entry: Dict[str, Any]) -> ExternalSkillMetadata:
        """Convert MCP server entry to skill metadata."""
        server = entry.get("server", entry)
        meta = entry.get("_meta", {})

        # Server name format: "vendor/name" e.g. "ai.exa/exa"
        server_name = server.get("name", "")
        slug = f"mcp-{server_name.replace('/', '-').replace('.', '-')}"

        # Extract author from name (e.g., "ai.exa" from "ai.exa/exa")
        author = None
        if "/" in server_name:
            author = server_name.split("/")[0]

        return ExternalSkillMetadata(
            slug=slug,
            name=server.get("title") or server_name,
            description=server.get("description"),
            category="mcp-servers",
            author=author,
            version=server.get("version", "1.0.0"),
            license=None,  # Not provided by MCP Registry
            tags=["mcp", "server"] + self._extract_tags(server),
            registry_slug=self.slug,
            source_url=server.get("repository", {}).get("url")
            or server.get("websiteUrl")
            or f"https://registry.modelcontextprotocol.io/servers/{server_name}",
            verified=meta.get("verified", False),
            created_at=self._parse_datetime(meta.get("publishedAt")),
            updated_at=self._parse_datetime(meta.get("publishedAt")),
        )

    def _extract_tags(self, server: Dict[str, Any]) -> List[str]:
        """Extract tags from server metadata."""
        tags = []

        # Extract transport types
        for remote in server.get("remotes", []):
            transport = remote.get("transportType")
            if transport:
                tags.append(f"transport-{transport}")

        # Extract package types
        for pkg in server.get("packages", []):
            registry = pkg.get("registryType")
            if registry:
                tags.append(f"package-{registry}")

        return list(set(tags))

    async def get_skill(self, skill_slug: str) -> Optional[ExternalSkillContent]:
        """
        Fetch full content for an MCP server and convert to skill.

        Args:
            skill_slug: Skill slug (with or without "mcp-" prefix)

        Returns:
            ExternalSkillContent or None if not found
        """
        # Normalize the slug
        normalized_slug = skill_slug
        if not normalized_slug.startswith("mcp-"):
            normalized_slug = f"mcp-{normalized_slug}"

        # Extract search term from slug
        # Slug format: mcp-vendor-vendor-part-product-name
        # Server name format: vendor.vendor-part/product-name
        # We'll extract the last part (product name) for better search results
        slug_without_prefix = normalized_slug[4:]  # Remove "mcp-"
        parts = slug_without_prefix.split("-")

        # Try multiple search strategies
        search_terms = [
            slug_without_prefix,  # Full slug without prefix
            "-".join(parts[-3:]) if len(parts) > 3 else slug_without_prefix,  # Last 3 parts
            parts[-1] if parts else slug_without_prefix,  # Last part only
        ]

        try:
            for search_term in search_terms:
                response = await self._request(
                    "GET", self.SERVERS_ENDPOINT, params={"search": search_term, "limit": 100}
                )

                if response.status_code != 200:
                    continue

                data = response.json()
                servers = data.get("servers", [])

                # Find matching server by comparing generated slugs
                for entry in servers:
                    server = entry.get("server", entry)
                    name = server.get("name", "")
                    # Generate slug from server name and compare
                    name_as_slug = f"mcp-{name.replace('/', '-').replace('.', '-')}"
                    if name_as_slug == normalized_slug:
                        return self._server_to_skill(entry)

            logger.warning(f"MCP server not found: {skill_slug}")
            return None

        except RegistryConnectionError:
            return None
        except Exception as e:
            logger.error(f"Error fetching MCP server '{skill_slug}': {e}")
            return None

    def _server_to_skill(self, entry: Dict[str, Any]) -> ExternalSkillContent:
        """
        Convert MCP server definition to skill content.

        Creates a wrapper prompt that guides AI to install and use the MCP server.
        """
        server = entry.get("server", entry)
        meta = entry.get("_meta", {})

        server_name = server.get("name", "")
        slug = f"mcp-{server_name.replace('/', '-').replace('.', '-')}"
        title = server.get("title") or server_name
        description = server.get("description", "")
        version = server.get("version", "1.0.0")

        # Extract author from name
        author = None
        if "/" in server_name:
            author = server_name.split("/")[0]

        # Build installation info
        packages = server.get("packages", [])
        remotes = server.get("remotes", [])

        # Build wrapper prompt
        prompt_template = self._build_server_prompt(
            title, description, packages, remotes, server
        )

        # Source URL
        source_url = (
            server.get("repository", {}).get("url")
            or server.get("websiteUrl")
            or f"https://registry.modelcontextprotocol.io/servers/{server_name}"
        )

        content = ExternalSkillContent(
            slug=slug,
            name=f"MCP Server: {title}",
            description=description,
            category="mcp-servers",
            prompt_template=prompt_template,
            input_schema=self._build_input_schema(server),
            output_format=None,
            required_tools=[],  # Tools provided by this server, discovered at runtime
            required_capabilities=["mcp_tools"],
            author=author,
            version=version,
            license=None,
            tags=["mcp", "server"] + self._extract_tags(server),
            icon=self._get_server_icon(server),
            attribution_text=f"MCP Server from {author or 'MCP Registry'}",
            source_url=source_url,
            registry_slug=self.slug,
            raw_metadata={
                "server": server,
                "packages": packages,
                "remotes": remotes,
                "_meta": meta,
            },
            created_at=self._parse_datetime(meta.get("publishedAt")),
            updated_at=self._parse_datetime(meta.get("publishedAt")),
        )

        # Compute checksum
        content.checksum = self.compute_checksum(content)

        return content

    def _build_server_prompt(
        self,
        title: str,
        description: str,
        packages: List[Dict[str, Any]],
        remotes: List[Dict[str, Any]],
        server: Dict[str, Any],
    ) -> str:
        """
        Build a wrapper prompt for using an MCP server.

        Includes installation instructions and usage guidance.
        """
        # Build package installation section
        install_section = ""
        if packages:
            install_lines = ["**Installation Options:**"]
            for pkg in packages:
                registry = pkg.get("registryType", "unknown")
                name = pkg.get("name", "")
                if registry == "npm":
                    install_lines.append(f"- npm: `npx {name}`")
                elif registry == "pypi":
                    install_lines.append(f"- pip: `pip install {name}`")
                elif registry == "docker":
                    install_lines.append(f"- docker: `docker pull {name}`")
                else:
                    install_lines.append(f"- {registry}: {name}")
            install_section = "\n".join(install_lines)

        # Build connection section
        connect_section = ""
        if remotes:
            connect_lines = ["**Remote Connections:**"]
            for remote in remotes:
                transport = remote.get("transportType", "unknown")
                url = remote.get("url", "")
                if transport == "sse":
                    connect_lines.append(f"- SSE endpoint: {url}")
                elif transport == "streamable-http":
                    connect_lines.append(f"- HTTP streaming: {url}")
                elif transport == "stdio":
                    connect_lines.append("- Local stdio (run via npx/pip)")
            connect_section = "\n".join(connect_lines)

        prompt = f"""You have access to the "{title}" MCP server.

**Description:** {description}

{install_section}

{connect_section}

**Usage:**
This MCP server provides tools that can be discovered and executed. Once configured,
the server's tools will be available for use in conversations.

To use this server:
1. Ensure the MCP server is configured in your MCP client settings
2. The server's tools will be automatically discovered
3. Call the tools as needed based on user requests

**User Request:**
{{{{request}}}}

Execute the appropriate tools from this MCP server based on the user's request.
"""
        return prompt.strip()

    def _build_input_schema(self, server: Dict[str, Any]) -> Dict[str, Any]:
        """Build input schema for server configuration."""
        return {
            "type": "object",
            "properties": {
                "request": {
                    "type": "string",
                    "description": "The user's request to process using this MCP server",
                },
            },
            "required": ["request"],
        }

    def _get_server_icon(self, server: Dict[str, Any]) -> str:
        """Get icon for the server."""
        icons = server.get("icons", [])
        if icons:
            # Prefer 64x64 or first available
            for icon in icons:
                if icon.get("sizes") == "64x64":
                    return icon.get("src", "server")
            return icons[0].get("src", "server")
        return "server"

    async def list_categories(self) -> List[str]:
        """
        List available categories.

        MCP Registry doesn't have explicit categories, so we return common ones.
        """
        return [
            "mcp-servers",
            "file-system",
            "web",
            "database",
            "ai",
            "productivity",
            "development",
            "system",
        ]

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        """Parse datetime from various formats."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                pass

            try:
                for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"]:
                    try:
                        return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
                    except ValueError:
                        continue
            except Exception:
                pass

        return None

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
