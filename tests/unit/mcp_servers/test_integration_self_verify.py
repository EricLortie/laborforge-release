"""Unit tests for ``IntegrationSelfServer._verify_install`` (PR #11 of
the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

The tool runs the provider's health check + any kind-specific smoke
(Discord slash-command sync via ``PUT /applications/{id}/commands``)
and advances the proposal through ``inbound_routing_configured`` →
``verified`` → ``active``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.integration_self.server import (
    IntegrationSelfServer,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_descriptor(*, credential_shapes=None, co_writes=None):
    from modules.api._provider_kinds.kind_config import (
        IntegrationSelfDescriptor,
    )

    return IntegrationSelfDescriptor(
        agent_install_safe=True,
        credential_shapes=tuple(credential_shapes or ()),
        co_writes=tuple(co_writes or ()),
    )


def _patch_kind(monkeypatch, kind_slug, descriptor):
    from modules.api._provider_kinds.kind_config import ProviderKindConfig
    from modules.api._provider_kinds.registry import load_kind

    base = load_kind("communication")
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
        promote_successor_on_default_delete=(
            base.promote_successor_on_default_delete
        ),
        extra_endpoints=base.extra_endpoints,
        integration_self=descriptor,
    )
    monkeypatch.setattr(
        "modules.api._provider_kinds.registry.load_all_kinds",
        lambda: {kind_slug: fake_cfg},
    )
    return fake_cfg


class _MockDb:
    def __init__(self, *, proposal=None, provider_row=None):
        self._proposal = proposal
        self._provider_row = provider_row
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.added: list = []

    def query(self, model):
        # Distinguish IntegrationProposal vs provider row by class name.
        chain = MagicMock()
        chain.filter.return_value = chain
        if hasattr(model, "__name__") and "Proposal" in model.__name__:
            chain.first.return_value = self._proposal
        else:
            chain.first.return_value = self._provider_row
        return chain

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _make_proposal(
    *,
    state="binding_created",
    proposal_id=42,
    kind="test_kind",
    agent_id=7,
    ecosystem_id=1,
    completed_provider_id=500,
):
    p = MagicMock()
    p.id = proposal_id
    p.kind = kind
    p.state = state
    p.agent_id = agent_id
    p.ecosystem_id = ecosystem_id
    p.intended_config = {}
    p.intended_binding = {}
    p.state_transitions = []
    p.completed_provider_id = completed_provider_id
    p.completed_at = None
    return p


def _make_provider_row(
    *,
    provider_name="discord",
    application_id="app-id-123",
    bot_token="bot-tok-456",
    is_active=True,
    oauth_status="connected",
):
    row = MagicMock()
    row.id = 500
    row.is_active = is_active
    row.oauth_status = oauth_status
    row.provider_config = {
        "provider_name": provider_name,
        "application_id": application_id,
        "bot_token": bot_token,
    }
    row.provider_name = provider_name
    # No health_check method by default — exercises the fallback path.
    if hasattr(row, "health_check"):
        del row.health_check
    return row


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidation:
    @pytest.mark.asyncio
    async def test_rejects_missing_context(self):
        server = IntegrationSelfServer()
        result = await server._verify_install(proposal_id=1)
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_proposal_id(self):
        server = IntegrationSelfServer()
        result = await server._verify_install(
            proposal_id=None, agent_id=7, ecosystem_id=1
        )
        assert "proposal_id" in result["error"]

    @pytest.mark.asyncio
    async def test_unknown_proposal_returns_not_found(self):
        server = IntegrationSelfServer()
        db = _MockDb(proposal=None)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._verify_install(
                proposal_id=999, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "proposal_not_found"

    @pytest.mark.asyncio
    async def test_wrong_state_rejected(self):
        proposal = _make_proposal(state="awaiting_creds")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "wrong_state"

    @pytest.mark.asyncio
    async def test_no_provider_row_rejected(self):
        proposal = _make_proposal(completed_provider_id=None)
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "no_provider_row"


# ---------------------------------------------------------------------------
# Provider health check
# ---------------------------------------------------------------------------


class TestProviderHealth:
    def test_active_and_authenticated_passes_fallback(self):
        server = IntegrationSelfServer()
        provider = _make_provider_row(
            is_active=True, oauth_status="connected"
        )
        result = server._verify_provider_health(provider)
        assert result["ok"] is True

    def test_needs_auth_fails(self):
        server = IntegrationSelfServer()
        provider = _make_provider_row(
            is_active=True, oauth_status="needs_auth"
        )
        result = server._verify_provider_health(provider)
        assert result["ok"] is False

    def test_inactive_fails(self):
        server = IntegrationSelfServer()
        provider = _make_provider_row(
            is_active=False, oauth_status="connected"
        )
        result = server._verify_provider_health(provider)
        assert result["ok"] is False

    def test_health_check_method_takes_precedence(self):
        server = IntegrationSelfServer()
        provider = MagicMock(is_active=True, oauth_status="connected")
        provider.health_check = MagicMock(
            return_value={"ok": False, "reason": "rate-limited"}
        )
        provider.provider_config = {}
        result = server._verify_provider_health(provider)
        assert result["ok"] is False


# ---------------------------------------------------------------------------
# Discord slash-command sync
# ---------------------------------------------------------------------------


class TestDiscordSlashCommandSync:
    def test_missing_application_id_skips(self):
        server = IntegrationSelfServer()
        provider = MagicMock()
        provider.provider_config = {"bot_token": "tok"}
        result = server._discord_slash_command_sync(provider)
        assert result["ok"] is False
        assert "application_id" in result["details"]

    def test_missing_bot_token_skips(self):
        server = IntegrationSelfServer()
        provider = MagicMock()
        provider.provider_config = {"application_id": "app"}
        result = server._discord_slash_command_sync(provider)
        assert result["ok"] is False
        assert "bot_token" in result["details"]

    def test_happy_path_calls_discord_put(self):
        server = IntegrationSelfServer()
        provider = _make_provider_row()
        fake_resp = MagicMock(
            status_code=200, content=b"[]"
        )
        fake_resp.json.return_value = [{"id": "cmd1"}, {"id": "cmd2"}]

        with patch("requests.put", return_value=fake_resp) as put:
            result = server._discord_slash_command_sync(provider)

        assert result["ok"] is True
        assert result["commands_registered"] == 2
        url = put.call_args.args[0]
        assert "discord.com/api/v10/applications/app-id-123/commands" in url
        # Authorization uses Bot token.
        assert (
            put.call_args.kwargs["headers"]["Authorization"]
            == "Bot bot-tok-456"
        )

    def test_4xx_returns_error(self):
        server = IntegrationSelfServer()
        provider = _make_provider_row()
        fake_resp = MagicMock(
            status_code=403, content=b"forbidden", text="forbidden"
        )

        with patch("requests.put", return_value=fake_resp):
            result = server._discord_slash_command_sync(provider)

        assert result["ok"] is False
        assert "HTTP 403" in result["details"]


# ---------------------------------------------------------------------------
# Happy path: full state advance
# ---------------------------------------------------------------------------


class TestHappyPathAdvance:
    @pytest.mark.asyncio
    async def test_discord_install_advances_through_to_active(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(credential_shapes=[])
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(kind="test_kind")
        provider = _make_provider_row()
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal, provider_row=provider)

        fake_resp = MagicMock(status_code=200, content=b"[]")
        fake_resp.json.return_value = [{"id": "cmd1"}]

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch("requests.put", return_value=fake_resp):
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["status"] == "success"
        assert result["state"] == "active"
        assert proposal.state == "active"
        assert proposal.completed_at is not None
        # state_transitions records inbound_routing_configured →
        # verified → active.
        states = [t["to_state"] for t in proposal.state_transitions]
        assert "inbound_routing_configured" in states
        assert "verified" in states
        assert states[-1] == "active"

    @pytest.mark.asyncio
    async def test_non_discord_kind_skips_slash_sync(self, monkeypatch):
        descriptor = _make_descriptor(credential_shapes=[])
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(kind="test_kind")
        provider = _make_provider_row(provider_name="linear")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal, provider_row=provider)

        with patch.object(server, "_get_db_session", return_value=db):
            # No requests.put mock because we don't expect Discord sync.
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["status"] == "success"
        assert result["state"] == "active"
        # Only the provider_health step ran.
        step_names = [s["name"] for s in result["steps_run"]]
        assert step_names == ["provider_health"]


# ---------------------------------------------------------------------------
# Failure paths preserve binding_created state
# ---------------------------------------------------------------------------


class TestFailurePathsPreserveState:
    @pytest.mark.asyncio
    async def test_health_failure_keeps_binding_created(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(credential_shapes=[])
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(kind="test_kind")
        provider = _make_provider_row(oauth_status="needs_auth")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal, provider_row=provider)

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["error_code"] == "health_check_failed"
        assert proposal.state == "binding_created"

    @pytest.mark.asyncio
    async def test_slash_sync_failure_keeps_binding_created(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(credential_shapes=[])
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(kind="test_kind")
        provider = _make_provider_row()
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal, provider_row=provider)

        fake_resp = MagicMock(
            status_code=500, content=b"err", text="server error"
        )

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch("requests.put", return_value=fake_resp):
            result = await server._verify_install(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["error_code"] == "slash_command_sync_failed"
        assert proposal.state == "binding_created"
