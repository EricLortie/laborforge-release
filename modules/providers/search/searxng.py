"""
SearXNG Search Provider

Open-source metasearch engine (self-hosted).
Free alternative to Tavily with privacy focus.
"""

import requests
import logging
import time
from typing import Dict, Any, Optional
from .base import BaseSearchProvider, SearchResponse, SearchResult, ExtractionResult
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
)

logger = logging.getLogger(__name__)


class SearXNGProvider(BaseSearchProvider):
    """
    SearXNG search provider - self-hosted metasearch engine.

    Aggregates results from multiple search engines.
    Privacy-focused and free (but requires self-hosting).
    """

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance.

        SearXNG is self-hosted so no API key, but we still use ecosystem_id
        for tenant-level rate limiting to protect the shared instance.
        """
        return ServiceRateLimitScope(
            service_type="search",
            provider="searxng",
            api_key_id=None,  # Self-hosted, no API key
            ecosystem_id=self.ecosystem_id,
        )

    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform SearXNG search.
        
        Args:
            query: Search query
            **kwargs: Options (categories, etc.)
        
        Returns:
            SearchResponse with standardized results
        """
        # Get SearXNG URL from config or environment
        api_url = self.connection_config.get("api_url")
        
        if not api_url or "${SEARXNG_URL}" in api_url:
            import os
            api_url = os.getenv("SEARXNG_URL", "http://localhost:8080")
        
        logger.info(f"SearXNG search: '{query}' (url: {api_url}, ecosystem {self.ecosystem_id})")

        start_time = time.time()

        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"SearXNG rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            # Build search parameters
            params = {
                "q": query,
                "format": self.connection_config.get("format", "json"),
                "categories": kwargs.get("categories") or ",".join(self.connection_config.get("categories", ["general"]))
            }
            
            search_endpoint = f"{api_url}/search"
            
            response = requests.get(
                search_endpoint,
                params=params,
                timeout=self.connection_config.get("timeout", 30)
            )
            response.raise_for_status()
            
            search_time_ms = (time.time() - start_time) * 1000
            
            data = response.json()
            
            # Convert to standardized format
            results = []
            for r in data.get("results", []):
                results.append(SearchResult(
                    title=r.get("title", ""),
                    url=r.get("url", ""),
                    content=r.get("content", ""),
                    relevance_score=r.get("score"),
                    source="searxng",
                    published_date=r.get("publishedDate"),
                    metadata={
                        "engine": r.get("engine"),
                        "engines": r.get("engines", [])
                    }
                ))
            
            # Limit results
            max_results = kwargs.get("max_results", 5)
            results = results[:max_results]
            
            search_response = SearchResponse(
                query=query,
                results=results,
                provider="searxng",
                search_time_ms=search_time_ms,
                total_results=len(results),
                has_answer=False,  # SearXNG doesn't provide instant answers
                metadata={
                    "categories": params["categories"],
                    "number_of_results": data.get("number_of_results", len(results))
                }
            )

            # Persist SearchCost (estimated from config; ties into /cost-report line items)
            self._record_search_cost(
                search_type="web_search",
                query=query,
                result_count=len(results),
                response_time_ms=int(search_time_ms),
                agent_id=kwargs.get("agent_id"),
                conversation_id=kwargs.get("conversation_id"),
                metadata={
                    "categories": params["categories"],
                    "number_of_results": data.get("number_of_results"),
                },
            )
            
            logger.info(
                f"SearXNG search completed: {len(results)} results in {search_time_ms:.0f}ms"
            )
            
            return search_response
            
        except requests.exceptions.ConnectionError:
            logger.error(f"SearXNG connection failed: {api_url}")
            raise Exception(
                f"Could not connect to SearXNG at {api_url}. "
                "Make sure SearXNG is running and SEARXNG_URL is configured correctly."
            )
        
        except requests.exceptions.HTTPError as e:
            logger.error(f"SearXNG HTTP error: {e}")
            raise Exception(f"SearXNG search failed: {e}")
        
        except requests.exceptions.Timeout:
            logger.error(f"SearXNG timeout for query: {query}")
            raise Exception("Search request timed out")
        
        except Exception as e:
            logger.error(f"SearXNG error: {e}")
            raise Exception(f"Search failed: {str(e)}")

        finally:
            # Always release the rate limit slot
            release_service_slot(scope)
    
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        SearXNG doesn't support content extraction.
        
        Raises:
            NotImplementedError: Always raises this exception
        """
        raise NotImplementedError(
            "SearXNG doesn't support content extraction. "
            "Use Jina Reader or Firecrawl for content extraction instead."
        )



