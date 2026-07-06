"""
Base Search Provider

Abstract base class for all search providers, similar to BaseLLMClient for LLMs.
Provides unified interface for web search and content extraction.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Tuple
from pydantic import BaseModel, Field
from datetime import datetime
import logging
import os

from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
)

logger = logging.getLogger(__name__)


class SearchResult(BaseModel):
    """Standardized search result across all providers."""
    title: str
    url: str
    content: str  # Snippet or summary
    relevance_score: Optional[float] = None
    source: str  # Provider name
    published_date: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat() if v else None
        }


class SearchResponse(BaseModel):
    """Standardized search response."""
    query: str
    results: List[SearchResult]
    provider: str
    search_time_ms: float
    total_results: int
    has_answer: bool = False
    instant_answer: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ExtractionResult(BaseModel):
    """Result from web content extraction."""
    url: str
    content: str  # Markdown or clean text
    title: Optional[str] = None
    author: Optional[str] = None
    published_date: Optional[datetime] = None
    content_type: str = "markdown"  # "markdown", "html", "text"
    word_count: Optional[int] = None
    extraction_time_ms: float
    provider: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat() if v else None
        }


class BaseSearchProvider(ABC):
    """
    Abstract base class for all search providers.
    
    Similar to BaseLLMClient for LLMs, this provides a unified interface
    for web search and content extraction across different providers.
    
    Providers can be:
    - Cloud APIs (Tavily, Jina Search)
    - Self-hosted (SearXNG)
    - MCP servers (Firecrawl, Apify)
    """
    
    def __init__(self, config: Dict[str, Any], ecosystem_id: int):
        """
        Initialize search provider.
        
        Args:
            config: Provider configuration from search_providers.yaml
            ecosystem_id: ID of ecosystem using this provider
        """
        self.config = config
        self.ecosystem_id = ecosystem_id
        self.provider_name = config.get("display_name", self.__class__.__name__)
        self.provider_id = config.get("provider_id", self.provider_name.lower().replace(" ", "_"))
        self.capabilities = config.get("capabilities", [])
        self.connection_config = config.get("connection_config", {})
        self.cost_config = config.get("cost_config", {})
        self.rate_limits = config.get("rate_limits", {})
        
        logger.info(f"Initialized {self.provider_name} for ecosystem {ecosystem_id}")
    
    @abstractmethod
    def search(self, query: str, **kwargs) -> SearchResponse:
        """
        Perform a web search.
        
        Args:
            query: Search query
            **kwargs: Provider-specific options (max_results, search_depth, etc.)
        
        Returns:
            SearchResponse with standardized results
        
        Raises:
            NotImplementedError: If provider doesn't support web search
            Exception: If search fails
        """
        pass
    
    @abstractmethod
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """
        Extract content from a URL.
        
        Args:
            url: URL to extract content from
            **kwargs: Provider-specific options (formats, only_main_content, etc.)
        
        Returns:
            ExtractionResult with clean content (markdown preferred)
        
        Raises:
            NotImplementedError: If provider doesn't support content extraction
            Exception: If extraction fails
        """
        pass
    
    def get_capabilities(self) -> List[str]:
        """
        Return list of capabilities this provider supports.
        
        Returns:
            List of capability strings (e.g., ["web_search", "content_extraction"])
        """
        return self.capabilities
    
    def has_capability(self, capability: str) -> bool:
        """
        Check if provider has a specific capability.
        
        Args:
            capability: Capability to check for
        
        Returns:
            True if provider has the capability
        """
        return capability in self.capabilities
    
    def calculate_cost(self, operation_type: str, count: int = 1) -> float:
        """
        Calculate cost for this operation.
        
        Args:
            operation_type: Type of operation ("search", "extract", etc.)
            count: Number of operations (default 1)
        
        Returns:
            Cost in USD
        """
        if operation_type == "search":
            return self.cost_config.get("cost_per_search", 0.0) * count
        elif operation_type in ["extract", "content_extraction"]:
            return self.cost_config.get("cost_per_request", 0.0) * count
        
        return 0.0

    def _record_search_cost(
        self,
        *,
        search_type: str,  # "web_search" | "content_extraction"
        query: str,
        result_count: Optional[int] = None,
        response_time_ms: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Persist a SearchCost row for observability and cost reporting.

        This records config-derived unit pricing (if configured) as estimated cost.
        If no pricing is configured for this provider, cost defaults to 0.0 and is marked estimated.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SearchCost

            provider_type = self.config.get("provider_type", "unknown")
            mcp_server_instance_id = getattr(self, "mcp_server_instance_id", None)

            if search_type == "web_search":
                cost_per_unit = float(self.cost_config.get("cost_per_search", 0.0) or 0.0)
            else:
                cost_per_unit = float(self.cost_config.get("cost_per_request", 0.0) or 0.0)

            cost = float(cost_per_unit or 0.0)
            estimated = True

            db = SessionLocal()
            try:
                db.add(
                    SearchCost(
                        ecosystem_id=self.ecosystem_id,
                        agent_id=agent_id,
                        conversation_id=conversation_id,
                        provider=self.provider_id,
                        provider_type=provider_type,
                        mcp_server_instance_id=mcp_server_instance_id,
                        search_type=search_type,
                        query=query,
                        result_count=result_count,
                        cost=cost,
                        cost_per_unit=(cost_per_unit if cost_per_unit > 0 else None),
                        estimated_cost=estimated,
                        response_time_ms=(int(response_time_ms) if response_time_ms is not None else None),
                        metadata=metadata or {},
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Failed to record search cost for provider {self.provider_id}: {e}", exc_info=True)

    def _lookup_api_key_from_http_secrets(self, provider_key: str) -> Optional[str]:
        """Resolve API keys via HTTPSecretsProvider (MCP sidecars without local DB)."""
        if os.environ.get("SECRETS_PROVIDER", "").lower() != "http":
            return None
        try:
            from modules.providers.secrets.http import HTTPSecretsProvider

            http_provider = HTTPSecretsProvider(
                ecosystem_id=self.ecosystem_id,
                provider_config={},
            )
            for secret_key in (
                f"api:{provider_key}:api_key",
                f"tool:{provider_key}_search_tool:api_key",
            ):
                value = http_provider.get_secret(secret_key)
                if value:
                    return value
        except Exception as exc:
            logger.warning(
                "HTTP secrets API key lookup failed for provider %s: %s",
                provider_key,
                exc,
            )
        return None
    
    def _get_api_key(self) -> Optional[str]:
        """
        Get API key for this provider from ecosystem configuration.
        
        Uses UnifiedCredentialService which checks:
        1. Provider credentials (api:{provider}:api_key) with cascading
        2. Tool credentials (tool:{tool_name}:api_key) with cascading
        3. Environment variable fallback
        
        Returns:
            API key string or None
        """
        api_key_env = self.config.get("api_key_env")
        if not api_key_env:
            return None
        
        # Convert env var name to provider name (e.g., TAVILY_API_KEY -> tavily)
        provider_key = api_key_env.replace("_API_KEY", "").lower()

        # MCP search containers use SECRETS_PROVIDER=http and may lack DATABASE_URL.
        if os.environ.get("SECRETS_PROVIDER", "").lower() == "http":
            http_key = self._lookup_api_key_from_http_secrets(provider_key)
            if http_key:
                return http_key
            env_key = os.getenv(api_key_env)
            if env_key:
                return env_key

        from modules.database import SessionLocal
        from modules.services.credential_service import UnifiedCredentialService
        
        try:
            db = SessionLocal()
        except Exception as exc:
            logger.warning(
                "Database session unavailable for search credential lookup (%s): %s",
                provider_key,
                exc,
            )
            return os.getenv(api_key_env)

        try:
            credential_service = UnifiedCredentialService(db, self.ecosystem_id)
            
            # First, check provider credentials (with cascading)
            api_key = credential_service.get_provider_api_key(provider_key)
            if api_key:
                return api_key
            
            # Second, check tool credentials (with cascading)
            # Tool names follow pattern: provider_search_tool (e.g., tavily_search_tool)
            tool_name = f"{provider_key}_search_tool"
            api_key = credential_service.get_tool_api_key(tool_name)
            if api_key:
                return api_key
            
            # Fallback to environment variable
            return os.getenv(api_key_env)
        except Exception as exc:
            logger.warning(
                "Credential lookup failed for search provider %s: %s",
                provider_key,
                exc,
            )
            http_key = self._lookup_api_key_from_http_secrets(provider_key)
            if http_key:
                return http_key
            return os.getenv(api_key_env)
        finally:
            db.close()
    
    def _check_rate_limit(self) -> Tuple[bool, Optional[str]]:
        """
        Check if rate limit allows this request using Redis-backed rate limiter.

        Returns:
            Tuple of (allowed: bool, error_message: Optional[str])
            - (True, None) if request is allowed
            - (False, message) if rate limited, with retry info in message
        """
        try:
            # Build scope for rate limiting
            api_key = self._get_api_key()
            api_key_id = ServiceRateLimitScope.hash_api_key(api_key) if api_key else None

            scope = ServiceRateLimitScope(
                service_type="search",
                provider=self.provider_id,
                api_key_id=api_key_id,
                ecosystem_id=self.ecosystem_id,
            )

            result = acquire_service_slot(scope)

            if result.allowed:
                # Store scope for release after request completes
                self._rate_limit_scope = scope
                return True, None
            else:
                retry_msg = f"Retry after {result.retry_after_seconds}s" if result.retry_after_seconds else ""
                return False, f"Rate limited: {result.reason}. {retry_msg}".strip()

        except Exception as e:
            # On rate limiter errors, allow the request but log warning
            logger.warning(f"Rate limit check failed for {self.provider_id}: {e}")
            return True, None

    def _release_rate_limit(self) -> None:
        """Release rate limit slot after request completes."""
        try:
            scope = getattr(self, "_rate_limit_scope", None)
            if scope:
                release_service_slot(scope)
                self._rate_limit_scope = None
        except Exception as e:
            logger.debug(f"Failed to release rate limit slot: {e}")
    
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} provider={self.provider_name} ecosystem={self.ecosystem_id}>"



