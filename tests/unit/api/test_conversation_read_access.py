"""Unit tests for the canonical conversation read-access predicate.

``can_user_read_conversation`` is the single source of truth used by both the
authenticated REST resolver (_get_conversation_by_slug) and the public surface
(assert_public_conversation_access). These tests pin the access_level ladder
(private / participants / ecosystem / authenticated / public) plus the
identity grants (superuser, creator, participant, ecosystem-admin, guest
session, share link) so the two surfaces can never silently drift apart again.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.api import access as access_mod
from modules.api.access import can_user_read_conversation


def _conv(**kw):
    base = dict(
        id=1,
        access_level="private",
        ecosystem_id=7,
        created_by_user_id=None,
        can_continue_user_ids=[],
        participants=None,
        conversation_metadata={},
        share_link_token_hash=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _user(uid, superuser=False):
    return SimpleNamespace(id=uid, is_superuser=superuser)


def _no_membership_db():
    """A db whose membership lookups always return None (stranger to every eco)."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    return db


# --- access_level ladder ------------------------------------------------------

def test_public_readable_by_anyone_including_anonymous():
    conv = _conv(access_level="public")
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is True


def test_private_blocks_stranger_and_anonymous():
    conv = _conv(access_level="private", created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is False
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None) is False


def test_private_allows_creator():
    conv = _conv(access_level="private", created_by_user_id=42)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(42)) is True


def test_superuser_reads_private():
    conv = _conv(access_level="private", created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(2, superuser=True)) is True


def test_authenticated_level_allows_any_logged_in_user_not_anonymous():
    conv = _conv(access_level="authenticated", created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None) is False


def test_unknown_level_fails_closed():
    conv = _conv(access_level="totally-bogus", created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is False


def test_missing_level_treated_as_private():
    conv = _conv(access_level=None, created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is False
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(1)) is True


# --- participants -------------------------------------------------------------

def test_can_continue_user_is_participant():
    conv = _conv(access_level="private", created_by_user_id=1, can_continue_user_ids=[5])
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(5)) is True


def test_participants_array_user_is_participant():
    conv = _conv(
        access_level="participants",
        created_by_user_id=1,
        participants=[{"type": "user", "id": 8}, {"type": "agent", "id": 3}],
    )
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(8)) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999)) is False


def test_relational_participant_is_allowed(monkeypatch):
    """A participant tracked only in the ConversationParticipant table still reads."""
    conv = _conv(access_level="private", id=55, created_by_user_id=1)
    monkeypatch.setattr(
        access_mod, "_is_relational_participant",
        lambda db, cid, uid: cid == 55 and uid == 77,
    )
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(77)) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(78)) is False


# --- ecosystem level + admin (membership helpers monkeypatched) ---------------

def test_ecosystem_level_requires_membership(monkeypatch):
    conv = _conv(access_level="ecosystem", ecosystem_id=7)
    monkeypatch.setattr(access_mod, "is_ecosystem_member", lambda d, u, e: u.id == 5)
    monkeypatch.setattr(access_mod, "is_ecosystem_admin", lambda d, u, e: False)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(5)) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(6)) is False
    # Anonymous can never satisfy an ecosystem-level conversation.
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None) is False


def test_ecosystem_admin_reads_private_for_moderation(monkeypatch):
    conv = _conv(access_level="private", ecosystem_id=7, created_by_user_id=1)
    monkeypatch.setattr(access_mod, "is_ecosystem_admin", lambda d, u, e: u.id == 100)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(100)) is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(101)) is False


# --- guest session ------------------------------------------------------------

def test_guest_session_match_allows_anonymous_else_denies():
    conv = _conv(access_level="private", conversation_metadata={"guest_session_id": "abc"})
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None, guest_session_id="abc") is True
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None, guest_session_id="xyz") is False
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=None) is False


# --- share link ---------------------------------------------------------------

def test_validated_share_link_allows_read():
    conv = _conv(access_level="private", share_link_token_hash="hash", created_by_user_id=1)
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999), share_token_validated=True) is True
    # Without validation the token alone grants nothing.
    assert can_user_read_conversation(_no_membership_db(), conv, viewer=_user(999), share_token_validated=False) is False


def test_none_conversation_denied():
    assert can_user_read_conversation(_no_membership_db(), None, viewer=_user(1)) is False
