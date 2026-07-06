"""Source-contract tests for the welcome-snapshot report path.

Pins the architectural intent for freshly-seeded ecosystems:

1. Two new profiles (`welcome_snapshot` per-ecosystem,
   `platform_welcome_snapshot` for admin/platform scope) exist in the
   default config and route through the `welcome_narrative` section.

2. `_select_report_profile` dispatches a welcome profile when an
   ecosystem was created inside the report period AND has never had a
   ReportGeneration row, BEFORE the activity-threshold check (so the
   profile beats the otherwise-default quiet_snapshot for new ecos
   with zero activity).

3. When the welcome profile fires without a pre-assigned `agent_id`,
   `_resolve_welcome_executor_agent_id` resolves the ecosystem's
   primary agent (or a deterministic fallback), so the executor's
   LLM credentials + persona drive the narrative.

4. **Honest attribution** — when the agent's LLM call falls back to
   the deterministic template (no credits / provider error), the
   service resets `self.agent_id` to None so the Content row gets
   the platform-automation byline (added in PR #310) instead of
   misattributing the deterministic template to the executor agent.
   This is the same dishonesty problem #310 fixed for scheduled
   reports; the welcome flow must not reintroduce it.

5. The `welcome_narrative` section's `_maybe_render_with_llm` returns
   `(None, error_msg)` on every failure path (resolver import error,
   missing executor agent, model resolution error, LLM call error,
   empty response), so the deterministic fallback always has a clear
   `fallback_reason` to surface.

6. The privacy mapping in `_store_as_content` honours
   `ecosystem.access_level == "public"` (a tenant ecosystem can
   explicitly opt into federated visibility for its reports) on top
   of the historical platform-slug whitelist.

All source-contract (no live DB / no LLM round-trip) so the suite stays
fast and the assertions survive both the no-credit reset and the
production deployment.
"""

from __future__ import annotations

import inspect


class TestWelcomeProfileDefinitions:
    def test_default_config_includes_both_welcome_profiles(self):
        """The two welcome profiles must be in the default config so
        every ecosystem inherits them without explicit override."""
        from modules.services.report_generation_service import DEFAULT_REPORT_CONFIG

        profiles = DEFAULT_REPORT_CONFIG.get("profiles") or {}
        assert "welcome_snapshot" in profiles, (
            "Per-ecosystem welcome profile missing from DEFAULT_REPORT_CONFIG. "
            "Without it freshly-seeded tenant ecosystems land on quiet_snapshot."
        )
        assert "platform_welcome_snapshot" in profiles, (
            "Admin / platform-scope welcome profile missing. Without it the "
            "admin ecosystem's first post-seed report uses the generic admin "
            "operations or quiet snapshot."
        )

    def test_welcome_profiles_include_welcome_narrative_section_first(self):
        """The narrative section must lead each welcome profile's section
        order — it's the prose introduction; everything after is the
        deterministic facts table."""
        from modules.services.report_generation_service import DEFAULT_REPORT_CONFIG

        for key in ("welcome_snapshot", "platform_welcome_snapshot"):
            profile = DEFAULT_REPORT_CONFIG["profiles"][key]
            section_order = profile.get("section_order") or []
            assert section_order, f"{key} must declare a section_order"
            assert section_order[0] == "welcome_narrative", (
                f"{key}.section_order must start with 'welcome_narrative' so "
                "the prose introduction renders before the structured "
                "snapshot sections."
            )
            assert profile["sections"]["welcome_narrative"]["use_llm"] is True, (
                f"{key}.sections.welcome_narrative must set use_llm=True so "
                "the renderer attempts the agent-prose path instead of "
                "going straight to fallback."
            )


