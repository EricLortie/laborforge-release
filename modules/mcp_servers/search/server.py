"""
Search MCP Server - Core Implementation

Multi-tenant web search with Brave, Tavily, Wikipedia, and structured data sources.
Migrated to standardized MCP framework.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Output schemas for structured response validation
- Annotations for behavior hints (readOnly, cacheable, etc.)

Data Source Tools (added for agent research workflows):
- discover_data_source: Find APIs/datasets for a topic
- inspect_source: Get schema, endpoints, auth requirements
- fetch_page: Get one page of results with cursor
- transform_data: Filter/project/aggregate results
- aggregate_pages: Summarize multi-page fetch progress
"""

import logging
import httpx
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
from urllib.parse import urljoin, urlencode

from modules.mcp_servers.search.http_client import http_get, http_post
from modules.mcp_servers.search.url_fetch import validate_public_url, html_to_text

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)

# Output schema for search results
SEARCH_RESULTS_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "query": {"type": "string"},
        "answer": {"type": ["string", "null"]},
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "url": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["title", "url"]
            }
        },
        "total_results": {"type": "integer"},
        "search_time_ms": {"type": "number"},
        "provider": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"]
}

# Output schema for fetch_url (raw web page read)
FETCH_URL_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "url": {"type": "string"},
        "title": {"type": ["string", "null"]},
        "content_type": {"type": "string"},
        "text": {"type": "string"},
        "char_count": {"type": "integer"},
        "truncated": {"type": "boolean"},
        "http_status": {"type": "integer"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}

WIKIPEDIA_RESULTS_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "query": {"type": "string"},
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "url": {"type": "string"},
        "related_results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "snippet": {"type": "string"},
                },
                "required": ["title"]
            }
        },
        "provider": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"]
}

# Wikipedia API endpoint
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"


# ============================================================================
# DATA SOURCE TOOL SCHEMAS
# ============================================================================

DATA_SOURCE_DISCOVERY_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "category": {"type": "string"},
                    "description": {"type": "string"},
                    "base_url": {"type": "string"},
                    "auth_required": {"type": "boolean"},
                    "rate_limit": {"type": ["string", "null"]},
                    "relevance_score": {"type": "number"},
                },
            },
        },
        "total_found": {"type": "integer"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}

SOURCE_SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "source_id": {"type": "string"},
        "base_url": {"type": "string"},
        "schema_type": {"type": "string"},
        "endpoints": {"type": "array"},
        "auth": {"type": "object"},
        "pagination": {"type": "object"},
        "rate_limit": {"type": ["string", "null"]},
        "has_credential": {"type": "boolean"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}

FETCH_PAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "results_count": {"type": "integer"},
        "results": {"type": "array"},
        "pagination": {
            "type": "object",
            "properties": {
                "has_more": {"type": "boolean"},
                "next_cursor": {"type": ["string", "null"]},
                "total_available": {"type": ["integer", "null"]},
                "pages_fetched": {"type": "integer"},
            },
        },
        "rate_limit_status": {"type": "object"},
        "fetch_id": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}

TRANSFORM_DATA_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "transformed": {"type": "array"},
        "stats": {
            "type": "object",
            "properties": {
                "input_count": {"type": "integer"},
                "output_count": {"type": "integer"},
                "dropped_by_filter": {"type": "integer"},
            },
        },
        "error": {"type": "string"},
    },
    "required": ["status"],
}

AGGREGATE_PAGES_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "no_data", "error"]},
        "total_records": {"type": "integer"},
        "pages_fetched": {"type": "integer"},
        "endpoints_used": {"type": "array"},
        "fields_observed": {"type": "array"},
        "sample_records": {"type": "array"},
        "ready_for_synthesis": {"type": "boolean"},
        "recommendation": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["status"],
}


