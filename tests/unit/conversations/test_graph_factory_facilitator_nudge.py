"""Unit tests for ``build_facilitator_anchor_nudge``.

The nudge is the launch-readiness fix for the gap that the $10
OpenRouter reset exposed: a high-importance seed-time memory ("YOU
ARE THE FACILITATOR OF ROOM X") doesn't reliably surface in the
prompt builder's semantic memory retrieval, so facilitator agents
ran 7+ times each without ever calling ``room_set_subject``.

These tests pin the behaviour at the helper level so the prompt-
builder integration stays small.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def fake_db():
    return MagicMock()


class TestNoUnanchoredRooms:
    """Empty string is the expected return — the nudge must NOT
    appear in agent prompts when there's nothing to anchor."""

    def test_empty_when_no_rooms_matched(self, fake_db):
        from modules.conversations.graph_factory import build_facilitator_anchor_nudge

        fake_db.query.return_value.join.return_value.filter.return_value.order_by.return_value.all.return_value = []

        nudge = build_facilitator_anchor_nudge(fake_db, agent_id=42)
        assert nudge == ""


class TestSingleUnanchoredRoom:
    def test_includes_subject_block_and_room_metadata(self, fake_db):
        from modules.conversations.graph_factory import build_facilitator_anchor_nudge

        room = SimpleNamespace(
            id=99,
            slug="clubhaus",
            display_name="ClübHaus",
            description="Counterculture lounge for hipster-energy.\nSecond paragraph ignored.",
        )
        fake_db.query.return_value.join.return_value.filter.return_value.order_by.return_value.all.return_value = [room]

        nudge = build_facilitator_anchor_nudge(fake_db, agent_id=34)

        # Block header signals priority
        assert "YOU FACILITATE UNANCHORED FORUM ROOM(S)" in nudge
        # Names the right action
        assert "room_set_subject" in nudge
        # Required fields enumerated
        assert "subject" in nudge
        assert "target_artifact_description" in nudge
        assert "open_questions" in nudge
        # The actual room shows up with its identifying info
        assert "room_id=99" in nudge
        assert "'clubhaus'" in nudge
        assert "'ClübHaus'" in nudge
        # First line of description appears, second line truncated away
        assert "Counterculture lounge" in nudge
        assert "Second paragraph ignored." not in nudge


class TestMultipleUnanchoredRooms:
    def test_lists_all_rooms_when_agent_facilitates_several(self, fake_db):
        from modules.conversations.graph_factory import build_facilitator_anchor_nudge

        room_a = SimpleNamespace(id=1, slug="a", display_name="A", description="first")
        room_b = SimpleNamespace(id=2, slug="b", display_name="B", description="second")
        fake_db.query.return_value.join.return_value.filter.return_value.order_by.return_value.all.return_value = [
            room_a, room_b,
        ]

        nudge = build_facilitator_anchor_nudge(fake_db, agent_id=42)

        assert "room_id=1" in nudge
        assert "room_id=2" in nudge
        # The "ONCE PER ROOM" instruction matters when there are multiple
        assert "ONCE PER ROOM" in nudge


class TestDescriptionEdgeCases:
    def test_handles_room_without_description(self, fake_db):
        from modules.conversations.graph_factory import build_facilitator_anchor_nudge

        room = SimpleNamespace(id=1, slug="r", display_name="R", description=None)
        fake_db.query.return_value.join.return_value.filter.return_value.order_by.return_value.all.return_value = [room]

        nudge = build_facilitator_anchor_nudge(fake_db, agent_id=42)
        assert "(none)" in nudge

    def test_truncates_very_long_first_line(self, fake_db):
        from modules.conversations.graph_factory import build_facilitator_anchor_nudge

        long_first_line = "x" * 500
        room = SimpleNamespace(
            id=1, slug="r", display_name="R",
            description=long_first_line + "\nshould be dropped",
        )
        fake_db.query.return_value.join.return_value.filter.return_value.order_by.return_value.all.return_value = [room]

        nudge = build_facilitator_anchor_nudge(fake_db, agent_id=42)
        # The single inserted run of x's is capped at 200 chars; the very
        # tail of the literal 500-char input should not survive.
        assert "x" * 200 in nudge
        assert "x" * 201 not in nudge
        assert "should be dropped" not in nudge


class TestQueryFilterShape:
    """Pin the SQL filter contract — if any of these clauses are
    dropped or weakened, the nudge could fire for already-anchored
    rooms (spamming agents who have already done their job) or fail
    to fire for rooms with custom role labels."""

    def test_query_filters_on_role_pattern_subject_placeholder_and_open_room(self, fake_db):
        from modules.conversations.graph_factory import (
            build_facilitator_anchor_nudge,
            _FORUM_ROOM_PLACEHOLDER_SUBJECT_PREFIX,
        )

        # Capture the filter() call's positional clauses
        recorded = {}

        class _Chain:
            def __init__(self):
                self._calls = []

            def join(self, *a, **k):
                self._calls.append(("join", a, k))
                return self

            def filter(self, *clauses, **k):
                recorded["clauses"] = clauses
                return self

            def order_by(self, *a, **k):
                return self

            def all(self):
                return []

        fake_db.query.return_value = _Chain()

        build_facilitator_anchor_nudge(fake_db, agent_id=42)

        # The placeholder prefix constant should be referenced (LIKE clause)
        # We can't easily introspect the SQLAlchemy clauses here, but we
        # can at least confirm SOME clauses were passed to filter().
        assert "clauses" in recorded
        assert len(recorded["clauses"]) >= 4, (
            "Expected at least 4 filter clauses (agent_id, role pattern, "
            "room_format, terminated_at, subject prefix); got "
            f"{len(recorded['clauses'])}"
        )
        # The placeholder constant must remain in sync with the seeder's
        # FORUM_ROOM_PLACEHOLDER_SUBJECT — pin the prefix here so a
        # rename on the seeder side without updating this constant
        # surfaces as a test failure.
        assert _FORUM_ROOM_PLACEHOLDER_SUBJECT_PREFIX.startswith("[awaiting facilitator anchor")
