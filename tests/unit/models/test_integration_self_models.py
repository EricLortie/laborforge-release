"""Unit tests for the ``PendingIntegrationInvite`` + ``IntegrationProposal``
ORM models (PR #4 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

These tests pin the *shape* of both models — column names, types,
indexes, FKs, helper methods. They do NOT exercise the DB; the Alembic
migration is authored as a follow-up from a non-worktree checkout per
the ``feedback_alembic_in_worktrees.md`` memory rule. Once the
migration lands, end-to-end DB tests follow in PR #5+.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import Index

from modules.models import (
    IntegrationProposal,
    PendingIntegrationInvite,
)


# ---------------------------------------------------------------------------
# PendingIntegrationInvite
# ---------------------------------------------------------------------------


class TestPendingIntegrationInviteShape:
    def test_tablename(self):
        assert (
            PendingIntegrationInvite.__tablename__
            == "pending_integration_invites"
        )

    def test_required_columns_present(self):
        cols = {c.name for c in PendingIntegrationInvite.__table__.columns}
        expected = {
            "id",
            "registration_token_hash",
            "kind",
            "ecosystem_id",
            "target_agent_id",
            "issued_by_user_id",
            "issued_by_agent_id",
            "payload",
            "status",
            "created_at",
            "expires_at",
            "accepted_at",
            "accepted_proposal_id",
        }
        missing = expected - cols
        assert not missing, (
            f"PendingIntegrationInvite missing columns: {missing}"
        )

    def test_token_hash_is_unique(self):
        col = PendingIntegrationInvite.__table__.columns[
            "registration_token_hash"
        ]
        assert col.unique is True
        assert col.nullable is False

    def test_status_defaults_to_pending(self):
        col = PendingIntegrationInvite.__table__.columns["status"]
        assert col.default.arg == "pending"
        assert col.nullable is False

    def test_kind_is_required_non_empty_string(self):
        col = PendingIntegrationInvite.__table__.columns["kind"]
        assert col.nullable is False

    def test_indexes_declared(self):
        names = {
            ix.name
            for ix in PendingIntegrationInvite.__table__.indexes
        }
        expected = {
            "idx_pending_integration_invite_token",
            "idx_pending_integration_invite_ecosystem",
            "idx_pending_integration_invite_status",
            "idx_pending_integration_invite_target_agent",
        }
        missing = expected - names
        assert not missing, (
            f"PendingIntegrationInvite missing indexes: {missing}"
        )

    def test_target_agent_id_on_delete_set_null(self):
        """target_agent_id uses SET NULL on agent delete so a revoked
        agent doesn't drop the audit-trail invite row."""
        fk = PendingIntegrationInvite.__table__.columns[
            "target_agent_id"
        ].foreign_keys
        assert fk
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "SET NULL"

    def test_ecosystem_id_on_delete_cascade(self):
        """Tenant deletion cascades — no orphan invites."""
        fk = PendingIntegrationInvite.__table__.columns[
            "ecosystem_id"
        ].foreign_keys
        assert fk
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "CASCADE"


class TestPendingIntegrationInviteHelpers:
    def _make_invite(self, *, expires_in_hours: float, status: str = "pending"):
        invite = PendingIntegrationInvite()
        invite.registration_token_hash = "h" * 64
        invite.kind = "discord_bot"
        invite.ecosystem_id = 1
        invite.payload = {"guild_id": "G"}
        invite.status = status
        invite.expires_at = datetime.now(timezone.utc) + timedelta(
            hours=expires_in_hours
        )
        return invite

    def test_is_expired_true_when_past_expires_at(self):
        invite = self._make_invite(expires_in_hours=-1)
        assert invite.is_expired() is True

    def test_is_expired_false_when_in_future(self):
        invite = self._make_invite(expires_in_hours=24)
        assert invite.is_expired() is False

    def test_is_valid_true_for_fresh_pending(self):
        invite = self._make_invite(expires_in_hours=24, status="pending")
        assert invite.is_valid() is True

    def test_is_valid_false_for_expired(self):
        invite = self._make_invite(expires_in_hours=-1, status="pending")
        assert invite.is_valid() is False

    def test_is_valid_false_for_accepted(self):
        invite = self._make_invite(expires_in_hours=24, status="accepted")
        assert invite.is_valid() is False

    def test_is_valid_false_for_revoked(self):
        invite = self._make_invite(expires_in_hours=24, status="revoked")
        assert invite.is_valid() is False


