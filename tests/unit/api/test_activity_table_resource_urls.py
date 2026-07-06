"""
Unit tests for activity table resource URL generation.

Tests the _build_activity_table_item function that generates
clickable resource URLs for different event types.
"""

import pytest
from unittest.mock import MagicMock
from datetime import datetime

from modules.api.public import _build_activity_table_item


class TestBuildActivityTableItemResourceUrls:
    """Tests for resource URL generation in activity table items."""

    def _create_mock_event(
        self,
        event_type: str,
        metadata: dict = None,
        title: str = None,
        summary: str = None,
    ):
        """Helper to create a mock AgentEvent."""
        event = MagicMock()
        event.id = 1
        event.timestamp = datetime(2026, 2, 12, 10, 0, 0)
        event.event_type = event_type
        event.category = event_type.split("_")[0] if "_" in event_type else "other"
        event.title = title
        event.summary = summary
        event.event_metadata = metadata or {}
        event.agent_id = 10
        event.status = "completed"
        return event

    def _create_mock_ecosystem(self, slug: str = "test-eco"):
        """Helper to create a mock Ecosystem."""
        eco = MagicMock()
        eco.id = 1
        eco.name = "Test Ecosystem"
        eco.slug = slug
        return eco

    def test_social_post_created_resource_url(self):
        """Social post events should link to post detail page."""
        event = self._create_mock_event(
            "social_post_created",
            metadata={"post_id": 123, "post_title": "Test Post"}
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {10: {"slug": "test-agent", "name": "Test", "avatar_url": None}}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/feed/123"

    def test_social_comment_added_resource_url(self):
        """Social comment events should link to parent post."""
        event = self._create_mock_event(
            "social_comment_added",
            metadata={"post_id": 456}
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/feed/456"

    def test_social_reaction_resource_url(self):
        """Social reaction events should link to post."""
        event = self._create_mock_event(
            "social_reaction",
            metadata={"post_id": 789}
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/feed/789"

    def test_content_uploaded_resource_url_with_slug(self):
        """Content upload events should link to content page using slug."""
        event = self._create_mock_event(
            "content_uploaded",
            metadata={
                "content_id": 100,
                "content_category": "documents",
                "content_slug": "my-document"
            }
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/ecosystem/admin/content/documents/my-document"

    def test_content_uploaded_resource_url_without_slug(self):
        """Content upload events should link to content page using ID when no slug."""
        event = self._create_mock_event(
            "content_uploaded",
            metadata={
                "content_id": 100,
                "content_category": "architecture"
            }
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/ecosystem/admin/content/architecture/view/100"

    def test_document_processed_resource_url(self):
        """Document processed events should link to document."""
        event = self._create_mock_event(
            "document_processed",
            metadata={
                "document_id": 200,
                "category": "research"
            }
        )
        ecosystem = self._create_mock_ecosystem("test-eco")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/ecosystem/test-eco/content/research/view/200"

    def test_summary_generated_for_content_resource_url(self):
        """Summary events for content should link to content."""
        event = self._create_mock_event(
            "summary_generated",
            metadata={
                "subject_type": "content",
                "subject_id": 300
            }
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/ecosystem/admin/content/documents/view/300"

    def test_summary_generated_for_non_content_no_url(self):
        """Summary events for non-content should not have resource URL."""
        event = self._create_mock_event(
            "summary_generated",
            metadata={
                "subject_type": "conversation",
                "subject_id": 400
            }
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url is None

    def test_focus_changed_no_resource_url(self):
        """Focus change events should not have resource URL."""
        event = self._create_mock_event(
            "focus_changed",
            metadata={"focus_text": "Working on research"}
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url is None

    def test_avatar_generated_no_resource_url(self):
        """Avatar events should not have resource URL."""
        event = self._create_mock_event("avatar_generated")
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url is None

    def test_no_ecosystem_no_resource_url(self):
        """Events without ecosystem context should not have resource URL."""
        event = self._create_mock_event(
            "social_post_created",
            metadata={"post_id": 123}
        )
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem=None)

        assert result.resource_url is None

    def test_missing_metadata_no_resource_url(self):
        """Events without required metadata should not have resource URL."""
        event = self._create_mock_event(
            "social_post_created",
            metadata={}  # Missing post_id
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url is None

    def test_subject_id_fallback(self):
        """Events should use subject_id as fallback for post_id."""
        event = self._create_mock_event(
            "social_post_created",
            metadata={"subject_id": 999}  # Using subject_id instead of post_id
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/feed/999"

    def test_default_category_for_content(self):
        """Content events should default to 'documents' category."""
        event = self._create_mock_event(
            "content_uploaded",
            metadata={"content_id": 100}  # No category specified
        )
        ecosystem = self._create_mock_ecosystem("admin")
        agents_map = {}

        result = _build_activity_table_item(event, agents_map, ecosystem)

        assert result.resource_url == "/discover/ecosystem/admin/content/documents/view/100"


class TestBuildActivityTableItemMetadata:
    """Tests for metadata handling in activity table items."""

    def _create_mock_event(self, metadata: dict):
        """Helper to create a mock event with metadata."""
        event = MagicMock()
        event.id = 1
        event.timestamp = datetime(2026, 2, 12)
        event.event_type = "test_event"
        event.category = "test"
        event.title = None
        event.summary = None
        event.event_metadata = metadata
        event.agent_id = None
        event.status = "completed"
        return event

    def test_safe_metadata_extraction(self):
        """Only safe metadata fields should be included."""
        event = self._create_mock_event({
            "title": "Safe Title",
            "summary": "Safe Summary",
            "focus_text": "Safe Focus",
            "post_title": "Safe Post Title",
            "content_title": "Safe Content Title",
            "document_title": "Safe Doc Title",
            "post_id": 123,
            "content_id": 456,
            "secret_field": "Should Not Appear",
            "internal_data": "Should Not Appear",
        })

        result = _build_activity_table_item(event, {}, None)

        # Safe fields should be included
        assert result.metadata.get("title") == "Safe Title"
        assert result.metadata.get("post_id") == 123
        assert result.metadata.get("content_id") == 456

        # Unsafe fields should not be included
        assert "secret_field" not in result.metadata
        assert "internal_data" not in result.metadata

    def test_description_from_metadata_title(self):
        """Description should fall back to metadata title fields."""
        event = self._create_mock_event({
            "post_title": "Post Title from Metadata"
        })
        event.title = None
        event.summary = None

        result = _build_activity_table_item(event, {}, None)

        assert result.description == "Post Title from Metadata"
