"""Unit tests for ``IntegrationSelfServer._initiate_oauth`` /
``_complete_oauth`` (PR #9 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

PR #9 ships two coupled tools:

  - ``initiate_oauth`` builds the OAuth authorize URL via the existing
    ``IntegrationOAuthService.get_authorization_url`` and transitions
    the proposal to ``oauth_url_emitted``.
  - ``complete_oauth`` consumes a callback URL the operator paste-backs
    from their browser, exchanges the ``code`` parameter for tokens
    (standard OAuth) or confirms the guild_id (Discord bot install),
    transitions to ``credentials_stored`` once required slots are
    filled.

These tests run without a live IntegrationOAuthService / live cache —
the service is mocked at the import boundary so the suite stays at
the unit-test tier.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.mcp_servers.integration_self.server import (
    IntegrationSelfServer,
)


# ---------------------------------------------------------------------------
# Helpers (largely shared shape with PR #8's tests)
# ---------------------------------------------------------------------------


def _make_descriptor(*, credential_shapes, oauth_config_key=None):
    from modules.api._provider_kinds.kind_config import (
        IntegrationSelfDescriptor,
    )

    return IntegrationSelfDescriptor(
        agent_install_safe=True,
        credential_shapes=tuple(credential_shapes),
        oauth_config_key=oauth_config_key,
    )


def _make_shape(*, slot, kind_value, required=True):
    from modules.api._provider_kinds.kind_config import (
        CredentialShape,
        CredentialShapeKind,
    )

    return CredentialShape(
        kind=CredentialShapeKind(kind_value),
        slot=slot,
        required=required,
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


class _MockDb:
    def __init__(self, *, proposal=None):
        self._proposal = proposal
        self.committed = 0
        self.rolled_back = 0
        self.added: list = []
        self.closed = False

    def query(self, model):
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.first.return_value = self._proposal
        return chain

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed = True


def _make_proposal(
    *,
    state="awaiting_creds",
    proposal_id=42,
    kind="test_kind",
    agent_id=7,
    ecosystem_id=1,
    intended_config=None,
):
    p = MagicMock()
    p.id = proposal_id
    p.kind = kind
    p.state = state
    p.agent_id = agent_id
    p.ecosystem_id = ecosystem_id
    p.intended_config = intended_config or {}
    p.intended_binding = {}
    p.state_transitions = []
    return p


# ---------------------------------------------------------------------------
# _parse_callback (pure helper, no IO)
# ---------------------------------------------------------------------------


class TestParseCallback:
    def test_full_url_with_query(self):
        result = IntegrationSelfServer._parse_callback(
            "https://laborforge.io/api/integration-oauth/manual-callback"
            "?code=abc&state=xyz"
        )
        assert result == {"code": "abc", "state": "xyz"}

    def test_query_string_only(self):
        result = IntegrationSelfServer._parse_callback(
            "code=abc&state=xyz&guild_id=12345"
        )
        assert result == {"code": "abc", "state": "xyz", "guild_id": "12345"}

    def test_url_without_query_returns_empty(self):
        result = IntegrationSelfServer._parse_callback(
            "https://laborforge.io/api/integration-oauth/manual-callback"
        )
        assert result == {}

    def test_discord_bot_callback_shape(self):
        """Discord bot install returns guild_id + permissions, no code."""
        result = IntegrationSelfServer._parse_callback(
            "https://laborforge.io/redirect?guild_id=G1&permissions=8&state=s"
        )
        assert result["guild_id"] == "G1"
        assert result["permissions"] == "8"
        assert result["state"] == "s"
        assert "code" not in result


# ---------------------------------------------------------------------------
# initiate_oauth — validation
# ---------------------------------------------------------------------------


class TestInitiateOAuthValidation:
    @pytest.mark.asyncio
    async def test_rejects_missing_context(self):
        server = IntegrationSelfServer()
        result = await server._initiate_oauth(proposal_id=1)
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_proposal_id(self):
        server = IntegrationSelfServer()
        result = await server._initiate_oauth(
            proposal_id=None, agent_id=7, ecosystem_id=1
        )
        assert result["status"] == "error"
        assert "proposal_id" in result["error"]

    @pytest.mark.asyncio
    async def test_unknown_proposal_returns_not_found(self):
        server = IntegrationSelfServer()
        db = _MockDb(proposal=None)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._initiate_oauth(
                proposal_id=999, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "proposal_not_found"

    @pytest.mark.asyncio
    async def test_wrong_state_rejected(self):
        proposal = _make_proposal(state="proposed")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._initiate_oauth(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "wrong_state"

    @pytest.mark.asyncio
    async def test_proposal_without_oauth_provider_name_rejected(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[],
            oauth_config_key=None,
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(kind="test_kind", intended_config={})
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._initiate_oauth(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "no_oauth_config"

    @pytest.mark.asyncio
    async def test_unknown_provider_in_INTEGRATION_OAUTH_CONFIGS(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[],
            oauth_config_key=None,
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={"provider_name": "not_in_registry"},
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._initiate_oauth(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )
        assert result["error_code"] == "unknown_oauth_provider"


# ---------------------------------------------------------------------------
# initiate_oauth — happy path
# ---------------------------------------------------------------------------


class TestInitiateOAuthHappyPath:
    @pytest.mark.asyncio
    async def test_discord_bot_initiate_returns_url_and_advances_state(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ],
            oauth_config_key=None,
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={"provider_name": "discord_bot"},
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        # Mock the IntegrationOAuthService so we don't try a real
        # cache write / scope policy.
        fake_service = MagicMock()
        fake_service.get_authorization_url = AsyncMock(
            return_value=(
                "https://discord.com/api/oauth2/authorize?client_id=X&"
                "scope=bot+applications.commands&permissions=3072&state=s",
                "s",
            )
        )
        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch(
            "modules.services.integration_oauth_service.IntegrationOAuthService",
            return_value=fake_service,
        ):
            result = await server._initiate_oauth(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["status"] == "success"
        assert "discord.com/api/oauth2/authorize" in result["authorize_url"]
        assert result["provider_name"] == "discord_bot"
        assert result["state"] == "oauth_url_emitted"
        # Proposal row updated.
        assert proposal.state == "oauth_url_emitted"
        # Flow context recorded for complete_oauth to validate against.
        flow = proposal.intended_config["_oauth_flow"]
        assert flow["provider_name"] == "discord_bot"
        assert flow["state"] == "s"

    @pytest.mark.asyncio
    async def test_linear_initiate_returns_url(self, monkeypatch):
        """Standard OAuth provider — the same code path emits a URL
        from a different config."""
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="access_token", kind_value="oauth_token"),
            ],
            oauth_config_key=None,
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={"provider_name": "linear"},
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        fake_service = MagicMock()
        fake_service.get_authorization_url = AsyncMock(
            return_value=(
                "https://linear.app/oauth/authorize?client_id=X&"
                "scope=read+write&state=s2",
                "s2",
            )
        )
        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch(
            "modules.services.integration_oauth_service.IntegrationOAuthService",
            return_value=fake_service,
        ):
            result = await server._initiate_oauth(
                proposal_id=42, agent_id=7, ecosystem_id=1
            )

        assert result["status"] == "success"
        assert "linear.app" in result["authorize_url"]
        assert proposal.state == "oauth_url_emitted"


# ---------------------------------------------------------------------------
# complete_oauth — validation
# ---------------------------------------------------------------------------


class TestCompleteOAuthValidation:
    @pytest.mark.asyncio
    async def test_rejects_missing_context(self):
        server = IntegrationSelfServer()
        result = await server._complete_oauth(
            proposal_id=1, callback_url="https://x/?code=c"
        )
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_callback_url(self):
        server = IntegrationSelfServer()
        result = await server._complete_oauth(
            proposal_id=1,
            callback_url="",
            agent_id=7,
            ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "callback_url" in result["error"]

    @pytest.mark.asyncio
    async def test_wrong_state_rejected(self):
        proposal = _make_proposal(state="awaiting_creds")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/?code=c",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "wrong_state"

    @pytest.mark.asyncio
    async def test_flow_state_lost_rejected(self):
        """Proposal is in oauth_url_emitted but intended_config has
        no _oauth_flow — earlier write must have been corrupted."""
        proposal = _make_proposal(
            state="oauth_url_emitted", intended_config={}
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/?code=c",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "flow_state_lost"

    @pytest.mark.asyncio
    async def test_state_mismatch_rejected(self):
        proposal = _make_proposal(
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "linear",
                    "redirect_uri": "https://x/cb",
                    "state": "expected_state",
                }
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/?code=c&state=different_state",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "state_mismatch"


# ---------------------------------------------------------------------------
# complete_oauth — Discord (no code exchange)
# ---------------------------------------------------------------------------


class TestCompleteOAuthDiscord:
    @pytest.mark.asyncio
    async def test_missing_guild_id_rejected(self, monkeypatch):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "discord_bot",
                    "redirect_uri": "https://x/cb",
                    "state": "s",
                },
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/cb?state=s",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "missing_guild_id"

    @pytest.mark.asyncio
    async def test_happy_path_records_guild_id_and_advances(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        # bot_token is already stored separately via PR #8.
        proposal = _make_proposal(
            kind="test_kind",
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "discord_bot",
                    "redirect_uri": "https://x/cb",
                    "state": "s",
                },
                "_stored_slots": ["bot_token"],
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url=(
                    "https://x/cb?guild_id=12345&permissions=3072&state=s"
                ),
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["status"] == "success"
        assert result["state"] == "credentials_stored"
        # guild_id persisted for PR #10's bind_self_to_channel.
        assert proposal.intended_config["guild_id"] == "12345"
        assert proposal.intended_config["permissions"] == "3072"
        # No code exchange happened.


# ---------------------------------------------------------------------------
# complete_oauth — Standard OAuth (code exchange)
# ---------------------------------------------------------------------------


class TestCompleteOAuthStandard:
    @pytest.mark.asyncio
    async def test_missing_code_rejected(self, monkeypatch):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="access_token", kind_value="oauth_token"),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "linear",
                    "redirect_uri": "https://x/cb",
                    "state": "s",
                }
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/cb?state=s",  # no code
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "missing_code"

    @pytest.mark.asyncio
    async def test_happy_path_exchanges_code_and_advances(self, monkeypatch):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="access_token", kind_value="oauth_token"),
                _make_shape(
                    slot="refresh_token",
                    kind_value="oauth_refresh_token",
                    required=False,
                ),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "linear",
                    "redirect_uri": "https://x/cb",
                    "state": "s",
                }
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        fake_service = MagicMock()
        fake_service.exchange_code = AsyncMock(
            return_value={"access_token": "AT", "refresh_token": "RT"}
        )
        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch(
            "modules.services.integration_oauth_service.IntegrationOAuthService",
            return_value=fake_service,
        ):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/cb?code=abc&state=s",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["state"] == "credentials_stored"
        # Both OAuth slots are marked stored, since exchange_code
        # wrote both via the underlying UnifiedCredentialService.
        assert set(result["stored_slots"]) == {
            "access_token",
            "refresh_token",
        }
        fake_service.exchange_code.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_code_exchange_failure_surfaces_error_code(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="access_token", kind_value="oauth_token"),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            state="oauth_url_emitted",
            intended_config={
                "_oauth_flow": {
                    "provider_name": "linear",
                    "redirect_uri": "https://x/cb",
                    "state": "s",
                }
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        fake_service = MagicMock()
        fake_service.exchange_code = AsyncMock(
            side_effect=RuntimeError("linear oauth endpoint down")
        )
        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch(
            "modules.services.integration_oauth_service.IntegrationOAuthService",
            return_value=fake_service,
        ):
            result = await server._complete_oauth(
                proposal_id=42,
                callback_url="https://x/cb?code=abc&state=s",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "code_exchange_failed"


# ---------------------------------------------------------------------------
# Discord OAuth config registered
# ---------------------------------------------------------------------------


def test_discord_bot_in_INTEGRATION_OAUTH_CONFIGS():
    """The ``discord_bot`` config must be discoverable so
    ``initiate_oauth`` against a Discord install actually finds it."""
    from modules.services.integration_oauth_service import (
        INTEGRATION_OAUTH_CONFIGS,
    )

    assert "discord_bot" in INTEGRATION_OAUTH_CONFIGS
    cfg = INTEGRATION_OAUTH_CONFIGS["discord_bot"]
    assert cfg.provider_type == "communication"
    assert "bot" in cfg.default_scopes
    assert "applications.commands" in cfg.default_scopes
    # Discord bot install doesn't need refresh.
    assert cfg.supports_refresh is False
