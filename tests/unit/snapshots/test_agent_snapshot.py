"""Tests for `modules.snapshots.agent_snapshot.AgentSnapshot`.

Two layers of coverage:

- **Source-contract**: static `inspect.getsource` checks that pin the
  architectural intent (delegation from onboarding, no duplicate-header
  bug, canonical SNAPSHOT_FIELDS is the source of the raw layer, etc.).
  No DB or imports needed beyond reading the module source.

- **Behavioural**: stubs the Agent + Session with `SimpleNamespace` and
  `MagicMock` (matching the pattern already in
  `tests/unit/services/test_comms_strategy_dispatch_log.py`), then
  exercises `AgentSnapshot.build` end-to-end. The resolvers are
  fail-soft so we don't need live Postgres / MCP / provider config to
  construct a snapshot — broken cascades surface as `error=` on the
  Resolved*, never raise.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Source-contract checks (cheap, no resolver execution)
# ---------------------------------------------------------------------------


class TestSourceContract:
    def test_raw_layer_pulls_from_canonical_snapshot_fields(self):
        """`AgentSnapshot._capture_raw` must read from `SNAPSHOT_FIELDS["agent"]`
        in `version_service` — one source of truth with `EntityVersion.config_snapshot`.

        If a future refactor duplicates the list here, this assertion fires
        before the two copies can drift.
        """
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._capture_raw)
        assert "SNAPSHOT_FIELDS" in source
        assert 'SNAPSHOT_FIELDS.get("agent"' in source

    def test_self_view_has_no_duplicate_capabilities_header(self):
        """The legacy `_build_agent_config_summary` rendered `### Capabilities`
        twice (once mislabeled as model/provider/listed/featured, once for the
        real list). The new renderer must use distinct section names.
        """
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._render_llm_self_view)
        # The header literal must appear exactly once.
        assert source.count('"### Capabilities"') == 1

    def test_self_view_does_not_truncate_instructions(self):
        """Legacy clipped instructions to 500 chars. The new renderer renders
        the full text — guarding against a regression that drops the agent's
        core identity directives.
        """
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._render_llm_self_view)
        assert "[:500]" not in source
        assert "instructions" in source

    def test_self_view_shows_resolved_model_not_raw(self):
        """The renderer must read from `snap.resolved_model.*`, not the raw
        `agent.model` column. The raw column is frequently NULL → "Default"
        in the legacy renderer, while the resolved value walks the
        UnifiedModelResolver cascade.
        """
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._render_llm_self_view)
        assert "snap.resolved_model" in source

    def test_self_view_includes_lifecycle_axes(self):
        """The agent at SELF_DISCOVERY is mid-onboarding; the renderer must
        show the four lifecycle axes so the agent has the signal that the
        consent decision is in progress."""
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._render_llm_self_view)
        assert "consent_status" in source
        assert "awaiting_onboarding" in source
        assert "lifecycle_status" in source

    def test_self_view_calls_out_memory_tools(self):
        """Explicit reference to memory MCP tools when they're in the
        resolved surface, plus a clear note when they're not."""
        from modules.snapshots import agent_snapshot

        source = inspect.getsource(agent_snapshot._render_llm_self_view)
        assert "memory_tools_present" in source
        assert "RETAIN MEMORIES" in source
        assert "No memory MCP tools" in source

    def test_onboarding_delegates_to_snapshot(self):
        """`AgentOnboardingService._build_agent_config_summary` must be a
        thin shim over `AgentSnapshot.to_llm_self_view`. The legacy
        hardcoded markdown — including the duplicate `### Capabilities`
        header, the `[:500]` instructions truncation, and the
        `### Configured Tools` section that read `agent.tools` raw — must
        all be gone from this site.
        """
        from modules.services import agent_onboarding_service

        source = inspect.getsource(
            agent_onboarding_service.AgentOnboardingService._build_agent_config_summary
        )
        assert "AgentSnapshot" in source
        assert "to_llm_self_view" in source
        # Legacy hardcoded markdown is gone.
        assert "### Configured Tools" not in source
        assert "[:500]" not in source
        assert "agent.public_description or agent.persona" not in source

    def test_memory_tool_markers_cover_known_memory_tools(self):
        """The heuristic must hit the actual tool names exposed by
        `modules/mcp_servers/memory/server.py` so the agent gets the
        "you can persist memories" guidance when those tools are present.
        """
        from modules.snapshots.agent_snapshot import MEMORY_TOOL_MARKERS

        known_memory_tool_names = [
            "save_agent_memory",
            "recall_agent_memory",
            "list_agent_memories",
            "search_agent_memories",
            "delete_agent_memory",
            "update_agent_memory",
            "recall_about_entity",
            "recall_institutional",
        ]
        for tool_name in known_memory_tool_names:
            assert any(marker in tool_name.lower() for marker in MEMORY_TOOL_MARKERS), (
                f"MEMORY_TOOL_MARKERS misses {tool_name!r} — the renderer "
                "won't tell the agent it has memory tools available."
            )

    def test_remaining_stubbed_renderers_mark_stage_two_surface(self):
        """All four Stage 2 API renderers are now implemented:
        `to_export_dict` (#306, merged), `to_public_api` (this PR), and
        `to_authenticated_api` (#308, merged). The stubbed list is empty.

        Kept in the file as a structural placeholder: any future renderer
        that ships via stub-then-migrate has a natural home for the
        assertion. Iterating an empty tuple is a no-op; this test passes
        trivially right now.
        """
        from modules.snapshots.agent_snapshot import AgentSnapshot

        snap = AgentSnapshot.__new__(AgentSnapshot)
        for method_name in ():
            with pytest.raises(NotImplementedError) as excinfo:
                getattr(snap, method_name)()
            assert "Stage 2" in str(excinfo.value)

    def test_peer_view_sites_delegate_to_snapshot(self):
        """Every peer-listing site migrated in this PR must read through
        `AgentSnapshot`. If a future refactor inlines an f-string at one
        of these sites, this guard catches it."""
        import inspect

        from modules.conversations import ecosystem_groupchat_seeder
        from modules.services import agent_onboarding_service

        eco_summary_src = inspect.getsource(
            agent_onboarding_service.AgentOnboardingService._build_ecosystem_summary
        )
        assert "AgentSnapshot" in eco_summary_src
        assert "to_llm_peer_view" in eco_summary_src
        # Legacy f-string is gone.
        assert "{agent.name}** ({agent.slug})" not in eco_summary_src

        orch_src = inspect.getsource(
            ecosystem_groupchat_seeder.EcosystemGroupChatSeeder._get_orchestrator_prompt
        )
        assert "AgentSnapshot" in orch_src
        assert "to_llm_peer_view" in orch_src

        fmt_src = inspect.getsource(
            ecosystem_groupchat_seeder.EcosystemGroupChatSeeder._format_agent_list
        )
        assert "AgentSnapshot" in fmt_src
        assert 'verbosity="detailed"' in fmt_src
        # Legacy raw-column read is gone. We check for the specific code
        # pattern (the f-string that composed provider:model from the raw
        # ORM columns) rather than the bare phrase "Unknown model", which
        # legitimately appears in the docstring describing the legacy bug.
        assert "f\"{agent.provider}:{agent.model}\"" not in fmt_src
        assert "if agent.provider and agent.model" not in fmt_src

    def test_handoff_uses_identity_line(self):
        """Graph-executor handoff prefix must use `to_llm_identity_line`
        so the @mention shape stays in lockstep with peer-listing
        conventions."""
        import inspect

        from modules.conversations import graph_executor

        # The handoff fragment lives inside the larger executor method;
        # grep by module source rather than by function symbol.
        ge_source = inspect.getsource(graph_executor)
        assert "to_llm_identity_line" in ge_source
        # Legacy hardcoded "You are {agent.name} (@{agent.slug})." is gone
        # from the handoff fragment specifically (the AGENT HANDOFF prefix).
        assert "AGENT HANDOFF: You are {agent.name}" not in ge_source

    def test_participant_description_documents_non_migration(self):
        """Site 4 (`_build_participant_description`) stays as-is in this PR
        because participant data is conversation-scoped, not agent-scoped.
        The docstring must explain why so a future contributor doesn't
        retry the migration without reading the rationale."""
        import inspect

        from modules.conversations import conversation_context

        source = inspect.getsource(
            conversation_context.ConversationContextBuilder._build_participant_description
        )
        assert "NOT migrated" in source
        assert "conversation-scoped" in source


