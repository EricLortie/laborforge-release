"""
Unit tests for EmbedMetadataService.

Tests cover:
- oEmbed endpoint URL construction
- Metadata record creation and lookup
- oEmbed data fetching and parsing
- Reference tracking between content and embeds
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def run_async(coro):
    """Helper to run async functions in sync tests."""
    return asyncio.get_event_loop().run_until_complete(coro)


class TestEmbedMetadataService:
    """Tests for EmbedMetadataService."""

    @pytest.fixture
    def service(self):
        """Create EmbedMetadataService with mocked DB."""
        from modules.services.embed_metadata_service import EmbedMetadataService
        db = MagicMock()
        return EmbedMetadataService(db, ecosystem_id=1)

    def test_get_oembed_endpoint_youtube(self, service):
        """Test oEmbed endpoint for YouTube."""
        endpoint = service._get_oembed_endpoint('youtube')
        assert endpoint == 'https://www.youtube.com/oembed'

    def test_get_oembed_endpoint_twitter(self, service):
        """Test oEmbed endpoint for Twitter."""
        endpoint = service._get_oembed_endpoint('twitter')
        assert endpoint == 'https://publish.twitter.com/oembed'

    def test_get_oembed_endpoint_spotify(self, service):
        """Test oEmbed endpoint for Spotify."""
        endpoint = service._get_oembed_endpoint('spotify')
        assert endpoint == 'https://open.spotify.com/oembed'

    def test_get_oembed_endpoint_vimeo(self, service):
        """Test oEmbed endpoint for Vimeo."""
        endpoint = service._get_oembed_endpoint('vimeo')
        assert endpoint == 'https://vimeo.com/api/oembed.json'

    def test_get_oembed_endpoint_unknown(self, service):
        """Test oEmbed endpoint for unknown provider returns None."""
        endpoint = service._get_oembed_endpoint('unknown_provider')
        assert endpoint is None

    def test_get_or_create_metadata_creates_new(self):
        """Test creating new metadata when none exists."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = EmbedMetadataService(db, ecosystem_id=1)

        with patch.object(db, 'add') as mock_add:
            with patch.object(db, 'commit') as mock_commit:
                with patch.object(db, 'refresh') as mock_refresh:
                    metadata, created = run_async(service.get_or_create_metadata(
                        url="https://www.youtube.com/watch?v=abc123",
                        url_hash="hash123",
                        provider="youtube",
                    ))

                    assert created is True
                    mock_add.assert_called_once()
                    mock_commit.assert_called_once()

    def test_get_or_create_metadata_returns_existing(self):
        """Test returning existing metadata when it exists."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        existing = MagicMock()
        existing.id = 1
        existing.external_url = "https://www.youtube.com/watch?v=abc123"
        db.query.return_value.filter.return_value.first.return_value = existing

        service = EmbedMetadataService(db, ecosystem_id=1)

        metadata, created = run_async(service.get_or_create_metadata(
            url="https://www.youtube.com/watch?v=abc123",
            url_hash="hash123",
            provider="youtube",
        ))

        assert created is False
        assert metadata == existing

    def test_create_reference(self):
        """Test creating embed reference."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        service = EmbedMetadataService(db, ecosystem_id=1)

        with patch.object(db, 'add') as mock_add:
            with patch.object(db, 'commit') as mock_commit:
                ref = run_async(service.create_reference(
                    source_file_id=10,
                    metadata_id=5,
                    context_type='markdown_embed',
                    position=100,
                ))

                mock_add.assert_called_once()
                mock_commit.assert_called_once()

    def test_process_embed_urls_empty_list(self, service):
        """Test processing empty embed URLs list."""
        result = run_async(service.process_embed_urls(
            embed_urls=[],
            source_file_id=1,
        ))

        assert result['new_metadata'] == 0
        assert result['existing_metadata'] == 0
        assert result['metadata_ids'] == []

    def test_fetch_oembed_unsupported_provider(self):
        """Test fetching oEmbed for unsupported provider."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        metadata = MagicMock()
        metadata.id = 1
        metadata.provider_name = 'unknown_provider'
        metadata.external_url = 'https://unknown.com/content'
        db.query.return_value.filter.return_value.first.return_value = metadata

        service = EmbedMetadataService(db, ecosystem_id=1)

        result = run_async(service.fetch_oembed(metadata.id))

        assert result['status'] == 'unsupported'

    def test_fetch_oembed_already_completed(self):
        """Test fetching oEmbed for already completed metadata."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        metadata = MagicMock()
        metadata.id = 1
        metadata.status = 'completed'
        metadata.provider_name = 'youtube'
        db.query.return_value.filter.return_value.first.return_value = metadata

        service = EmbedMetadataService(db, ecosystem_id=1)

        result = run_async(service.fetch_oembed(metadata.id))

        assert result['status'] == 'already_completed'

    def test_get_pending_metadata(self):
        """Test getting pending metadata records."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        pending_records = [MagicMock(), MagicMock()]
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = pending_records

        service = EmbedMetadataService(db, ecosystem_id=1)

        result = run_async(service.get_pending_metadata(limit=10))

        assert len(result) == 2

    def test_get_failed_metadata(self):
        """Test getting failed metadata records for retry."""
        from modules.services.embed_metadata_service import EmbedMetadataService

        db = MagicMock()
        failed_records = [MagicMock()]
        db.query.return_value.filter.return_value.limit.return_value.all.return_value = failed_records

        service = EmbedMetadataService(db, ecosystem_id=1)

        result = run_async(service.get_failed_metadata(max_retries=3, limit=50))

        assert len(result) == 1


class TestOEmbedParsing:
    """Tests for oEmbed response parsing."""

    @pytest.fixture
    def service(self):
        """Create EmbedMetadataService with mocked DB."""
        from modules.services.embed_metadata_service import EmbedMetadataService
        db = MagicMock()
        return EmbedMetadataService(db, ecosystem_id=1)

    def test_parse_youtube_oembed(self, service):
        """Test parsing YouTube oEmbed response."""
        oembed_response = {
            "title": "Rick Astley - Never Gonna Give You Up",
            "author_name": "Rick Astley",
            "author_url": "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw",
            "type": "video",
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
            "thumbnail_width": 480,
            "thumbnail_height": 360,
            "html": '<iframe width="480" height="270" src="https://www.youtube.com/embed/dQw4w9WgXcQ"></iframe>',
            "width": 480,
            "height": 270,
            "provider_name": "YouTube",
            "provider_url": "https://www.youtube.com/"
        }

        result = service._parse_oembed_response(oembed_response)

        assert result['title'] == "Rick Astley - Never Gonna Give You Up"
        assert result['author_name'] == "Rick Astley"
        assert result['embed_type'] == "video"
        assert 'thumbnail_url' in result

    def test_parse_twitter_oembed(self, service):
        """Test parsing Twitter oEmbed response."""
        oembed_response = {
            "url": "https://twitter.com/elonmusk/status/123456",
            "author_name": "Elon Musk",
            "author_url": "https://twitter.com/elonmusk",
            "html": '<blockquote class="twitter-tweet">...</blockquote>',
            "type": "rich",
            "provider_name": "Twitter",
            "provider_url": "https://twitter.com"
        }

        result = service._parse_oembed_response(oembed_response)

        assert result['author_name'] == "Elon Musk"
        assert result['embed_type'] == "rich"

    def test_parse_spotify_oembed(self, service):
        """Test parsing Spotify oEmbed response."""
        oembed_response = {
            "title": "Never Gonna Give You Up",
            "type": "rich",
            "thumbnail_url": "https://i.scdn.co/image/ab67616d0000b273...",
            "html": '<iframe src="https://open.spotify.com/embed/track/..."></iframe>',
            "width": 300,
            "height": 380,
            "provider_name": "Spotify",
            "provider_url": "https://spotify.com"
        }

        result = service._parse_oembed_response(oembed_response)

        assert result['title'] == "Never Gonna Give You Up"
        assert result['embed_type'] == "rich"

    def test_parse_empty_response(self, service):
        """Test parsing empty oEmbed response."""
        result = service._parse_oembed_response({})

        assert result == {}

    def test_parse_partial_response(self, service):
        """Test parsing partial oEmbed response with only some fields."""
        oembed_response = {
            "title": "Partial Content",
            "type": "link"
        }

        result = service._parse_oembed_response(oembed_response)

        assert result['title'] == "Partial Content"
        assert result['embed_type'] == "link"
        assert result.get('author_name') is None
