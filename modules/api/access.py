"""
Shared access-control helpers for API modules.

Goal:
- Keep ecosystem membership as the primary access boundary.
- Allow platform superusers to access any ecosystem (even without membership rows).

Many API modules historically implemented their own membership checks. Centralizing the
core rule here reduces drift and makes permission audits simpler.
"""

from __future__ import annotations

from typing import Iterable, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from modules.models import Conversation, User, UserEcosystemMembership
from modules.constants import UserEcosystemRole


def require_ecosystem_membership_or_superuser(
    db: Session,
    user: User,
    ecosystem_id: int,
    *,
    allowed_roles: Optional[Iterable[str]] = None,
    detail: str = "Not a member of this ecosystem",
) -> Optional[UserEcosystemMembership]:
    """
    Require that the user has access to the given ecosystem.

    Rules:
    - Superusers are always allowed.
    - Non-superusers must have a membership row.
    - If allowed_roles is provided, membership.effective_access_tier must be one of those roles.
    """
    if user.is_superuser:
        return None

    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    allowed_role_values = {
        str(getattr(role, "value", role))
        for role in (allowed_roles or [])
    }
    if allowed_role_values and membership.effective_access_tier not in allowed_role_values:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    return membership


def require_ecosystem_admin_or_superuser(
    db: Session,
    user: User,
    ecosystem_id: int,
    *,
    detail: str = "Ecosystem admin required",
) -> Optional[UserEcosystemMembership]:
    """Require ecosystem admin/owner role (or superuser)."""
    return require_ecosystem_membership_or_superuser(
        db,
        user,
        ecosystem_id,
        allowed_roles=UserEcosystemRole.admin_roles(),
        detail=detail,
    )


def require_ecosystem_membership(
    db: Session,
    user: User,
    ecosystem_id: int,
) -> Optional[UserEcosystemMembership]:
    """
    Require that the user is a member of the ecosystem (or superuser).

    Simple wrapper for require_ecosystem_membership_or_superuser with standard message.
    Signature: (db, user, ecosystem_id) - matches SQLAlchemy session-first convention.
    """
    return require_ecosystem_membership_or_superuser(
        db,
        user,
        ecosystem_id,
        detail="Not a member of this ecosystem",
    )


def can_user_continue_conversation(user: User, conversation: Conversation) -> bool:
    """Return whether the user may attach to (write to) an existing conversation.

    This is the *write*/continue gate — deliberately stricter than read
    (:func:`can_user_read_conversation`). Continuing is creator-or-explicitly-
    granted only; access_level never widens write access.
    """
    if user.is_superuser:
        return True
    if conversation.created_by_user_id == user.id:
        return True
    allowed_user_ids = getattr(conversation, "can_continue_user_ids", None) or []
    return user.id in allowed_user_ids


def is_ecosystem_member(db: Session, user: Optional[User], ecosystem_id: Optional[int]) -> bool:
    """Boolean membership check (superuser counts as a member everywhere)."""
    if user is None or ecosystem_id is None:
        return False
    if getattr(user, "is_superuser", False):
        return True
    return (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
        is not None
    )


def is_ecosystem_admin(db: Session, user: Optional[User], ecosystem_id: Optional[int]) -> bool:
    """Boolean admin/owner check for an ecosystem (superuser counts)."""
    if user is None or ecosystem_id is None:
        return False
    if getattr(user, "is_superuser", False):
        return True
    membership = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not membership:
        return False
    admin_roles = {str(getattr(r, "value", r)) for r in UserEcosystemRole.admin_roles()}
    return membership.effective_access_tier in admin_roles


def _conversation_participant_user_ids(conversation: Conversation) -> set:
    """Collect every user id that is a participant in this conversation.

    Sources: ``can_continue_user_ids`` (explicit grants), the multi-agent
    ``participants`` array (``{type:'user', id}`` entries), and the
    ``conversation_metadata.participant_user_ids`` hint used by some
    group/handoff flows.
    """
    ids: set = set()
    for raw in (getattr(conversation, "can_continue_user_ids", None) or []):
        try:
            ids.add(int(raw))
        except (TypeError, ValueError):
            continue
    for p in (getattr(conversation, "participants", None) or []):
        if isinstance(p, dict) and p.get("type") == "user" and p.get("id") is not None:
            try:
                ids.add(int(p["id"]))
            except (TypeError, ValueError):
                continue
    meta = getattr(conversation, "conversation_metadata", None)
    if isinstance(meta, dict):
        for raw in (meta.get("participant_user_ids") or []):
            try:
                ids.add(int(raw))
            except (TypeError, ValueError):
                continue
    return ids