class SearchServer(BaseMCPServer):
    """
    Search MCP Server implementation.

    Provides tools for web search (Brave, Tavily), Wikipedia search,
    and generic search with fallback.
    """

    SERVER_NAME = "search-mcp-server"
    SERVER_VERSION = "1.1.0"
    SERVER_DESCRIPTION = "Multi-tenant web search with Brave, Tavily AI, and Wikipedia"

    @mcp_tool(
        name="brave_search",
        title="Brave Web Search",
        description="Web search using Brave's independent 35B+ page index. Best for grounded, hallucination-free results. Requires BRAVE_API_KEY.",
        ui_resource="ui://search/web-results",
        output_schema=SEARCH_RESULTS_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _brave_search(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        count: Optional[int] = None,
        freshness: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Web search using Brave's independent index.

        Args:
            query: Search query
            ecosystem_id: Ecosystem context for API key
            agent_id: Agent making the search
            count: Number of results (max 20, default 10)
            freshness: Time filter - pd (past day), pw (past week), pm (past month), py (past year)
        """
        from modules.providers.search.registry import get_search_provider_registry

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            registry = get_search_provider_registry()
            provider = registry.get_provider(
                ecosystem_id=ecosystem_id,
                provider_id="brave",
                operation_type="search",
            )

            # Build kwargs for search
            kwargs = {"agent_id": agent_id}
            if count:
                kwargs["count"] = count
            if freshness:
                kwargs["freshness"] = freshness

            result = provider.search(query=query, **kwargs)

            return {
                "status": "success",
                "query": result.query,
                "answer": result.instant_answer,
                "results": [
                    {
                        "title": r.title,
                        "url": r.url,
                        "content": r.content,
                        "metadata": r.metadata,
                    }
                    for r in result.results
                ],
                "total_results": result.total_results,
                "search_time_ms": result.search_time_ms,
                "provider": "brave",
                "metadata": result.metadata,
            }

        except ValueError as e:
            # API key not configured
            return {
                "status": "error",
                "error": str(e),
                "suggestion": "Configure BRAVE_API_KEY in ecosystem settings",
            }
        except Exception as e:
            logger.exception(f"Brave search failed: {e}")
            return {"status": "error", "error": f"Search failed: {str(e)}"}

    @mcp_tool(
        name="tavily_search",
        title="Tavily AI Search",
        description="AI-powered web search with instant answers using Tavily. Requires TAVILY_API_KEY.",
        ui_resource="ui://search/web-results",
        output_schema=SEARCH_RESULTS_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _tavily_search(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        AI-powered web search with instant answers using Tavily.

        Args:
            query: Search query
            ecosystem_id: Ecosystem context for API key
            agent_id: Agent making the search
        """
        from modules.providers.search.registry import get_search_provider_registry

        if not query:
            return {"status": "error", "error": "Query is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            registry = get_search_provider_registry()
            provider = registry.get_provider(
                ecosystem_id=ecosystem_id,
                provider_id="tavily",
                operation_type="search",
            )

            result = provider.search(query=query, agent_id=agent_id)

            return {
                "status": "success",
                "query": result.query,
                "answer": result.instant_answer,
                "results": [
                    {
                        "title": r.title,
                        "url": r.url,
                        "content": r.content,
                        "relevance_score": r.relevance_score,
                    }
                    for r in result.results
                ],
                "total_results": result.total_results,
                "search_time_ms": result.search_time_ms,
                "provider": "tavily",
            }

        except ValueError as e:
            # API key not configured
            return {
                "status": "error",
                "error": str(e),
                "suggestion": "Configure TAVILY_API_KEY in ecosystem settings",
            }
        except Exception as e:
            logger.exception(f"Tavily search failed: {e}")
            return {"status": "error", "error": f"Search failed: {str(e)}"}

    @mcp_tool(
        name="wikipedia_search",
        title="Wikipedia Search",
        description="Search Wikipedia for encyclopedic information. No API key required.",
        ui_resource="ui://search/web-results",
        output_schema=WIKIPEDIA_RESULTS_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _wikipedia_search(self, query: str) -> Dict[str, Any]:
        """
        Search Wikipedia for encyclopedic information.

        Args:
            query: Search query
        """
        if not query:
            return {"status": "error", "error": "Query is required"}

        try:
            # Step 1: Search for relevant pages
            search_params = {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "format": "json",
                "srlimit": 5,
            }

            search_response = await http_get(
                WIKIPEDIA_API_URL, params=search_params, timeout=10
            )
            search_data = search_response.json()

            search_results = search_data.get("query", {}).get("search", [])

            if not search_results:
                return {
                    "status": "success",
                    "query": query,
                    "results": [],
                    "message": "No Wikipedia articles found",
                }

            # Step 2: Get extract/summary for top result
            top_result = search_results[0]
            page_title = top_result["title"]

            extract_params = {
                "action": "query",
                "prop": "extracts|info",
                "exintro": True,
                "explaintext": True,
                "inprop": "url",
                "titles": page_title,
                "format": "json",
            }

            extract_response = await http_get(
                WIKIPEDIA_API_URL, params=extract_params, timeout=10
            )
            extract_data = extract_response.json()

            pages = extract_data.get("query", {}).get("pages", {})
            page_info = list(pages.values())[0] if pages else {}

            return {
                "status": "success",
                "query": query,
                "title": page_info.get("title", page_title),
                "summary": page_info.get("extract", ""),
                "url": page_info.get(
                    "fullurl",
                    f"https://en.wikipedia.org/wiki/{page_title.replace(' ', '_')}",
                ),
                "related_results": [
                    {
                        "title": r["title"],
                        "snippet": r.get("snippet", "")
                        .replace('<span class="searchmatch">', "")
                        .replace("</span>", ""),
                    }
                    for r in search_results[1:5]
                ],
                "provider": "wikipedia",
            }

        except httpx.TimeoutException:
            return {"status": "error", "error": "Wikipedia search timed out"}
        except Exception as e:
            logger.exception(f"Wikipedia search failed: {e}")
            return {"status": "error", "error": f"Wikipedia search failed: {str(e)}"}

    @mcp_tool(
        name="web_search",
        title="Web Search",
        description="Generic web search with automatic provider fallback (Brave -> Tavily -> Wikipedia)",
        ui_resource="ui://search/web-results",
        output_schema=SEARCH_RESULTS_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _web_search(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generic web search with automatic provider fallback (Brave -> Tavily -> Wikipedia).

        Args:
            query: Search query
            ecosystem_id: Ecosystem context
            agent_id: Agent making the search
        """
        if not query:
            return {"status": "error", "error": "Query is required"}

        # Try Brave first if ecosystem_id provided (preferred - independent index)
        if ecosystem_id:
            brave_result = await self._brave_search(
                query=query, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            if brave_result.get("status") == "success":
                return brave_result

            logger.info(
                f"Brave search failed for ecosystem {ecosystem_id}, "
                f"trying Tavily: {brave_result.get('error')}"
            )

            # Try Tavily as second option
            tavily_result = await self._tavily_search(
                query=query, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            if tavily_result.get("status") == "success":
                return tavily_result

            logger.info(
                f"Tavily search also failed for ecosystem {ecosystem_id}, "
                f"falling back to Wikipedia: {tavily_result.get('error')}"
            )

        # Fallback to Wikipedia (no API key required)
        return await self._wikipedia_search(query=query)

    @mcp_tool(
        name="fetch_url",
        title="Fetch URL Content",
        description=(
            "Fetch and read the readable text of a specific web page by its URL. "
            "Use this whenever you are handed a direct http(s) link to open — an "
            "article, document, or any page you already have the exact URL for — "
            "especially when it is too new or unindexed for the search tools to "
            "find. Does a raw HTTP GET (following redirects) and returns the "
            "page's extracted text. This is the tool for reading a known URL; the "
            "*_search tools are for discovering URLs you do not have yet."
        ),
        output_schema=FETCH_URL_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _fetch_url(
        self,
        url: str,
        max_chars: int = 20000,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Read the text content of a public web page by URL (raw GET + HTML->text).

        Args:
            url: The http(s) URL to fetch.
            max_chars: Truncate returned text to this many characters (default 20000).
            ecosystem_id: Ecosystem context (logging only).
            agent_id: Agent making the request (logging only).
        """
        if not url or not isinstance(url, str):
            return {"status": "error", "error": "url is required"}

        ok, reason = validate_public_url(url)
        if not ok:
            return {"status": "error", "url": url, "error": reason}

        try:
            response = await http_get(
                url.strip(),
                headers={
                    "User-Agent": "LaborForge-Agent/1.0 (+https://laborforge.io; research)",
                    "Accept": (
                        "text/html,application/xhtml+xml,application/xml;q=0.9,"
                        "text/plain;q=0.8,*/*;q=0.5"
                    ),
                },
                timeout=20,
            )
        except httpx.TimeoutException:
            return {"status": "error", "url": url, "error": "fetch timed out"}
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            hint = ""
            if code in (401, 403):
                hint = " (page requires login or blocks automated access)"
            elif code == 404:
                hint = " (page not found)"
            return {
                "status": "error",
                "url": url,
                "http_status": code,
                "error": f"server returned HTTP {code}{hint}",
            }
        except Exception as e:
            logger.info(f"fetch_url failed for {url}: {e}")
            return {"status": "error", "url": url, "error": f"fetch failed: {str(e)[:200]}"}

        content_type = (response.headers.get("content-type") or "").lower()
        raw = response.text or ""

        if "html" in content_type or (not content_type and "<html" in raw[:2000].lower()):
            title, text = html_to_text(raw)
        else:
            title, text = None, raw

        text = (text or "").strip()
        if not text:
            return {
                "status": "error",
                "url": url,
                "content_type": content_type or "unknown",
                "error": "page returned no readable text (it may require JavaScript or a login)",
            }

        truncated = len(text) > max_chars
        if truncated:
            text = text[:max_chars]
        return {
            "status": "success",
            "url": url,
            "title": title,
            "content_type": content_type or "unknown",
            "text": text,
            "char_count": len(text),
            "truncated": truncated,
        }

    # =========================================================================
    # DATA SOURCE TOOLS
    # =========================================================================

    @mcp_tool(
        name="discover_data_source",
        title="Discover Data Sources",
        description="Find APIs and datasets relevant to a research topic. Returns sources from registry and web discovery.",
        output_schema=DATA_SOURCE_DISCOVERY_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _discover_data_source(
        self,
        topic: str,
        category: Optional[str] = None,
        source_types: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Find data sources relevant to a research topic.

        Args:
            topic: Natural language topic to search for
            category: Filter by category (academic, government, science, etc.)
            source_types: Filter by source type (api, dataset, database)
            ecosystem_id: Ecosystem context
        """
        from modules.mcp_servers.search.data_source_registry import get_data_source_registry

        if not topic:
            return {"status": "error", "error": "Topic is required"}

        try:
            registry = get_data_source_registry()

            # Search registry
            sources = registry.search(
                query=topic,
                category=category,
                tags=source_types,
            )

            # Build response
            results = []
            for i, source in enumerate(sources[:15]):  # Limit to 15 results
                # Calculate relevance score based on position
                relevance = 1.0 - (i * 0.05)

                results.append({
                    "id": source.id,
                    "name": source.name,
                    "category": source.category,
                    "description": source.description,
                    "base_url": source.base_url,
                    "auth_required": source.auth.type != "none",
                    "rate_limit": source.rate_limit,
                    "tags": source.tags,
                    "relevance_score": round(relevance, 2),
                })

            return {
                "status": "success",
                "sources": results,
                "total_found": len(results),
                "categories_available": registry.categories(),
            }

        except Exception as e:
            logger.exception(f"Data source discovery failed: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="inspect_source",
        title="Inspect Data Source",
        description="Get schema, endpoints, and auth requirements for a data source.",
        output_schema=SOURCE_SCHEMA_SCHEMA,
        read_only=True,
        cacheable=True,
        idempotent=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _inspect_source(
        self,
        source_id: Optional[str] = None,
        url: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Inspect a data source to understand its schema and capabilities.

        Args:
            source_id: ID from discover_data_source results
            url: Direct URL to inspect (if not in registry)
            ecosystem_id: Ecosystem context for credential check
        """
        from modules.mcp_servers.search.data_source_registry import get_data_source_registry
        from modules.mcp_servers.search.schema_discovery import get_schema_discovery

        if not source_id and not url:
            return {"status": "error", "error": "Either source_id or url is required"}

        try:
            registry = get_data_source_registry()

            # Get source from registry or create from URL
            if source_id:
                source = registry.get(source_id)
                if not source:
                    return {"status": "error", "error": f"Source not found: {source_id}"}
                base_url = source.base_url
                spec_url = source.spec_url
            else:
                base_url = url
                spec_url = None
                source = None

            # Discover schema
            discovery = get_schema_discovery()
            schema = await discovery.discover(
                base_url=base_url,
                source_id=source_id or "custom",
                spec_url=spec_url,
            )

            # Check if ecosystem has required credentials
            has_credential = False
            if source and source.auth.credential_slot and ecosystem_id:
                try:
                    from modules.services.unified_credential_service import UnifiedCredentialService
                    from modules.database import SessionLocal

                    db = SessionLocal()
                    try:
                        cred_service = UnifiedCredentialService(db, ecosystem_id)
                        cred = cred_service.get_credential(source.auth.credential_slot)
                        has_credential = cred is not None
                    finally:
                        db.close()
                except Exception:
                    pass

            # Build response from registry source or discovered schema
            if source:
                return {
                    "status": "success",
                    "source_id": source.id,
                    "name": source.name,
                    "base_url": source.base_url,
                    "schema_type": schema.schema_type,
                    "endpoints": [
                        {
                            "path": e.path,
                            "method": e.method,
                            "description": e.description,
                            "parameters": [
                                {"name": p.name, "type": p.type, "required": p.required}
                                for p in e.parameters
                            ],
                            "response_fields": e.response_fields,
                        }
                        for e in schema.endpoints[:10]
                    ] if schema.endpoints else [
                        {"path": ep, "method": "GET"} for ep in source.endpoints
                    ],
                    "auth": {
                        "type": source.auth.type,
                        "header": source.auth.header,
                        "signup_url": source.auth.signup_url,
                    },
                    "pagination": {
                        "style": source.pagination.style,
                        "limit_param": source.pagination.limit_param,
                        "max_per_page": source.pagination.max_per_page,
                    },
                    "rate_limit": source.rate_limit,
                    "has_credential": has_credential,
                }
            else:
                return {
                    "status": "success",
                    "source_id": "custom",
                    "base_url": base_url,
                    "schema_type": schema.schema_type,
                    "endpoints": [e.to_dict() for e in schema.endpoints[:10]],
                    "auth": {
                        "type": schema.auth_type,
                        "header": schema.auth_header,
                    },
                    "has_credential": False,
                }

        except Exception as e:
            logger.exception(f"Source inspection failed: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="fetch_page",
        title="Fetch Data Page",
        description="Fetch one page of results from a data source. Use cursor from response to get next page.",
        output_schema=FETCH_PAGE_SCHEMA,
        read_only=True,
        cacheable=False,  # Paginated data may change
        idempotent=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _fetch_page(
        self,
        source_id: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch one page of results from a data source.

        Args:
            source_id: Data source ID
            endpoint: API endpoint path (e.g., "/data", "/search")
            params: Query parameters for the request
            cursor: Pagination cursor from previous fetch_page
            limit: Override default page size
            ecosystem_id: Ecosystem context for credentials
        """
        from modules.mcp_servers.search.data_source_registry import get_data_source_registry
        from modules.mcp_servers.search.fetch_state import get_fetch_state_manager

        if not source_id:
            return {"status": "error", "error": "source_id is required"}
        if not endpoint:
            return {"status": "error", "error": "endpoint is required"}

        try:
            registry = get_data_source_registry()
            source = registry.get(source_id)

            if not source:
                return {"status": "error", "error": f"Source not found: {source_id}"}

            # Build request URL
            url = urljoin(source.base_url.rstrip("/") + "/", endpoint.lstrip("/"))

            # Build query parameters
            query_params = dict(params or {})

            # Add pagination parameters
            page_limit = min(limit or source.pagination.max_per_page, source.pagination.max_per_page)
            query_params[source.pagination.limit_param] = page_limit

            if cursor:
                # Parse cursor (format: "offset=100" or "cursor=abc123")
                cursor_parts = cursor.split("=", 1)
                if len(cursor_parts) == 2:
                    query_params[cursor_parts[0]] = cursor_parts[1]

            # Build headers
            headers = {
                "User-Agent": "LaborForge-Agent/1.0 (research)",
                "Accept": "application/json",
            }

            # Add auth if configured and credentials available
            if source.auth.type == "api_key" and source.auth.credential_slot and ecosystem_id:
                try:
                    from modules.services.unified_credential_service import UnifiedCredentialService
                    from modules.database import SessionLocal

                    db = SessionLocal()
                    try:
                        cred_service = UnifiedCredentialService(db, ecosystem_id)
                        cred = cred_service.get_credential(source.auth.credential_slot)
                        if cred:
                            if source.auth.header:
                                headers[source.auth.header] = cred
                            else:
                                query_params["api_key"] = cred
                    finally:
                        db.close()
                except Exception as e:
                    logger.warning(f"Failed to get credential: {e}")

            # Make async request
            response = await http_get(url, params=query_params, headers=headers, timeout=30)
            data = response.json()

            # Extract results (handle common response formats)
            results = []
            if isinstance(data, list):
                results = data
            elif isinstance(data, dict):
                # Try common result keys
                for key in ["results", "data", "items", "records", "hits", "response"]:
                    if key in data and isinstance(data[key], list):
                        results = data[key]
                        break
                if not results and "results" not in data:
                    # Maybe the whole response is the data
                    results = [data]

            # Determine pagination state
            has_more = len(results) >= page_limit
            next_cursor = None

            if has_more:
                if source.pagination.style == "offset":
                    current_offset = int(query_params.get(source.pagination.offset_param or "offset", 0))
                    next_cursor = f"{source.pagination.offset_param or 'offset'}={current_offset + len(results)}"
                elif source.pagination.style == "cursor":
                    # Look for next cursor in response
                    for key in ["next_cursor", "cursor", "nextCursor", "next"]:
                        if key in data:
                            next_cursor = f"{source.pagination.cursor_param or 'cursor'}={data[key]}"
                            break
                elif source.pagination.style == "page":
                    current_page = int(query_params.get(source.pagination.page_param or "page", 1))
                    next_cursor = f"{source.pagination.page_param or 'page'}={current_page + 1}"

            # Record fetch for aggregation
            state_manager = get_fetch_state_manager()
            fetch_id = await state_manager.record_fetch(
                ecosystem_id=ecosystem_id or 0,
                source_id=source_id,
                endpoint=endpoint,
                params=params or {},
                cursor=cursor,
                results=results,
            )

            # Extract rate limit info from headers
            rate_limit_status = {}
            for header in ["X-RateLimit-Remaining", "RateLimit-Remaining", "X-Rate-Limit-Remaining"]:
                if header in response.headers:
                    rate_limit_status["remaining"] = int(response.headers[header])
                    break

            return {
                "status": "success",
                "results_count": len(results),
                "results": results,
                "pagination": {
                    "has_more": has_more,
                    "next_cursor": next_cursor,
                    "total_available": data.get("total", data.get("totalResults", data.get("count"))),
                    "pages_fetched": 1,  # This page only
                },
                "rate_limit_status": rate_limit_status,
                "fetch_id": fetch_id,
            }

        except httpx.TimeoutException:
            return {"status": "error", "error": "Request timed out"}
        except httpx.HTTPStatusError as e:
            return {"status": "error", "error": f"HTTP error: {e.response.status_code}"}
        except Exception as e:
            logger.exception(f"Fetch page failed: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="transform_data",
        title="Transform Data",
        description="Filter, project, or aggregate fetched data to reduce it for synthesis.",
        output_schema=TRANSFORM_DATA_SCHEMA,
        read_only=True,
        idempotent=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _transform_data(
        self,
        data: List[Dict[str, Any]],
        projection: Optional[List[str]] = None,
        filter_field: Optional[str] = None,
        filter_op: Optional[str] = None,
        filter_value: Optional[Any] = None,
        group_by: Optional[str] = None,
        aggregate: Optional[Dict[str, str]] = None,
        rename: Optional[Dict[str, str]] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Transform data to prepare it for synthesis.

        Args:
            data: List of records to transform
            projection: Fields to keep (e.g., ["name", "value", "date"])
            filter_field: Field to filter on
            filter_op: Filter operation ("=", "!=", ">", "<", ">=", "<=", "contains")
            filter_value: Value to compare against
            group_by: Field to group by for aggregation
            aggregate: Aggregation operations (e.g., {"value": "mean", "count": "sum"})
            rename: Rename fields (e.g., {"old_name": "new_name"})
            limit: Maximum records to return
        """
        if not data:
            return {
                "status": "success",
                "transformed": [],
                "stats": {"input_count": 0, "output_count": 0, "dropped_by_filter": 0},
            }

        try:
            input_count = len(data)
            results = list(data)  # Copy

            # Apply filter
            dropped = 0
            if filter_field and filter_op and filter_value is not None:
                filtered = []
                for record in results:
                    val = record.get(filter_field)
                    keep = False

                    if filter_op == "=" or filter_op == "==":
                        keep = val == filter_value
                    elif filter_op == "!=":
                        keep = val != filter_value
                    elif filter_op == ">":
                        keep = val is not None and val > filter_value
                    elif filter_op == "<":
                        keep = val is not None and val < filter_value
                    elif filter_op == ">=":
                        keep = val is not None and val >= filter_value
                    elif filter_op == "<=":
                        keep = val is not None and val <= filter_value
                    elif filter_op == "contains":
                        keep = filter_value in str(val) if val else False

                    if keep:
                        filtered.append(record)
                    else:
                        dropped += 1

                results = filtered

            # Apply grouping and aggregation
            if group_by and aggregate:
                groups: Dict[Any, List[Dict]] = {}
                for record in results:
                    key = record.get(group_by)
                    if key not in groups:
                        groups[key] = []
                    groups[key].append(record)

                aggregated = []
                for key, group_records in groups.items():
                    agg_record = {group_by: key}

                    for field, op in aggregate.items():
                        values = [r.get(field) for r in group_records if r.get(field) is not None]
                        if not values:
                            agg_record[field] = None
                        elif op == "sum":
                            agg_record[field] = sum(values)
                        elif op == "mean" or op == "avg":
                            agg_record[field] = sum(values) / len(values)
                        elif op == "min":
                            agg_record[field] = min(values)
                        elif op == "max":
                            agg_record[field] = max(values)
                        elif op == "count":
                            agg_record[field] = len(values)
                        elif op == "first":
                            agg_record[field] = values[0]
                        elif op == "last":
                            agg_record[field] = values[-1]

                    aggregated.append(agg_record)

                results = aggregated

            # Apply projection
            if projection:
                results = [
                    {k: v for k, v in record.items() if k in projection}
                    for record in results
                ]

            # Apply rename
            if rename:
                results = [
                    {rename.get(k, k): v for k, v in record.items()}
                    for record in results
                ]

            # Apply limit
            if limit and len(results) > limit:
                results = results[:limit]

            return {
                "status": "success",
                "transformed": results,
                "stats": {
                    "input_count": input_count,
                    "output_count": len(results),
                    "dropped_by_filter": dropped,
                },
            }

        except Exception as e:
            logger.exception(f"Transform data failed: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="aggregate_pages",
        title="Aggregate Fetched Pages",
        description="Summarize data fetched across multiple fetch_page calls for synthesis.",
        output_schema=AGGREGATE_PAGES_SCHEMA,
        read_only=True,
        idempotent=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _aggregate_pages(
        self,
        source_id: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Aggregate statistics across all fetches for a source.

        Args:
            source_id: Data source ID to aggregate
            ecosystem_id: Ecosystem context
        """
        from modules.mcp_servers.search.fetch_state import get_fetch_state_manager

        if not source_id:
            return {"status": "error", "error": "source_id is required"}

        try:
            state_manager = get_fetch_state_manager()
            result = await state_manager.aggregate_session(
                ecosystem_id=ecosystem_id or 0,
                source_id=source_id,
            )

            return result

        except Exception as e:
            logger.exception(f"Aggregate pages failed: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # HEALTH CHECK
    # =========================================================================

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Search MCP Server."""
        from modules.providers.search.registry import get_search_provider_registry
        from modules.mcp_servers.search.data_source_registry import get_data_source_registry

        health_info = {
            "status": "healthy",
            "service": self.SERVER_NAME,
            "version": self.SERVER_VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "providers": {},
            "tools_count": len(self._tool_definitions),
        }

        # Check Wikipedia
        try:
            test_params = {"action": "query", "meta": "siteinfo", "format": "json"}
            response = await http_get(WIKIPEDIA_API_URL, params=test_params, timeout=5)
            health_info["providers"]["wikipedia"] = "available"
        except Exception as e:
            health_info["providers"]["wikipedia"] = f"unavailable: {str(e)}"

        # Check search providers in registry
        try:
            registry = get_search_provider_registry()

            # Check Brave (primary)
            if "brave" in registry.providers:
                health_info["providers"]["brave"] = "registered"
            else:
                health_info["providers"]["brave"] = "not registered"

            # Check Tavily (fallback)
            if "tavily" in registry.providers:
                health_info["providers"]["tavily"] = "registered"
            else:
                health_info["providers"]["tavily"] = "not registered"
        except Exception as e:
            health_info["providers"]["brave"] = f"error: {str(e)}"
            health_info["providers"]["tavily"] = f"error: {str(e)}"

        # Check data source registry
        try:
            ds_registry = get_data_source_registry()
            sources = ds_registry.list_all()
            health_info["data_sources"] = {
                "count": len(sources),
                "categories": ds_registry.categories(),
            }
        except Exception as e:
            health_info["data_sources"] = f"error: {str(e)}"

        return health_info
