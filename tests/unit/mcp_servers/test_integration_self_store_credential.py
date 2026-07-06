"""Unit tests for ``IntegrationSelfServer._store_integration_credential``
(PR #8 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

The tool persists ONE credential value into a slot declared on the
kind's manifest, tracks filled slots on ``intended_config._stored_slots``,
and transitions the proposal to ``credentials_stored`` once every
``required: true`` slot has been filled. These tests cover every
validation branch and the slot-tracking / state-advance logic.
"""

from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.integration_self.server import (
    IntegrationSelfServer,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_descriptor(*, credential_shapes):
    """Build a fake ``IntegrationSelfDescriptor`` with the supplied
    credential shapes. Uses the real dataclass types so the test
    exercises the real shape-introspection codepaths."""
    from modules.api._provider_kinds.kind_config import (
        IntegrationSelfDescriptor,
    )

    return IntegrationSelfDescriptor(
        agent_install_safe=True,
        credential_shapes=tuple(credential_shapes),
    )


def _make_shape(*, slot: str, kind_value: str, required: bool = True):
    from modules.api._provider_kinds.kind_config import (
        CredentialShape,
        CredentialShapeKind,
    )

    return CredentialShape(
        kind=CredentialShapeKind(kind_value),
        slot=slot,
        required=required,
    )


def _patch_kind_with_descriptor(
    monkeypatch, *, kind_slug: str, descriptor
):
    """Patch ``load_all_kinds`` to return a single fake kind whose
    integration_self descriptor is the supplied one."""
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


class _MockDbSession:
    def __init__(self, *, proposal=None):
        self._proposal = proposal
        self.commits = 0
        self.rollbacks = 0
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
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True

    def flush(self):
        pass


def _make_proposal(
    *,
    state: str = "awaiting_creds",
    kind: str = "test_kind",
    proposal_id: int = 42,
    agent_id: int = 7,
    ecosystem_id: int = 1,
    intended_config: Dict[str, Any] = None,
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
# Validation branches
# ---------------------------------------------------------------------------


class TestValidationBranches:
    @pytest.mark.asyncio
    async def test_rejects_missing_agent_context(self):
        server = IntegrationSelfServer()
        result = await server._store_integration_credential(
            proposal_id=1, slot="bot_token", value="x"
        )
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_proposal_id(self):
        server = IntegrationSelfServer()
        result = await server._store_integration_credential(
            proposal_id=None,
            slot="bot_token",
            value="x",
            agent_id=7,
            ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "proposal_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_slot(self):
        server = IntegrationSelfServer()
        result = await server._store_integration_credential(
            proposal_id=1, slot="", value="x", agent_id=7, ecosystem_id=1
        )
        assert result["status"] == "error"
        assert "slot" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_value(self):
        server = IntegrationSelfServer()
        result = await server._store_integration_credential(
            proposal_id=1,
            slot="bot_token",
            value="",
            agent_id=7,
            ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "value" in result["error"]


class TestProposalOwnership:
    @pytest.mark.asyncio
    async def test_unknown_proposal_id_returns_not_found(self):
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=None)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=999,
                slot="bot_token",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "proposal_not_found"

    @pytest.mark.asyncio
    async def test_cross_tenant_proposal_returns_not_found(self):
        proposal = _make_proposal(ecosystem_id=999)
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "proposal_not_found"

    @pytest.mark.asyncio
    async def test_cross_agent_proposal_returns_not_found(self):
        proposal = _make_proposal(agent_id=999)
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "proposal_not_found"


class TestStateGate:
    @pytest.mark.asyncio
    async def test_rejects_proposal_not_awaiting_creds(self):
        proposal = _make_proposal(state="proposed")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "wrong_state"
        assert result["state"] == "proposed"


class TestSlotValidation:
    @pytest.mark.asyncio
    async def test_undeclared_slot_returns_slot_not_declared(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(kind="test_kind")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="not_a_slot",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "slot_not_declared"
        assert "bot_token" in result["declared_slots"]

    @pytest.mark.asyncio
    async def test_multi_field_shape_routes_caller_elsewhere(
        self, monkeypatch
    ):
        """``oauth_token`` slots return ``wrong_tool_for_shape`` with a
        hint pointing at the OAuth-flow tools."""
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(
                    slot="access_token", kind_value="oauth_token"
                ),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(kind="test_kind")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="access_token",
                value="opaquetoken",
                agent_id=7,
                ecosystem_id=1,
            )
        assert result["error_code"] == "wrong_tool_for_shape"
        assert result["shape_kind"] == "oauth_token"
        assert "initiate_oauth" in result["error"]


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


class TestHappyPaths:
    def _patch_cred_service(self, monkeypatch):
        """Patch ``UnifiedCredentialService`` so tests don't write
        real credentials."""
        fake_service_cls = MagicMock()
        fake_service_instance = MagicMock()
        fake_service_cls.return_value = fake_service_instance
        monkeypatch.setattr(
            "modules.services.credential_service.UnifiedCredentialService",
            fake_service_cls,
        )
        return fake_service_cls, fake_service_instance

    @pytest.mark.asyncio
    async def test_first_required_slot_stores_but_does_not_advance(
        self, monkeypatch
    ):
        """Two required slots; filling one keeps state at
        ``awaiting_creds`` and reports the still-missing slot."""
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
                _make_shape(
                    slot="public_key",
                    kind_value="public_key",
                    required=True,
                ),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(kind="test_kind")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        cred_cls, cred_instance = self._patch_cred_service(monkeypatch)

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="my-secret-bot-token",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["state"] == "awaiting_creds"
        assert result["advanced_to_credentials_stored"] is False
        assert result["stored_slots"] == ["bot_token"]
        assert "public_key" in result["missing_required_slots"]
        # Credential service was called with the right shape.
        cred_instance.store_credential.assert_called_once()
        call = cred_instance.store_credential.call_args
        assert call.kwargs["namespace"] == "integration_self"
        assert call.kwargs["identifier"].endswith("__slot_bot_token")
        assert call.kwargs["shape_type"] == "api_key"
        # Proposal row was dirty-flagged via re-assignment, not in-place.
        assert proposal.intended_config["_stored_slots"] == ["bot_token"]

    @pytest.mark.asyncio
    async def test_last_required_slot_advances_to_credentials_stored(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
                _make_shape(
                    slot="public_key", kind_value="public_key"
                ),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        # One slot already filled — this call fills the last required.
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={"_stored_slots": ["bot_token"]},
        )
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        self._patch_cred_service(monkeypatch)

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="public_key",
                value="aabbccddeeff" * 8,  # ~96 chars
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["state"] == "credentials_stored"
        assert result["advanced_to_credentials_stored"] is True
        assert set(result["stored_slots"]) == {"bot_token", "public_key"}
        assert result["missing_required_slots"] == []
        assert proposal.state == "credentials_stored"
        # state_transitions records BOTH the credential_stored event
        # AND the advance to credentials_stored.
        transitions = proposal.state_transitions
        assert len(transitions) >= 2
        last = transitions[-1]
        assert last["to_state"] == "credentials_stored"

    @pytest.mark.asyncio
    async def test_optional_slot_does_not_advance_when_required_missing(
        self, monkeypatch
    ):
        """Filling an optional slot when a required slot is still
        missing keeps the state at ``awaiting_creds``."""
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(
                    slot="bot_token",
                    kind_value="bot_token",
                    required=True,
                ),
                _make_shape(
                    slot="signing_secret",
                    kind_value="signing_secret",
                    required=False,
                ),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(kind="test_kind")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        self._patch_cred_service(monkeypatch)

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="signing_secret",
                value="optional-secret",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["state"] == "awaiting_creds"
        assert result["advanced_to_credentials_stored"] is False
        assert "bot_token" in result["missing_required_slots"]

    @pytest.mark.asyncio
    async def test_credential_service_failure_does_not_advance_state(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(kind="test_kind")
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        fake_cls, fake_instance = self._patch_cred_service(monkeypatch)
        fake_instance.store_credential.side_effect = RuntimeError(
            "encryption-at-rest backend down"
        )

        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="x",
                agent_id=7,
                ecosystem_id=1,
            )

        assert result["error_code"] == "credential_write_failed"
        # State must NOT have advanced past awaiting_creds.
        assert proposal.state == "awaiting_creds"
        # Stored slots tracking must NOT have recorded this slot.
        assert "_stored_slots" not in proposal.intended_config or (
            "bot_token"
            not in (proposal.intended_config.get("_stored_slots") or [])
        )


class TestIdempotentReStore:
    """Re-storing the same slot is allowed (rotate), but doesn't add
    duplicate entries to ``_stored_slots``."""

    @pytest.mark.asyncio
    async def test_re_store_same_slot_does_not_duplicate(
        self, monkeypatch
    ):
        descriptor = _make_descriptor(
            credential_shapes=[
                _make_shape(slot="bot_token", kind_value="bot_token"),
            ]
        )
        _patch_kind_with_descriptor(
            monkeypatch, kind_slug="test_kind", descriptor=descriptor
        )
        proposal = _make_proposal(
            kind="test_kind",
            intended_config={"_stored_slots": ["bot_token"]},
            state="awaiting_creds",
        )
        server = IntegrationSelfServer()
        db = _MockDbSession(proposal=proposal)
        fake_cls = MagicMock()
        fake_instance = MagicMock()
        fake_cls.return_value = fake_instance
        monkeypatch.setattr(
            "modules.services.credential_service.UnifiedCredentialService",
            fake_cls,
        )

        with patch.object(server, "_get_db_session", return_value=db):
            await server._store_integration_credential(
                proposal_id=42,
                slot="bot_token",
                value="rotated-secret",
                agent_id=7,
                ecosystem_id=1,
            )

        # Single entry, even after a re-store.
        assert proposal.intended_config["_stored_slots"] == ["bot_token"]