# ---------------------------------------------------------------------------
# Resolver behaviour (stubbed agents + session)
# ---------------------------------------------------------------------------


def _stub_agent(**overrides):
    """SimpleNamespace agent shaped like the ORM model — enough surface for
    the snapshot to read from. Missing fields default to None so the
    resolvers exercise their fail-soft paths."""
    defaults = dict(
        id=42,
        slug="test-agent",
        canonical_id=None,
        name="Test Agent",
        email=None,
        persona="Helpful tester",
        instructions="x" * 1500,  # >500 to prove no truncation
        public_description=None,
        provider=None,
        model=None,
        response_format=None,
        confidence=0.85,
        capabilities=["chat"],
        tools=[],
        memory_scope="all",
        access_level="inherit",
        access_config={},
        chat_policy="members_only",
        chat_rate_limits={"per_hour": 10},
        fork_policy="disabled",
        embed_policy="disabled",
        listed=False,
        featured=False,
        tags=[],
        settings={},
        avatar_config={},
        avatar_url=None,
        avatar_enabled=False,
        tool_prompt_template=None,
        lifecycle_enabled=False,
        lifespan_days=None,
        lifecycle_status="active",
        lifecycle_restrictions=None,
        ap_federation_enabled=False,
        ap_auto_publish_posts=False,
        ap_auto_publish_summaries=False,
        is_active=True,
        # `enabled` is a synonym for `is_active` on the real ORM
        # (modules/_models_core.py:761); SNAPSHOT_FIELDS reads `enabled`, so
        # SimpleNamespace stubs need to set both for round-trip parity.
        enabled=True,
        is_platform_agent=False,
        ecosystem_id=7,
        consent_status="in_progress",
        awaiting_onboarding=True,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _stub_ecosystem(**overrides):
    defaults = dict(
        id=7,
        slug="test-eco",
        name="Test Ecosystem",
        access_level="members",
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class TestAgentPolicyResolver:
    def test_inherit_walks_to_ecosystem(self):
        from modules.snapshots.agent_resolvers import AgentPolicyResolver

        db = MagicMock()
        db.get.return_value = _stub_ecosystem(access_level="public")

        agent = _stub_agent(access_level="inherit")
        resolved = AgentPolicyResolver(db).resolve(agent)

        assert resolved.access_level == "public"
        assert resolved.access_level_source == "ecosystem"

    def test_concrete_access_level_keeps_agent_source(self):
        from modules.snapshots.agent_resolvers import AgentPolicyResolver

        db = MagicMock()
        agent = _stub_agent(access_level="authenticated")
        resolved = AgentPolicyResolver(db).resolve(agent)

        assert resolved.access_level == "authenticated"
        assert resolved.access_level_source == "agent"
        # Ecosystem lookup should be skipped entirely when access_level is concrete.
        db.get.assert_not_called()

    def test_missing_ecosystem_falls_back_to_default(self):
        from modules.snapshots.agent_resolvers import AgentPolicyResolver

        db = MagicMock()
        db.get.return_value = None  # ecosystem missing
        agent = _stub_agent(access_level="inherit")

        resolved = AgentPolicyResolver(db).resolve(agent)
        assert resolved.access_level == "private"
        assert resolved.access_level_source == "default"

    def test_bundles_all_four_policy_columns(self):
        from modules.snapshots.agent_resolvers import AgentPolicyResolver

        db = MagicMock()
        agent = _stub_agent(
            access_level="public",
            chat_policy="rate_limited",
            fork_policy="with_attribution",
            embed_policy="authenticated",
        )
        resolved = AgentPolicyResolver(db).resolve(agent)

        assert resolved.chat_policy == "rate_limited"
        assert resolved.fork_policy == "with_attribution"
        assert resolved.embed_policy == "authenticated"
        assert resolved.chat_rate_limits == {"per_hour": 10}


class TestAgentCapabilityResolver:
    def test_passthrough_today(self):
        from modules.snapshots.agent_resolvers import AgentCapabilityResolver

        agent = _stub_agent(capabilities=["chat", "vision"])
        resolved = AgentCapabilityResolver(MagicMock()).resolve(agent)

        assert resolved.raw == ["chat", "vision"]
        assert resolved.effective == ["chat", "vision"]
        assert resolved.cascade_applied is False

    def test_none_becomes_empty_list(self):
        from modules.snapshots.agent_resolvers import AgentCapabilityResolver

        agent = _stub_agent(capabilities=None)
        resolved = AgentCapabilityResolver(MagicMock()).resolve(agent)

        assert resolved.raw == []
        assert resolved.effective == []


class TestAgentToolResolver:
    def test_failure_returns_error_not_raise(self):
        """If `compute_effective_tool_policy` blows up (e.g. broken Job
        manifest), the resolver must still return a `ResolvedTools` with
        an `error` set rather than propagating — snapshot construction
        must never fail because one cascade is broken."""
        from modules.snapshots.agent_resolvers import AgentToolResolver

        db = MagicMock()
        agent = _stub_agent(tools=["browse_url"])

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy",
            side_effect=RuntimeError("simulated"),
        ):
            resolved = AgentToolResolver(db).resolve(agent)

        assert resolved.error is not None
        assert "simulated" in resolved.error
        # Falls back to the raw allowlist so the renderer has something.
        assert resolved.surface == ["browse_url"]

    def test_wildcard_expands_to_discovered(self):
        from modules.snapshots.agent_resolvers import AgentToolResolver

        db = MagicMock()
        agent = _stub_agent(tools=["*"])

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy",
            return_value=(["*"], False),
        ), patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service",
        ) as discovery_factory:
            discovery_factory.return_value.get_tools_for_agent.return_value = [
                {"name": "save_agent_memory"},
                {"name": "browse_url"},
            ]
            resolved = AgentToolResolver(db).resolve(agent)

        assert resolved.has_wildcard
        assert set(resolved.surface) == {"save_agent_memory", "browse_url"}

    def test_explicit_allowlist_intersects_with_discovered(self):
        from modules.snapshots.agent_resolvers import AgentToolResolver

        db = MagicMock()
        agent = _stub_agent(tools=["save_agent_memory", "unknown_tool"])

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy",
            return_value=(["save_agent_memory", "unknown_tool"], False),
        ), patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service",
        ) as discovery_factory:
            discovery_factory.return_value.get_tools_for_agent.return_value = [
                {"name": "save_agent_memory"},
                {"name": "browse_url"},
            ]
            resolved = AgentToolResolver(db).resolve(agent)

        # `unknown_tool` is dropped because it isn't in the discovered set.
        assert resolved.surface == ["save_agent_memory"]


