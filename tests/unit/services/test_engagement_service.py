"""Unit tests for the Engagement spine (P1).

Two layers:
  * the behavioural core — business-day cadence, state schema, nudge/escalation
    decision — pure, exhaustively tested here;
  * EngagementService orchestration — open (with dedupe), record_touch, resolve —
    tested against a mocked campaign provider (no DB).

The JSONB read query in `list_open` is integration-tested separately (needs a
real Postgres); `find_open`'s dedupe-matching logic is tested here by stubbing
`list_open`.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from modules.services.engagement_service import (
    EngagementService,
    EngagementStatus,
    NudgePlan,
    add_business_days,
    apply_touch,
    build_engagement_state,
    is_overdue,
    nudge_plan,
)

UTC = timezone.utc


def _next_weekday(dt: datetime, target: int) -> datetime:
    """Advance dt to the next occurrence of weekday `target` (0=Mon..6=Sun),
    so the calendar arithmetic in tests doesn't depend on my hand-counting."""
    while dt.weekday() != target:
        dt += timedelta(days=1)
    return dt


SEED = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
MONDAY = _next_weekday(SEED, 0)
FRIDAY = MONDAY + timedelta(days=4)


# --------------------------------------------------------------------------- #
# add_business_days
# --------------------------------------------------------------------------- #

class TestAddBusinessDays:
    def test_zero_or_negative_returns_start(self):
        assert add_business_days(MONDAY, 0) == MONDAY
        assert add_business_days(MONDAY, -3) == MONDAY

    def test_one_business_day_from_monday_is_tuesday(self):
        result = add_business_days(MONDAY, 1)
        assert result == MONDAY + timedelta(days=1)
        assert result.weekday() == 1  # Tuesday

    def test_five_business_days_from_monday_skips_one_weekend(self):
        result = add_business_days(MONDAY, 5)
        assert result == MONDAY + timedelta(days=7)  # next Monday
        assert result.weekday() == 0

    def test_one_business_day_from_friday_lands_on_monday(self):
        result = add_business_days(FRIDAY, 1)
        assert result.weekday() == 0  # Monday
        assert result == FRIDAY + timedelta(days=3)

    def test_never_lands_on_a_weekend(self):
        for n in range(1, 15):
            assert add_business_days(FRIDAY, n).weekday() < 5
            assert add_business_days(MONDAY, n).weekday() < 5

    def test_preserves_time_of_day(self):
        result = add_business_days(FRIDAY, 2)
        assert (result.hour, result.minute) == (FRIDAY.hour, FRIDAY.minute)


# --------------------------------------------------------------------------- #
# build_engagement_state
# --------------------------------------------------------------------------- #

class TestBuildEngagementState:
    def _state(self, **overrides):
        kwargs = dict(
            ask_title="Approve the public 'About Eric' piece",
            ask_summary="Buddy drafted it; needs your yes before publishing.",
            human_user_id=1,
            opened_by_agent_id=99,
            now=MONDAY,
            deadline_business_days=5,
            timezone_name="America/Toronto",
            conversation_id=1234,
            thread_id="thread-abc",
            operating_mode="content_creation",
            dedupe_key="about-eric-v1",
        )
        kwargs.update(overrides)
        return build_engagement_state(**kwargs)

    def test_starts_awaiting(self):
        assert self._state()["status"] == EngagementStatus.AWAITING

    def test_deadline_is_business_day_offset(self):
        state = self._state(deadline_business_days=5)
        assert state["deadline_at"] == (MONDAY + timedelta(days=7)).isoformat()

    def test_open_counts_as_first_touch(self):
        state = self._state()
        assert state["nudge"]["count"] == 0
        assert state["nudge"]["last_event_at"] == MONDAY.isoformat()
        assert state["nudge"]["escalated"] is False

    def test_carries_resume_hook_and_posture(self):
        state = self._state()
        assert state["resume"] == {"conversation_id": 1234, "thread_id": "thread-abc"}
        # the owned operating_mode is how posture persists across the effort
        assert state["operating_mode"] == "content_creation"

    def test_carries_dedupe_key_and_human(self):
        state = self._state()
        assert state["dedupe_key"] == "about-eric-v1"
        # human carries the primary recipient + the audience (defaults to [primary]);
        # a reach-out can address many humans, so the audience is first-class here.
        assert state["human"] == {"user_id": 1, "recipients": [1]}

    def test_versioned(self):
        assert self._state()["version"] >= 1


# --------------------------------------------------------------------------- #
# nudge_plan  (the patient cadence)
# --------------------------------------------------------------------------- #