def _is_relational_participant(db: Session, conversation_id: int, user_id: int) -> bool:
    """Membership in the relational ConversationParticipant table.

    Multi-agent / group conversations track participants in this table in
    addition to (or instead of) the JSON ``participants`` column, so a read
    predicate that only inspected the JSON would wrongly deny a legitimate
    relational participant. Best-effort: any lookup failure denies (the
    creator / JSON-participant / admin grants still apply independently).
    """
    try:
        from modules.models import ConversationParticipant

        return (
            db.query(ConversationParticipant)
            .filter(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.participant_id == user_id,
                ConversationParticipant.participant_type == "user",
            )
            .first()
            is not None
        )
    except Exception:
        return False


def can_user_read_conversation(
    db: Session,
    conversation: Optional[Conversation],
    *,
    viewer: Optional[User],
    guest_session_id: Optional[str] = None,
    share_token_validated: bool = False,
) -> bool:
    """Canonical read-access predicate for a conversation.

    Single source of truth for "may this viewer READ this conversation",
    used by both the authenticated REST surface and the public surface so
    the two can never drift. Honors the conversation's own ``access_level``
    ladder — which is inherited from the ecosystem at creation and is the
    per-conversation privacy knob in this configurable platform:

        private       → creator, explicit participants, ecosystem admins,
                        superuser only. (Default. "Private" means private even
                        to fellow ecosystem members.)
        participants  → same as private (the participant set is the grant).
        ecosystem     → any member of the conversation's ecosystem.
        authenticated → any logged-in user.
        public        → anyone, including anonymous viewers.

    Independent of access_level, access is also granted to: the platform
    superuser; the conversation creator; explicit participants
    (can_continue_user_ids / participants / metadata); ecosystem admins of
    the owning ecosystem (moderation); a holder of a validated share link;
    and the originating guest session for a private guest chat.

    Unknown/None access_level fails closed (treated as ``private``).

    NOTE: this is strictly the READ gate. Writing/continuing a conversation
    is gated separately and more strictly by
    :func:`can_user_continue_conversation`.
    """
    if conversation is None:
        return False

    # Superuser: platform-wide read.
    if viewer is not None and getattr(viewer, "is_superuser", False):
        return True

    level = (getattr(conversation, "access_level", None) or "private").strip().lower()

    # Public conversations are readable by anyone, including anonymous viewers.
    if level == "public":
        return True

    # A caller that already validated a share-link token may read.
    if share_token_validated and getattr(conversation, "share_link_token_hash", None):
        return True

    meta = getattr(conversation, "conversation_metadata", None)
    meta = meta if isinstance(meta, dict) else {}

    # Anonymous viewers: only the originating guest session of this exact
    # (private) guest chat may read it. Everything else needs an account.
    if viewer is None:
        allowed_guest = meta.get("guest_session_id")
        if allowed_guest and guest_session_id and str(allowed_guest) == str(guest_session_id):
            return True
        return False

    # Authenticated viewers from here.
    creator_id = getattr(conversation, "created_by_user_id", None)
    if creator_id is not None and creator_id == viewer.id:
        return True
    if viewer.id in _conversation_participant_user_ids(conversation):
        return True
    conv_id = getattr(conversation, "id", None)
    if conv_id is not None and _is_relational_participant(db, conv_id, viewer.id):
        return True

    ecosystem_id = getattr(conversation, "ecosystem_id", None)
    # Ecosystem admins/owners may read their ecosystem's conversations
    # (moderation / management), regardless of access_level.
    if is_ecosystem_admin(db, viewer, ecosystem_id):
        return True

    # access_level ladder for non-owner authenticated viewers.
    if level == "authenticated":
        return True
    if level == "ecosystem":
        return is_ecosystem_member(db, viewer, ecosystem_id)

    # private / participants (and any unknown level): owner/participant/admin
    # were the only grants and none matched.
    return False


