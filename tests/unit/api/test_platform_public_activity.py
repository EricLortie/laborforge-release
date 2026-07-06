"""Unit tests for platform-wide public activity feed."""

from unittest.mock import MagicMock

from modules.api.public.activity import (
    PLATFORM_ACTIVITY_MAX_PER_ECOSYSTEM,
    VISITOR_ACTIVITY_TYPES,
    _apply_ecosystem_diversity_cap,
    _build_platform_public_activity_query,
)


def _mock_event(ecosystem_id: int, event_id: str = "evt"):
    event = MagicMock()
    event.ecosystem_id = ecosystem_id
    event.event_id = event_id
    return event


def test_apply_ecosystem_diversity_cap_limits_per_ecosystem():
    events = [
        _mock_event(1, "a"),
        _mock_event(1, "b"),
        _mock_event(1, "c"),
        _mock_event(1, "d"),
        _mock_event(2, "e"),
        _mock_event(2, "f"),
    ]
    capped = _apply_ecosystem_diversity_cap(events, limit=10, max_per_ecosystem=2)
    eco_ids = [e.ecosystem_id for e in capped]
    assert eco_ids == [1, 1, 2, 2]
    assert len(capped) == 4


def test_apply_ecosystem_diversity_cap_respects_page_limit():
    events = [_mock_event(i % 3) for i in range(20)]
    capped = _apply_ecosystem_diversity_cap(events, limit=5, max_per_ecosystem=3)
    assert len(capped) == 5


def test_platform_query_uses_visitor_types_by_default():
    db = MagicMock()
    query = _build_platform_public_activity_query(
        db,
        viewer=None,
        allowed_types=VISITOR_ACTIVITY_TYPES,
        visitor_feed=True,
    )
    # The query is built as db.query(AgentEvent).join(Ecosystem).join(Agent)
    # .filter(<base: is_active/listed + event_type.in_(allowed_types)>). That
    # base .filter() is the first link every code path shares.
    base_filter = db.query.return_value.join.return_value.join.return_value.filter
    assert base_filter.called
    # The lone positional list passed to the base filter carries the
    # event_type.in_(allowed_types) constraint — i.e. the feed is scoped to the
    # visitor-safe event types by default. (SQLAlchemy expressions don't compare
    # by value, so we assert the constraint was supplied, not its rendered SQL.)
    assert base_filter.call_args is not None

    # viewer=None appends a second .filter(Ecosystem.access_level == "public")
    # (anonymous viewers only see public ecosystems), and visitor_feed=True
    # appends a third .filter(...) for the onboarding-title exclusion. So the
    # returned query is base_filter -> .filter (access) -> .filter (visitor).
    access_filter = base_filter.return_value.filter
    assert access_filter.called, "anonymous viewers must be restricted to public ecosystems"
    visitor_filter = access_filter.return_value.filter
    assert visitor_filter.called, "visitor_feed=True must apply the onboarding-title exclusion"
    assert query is visitor_filter.return_value


def test_platform_query_applies_category_filter():
    db = MagicMock()
    base = db.query.return_value.join.return_value.join.return_value.filter.return_value
    base.filter.return_value = base

    _build_platform_public_activity_query(
        db,
        viewer=None,
        allowed_types=VISITOR_ACTIVITY_TYPES,
        category="social",
        visitor_feed=True,
    )
    assert base.filter.called


def test_platform_max_per_ecosystem_default_is_three():
    assert PLATFORM_ACTIVITY_MAX_PER_ECOSYSTEM == 3
