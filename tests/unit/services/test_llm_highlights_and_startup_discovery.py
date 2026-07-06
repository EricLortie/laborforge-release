"""Source-contract tests for three correctness items shipped together.

1. **Startup MCP tool discovery is actually wired into the API startup
   sequence.** The function `startup_mcp_tool_discovery` has existed in
   `modules/startup_hooks.py` for a while and is correctly designed
   (env-gated, seeding-gated, retry-with-backoff). But it was never
   imported or invoked from `runtime/api.py`, so freshly-booted APIs
   left the MCPDiscoveredTool cache empty until lazy per-agent
   requests trickled in — which manifested in the post-reset audit as
   42 of 50 MCP instances stuck at `status=pending` with 0 tools.
   This PR wires the hook; this test pins that wiring so a future
   refactor of `runtime/api.py` can't silently un-wire it again.

2. **LLM-summarised highlights tier**: the heuristic `HighlightsSection`
   gained an optional `use_llm` path that rewrites the bullet list as
   natural prose, with fallback to the heuristic bullets when LLM is
   unavailable. Default is flipped to `use_llm=True` (cost is ~$0.001
   per report on the default provider mix).

3. **FAILURE_FEATURE_NOT_READY smoke category**: the `ui-compose-mcp-server`
   is intentionally not seeded yet (feature in development per operator
   note). The smoke suite used to record this as a hard registry-drift
   failure on every reset; now it lands in a new "feature pending"
   category that's informational, doesn't count against the pass gate,
   and surfaces the gap separately in the summary.
"""

from __future__ import annotations

import inspect


class TestStartupMCPDiscoveryWiring:
    def test_runtime_api_imports_the_hook(self):
        """`runtime/api.py` must import `startup_mcp_tool_discovery`."""
        from pathlib import Path

        api_source = Path("runtime/api.py").read_text(encoding="utf-8")
        assert "from modules.startup_hooks import startup_mcp_tool_discovery" in api_source, (
            "runtime/api.py must import startup_mcp_tool_discovery — the hook "
            "is defined in modules/startup_hooks.py:50 but was never wired "
            "into the API startup sequence."
        )

    def test_runtime_api_invokes_the_hook(self):
        """`runtime/api.py` must schedule the hook as a startup task. We
        check for the canonical `asyncio.create_task(startup_mcp_tool_discovery())`
        invocation so a future refactor that wraps the call elsewhere
        still has to honour the contract."""
        from pathlib import Path

        api_source = Path("runtime/api.py").read_text(encoding="utf-8")
        assert "asyncio.create_task(startup_mcp_tool_discovery())" in api_source, (
            "The hook must be invoked as `asyncio.create_task("
            "startup_mcp_tool_discovery())` from the API startup block "
            "(non-blocking; it's safe to fire-and-forget because the "
            "hook owns its own retry + seeding-gate logic)."
        )

    def test_startup_hook_is_idempotent_and_env_gated(self):
        """Sanity check that the existing hook still has the
        infrastructure that makes wiring it safe: skip on env-gate,
        wait for seeding, only target instances with 0 cached tools."""
        from modules.startup_hooks import startup_mcp_tool_discovery

        source = inspect.getsource(startup_mcp_tool_discovery)
        assert "DISABLE_STARTUP_MCP_DISCOVERY" in source, (
            "Startup hook must respect DISABLE_STARTUP_MCP_DISCOVERY env so "
            "operators can opt out for dev / debugging sessions."
        )
        assert "is_seeding_in_progress" in source, (
            "Startup hook must wait for seeding to complete before "
            "discovering — otherwise it races the seed step on cold boot."
        )
        assert "tool_count == 0" in source, (
            "Startup hook must only re-discover for instances with empty "
            "caches — full re-sync on every boot would thrash the MCP "
            "containers."
        )


