"""
ClawHub/OpenClaw Skill Registry Adapter

Fetches skills from ClawHub (clawhub.ai), the official OpenClaw skill registry.
Parses SKILL.md format with YAML frontmatter.

API Base: https://clawhub.ai
Endpoints:
  - GET  /api/v1/skills - List skills (supports ?sort=trending|installs, ?q=search)
  - GET  /api/v1/skills/{slug} - Get skill details
  - GET  /api/v1/skills/{slug}/raw - Get raw SKILL.md content
  - POST /api/v1/stars/{slug} - Star a skill (requires auth)
  - DELETE /api/v1/stars/{slug} - Unstar a skill (requires auth)

Security Note: As of Feb 2026, ClawHub requires VirusTotal scanning
for all published skills following the ClawHavoc incident.

SKILL.md Format Example:
```
---
name: My Awesome Skill
description: Does something awesome
category: automation
author: user123
version: 1.0.0
license: MIT
tags:
  - automation
  - productivity
openclaw:
  requires:
    bins:
      - python3
      - git
    env:
      - GITHUB_TOKEN
input_schema:
  type: object
  properties:
    param1:
      type: string
      description: First parameter
---

# My Awesome Skill

This skill does something awesome.

## Usage

Use it like this...

## Prompt Template

{{param1}}

Do the awesome thing with the parameter above.
```
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
import yaml

from ..base import BaseSkillRegistry
from ..errors import RegistryConnectionError, RegistryRateLimitError, SkillNotFoundError, SkillParseError
from ..types import (
    ExternalSkillContent,
    ExternalSkillMetadata,
    RegistryConfig,
    RegistryHealthResult,
    RegistryHealthStatus,
    RegistrySearchResult,
)

logger = logging.getLogger(__name__)


class ClawHubAdapter(BaseSkillRegistry):
    """
    Adapter for ClawHub/OpenClaw skill registry.

    Fetches skills from the ClawHub API and parses SKILL.md format
    with YAML frontmatter and markdown content.
    """

    # API endpoints (relative to base_url)
    # Note: ClawHub uses /api/v1/skills for both list and search (with ?q= param)
    SKILLS_ENDPOINT = "/api/v1/skills"
    SKILL_ENDPOINT = "/api/v1/skills/{slug}"
    CATEGORIES_ENDPOINT = "/api/v1/categories"

    # Raw content endpoint for fetching SKILL.md directly
    RAW_CONTENT_ENDPOINT = "/api/v1/skills/{slug}/raw"

    # Stars endpoint (requires authentication)
    STARS_ENDPOINT = "/api/v1/stars/{slug}"

    # Valid sort options
    SORT_OPTIONS = ["trending", "installs", "updated", "created"]

    def __init__(self, config: RegistryConfig):
        super().__init__(config)
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            headers = {
                "Accept": "application/json",
                "User-Agent": "LaborForge/1.0 (SkillRegistry)",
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
                return response  # Let caller handle 404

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
        """Check registry health by fetching a small batch of skills."""
        start_time = time.time()

        try:
            # Fetch 1 skill to verify API is working
            response = await self._request(
                "GET", self.SKILLS_ENDPOINT, params={"limit": 1}
            )
            latency_ms = (time.time() - start_time) * 1000

            if response.status_code == 200:
                data = response.json()
                return self._make_healthy_result(
                    latency_ms=latency_ms,
                    details={
                        "skill_count": data.get("total", len(data.get("skills", []))),
                        "api_version": "v1",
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
        sort: Optional[str] = None,
    ) -> RegistrySearchResult:
        """
        Search for skills in ClawHub.

        Args:
            query: Search query
            category: Optional category filter
            tags: Optional tag filters
            limit: Maximum results
            offset: Pagination offset
            sort: Sort option (trending, installs, updated, created)

        Returns:
            RegistrySearchResult with matching skills
        """
        params: Dict[str, Any] = {
            "limit": min(limit, 100),
            "offset": offset,
        }

        # Add search query if provided
        if query and query.strip():
            params["q"] = query.strip()

        # Add sort option
        if sort and sort in self.SORT_OPTIONS:
            params["sort"] = sort

        if category:
            params["category"] = category
        if tags:
            params["tags"] = ",".join(tags)

        try:
            response = await self._request("GET", self.SKILLS_ENDPOINT, params=params)

            if response.status_code == 200:
                data = response.json()
                # ClawHub uses "items" key for skill list
                skills_data = data.get("items", data.get("skills", []))
                skills = [self._parse_search_result(item) for item in skills_data]

                return RegistrySearchResult(
                    skills=skills,
                    total_count=data.get("total", len(skills)),
                    offset=offset,
                    limit=limit,
                    query=query,
                    category=category,
                    registry_slug=self.slug,
                    next_cursor=data.get("nextCursor"),
                )
            else:
                # Return empty results on error
                return RegistrySearchResult(
                    skills=[],
                    total_count=0,
                    query=query,
                    registry_slug=self.slug,
                )

        except RegistryConnectionError:
            # Return empty on connection errors
            return RegistrySearchResult(
                skills=[],
                total_count=0,
                query=query,
                registry_slug=self.slug,
            )

    def _parse_search_result(self, item: Dict[str, Any]) -> ExternalSkillMetadata:
        """
        Parse a search result item to metadata.

        ClawHub API response format:
        {
            "slug": "skill-slug",
            "displayName": "Skill Name",
            "summary": "Description",
            "tags": {"latest": "1.0.0"},  # Note: tags is object, not list
            "stats": {"downloads": 10, "stars": 5, ...},
            "createdAt": 1771207501542,  # Unix timestamp (ms)
            "updatedAt": 1771247810154,
            "latestVersion": {"version": "1.0.0", ...}
        }
        """
        slug = item.get("slug", "")
        stats = item.get("stats", {})
        latest_version = item.get("latestVersion", {})
        tags_obj = item.get("tags", {})

        # Extract tags from tags object if present
        tags = []
        if isinstance(tags_obj, dict):
            # tags object contains version info, not actual tags
            pass
        elif isinstance(tags_obj, list):
            tags = tags_obj

        return ExternalSkillMetadata(
            slug=slug,
            name=item.get("displayName") or item.get("name") or slug,
            description=item.get("summary") or item.get("description"),
            category=item.get("category"),
            author=item.get("author"),
            version=latest_version.get("version") or tags_obj.get("latest") or item.get("version"),
            license=item.get("license"),
            tags=tags,
            registry_slug=self.slug,
            source_url=item.get("url") or f"{self.base_url}/skills/{slug}",
            stars=stats.get("stars", 0),
            downloads=stats.get("downloads", 0),
            forks=stats.get("forks", 0),
            verified=item.get("verified", False),
            created_at=self._parse_timestamp(item.get("createdAt")),
            updated_at=self._parse_timestamp(item.get("updatedAt")),
        )

    async def get_skill(self, skill_slug: str) -> Optional[ExternalSkillContent]:
        """
        Fetch full content for a skill.

        Fetches the SKILL.md file and parses it.

        Args:
            skill_slug: Skill identifier

        Returns:
            ExternalSkillContent or None if not found
        """
        # Try to get raw SKILL.md content
        try:
            raw_endpoint = self.RAW_CONTENT_ENDPOINT.format(slug=skill_slug)
            response = await self._request("GET", raw_endpoint)

            if response.status_code == 404:
                # Try the regular skill endpoint as fallback
                return await self._get_skill_from_api(skill_slug)

            if response.status_code != 200:
                logger.warning(
                    f"Failed to fetch skill '{skill_slug}' from {self.slug}: "
                    f"status {response.status_code}"
                )
                return None

            # Parse SKILL.md format
            content_type = response.headers.get("Content-Type", "")
            if "text/" in content_type or "application/octet-stream" in content_type:
                raw_content = response.text
                return self._parse_skill_md(skill_slug, raw_content)
            else:
                # JSON response
                data = response.json()
                return self._parse_skill_json(skill_slug, data)

        except RegistryConnectionError:
            return None
        except Exception as e:
            logger.error(f"Error fetching skill '{skill_slug}': {e}")
            return None

    async def _get_skill_from_api(self, skill_slug: str) -> Optional[ExternalSkillContent]:
        """Fetch skill from API endpoint (JSON format)."""
        endpoint = self.SKILL_ENDPOINT.format(slug=skill_slug)
        response = await self._request("GET", endpoint)

        if response.status_code == 404:
            return None

        if response.status_code != 200:
            return None

        data = response.json()
        return self._parse_skill_json(skill_slug, data)

    def _parse_skill_md(self, skill_slug: str, raw_content: str) -> ExternalSkillContent:
        """
        Parse SKILL.md format with YAML frontmatter.

        Format:
        ---
        yaml frontmatter
        ---
        markdown content with prompt template
        """
        # Extract YAML frontmatter
        frontmatter_match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw_content, re.DOTALL)

        if not frontmatter_match:
            raise SkillParseError(
                self.slug, skill_slug, "Invalid SKILL.md format: missing YAML frontmatter"
            )

        yaml_content = frontmatter_match.group(1)
        markdown_content = frontmatter_match.group(2)

        try:
            metadata = yaml.safe_load(yaml_content)
        except yaml.YAMLError as e:
            raise SkillParseError(self.slug, skill_slug, f"Invalid YAML frontmatter: {e}")

        if not isinstance(metadata, dict):
            raise SkillParseError(self.slug, skill_slug, "YAML frontmatter must be a dictionary")

        # Extract prompt template from markdown
        prompt_template = self._extract_prompt_template(markdown_content)

        # Extract OpenClaw requirements
        openclaw = metadata.get("openclaw", {})
        requires = openclaw.get("requires", {})

        content = ExternalSkillContent(
            slug=skill_slug,
            name=metadata.get("name", skill_slug),
            description=metadata.get("description"),
            category=metadata.get("category"),
            prompt_template=prompt_template,
            input_schema=metadata.get("input_schema", {}),
            output_format=metadata.get("output_format"),
            required_tools=metadata.get("required_tools", []),
            required_capabilities=metadata.get("required_capabilities", []),
            required_bins=requires.get("bins", []),
            required_env=requires.get("env", []),
            author=metadata.get("author"),
            version=metadata.get("version", "1.0.0"),
            license=metadata.get("license"),
            tags=metadata.get("tags", []),
            icon=metadata.get("icon"),
            attribution_text=metadata.get("attribution"),
            source_url=f"{self.base_url}/skills/{skill_slug}",
            registry_slug=self.slug,
            raw_content=raw_content,
            raw_metadata=metadata,
            created_at=self._parse_datetime(metadata.get("created_at")),
            updated_at=self._parse_datetime(metadata.get("updated_at")),
        )

        # Compute checksum
        content.checksum = self.compute_checksum(content)

        return content

    def _extract_prompt_template(self, markdown_content: str) -> str:
        """
        Extract prompt template from markdown content.

        Looks for a "## Prompt Template" section or uses the entire content
        after standard sections.
        """
        # Look for explicit prompt template section
        template_match = re.search(
            r"##\s*Prompt\s+Template\s*\n+(.*?)(?=\n##|\Z)",
            markdown_content,
            re.IGNORECASE | re.DOTALL,
        )

        if template_match:
            return template_match.group(1).strip()

        # Look for code block marked as prompt/template
        code_match = re.search(
            r"```(?:prompt|template)?\s*\n(.*?)```",
            markdown_content,
            re.DOTALL,
        )

        if code_match:
            return code_match.group(1).strip()

        # Fall back to using content after "Usage" or "Instructions" section
        # or the entire markdown if no sections found
        sections = re.split(r"\n##\s+", markdown_content)
        if len(sections) > 1:
            # Use last section as template
            return sections[-1].strip()

        # Use entire markdown as template
        return markdown_content.strip()

    def _parse_skill_json(self, skill_slug: str, data: Dict[str, Any]) -> ExternalSkillContent:
        """
        Parse skill from JSON API response.

        ClawHub API response format:
        {
            "skill": {
                "slug": "...",
                "displayName": "Skill Name",
                "summary": "Description",
                "tags": {"latest": "1.0.1"},
                "stats": {...},
                "createdAt": ...,
                "updatedAt": ...
            },
            "latestVersion": {"version": "1.0.1", ...},
            "owner": {"handle": "...", "displayName": "..."}
        }
        """
        # Handle nested structure from ClawHub API
        skill_data = data.get("skill", data)  # Fall back to data itself if no "skill" key
        latest_version = data.get("latestVersion", {})
        owner = data.get("owner", {})

        # Extract fields from skill_data
        tags_obj = skill_data.get("tags", {})
        stats = skill_data.get("stats", {})
        requires = skill_data.get("requires", {})

        # Determine version
        version = (
            latest_version.get("version")
            or (tags_obj.get("latest") if isinstance(tags_obj, dict) else None)
            or skill_data.get("version", "1.0.0")
        )

        # Determine author from owner or skill data
        author = (
            owner.get("displayName")
            or owner.get("handle")
            or skill_data.get("author")
        )

        # Extract tags (handle both list and object formats)
        tags = []
        if isinstance(tags_obj, list):
            tags = tags_obj
        # Note: ClawHub uses tags object for version info, not actual tags

        content = ExternalSkillContent(
            slug=skill_slug,
            name=skill_data.get("displayName") or skill_data.get("name") or skill_slug,
            description=skill_data.get("summary") or skill_data.get("description"),
            category=skill_data.get("category"),
            prompt_template=skill_data.get("prompt_template", ""),
            input_schema=skill_data.get("input_schema", {}),
            output_format=skill_data.get("output_format"),
            required_tools=skill_data.get("required_tools", []),
            required_capabilities=skill_data.get("required_capabilities", []),
            required_bins=requires.get("bins", []),
            required_env=requires.get("env", []),
            author=author,
            version=version,
            license=skill_data.get("license"),
            tags=tags,
            icon=skill_data.get("icon"),
            attribution_text=skill_data.get("attribution"),
            source_url=skill_data.get("url") or f"{self.base_url}/skills/{skill_slug}",
            registry_slug=self.slug,
            raw_metadata=data,
            created_at=self._parse_timestamp(skill_data.get("createdAt")) or self._parse_datetime(skill_data.get("created_at")),
            updated_at=self._parse_timestamp(skill_data.get("updatedAt")) or self._parse_datetime(skill_data.get("updated_at")),
        )

        # Compute checksum
        content.checksum = self.compute_checksum(content)

        return content

    async def list_categories(self) -> List[str]:
        """List available skill categories."""
        try:
            response = await self._request("GET", self.CATEGORIES_ENDPOINT)

            if response.status_code == 200:
                data = response.json()
                return data.get("categories", [])

            return []

        except Exception:
            return []

    def _parse_timestamp(self, value: Any) -> Optional[datetime]:
        """Parse Unix timestamp (in milliseconds) to datetime."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, (int, float)):
            try:
                # ClawHub uses millisecond timestamps
                if value > 10000000000:  # Likely milliseconds
                    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
                else:
                    return datetime.fromtimestamp(value, tz=timezone.utc)
            except (ValueError, OSError):
                pass

        return self._parse_datetime(value)

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        """Parse datetime from various formats."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, (int, float)):
            return self._parse_timestamp(value)

        if isinstance(value, str):
            try:
                # Try ISO format
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                pass

            try:
                # Try common formats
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
