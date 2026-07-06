"""
Unit tests for ContentStructureService.

Tests cover:
- Storing content structure (headings, TOC)
- Storing content statistics
- Retrieving structure data
- Batch operations
"""

import asyncio
import pytest
from unittest.mock import MagicMock, patch


def run_async(coro):
    """Helper to run async functions in sync tests."""
    return asyncio.get_event_loop().run_until_complete(coro)


class TestContentStructureService:
    """Tests for ContentStructureService."""

    @pytest.fixture
    def service(self):
        """Create ContentStructureService with mocked DB."""
        from modules.services.content_structure_service import ContentStructureService
        db = MagicMock()
        return ContentStructureService(db, ecosystem_id=1)

    def test_store_structure_creates_new(self):
        """Test storing structure creates new record when none exists."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        content_structure = {
            "headings": [
                {"level": 1, "text": "Title", "slug": "title", "position": 0},
                {"level": 2, "text": "Section 1", "slug": "section-1", "position": 10},
            ],
            "heading_count": 2,
            "max_heading_depth": 2,
        }

        content_stats = {
            "word_count": 500,
            "reading_time_minutes": 3,
            "character_count": 2500,
            "paragraph_count": 5,
            "sentence_count": 25,
            "internal_link_count": 2,
            "external_link_count": 3,
            "image_count": 1,
        }

        with patch.object(db, 'add') as mock_add:
            with patch.object(db, 'commit') as mock_commit:
                with patch.object(db, 'refresh') as mock_refresh:
                    result = run_async(service.store_structure(
                        file_id=1,
                        content_structure=content_structure,
                        content_stats=content_stats,
                    ))

                    mock_add.assert_called_once()
                    mock_commit.assert_called_once()

    def test_store_structure_updates_existing(self):
        """Test storing structure updates existing record."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        existing = MagicMock()
        existing.id = 1
        existing.file_id = 1
        db.query.return_value.filter.return_value.first.return_value = existing

        service = ContentStructureService(db, ecosystem_id=1)

        content_structure = {
            "headings": [{"level": 1, "text": "Updated Title", "slug": "updated-title"}],
            "heading_count": 1,
            "max_heading_depth": 1,
        }

        content_stats = {
            "word_count": 100,
            "reading_time_minutes": 1,
        }

        with patch.object(db, 'commit') as mock_commit:
            with patch.object(db, 'refresh') as mock_refresh:
                result = run_async(service.store_structure(
                    file_id=1,
                    content_structure=content_structure,
                    content_stats=content_stats,
                ))

                # Should update existing, not add new
                mock_commit.assert_called_once()
                assert existing.heading_count == 1

    def test_get_structure_found(self):
        """Test getting structure when it exists."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        structure = MagicMock()
        structure.file_id = 1
        structure.word_count = 500
        structure.headings = [{"level": 1, "text": "Title"}]
        db.query.return_value.filter.return_value.first.return_value = structure

        service = ContentStructureService(db, ecosystem_id=1)

        result = run_async(service.get_structure(file_id=1))

        assert result == structure

    def test_get_structure_not_found(self):
        """Test getting structure when it doesn't exist."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        result = run_async(service.get_structure(file_id=999))

        assert result is None

    def test_get_toc(self):
        """Test getting table of contents."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        structure = MagicMock()
        structure.headings = [
            {"level": 1, "text": "Introduction", "slug": "introduction"},
            {"level": 2, "text": "Background", "slug": "background"},
            {"level": 2, "text": "Methods", "slug": "methods"},
        ]
        db.query.return_value.filter.return_value.first.return_value = structure

        service = ContentStructureService(db, ecosystem_id=1)

        toc = run_async(service.get_toc(file_id=1))

        assert len(toc) == 3
        assert toc[0]['text'] == "Introduction"
        assert toc[1]['slug'] == "background"

    def test_get_toc_empty(self):
        """Test getting TOC when structure doesn't exist."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        toc = run_async(service.get_toc(file_id=999))

        assert toc == []

    def test_get_reading_time(self):
        """Test getting reading time."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        structure = MagicMock()
        structure.reading_time_minutes = 5
        db.query.return_value.filter.return_value.first.return_value = structure

        service = ContentStructureService(db, ecosystem_id=1)

        reading_time = run_async(service.get_reading_time(file_id=1))

        assert reading_time == 5

    def test_get_reading_time_not_found(self):
        """Test getting reading time when structure doesn't exist."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        reading_time = run_async(service.get_reading_time(file_id=999))

        assert reading_time is None

    def test_get_content_summary(self):
        """Test getting content summary."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        structure = MagicMock()
        structure.word_count = 1000
        structure.reading_time_minutes = 5
        structure.heading_count = 10
        structure.max_heading_depth = 3
        structure.paragraph_count = 15
        structure.internal_link_count = 5
        structure.external_link_count = 10
        structure.image_count = 3
        db.query.return_value.filter.return_value.first.return_value = structure

        service = ContentStructureService(db, ecosystem_id=1)

        summary = run_async(service.get_content_summary(file_id=1))

        assert summary['word_count'] == 1000
        assert summary['reading_time_minutes'] == 5
        assert summary['heading_count'] == 10
        assert summary['external_link_count'] == 10

    def test_get_content_summary_not_found(self):
        """Test getting summary when structure doesn't exist."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        summary = run_async(service.get_content_summary(file_id=999))

        assert summary == {}

    def test_delete_structure(self):
        """Test deleting structure."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        structure = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = structure

        service = ContentStructureService(db, ecosystem_id=1)

        with patch.object(db, 'delete') as mock_delete:
            with patch.object(db, 'commit') as mock_commit:
                result = run_async(service.delete_structure(file_id=1))

                assert result is True
                mock_delete.assert_called_once_with(structure)
                mock_commit.assert_called_once()

    def test_delete_structure_not_found(self):
        """Test deleting structure that doesn't exist."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = ContentStructureService(db, ecosystem_id=1)

        result = run_async(service.delete_structure(file_id=999))

        assert result is False

    def test_batch_get_structures(self):
        """Test batch getting structures for multiple files."""
        from modules.services.content_structure_service import ContentStructureService

        db = MagicMock()

        structure1 = MagicMock()
        structure1.file_id = 1
        structure2 = MagicMock()
        structure2.file_id = 2

        db.query.return_value.filter.return_value.all.return_value = [structure1, structure2]

        service = ContentStructureService(db, ecosystem_id=1)

        result = run_async(service.batch_get_structures(file_ids=[1, 2, 3]))

        assert 1 in result
        assert 2 in result
        assert 3 not in result
        assert result[1] == structure1
        assert result[2] == structure2