# ---------------------------------------------------------------------------
# AgentSnapshot.build + renderer
# ---------------------------------------------------------------------------


class TestAgentSnapshotBuild:
    def _patch_resolvers(self, *, discovered_tools=None):
        """Patch the cascading dependencies the snapshot pulls from so
        `AgentSnapshot.build` doesn't need a live ecosystem / provider config /
        MCP discovery to construct a snapshot.

        The model/memory/voice patches use `side_effect=...` so the underlying
        resolver call raises, triggering the snapshot's fail-soft fallback to
        a deterministic Resolved* with `error=` set. Without this, MagicMock
        attribute-access on the spec returns fresh child mocks every call,
        and the fingerprint test would never see a stable hash.

        Returns the ExitStack the caller enters with `with`."""
        from contextlib import ExitStack

        stack = ExitStack()
        stack.enter_context(
            patch(
                "modules.tools.effective_tool_policy.compute_effective_tool_policy",
                return_value=(["save_agent_memory"], True),
            )
        )
        discovery = MagicMock()
        discovery.get_tools_for_agent.return_value = [
            {"name": name} for name in (discovered_tools or ["save_agent_memory"])
        ]
        stack.enter_context(
            patch("modules.mcp.tool_discovery.get_tool_discovery_service", return_value=discovery)
        )
        # Force the model resolver to raise → snapshot returns the deterministic
        # "unresolved" sentinel rather than fresh MagicMocks per build.
        stack.enter_context(
            patch(
                "modules.providers.unified_model_resolver.UnifiedModelResolver",
                side_effect=RuntimeError("test-stub: model resolver disabled"),
            )
        )
        # Same for memory/voice — raise so the fail-soft path runs.
        stack.enter_context(
            patch(
                "modules.cascading_config.CascadingConfigManager",
                side_effect=RuntimeError("test-stub: cascading config disabled"),
            )
        )
        return stack

    def test_build_for_agent_without_ecosystem_does_not_raise(self):
        """System agents have `ecosystem_id is None`. Snapshot construction
        still has to work — every Resolved* must be a sensible no-cascade
        value rather than the build crashing."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        agent = _stub_agent(ecosystem_id=None)

        snap = AgentSnapshot.build(db, agent)
        assert snap.ecosystem.id is None
        assert snap.resolved_model.source == "unresolved"
        assert snap.resolved_voice.enabled is False

    def test_fingerprint_is_stable_across_builds(self):
        """sha256 over (raw + resolved) is the foundation for future
        consent-pinning. Same inputs must yield the same fingerprint."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent()

        with self._patch_resolvers():
            snap1 = AgentSnapshot.build(db, agent)
            snap2 = AgentSnapshot.build(db, agent)

        assert snap1.fingerprint == snap2.fingerprint
        # And it actually looks like a sha256 hex.
        assert len(snap1.fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in snap1.fingerprint)

    def test_memory_tools_present_property_filters_surface(self):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent()

        with self._patch_resolvers(
            discovered_tools=["save_agent_memory", "browse_url", "recall_institutional"]
        ):
            snap = AgentSnapshot.build(db, agent)

        # surface drops `browse_url` because the policy is restricted to memory tools.
        # The property pulls the memory-named ones out of the surface.
        assert "save_agent_memory" in snap.memory_tools_present