# ---------------------------------------------------------------------------
# IntegrationProposal
# ---------------------------------------------------------------------------


class TestIntegrationProposalShape:
    def test_tablename(self):
        assert (
            IntegrationProposal.__tablename__
            == "integration_proposals"
        )

    def test_required_columns_present(self):
        cols = {c.name for c in IntegrationProposal.__table__.columns}
        expected = {
            "id",
            "ecosystem_id",
            "agent_id",
            "kind",
            "state",
            "intended_config",
            "intended_binding",
            "justification",
            "pending_invite_id",
            "approver_user_id",
            "approval_notification_id",
            "state_transitions",
            "completed_at",
            "completed_provider_id",
            "created_at",
        }
        missing = expected - cols
        assert not missing, (
            f"IntegrationProposal missing columns: {missing}"
        )

    def test_state_defaults_to_proposed(self):
        col = IntegrationProposal.__table__.columns["state"]
        assert col.default.arg == "proposed"
        assert col.nullable is False

    def test_ecosystem_cascade(self):
        fk = IntegrationProposal.__table__.columns[
            "ecosystem_id"
        ].foreign_keys
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "CASCADE"

    def test_agent_cascade(self):
        """Deleting the proposing agent drops its in-flight proposals
        — they're meaningful only with that agent's identity."""
        fk = IntegrationProposal.__table__.columns[
            "agent_id"
        ].foreign_keys
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "CASCADE"

    def test_pending_invite_set_null_on_delete(self):
        """A purged invite shouldn't drop the proposal that consumed
        it — the audit trail stays."""
        fk = IntegrationProposal.__table__.columns[
            "pending_invite_id"
        ].foreign_keys
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "SET NULL"

    def test_indexes_declared(self):
        names = {
            ix.name for ix in IntegrationProposal.__table__.indexes
        }
        expected = {
            "idx_integration_proposal_ecosystem",
            "idx_integration_proposal_agent",
            "idx_integration_proposal_state",
            "idx_integration_proposal_kind",
        }
        missing = expected - names
        assert not missing, (
            f"IntegrationProposal missing indexes: {missing}"
        )


class TestIntegrationProposalHelpers:
    def test_is_open_for_in_flight_states(self):
        for state in (
            "proposed",
            "awaiting_creds",
            "oauth_url_emitted",
            "credentials_stored",
            "provider_created",
            "binding_created",
            "inbound_routing_configured",
            "verified",
        ):
            p = IntegrationProposal(state=state)
            assert p.is_open() is True, (
                f"is_open() should be True for state {state!r}"
            )

    def test_is_open_false_for_terminal_states(self):
        for state in ("active", "paused", "degraded"):
            p = IntegrationProposal(state=state)
            assert p.is_open() is False, (
                f"is_open() should be False for state {state!r}"
            )


# ---------------------------------------------------------------------------
# Bidirectional FK
# ---------------------------------------------------------------------------


class TestCrossReference:
    """``PendingIntegrationInvite.accepted_proposal_id`` ↔
    ``IntegrationProposal.pending_invite_id`` form the bidirectional
    link between an invite and the proposal it spawned. Both FKs use
    SET NULL on delete so neither side cascades through the other —
    the audit trail survives either deletion."""

    def test_invite_accepted_proposal_id_set_null(self):
        fk = PendingIntegrationInvite.__table__.columns[
            "accepted_proposal_id"
        ].foreign_keys
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "SET NULL"

    def test_proposal_pending_invite_id_set_null(self):
        fk = IntegrationProposal.__table__.columns[
            "pending_invite_id"
        ].foreign_keys
        only_fk = next(iter(fk))
        assert only_fk.ondelete == "SET NULL"