class TestPostSeedDetection:
    def test_select_report_profile_routes_first_run_to_welcome_before_quiet(self):
        """The first-run welcome detection MUST run before the activity-
        threshold check in `_select_report_profile`. Otherwise a fresh
        ecosystem with zero activity lands on quiet_snapshot (because
        activity < threshold) and the welcome never fires."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService._select_report_profile)
        first_run_idx = source.find("is_first_run")
        quiet_idx = source.find("quiet_threshold")
        assert first_run_idx != -1, "first-run detection branch missing"
        assert quiet_idx != -1, "quiet-threshold branch missing"
        assert first_run_idx < quiet_idx, (
            "first-run welcome detection must execute BEFORE the quiet-"
            "threshold check; otherwise quiet wins because activity is "
            "trivially zero for a brand-new ecosystem."
        )

    def test_is_first_report_after_seed_requires_both_conditions(self):
        """The helper must require BOTH (ecosystem seeded in period) AND
        (no prior ReportGeneration row). Either alone is wrong: an old
        ecosystem getting its first report shouldn't be tagged 'welcome',
        and a freshly-seeded ecosystem that already has a manually-run
        report shouldn't get a second one inserted on top."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService._is_first_report_after_seed)
        # Both conditions visible in the impl.
        assert "seeded_in_period" in source, (
            "Must check ecosystem.created_at against the report period."
        )
        assert "ReportGeneration" in source, (
            "Must check existing ReportGeneration rows for this ecosystem."
        )

    def test_platform_scope_routes_to_platform_welcome(self):
        """The admin ecosystem (and anything `platform_scope`-tagged) gets
        `platform_welcome_snapshot`; tenant ecosystems get `welcome_snapshot`.
        Without this split, every welcome reads as a per-ecosystem
        narrative — including admin's own — which is wrong because admin's
        narrative is meant to be cross-ecosystem."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService._select_report_profile)
        assert (
            'platform_welcome_snapshot' in source
            and 'welcome_snapshot' in source
        ), "Both welcome variants must appear in the dispatch branch."
        # Specifically: the ternary that picks between them must key off
        # platform_like.
        assert "platform_welcome_snapshot" in source and "if platform_like" in source


class TestExecutorAgentResolution:
    def test_resolve_executor_prefers_primary_then_admin_slug_then_listed_fallback(self):
        """Resolution order must be:
          1. ecosystem.primary_agent_id (if set + active)
          2. For ecosystem.slug == 'admin': the agent with slug 'admin'
             (stable across resets even when primary isn't pinned)
          3. First enabled + listed agent in ecosystem (mirrors
             _pick_fallback_primary_agent in public/discovery.py)
        """
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(
            ReportGenerationService._resolve_welcome_executor_agent_id
        )
        # All three branches present in order.
        primary_idx = source.find("ecosystem.primary_agent_id")
        admin_idx = source.find("ecosystem.slug == \"admin\"")
        fallback_idx = source.find("Agent.listed == True")
        assert primary_idx != -1 and admin_idx != -1 and fallback_idx != -1, (
            "All three resolution branches must be present."
        )
        assert primary_idx < admin_idx < fallback_idx, (
            "Resolution branches must be in order: primary -> admin-slug -> "
            "listed-fallback. Out-of-order branches mean admin ecosystems "
            "pin a fallback agent before checking their own primary."
        )

    def test_executor_is_resolved_only_when_caller_did_not_pin_agent(self):
        """`generate_report` must only auto-resolve the executor when
        `self.agent_id` is None. If the caller explicitly passed an
        agent_id (e.g. an on-demand `lf` invocation) we honour it as the
        executor — they know what they're doing."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService.generate_report)
        assert "if self.agent_id is None:" in source, (
            "Must check `self.agent_id is None` before auto-resolving — "
            "otherwise the welcome path would clobber an explicit caller-"
            "specified agent_id."
        )
        assert "_resolve_welcome_executor_agent_id" in source


class TestHonestAttributionOnFallback:
    def test_fallback_resets_agent_id_to_none(self):
        """The core honesty contract. When the welcome_narrative section
        produces deterministic-template prose (because the LLM call
        failed), `self.agent_id` MUST be reset to None before
        `_store_as_content` runs. Otherwise the Content row gets
        `created_by_agent_id = primary_agent.id` and the UI attributes a
        template to the agent — which is exactly the bug PR #310 fixed
        for scheduled reports.
        """
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService.generate_report)
        # The conditional that checks fallback + resets attribution.
        assert "welcome_narrative" in source, (
            "generate_report must inspect the welcome_narrative section's "
            "result so it can detect fallback runs."
        )
        assert 'prose_source") != "agent"' in source, (
            "Detection must key on prose_source NOT EQUAL 'agent' so any "
            "non-agent path (deterministic, future hybrid paths) gets "
            "the platform-automation attribution."
        )
        assert "self.agent_id = None" in source, (
            "Service must reset self.agent_id to None on fallback so "
            "_store_as_content's byline-override branch fires."
        )
        assert "report.generated_by_agent_id = None" in source, (
            "ReportGeneration.generated_by_agent_id must also reset so "
            "the report row's attribution agrees with the Content row's."
        )