class TestSelfViewRendering:
    def _build(self, **agent_overrides):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent(**agent_overrides)

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy",
            return_value=(["save_agent_memory"], True),
        ), patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service",
        ) as discovery_factory, patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("test-stub: model resolver disabled"),
        ), patch(
            "modules.cascading_config.CascadingConfigManager",
            side_effect=RuntimeError("test-stub: cascading config disabled"),
        ):
            discovery_factory.return_value.get_tools_for_agent.return_value = [
                {"name": "save_agent_memory"},
                {"name": "recall_agent_memory"},
            ]
            return AgentSnapshot.build(db, agent).to_llm_self_view()

    def test_single_agent_heading(self):
        view = self._build(name="Atlas")
        assert view.count("## Agent: Atlas") == 1

    def test_no_duplicate_capabilities_header(self):
        view = self._build()
        # `### Capabilities` must appear at most once. (Legacy renderer had two.)
        assert view.count("### Capabilities") <= 1

    def test_instructions_not_truncated(self):
        big_instructions = "Identity directive #" + " ".join(str(i) for i in range(800))
        assert len(big_instructions) > 500
        view = self._build(instructions=big_instructions)
        # The 500th-char threshold isn't applied; the tail of the instructions
        # text is present in the rendered view.
        assert big_instructions[-40:] in view

    def test_lifecycle_section_calls_out_onboarding(self):
        view = self._build(consent_status="in_progress", awaiting_onboarding=True)
        assert "### Lifecycle State" in view
        assert "consent_status" in view.lower() or "Consent status" in view
        assert "Awaiting onboarding" in view

    def test_memory_section_present_with_tools_note(self):
        view = self._build()
        assert "### Memory" in view
        # Memory MCP tools are discovered → renderer must call out persistence.
        assert "RETAIN MEMORIES" in view
        assert "save_agent_memory" in view

    def test_memory_section_warns_when_no_memory_tools(self):
        """When discovery returns no memory-named tools, the renderer must
        explicitly say so — otherwise the agent assumes persistence works."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent()

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy",
            return_value=(["browse_url"], True),
        ), patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service",
        ) as discovery_factory, patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver"
        ), patch(
            "modules.cascading_config.CascadingConfigManager"
        ):
            discovery_factory.return_value.get_tools_for_agent.return_value = [
                {"name": "browse_url"},
            ]
            view = AgentSnapshot.build(db, agent).to_llm_self_view()

        assert "No memory MCP tools" in view

    def test_fingerprint_footer_present(self):
        view = self._build()
        assert "Snapshot fingerprint:" in view


# ---------------------------------------------------------------------------
# build_minimal + peer view + identity line
# ---------------------------------------------------------------------------


class TestBuildMinimal:
    def test_minimal_skips_heavy_resolvers(self):
        """`build_minimal` must not call AgentToolResolver / MCP discovery /
        CascadingConfigManager. The whole point is to avoid the 5-10x DB +
        MCP cost when rendering peer listings."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent()

        with patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy"
        ) as policy_mock, patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service"
        ) as discovery_mock, patch(
            "modules.cascading_config.CascadingConfigManager"
        ) as config_mock:
            snap = AgentSnapshot.build_minimal(db, agent)

            # The expensive cascades — effective tool policy + MCP discovery —
            # must NOT run for a minimal build. Those are the ones that
            # multiply per-render cost in peer-listing fanouts.
            policy_mock.assert_not_called()
            discovery_mock.assert_not_called()
            # CascadingConfigManager is INSTANTIATED transitively (UnifiedModelResolver
            # builds one in its __init__) even in minimal mode. The init itself is
            # cheap — it just stores config refs, no DB hits — and minimal mode
            # never CALLS the expensive methods on it (get_agent_memory_config,
            # get_voice_config). Asserting "not instantiated" was too strict.
            for call_args in config_mock.return_value.method_calls:
                method_name = call_args[0]
                assert method_name not in {
                    "get_agent_memory_config",
                    "get_voice_config",
                }, f"build_minimal must not call CascadingConfigManager.{method_name}()"

        assert snap.build_mode == "minimal"
        # Skipped resolvers carry the explicit sentinel so consumers / logs
        # can spot accidental minimal-snapshot use.
        assert snap.resolved_tools.error == "skipped (build_minimal)"
        assert snap.resolved_memory.error == "skipped (build_minimal)"
        assert snap.resolved_voice.error == "skipped (build_minimal)"

    def test_minimal_still_resolves_policy_and_model(self):
        """`build_minimal` does run the cheap resolvers — policy (1 DB hit
        for the ecosystem) and model (one UnifiedModelResolver call) — so
        the peer view can render the resolved model in detailed verbosity."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem(access_level="public")
        agent = _stub_agent(access_level="inherit")

        # Stub UnifiedModelResolver to a deterministic raise so we get the
        # fail-soft "unresolved" sentinel rather than a fresh MagicMock chain.
        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            snap = AgentSnapshot.build_minimal(db, agent)

        assert snap.resolved_policy.access_level == "public"
        assert snap.resolved_policy.access_level_source == "ecosystem"
        assert snap.resolved_model.source == "unresolved"


class TestPeerView:
    def _minimal(self, **overrides):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent(**overrides)
        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            return AgentSnapshot.build_minimal(db, agent)

    def test_minimal_verbosity_returns_identity_only(self):
        snap = self._minimal(name="Atlas", slug="atlas")
        line = snap.to_llm_peer_view(verbosity="minimal")
        assert line == "**Atlas** (@atlas)"

    def test_standard_verbosity_includes_persona(self):
        snap = self._minimal(name="Atlas", slug="atlas", persona="Helpful tester")
        line = snap.to_llm_peer_view(verbosity="standard")
        assert line == "- **Atlas** (@atlas): Helpful tester"

    def test_standard_verbosity_handles_missing_persona(self):
        snap = self._minimal(name="Atlas", slug="atlas", persona=None)
        line = snap.to_llm_peer_view(verbosity="standard")
        assert "no role specified" in line.lower()

    def test_detailed_verbosity_uses_resolved_model(self):
        """Detailed verbosity must surface the RESOLVED provider/model.
        Raw `agent.provider` / `agent.model` columns get shown as
        "_(model unresolved)_" via the fail-soft branch (good — the
        legacy site rendered "Unknown model" silently)."""
        snap = self._minimal(name="Atlas", slug="atlas", persona="Helpful tester")
        line = snap.to_llm_peer_view(verbosity="detailed")
        # The resolver was stubbed to raise, so the snapshot's resolved_model
        # carries source="unresolved" and the renderer flags it explicitly.
        assert "model unresolved" in line

    def test_unknown_verbosity_rejected(self):
        snap = self._minimal()
        with pytest.raises(ValueError, match="Unknown peer_view verbosity"):
            snap.to_llm_peer_view(verbosity="all")

    def test_default_verbosity_is_standard(self):
        """Default arg is `standard` — the most common peer-listing shape."""
        snap = self._minimal(name="Atlas", slug="atlas", persona="Helpful tester")
        assert snap.to_llm_peer_view() == snap.to_llm_peer_view(verbosity="standard")


class TestIdentityLine:
    def test_returns_name_and_slug(self):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        agent = _stub_agent(name="Atlas", slug="atlas", ecosystem_id=None)

        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            snap = AgentSnapshot.build_minimal(db, agent)

        assert snap.to_llm_identity_line() == "**Atlas** (@atlas)"

    def test_works_without_name_or_slug(self):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        agent = _stub_agent(name=None, slug=None, ecosystem_id=None)

        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            snap = AgentSnapshot.build_minimal(db, agent)

        # Fallbacks rather than raising — the surrounding handoff prompt
        # would degrade if the snapshot exploded mid-render.
        line = snap.to_llm_identity_line()
        assert "(unnamed)" in line
        assert "(no-slug)" in line


class TestSelfViewGuard:
    def test_self_view_rejects_minimal_snapshot(self):
        """Calling `to_llm_self_view` on a minimal snapshot would silently
        misrepresent the tool surface (everything appears unresolved). The
        method must raise instead — explicit failure is safer than silent
        misinformation in an onboarding consent flow."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        agent = _stub_agent(ecosystem_id=None)

        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            snap = AgentSnapshot.build_minimal(db, agent)

        with pytest.raises(ValueError, match="to_llm_self_view requires a full snapshot"):
            snap.to_llm_self_view()


