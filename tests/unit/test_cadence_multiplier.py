"""Unit tests for the seed cadence multiplier (configurable-seed tempo knob).

`scheduling.cadence_multiplier` scales FREQUENCY-bearing cadences (cron `*/N`
steps and `interval:Nunit` forms) so an operator can dial the autonomous tempo
of a deployment from a single seed value — without hand-editing every job's
cron. Absolute clock crons (`0 7 * * *`) must pass through unchanged.
"""

import pytest

from modules.seeding.profile_schedule_overrides import (
    scale_cadence_expression,
    scale_cadence_value,
)


@pytest.mark.parametrize(
    "expr,mult,want",
    [
        # Step crons scale (sparser when >1, denser when <1).
        ("0 */6 * * *", 2.0, "0 */12 * * *"),
        ("0 */6 * * *", 0.5, "0 */3 * * *"),
        ("30 */3 * * *", 2.0, "30 */6 * * *"),
        # Interval forms scale on the numeric component.
        ("interval:10m", 3.0, "interval:30m"),
        ("interval:30m", 2.0, "interval:60m"),
        # Absolute clock crons are NOT a frequency — pass through untouched.
        ("0 7 * * *", 2.0, "0 7 * * *"),
        ("0 14 * * 3", 4.0, "0 14 * * 3"),
        ("0 8,20 * * *", 3.0, "0 8,20 * * *"),
        # Unit multiplier is a no-op.
        ("0 */6 * * *", 1.0, "0 */6 * * *"),
    ],
)
def test_scale_cadence_expression(expr, mult, want):
    assert scale_cadence_expression(expr, mult) == want


def test_step_value_clamps_to_field_ceiling():
    # every-12h x3 would be */36h, which exceeds the 23 hour-field ceiling.
    assert scale_cadence_expression("0 */12 * * *", 3.0) == "0 */23 * * *"


def test_step_never_drops_below_one():
    # Aggressive densification must not produce */0 (invalid cron).
    assert scale_cadence_expression("0 */2 * * *", 0.1) == "0 */1 * * *"


def test_scale_cadence_value_handles_carrier_dicts():
    assert scale_cadence_value({"cron": "0 */6 * * *"}, 2.0) == {"cron": "0 */12 * * *"}
    assert scale_cadence_value({"interval": "interval:10m"}, 3.0) == {"interval": "interval:30m"}
    # schedule_override (platform-task carrier key) is scaled too.
    assert scale_cadence_value({"schedule_override": "0 */4 * * *"}, 2.0) == {
        "schedule_override": "0 */8 * * *"
    }


def test_scale_cadence_value_passthrough_for_non_carriers():
    assert scale_cadence_value(None, 2.0) is None
    assert scale_cadence_value(42, 2.0) == 42
    # Fixed cron inside a dict is preserved.
    assert scale_cadence_value({"cron": "0 7 * * *"}, 5.0) == {"cron": "0 7 * * *"}
