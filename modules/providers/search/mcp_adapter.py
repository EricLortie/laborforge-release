"""
MCP Search Provider Adapter

Allows MCP servers (Firecrawl, Apify, etc.) to be used as search providers
through the unified search provider interface.
"""

import logging
import time
import json
from typing import Dict, Any
from .base import BaseSearchProvider, SearchResponse, SearchResult, ExtractionResult

logger = logging.getLogger(__name__)


def _is_explicit_mcp_failure(result: Any) -> bool:
    """Only explicit success=false should be treated as a tool failure."""
    return isinstance(result, dict) and result.get("success") is False


class MCPSearchProvider(BaseSearchProvider):
    """
    Adapter for MCP servers that provide search/extraction capabilities.
    
    This allows MCP servers (Firecrawl, Apify, etc.) to be used through
    the same interface as traditional search providers (Tavily, Jina, etc.)
    
    MCP servers are just another implementation type - users don't need to
    know the difference.
    """
    
    def __init__(self, config: Dict[str, Any], ecosystem_id: int):
        """
        Initialize MCP search provider.
        
        Args:
            config: Provider configuration (includes mcp_server_definition)
            ecosystem_id: Ecosystem ID
        """
        super().__init__(config, ecosystem_id)
        
        self.mcp_server_name = config.get("mcp_server_definition")
        
        if not self.mcp_server_name:
            raise ValueError(
                f"MCP provider config missing 'mcp_server_definition': {config.get('provider_id')}"
            )
        
        self._init_mcp_connection()
    
    def _init_mcp_connection(self):
        """Initialize MCP client connection."""
        from modules.mcp.client_manager import get_mcp_client_manager
        from modules.database import SessionLocal
        from modules.models import MCPServerInstance
        
        self.mcp_manager = get_mcp_client_manager()
        
        # Get MCP server instance ID for this ecosystem
        db = SessionLocal()
        try:
            # Find MCP server instance for this ecosystem
            instance = db.query(MCPServerInstance).join(
                MCPServerInstance.definition
            ).filter(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,
                MCPServerInstance.definition.has(name=self.mcp_server_name),
                MCPServerInstance.enabled == True
            ).first()
            
            if not instance:
                raise ValueError(
                    f"MCP server '{self.mcp_server_name}' not configured or not enabled "
                    f"for ecosystem {self.ecosystem_id}. "
                    "Please configure it in Settings > MCP Servers."
                )
            
            self.mcp_server_instance_id = instance.id
            logger.info(
                f"MCP search provider initialized: {self.mcp_server_name} "
                f"(instance {self.mcp_server_instance_id}, ecosystem {self.ecosystem_id})"
            )
            
        finally:
            db.close()
    
    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform web search via MCP server.

        Note: Not all MCP servers support search.
        Firecrawl, for example, only does content extraction.

        Args:
            query: Search query
            **kwargs: Provider-specific options
                - max_results: Maximum number of results (default: 10)
                - search_type: 'tavily', 'wikipedia', or 'auto' (default: 'auto')

        Returns:
            SearchResponse with standardized results

        Raises:
            NotImplementedError: If MCP server doesn't support search
        """
        # Check if this MCP server supports search
        if "web_search" not in self.capabilities:
            raise NotImplementedError(
                f"{self.mcp_server_name} doesn't support web search. "
                f"Capabilities: {self.capabilities}"
            )

        logger.info(
            f"MCP web search: '{query}' via {self.mcp_server_name} "
            f"(ecosystem {self.ecosystem_id})"
        )

        start_time = time.time()
        max_results = kwargs.get("max_results", 10)
        search_type = kwargs.get("search_type", "auto")

        try:
            # Determine which MCP tool to call based on server type and search_type
            if "search" in self.mcp_server_name.lower():
                result = self._search_mcp_search(query, search_type, max_results, **kwargs)
            else:
                # Try generic MCP search
                result = self._generic_mcp_search(query, max_results, **kwargs)

            search_time_ms = (time.time() - start_time) * 1000

            # Parse results into SearchResult objects
            results = []
            for item in result.get("results", []):
                results.append(SearchResult(
                    title=item.get("title", ""),
                    url=item.get("url", ""),
                    snippet=item.get("snippet", item.get("content", "")),
                    score=item.get("score"),
                    published_date=item.get("published_date"),
                    source=item.get("source", f"mcp_{self.mcp_server_name}")
                ))

            # Create SearchResponse
            search_response = SearchResponse(
                query=query,
                results=results[:max_results],
                total_results=len(results),
                search_time_ms=search_time_ms,
                provider=f"mcp_{self.mcp_server_name}",
                answer=result.get("answer"),  # Some search APIs provide direct answers
                metadata={
                    "mcp_server": self.mcp_server_name,
                    "search_type": search_type,
                    "raw_response_keys": list(result.keys()),
                }
            )

            # Record search cost
            self._record_search_cost(
                search_type="web_search",
                query=query,
                result_count=len(results),
                response_time_ms=int(search_time_ms),
                agent_id=kwargs.get("agent_id"),
                conversation_id=kwargs.get("conversation_id"),
                metadata={
                    "mcp_server": self.mcp_server_name,
                    "search_type": search_type,
                }
            )

            logger.info(
                f"MCP search completed: {len(results)} results in {search_time_ms:.0f}ms"
            )

            return search_response

        except Exception as e:
            logger.error(f"MCP search error: {e}", exc_info=True)
            raise Exception(f"Web search failed via {self.mcp_server_name}: {str(e)}")

    def _search_mcp_search(
        self, query: str, search_type: str, max_results: int, **kwargs
    ) -> Dict[str, Any]:
        """
        Search using the Search MCP server (Tavily/Wikipedia).

        Args:
            query: Search query
            search_type: 'tavily', 'wikipedia', or 'auto'
            max_results: Maximum results to return
            **kwargs: Additional options

        Returns:
            Dict with results and optional answer
        """
        # Determine tool based on search_type
        if search_type == "tavily":
            tool_name = "tavily_search"
        elif search_type == "wikipedia":
            tool_name = "wikipedia_search"
        else:
            # Auto mode uses the generic web_search with fallback
            tool_name = "web_search"

        mcp_result = self.mcp_manager.call_tool(
            server_id=self.mcp_server_instance_id,
            tool_name=tool_name,
            arguments={
                "query": query,
            }
        )

        if _is_explicit_mcp_failure(mcp_result):
            raise Exception(
                f"Search MCP tool '{tool_name}' failed: "
                f"{mcp_result.get('error', 'Unknown error')}"
            )

        # Parse structured content from MCP response
        structured_content = mcp_result.get("structured_content", {})

        # Handle different response formats
        if isinstance(structured_content, dict):
            results = structured_content.get("results", [])
            answer = structured_content.get("answer")
        elif isinstance(structured_content, list):
            results = structured_content
            answer = None
        else:
            results = []
            answer = str(structured_content) if structured_content else None

        return {
            "results": results,
            "answer": answer,
            "tool_used": tool_name,
        }

    def _generic_mcp_search(
        self, query: str, max_results: int, **kwargs
    ) -> Dict[str, Any]:
        """
        Generic MCP search attempt for servers with search capability.

        Tries common search tool names.

        Args:
            query: Search query
            max_results: Maximum results
            **kwargs: Additional options

        Returns:
            Dict with results
        """
        # Try common search tool names
        tool_names = [
            "web_search", "search", "tavily_search",
            "search_web", "query", "find"
        ]

        for tool_name in tool_names:
            try:
                mcp_result = self.mcp_manager.call_tool(
                    server_id=self.mcp_server_instance_id,
                    tool_name=tool_name,
                    arguments={"query": query}
                )

                if not _is_explicit_mcp_failure(mcp_result):
                    structured_content = mcp_result.get("structured_content", {})

                    # Normalize to results format
                    if isinstance(structured_content, dict):
                        results = structured_content.get("results", [])
                    elif isinstance(structured_content, list):
                        results = structured_content
                    else:
                        results = []

                    return {
                        "results": results,
                        "tool_used": tool_name,
                    }
            except Exception as e:
                logger.debug(f"Tool '{tool_name}' not available: {e}")
                continue

        raise Exception(
            f"No compatible search tool found on MCP server {self.mcp_server_name}. "
            f"Tried: {tool_names}"
        )
    
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Extract content from URL via MCP server.
        
        Args:
            url: URL to extract content from
            **kwargs: Provider-specific options
        
        Returns:
            ExtractionResult with clean content
        """
        # Check if this MCP server supports content extraction
        if "content_extraction" not in self.capabilities:
            raise NotImplementedError(
                f"{self.mcp_server_name} doesn't support content extraction. "
                f"Capabilities: {self.capabilities}"
            )
        
        logger.info(
            f"MCP content extraction: {url} via {self.mcp_server_name} "
            f"(ecosystem {self.ecosystem_id})"
        )
        
        start_time = time.time()
        
        try:
            # Determine which MCP tool to call based on server type
            if "firecrawl" in self.mcp_server_name.lower():
                result = self._firecrawl_scrape(url, **kwargs)
            elif "apify" in self.mcp_server_name.lower():
                result = self._apify_scrape(url, **kwargs)
            else:
                # Generic MCP scrape attempt
                result = self._generic_mcp_scrape(url, **kwargs)
            
            extraction_time_ms = (time.time() - start_time) * 1000
            
            # Create ExtractionResult
            extraction_result = ExtractionResult(
                url=url,
                content=result.get("content", ""),
                title=result.get("title"),
                content_type=result.get("content_type", "markdown"),
                word_count=len(result.get("content", "").split()),
                extraction_time_ms=extraction_time_ms,
                provider=f"mcp_{self.mcp_server_name}",
                metadata=result.get("metadata", {})
            )

            # Persist SearchCost (estimated from config; ties into /cost-report line items)
            self._record_search_cost(
                search_type="content_extraction",
                query=url,
                result_count=extraction_result.word_count,
                response_time_ms=int(extraction_time_ms),
                agent_id=kwargs.get("agent_id"),
                conversation_id=kwargs.get("conversation_id"),
                metadata={
                    "mcp_server": self.mcp_server_name,
                    "content_type": extraction_result.content_type,
                }
                | (extraction_result.metadata or {}),
            )
            
            logger.info(
                f"MCP extraction completed: {extraction_result.word_count} words "
                f"in {extraction_time_ms:.0f}ms"
            )
            
            return extraction_result
            
        except Exception as e:
            logger.error(f"MCP extraction error: {e}", exc_info=True)
            raise Exception(f"Content extraction failed via {self.mcp_server_name}: {str(e)}")
    
    def _firecrawl_scrape(self, url: str, **kwargs) -> Dict[str, Any]:
        """
        Extract content using Firecrawl MCP server.
        
        Args:
            url: URL to scrape
            **kwargs: Additional options
        
        Returns:
            Dict with content and metadata
        """
        # Call Firecrawl's scrape tool via MCP
        mcp_result = self.mcp_manager.call_tool(
            server_id=self.mcp_server_instance_id,
            tool_name="firecrawl_scrape",
            arguments={
                "url": url,
                "formats": ["markdown"],
                "onlyMainContent": kwargs.get("only_main_content", True),
                "includeTags": kwargs.get("include_tags", []),
                "excludeTags": kwargs.get("exclude_tags", [])
            }
        )
        
        if _is_explicit_mcp_failure(mcp_result):
            raise Exception(f"Firecrawl scrape failed: {mcp_result.get('error', 'Unknown error')}")
        
        # Extract structured content
        structured_content = mcp_result.get("structured_content", {})
        
        return {
            "content": structured_content.get("markdown", ""),
            "title": structured_content.get("metadata", {}).get("title"),
            "content_type": "markdown",
            "metadata": {
                "source": "firecrawl_mcp",
                "html_available": "html" in structured_content,
                "metadata": structured_content.get("metadata", {})
            }
        }
    
    def _apify_scrape(self, url: str, **kwargs) -> Dict[str, Any]:
        """
        Extract content using Apify MCP server.
        
        Args:
            url: URL to scrape
            **kwargs: Additional options
        
        Returns:
            Dict with content and metadata
        """
        # Call Apify actor via MCP
        mcp_result = self.mcp_manager.call_tool(
            server_id=self.mcp_server_instance_id,
            tool_name="apify_run_actor",
            arguments={
                "actor_id": kwargs.get("actor_id", "apify/website-content-crawler"),
                "input": {
                    "startUrls": [{"url": url}],
                    "maxCrawlPages": 1
                }
            }
        )
        
        if _is_explicit_mcp_failure(mcp_result):
            raise Exception(f"Apify scrape failed: {mcp_result.get('error', 'Unknown error')}")
        
        # Get dataset
        run_id = mcp_result.get("run_id")
        dataset_result = self.mcp_manager.call_tool(
            server_id=self.mcp_server_instance_id,
            tool_name="apify_get_dataset",
            arguments={"dataset_id": run_id}
        )
        
        if _is_explicit_mcp_failure(dataset_result):
            raise Exception("Failed to get Apify dataset")
        
        # Extract content from dataset
        items = dataset_result.get("items", [])
        if not items:
            raise Exception("No content extracted by Apify")
        
        first_item = items[0]
        
        return {
            "content": first_item.get("text", ""),
            "title": first_item.get("title"),
            "content_type": "text",
            "metadata": {
                "source": "apify_mcp",
                "run_id": run_id,
                "actor_id": kwargs.get("actor_id")
            }
        }
    
    def _generic_mcp_scrape(self, url: str, **kwargs) -> Dict[str, Any]:
        """
        Generic MCP scrape attempt.
        
        Tries common MCP tool names.
        
        Args:
            url: URL to scrape
            **kwargs: Additional options
        
        Returns:
            Dict with content and metadata
        """
        # Try common tool names
        tool_names = ["scrape", "extract", "fetch", "get_content"]
        
        for tool_name in tool_names:
            try:
                mcp_result = self.mcp_manager.call_tool(
                    server_id=self.mcp_server_instance_id,
                    tool_name=tool_name,
                    arguments={"url": url}
                )
                
                if not _is_explicit_mcp_failure(mcp_result):
                    # Extract content from result
                    structured_content = mcp_result.get("structured_content", {})
                    
                    return {
                        "content": structured_content.get("content", str(structured_content)),
                        "content_type": "text",
                        "metadata": {
                            "source": f"mcp_{self.mcp_server_name}",
                            "tool_used": tool_name
                        }
                    }
            except:
                continue
        
        raise Exception(
            f"No compatible scraping tool found on MCP server {self.mcp_server_name}. "
            f"Tried: {tool_names}"
        )