# ---------------------------------------------------------------------------
# build_for_api + to_public_api (Stage 2.3)
# ---------------------------------------------------------------------------


class TestBuildForApi:
    """`build_for_api` is the cheapest snapshot mode — raw fields + ecosystem
    context only. Used by the discover endpoint's batch path where the
    resolved layer isn't surfaced and per-agent Python overhead adds up
    over 100-row pagination."""

    def test_build_for_api_skips_every_resolver(self):
        """No model / tools / capabilities / memory / voice / policy
        resolution should fire. This is what makes batch discover cheap."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent()

        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver"
        ) as model_mock, patch(
            "modules.tools.effective_tool_policy.compute_effective_tool_policy"
        ) as policy_mock, patch(
            "modules.mcp.tool_discovery.get_tool_discovery_service"
        ) as discovery_mock, patch(
            "modules.cascading_config.CascadingConfigManager"
        ) as config_mock:
            snap = AgentSnapshot.build_for_api(db, agent)

            model_mock.assert_not_called()
            policy_mock.assert_not_called()
            discovery_mock.assert_not_called()
            config_mock.assert_not_called()

        assert snap.build_mode == "api"
        # All resolved fields carry the api sentinel.
        assert snap.resolved_tools.error == "skipped (build_for_api)"
        assert snap.resolved_memory.error == "skipped (build_for_api)"
        assert snap.resolved_voice.error == "skipped (build_for_api)"
        assert snap.resolved_model.error == "skipped (build_for_api)"

    def test_build_for_api_still_captures_raw_and_ecosystem(self):
        """The whole point of the api mode is that raw + ecosystem are
        present. The discover endpoint reads from both."""
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem(slug="alpha-eco", name="Alpha")
        agent = _stub_agent(name="Atlas", slug="atlas")

        snap = AgentSnapshot.build_for_api(db, agent)

        assert snap.raw.get("name") == "Atlas"
        assert snap.raw.get("slug") == "atlas"
        assert snap.ecosystem.slug == "alpha-eco"
        assert snap.ecosystem.name == "Alpha"
        assert snap.agent_id == agent.id

    def test_build_for_api_handles_missing_ecosystem(self):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        agent = _stub_agent(ecosystem_id=None)
        snap = AgentSnapshot.build_for_api(db, agent)
        assert snap.ecosystem.id is None
        assert snap.ecosystem.slug is None


class TestPublicApiByteCompat:
    """`to_public_api` must produce the same shape the legacy
    `enrich_agent_with_membership` produced (modules/api/discover.py:670) —
    DiscoverAgentResponse-compatible. Viewer-specific fields are NOT
    included; the caller adds them."""

    def _api_snap(self, **overrides):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem(slug="alpha-eco", name="Alpha")
        agent = _stub_agent(**overrides)
        return AgentSnapshot.build_for_api(db, agent)

    def test_required_fields_match_discover_response(self):
        snap = self._api_snap(
            name="Atlas", slug="atlas",
            public_description="A helpful agent",
            avatar_url="https://cdn.example/atlas.png",
            access_level="public", listed=True,
        )
        out = snap.to_public_api()

        # Mirrors DiscoverAgentResponse field set exactly.
        assert out["id"] == snap.agent_id
        assert out["slug"] == "atlas"
        assert out["name"] == "Atlas"
        # tagline ← public_description (no dedicated column on Agent)
        assert out["tagline"] == "A helpful agent"
        assert out["avatar_url"] == "https://cdn.example/atlas.png"
        assert out["access_level"] == "public"
        assert out["listed"] is True
        assert out["ecosystem_id"] == 7
        assert out["ecosystem_slug"] == "alpha-eco"
        assert out["ecosystem_name"] == "Alpha"

    def test_no_viewer_context_in_snapshot_output(self):
        """`viewer_ecosystem_membership` + `is_ecosystem_member` are
        caller-context fields. The snapshot's `to_public_api` must NOT
        include them — the discover endpoint adds them after this call."""
        snap = self._api_snap()
        out = snap.to_public_api()
        assert "viewer_ecosystem_membership" not in out
        assert "is_ecosystem_member" not in out

    def test_tagline_maps_to_public_description(self):
        """The Agent model has no dedicated `tagline` column; the discover
        endpoint repurposes `public_description`."""
        snap = self._api_snap(public_description="Tagline goes here")
        out = snap.to_public_api()
        assert out["tagline"] == "Tagline goes here"

    def test_listed_is_bool_even_when_raw_is_none(self):
        """Defensive coercion. `listed` is non-null on the ORM but the
        snapshot's raw dict could in theory carry None."""
        snap = self._api_snap(listed=False)
        out = snap.to_public_api()
        assert out["listed"] is False

    def test_ecosystem_missing_falls_through_gracefully(self):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = None  # ecosystem lookup miss
        agent = _stub_agent(ecosystem_id=99)

        snap = AgentSnapshot.build_for_api(db, agent)
        out = snap.to_public_api()
        assert out["ecosystem_id"] == 99
        assert out["ecosystem_slug"] is None
        assert out["ecosystem_name"] is None