class TestNudgePlan:
    def _awaiting(self, **overrides):
        return build_engagement_state(
            ask_title="t",
            ask_summary="s",
            human_user_id=1,
            opened_by_agent_id=99,
            now=MONDAY,
            deadline_business_days=5,
            timezone_name="UTC",
            conversation_id=1,
            thread_id="th",
            nudge_interval_business_days=2,
            max_nudges=3,
            **overrides,
        )

    def test_not_due_right_after_open(self):
        plan = nudge_plan(self._awaiting(), MONDAY)
        assert plan.action == "none"
        assert plan.reason == "not_due"
        # surfaces when the next reminder is due (2 business days out)
        assert plan.due_at == add_business_days(MONDAY, 2).isoformat()

    def test_due_after_interval_elapses(self):
        state = self._awaiting()
        plan = nudge_plan(state, add_business_days(MONDAY, 2))
        assert plan.action == "nudge"
        assert plan.reason == "due"

    def test_weekend_defers_the_nudge_to_the_next_business_day(self):
        # The engagement is already due (opened Mon, 2-bday interval → due Wed),
        # but the sweep happens to run on Saturday. The nudge must NOT fire on the
        # weekend; it defers until Monday, when a weekday-paced human is reachable.
        state = self._awaiting()
        saturday = MONDAY + timedelta(days=5)
        assert saturday.weekday() == 5
        weekend_plan = nudge_plan(state, saturday)
        assert weekend_plan.action == "none"
        assert weekend_plan.reason == "non_business_day"

        # Same state, evaluated the following Monday → the deferred nudge fires.
        next_monday = MONDAY + timedelta(days=7)
        assert next_monday.weekday() == 0
        assert nudge_plan(state, next_monday).action == "nudge"

    def test_escalates_once_after_max_nudges(self):
        state = self._awaiting()
        state["nudge"]["count"] = 3  # == max_nudges
        state["nudge"]["last_event_at"] = MONDAY.isoformat()
        plan = nudge_plan(state, add_business_days(MONDAY, 2))
        assert plan.action == "escalate"
        assert plan.reason == "max_nudges_reached"

    def test_quiet_after_escalation(self):
        state = self._awaiting()
        state["nudge"]["count"] = 3
        state["nudge"]["escalated"] = True
        state["nudge"]["last_event_at"] = MONDAY.isoformat()
        plan = nudge_plan(state, add_business_days(MONDAY, 10))
        assert plan.action == "none"
        assert plan.reason == "already_escalated"

    def test_resumed_engagement_is_not_nudged(self):
        state = self._awaiting()
        state["status"] = EngagementStatus.RESUMED
        assert nudge_plan(state, add_business_days(MONDAY, 5)).action == "none"

    def test_closed_engagement_is_not_nudged(self):
        state = self._awaiting()
        state["status"] = EngagementStatus.CLOSED
        assert nudge_plan(state, add_business_days(MONDAY, 5)).reason == "not_awaiting"

    def test_non_dict_is_safe(self):
        assert nudge_plan(None, MONDAY) == NudgePlan("none", "not_an_engagement")


# --------------------------------------------------------------------------- #
# apply_touch / is_overdue
# --------------------------------------------------------------------------- #

class TestApplyTouch:
    def _state(self):
        return build_engagement_state(
            ask_title="t", ask_summary="s", human_user_id=1, opened_by_agent_id=99,
            now=MONDAY, deadline_business_days=5, timezone_name="UTC",
            conversation_id=1, thread_id="th",
        )

    def test_increments_count_and_advances_clock(self):
        state = self._state()
        later = add_business_days(MONDAY, 2)
        touched = apply_touch(state, later)
        assert touched["nudge"]["count"] == 1
        assert touched["nudge"]["last_event_at"] == later.isoformat()

    def test_escalated_flag_set_when_requested(self):
        touched = apply_touch(self._state(), MONDAY, escalated=True)
        assert touched["nudge"]["escalated"] is True

    def test_does_not_mutate_original(self):
        state = self._state()
        apply_touch(state, add_business_days(MONDAY, 2))
        assert state["nudge"]["count"] == 0  # original untouched

    def test_repeated_touches_accumulate(self):
        state = self._state()
        for i in range(1, 4):
            state = apply_touch(state, add_business_days(MONDAY, 2 * i))
            assert state["nudge"]["count"] == i


class TestIsOverdue:
    def test_false_before_deadline(self):
        state = build_engagement_state(
            ask_title="t", ask_summary="s", human_user_id=1, opened_by_agent_id=99,
            now=MONDAY, deadline_business_days=5, timezone_name="UTC",
            conversation_id=1, thread_id="th",
        )
        assert is_overdue(state, MONDAY) is False

    def test_true_after_deadline(self):
        state = build_engagement_state(
            ask_title="t", ask_summary="s", human_user_id=1, opened_by_agent_id=99,
            now=MONDAY, deadline_business_days=5, timezone_name="UTC",
            conversation_id=1, thread_id="th",
        )
        assert is_overdue(state, add_business_days(MONDAY, 6)) is True

    def test_missing_deadline_is_not_overdue(self):
        assert is_overdue({}, MONDAY) is False


