"""
Unit tests for URLMetadataService.

Tests cover:
- URL normalization
- OpenGraph metadata parsing
- Fallback to standard HTML tags
- Blocked domain handling
- Error handling
- Cache operations
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from modules.services.url_metadata_service import (
    URLMetadata,
    URLMetadataService,
)


class TestURLMetadata:
    """Tests for URLMetadata dataclass."""

    def test_to_dict(self):
        """Test conversion to dictionary."""
        metadata = URLMetadata(
            url="https://example.com",
            title="Test Title",
            description="Test description",
            image_url="https://example.com/image.jpg",
            site_name="Example",
            type="article",
            fetch_status="success",
            fetched_at="2026-02-12T10:00:00Z",
        )
        result = metadata.to_dict()

        assert result["url"] == "https://example.com"
        assert result["title"] == "Test Title"
        assert result["description"] == "Test description"
        assert result["image_url"] == "https://example.com/image.jpg"
        assert result["site_name"] == "Example"
        assert result["type"] == "article"
        assert result["fetch_status"] == "success"

    def test_from_dict(self):
        """Test creation from dictionary."""
        data = {
            "url": "https://example.com",
            "title": "Test Title",
            "description": "Test description",
            "fetch_status": "success",
        }
        metadata = URLMetadata.from_dict(data)

        assert metadata.url == "https://example.com"
        assert metadata.title == "Test Title"
        assert metadata.description == "Test description"
        assert metadata.fetch_status == "success"

    def test_from_dict_ignores_extra_fields(self):
        """Test that extra fields are ignored."""
        data = {
            "url": "https://example.com",
            "unknown_field": "should be ignored",
        }
        metadata = URLMetadata.from_dict(data)
        assert metadata.url == "https://example.com"
        assert not hasattr(metadata, "unknown_field")


class TestURLMetadataService:
    """Tests for URLMetadataService."""

    def test_normalize_url_adds_https(self):
        """Test that URLs without scheme get https added."""
        service = URLMetadataService()

        assert service._normalize_url("example.com") == "https://example.com"
        assert service._normalize_url("www.example.com") == "https://www.example.com"

    def test_normalize_url_upgrades_http(self):
        """Test that http is upgraded to https."""
        service = URLMetadataService()

        assert service._normalize_url("http://example.com") == "https://example.com"

    def test_normalize_url_strips_trailing_slash(self):
        """Test that trailing slashes are removed."""
        service = URLMetadataService()

        assert service._normalize_url("https://example.com/") == "https://example.com"

    def test_is_blocked_domain_localhost(self):
        """Test that localhost is blocked."""
        service = URLMetadataService()

        assert service._is_blocked_domain("http://localhost/test") is True
        assert service._is_blocked_domain("http://127.0.0.1/test") is True

    def test_is_blocked_domain_private_ip(self):
        """Test that private IPs are blocked."""
        service = URLMetadataService()

        assert service._is_blocked_domain("http://192.168.1.1/test") is True
        assert service._is_blocked_domain("http://10.0.0.1/test") is True
        assert service._is_blocked_domain("http://172.16.0.1/test") is True

    def test_is_blocked_domain_public(self):
        """Test that public domains are not blocked."""
        service = URLMetadataService()

        assert service._is_blocked_domain("https://example.com/test") is False
        assert service._is_blocked_domain("https://google.com") is False

    def test_make_absolute_url_already_absolute(self):
        """Test that absolute URLs are returned as-is."""
        service = URLMetadataService()

        assert service._make_absolute_url(
            "https://example.com",
            "https://other.com/image.jpg"
        ) == "https://other.com/image.jpg"

    def test_make_absolute_url_protocol_relative(self):
        """Test that protocol-relative URLs are handled."""
        service = URLMetadataService()

        assert service._make_absolute_url(
            "https://example.com",
            "//cdn.example.com/image.jpg"
        ) == "https://cdn.example.com/image.jpg"

    def test_make_absolute_url_root_relative(self):
        """Test that root-relative URLs are made absolute."""
        service = URLMetadataService()

        assert service._make_absolute_url(
            "https://example.com/page",
            "/images/photo.jpg"
        ) == "https://example.com/images/photo.jpg"

    def test_make_absolute_url_relative(self):
        """Test that relative URLs are made absolute."""
        service = URLMetadataService()

        assert service._make_absolute_url(
            "https://example.com/articles/post",
            "images/photo.jpg"
        ) == "https://example.com/articles/images/photo.jpg"

    def test_make_absolute_url_none(self):
        """Test that None is returned for None input."""
        service = URLMetadataService()

        assert service._make_absolute_url("https://example.com", None) is None

    def test_parse_html_opengraph_tags(self):
        """Test parsing OpenGraph meta tags."""
        service = URLMetadataService()

        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <meta property="og:title" content="Test Article">
            <meta property="og:description" content="This is a test article description.">
            <meta property="og:image" content="https://example.com/og-image.jpg">
            <meta property="og:site_name" content="Test Site">
            <meta property="og:type" content="article">
        </head>
        <body>
            <h1>Fallback Title</h1>
        </body>
        </html>
        """

        result = service._parse_html(html, "https://example.com/article")

        assert result.title == "Test Article"
        assert result.description == "This is a test article description."
        assert result.image_url == "https://example.com/og-image.jpg"
        assert result.site_name == "Test Site"
        assert result.type == "article"

    def test_parse_html_fallback_to_title_tag(self):
        """Test fallback to <title> tag when OG tags missing."""
        service = URLMetadataService()

        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Page Title from Title Tag</title>
            <meta name="description" content="Description from meta tag.">
        </head>
        <body></body>
        </html>
        """

        result = service._parse_html(html, "https://example.com")

        assert result.title == "Page Title from Title Tag"
        assert result.description == "Description from meta tag."

    def test_parse_html_fallback_to_h1(self):
        """Test fallback to h1 tag when no title available."""
        service = URLMetadataService()

        html = """
        <!DOCTYPE html>
        <html>
        <head></head>
        <body>
            <h1>Main Heading as Title</h1>
        </body>
        </html>
        """

        result = service._parse_html(html, "https://example.com")

        assert result.title == "Main Heading as Title"

    def test_parse_html_twitter_cards_fallback(self):
        """Test fallback to Twitter card tags."""
        service = URLMetadataService()

        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <meta name="twitter:title" content="Twitter Title">
            <meta name="twitter:description" content="Twitter description.">
            <meta name="twitter:image" content="/twitter-image.jpg">
        </head>
        <body></body>
        </html>
        """

        result = service._parse_html(html, "https://example.com")

        assert result.title == "Twitter Title"
        assert result.description == "Twitter description."
        assert result.image_url == "https://example.com/twitter-image.jpg"

    def test_parse_html_relative_image_url(self):
        """Test that relative image URLs are made absolute."""
        service = URLMetadataService()

        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <meta property="og:title" content="Test">
            <meta property="og:image" content="/images/og.jpg">
        </head>
        <body></body>
        </html>
        """

        result = service._parse_html(html, "https://example.com/page")

        assert result.image_url == "https://example.com/images/og.jpg"

    def test_parse_html_truncates_long_content(self):
        """Test that long titles and descriptions are truncated."""
        service = URLMetadataService()

        long_title = "A" * 1000
        long_desc = "B" * 2000

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta property="og:title" content="{long_title}">
            <meta property="og:description" content="{long_desc}">
        </head>
        <body></body>
        </html>
        """

        result = service._parse_html(html, "https://example.com")

        assert len(result.title) <= 500
        assert len(result.description) <= 1000


