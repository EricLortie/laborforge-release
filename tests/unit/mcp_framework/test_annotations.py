"""
Tests for MCP Tool Annotations.

Tests the MCP 2025-11-25 tool annotations and behavior hints.
"""

import pytest
from modules.mcp_servers._framework.annotations import (
    ToolAnnotations,
    ResourceAnnotations,
    DurationEstimate,
    AudienceType,
    PriorityLevel,
    ANNOTATIONS_READ_ONLY,
    ANNOTATIONS_DESTRUCTIVE,
    ANNOTATIONS_LONG_RUNNING,
)


class TestToolAnnotations:
    """Tests for ToolAnnotations dataclass."""

    def test_default_annotations(self):
        """Test default annotation values."""
        annotations = ToolAnnotations()

        assert annotations.progress is False
        assert annotations.confirmationRequired is False
        assert annotations.estimatedDuration == DurationEstimate.FAST
        assert annotations.readOnly is False
        assert annotations.destructive is False

    def test_custom_annotations(self):
        """Test custom annotation values."""
        annotations = ToolAnnotations(
            progress=True,
            confirmationRequired=True,
            estimatedDuration=DurationEstimate.SLOW,
            destructive=True,
            category="database",
            tags=["write", "admin"],
        )

        assert annotations.progress is True
        assert annotations.confirmationRequired is True
        assert annotations.estimatedDuration == DurationEstimate.SLOW
        assert annotations.destructive is True
        assert annotations.category == "database"
        assert "write" in annotations.tags

    def test_to_dict_minimal(self):
        """Test to_dict with default values (minimal output)."""
        annotations = ToolAnnotations()
        result = annotations.to_dict()

        # Default values should not be included
        assert "progress" not in result
        assert "estimatedDuration" not in result
        assert result == {}

    def test_to_dict_full(self):
        """Test to_dict with all values set."""
        annotations = ToolAnnotations(
            progress=True,
            confirmationRequired=True,
            estimatedDuration=DurationEstimate.SLOW,
            destructive=True,
            cacheable=True,
            cacheMaxAge=300,
            category="test",
            tags=["a", "b"],
            rateLimit=10,
        )
        result = annotations.to_dict()

        assert result["progress"] is True
        assert result["confirmationRequired"] is True
        assert result["estimatedDuration"] == "slow"
        assert result["destructive"] is True
        assert result["cacheable"] is True
        assert result["cacheMaxAge"] == 300
        assert result["category"] == "test"
        assert result["tags"] == ["a", "b"]
        assert result["rateLimit"] == 10

    def test_preset_read_only(self):
        """Test read-only preset."""
        assert ANNOTATIONS_READ_ONLY.readOnly is True
        assert ANNOTATIONS_READ_ONLY.idempotent is True
        assert ANNOTATIONS_READ_ONLY.cacheable is True

    def test_preset_destructive(self):
        """Test destructive preset."""
        assert ANNOTATIONS_DESTRUCTIVE.destructive is True
        assert ANNOTATIONS_DESTRUCTIVE.confirmationRequired is True
        assert ANNOTATIONS_DESTRUCTIVE.idempotent is False

    def test_preset_long_running(self):
        """Test long-running preset."""
        assert ANNOTATIONS_LONG_RUNNING.progress is True
        assert ANNOTATIONS_LONG_RUNNING.estimatedDuration == DurationEstimate.SLOW


class TestResourceAnnotations:
    """Tests for ResourceAnnotations dataclass."""

    def test_default_resource_annotations(self):
        """Test default resource annotation values."""
        annotations = ResourceAnnotations()

        assert annotations.audience is None
        assert annotations.priority == PriorityLevel.NORMAL
        assert annotations.lastModified is None

    def test_custom_resource_annotations(self):
        """Test custom resource annotation values."""
        annotations = ResourceAnnotations(
            audience=[AudienceType.USER, AudienceType.ASSISTANT],
            priority=PriorityLevel.HIGH,
            lastModified="2025-01-01T00:00:00Z",
            size=1024,
        )

        assert AudienceType.USER in annotations.audience
        assert annotations.priority == PriorityLevel.HIGH
        assert annotations.size == 1024

    def test_resource_annotations_to_dict(self):
        """Test resource annotations to_dict."""
        annotations = ResourceAnnotations(
            audience=[AudienceType.USER],
            priority=PriorityLevel.URGENT,
            lastModified="2025-01-01T00:00:00Z",
            size=2048,
            thumbnail="ui://server/thumb.png",
        )
        result = annotations.to_dict()

        assert result["audience"] == ["user"]
        assert result["priority"] == "urgent"
        assert result["lastModified"] == "2025-01-01T00:00:00Z"
        assert result["size"] == 2048
        assert result["thumbnail"] == "ui://server/thumb.png"


class TestDurationEstimate:
    """Tests for DurationEstimate enum."""

    def test_duration_values(self):
        """Test duration estimate values."""
        assert DurationEstimate.INSTANT.value == "instant"
        assert DurationEstimate.FAST.value == "fast"
        assert DurationEstimate.MODERATE.value == "moderate"
        assert DurationEstimate.SLOW.value == "slow"
        assert DurationEstimate.LONG.value == "long"