class TestLLMHighlightsRenderer:
    def test_default_use_llm_is_true(self):
        """The default daily-report config now ships with LLM-summarised
        highlights enabled. Per-ecosystem opt-out remains via
        `reports.sections.highlights.use_llm = False` in ecosystem settings."""
        from modules.services.report_generation_service import DEFAULT_REPORT_CONFIG

        highlights_config = DEFAULT_REPORT_CONFIG["sections"]["highlights"]
        assert highlights_config["use_llm"] is True, (
            "DEFAULT_REPORT_CONFIG.sections.highlights.use_llm must be True. "
            "If you're flipping this back to False the rationale should be "
            "documented inline — cost is ~$0.001/report on the default "
            "provider mix so the threshold for disabling should be high."
        )
        assert "max_tokens" in highlights_config, (
            "max_tokens must be set so the LLM call is bounded; otherwise "
            "a runaway response could turn a 5-bullet highlights section "
            "into a multi-page rant."
        )

    def test_renderer_falls_back_to_heuristics_when_no_executor(self):
        """When the ecosystem has no primary_agent_id set AND nothing
        else pinned an `executor_agent_id`, the renderer must skip the
        LLM call and use the heuristic bullets. The alternative —
        randomly picking an agent or falling back to admin — would
        misattribute the LLM cost and the agent-authored signal."""
        from modules.services.report_sections.core_sections import (
            HighlightsSectionRenderer,
        )

        source = inspect.getsource(HighlightsSectionRenderer.render)
        # Executor resolution must fall through to None when neither
        # config nor primary-agent is available.
        assert "_resolve_executor_agent_id" in source, (
            "Renderer must lazy-resolve an executor when one isn't pinned "
            "in section config."
        )
        # LLM path must be gated on executor existence.
        assert "use_llm and capped_highlights and executor_agent_id" in source, (
            "LLM rewrite must require ALL THREE: use_llm=True, non-empty "
            "highlights to rewrite, AND a resolved executor agent. Any "
            "missing condition falls through to heuristics."
        )

    def test_resolver_only_returns_active_primary_agent(self):
        """`_resolve_executor_agent_id` reads `Ecosystem.primary_agent_id`
        and requires the agent to be active. Returns None otherwise —
        no admin fallback (cost would land under the wrong tenant)."""
        from modules.services.report_sections.core_sections import (
            HighlightsSectionRenderer,
        )

        source = inspect.getsource(
            HighlightsSectionRenderer._resolve_executor_agent_id
        )
        assert "primary_agent_id" in source, (
            "Resolver must read Ecosystem.primary_agent_id, not pick "
            "arbitrary agents."
        )
        assert "Agent.is_active == True" in source, (
            "Resolver must filter for is_active so a disabled primary "
            "doesn't get charged for highlights LLM cost."
        )

    def test_llm_path_covers_every_failure_mode_with_reason(self):
        """Mirror the failure-mode discipline from welcome_narrative: every
        path that can fail returns (None, reason) so the renderer's
        fallback has something to surface in logs."""
        from modules.services.report_sections.core_sections import (
            HighlightsSectionRenderer,
        )

        source = inspect.getsource(HighlightsSectionRenderer._maybe_rewrite_with_llm)
        for failure_marker in (
            "resolver import failed",
            "executor agent",
            "model resolution failed",
            "LLM call failed",
            "empty LLM response",
        ):
            assert failure_marker in source, (
                f"_maybe_rewrite_with_llm missing the {failure_marker!r} "
                "return — operator wouldn't see why prose fell back."
            )

    def test_markdown_renders_prose_when_present_else_bullets(self):
        """The section's markdown branch must prefer LLM prose when
        available and fall through to the bullet list when not.
        Heuristic data stays in `data["highlights"]` either way so
        downstream consumers (metrics_summary, etc.) can read it."""
        from modules.services.report_sections.core_sections import (
            HighlightsSectionRenderer,
        )

        source = inspect.getsource(HighlightsSectionRenderer._render_markdown)
        assert "if prose:" in source, (
            "_render_markdown must check for `prose` first and render it "
            "as the section body when present."
        )
        assert 'for highlight in highlights:' in source, (
            "_render_markdown must keep the bullet-list path as the "
            "fallback render."
        )


class TestSmokeFeaturePendingCategory:
    def test_category_constant_defined(self):
        from tests import smoke_test_tool_integration as smoke

        assert hasattr(smoke, "FAILURE_FEATURE_NOT_READY"), (
            "FAILURE_FEATURE_NOT_READY constant must be defined so call "
            "sites can categorise pending-feature gaps separately from "
            "real registry drift."
        )
        assert smoke.FAILURE_FEATURE_NOT_READY == "feature_not_ready"

    def test_summary_excludes_feature_pending_from_pass_gate(self):
        """The pass gate must not count `feature_not_ready` rows as
        failures. Otherwise every reset reports a hard regression
        whenever an in-development MCP server isn't seeded yet."""
        from tests import smoke_test_tool_integration as smoke

        source = inspect.getsource(smoke.SmokeReporter.summary)
        assert "FAILURE_FEATURE_NOT_READY" in source, (
            "Summary must reference the FAILURE_FEATURE_NOT_READY "
            "category so it can break out the count separately."
        )
        # The pass gate uses `informational_categories` tuple — verify
        # both scope-drift and feature-pending are in it.
        assert "informational_categories = (FAILURE_SCOPE_DRIFT, FAILURE_NOT_IN_REGISTRY, FAILURE_FEATURE_NOT_READY)" in source, (
            "informational_categories tuple must include all three "
            "categories so the runtime_errors filter excludes them."
        )

    def test_reporter_marker_is_pend_for_feature_pending(self):
        """Marker should read `[PEND]` (pending), not `[MISS]` or `[FAIL]`,
        so operators scanning the log can tell at a glance that the gap
        is expected."""
        from tests import smoke_test_tool_integration as smoke

        source = inspect.getsource(smoke.SmokeReporter.record)
        assert 'marker = "PEND"' in source, (
            "Pending-feature rows must render as `[PEND]` (not MISS/FAIL) "
            "so the log distinguishes 'tool intentionally not seeded yet' "
            "from 'tool was supposed to be there and isn't'."
        )

    def test_ui_compose_workflow_uses_pending_category_when_unseeded(self):
        """The ui-compose smoke section currently uses the new pending
        category when the validate_component_markup tool isn't in the
        registry AND there's no scope-exclusion reason (i.e. the tool's
        owning MCP server is just not seeded)."""
        from tests import smoke_test_tool_integration as smoke

        source = inspect.getsource(smoke.workflow_ui_compose)
        assert "FAILURE_FEATURE_NOT_READY" in source, (
            "workflow_ui_compose must reference FAILURE_FEATURE_NOT_READY "
            "as the fallback category when the ui-compose server isn't "
            "seeded — this is the expected reset-time state today."
        )
        # Scope-drift case (excl present) keeps the strict registry-miss
        # category so deliberate exclusions still get flagged.
        assert "category = FAILURE_NOT_IN_REGISTRY" in source, (
            "When the tool IS excluded by scope (excl present), the "
            "category must remain FAILURE_NOT_IN_REGISTRY — that case "
            "represents real catalog drift, not a pending feature."
        )
