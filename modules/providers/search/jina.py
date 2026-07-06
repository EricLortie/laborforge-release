"""
Jina AI Search Providers

Includes:
- JinaReaderProvider: Web content extraction to markdown
- JinaSearchProvider: AI-native search with grounding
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


class JinaReaderProvider(BaseSearchProvider):
    """
    Jina Reader provider - converts any webpage to LLM-friendly markdown.

    Perfect for extracting pricing information, documentation,
    or any web content in a format that's easy to parse.
    """

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key = self._get_api_key()
        api_key_hash = ServiceRateLimitScope.hash_api_key(api_key) if api_key else None
        return ServiceRateLimitScope(
            service_type="search",
            provider="jina",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Jina Reader doesn't support web search.
        
        Raises:
            NotImplementedError: Always raises this exception
        """
        raise NotImplementedError(
            "Jina Reader doesn't support web search. "
            "Use Tavily or Jina Search for web search instead."
        )
    
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Extract clean content from a URL using Jina Reader.
        
        Args:
            url: URL to extract content from
            **kwargs: Additional options (currently unused for free tier)
        
        Returns:
            ExtractionResult with markdown content
        """
        # Jina Reader API endpoint
        api_url = self.connection_config.get("api_url", "https://r.jina.ai")
        jina_url = f"{api_url}/{url}"
        
        logger.info(f"Jina Reader extraction: {url} (ecosystem {self.ecosystem_id})")

        start_time = time.time()

        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"Jina Reader rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            # For free tier, no API key needed
            # For paid tier, add Authorization header
            headers = {}
            api_key = self._get_api_key()
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            response = requests.get(
                jina_url,
                headers=headers,
                timeout=self.connection_config.get("timeout", 30)
            )
            response.raise_for_status()
            
            extraction_time_ms = (time.time() - start_time) * 1000
            
            markdown_content = response.text
            
            # Count words
            word_count = len(markdown_content.split())
            
            result = ExtractionResult(
                url=url,
                content=markdown_content,
                title=None,  # Could extract from markdown if needed
                content_type="markdown",
                word_count=word_count,
                extraction_time_ms=extraction_time_ms,
                provider="jina_reader",
                metadata={
                    "content_length": len(markdown_content),
                    "api_used": api_url
                }
            )

            # Persist SearchCost (estimated from config; ties into /cost-report line items)
            self._record_search_cost(
                search_type="content_extraction",
                query=url,
                result_count=word_count,
                response_time_ms=int(extraction_time_ms),
                agent_id=kwargs.get("agent_id"),
                conversation_id=kwargs.get("conversation_id"),
                metadata={
                    "content_length": len(markdown_content),
                    "content_type": "markdown",
                    "api_used": api_url,
                },
            )
            
            logger.info(
                f"Jina Reader extraction completed: {word_count} words in {extraction_time_ms:.0f}ms"
            )
            
            return result
            
        except requests.exceptions.HTTPError as e:
            logger.error(f"Jina Reader HTTP error: {e}")

            if e.response.status_code == 401:
                raise ValueError("Invalid Jina API key")
            elif e.response.status_code == 429:
                record_service_error(scope, str(e))
                raise Exception("Jina Reader rate limit exceeded")
            else:
                raise Exception(f"Content extraction failed: {e}")

        except requests.exceptions.Timeout:
            logger.error(f"Jina Reader timeout for URL: {url}")
            raise Exception("Content extraction timed out")

        except Exception as e:
            logger.error(f"Jina Reader error: {e}")
            raise Exception(f"Content extraction failed: {str(e)}")

        finally:
            # Always release the rate limit slot
            release_service_slot(scope)


class JinaSearchProvider(BaseSearchProvider):
    """
    Jina Search provider - AI-native search with grounded responses.

    Alternative to Tavily with similar capabilities.
    """

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key = self._get_api_key()
        api_key_hash = ServiceRateLimitScope.hash_api_key(api_key) if api_key else None
        return ServiceRateLimitScope(
            service_type="search",
            provider="jina",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform Jina AI search.
        
        Args:
            query: Search query
            **kwargs: Additional options
        
        Returns:
            SearchResponse with standardized results
        """
        api_key = self._get_api_key()
        
        if not api_key:
            raise ValueError(
                f"Jina API key not configured for ecosystem {self.ecosystem_id}. "
                "Please add JINA_API_KEY in Settings > API Keys."
            )
        
        # Jina Search API endpoint
        api_url = self.connection_config.get("api_url", "https://s.jina.ai")
        search_url = f"{api_url}/{query}"
        
        logger.info(f"Jina search: '{query}' (ecosystem {self.ecosystem_id})")

        start_time = time.time()

        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"Jina Search rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json"
            }

            response = requests.get(
                search_url,
                headers=headers,
                timeout=self.connection_config.get("timeout", 30)
            )
            response.raise_for_status()
            
            search_time_ms = (time.time() - start_time) * 1000
            
            data = response.json()
            
            # Convert to standardized format
            # Note: Actual Jina Search response format may differ
            # This is a best-guess implementation based on similar APIs
            results = []
            
            for r in data.get("data", []):
                results.append(SearchResult(
                    title=r.get("title", ""),
                    url=r.get("url", ""),
                    content=r.get("content", ""),
                    relevance_score=r.get("score"),
                    source="jina_search",
                    metadata=r
                ))
            
            search_response = SearchResponse(
                query=query,
                results=results,
                provider="jina_search",
                search_time_ms=search_time_ms,
                total_results=len(results),
                has_answer=bool(data.get("answer")),
                instant_answer=data.get("answer"),
                metadata={
                    "grounded": data.get("grounded", False)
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
                    "grounded": data.get("grounded", False),
                },
            )
            
            logger.info(
                f"Jina search completed: {len(results)} results in {search_time_ms:.0f}ms"
            )
            
            return search_response
            
        except requests.exceptions.HTTPError as e:
            logger.error(f"Jina Search HTTP error: {e}")

            if e.response.status_code == 401:
                raise ValueError("Invalid Jina API key")
            elif e.response.status_code == 429:
                record_service_error(scope, str(e))
                raise Exception("Jina Search rate limit exceeded")
            else:
                raise Exception(f"Search failed: {e}")

        except requests.exceptions.Timeout:
            logger.error(f"Jina Search timeout for query: {query}")
            raise Exception("Search request timed out")

        except Exception as e:
            logger.error(f"Jina Search error: {e}")
            raise Exception(f"Search failed: {str(e)}")

        finally:
            # Always release the rate limit slot
            release_service_slot(scope)
    
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Jina Search doesn't support content extraction.
        
        Use JinaReaderProvider instead.
        
        Raises:
            NotImplementedError: Always raises this exception
        """
        raise NotImplementedError(
            "Jina Search doesn't support content extraction. "
            "Use Jina Reader for content extraction instead."
        )



