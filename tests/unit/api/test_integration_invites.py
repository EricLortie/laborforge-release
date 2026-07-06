"""Unit tests for the integration-invites admin API (PR #7 of the
Phase 1 sequence in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

These tests exercise the route logic via FastAPI's TestClient against
the actual ``modules/api/integration_invites.py`` router but mock the
DB session + auth so the suite stays at the unit-test tier.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api.integration_invites import router as invites_router
from modules.security.token_security import (
    PREFIX_INTEGRATION,
    generate_integration_invite_token,
    hash_token,
)


# ---------------------------------------------------------------------------
# Token shape (deterministic without a DB)
# ---------------------------------------------------------------------------


class TestIntegrationInviteToken:
    def test_token_starts_with_int_prefix(self):
        raw, stored = generate_integration_invite_token()
        assert raw.startswith("int_")
        assert stored.startswith("int_$")

    def test_token_is_hashed_consistently(self):
        raw, stored = generate_integration_invite_token()
        assert hash_token(raw) == stored

    def test_two_tokens_are_unique(self):
        raw_a, _ = generate_integration_invite_token()
        raw_b, _ = generate_integration_invite_token()
        assert raw_a != raw_b

    def test_prefix_constant_value(self):
        assert PREFIX_INTEGRATION == "int_"


# ---------------------------------------------------------------------------
# /api/integration-invites/issue (POST)
# ---------------------------------------------------------------------------


def _build_app_with_dependencies(
    *,
    db_query_chain,
    user_id: int = 7,
    ecosystem_id: int = 1,
):
    """Mount the router with stubbed auth + DB dependencies."""
    from modules.api import integration_invites as iv
    from modules.api.auth import current_active_user
    from modules.api.dependencies import get_current_ecosystem_id
    from modules.database import get_db

    app = FastAPI()
    app.include_router(invites_router, prefix="/api")

    fake_user = MagicMock(id=user_id, is_superuser=True)

    def _fake_get_db():
        yield db_query_chain

    app.dependency_overrides[current_active_user] = lambda: fake_user
    app.dependency_overrides[get_current_ecosystem_id] = (
        lambda: ecosystem_id
    )
    app.dependency_overrides[get_db] = _fake_get_db

    # Bypass ecosystem-membership check so the test doesn't have to
    # construct a full UserEcosystemMembership graph.
    patcher = patch.object(
        iv, "check_ecosystem_access", lambda *args, **kwargs: None
    )
    patcher.start()

    # Also stub the kind validation so tests stay independent of the
    # YAML loader's behavior.
    kind_patcher = patch.object(
        iv, "_check_kind_registered", lambda kind: None
    )
    kind_patcher.start()

    return app, patcher, kind_patcher


class TestIssueIntegrationInvite:
    def test_happy_path_returns_token_once(self):
        captured_rows = []

        db = MagicMock()
        # Issue endpoint queries Agent (if target_agent set) + Ecosystem.
        # When target_agent_id is None it only queries Ecosystem.
        eco = MagicMock(id=1, is_active=True)

        def _query(model):
            chain = MagicMock()
            chain.filter.return_value = chain
            chain.first.return_value = eco
            return chain

        db.query.side_effect = _query

        def _add(row):
            captured_rows.append(row)
            row.id = 99  # simulate FK assignment

        db.add.side_effect = _add

        app, p1, p2 = _build_app_with_dependencies(db_query_chain=db)
        try:
            client = TestClient(app)
            response = client.post(
                "/api/integration-invites/issue",
                json={
                    "kind": "communication",
                    "expires_in_days": 14,
                    "payload": {"guild_id": "G12345"},
                },
            )
        finally:
            p1.stop()
            p2.stop()

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["kind"] == "communication"
        assert body["ecosystem_id"] == 1
        assert body["status"] == "pending"
        # The raw token is returned exactly once.
        assert body["token"].startswith("int_")
        assert len(captured_rows) == 1
        invite = captured_rows[0]
        # Stored hash matches the returned raw token.
        assert hash_token(body["token"]) == invite.registration_token_hash
        # Payload was persisted.
        assert invite.payload == {"guild_id": "G12345"}

    def test_rejects_unknown_kind(self):
        """Override the kind-validation patch with a real one that
        raises so the unknown-kind path is exercised."""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        from fastapi import HTTPException, status as fast_status
        from modules.api import integration_invites as iv

        def _strict_check(kind):
            raise HTTPException(
                status_code=fast_status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown provider kind: {kind!r}",
            )

        app, p1, p2 = _build_app_with_dependencies(db_query_chain=db)
        p2.stop()  # disable the lenient kind check
        strict = patch.object(iv, "_check_kind_registered", _strict_check)
        strict.start()
        try:
            client = TestClient(app)
            response = client.post(
                "/api/integration-invites/issue",
                json={"kind": "not_a_kind"},
            )
        finally:
            strict.stop()
            p1.stop()

        assert response.status_code == 400
        assert "Unknown provider kind" in response.json()["detail"]


# ---------------------------------------------------------------------------
# accept_invite MCP tool
# ---------------------------------------------------------------------------


class TestAcceptInviteTool:
    """Direct unit tests for the ``_accept_invite`` method on
    ``IntegrationSelfServer``. Uses a class-attribute mock DB."""

    def _make_server(self, *, invite_returns):
        from modules.mcp_servers.integration_self.server import (
            IntegrationSelfServer,
        )

        server = IntegrationSelfServer()
        db = MagicMock()
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.first.return_value = invite_returns
        db.query.return_value = chain
        # No-op commit/rollback/close.
        db.commit.return_value = None
        db.rollback.return_value = None
        db.close.return_value = None
        # Make flush populate proposal.id.
        db.flush.return_value = None
        return server, db

    @pytest.mark.asyncio
    async def test_rejects_missing_agent_context(self):
        from modules.mcp_servers.integration_self.server import (
            IntegrationSelfServer,
        )

        server = IntegrationSelfServer()
        result = await server._accept_invite(invite_token="int_abc")
        assert result["status"] == "error"
        assert "agent_id" in result["error"]

    @pytest.mark.asyncio
    async def test_rejects_missing_token(self):
        from modules.mcp_servers.integration_self.server import (
            IntegrationSelfServer,
        )

        server = IntegrationSelfServer()
        result = await server._accept_invite(
            invite_token="", agent_id=42, ecosystem_id=1
        )
        assert result["status"] == "error"
        assert "invite_token" in result["error"]

    @pytest.mark.asyncio
    async def test_invalid_token_returns_invalid_token(self):
        server, db = self._make_server(invite_returns=None)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._accept_invite(
                invite_token="int_does_not_exist",
                agent_id=42,
                ecosystem_id=1,
            )
        assert result["status"] == "error"
        assert result["error_code"] == "invalid_token"

    @pytest.mark.asyncio
    async def test_wrong_ecosystem_rejected(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=99,
            status="pending",
            target_agent_id=None,
        )
        server, db = self._make_server(invite_returns=invite)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._accept_invite(
                invite_token="int_x",
                agent_id=42,
                ecosystem_id=1,  # different ecosystem
            )
        assert result["error_code"] == "wrong_ecosystem"

    @pytest.mark.asyncio
    async def test_already_accepted_rejected(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=1,
            status="accepted",
            target_agent_id=None,
        )
        invite.is_expired = MagicMock(return_value=False)
        server, db = self._make_server(invite_returns=invite)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._accept_invite(
                invite_token="int_x", agent_id=42, ecosystem_id=1
            )
        assert result["error_code"] == "invite_not_pending"

    @pytest.mark.asyncio
    async def test_expired_rejected_and_status_flipped(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=1,
            status="pending",
            target_agent_id=None,
        )
        invite.is_expired = MagicMock(return_value=True)
        server, db = self._make_server(invite_returns=invite)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._accept_invite(
                invite_token="int_x", agent_id=42, ecosystem_id=1
            )
        assert result["error_code"] == "invite_expired"
        # Row's status was updated to "expired" + committed.
        assert invite.status == "expired"

    @pytest.mark.asyncio
    async def test_wrong_target_agent_rejected(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=1,
            status="pending",
            target_agent_id=999,  # not the caller
        )
        invite.is_expired = MagicMock(return_value=False)
        server, db = self._make_server(invite_returns=invite)
        with patch.object(server, "_get_db_session", return_value=db):
            result = await server._accept_invite(
                invite_token="int_x", agent_id=42, ecosystem_id=1
            )
        assert result["error_code"] == "not_target_agent"

    @pytest.mark.asyncio
    async def test_happy_path_opens_proposal_and_marks_accepted(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=1,
            status="pending",
            target_agent_id=None,
            kind="communication",
            payload={"guild_id": "G123"},
        )
        invite.is_expired = MagicMock(return_value=False)
        server, db = self._make_server(invite_returns=invite)

        # Capture rows added to the session.
        added = []

        def _add(row):
            added.append(row)
            if hasattr(row, "id") and row.id is None:
                row.id = 500

        db.add.side_effect = _add

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch.object(
            server,
            "_resolve_trust_posture",
            return_value="proposal_only",
        ):
            result = await server._accept_invite(
                invite_token="int_x",
                agent_id=42,
                ecosystem_id=1,
                justification="testing",
            )

        assert result["status"] == "success"
        assert result["state"] == "proposed"
        assert result["auto_applied"] is False
        # Invite is marked accepted and linked to the proposal.
        assert invite.status == "accepted"
        assert invite.accepted_at is not None
        # A proposal was opened with the right kind + payload mirrored
        # into intended_config.
        from modules.models import IntegrationProposal

        proposals = [r for r in added if isinstance(r, IntegrationProposal)]
        assert len(proposals) == 1
        prop = proposals[0]
        assert prop.kind == "communication"
        assert prop.intended_config == {"guild_id": "G123"}
        assert prop.pending_invite_id == 10
        assert prop.justification == "testing"

    @pytest.mark.asyncio
    async def test_auto_apply_transitions_to_awaiting_creds(self):
        invite = MagicMock(
            id=10,
            ecosystem_id=1,
            status="pending",
            target_agent_id=None,
            kind="communication",
            payload={},
        )
        invite.is_expired = MagicMock(return_value=False)
        server, db = self._make_server(invite_returns=invite)

        added = []

        def _add(row):
            added.append(row)
            if hasattr(row, "id") and row.id is None:
                row.id = 500

        db.add.side_effect = _add

        with patch.object(
            server, "_get_db_session", return_value=db
        ), patch.object(
            server,
            "_resolve_trust_posture",
            return_value="auto_apply",
        ):
            result = await server._accept_invite(
                invite_token="int_x",
                agent_id=42,
                ecosystem_id=1,
            )

        assert result["state"] == "awaiting_creds"
        assert result["auto_applied"] is True
        from modules.models import IntegrationProposal

        prop = [r for r in added if isinstance(r, IntegrationProposal)][0]
        assert prop.state == "awaiting_creds"
        # Two transitions: proposed → awaiting_creds.
        assert len(prop.state_transitions) == 2
