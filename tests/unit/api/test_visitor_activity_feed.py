"""Visitor-facing activity feed filters for discover ecosystem profiles."""

from unittest.mock import MagicMock

from modules.api.public.activity import (
    PUBLIC_ACTIVITY_TYPES,
    VISITOR_ACTIVITY_TYPES,
    VISITOR_HIDDEN_ACTIVITY_TYPES,
    _apply_visitor_activity_filters,
)


def test_visitor_activity_types_exclude_operator_noise():
    assert VISITOR_HIDDEN_ACTIVITY_TYPES.issubset(PUBLIC_ACTIVITY_TYPES)
    assert "content_processed" in VISITOR_HIDDEN_ACTIVITY_TYPES
    assert "avatar_activated" in VISITOR_HIDDEN_ACTIVITY_TYPES
    assert "social_post_created" in VISITOR_ACTIVITY_TYPES
    assert "content_uploaded" in VISITOR_ACTIVITY_TYPES


def test_apply_visitor_activity_filters_adds_onboarding_exclusions():
    query = MagicMock()
    filtered = _apply_visitor_activity_filters(query)
    assert filtered is query.filter.return_value
    query.filter.assert_called_once()
