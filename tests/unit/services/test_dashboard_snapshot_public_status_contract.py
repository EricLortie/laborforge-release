"""Contract test: every key the public /status reader pulls from
``dashboard_snapshot.counts`` must be produced by the snapshot generator.

Background — June 2026 status-page audit
----------------------------------------

Commit ``9c1c841a1`` (May 2026, "perf(public): faster status from
snapshots and lighter checks") swapped ``/api/public/status`` from
live SQL aggregation to a snapshot-read pattern.  Easy entity totals
were ported into ``DashboardSnapshotService`` but a swathe of breakdown
aggregations were not — ``messages_from_users``,
``conversations_last_24h``, ``tool_calls_successful``,
``workflow_runs``, ``models_total``, the full memory breakdown, and
the issue status/priority dicts among them.  The reader still asked
for those keys; the generator just stopped producing them.  Result:
zero on every missing field.

This test pins the contract going forward.  It:

  1. Parses ``modules/api/public/status.py`` for every call to
     ``_count_from_snapshot`` / ``_float_from_snapshot`` /
     ``_dict_from_snapshot`` / ``_list_from_snapshot`` inside
     ``_build_public_platform_stats_from_snapshot`` and extracts the
     literal key name passed.
  2. Parses ``modules/services/dashboard_snapshot_service.py`` for
     every ``counts["<key>"] = ...`` and ``counts.update(...)`` (the
     latter via the helper method names it calls — followed into
     their bodies for ``counts["<key>"]`` assignments).
  3. Diffs.  Any reader-expected key that the generator never sets
     fails the test with a clear message.

The test deliberately uses regex-based source inspection rather than
running the generator end-to-end — the unit suite has no DB session
and even if it did, an empty test DB would return ``0`` for every
key whether the generator produced it or not.  Source presence is
the contract we actually want to lock.

Some keys are computed from joins/group-bys that don't pattern-match
``counts["x"] =`` (e.g. set via ``counts.update(_safe_call(...))``).
The ``KNOWN_PRODUCED_VIA_HELPERS`` whitelist below covers those.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Set

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
READER_FILE = REPO_ROOT / "modules" / "api" / "public" / "status.py"
GENERATOR_FILE = REPO_ROOT / "modules" / "services" / "dashboard_snapshot_service.py"


# ---------------------------------------------------------------------------
# Reader extraction
# ---------------------------------------------------------------------------


_READER_BUILDER_FN = "_build_public_platform_stats_from_snapshot"
_READER_HELPERS = (
    "_count_from_snapshot",
    "_float_from_snapshot",
    "_dict_from_snapshot",
    "_list_from_snapshot",
)


def _extract_reader_function_body() -> str:
    text = READER_FILE.read_text(encoding="utf-8")
    needle = f"def {_READER_BUILDER_FN}("
    start = text.find(needle)
    if start == -1:
        pytest.skip(
            f"{_READER_BUILDER_FN} not found in {READER_FILE} — "
            "if the function was renamed, update this test."
        )
    # Crude but reliable: read until the next top-level ``def `` that
    # starts at column 0.  Good enough for source-inspection contract.
    rest = text[start:]
    next_top_level = re.search(r"\n(def |class )", rest[len(needle):])
    end = (len(needle) + next_top_level.start()) if next_top_level else len(rest)
    return rest[:end]


def _extract_reader_expected_keys() -> Set[str]:
    body = _extract_reader_function_body()
    keys: Set[str] = set()
    # Pattern: _<verb>_from_snapshot(counts, "<key>", ...)
    pattern = re.compile(
        r"\b(?:" + "|".join(map(re.escape, _READER_HELPERS)) + r")\s*\(\s*counts\s*,\s*['\"]([A-Za-z0-9_]+)['\"]"
    )
    for m in pattern.finditer(body):
        keys.add(m.group(1))
    return keys


# ---------------------------------------------------------------------------
# Generator extraction
# ---------------------------------------------------------------------------


def _extract_generator_assigned_keys() -> Set[str]:
    """Every ``counts["<key>"]`` left-hand side in the generator file.

    Cast a wide net — we don't try to attribute which helper sets which
    key, just whether anywhere in the file SOMETHING writes that key.
    """
    text = GENERATOR_FILE.read_text(encoding="utf-8")
    keys: Set[str] = set()
    # counts["x"] = ...
    for m in re.finditer(r'counts\[\s*["\']([A-Za-z0-9_]+)["\']\s*\]\s*=', text):
        keys.add(m.group(1))
    # counts["x"] += ...
    for m in re.finditer(r'counts\[\s*["\']([A-Za-z0-9_]+)["\']\s*\]\s*\+=', text):
        keys.add(m.group(1))
    # counts[f"<prefix>_{var}"] — flag the dynamic ones manually
    # (handled by KNOWN_PRODUCED_VIA_DYNAMIC_F_STRINGS below)
    return keys


# Keys produced through helper methods or dynamic name composition that
# the simple ``counts["x"] =`` regex doesn't catch.  These are KNOWN to
# be set at runtime — explicitly whitelisted with a note for the next
# maintainer about where they live.
KNOWN_PRODUCED_VIA_HELPERS = {
    # Set in _build_engagement_counts via assignment from a metrics object
    "content_comments_total",
    "content_reactions_total",
    "engagement_events_total",
    "active_discussions",
    "trending_content",
    "agent_mentions_total",
    "engagement_rate",
    "comments_by_subject_type",
    "reactions_by_type",
    "top_engaged_content",
    # Set via the dynamic ``f"tasks_{status}"`` loop in _compute_counts
    "tasks_scheduled",
    "tasks_running",
    "tasks_completed",
    "tasks_failed",
    "tasks_pending",
    "tasks_cancelled",
    "tasks_paused",
    # Set via the dynamic ``f"security_scans_{target_type}"`` loop in
    # _build_security_scan_counts
    "security_scans_tool_schema",
    "security_scans_install_command",
    "security_scans_runtime_args",
    "security_scans_server_config",
    # Aliased in _build_public_platform_stats_from_snapshot — derived
    # from other keys, not stored directly
    "agents_total",
    "agents_enabled",
    # Set in _build_org_structure_counts (platform scope only)
    "org_roles_total",
    "org_roles_platform",
    "org_roles_ecosystem",
    "org_roles_strategic",
    "org_roles_tactical",
    "org_roles_reactive",
    "org_role_installs",
    "org_role_assignments",
    "org_agents_with_roles",
    "org_primary_assignments",
    "org_backup_assignments",
    "org_filled_roles",
    "org_covered_roles",
    "org_understaffed_roles",
    "org_vacant_roles",
    "org_coverage_percent",
    "org_fill_percent",
    "org_active_delegations",
}


# Keys the public reader asks for that we deliberately leave unset
# because the answer is intentionally derived from another column or
# is computationally expensive for marginal user benefit.  Document
# WHY each one is here.
DELIBERATELY_UNSET_KEYS = {
    # Joined aggregate over MCPToolCallLog -> MCPServerInstance ->
    # MCPServerDefinition; expensive on a heavily-used surface and
    # the reader already returns {} via _dict_from_snapshot default.
    "tool_calls_by_category",
    # Derived from agents_total - agents_enabled in the reader
    # itself; never stored directly.
    "agents_disabled",
    # Scheduled task enable count is read from a different surface
    # (cascading config), not the dashboard snapshot.
    "scheduled_tasks_enabled",
}


# ---------------------------------------------------------------------------
# The contract test
# ---------------------------------------------------------------------------


class TestPublicStatusSnapshotContract:
    """The snapshot generator must set every key the public reader asks for.

    When this test fails it usually means one of:
      1. The public reader was extended with a new key but the generator
         wasn't updated — add the aggregation to
         ``_build_lost_public_status_counts`` (or its appropriate sibling).
      2. A key was added to the generator but assigned dynamically (loop /
         helper) such that the simple regex misses it — add it to
         ``KNOWN_PRODUCED_VIA_HELPERS`` with a one-line note about where it's
         actually set.
      3. A key is intentionally unset (derived in the reader, served from a
         different surface, too expensive) — add it to
         ``DELIBERATELY_UNSET_KEYS`` with a one-line WHY.

    Do NOT just append to ``DELIBERATELY_UNSET_KEYS`` to silence the test.
    The point is the contract.
    """

    def test_every_reader_key_is_produced_by_generator(self):
        expected = _extract_reader_expected_keys()
        if not expected:
            pytest.skip(
                f"No reader keys extracted from {READER_FILE}; the regex "
                "probably stopped matching after a refactor — update this test."
            )
        produced = _extract_generator_assigned_keys() | KNOWN_PRODUCED_VIA_HELPERS

        missing = expected - produced - DELIBERATELY_UNSET_KEYS

        assert not missing, (
            "The public /status reader asks for these snapshot keys but the "
            "generator never sets them. They'll silently return 0 on every "
            "request:\n\n  - "
            + "\n  - ".join(sorted(missing))
            + "\n\nFix options:\n"
            "  * Add the aggregation to "
            "modules/services/dashboard_snapshot_service.py — usually in "
            "_build_lost_public_status_counts (the home for keys lost in the "
            "May 2026 perf refactor).\n"
            "  * If the key IS set but dynamically (loop / helper that the "
            "regex misses), add it to KNOWN_PRODUCED_VIA_HELPERS in this "
            "test file with a note about where.\n"
            "  * If the key is intentionally unset, add it to "
            "DELIBERATELY_UNSET_KEYS with a one-line WHY."
        )

    def test_reader_extraction_finds_known_keys(self):
        """Sanity: confirm the regex actually finds something. If the
        reader file gets reshaped (e.g. switches to a config-driven
        approach) this would silently pass the contract test above
        because ``expected`` would be empty.
        """
        expected = _extract_reader_expected_keys()
        # A handful of canonical keys we know the reader has asked for
        # since the perf refactor. If any of these go missing, the
        # extraction logic broke.
        for canary in (
            "memories_total",
            "conversations_total",
            "messages_from_users",
            "workflow_runs",
            "models_total",
        ):
            assert canary in expected, (
                f"Reader extraction did not pick up canary key {canary!r}; "
                f"the regex in this test is probably stale relative to the "
                f"reader file shape."
            )

    def test_generator_extraction_finds_known_keys(self):
        """Sanity: confirm the generator regex finds the keys we just
        added in this PR. Catches accidental refactoring of the helper
        before someone updates this test.
        """
        produced = _extract_generator_assigned_keys() | KNOWN_PRODUCED_VIA_HELPERS
        for canary in (
            "memories_total",
            "conversations_total",
            # Keys this PR adds — if these stop being detected, the
            # PR's main payload regressed.
            "messages_from_users",
            "tool_calls_successful",
            "workflow_runs",
            "models_total",
            "providers_total",
            "memories_by_category",
            "issues_by_status",
        ):
            assert canary in produced, (
                f"Generator extraction did not pick up canary key {canary!r}. "
                f"Either the PR's main payload regressed, or the regex in "
                f"this test stopped matching the generator's shape."
            )

    def test_platform_snapshot_includes_composition_blob(self):
        """Platform snapshot must precompute public composition for /stats."""
        text = GENERATOR_FILE.read_text(encoding="utf-8")
        assert '"composition": platform_composition' in text or '"composition":' in text
        assert "build_public_platform_composition_summary" in text

    def test_deliberately_unset_keys_actually_in_reader(self):
        """Don't let DELIBERATELY_UNSET_KEYS rot — every entry there
        should still actually be a reader key, otherwise it's noise.
        """
        expected = _extract_reader_expected_keys()
        stale = DELIBERATELY_UNSET_KEYS - expected
        # tasks_total, agents_total etc. are aliased and might not appear
        # exactly in the regex match; allow a small set of derived ones.
        derived_aliases = {"agents_total", "agents_disabled", "agents_enabled"}
        actually_stale = stale - derived_aliases
        assert not actually_stale, (
            "DELIBERATELY_UNSET_KEYS contains entries the reader no longer "
            "asks for — clean them up:\n  - " + "\n  - ".join(sorted(actually_stale))
        )