class TestWelcomeNarrativeSectionContract:
    def test_section_registered_under_welcome_narrative(self):
        from modules.services.report_sections import SECTION_REGISTRY

        assert "welcome_narrative" in SECTION_REGISTRY, (
            "welcome_narrative section renderer must be registered or the "
            "report generator silently skips it (logs a warning) and the "
            "welcome profile renders without the prose lead."
        )

    def test_llm_path_returns_none_with_reason_on_every_failure_mode(self):
        """`_maybe_render_with_llm` must catch resolver-import error,
        missing executor agent, model resolution error, LLM call error,
        and empty response — each returning (None, "...reason...") so
        the fallback path has something to surface to the operator
        instead of an opaque "no prose produced"."""
        from modules.services.report_sections.welcome_narrative_section import (
            WelcomeNarrativeSectionRenderer,
        )

        source = inspect.getsource(WelcomeNarrativeSectionRenderer._maybe_render_with_llm)
        for failure_mode_marker in (
            "resolver import failed",
            "executor agent",
            "model resolution failed",
            "LLM call failed",
            "empty LLM response",
        ):
            assert failure_mode_marker in source, (
                f"_maybe_render_with_llm missing the {failure_mode_marker!r} "
                "failure-mode return — operator wouldn't see why the prose "
                "fell back."
            )

    def test_deterministic_fallback_is_honest_about_being_auto_generated(self):
        """The fallback prose must explicitly identify itself as
        auto-generated rather than impersonating the agent's voice."""
        from modules.services.report_sections.welcome_narrative_section import (
            WelcomeNarrativeSectionRenderer,
        )

        source = inspect.getsource(
            WelcomeNarrativeSectionRenderer._render_deterministic_prose
        )
        assert "Auto-generated" in source, (
            "Fallback prose must include 'Auto-generated' so the reader "
            "knows it isn't agent-authored. The platform-automation "
            "byline in #310 covers the Content row; this covers the "
            "section body itself."
        )

    def test_section_threads_executor_agent_id_via_section_config(self):
        """`_generate_sections` must pass `executor_agent_id` + `scope`
        through the section's config dict so the welcome_narrative
        renderer can pick them up via the standard render() signature
        without depending on a global or a request-context."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService._generate_sections)
        assert "executor_agent_id" in source, (
            "_generate_sections must inject executor_agent_id into each "
            "section's config before rendering."
        )
        assert "scope" in source, (
            "_generate_sections must inject scope (ecosystem|platform) so "
            "welcome_narrative knows whether to write per-ecosystem prose "
            "or cross-ecosystem platform prose."
        )


class TestPrivacyFromEcosystemAccessLevel:
    def test_store_as_content_honours_ecosystem_access_level_public(self):
        """A tenant ecosystem that explicitly opts into public visibility
        (`Ecosystem.access_level == 'public'`) must get its reports
        federated, not just the historical admin/brand/social slug
        whitelist."""
        from modules.services.report_generation_service import ReportGenerationService

        source = inspect.getsource(ReportGenerationService._store_as_content)
        assert "ecosystem_access_level" in source, (
            "Privacy mapping must read ecosystem.access_level."
        )
        assert "is_ecosystem_public_by_policy" in source, (
            "Must compute a separate 'public by access_level' signal "
            "alongside the legacy slug whitelist, then OR them when "
            "deciding is_public."
        )
        assert "is_platform_ecosystem or is_ecosystem_public_by_policy" in source, (
            "is_public must accept either the legacy whitelist OR the "
            "explicit ecosystem.access_level == 'public' opt-in."
        )
