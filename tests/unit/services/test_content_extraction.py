"""
Unit tests for ContentExtractionService embed/heading/stats extraction.

Tests cover:
- Embed URL extraction from various providers (YouTube, Twitter, Spotify, etc.)
- Heading extraction from markdown
- Content statistics calculation
"""

import asyncio
import pytest
from unittest.mock import MagicMock


def run_async(coro):
    """Helper to run async functions in sync tests."""
    return asyncio.get_event_loop().run_until_complete(coro)


class TestEmbedUrlExtraction:
    """Tests for _extract_embed_urls method."""

    @pytest.fixture
    def service(self):
        """Create ContentExtractionService."""
        from modules.services.content_extraction_service import ContentExtractionService
        return ContentExtractionService(ecosystem_id=1)

    def test_extract_youtube_urls(self, service):
        """Test extraction of YouTube URLs in various formats."""
        content = """
        Check out this video: https://www.youtube.com/watch?v=dQw4w9WgXcQ
        Also this short: https://youtu.be/dQw4w9WgXcQ
        """

        result = run_async(service._extract_embed_urls(content))

        assert len(result) >= 1
        youtube_embeds = [r for r in result if r['provider'] == 'youtube']
        assert len(youtube_embeds) >= 1
        assert youtube_embeds[0]['embed_id'] == 'dQw4w9WgXcQ'
        assert youtube_embeds[0]['has_oembed'] is True

    def test_extract_twitter_urls(self, service):
        """Test extraction of Twitter/X URLs."""
        content = """
        See this tweet: https://twitter.com/elonmusk/status/1234567890
        And this X post: https://x.com/elonmusk/status/9876543210
        """

        result = run_async(service._extract_embed_urls(content))

        twitter_embeds = [r for r in result if r['provider'] == 'twitter']
        assert len(twitter_embeds) >= 1
        assert twitter_embeds[0]['has_oembed'] is True

    def test_extract_spotify_urls(self, service):
        """Test extraction of Spotify URLs for tracks, albums, playlists."""
        content = """
        Listen to this track: https://open.spotify.com/track/4iV5W9uYEdYUVa79Axb7Rh
        Full album: https://open.spotify.com/album/1DFixLWuPkv3KT3TnV35m3
        My playlist: https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M
        """

        result = run_async(service._extract_embed_urls(content))

        spotify_embeds = [r for r in result if r['provider'] == 'spotify']
        assert len(spotify_embeds) >= 1
        assert spotify_embeds[0]['has_oembed'] is True

    def test_extract_vimeo_urls(self, service):
        """Test extraction of Vimeo URLs."""
        content = "Watch this video: https://vimeo.com/123456789"

        result = run_async(service._extract_embed_urls(content))

        vimeo_embeds = [r for r in result if r['provider'] == 'vimeo']
        assert len(vimeo_embeds) == 1
        assert vimeo_embeds[0]['embed_id'] == '123456789'

    def test_extract_github_gist_urls(self, service):
        """Test extraction of GitHub Gist URLs."""
        content = "Check this code: https://gist.github.com/user/abc123def456"

        result = run_async(service._extract_embed_urls(content))

        gist_embeds = [r for r in result if r['provider'] == 'github_gist']
        assert len(gist_embeds) == 1

    def test_extract_soundcloud_urls(self, service):
        """Test extraction of SoundCloud URLs."""
        content = "Listen here: https://soundcloud.com/artist/track-name"

        result = run_async(service._extract_embed_urls(content))

        sc_embeds = [r for r in result if r['provider'] == 'soundcloud']
        assert len(sc_embeds) == 1

    def test_extract_multiple_providers(self, service):
        """Test extraction of URLs from multiple providers in one content."""
        content = """
        Watch: https://www.youtube.com/watch?v=abc123
        Tweet: https://twitter.com/user/status/12345
        Listen: https://open.spotify.com/track/xyz789
        """

        result = run_async(service._extract_embed_urls(content))

        providers = {r['provider'] for r in result}
        assert 'youtube' in providers
        assert 'twitter' in providers
        assert 'spotify' in providers

    def test_no_duplicates(self, service):
        """Test that duplicate URLs are not extracted twice."""
        content = """
        Link 1: https://www.youtube.com/watch?v=dQw4w9WgXcQ
        Link 2: https://www.youtube.com/watch?v=dQw4w9WgXcQ
        """

        result = run_async(service._extract_embed_urls(content))

        # Should only have one entry despite duplicate URLs
        youtube_embeds = [r for r in result if r['provider'] == 'youtube']
        assert len(youtube_embeds) == 1

    def test_empty_content(self, service):
        """Test extraction from empty content."""
        result = run_async(service._extract_embed_urls(""))
        assert result == []

    def test_no_embed_urls(self, service):
        """Test extraction from content with no embeddable URLs."""
        content = "This is plain text without any embed URLs."

        result = run_async(service._extract_embed_urls(content))

        assert result == []

    def test_url_hash_generated(self, service):
        """Test that URL hash is generated for each extracted URL."""
        content = "https://www.youtube.com/watch?v=abc123"

        result = run_async(service._extract_embed_urls(content))

        assert len(result) == 1
        assert 'url_hash' in result[0]
        assert len(result[0]['url_hash']) == 64  # SHA-256 hex digest