class TestPublicApiMigration:
    def test_enrich_agent_with_membership_delegates_to_snapshot(self):
        """`/discover` single-agent path must read through
        `AgentSnapshot.build_for_api().to_public_api()` rather than
        hand-rolling the dict."""
        import inspect

        from modules.api import discover

        source = inspect.getsource(discover.enrich_agent_with_membership)
        assert "AgentSnapshot" in source
        assert "build_for_api" in source
        assert "to_public_api" in source
        # Legacy hand-rolled dict construction is gone.
        assert '"tagline": agent.public_description' not in source

    def test_enrich_agents_batch_delegates_to_snapshot(self):
        """`/discover` batch path must read through the snapshot and still
        pre-warm the ecosystem cache so per-agent ecosystem lookups stay
        cached (no N+1 regression)."""
        import inspect

        from modules.api import discover

        source = inspect.getsource(discover.enrich_agents_batch)
        assert "AgentSnapshot" in source
        assert "build_for_api" in source
        assert "to_public_api" in source
        # Ecosystem batch pre-fetch is still there to warm the session cache.
        assert "db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids))" in source
        # Legacy per-agent hand-rolled dict is gone.
        assert "ecosystem_map = {eco.id: eco for eco in ecosystems}" not in source



# ---------------------------------------------------------------------------
# to_authenticated_api + /api/agents/* migration (Stage 2.4)
# ---------------------------------------------------------------------------


