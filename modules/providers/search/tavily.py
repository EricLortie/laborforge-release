"""
Tavily Search Provider

AI-optimized search with instant answers and citations.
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
    record_service_error,
)

logger = logging.getLogger(__name__)


class TavilySearchProvider(BaseSearchProvider):
    """Tavily search provider implementation."""

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key = self._get_api_key()
        api_key_hash = ServiceRateLimitScope.hash_api_key(api_key) if api_key else None
        return ServiceRateLimitScope(
            service_type="search",
            provider="tavily",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform Tavily web search.
        
        Args:
            query: Search query
            **kwargs: Options (search_depth, max_results, include_answer, etc.)
        
        Returns:
            SearchResponse with standardized results
        """
        api_key = self._get_api_key()
        
        if not api_key:
            raise ValueError(
                f"Tavily API key not configured for ecosystem {self.ecosystem_id}. "
                "Please add TAVILY_API_KEY in Settings > API Keys."
            )
        
        # Build request
        api_url = self.connection_config.get("api_url", "https://api.tavily.com/search")
        
        payload = {
            "api_key": api_key,
            "query": query,
            "search_depth": kwargs.get("search_depth", self.connection_config.get("search_depth", "basic")),
            "include_answer": kwargs.get("include_answer", self.connection_config.get("include_answer", True)),
            "include_raw_content": kwargs.get("include_raw_content", self.connection_config.get("include_raw_content", False)),
            "max_results": kwargs.get("max_results", self.connection_config.get("max_results", 5))
        }
        
        logger.info(f"Tavily search: '{query}' (ecosystem {self.ecosystem_id})")

        start_time = time.time()

        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"Tavily rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            response = requests.post(
                api_url,
                json=payload,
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
                    source="tavily",
                    metadata=r
                ))
            
            search_response = SearchResponse(
                query=query,
                results=results,
                provider="tavily",
                search_time_ms=search_time_ms,
                total_results=len(results),
                has_answer=bool(data.get("answer")),
                instant_answer=data.get("answer"),
                metadata={
                    "search_depth": payload["search_depth"],
                    "response_time": data.get("response_time", search_time_ms)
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
                    "search_depth": payload["search_depth"],
                    "include_answer": payload["include_answer"],
                    "max_results": payload["max_results"],
                },
            )
            
            logger.info(
                f"Tavily search completed: {len(results)} results in {search_time_ms:.0f}ms "
                f"(answer: {search_response.has_answer})"
            )
            
            return search_response
            
        except requests.exceptions.HTTPError as e:
            logger.error(f"Tavily HTTP error: {e}")

            if e.response.status_code == 401:
                raise ValueError("Invalid Tavily API key")
            elif e.response.status_code == 429:
                record_service_error(scope, str(e))
                raise Exception("Tavily rate limit exceeded")
            else:
                raise Exception(f"Tavily search failed: {e}")

        except requests.exceptions.Timeout:
            logger.error(f"Tavily search timeout for query: {query}")
            raise Exception("Search request timed out")

        except Exception as e:
            logger.error(f"Tavily search error: {e}")
            raise Exception(f"Search failed: {str(e)}")

        finally:
            # Always release the rate limit slot
            release_service_slot(scope)
    
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Tavily doesn't support content extraction.
        
        Raises:
            NotImplementedError: Always raises this exception
        """
        raise NotImplementedError(
            "Tavily doesn't support content extraction. "
            "Use Jina Reader or Firecrawl for content extraction instead."
        )