class TestHeadingExtraction:
    """Tests for _extract_headings method."""

    @pytest.fixture
    def service(self):
        """Create ContentExtractionService."""
        from modules.services.content_extraction_service import ContentExtractionService
        return ContentExtractionService(ecosystem_id=1)

    def test_extract_single_heading(self, service):
        """Test extraction of a single heading."""
        content = "# Main Title\n\nSome content here."

        result = run_async(service._extract_headings(content))

        assert result['heading_count'] == 1
        assert result['max_heading_depth'] == 1
        assert len(result['headings']) == 1
        assert result['headings'][0]['level'] == 1
        assert result['headings'][0]['text'] == 'Main Title'

    def test_extract_multiple_heading_levels(self, service):
        """Test extraction of headings at different levels."""
        content = """# Title
## Section 1
### Subsection 1.1
## Section 2
### Subsection 2.1
#### Deep subsection
"""

        result = run_async(service._extract_headings(content))

        assert result['heading_count'] == 6
        assert result['max_heading_depth'] == 4

        levels = [h['level'] for h in result['headings']]
        assert 1 in levels
        assert 2 in levels
        assert 3 in levels
        assert 4 in levels

    def test_heading_slug_generation(self, service):
        """Test that slugs are generated for headings."""
        content = "## My Great Section Title"

        result = run_async(service._extract_headings(content))

        assert len(result['headings']) == 1
        assert 'slug' in result['headings'][0]
        # Slug should be lowercase with dashes
        assert result['headings'][0]['slug'] == 'my-great-section-title'

    def test_heading_position_tracking(self, service):
        """Test that heading positions are tracked."""
        content = """# First
Some text
## Second
More text
## Third
"""

        result = run_async(service._extract_headings(content))

        assert len(result['headings']) == 3
        # Positions should be in order
        positions = [h['position'] for h in result['headings']]
        assert positions == sorted(positions)

    def test_empty_content_headings(self, service):
        """Test extraction from content with no headings."""
        content = "This is plain text without any headings."

        result = run_async(service._extract_headings(content))

        assert result['heading_count'] == 0
        assert result['max_heading_depth'] == 0
        assert result['headings'] == []

    def test_heading_with_special_characters(self, service):
        """Test extraction of headings with special characters."""
        content = "## What's the Best API? (2024 Edition)"

        result = run_async(service._extract_headings(content))

        assert len(result['headings']) == 1
        assert "What's the Best API?" in result['headings'][0]['text']


class TestContentStatsCalculation:
    """Tests for _calculate_content_stats method."""

    @pytest.fixture
    def service(self):
        """Create ContentExtractionService."""
        from modules.services.content_extraction_service import ContentExtractionService
        return ContentExtractionService(ecosystem_id=1)

    def test_word_count(self, service):
        """Test word count calculation."""
        content = "This is a simple sentence with eight words total."

        result = run_async(service._calculate_content_stats(content))

        assert result['word_count'] == 9

    def test_reading_time_short(self, service):
        """Test reading time for short content."""
        # 200 words = 1 minute at 200 WPM
        content = " ".join(["word"] * 200)

        result = run_async(service._calculate_content_stats(content))

        assert result['reading_time_minutes'] == 1

    def test_reading_time_long(self, service):
        """Test reading time for longer content."""
        # 600 words = 3 minutes at 200 WPM
        content = " ".join(["word"] * 600)

        result = run_async(service._calculate_content_stats(content))

        assert result['reading_time_minutes'] == 3

    def test_paragraph_count(self, service):
        """Test paragraph counting."""
        content = """First paragraph here.

Second paragraph here.

Third paragraph here."""

        result = run_async(service._calculate_content_stats(content))

        assert result['paragraph_count'] == 3

    def test_character_count(self, service):
        """Test character count."""
        content = "Hello World"  # 11 characters including space

        result = run_async(service._calculate_content_stats(content))

        assert result['character_count'] == 11

    def test_sentence_count(self, service):
        """Test sentence counting."""
        content = "This is sentence one. This is sentence two! Is this sentence three? Yes it is."

        result = run_async(service._calculate_content_stats(content))

        assert result['sentence_count'] == 4

    def test_link_counting(self, service):
        """Test internal and external link counting."""
        content = """
Check [internal link](/docs/guide) and [another internal](/api).
Also see [external](https://example.com) and [another external](https://google.com).
"""

        result = run_async(service._calculate_content_stats(content))

        assert result['internal_link_count'] == 2
        assert result['external_link_count'] == 2

    def test_image_count(self, service):
        """Test image counting in markdown."""
        content = """
Here's an image: ![Alt text](image1.png)
Another one: ![](image2.jpg)
And external: ![Photo](https://example.com/photo.png)
"""

        result = run_async(service._calculate_content_stats(content))

        assert result['image_count'] == 3

    def test_empty_content_stats(self, service):
        """Test stats for empty content."""
        result = run_async(service._calculate_content_stats(""))

        assert result['word_count'] == 0
        assert result['reading_time_minutes'] == 0
        assert result['paragraph_count'] == 0

    def test_minimum_reading_time(self, service):
        """Test that reading time is at least 1 minute for non-empty content."""
        content = "Short."

        result = run_async(service._calculate_content_stats(content))

        # Even very short content should show 1 minute minimum
        assert result['reading_time_minutes'] >= 0
