"""Unit tests for ``IntegrationSelfServer._bind_self_to_channel`` (PR
#10 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

PR #10 materialises the primary ``*Provider`` row, creates the
``Agent*Binding`` linking the calling agent to a channel, and
transitions the proposal to ``binding_created``. Co-writes declared
by the kind's descriptor (e.g. ConnectedAccount for Google/Microsoft
OAuth kinds) are flagged as ``pending_followup`` — full runner
implementation lands in a follow-up PR.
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


def _make_co_write(*, name, model_cls_path, dedup_by, link_field=None):
    from modules.api._provider_kinds.kind_config import CoWriteDescriptor

    return CoWriteDescriptor(
        name=name,
        model_cls_path=model_cls_path,
        dedup_by=tuple(dedup_by),
        link_field_on_primary=link_field,
    )


def _patch_kind(monkeypatch, kind_slug, descriptor, *, with_binding=True):
    """Patch ``load_all_kinds`` to return a single fake kind. Uses real
    Communication-shaped model classes so the dataclass introspection
    in the tool works."""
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
        binding_model_cls=(
            base.binding_model_cls if with_binding else None
        ),
        binding_provider_fk_attr=(
            base.binding_provider_fk_attr if with_binding else None
        ),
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
    def __init__(self, *, proposal):
        self._proposal = proposal
        self.added: list = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        # Simulate auto-PK assignment on flush.
        self._next_id = {"primary": 500, "binding": 600}

    def query(self, model):
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.first.return_value = self._proposal
        return chain

    def add(self, row):
        self.added.append(row)
        if hasattr(row, "id") and row.id is None:
            # Distinguish primary vs binding row by class name.
            cls_name = type(row).__name__
            bucket = "binding" if "Binding" in cls_name else "primary"
            row.id = self._next_id[bucket]
            self._next_id[bucket] += 1

    def flush(self):
        # Assign PKs on flush too.
        for row in self.added:
            if hasattr(row, "id") and row.id is None:
                cls_name = type(row).__name__
                bucket = "binding" if "Binding" in cls_name else "primary"
                row.id = self._next_id[bucket]
                self._next_id[bucket] += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _make_proposal(
    *,
    state="credentials_stored",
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
    p.completed_provider_id = None
    return p


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidation:
    @pytest.mark.asyncio
    async def test_rejects_missing_context(self):
        server = IntegrationSelfServer()
        result = await server._bind_self_to_channel(
            proposal_id=1, channel_id="ch-1"
        )
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_proposal_id(self):
        server = IntegrationSelfServer()
        result = await server._bind_self_to_channel(
            proposal_id=None,
            channel_id="ch-1",
            agent_id=7,
            ecosystem_id=1,
        )
        assert "proposal_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_channel_id(self):
        server = IntegrationSelfServer()
        result = await server._bind_self_to_channel(
            proposal_id=1,
            channel_id="",
            agent_id=7,
            ecosystem_id=1,
        )
        assert "channel_id" in result["error"]

    @pytest.mark.asyncio
    async def test_unknown_proposal_returns_not_found(self):
        server = IntegrationSelfServer()
        db = _MockDb(proposal=None)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._bind_self_to_channel(
                proposal_id=999,
                channel_id="ch-1",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "proposal_not_found"

    @pytest.mark.asyncio
    async def test_wrong_state_rejected(self):
        proposal = _make_proposal(state="awaiting_creds")
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._bind_self_to_channel(
                proposal_id=42,
                channel_id="ch-1",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "wrong_state"

    @pytest.mark.asyncio
    async def test_missing_provider_name_rejected(self, monkeypatch):
        descriptor = _make_descriptor(credential_shapes=[])
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind", intended_config={}
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._bind_self_to_channel(
                proposal_id=42,
                channel_id="ch-1",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "provider_name_missing"


# ---------------------------------------------------------------------------
# Helper introspection
# ---------------------------------------------------------------------------


class TestBuildProviderConfig:
    def test_strips_internal_keys(self):
        server = IntegrationSelfServer()
        descriptor = _make_descriptor(credential_shapes=[])
        proposal = _make_proposal(
            intended_config={
                "provider_name": "discord",
                "_stored_slots": ["bot_token"],
                "_oauth_flow": {"foo": "bar"},
                "_secret_internal": "wat",
                "guild_id": "G1",
            }
        )
        result = server._build_provider_config(proposal, descriptor)
        assert "provider_name" in result
        assert "guild_id" in result
        assert "_stored_slots" not in result
        assert "_oauth_flow" not in result
        assert "_secret_internal" not in result

    def test_oauth_slots_not_duplicated_into_provider_config(self):
        """OAuth-shaped stored slots stay in the credential service —
        they're referenced via credential_key_prefix at runtime, not
        copied into provider_config."""
        server = IntegrationSelfServer()
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(
                    slot="access_token", kind_value="oauth_token"
                ),
            ]
        )
        proposal = _make_proposal(
            intended_config={
                "provider_name": "google_calendar",
                "_stored_slots": ["access_token"],
            }
        )
        with patch.object(
            IntegrationSelfServer,
            "_resolve_credential_value",
            return_value="should-not-appear",
        ):
            result = server._build_provider_config(proposal, descriptor)
        assert "access_token" not in result


class TestCoWriteStatus:
    def test_reports_pending_followup_for_each_co_write(self):
        server = IntegrationSelfServer()
        descriptor = _make_descriptor(
            credential_shapes=[],
            co_writes=[
                _make_co_write(
                    name="connected_account",
                    model_cls_path="modules.models.ConnectedAccount",
                    dedup_by=["provider_type", "external_account_id"],
                    link_field="connected_account_id",
                ),
            ],
        )
        status = server._co_write_status(descriptor)
        assert len(status) == 1
        entry = status[0]
        assert entry["name"] == "connected_account"
        assert entry["status"] == "pending_followup"

    def test_returns_empty_for_kinds_without_co_writes(self):
        server = IntegrationSelfServer()
        descriptor = _make_descriptor(
            credential_shapes=[], co_writes=[]
        )
        assert server._co_write_status(descriptor) == []


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


class TestHappyPath:
    @pytest.mark.asyncio
    async def test_discord_install_writes_provider_and_binding(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(
                    slot="bot_token", kind_value="bot_token"
                ),
                _make_shape(
                    slot="public_key", kind_value="public_key"
                ),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={
                "provider_name": "discord",
                "_stored_slots": ["bot_token", "public_key"],
                "guild_id": "G12345",
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        # Stub credential lookup to return canned values.
        def _fake_cred_lookup(eco, prop_id, slot):
            return {
                "bot_token": "fake-bot-token",
                "public_key": "deadbeef" * 8,
            }.get(slot)

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch.object(
            IntegrationSelfServer,
            "_resolve_credential_value",
            side_effect=_fake_cred_lookup,
        ):
            result = await server._bind_self_to_channel(
                proposal_id=42,
                channel_id="welcome-channel",
                channel_type="channel",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["state"] == "binding_created"
        assert result["provider_id"] >= 500
        assert result["binding_id"] >= 600
        assert proposal.state == "binding_created"
        assert proposal.completed_provider_id == result["provider_id"]

        # Examine the written rows.
        from modules.models import (
            CommunicationProvider,
            AgentCommunicationBinding,
        )

        providers = [
            r for r in db.added
            if isinstance(r, CommunicationProvider)
        ]
        bindings = [
            r for r in db.added
            if isinstance(r, AgentCommunicationBinding)
        ]
        assert len(providers) == 1
        assert len(bindings) == 1

        # Provider config carries credentials + guild_id, NOT
        # internal underscore fields.
        cfg = providers[0].provider_config
        assert cfg["bot_token"] == "fake-bot-token"
        assert cfg["public_key"] == "deadbeef" * 8
        assert cfg["guild_id"] == "G12345"
        assert "_stored_slots" not in cfg

        # Binding links the agent to the channel + provider.
        binding = bindings[0]
        assert binding.agent_id == 7
        assert binding.channel_id == "welcome-channel"
        assert getattr(binding, "communication_provider_id") == (
            providers[0].id
        )

    @pytest.mark.asyncio
    async def test_co_writes_reported_as_pending_followup(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(
                    slot="access_token", kind_value="oauth_token"
                ),
            ],
            co_writes=[
                _make_co_write(
                    name="connected_account",
                    model_cls_path="modules.models.ConnectedAccount",
                    dedup_by=["provider_type", "external_account_id"],
                    link_field="connected_account_id",
                ),
            ],
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={
                "provider_name": "google_calendar",
                "_stored_slots": ["access_token"],
                "_oauth_flow": {"provider_name": "google_calendar"},
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._bind_self_to_channel(
                proposal_id=42,
                channel_id="primary",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        # Co-writes surface in the response for downstream visibility.
        assert len(result["co_writes_pending"]) == 1
        assert (
            result["co_writes_pending"][0]["name"] == "connected_account"
        )
        assert (
            result["co_writes_pending"][0]["status"] == "pending_followup"
        )


# ---------------------------------------------------------------------------
# Failure rollback
# ---------------------------------------------------------------------------


class TestRowWriteFailureRollback:
    @pytest.mark.asyncio
    async def test_failed_binding_write_rolls_back_provider(
        self, monkeypatch
    ):
        """If the binding write raises, the whole transaction rolls
        back (commit is never called)."""
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind(monkeypatch, "test_kind", descriptor)
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={
                "provider_name": "discord",
                "_stored_slots": ["bot_token"],
            },
        )
        server = IntegrationSelfServer()
        db = _MockDb(proposal=proposal)

        # Inject failure on the binding-row add. We do this by raising
        # the second time ``flush`` is invoked (first flush populates
        # the provider id, second would populate the binding id).
        flush_calls = [0]

        original_flush = db.flush

        def _flush_with_failure():
            flush_calls[0] += 1
            if flush_calls[0] == 2:
                raise RuntimeError(
                    "constraint violation on binding row"
                )
            original_flush()

        db.flush = _flush_with_failure  # type: ignore[assignment]

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._bind_self_to_channel(
                proposal_id=42,
                channel_id="ch-1",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["error_code"] == "row_write_failed"
        assert db.rollbacks >= 1
        # Proposal should NOT have advanced.
        assert proposal.state == "credentials_stored"