class TestURLMetadataServiceFetch:
    """Tests for fetch_metadata method."""

    @pytest.mark.asyncio
    async def test_fetch_metadata_blocked_domain(self):
        """Test that blocked domains return appropriate error."""
        service = URLMetadataService()

        result = await service.fetch_metadata("http://localhost/test", use_cache=False)

        assert result.fetch_status == "blocked"
        assert "blocked" in result.error_message.lower()

    @pytest.mark.asyncio
    async def test_fetch_metadata_success(self):
        """Test successful metadata fetch."""
        html_response = """
        <!DOCTYPE html>
        <html>
        <head>
            <meta property="og:title" content="Test Article">
            <meta property="og:description" content="A test description">
        </head>
        <body></body>
        </html>
        """

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "text/html"}
        mock_response.text = html_response
        mock_response.url = "https://example.com/article"

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        service = URLMetadataService()
        service._http_client = mock_client

        result = await service.fetch_metadata(
            "https://example.com/article",
            use_cache=False
        )

        assert result.fetch_status == "success"
        assert result.title == "Test Article"
        assert result.description == "A test description"

    @pytest.mark.asyncio
    async def test_fetch_metadata_http_error(self):
        """Test handling of HTTP errors."""
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.headers = {"content-type": "text/html"}

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        service = URLMetadataService()
        service._http_client = mock_client

        result = await service.fetch_metadata(
            "https://example.com/notfound",
            use_cache=False
        )

        assert result.fetch_status == "error"
        assert "404" in result.error_message

    @pytest.mark.asyncio
    async def test_fetch_metadata_unsupported_content_type(self):
        """Test handling of non-HTML content types."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "application/pdf"}

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        service = URLMetadataService()
        service._http_client = mock_client

        result = await service.fetch_metadata(
            "https://example.com/doc.pdf",
            use_cache=False
        )

        assert result.fetch_status == "unsupported"
        assert "content type" in result.error_message.lower()

    @pytest.mark.asyncio
    async def test_fetch_metadata_timeout(self):
        """Test handling of timeout errors."""
        import httpx

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))

        service = URLMetadataService()
        service._http_client = mock_client

        result = await service.fetch_metadata(
            "https://slow-site.com",
            use_cache=False
        )

        assert result.fetch_status == "timeout"
        assert "timed out" in result.error_message.lower()

    @pytest.mark.asyncio
    async def test_fetch_metadata_too_many_redirects(self):
        """Test handling of too many redirects."""
        import httpx

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.TooManyRedirects("max redirects"))

        service = URLMetadataService()
        service._http_client = mock_client

        result = await service.fetch_metadata(
            "https://redirect-loop.com",
            use_cache=False
        )

        assert result.fetch_status == "error"
        assert "redirect" in result.error_message.lower()


class TestURLMetadataServiceCache:
    """Tests for caching functionality."""

    @pytest.mark.asyncio
    async def test_cache_hit(self):
        """Test that cached metadata is returned on cache hit."""
        import json

        mock_redis = AsyncMock()
        cached_data = {
            "url": "https://example.com",
            "title": "Cached Title",
            "description": "Cached description",
            "fetch_status": "success",
        }
        mock_redis.get = AsyncMock(return_value=json.dumps(cached_data))

        service = URLMetadataService(redis_client=mock_redis)

        result = await service.fetch_metadata("https://example.com", use_cache=True)

        assert result.title == "Cached Title"
        assert result.description == "Cached description"
        # Verify we didn't make an HTTP request
        mock_redis.get.assert_called_once()

    @pytest.mark.asyncio
    async def test_cache_miss_then_store(self):
        """Test that metadata is stored in cache after fetch."""
        import json

        mock_redis = AsyncMock()
        mock_redis.get = AsyncMock(return_value=None)  # Cache miss
        mock_redis.setex = AsyncMock()

        html_response = """
        <!DOCTYPE html>
        <html><head><title>New Page</title></head><body></body></html>
        """

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "text/html"}
        mock_response.text = html_response
        mock_response.url = "https://example.com"

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        service = URLMetadataService(redis_client=mock_redis)
        service._http_client = mock_client

        result = await service.fetch_metadata("https://example.com", use_cache=True)

        assert result.title == "New Page"
        # Verify cache was updated
        mock_redis.setex.assert_called_once()
        cache_call_args = mock_redis.setex.call_args
        assert cache_call_args[0][0].startswith("url_metadata:")
        assert cache_call_args[0][1] == service.CACHE_TTL

    @pytest.mark.asyncio
    async def test_cache_disabled(self):
        """Test that cache is bypassed when use_cache=False."""
        import json

        mock_redis = AsyncMock()
        cached_data = {
            "url": "https://example.com",
            "title": "Old Cached Title",
            "fetch_status": "success",
        }
        mock_redis.get = AsyncMock(return_value=json.dumps(cached_data))

        html_response = """
        <!DOCTYPE html>
        <html><head><title>Fresh Title</title></head><body></body></html>
        """

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "text/html"}
        mock_response.text = html_response
        mock_response.url = "https://example.com"

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        service = URLMetadataService(redis_client=mock_redis)
        service._http_client = mock_client

        result = await service.fetch_metadata("https://example.com", use_cache=False)

        # Should get fresh data, not cached
        assert result.title == "Fresh Title"
        # Cache should not have been checked
        mock_redis.get.assert_not_called()


class TestGetCacheKey:
    """Tests for cache key generation."""

    def test_cache_key_format(self):
        """Test that cache keys have correct format."""
        service = URLMetadataService()

        key = service._get_cache_key("https://example.com/page")

        assert key == "url_metadata:https://example.com/page"
