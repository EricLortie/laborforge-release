"""
Async HTTP client for Search MCP Server.

Uses httpx with connection pooling, timeouts, and retry logic
for reliable async HTTP operations in agential workflows.
"""

import asyncio
import logging
from typing import Any, Dict, Optional
from contextlib import asynccontextmanager

import httpx

logger = logging.getLogger(__name__)

# Default timeouts (seconds)
DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 30.0
DEFAULT_WRITE_TIMEOUT = 10.0
DEFAULT_POOL_TIMEOUT = 5.0

# Retry configuration
MAX_RETRIES = 3
RETRY_BACKOFF = 0.5  # seconds, doubles each retry

# Connection pool limits
MAX_CONNECTIONS = 100
MAX_KEEPALIVE_CONNECTIONS = 20


class AsyncHTTPClient:
    """
    Managed async HTTP client with connection pooling.

    Thread-safe, supports concurrent requests, and handles
    transient failures with exponential backoff.
    """

    _instance: Optional["AsyncHTTPClient"] = None
    _client: Optional[httpx.AsyncClient] = None
    # Lazy-bound per current event loop. Singletons that store an
    # asyncio.Lock at class level break under Celery prefork +
    # asyncio.run(): the lock binds to whichever loop instantiated it
    # and raises "Lock is bound to a different event loop" on later
    # tasks. Same pattern used in monitoring/event_bus.py and the
    # PriorityLLMManager fix.
    _lock: Optional[asyncio.Lock] = None
    _lock_bound_loop: Optional[asyncio.AbstractEventLoop] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        """Return an ``asyncio.Lock`` bound to the *current* running event loop."""
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError as e:
            raise RuntimeError(
                "AsyncHTTPClient must be used from a coroutine"
            ) from e
        if current_loop is not cls._lock_bound_loop or cls._lock is None:
            cls._lock = asyncio.Lock()
            cls._lock_bound_loop = current_loop
        return cls._lock

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the shared async client."""
        if self._client is None or self._client.is_closed:
            async with self._get_lock():
                if self._client is None or self._client.is_closed:
                    timeout = httpx.Timeout(
                        connect=DEFAULT_CONNECT_TIMEOUT,
                        read=DEFAULT_READ_TIMEOUT,
                        write=DEFAULT_WRITE_TIMEOUT,
                        pool=DEFAULT_POOL_TIMEOUT,
                    )
                    limits = httpx.Limits(
                        max_connections=MAX_CONNECTIONS,
                        max_keepalive_connections=MAX_KEEPALIVE_CONNECTIONS,
                    )
                    self._client = httpx.AsyncClient(
                        timeout=timeout,
                        limits=limits,
                        follow_redirects=True,
                        # Default User-Agent. Wikipedia's API blocks
                        # requests bearing default library UA strings
                        # (e.g. ``python-httpx/x.y.z``) per their
                        # noua-policy, which returns 403 Forbidden and
                        # makes the no-API-key Wikipedia fallback in
                        # ``web_search`` unreachable. Setting a real
                        # identifying UA at the client level fixes
                        # Wikipedia and gives every outbound search
                        # request a consistent identifier. Per-request
                        # ``headers={...}`` callers still win over this.
                        headers={
                            "User-Agent": (
                                "LaborForge-Search/1.0 "
                                "(+https://github.com/EricLortie/laborforge)"
                            ),
                        },
                    )
                    logger.debug("Created new async HTTP client")
        return self._client

    async def get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        retries: int = MAX_RETRIES,
    ) -> httpx.Response:
        """
        Async GET request with retry logic.

        Args:
            url: Request URL
            params: Query parameters
            headers: Request headers
            timeout: Override read timeout (seconds)
            retries: Number of retries for transient errors

        Returns:
            httpx.Response

        Raises:
            httpx.HTTPError: On non-retryable errors or exhausted retries
        """
        client = await self._get_client()

        request_timeout = None
        if timeout:
            request_timeout = httpx.Timeout(
                connect=DEFAULT_CONNECT_TIMEOUT,
                read=timeout,
                write=DEFAULT_WRITE_TIMEOUT,
                pool=DEFAULT_POOL_TIMEOUT,
            )

        last_error = None
        for attempt in range(retries + 1):
            try:
                response = await client.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=request_timeout,
                )
                response.raise_for_status()
                return response

            except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout) as e:
                last_error = e
                if attempt < retries:
                    wait = RETRY_BACKOFF * (2 ** attempt)
                    logger.warning(f"Request timeout (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                    await asyncio.sleep(wait)

            except httpx.HTTPStatusError as e:
                # Retry on 429 (rate limit) and 5xx (server errors)
                if e.response.status_code == 429 or e.response.status_code >= 500:
                    last_error = e
                    if attempt < retries:
                        # Check for Retry-After header
                        retry_after = e.response.headers.get("Retry-After")
                        if retry_after:
                            try:
                                wait = float(retry_after)
                            except ValueError:
                                wait = RETRY_BACKOFF * (2 ** attempt)
                        else:
                            wait = RETRY_BACKOFF * (2 ** attempt)
                        logger.warning(f"HTTP {e.response.status_code} (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                        await asyncio.sleep(wait)
                else:
                    raise

            except httpx.ConnectError as e:
                last_error = e
                if attempt < retries:
                    wait = RETRY_BACKOFF * (2 ** attempt)
                    logger.warning(f"Connection error (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                    await asyncio.sleep(wait)

        # Exhausted retries
        raise last_error

    async def post(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        retries: int = MAX_RETRIES,
    ) -> httpx.Response:
        """
        Async POST request with retry logic.

        Args:
            url: Request URL
            json: JSON body
            data: Form data
            headers: Request headers
            timeout: Override read timeout (seconds)
            retries: Number of retries for transient errors

        Returns:
            httpx.Response
        """
        client = await self._get_client()

        request_timeout = None
        if timeout:
            request_timeout = httpx.Timeout(
                connect=DEFAULT_CONNECT_TIMEOUT,
                read=timeout,
                write=DEFAULT_WRITE_TIMEOUT,
                pool=DEFAULT_POOL_TIMEOUT,
            )

        last_error = None
        for attempt in range(retries + 1):
            try:
                response = await client.post(
                    url,
                    json=json,
                    data=data,
                    headers=headers,
                    timeout=request_timeout,
                )
                response.raise_for_status()
                return response

            except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout) as e:
                last_error = e
                if attempt < retries:
                    wait = RETRY_BACKOFF * (2 ** attempt)
                    logger.warning(f"Request timeout (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                    await asyncio.sleep(wait)

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429 or e.response.status_code >= 500:
                    last_error = e
                    if attempt < retries:
                        retry_after = e.response.headers.get("Retry-After")
                        wait = float(retry_after) if retry_after else RETRY_BACKOFF * (2 ** attempt)
                        logger.warning(f"HTTP {e.response.status_code} (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                        await asyncio.sleep(wait)
                else:
                    raise

            except httpx.ConnectError as e:
                last_error = e
                if attempt < retries:
                    wait = RETRY_BACKOFF * (2 ** attempt)
                    logger.warning(f"Connection error (attempt {attempt + 1}/{retries + 1}), retrying in {wait}s: {url}")
                    await asyncio.sleep(wait)

        raise last_error

    async def close(self):
        """Close the HTTP client and release connections."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
            logger.debug("Closed async HTTP client")


# Singleton instance
_http_client: Optional[AsyncHTTPClient] = None


def get_http_client() -> AsyncHTTPClient:
    """Get the shared async HTTP client instance."""
    global _http_client
    if _http_client is None:
        _http_client = AsyncHTTPClient()
    return _http_client


async def http_get(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
) -> httpx.Response:
    """Convenience function for async GET request."""
    client = get_http_client()
    return await client.get(url, params=params, headers=headers, timeout=timeout)


async def http_post(
    url: str,
    json: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
) -> httpx.Response:
    """Convenience function for async POST request."""
    client = get_http_client()
    return await client.post(url, json=json, headers=headers, timeout=timeout)
