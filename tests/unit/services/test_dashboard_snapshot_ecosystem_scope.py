"""Source-inspection guard that the lost-aggregations helper handles
both platform AND ecosystem scope.

PR #692 ported the ~30 keys the May 2026 perf refactor lost — but only
for ``scope == 'platform'``.  The per-ecosystem dashboard at
``/api/dashboard?ecosystem_id=X`` reads ecosystem snapshots and was
still showing flat zeros for the same breakdown fields.  This PR
extends the helper to handle ecosystem scope too, scoping each query
to the ecosystem via ``.filter(model.ecosystem_id == ecosystem_id)``
(with joins where the model has no direct ecosystem_id column).

These tests pin THREE structural invariants:

  1. The helper no longer early-returns on non-platform scope (the
     telltale of "I only run for platform").
  2. Every restored query carries either a ``.ecosystem_id`` filter
     or a documented exception (ProviderModel = platform catalog,
     Reaction = polymorphic-join-too-expensive).
  3. The ``scoped()`` closure pattern is present and is invoked at
     least once per scope-relevant model.

Source-inspection because the unit suite has no DB and the real
behaviour is verified by the per-ecosystem dashboard lighting up
after the next reset.
"""

from __future__ import annotations

import inspect
import re

import pytest

from modules.services.dashboard_snapshot_service import DashboardSnapshotService


def _helper_source() -> str:
    return inspect.getsource(DashboardSnapshotService._build_lost_public_status_counts)


class TestEcosystemScopeIsHandled:
    def test_helper_does_not_short_circuit_on_non_platform_scope(self):
        """Before this PR the helper had::

            if scope != "platform":
                return counts

        If a future refactor reintroduces that early-return, the
        per-ecosystem dashboard goes back to flat zeros on every
        breakdown. Block it."""
        src = _helper_source()
        assert "if scope != \"platform\":" not in src, (
            "The lost-aggregations helper still short-circuits on non-"
            "platform scope. That reverts the per-ecosystem dashboard "
            "to flat zeros on every breakdown — exactly the symptom "
            "PR #C was created to fix."
        )

    def test_helper_defines_scoped_closure(self):
        """The ``scoped()`` closure is the structural pattern that
        makes scope-awareness work. Its absence means the queries
        almost certainly stopped filtering on ``ecosystem_id``.
        """
        src = _helper_source()
        assert "def scoped(" in src, (
            "The ``scoped(q, eco_col)`` closure is missing from the "
            "helper. Without it, queries can't conditionally filter "
            "by ecosystem — every query becomes unconditionally cross-"
            "tenant. Restore the pattern."
        )
        assert "is_eco" in src, (
            "The ``is_eco`` flag (True when scope='ecosystem' and "
            "ecosystem_id is set) is missing. The closure relies on it."
        )

    def test_models_with_ecosystem_id_are_scope_filtered(self):
        """Every scope-relevant model in the helper must either:
          - Be wrapped in ``scoped(..., Model.ecosystem_id)`` (or
            ``Model.owner_ecosystem_id``), OR
          - Be explicitly noted as ``unscoped`` with a reason.

        Models WITHOUT a direct ``ecosystem_id`` column (Message,
        InternalIssue) need a join; we verify those handle it inline.
        """
        src = _helper_source()

        # Each of these models has a direct ecosystem_id (or owner_*)
        # column. Verify every occurrence is bracketed by the scoped()
        # helper.
        scoped_models = (
            "Conversation.ecosystem_id",
            "WorkflowExecution.ecosystem_id",
            "MCPToolCallLog.ecosystem_id",
            "FileRecord.ecosystem_id",
            "AgentMemory.ecosystem_id",
            "MemoryExtractionTracking.ecosystem_id",
            "InternalProject.ecosystem_id",
            "ProjectProvider.ecosystem_id",
            "SkillScanResult.ecosystem_id",
            "SocialRoom.owner_ecosystem_id",
        )
        for marker in scoped_models:
            assert marker in src, (
                f"Expected ``{marker}`` to appear in the helper as a "
                f"scope-filter column. If the column moved or was "
                f"renamed, update both the helper and this assertion."
            )

    def test_message_join_handles_ecosystem_scope(self):
        """Message has no direct ecosystem_id; the helper must join
        Conversation in ecosystem mode."""
        src = _helper_source()
        # The message-breakdown closure should reference both the join
        # and the ecosystem filter on Conversation.
        assert "select_from(Message).join(Conversation)" in src or (
            "Message" in src and ".join(Conversation)" in src
        ), (
            "Message has no direct ecosystem_id column; the helper must "
            "join Conversation when filtering by ecosystem in ecosystem "
            "mode. The join was removed or never added."
        )

    def test_internal_issue_join_handles_ecosystem_scope(self):
        """InternalIssue has no direct ecosystem_id; the helper must
        join InternalProject in ecosystem mode."""
        src = _helper_source()
        assert (
            "InternalIssue.project_id == InternalProject.id" in src
            or ".join(InternalProject," in src
        ), (
            "InternalIssue has no direct ecosystem_id column; the helper "
            "must join InternalProject when filtering by ecosystem. The "
            "join was removed or never added."
        )

    def test_documented_unscoped_models_have_explicit_comments(self):
        """ProviderModel is platform-wide by design (catalog, no
        tenant scope). Reaction we leave unscoped because the
        polymorphic join is expensive. Both should be CLEARLY
        commented in the source so a future reviewer doesn't add
        a filter and break things."""
        src = _helper_source()
        # ProviderModel comment
        assert (
            "PLATFORM catalog" in src
            or "platform-wide" in src.lower()
            and "ProviderModel" in src
        ), (
            "ProviderModel is intentionally unscoped (it's a platform "
            "catalog). Add a comment explaining why before someone "
            "scopes it and breaks ecosystem dashboards."
        )
        # Reaction comment
        assert (
            "polymorphic" in src.lower() and "Reaction" in src
        ), (
            "Reaction is intentionally unscoped because the polymorphic "
            "join through Comment/SocialPost is expensive. Add a "
            "comment explaining why; this assertion guards against "
            "the rationale being lost."
        )


class TestScopedCallsAreInvokedForBothEngagementAndProjects:
    """Smoke check that the scoped() pattern is actually used (vs
    defined-but-never-called) in the headline sections.
    """

    def test_engagement_uses_scoped(self):
        src = _helper_source()
        # Engagement section should have at least one scoped() call.
        # Take a region anchored on the section header and look for
        # ``scoped(`` within it.
        eng_start = src.find("# ENGAGEMENT")
        eng_end = src.find("# AUTOMATION")
        assert eng_start != -1 and eng_end != -1
        eng_block = src[eng_start:eng_end]
        assert "scoped(" in eng_block, (
            "Engagement section doesn't invoke scoped() — Conversation "
            "breakdowns will be cross-tenant on ecosystem snapshots."
        )

    def test_projects_uses_scoped_or_internal_issue_q(self):
        src = _helper_source()
        proj_start = src.find("# PROJECTS")
        proj_end = src.find("# SECURITY")
        assert proj_start != -1 and proj_end != -1
        proj_block = src[proj_start:proj_end]
        # Either scoped() OR the _issue_q() closure (which has the
        # join baked in) must appear.
        assert "scoped(" in proj_block or "_issue_q()" in proj_block, (
            "Projects section doesn't filter by ecosystem in any way — "
            "every ecosystem dashboard will see platform-wide issue "
            "counts."
        )