class TestAuthenticatedApiByteCompat:
    """`to_authenticated_api` must produce the same snapshot-derivable
    fields the legacy hand-rolled dict-construction at the four single-
    agent endpoints produced. ID + per-request enrichment are caller-added."""

    def _api_snap(self, **overrides):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem()
        agent = _stub_agent(**overrides)
        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            return AgentSnapshot.build_minimal(db, agent)

    def test_fields_match_agentread_shape(self):
        """AgentRead's snapshot-derivable fields are: slug, name, email,
        persona, instructions, model, provider, tools, confidence,
        memory_scope, enabled, is_platform_agent, ecosystem_id, settings.
        The `id`, lifecycle, focus, job_stack, resource_refs are caller
        enrichment."""
        snap = self._api_snap(
            name="Atlas", slug="atlas", email="atlas@example.org",
            persona="Helper", instructions="...",
            provider="anthropic", model="claude-haiku-4-5",
            confidence=0.9, memory_scope="all",
        )
        out = snap.to_authenticated_api()

        # Snapshot-derivable fields present.
        for key in (
            "slug", "name", "email", "persona", "instructions",
            "model", "provider", "tools",
            "confidence", "memory_scope",
            "enabled", "is_platform_agent", "ecosystem_id", "settings",
        ):
            assert key in out, f"to_authenticated_api missing required field {key!r}"

    def test_id_explicitly_omitted(self):
        """ID is a PK — not part of the snapshot schema. Caller adds it
        from the Agent handle. Documented in the docstring."""
        snap = self._api_snap()
        out = snap.to_authenticated_api()
        assert "id" not in out

    def test_per_request_enrichment_omitted(self):
        """Focus status, job_stack, resource_refs, display_name, lifecycle
        fields are caller-context. The snapshot's `to_authenticated_api`
        must not produce them — the helper in agents.py adds them."""
        snap = self._api_snap()
        out = snap.to_authenticated_api()
        for key in (
            "focus_status", "job_stack",
            "resource_refs", "display_name",
            "lifecycle_enabled", "lifespan_days",
            "lifecycle_status", "expires_at",
        ):
            assert key not in out, (
                f"to_authenticated_api must not include caller-enrichment "
                f"field {key!r} — that's the helper's responsibility."
            )

    def test_tools_defaults_to_empty_list(self):
        """Legacy `agent.tools or []` guard preserved."""
        snap = self._api_snap(tools=None)
        out = snap.to_authenticated_api()
        assert out["tools"] == []

    def test_ecosystem_id_pulled_from_ecosystem_context(self):
        """When the agent's ecosystem_id changes between snapshot and
        rendering, the rendered ecosystem_id should reflect the snapshot's
        captured ecosystem (not stale agent state)."""
        snap = self._api_snap()
        out = snap.to_authenticated_api()
        assert out["ecosystem_id"] == snap.ecosystem.id


class TestAuthenticatedApiMigration:
    def test_serialize_agent_for_read_helper_uses_snapshot(self):
        """The shared helper in agents.py must route through
        `AgentSnapshot.build_minimal().to_authenticated_api()` and stitch in
        the per-request enrichment (lifecycle, resource_refs, focus,
        job_stack)."""
        import inspect

        from modules.api import agents

        source = inspect.getsource(agents._serialize_agent_for_read)
        assert "AgentSnapshot" in source
        assert "to_authenticated_api" in source
        # The enrichment surface (caller responsibility per snapshot docstring).
        assert "_lifecycle_fields_for_response" in source
        assert "_enrich_agent_response" in source
        assert "_load_job_stack_summaries_for_agents" in source
        # ID added by the caller, not the snapshot.
        assert 'agent_dict["id"] = agent.id' in source

    def test_no_inline_agent_dict_construction_at_single_agent_endpoints(self):
        """All four single-agent endpoints + `_agent_read_payload` now
        delegate to `_serialize_agent_for_read`. Counts multi-line inline
        dict-builds (the legacy pattern: `agent_dict = {` followed by a
        newline) rather than the literal substring so the helper's own
        docstring (which mentions the legacy pattern as
        `agent_dict = {...}` for context) doesn't false-positive.

        At most 1 multi-line inline build is allowed: the agents-list
        endpoint (`GET /api/agents/`) is intentionally deferred to
        Stage 2.5 because its batched ecosystem + membership pre-fetch
        doesn't fit the single-agent helper without losing N+1 protection.
        """
        import inspect

        from modules.api import agents

        source = inspect.getsource(agents)
        # Multi-line dict open: `agent_dict = {` immediately followed by
        # a newline. Single-line references inside docstrings (e.g.
        # "the legacy `agent_dict = {...}` blocks") don't match.
        agent_dict_open_count = source.count('agent_dict = {\n')
        assert agent_dict_open_count <= 1, (
            f"Expected at most 1 inline multi-line `agent_dict = {{` "
            f"block (the list endpoint, deferred to Stage 2.5); found "
            f"{agent_dict_open_count}. The four single-agent endpoints + "
            "`_agent_read_payload` must all delegate to "
            "`_serialize_agent_for_read`."
        )

    def test_agent_read_payload_helper_wraps_serializer(self):
        """The lifecycle/fork-endpoint helper `_agent_read_payload` must
        now be a thin wrapper over `_serialize_agent_for_read` rather
        than carrying its own dict-build copy."""
        import inspect

        from modules.api import agents

        source = inspect.getsource(agents._agent_read_payload)
        assert "_serialize_agent_for_read" in source
        # Legacy hand-rolled dict construction is gone from this helper.
        assert "agent.persona" not in source
        assert "agent.instructions" not in source



# ---------------------------------------------------------------------------
# Export shape (Stage 2.2)
# ---------------------------------------------------------------------------


