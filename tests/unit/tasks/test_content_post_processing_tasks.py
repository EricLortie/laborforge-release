"""
Unit tests for content post-processing Celery tasks.

Tests cover:
- process_content_metadata task
- retry_failed_oembed task
- process_pending_oembed task
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def run_async(coro):
    """Helper to run async functions in sync tests.

    Uses ``asyncio.run`` (not ``get_event_loop().run_until_complete``) so the
    helper is robust on Python 3.11, where ``get_event_loop`` raises
    ``RuntimeError: There is no current event loop`` once another test in the
    session has closed/cleared the main-thread loop. ``asyncio.run`` creates and
    tears down a fresh loop each call — matching the Celery task wrappers.
    """
    return asyncio.run(coro)


class TestProcessContentMetadataTask:
    """Tests for process_content_metadata task."""

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        return db

    @pytest.fixture
    def mock_file_record(self):
        """Create mock FileRecord."""
        record = MagicMock()
        record.id = 1
        record.ecosystem_id = 1
        record.content_type = 'text/markdown'
        return record

    def test_process_content_metadata_file_not_found(self, mock_db):
        """Test task handles missing file gracefully."""
        from modules.tasks.content_post_processing_tasks import _process_content_metadata_impl

        mock_db.query.return_value.filter.return_value.first.return_value = None

        task = MagicMock()
        task.db = mock_db

        result = run_async(_process_content_metadata_impl(
            task,
            file_id=999,
            ecosystem_id=1,
            embed_urls=[],
            content_structure={},
            content_stats={},
        ))

        assert result['success'] is False
        assert 'not found' in result['errors'][0]

    def test_process_content_metadata_stores_structure(self, mock_db, mock_file_record):
        """Test task stores content structure correctly."""
        from modules.tasks.content_post_processing_tasks import _process_content_metadata_impl

        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record

        task = MagicMock()
        task.db = mock_db

        content_structure = {
            "headings": [{"level": 1, "text": "Title"}],
            "heading_count": 1,
            "max_heading_depth": 1,
        }

        content_stats = {
            "word_count": 100,
            "reading_time_minutes": 1,
        }

        with patch('modules.services.content_structure_service.ContentStructureService') as MockService:
            mock_service = MagicMock()
            mock_service.store_structure = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_process_content_metadata_impl(
                task,
                file_id=1,
                ecosystem_id=1,
                embed_urls=[],
                content_structure=content_structure,
                content_stats=content_stats,
            ))

            assert result['structure_stored'] is True
            mock_service.store_structure.assert_called_once()

    def test_process_content_metadata_processes_embeds(self, mock_db, mock_file_record):
        """Test task processes embed URLs correctly."""
        from modules.tasks.content_post_processing_tasks import _process_content_metadata_impl

        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record

        task = MagicMock()
        task.db = mock_db

        embed_urls = [
            {
                'url': 'https://www.youtube.com/watch?v=abc123',
                'url_hash': 'hash1',
                'provider': 'youtube',
                'embed_id': 'abc123',
                'has_oembed': True,
            },
            {
                'url': 'https://twitter.com/user/status/12345',
                'url_hash': 'hash2',
                'provider': 'twitter',
                'embed_id': '12345',
                'has_oembed': True,
            },
        ]

        with patch('modules.services.content_structure_service.ContentStructureService'):
            with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
                mock_service = MagicMock()
                mock_service.process_embed_urls = AsyncMock(return_value={
                    'new_metadata': 2,
                    'existing_metadata': 0,
                    'metadata_ids': [1, 2],
                })
                mock_service.fetch_oembed = AsyncMock(return_value={'success': True})
                mock_service.close = AsyncMock()
                MockService.return_value = mock_service

                result = run_async(_process_content_metadata_impl(
                    task,
                    file_id=1,
                    ecosystem_id=1,
                    embed_urls=embed_urls,
                    content_structure={},
                    content_stats={},
                ))

                assert result['embed_urls_found'] == 2
                assert result['embed_metadata_created'] == 2
                mock_service.process_embed_urls.assert_called_once()

    def test_process_content_metadata_empty_data(self, mock_db, mock_file_record):
        """Test task handles empty data gracefully."""
        from modules.tasks.content_post_processing_tasks import _process_content_metadata_impl

        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record

        task = MagicMock()
        task.db = mock_db

        result = run_async(_process_content_metadata_impl(
            task,
            file_id=1,
            ecosystem_id=1,
            embed_urls=None,
            content_structure=None,
            content_stats=None,
        ))

        assert result['success'] is True
        assert result['embed_urls_found'] == 0
        assert result['structure_stored'] is False

    def test_process_content_metadata_handles_oembed_failure(self, mock_db, mock_file_record):
        """Test task handles oEmbed fetch failures gracefully."""
        from modules.tasks.content_post_processing_tasks import _process_content_metadata_impl

        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record

        task = MagicMock()
        task.db = mock_db

        embed_urls = [{
            'url': 'https://www.youtube.com/watch?v=abc123',
            'url_hash': 'hash1',
            'provider': 'youtube',
            'embed_id': 'abc123',
            'has_oembed': True,
        }]

        with patch('modules.services.content_structure_service.ContentStructureService'):
            with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
                mock_service = MagicMock()
                mock_service.process_embed_urls = AsyncMock(return_value={
                    'new_metadata': 1,
                    'existing_metadata': 0,
                    'metadata_ids': [1],
                })
                mock_service.fetch_oembed = AsyncMock(return_value={'success': False, 'error': 'Network error'})
                mock_service.close = AsyncMock()
                MockService.return_value = mock_service

                result = run_async(_process_content_metadata_impl(
                    task,
                    file_id=1,
                    ecosystem_id=1,
                    embed_urls=embed_urls,
                    content_structure={},
                    content_stats={},
                ))

                assert result['oembed_failed'] == 1


class TestRetryFailedOembedTask:
    """Tests for retry_failed_oembed task."""

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        return MagicMock()

    def test_retry_no_failed_records(self, mock_db):
        """Test task handles no failed records gracefully."""
        from modules.tasks.content_post_processing_tasks import _retry_failed_oembed_impl

        task = MagicMock()
        task.db = mock_db

        with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
            mock_service = MagicMock()
            mock_service.get_failed_metadata = AsyncMock(return_value=[])
            mock_service.close = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_retry_failed_oembed_impl(
                task,
                ecosystem_id=1,
                max_retries=3,
                batch_size=50,
            ))

            assert result['success'] is True
            assert result['found_for_retry'] == 0

    def test_retry_successful(self, mock_db):
        """Test task retries failed records successfully."""
        from modules.tasks.content_post_processing_tasks import _retry_failed_oembed_impl

        task = MagicMock()
        task.db = mock_db

        failed_metadata = MagicMock()
        failed_metadata.id = 1
        failed_metadata.status = 'failed'

        with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
            mock_service = MagicMock()
            mock_service.get_failed_metadata = AsyncMock(return_value=[failed_metadata])
            mock_service.fetch_oembed = AsyncMock(return_value={'success': True})
            mock_service.close = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_retry_failed_oembed_impl(
                task,
                ecosystem_id=1,
                max_retries=3,
                batch_size=50,
            ))

            assert result['found_for_retry'] == 1
            assert result['retries_successful'] == 1
            assert result['retries_failed'] == 0


class TestProcessPendingOembedTask:
    """Tests for process_pending_oembed task."""

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        return MagicMock()

    def test_process_pending_none_found(self, mock_db):
        """Test task handles no pending records."""
        from modules.tasks.content_post_processing_tasks import _process_pending_oembed_impl

        task = MagicMock()
        task.db = mock_db

        with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
            mock_service = MagicMock()
            mock_service.get_pending_metadata = AsyncMock(return_value=[])
            mock_service.close = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_process_pending_oembed_impl(
                task,
                ecosystem_id=1,
                batch_size=100,
            ))

            assert result['success'] is True
            assert result['found_pending'] == 0

    def test_process_pending_successful(self, mock_db):
        """Test task processes pending records successfully."""
        from modules.tasks.content_post_processing_tasks import _process_pending_oembed_impl

        task = MagicMock()
        task.db = mock_db

        pending_metadata = MagicMock()
        pending_metadata.id = 1

        with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
            mock_service = MagicMock()
            mock_service.get_pending_metadata = AsyncMock(return_value=[pending_metadata])
            mock_service.fetch_oembed = AsyncMock(return_value={'success': True})
            mock_service.close = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_process_pending_oembed_impl(
                task,
                ecosystem_id=1,
                batch_size=100,
            ))

            assert result['found_pending'] == 1
            assert result['fetched_successful'] == 1

    def test_process_pending_unsupported_provider(self, mock_db):
        """Test task handles unsupported providers."""
        from modules.tasks.content_post_processing_tasks import _process_pending_oembed_impl

        task = MagicMock()
        task.db = mock_db

        pending_metadata = MagicMock()
        pending_metadata.id = 1

        with patch('modules.services.embed_metadata_service.EmbedMetadataService') as MockService:
            mock_service = MagicMock()
            mock_service.get_pending_metadata = AsyncMock(return_value=[pending_metadata])
            mock_service.fetch_oembed = AsyncMock(return_value={'status': 'unsupported'})
            mock_service.close = AsyncMock()
            MockService.return_value = mock_service

            result = run_async(_process_pending_oembed_impl(
                task,
                ecosystem_id=1,
                batch_size=100,
            ))

            assert result['unsupported'] == 1
            assert result['fetched_successful'] == 0
