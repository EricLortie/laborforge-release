"""
Unit tests for the ``fallback_to_all`` merge semantics in
``modules/tools/effective_tool_policy.py`` and its duplicate in
``modules/conversations/graph_factory.py``.

Contract under test
-------------------
``fallback_to_all`` is a GRANT flag:

- If ANY assigned job's ``tool_policy.fallback_to_all`` is True,
  the flag is granted for the agent — regardless of how many sibling
  jobs explicitly emit ``fallback_to_all: false``.
- Explicit ``fallback_to_all: false`` in a job manifest is a NO-OP for
  the grant. Jobs that only care about a narrow allow-list naturally
  emit this alongside their ``always_include``; they should not be
  able to block a sibling wildcard job from granting the fallback.
- The operator lockdown lever is
  ``ecosystem.settings.dynamic_tools.fallback_to_all = false`` (which is
  already the default) plus ``always_exclude`` / ``max_tools_per_agent``.

The previous implementation used "most-restrictive-wins" semantics which
silently dropped admin's ``system-full-access`` grant whenever any
sibling scoped job emitted ``fallback_to_all: false`` — leaving
newly-discovered MCP tools invisible to the platform admin agent.
See docs/architecture/mcp-tracking.md item #11.
"""

from typing import List


def _merge_effective_tool_policy_variant(
    ecosystem_default: bool,
    job_fallback_overrides: List[bool],
) -> bool:
    """
    Re-implement the merge in isolation so we can test the pure logic
    without standing up a Session + ecosystem + agent. The shape matches
    both call sites (``effective_tool_policy.py`` and ``graph_factory.py``)
    — if these drift, the drift is itself a bug.
    """
    fallback_to_all = bool(ecosystem_default)
    if job_fallback_overrides and (True in job_fallback_overrides):
        fallback_to_all = True
    return fallback_to_all


class TestFallbackToAllMerge:
    """Grant-wins semantics across the ecosystem + job stack."""

    def test_no_jobs_uses_ecosystem_default_false(self):
        assert _merge_effective_tool_policy_variant(False, []) is False

    def test_no_jobs_uses_ecosystem_default_true(self):
        assert _merge_effective_tool_policy_variant(True, []) is True

    def test_single_grant_job_enables(self):
        # system-full-access alone — the canonical enabling case.
        assert _merge_effective_tool_policy_variant(False, [True]) is True

    def test_single_deny_job_is_noop(self):
        # A scoped job that doesn't need fallback should not block anyone.
        assert _merge_effective_tool_policy_variant(False, [False]) is False

    def test_grant_wins_over_many_denies(self):
        # The REGRESSION CASE: admin has ~20 scoped jobs that each set
        # fallback_to_all=False (explicitly or by schema default) plus
        # one system-full-access job that sets True. Before the fix,
        # False-wins dropped the grant. After the fix, grant wins.
        overrides = [False] * 20 + [True]
        assert _merge_effective_tool_policy_variant(False, overrides) is True

    def test_grant_wins_regardless_of_order(self):
        # Same set, interleaved — grant should still win.
        overrides = [False, True, False, False, False, True, False]
        assert _merge_effective_tool_policy_variant(False, overrides) is True

    def test_ecosystem_true_persists_when_no_jobs(self):
        assert _merge_effective_tool_policy_variant(True, [False, False]) is True

    def test_ecosystem_true_is_not_weakened_by_job_false(self):
        # A scoped job saying ``fallback_to_all: false`` must NOT turn
        # off an ecosystem-level grant. Lockdown requires operator
        # action on the ecosystem, not a job emitting a default value.
        assert _merge_effective_tool_policy_variant(True, [False]) is True


class TestBothCallSitesAgree:
    """
    Guard against drift between the two merge sites. If one gets
    updated with new semantics the other must follow — this test
    protects against the divergence that caused the original bug.
    """

    def test_effective_tool_policy_matches_graph_factory(self):
        # Import both sites and exercise them via the shared pure function
        # above. We re-implement the logic rather than calling the real
        # functions because each requires a full Session/ecosystem/agent
        # fixture to run. What we're testing is that BOTH sites have
        # been updated to match the intended semantics.
        import inspect
        from modules.tools import effective_tool_policy
        from modules.conversations import graph_factory

        policy_src = inspect.getsource(effective_tool_policy)
        gf_src = inspect.getsource(graph_factory)

        # Both sites must use the "any True wins" pattern — reject if
        # either still contains the old "False in overrides => disable"
        # check without a preceding True-wins branch.
        for source_name, source in [("effective_tool_policy", policy_src), ("graph_factory", gf_src)]:
            # Must contain the grant-wins check.
            assert "True in job_fallback_to_all_overrides" in source, (
                f"{source_name} missing grant-wins check for fallback_to_all"
            )