# --------------------------------------------------------------------------- #
# EngagementService  (orchestration, mocked provider)
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
class TestEngagementServiceOpen:
    def _service(self):
        return EngagementService(db=MagicMock(), ecosystem_id=1)

    async def test_open_creates_campaign_backed_engagement(self):
        service = self._service()
        service.find_open = MagicMock(return_value=None)  # no dedupe hit
        fake_client = SimpleNamespace(create_campaign=AsyncMock(return_value=SimpleNamespace(id="42")))
        service._client = MagicMock(return_value=fake_client)

        result = await service.open_human_decision(
            agent_id=99,
            ask_title="Approve 'About Eric'",
            ask_summary="needs your yes",
            human_user_id=1,
            conversation_id=7,
            thread_id="th-7",
            deadline_business_days=5,
            operating_mode="content_creation",
            dedupe_key="about-eric-v1",
            now=MONDAY,
        )

        assert result["dedupe_skipped"] is False
        assert result["engagement_id"] == "42"
        assert result["status"] == EngagementStatus.AWAITING

        # the campaign carries the engagement state in settings
        request = fake_client.create_campaign.await_args.args[0]
        assert request.lead_agent_id == 99
        engagement = request.settings["engagement"]
        assert engagement["status"] == EngagementStatus.AWAITING
        assert engagement["operating_mode"] == "content_creation"
        assert engagement["deadline_at"] == (MONDAY + timedelta(days=7)).isoformat()

    async def test_open_dedupes_to_existing_open_engagement(self):
        service = self._service()
        service.find_open = MagicMock(
            return_value={"engagement_id": 7, "status": EngagementStatus.AWAITING, "deadline_at": "2026-06-19T09:00:00+00:00"}
        )
        fake_client = SimpleNamespace(create_campaign=AsyncMock())
        service._client = MagicMock(return_value=fake_client)

        result = await service.open_human_decision(
            agent_id=99,
            ask_title="Approve 'About Eric'",
            ask_summary="needs your yes",
            human_user_id=1,
            conversation_id=7,
            thread_id="th-7",
            dedupe_key="about-eric-v1",
            now=MONDAY,
        )

        assert result["dedupe_skipped"] is True
        assert result["engagement_id"] == 7
        fake_client.create_campaign.assert_not_awaited()


@pytest.mark.asyncio
class TestEngagementServiceTouchAndResolve:
    def _service(self):
        return EngagementService(db=MagicMock(), ecosystem_id=1)

    def _state(self):
        return build_engagement_state(
            ask_title="t", ask_summary="s", human_user_id=1, opened_by_agent_id=99,
            now=MONDAY, deadline_business_days=5, timezone_name="UTC",
            conversation_id=1, thread_id="th",
        )

    async def test_record_touch_bumps_nudge(self):
        service = self._service()
        service._read_state = MagicMock(return_value=self._state())
        service._write_state = AsyncMock()

        later = add_business_days(MONDAY, 2)
        result = await service.record_touch(agent_id=99, engagement_id=42, now=later)

        assert result["status"] == "success"
        assert result["nudge"]["count"] == 1
        written = service._write_state.await_args.args[2]
        assert written["nudge"]["last_event_at"] == later.isoformat()

    async def test_record_touch_missing_engagement_errors(self):
        service = self._service()
        service._read_state = MagicMock(return_value=None)
        service._write_state = AsyncMock()
        result = await service.record_touch(agent_id=99, engagement_id=999)
        assert result["status"] == "error"
        service._write_state.assert_not_awaited()

    async def test_resolve_closes_with_decision(self):
        service = self._service()
        service._read_state = MagicMock(return_value=self._state())
        service._write_state = AsyncMock()

        result = await service.resolve(
            agent_id=99, engagement_id=42, decision="approved", reason="looks great", now=MONDAY,
        )

        assert result["status"] == "success"
        assert result["decision"] == "approved"
        written = service._write_state.await_args.args[2]
        assert written["status"] == EngagementStatus.CLOSED
        assert written["resolution"]["decision"] == "approved"
        assert written["resolution"]["reason"] == "looks great"


class TestFindOpenDedupe:
    """find_open's matching logic, with list_open stubbed (the JSONB query
    itself is integration-tested)."""

    def test_matches_dedupe_key(self):
        service = EngagementService(db=MagicMock(), ecosystem_id=1)
        service.list_open = MagicMock(
            return_value=[
                {"engagement_id": 1, "dedupe_key": "other"},
                {"engagement_id": 2, "dedupe_key": "about-eric-v1"},
            ]
        )
        match = service.find_open(agent_id=99, dedupe_key="about-eric-v1")
        assert match["engagement_id"] == 2

    def test_no_match_returns_none(self):
        service = EngagementService(db=MagicMock(), ecosystem_id=1)
        service.list_open = MagicMock(return_value=[{"engagement_id": 1, "dedupe_key": "other"}])
        assert service.find_open(agent_id=99, dedupe_key="about-eric-v1") is None

    def test_empty_dedupe_key_returns_none(self):
        service = EngagementService(db=MagicMock(), ecosystem_id=1)
        service.list_open = MagicMock(return_value=[{"engagement_id": 1, "dedupe_key": ""}])
        assert service.find_open(agent_id=99, dedupe_key="") is None
