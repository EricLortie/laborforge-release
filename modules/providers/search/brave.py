"""
Brave Search Provider

Independent web search with 35B+ page index and AI grounding.
The only independent Western search index available via API.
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

# Brave Search API endpoint
BRAVE_API_URL = "https://api.search.brave.com/res/v1/web/search"


class BraveSearchProvider(BaseSearchProvider):
    """
    Brave Search provider implementation.

    Features:
    - Independent 35B+ page web index
    - AI grounding with 94.1% F1-score on SimpleQA
    - No ads in API results
    - SOC2 compliance and Zero Data Retention options
    """

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key = self._get_api_key()
        api_key_hash = ServiceRateLimitScope.hash_api_key(api_key) if api_key else None
        return ServiceRateLimitScope(
            service_type="search",
            provider="brave",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform Brave web search.

        Args:
            query: Search query
            **kwargs: Options:
                - count: Number of results (max 20, default 10)
                - offset: Pagination offset
                - country: Country code for localized results
                - search_lang: Search language
                - freshness: Time filter (pd=past day, pw=past week, pm=past month, py=past year)
                - text_decorations: Include bold markers in snippets
                - spellcheck: Enable spell checking

        Returns:
            SearchResponse with standardized results
        """
        api_key = self._get_api_key()

        if not api_key:
            raise ValueError(
                f"Brave API key not configured for ecosystem {self.ecosystem_id}. "
                "Please add BRAVE_API_KEY in Settings > API Keys."
            )

        # Build request parameters
        api_url = self.connection_config.get("api_url", BRAVE_API_URL)

        params = {
            "q": query,
            "count": kwargs.get("count", self.connection_config.get("count", 10)),
        }

        # Optional parameters
        if kwargs.get("offset"):
            params["offset"] = kwargs["offset"]
        if kwargs.get("country") or self.connection_config.get("country"):
            params["country"] = kwargs.get("country", self.connection_config.get("country"))
        if kwargs.get("search_lang") or self.connection_config.get("search_lang"):
            params["search_lang"] = kwargs.get("search_lang", self.connection_config.get("search_lang"))
        if kwargs.get("freshness"):
            params["freshness"] = kwargs["freshness"]
        if kwargs.get("text_decorations") is not None:
            params["text_decorations"] = kwargs["text_decorations"]
        if kwargs.get("spellcheck") is not None:
            params["spellcheck"] = kwargs["spellcheck"]

        # Headers with API key
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": api_key,
        }

        logger.info(f"Brave search: '{query}' (ecosystem {self.ecosystem_id})")

        start_time = time.time()

        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"Brave rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            response = requests.get(
                api_url,
                params=params,
                headers=headers,
                timeout=self.connection_config.get("timeout", 30)
            )
            response.raise_for_status()

            search_time_ms = (time.time() - start_time) * 1000

            data = response.json()

            # Convert to standardized format
            results = []
            web_results = data.get("web", {}).get("results", [])

            for r in web_results:
                # Extract published date if available
                published_date = None
                age = r.get("age")
                page_age = r.get("page_age")

                results.append(SearchResult(
                    title=r.get("title", ""),
                    url=r.get("url", ""),
                    content=r.get("description", ""),
                    relevance_score=None,  # Brave doesn't provide scores
                    source="brave",
                    published_date=published_date,
                    metadata={
                        "age": age,
                        "page_age": page_age,
                        "language": r.get("language"),
                        "family_friendly": r.get("family_friendly"),
                        "extra_snippets": r.get("extra_snippets", []),
                    }
                ))

            # Check for instant answer (infobox)
            has_answer = False
            instant_answer = None

            # Brave provides various answer types
            if data.get("infobox"):
                has_answer = True
                infobox = data["infobox"]
                instant_answer = infobox.get("description") or infobox.get("long_desc")
            elif data.get("discussions", {}).get("results"):
                # Forum discussions as potential answers
                pass
            elif data.get("faq", {}).get("results"):
                # FAQ results
                faq_results = data["faq"]["results"]
                if faq_results:
                    has_answer = True
                    instant_answer = faq_results[0].get("answer")

            # Query info
            query_info = data.get("query", {})

            search_response = SearchResponse(
                query=query,
                results=results,
                provider="brave",
                search_time_ms=search_time_ms,
                total_results=len(results),
                has_answer=has_answer,
                instant_answer=instant_answer,
                metadata={
                    "query_info": {
                        "original": query_info.get("original"),
                        "altered": query_info.get("altered"),
                        "spellcheck_off": query_info.get("spellcheck_off"),
                        "country": query_info.get("country"),
                        "language": query_info.get("language"),
                    },
                    "mixed_results": data.get("mixed", {}).get("type"),
                    "has_discussions": bool(data.get("discussions", {}).get("results")),
                    "has_news": bool(data.get("news", {}).get("results")),
                    "has_videos": bool(data.get("videos", {}).get("results")),
                }
            )

            # Persist SearchCost
            self._record_search_cost(
                search_type="web_search",
                query=query,
                result_count=len(results),
                response_time_ms=int(search_time_ms),
                agent_id=kwargs.get("agent_id"),
                conversation_id=kwargs.get("conversation_id"),
                metadata={
                    "count": params.get("count"),
                    "has_answer": has_answer,
                    "country": params.get("country"),
                },
            )

            logger.info(
                f"Brave search completed: {len(results)} results in {search_time_ms:.0f}ms "
                f"(answer: {has_answer})"
            )

            return search_response

        except requests.exceptions.HTTPError as e:
            logger.error(f"Brave HTTP error: {e}")

            if e.response.status_code == 401:
                raise ValueError("Invalid Brave API key")
            elif e.response.status_code == 429:
                record_service_error(scope, str(e))
                raise Exception("Brave rate limit exceeded")
            elif e.response.status_code == 422:
                raise ValueError(f"Invalid search parameters: {e.response.text}")
            else:
                raise Exception(f"Brave search failed: {e}")

        except requests.exceptions.Timeout:
            logger.error(f"Brave search timeout for query: {query}")
            raise Exception("Search request timed out")

        except Exception as e:
            logger.error(f"Brave search error: {e}")
            raise Exception(f"Search failed: {str(e)}")

        finally:
            # Always release the rate limit slot
            release_service_slot(scope)

    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Brave doesn't support content extraction.

        Raises:
            NotImplementedError: Always raises this exception
        """
        raise NotImplementedError(
            "Brave doesn't support content extraction. "
            "Use Jina Reader or Firecrawl for content extraction instead."
        )
