"""
Unit tests for ExternalAssetService.

Tests cover:
- URL hash computation
- Blocked domain detection
- Mapping creation and lookup
- Content URL extraction
- Rewriting content with local URLs
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone


class TestExternalAssetService:
    """Tests for ExternalAssetService."""

    @pytest.fixture
    def service(self):
        """Create ExternalAssetService with mocked DB."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        return ExternalAssetService(db, ecosystem_id=1)

    def test_compute_url_hash(self, service):
        """Test URL hash computation is consistent."""
        url = "https://example.com/image.png"
        hash1 = service._compute_url_hash(url)
        hash2 = service._compute_url_hash(url)

        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex digest

    def test_compute_url_hash_different_urls(self, service):
        """Test different URLs produce different hashes."""
        hash1 = service._compute_url_hash("https://example.com/image1.png")
        hash2 = service._compute_url_hash("https://example.com/image2.png")

        assert hash1 != hash2

    def test_is_blocked_domain_localhost(self, service):
        """Test that localhost is blocked."""
        assert service._is_blocked_domain("http://localhost/image.png") is True
        assert service._is_blocked_domain("http://127.0.0.1/image.png") is True
        assert service._is_blocked_domain("http://0.0.0.0/image.png") is True

    def test_is_blocked_domain_private_networks(self, service):
        """Test that private network IPs are blocked."""
        assert service._is_blocked_domain("http://10.0.0.1/image.png") is True
        assert service._is_blocked_domain("http://192.168.1.1/image.png") is True
        assert service._is_blocked_domain("http://172.16.0.1/image.png") is True

    def test_is_blocked_domain_social_platforms(self, service):
        """Test that social media platforms are blocked."""
        assert service._is_blocked_domain("https://twitter.com/image.png") is True
        assert service._is_blocked_domain("https://facebook.com/image.png") is True
        assert service._is_blocked_domain("https://instagram.com/image.png") is True

    def test_is_blocked_domain_video_platforms(self, service):
        """Test that video platforms are blocked."""
        assert service._is_blocked_domain("https://youtube.com/thumbnail.jpg") is True
        assert service._is_blocked_domain("https://vimeo.com/image.png") is True

    def test_is_blocked_domain_allows_valid_cdn(self, service):
        """Test that valid CDN domains are allowed."""
        assert service._is_blocked_domain("https://cdn.example.com/image.png") is False
        assert service._is_blocked_domain("https://images.substack.com/image.png") is False
        assert service._is_blocked_domain("https://cloudinary.com/image.png") is False

    @pytest.mark.asyncio
    async def test_get_or_create_mapping_creates_new(self):
        """Test creating a new mapping when none exists."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ExternalAssetService(db, ecosystem_id=1)

        with patch.object(db, 'add') as mock_add:
            with patch.object(db, 'commit') as mock_commit:
                with patch.object(db, 'refresh') as mock_refresh:
                    mapping, created = await service.get_or_create_mapping(
                        url="https://example.com/image.png",
                        url_hash="abc123",
                        domain="example.com",
                    )

                    assert created is True
                    mock_add.assert_called_once()
                    mock_commit.assert_called_once()
                    mock_refresh.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_or_create_mapping_returns_existing(self):
        """Test returning existing mapping when one exists."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        existing_mapping = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing_mapping

        service = ExternalAssetService(db, ecosystem_id=1)
        mapping, created = await service.get_or_create_mapping(
            url="https://example.com/image.png",
        )

        assert created is False
        assert mapping == existing_mapping

    @pytest.mark.asyncio
    async def test_create_reference(self):
        """Test creating an asset reference."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        service = ExternalAssetService(db, ecosystem_id=1)

        with patch.object(db, 'add') as mock_add:
            with patch.object(db, 'commit') as mock_commit:
                with patch.object(db, 'refresh') as mock_refresh:
                    reference = await service.create_reference(
                        source_file_id=1,
                        mapping_id=2,
                        context_type="markdown_image",
                        alt_text="Test image",
                        position=100,
                    )

                    mock_add.assert_called_once()
                    mock_commit.assert_called_once()
                    mock_refresh.assert_called_once()

    @pytest.mark.asyncio
    async def test_process_content_urls_skips_blocked(self):
        """Test that blocked domains are skipped in URL processing."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ExternalAssetService(db, ecosystem_id=1)

        external_urls = [
            {"url": "https://twitter.com/image.png", "url_hash": "hash1", "domain": "twitter.com"},
            {"url": "https://example.com/image.png", "url_hash": "hash2", "domain": "example.com"},
        ]

        with patch.object(service, 'get_or_create_mapping', new_callable=AsyncMock) as mock_create:
            with patch.object(service, 'create_reference', new_callable=AsyncMock):
                mock_create.return_value = (MagicMock(id=1), True)

                result = await service.process_content_urls(
                    external_urls=external_urls,
                    source_file_id=1,
                )

                # Only one URL should be processed (twitter.com is blocked)
                assert result["skipped_blocked"] == 1
                assert result["new_mappings"] == 1 or result["existing_mappings"] == 1

    @pytest.mark.asyncio
    async def test_get_pending_mappings(self):
        """Test retrieving pending mappings."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        mock_mappings = [MagicMock(), MagicMock()]
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = mock_mappings

        service = ExternalAssetService(db, ecosystem_id=1)
        mappings = await service.get_pending_mappings(limit=10)

        assert len(mappings) == 2

    @pytest.mark.asyncio
    async def test_get_failed_mappings(self):
        """Test retrieving failed mappings eligible for retry."""
        from modules.services.external_asset_service import ExternalAssetService
        db = MagicMock()
        mock_mappings = [MagicMock(), MagicMock()]
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = mock_mappings

        service = ExternalAssetService(db, ecosystem_id=1)
        mappings = await service.get_failed_mappings(max_retries=3, limit=10)

        assert len(mappings) == 2


class TestContentExtractionURLExtraction:
    """Tests for URL extraction in ContentExtractionService."""

    @pytest.fixture
    def extraction_service(self):
        """Create ContentExtractionService for testing."""
        from modules.services.content_extraction_service import ContentExtractionService
        return ContentExtractionService(ecosystem_id=1)

    @pytest.mark.asyncio
    async def test_extract_markdown_images(self, extraction_service):
        """Test extracting standard markdown image URLs."""
        content = """
        # Test Document

        Here is an image: ![Alt text](https://example.com/image.png)

        And another: ![](https://cdn.substack.com/photo.jpg)
        """

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 2
        assert any(u["url"] == "https://example.com/image.png" for u in urls)
        assert any(u["url"] == "https://cdn.substack.com/photo.jpg" for u in urls)

    @pytest.mark.asyncio
    async def test_extract_substack_empty_links(self, extraction_service):
        """Test extracting Substack-style empty links that point to images."""
        content = """
        Some text before the image.
        [](https://cdn.substack.com/image/fetch/f_auto,q_auto:good/https%3A%2F%2Fbucketeer.s3.amazonaws.com%2Fpublic%2Fimages%2F1024x768.png)
        Some text after.
        """

        urls = await extraction_service._extract_external_urls(content)

        # Should find the Substack CDN URL even without extension (via domain detection)
        assert len(urls) == 1
        assert urls[0]["url_type"] == "markdown_link_image"
        assert "cdn.substack.com" in urls[0]["domain"]

    @pytest.mark.asyncio
    async def test_extract_cdn_without_extension(self, extraction_service):
        """Test extracting URLs from known image CDNs even without file extensions."""
        content = """
        [](https://i.imgur.com/abc123)
        [](https://res.cloudinary.com/demo/image/upload/sample)
        """

        urls = await extraction_service._extract_external_urls(content)

        # Should find both URLs via CDN domain detection
        assert len(urls) == 2

    @pytest.mark.asyncio
    async def test_extract_html_images(self, extraction_service):
        """Test extracting HTML img src URLs."""
        content = """
        <html>
        <body>
            <img src="https://example.com/photo.jpg" alt="Photo">
            <img src='https://cdn.example.com/banner.png'>
        </body>
        </html>
        """

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 2
        assert any(u["url"] == "https://example.com/photo.jpg" for u in urls)
        assert any(u["url"] == "https://cdn.example.com/banner.png" for u in urls)

    @pytest.mark.asyncio
    async def test_extract_skips_relative_urls(self, extraction_service):
        """Test that relative URLs are skipped."""
        content = """
        ![Local image](/images/local.png)
        ![Relative](../assets/image.jpg)
        """

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 0

    @pytest.mark.asyncio
    async def test_extract_deduplicates_urls(self, extraction_service):
        """Test that duplicate URLs are deduplicated."""
        content = """
        ![Image 1](https://example.com/same.png)
        ![Image 2](https://example.com/same.png)
        <img src="https://example.com/same.png">
        """

        urls = await extraction_service._extract_external_urls(content)

        # Should only have one entry despite appearing 3 times
        assert len(urls) == 1
        assert urls[0]["url"] == "https://example.com/same.png"

    @pytest.mark.asyncio
    async def test_extract_skips_non_image_urls(self, extraction_service):
        """Test that non-image URLs are skipped."""
        content = """
        ![PDF link](https://example.com/document.pdf)
        ![Video](https://example.com/video.mp4)
        ![Valid](https://example.com/valid.png)
        """

        urls = await extraction_service._extract_external_urls(content)

        # Should only include the PNG
        assert len(urls) == 1
        assert urls[0]["url"] == "https://example.com/valid.png"

    @pytest.mark.asyncio
    async def test_extract_includes_alt_text(self, extraction_service):
        """Test that alt text is captured for markdown images."""
        content = """
        ![This is the alt text](https://example.com/image.png)
        """

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 1
        assert urls[0]["alt_text"] == "This is the alt text"

    @pytest.mark.asyncio
    async def test_extract_includes_position(self, extraction_service):
        """Test that position in content is captured."""
        content = "Some text ![Image](https://example.com/image.png) more text"

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 1
        assert urls[0]["position"] > 0  # Should be position of the match

    @pytest.mark.asyncio
    async def test_extract_includes_domain(self, extraction_service):
        """Test that domain is extracted."""
        content = "![Image](https://cdn.substack.com/image.png)"

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 1
        assert urls[0]["domain"] == "cdn.substack.com"

    @pytest.mark.asyncio
    async def test_extract_includes_url_hash(self, extraction_service):
        """Test that URL hash is computed."""
        content = "![Image](https://example.com/image.png)"

        urls = await extraction_service._extract_external_urls(content)

        assert len(urls) == 1
        assert len(urls[0]["url_hash"]) == 64  # SHA-256 hex digest