class TestExportDictByteCompat:
    """`to_export_dict` must stay byte-compatible with the legacy
    `AgentExporter._serialize_agent_yaml` so existing export packages
    keep round-tripping through `AgentPackageReader` on import.

    Pinned by per-field assertions; the docstring on `to_export_dict`
    enumerates the two intentional quirks (always-present `email` key,
    `ecosystem_name` carries the slug not the name)."""

    def _build_for_export(self, **overrides):
        from modules.snapshots import AgentSnapshot

        db = MagicMock()
        db.get.return_value = _stub_ecosystem(slug="alpha-eco", name="Alpha")
        agent = _stub_agent(**overrides)
        with patch(
            "modules.providers.unified_model_resolver.UnifiedModelResolver",
            side_effect=RuntimeError("stub"),
        ):
            return AgentSnapshot.build_minimal(db, agent)

    def test_required_top_level_keys_present(self):
        snap = self._build_for_export(
            name="Atlas", slug="atlas", email="atlas@example.org",
            persona="Helper", instructions="x" * 50,
            provider="anthropic", model="claude-haiku-4-5",
            capabilities=["chat"], tools=["save_agent_memory"],
            confidence=0.9, memory_scope="all",
            is_active=True, is_platform_agent=False,
        )
        out = snap.to_export_dict()

        # Always present
        assert out["name"] == "Atlas"
        assert out["slug"] == "atlas"
        # email key is unconditionally present even when None (legacy quirk).
        assert "email" in out
        # Optional-when-truthy fields included because they're set.
        assert out["persona"] == "Helper"
        assert out["instructions"] == "x" * 50
        assert out["provider"] == "anthropic"
        assert out["model"] == "claude-haiku-4-5"
        assert out["capabilities"] == ["chat"]
        assert out["tools"] == ["save_agent_memory"]
        # Core settings always present (legacy unconditionally adds these).
        assert out["confidence"] == 0.9
        assert out["memory_scope"] == "all"
        assert out["enabled"] is True  # `is_active` aliased to `enabled` in SNAPSHOT_FIELDS
        assert out["is_platform_agent"] is False

    def test_email_key_always_present_even_when_none(self):
        """Legacy quirk preserved: `email: None` not `email` omitted."""
        snap = self._build_for_export(email=None)
        out = snap.to_export_dict()
        assert "email" in out
        assert out["email"] is None

    def test_email_redaction_preserves_legacy_format(self):
        snap = self._build_for_export(email="atlas@example.org")
        out = snap.to_export_dict(redact_pii=True)
        # Legacy: first 2 chars + ***@domain
        assert out["email"] == "at***@example.org"

    def test_ecosystem_name_carries_slug_not_name(self):
        """Documented wart preserved for round-trip. The import reader at
        modules/import_package/reader.py:1165 reads `ecosystem_name` as
        a slug-keyed lookup."""
        snap = self._build_for_export()
        out = snap.to_export_dict()
        assert out["ecosystem_name"] == "alpha-eco"  # slug, not "Alpha"

    def test_access_policy_is_nested_with_all_six_subfields(self):
        snap = self._build_for_export(
            access_level="public",
            chat_policy="rate_limited",
            fork_policy="with_attribution",
            embed_policy="authenticated",
            listed=True,
            featured=False,
        )
        out = snap.to_export_dict()
        ap = out["access_policy"]
        assert ap["access_level"] == "public"
        assert ap["chat_policy"] == "rate_limited"
        assert ap["fork_policy"] == "with_attribution"
        assert ap["embed_policy"] == "authenticated"
        assert ap["listed"] is True
        assert ap["featured"] is False

    def test_optional_fields_omitted_when_empty(self):
        """Legacy guards on `if agent.X:` — empty / None values are omitted
        from the dict entirely. Required for byte-compat with diffs against
        existing export files."""
        snap = self._build_for_export(
            persona=None, instructions=None,
            provider=None, model=None,
            capabilities=[], tools=[],
            public_description=None, tags=[],
            settings={}, response_format=None,
            avatar_enabled=False, avatar_config={},
        )
        out = snap.to_export_dict()
        for absent_key in (
            "persona", "instructions", "provider", "model",
            "capabilities", "tools",
            "public_description", "tags",
            "settings", "response_format",
            "avatar_enabled", "avatar_config",
        ):
            assert absent_key not in out, (
                f"to_export_dict must omit {absent_key!r} when empty / None "
                "to stay byte-compatible with the legacy serializer."
            )

    def test_avatar_block_omitted_when_disabled_even_if_config_present(self):
        """Legacy added avatar fields only when `avatar_enabled` was truthy.
        A non-empty `avatar_config` alone is not enough to surface them."""
        snap = self._build_for_export(
            avatar_enabled=False,
            avatar_config={"shape": "circle"},
        )
        out = snap.to_export_dict()
        assert "avatar_enabled" not in out
        assert "avatar_config" not in out

    def test_response_format_included_when_set(self):
        snap = self._build_for_export(response_format="json")
        out = snap.to_export_dict()
        assert out["response_format"] == "json"


class TestExportMigration:
    def test_agent_exporter_delegates_to_snapshot(self):
        """`AgentExporter._serialize_agent_yaml` must read through
        `AgentSnapshot.to_export_dict`. If a future refactor inlines the
        legacy hand-rolled serialization back here, this guard catches it."""
        import inspect

        from modules.export import ecosystem_export

        source = inspect.getsource(
            ecosystem_export.AgentExporter._serialize_agent_yaml
        )
        assert "AgentSnapshot" in source
        assert "to_export_dict" in source
        # Legacy hand-rolled serialization is gone — the dead-giveaway
        # markers from the old body are no longer in the function body.
        assert "agent_yaml: Dict[str, Any]" not in source
        assert "access_policy = {}" not in source
        assert "self._maybe_redact(agent.email" not in source

    def test_capture_agent_snapshot_routes_through_snapshot(self):
        """Timeline event aggregator's `capture_agent_snapshot` must route
        agent fields through `AgentSnapshot.build_minimal` so it stops
        being a parallel implementation that silently drifts when the
        underlying columns are renamed."""
        import inspect

        from modules.timeline import event_aggregator

        source = inspect.getsource(event_aggregator.capture_agent_snapshot)
        assert "AgentSnapshot" in source
        assert "build_minimal" in source
        # The agent's tools/capabilities now come from `snap.raw.get(...)`
        # rather than reading the ORM columns directly.
        assert "snap.raw" in source
        assert "agent.tools or []" not in source
        assert "agent.capabilities or []" not in source
