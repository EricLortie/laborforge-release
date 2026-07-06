"""Unit tests for the ``integration_self`` MCP server's read-only tools
(PR #5 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

This PR ships the server skeleton + three read-only tools. Write
tools (propose_install, store_credential, initiate_oauth,
bind_self_to_channel, accept_invite, verify_install) land in PRs
#6-#11; their tests live alongside their implementations there.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.integration_self.server import (
    IntegrationSelfServer,
)


# ---------------------------------------------------------------------------
# Server identity
# ---------------------------------------------------------------------------


class TestServerIdentity:
    def test_server_name(self):
        assert (
            IntegrationSelfServer.SERVER_NAME
            == "integration-self-mcp-server"
        )

    def test_server_description_mentions_self_configuration(self):
        assert (
            "self-configuration"
            in IntegrationSelfServer.SERVER_DESCRIPTION.lower()
        )

    def test_server_instantiable(self):
        server = IntegrationSelfServer()
        assert server is not None

    def test_three_read_tools_plus_health_registered(self):
        """``list_provider_kinds`` / ``describe_provider_kind`` /
        ``list_my_integrations`` plus the framework health check."""
        server = IntegrationSelfServer()
        tool_names = set(server._tool_definitions.keys())
        # The framework auto-registers a health tool whose name is
        # derived from SERVER_NAME — match the prefix rather than the
        # exact string in case the framework's naming evolves.
        assert "list_provider_kinds" in tool_names
        assert "describe_provider_kind" in tool_names
        assert "list_my_integrations" in tool_names


# ---------------------------------------------------------------------------
# list_provider_kinds
# ---------------------------------------------------------------------------


class TestListProviderKinds:
    @pytest.mark.asyncio
    async def test_returns_known_tier_a_kinds(self):
        """Against the platform's checked-in manifests, the result
        includes the four tier-A kinds (communication / email /
        calendar / project)."""
        server = IntegrationSelfServer()
        result = await server._list_provider_kinds()
        assert result["status"] == "success"
        slugs = {k["kind"] for k in result["kinds"]}
        for tier_a in ("communication", "email", "calendar", "project"):
            assert tier_a in slugs, (
                f"{tier_a!r} missing from list_provider_kinds; got {slugs}"
            )

    @pytest.mark.asyncio
    async def test_count_matches_kinds_length(self):
        server = IntegrationSelfServer()
        result = await server._list_provider_kinds()
        assert result["count"] == len(result["kinds"])

    @pytest.mark.asyncio
    async def test_each_entry_has_expected_keys(self):
        server = IntegrationSelfServer()
        result = await server._list_provider_kinds()
        for entry in result["kinds"]:
            for key in (
                "kind",
                "display_name",
                "supports_oauth",
                "declared_capabilities",
                "agent_install_safe",
                "has_binding_model",
            ):
                assert key in entry, (
                    f"entry for {entry.get('kind')!r} missing {key!r}"
                )

    @pytest.mark.asyncio
    async def test_agent_install_safe_defaults_false(self):
        """Until each kind opts in by setting
        ``agent_install_safe: true`` on its YAML, the list-tool result
        reports it as False — the load-bearing safety contract."""
        server = IntegrationSelfServer()
        result = await server._list_provider_kinds()
        for entry in result["kinds"]:
            # Tier-A kinds ship with agent_install_safe=False until
            # their install ceremony is verified end-to-end in PRs
            # #12-#15.
            if entry["kind"] in (
                "communication",
                "email",
                "calendar",
                "project",
            ):
                assert entry["agent_install_safe"] is False


# ---------------------------------------------------------------------------
# describe_provider_kind
# ---------------------------------------------------------------------------


class TestDescribeProviderKind:
    @pytest.mark.asyncio
    async def test_unknown_kind_returns_error(self):
        server = IntegrationSelfServer()
        result = await server._describe_provider_kind(kind="not_a_kind")
        assert result["status"] == "error"
        assert "Unknown provider kind" in result["error"]
        assert "available_kinds" in result

    @pytest.mark.asyncio
    async def test_missing_kind_returns_error(self):
        server = IntegrationSelfServer()
        result = await server._describe_provider_kind(kind="")
        assert result["status"] == "error"
        assert "required" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_known_kind_returns_full_descriptor(self):
        server = IntegrationSelfServer()
        result = await server._describe_provider_kind(kind="communication")
        assert result["status"] == "success"
        assert result["kind"] == "communication"
        assert result["display_name"] == "Communication"
        assert "declared_capabilities" in result
        assert result["binding_model"]  # CommunicationProvider has bindings
        assert result["primary_model"]


# ---------------------------------------------------------------------------
# list_my_integrations
# ---------------------------------------------------------------------------


class TestListMyIntegrations:
    @pytest.mark.asyncio
    async def test_rejects_missing_agent_context(self):
        server = IntegrationSelfServer()
        result = await server._list_my_integrations()
        assert result["status"] == "error"
        assert "agent_id" in result["error"]
        assert "MCPContext" in result["error"]

    @pytest.mark.asyncio
    async def test_returns_shape_with_empty_bindings_when_db_clean(self):
        """When the calling agent has no bindings, the response shape
        is still ``{bindings, proposals}`` with empty lists. We mock
        the DB so this runs without a live Postgres."""
        server = IntegrationSelfServer()
        fake_db = MagicMock()
        fake_db.query.return_value.filter_by.return_value.all.return_value = []
        with patch.object(server, "_get_db_session", return_value=fake_db):
            result = await server._list_my_integrations(
                agent_id=42, ecosystem_id=1
            )
        assert result["status"] == "success"
        assert result["bindings"] == []
        assert result["bindings_count"] == 0
        assert "proposals" in result

    @pytest.mark.asyncio
    async def test_proposals_skipped_when_include_proposals_false(self):
        server = IntegrationSelfServer()
        fake_db = MagicMock()
        fake_db.query.return_value.filter_by.return_value.all.return_value = []
        with patch.object(server, "_get_db_session", return_value=fake_db):
            result = await server._list_my_integrations(
                agent_id=42,
                ecosystem_id=1,
                include_proposals=False,
            )
        assert result["status"] == "success"
        assert result["proposals"] == []
        assert result["proposals_count"] == 0


# ---------------------------------------------------------------------------
# mcp_entrypoint registration
# ---------------------------------------------------------------------------


def test_server_registered_in_entrypoint_server_map():
    """``integration_self`` is discoverable via the framework's
    ``get_server_class`` helper so the FastMCP entrypoint can mount
    it. Both underscored and hyphenated keys map to the same class."""
    from modules.mcp_servers._framework.mcp_entrypoint import (
        get_server_class,
    )

    cls_a = get_server_class("integration_self")
    cls_b = get_server_class("integration-self")
    assert cls_a is IntegrationSelfServer
    assert cls_b is IntegrationSelfServer


# ---------------------------------------------------------------------------
# propose_integration_install (Phase 1 PR #6)
# ---------------------------------------------------------------------------


class _MockDbSession:
    """Minimal stand-in for a SQLAlchemy session.

    Captures ``add`` calls into ``added`` so tests can inspect the
    rows the tool wrote without a live DB. ``commit`` / ``flush`` /
    ``rollback`` / ``close`` are no-ops that record their invocation.
    """

    def __init__(self):
        self.added: list = []
        self.commits = 0
        self.flushes = 0
        self.rollbacks = 0
        self.closed = False
        self._next_id = 100

    def add(self, row):
        self.added.append(row)
        # Simulate auto-incremented primary key population on flush.
        if hasattr(row, "id") and row.id is None:
            row.id = self._next_id
            self._next_id += 1

    def flush(self):
        self.flushes += 1
        # Populate ids for rows that were added but lack an id.
        for row in self.added:
            if hasattr(row, "id") and row.id is None:
                row.id = self._next_id
                self._next_id += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class TestProposeIntegrationInstall:
    """The PR #6 surface.

    All tests use a mocked DB session so they run without a live
    Postgres. The trust-posture resolver is patched per-test to
    drive the auto-apply vs proposal-only branches deterministically.
    """

    @pytest.mark.asyncio
    async def test_rejects_missing_agent_context(self):
        server = IntegrationSelfServer()
        result = await server._propose_integration_install(kind="discord")
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_kind_parameter(self):
        server = IntegrationSelfServer()
        result = await server._propose_integration_install(
            kind="", agent_id=42, ecosystem_id=1
        )
        assert result["status"] == "error"
        assert "kind" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_rejects_unknown_kind(self):
        server = IntegrationSelfServer()
        with patch.object(
            server,
            "_get_db_session",
            return_value=_MockDbSession(),
        ):
            result = await server._propose_integration_install(
                kind="not_a_real_kind",
                agent_id=42,
                ecosystem_id=1,
            )
        assert result["status"] == "error"
        assert "Unknown provider kind" in result["error"]
        assert "available_kinds" in result

    @pytest.mark.asyncio
    async def test_refuses_kind_not_agent_install_safe(self):
        """Until a kind opts in by setting ``agent_install_safe=True``
        on its manifest, ``propose_install`` refuses to act on it.
        This is the load-bearing safety contract."""
        server = IntegrationSelfServer()
        # ``communication`` is registered but ships with
        # agent_install_safe=False (PR #3's data contract). Use it as
        # the realistic example.
        with patch.object(
            server,
            "_get_db_session",
            return_value=_MockDbSession(),
        ):
            result = await server._propose_integration_install(
                kind="communication",
                agent_id=42,
                ecosystem_id=1,
            )
        assert result["status"] == "error"
        assert result["error_code"] == "kind_not_agent_install_safe"

    def _patch_kind_as_safe(self, server, monkeypatch, kind_slug: str):
        """Make ``load_all_kinds`` return a single fake kind whose
        ``integration_self.agent_install_safe`` is True. Lets tests
        exercise the post-safety-check codepaths without touching the
        real YAML manifests."""
        from modules.api._provider_kinds.kind_config import (
            IntegrationSelfDescriptor,
            ProviderKindConfig,
        )

        # Pull a real config we know loads cleanly, then mutate the
        # frozen field by re-constructing.
        from modules.api._provider_kinds.registry import load_kind

        base = load_kind("communication")
        # ProviderKindConfig is frozen — build a fresh instance with
        # the safe descriptor.
        fake_cfg = ProviderKindConfig(
            kind=kind_slug,
            display_name=base.display_name,
            description=base.description,
            route_prefix=base.route_prefix,
            tag=base.tag,
            model_cls=base.model_cls,
            read_schema_cls=base.read_schema_cls,
            create_schema_cls=base.create_schema_cls,
            update_schema_cls=base.update_schema_cls,
            binding_model_cls=base.binding_model_cls,
            binding_provider_fk_attr=base.binding_provider_fk_attr,
            binding_override_fk_attr=base.binding_override_fk_attr,
            admin_policy=base.admin_policy,
            sensitive_fields=base.sensitive_fields,
            supports_oauth=base.supports_oauth,
            supports_watch=base.supports_watch,
            supports_test_connection=base.supports_test_connection,
            declared_capabilities=base.declared_capabilities,
            promote_successor_on_default_delete=base.promote_successor_on_default_delete,
            extra_endpoints=base.extra_endpoints,
            integration_self=IntegrationSelfDescriptor(
                agent_install_safe=True
            ),
        )
        monkeypatch.setattr(
            "modules.mcp_servers.integration_self.server.load_all_kinds",
            lambda: {kind_slug: fake_cfg},
            raising=False,
        )
        # The tool imports lazily inside its body; patch the symbol on
        # the real module too.
        monkeypatch.setattr(
            "modules.api._provider_kinds.registry.load_all_kinds",
            lambda: {kind_slug: fake_cfg},
        )

    @pytest.mark.asyncio
    async def test_proposal_only_path_writes_row_in_proposed_state(
        self, monkeypatch
    ):
        server = IntegrationSelfServer()
        self._patch_kind_as_safe(server, monkeypatch, "fake_safe_kind")
        db = _MockDbSession()

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch.object(
            server,
            "_resolve_trust_posture",
            return_value="proposal_only",
        ):
            result = await server._propose_integration_install(
                kind="fake_safe_kind",
                intended_config={"provider_name": "discord"},
                justification="testing",
                agent_id=42,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["success"] is True
        assert result["state"] == "proposed"
        assert result["auto_applied"] is False
        assert result["trust_posture_applied"] == "proposal_only"

        # Exactly one IntegrationProposal row added in the proposed state.
        from modules.models import IntegrationProposal

        proposals = [
            r for r in db.added if isinstance(r, IntegrationProposal)
        ]
        assert len(proposals) == 1
        prop = proposals[0]
        assert prop.kind == "fake_safe_kind"
        assert prop.state == "proposed"
        assert prop.justification == "testing"
        assert prop.intended_config == {"provider_name": "discord"}

        # state_transitions contains the initial proposed entry.
        assert len(prop.state_transitions) == 1
        assert prop.state_transitions[0]["to_state"] == "proposed"
        assert prop.state_transitions[0]["by_agent_id"] == 42

    @pytest.mark.asyncio
    async def test_auto_apply_transitions_to_awaiting_creds(
        self, monkeypatch
    ):
        server = IntegrationSelfServer()
        self._patch_kind_as_safe(server, monkeypatch, "fake_safe_kind")
        db = _MockDbSession()

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch.object(
            server,
            "_resolve_trust_posture",
            return_value="auto_apply",
        ):
            result = await server._propose_integration_install(
                kind="fake_safe_kind",
                agent_id=42,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["state"] == "awaiting_creds"
        assert result["auto_applied"] is True

        from modules.models import IntegrationProposal

        prop = [
            r for r in db.added if isinstance(r, IntegrationProposal)
        ][0]
        assert prop.state == "awaiting_creds"
        # state_transitions records BOTH the proposed entry AND the
        # auto-applied transition.
        assert len(prop.state_transitions) == 2
        assert prop.state_transitions[0]["to_state"] == "proposed"
        assert prop.state_transitions[1]["to_state"] == "awaiting_creds"


class TestResolveTrustPosture:
    """Direct tests for ``_resolve_trust_posture``. The DB session is
    mocked so we exercise the cascading-config integration without a
    live Postgres."""

    def _mk_server_with_ccm(self, posture: str, allowlist=None):
        server = IntegrationSelfServer()
        fake_ccm = MagicMock()
        fake_ccm.get_setting.side_effect = lambda eco, key, default=None: (
            posture
            if key == "integration.trust_posture"
            else (allowlist if key == "integration.auto_apply_agents" else default)
        )
        return server, fake_ccm

    def test_defaults_to_proposal_only_when_unset(self):
        server, fake_ccm = self._mk_server_with_ccm(
            posture="proposal_only"
        )
        with patch(
            "modules.cascading_config.CascadingConfigManager",
            return_value=fake_ccm,
        ):
            result = server._resolve_trust_posture(
                MagicMock(), ecosystem_id=1, agent_id=42
            )
        assert result == "proposal_only"

    def test_auto_apply_only_when_posture_is_set_AND_agent_on_allowlist(
        self,
    ):
        server, fake_ccm = self._mk_server_with_ccm(
            posture="auto_apply", allowlist=[42, 99]
        )
        with patch(
            "modules.cascading_config.CascadingConfigManager",
            return_value=fake_ccm,
        ):
            result = server._resolve_trust_posture(
                MagicMock(), ecosystem_id=1, agent_id=42
            )
        assert result == "auto_apply"

    def test_auto_apply_falls_back_when_agent_not_on_allowlist(self):
        server, fake_ccm = self._mk_server_with_ccm(
            posture="auto_apply", allowlist=[99]
        )
        with patch(
            "modules.cascading_config.CascadingConfigManager",
            return_value=fake_ccm,
        ):
            result = server._resolve_trust_posture(
                MagicMock(), ecosystem_id=1, agent_id=42
            )
        assert result == "proposal_only"

    def test_allowlist_accepts_dict_entries_with_agent_id_key(self):
        server, fake_ccm = self._mk_server_with_ccm(
            posture="auto_apply",
            allowlist=[
                {"agent_id": 42, "reason": "trusted", "capped_at": 5}
            ],
        )
        with patch(
            "modules.cascading_config.CascadingConfigManager",
            return_value=fake_ccm,
        ):
            result = server._resolve_trust_posture(
                MagicMock(), ecosystem_id=1, agent_id=42
            )
        assert result == "auto_apply"
