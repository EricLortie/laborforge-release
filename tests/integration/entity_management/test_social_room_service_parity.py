"""Integration tests: SocialRoomService against a real Postgres DB.

Pins:
  * upsert_by_owner_scope_slug persists the canonical row shape using
    the composite key (owner_ecosystem_id, scope, slug).
  * NULL owner_ecosystem_id for platform-scoped rooms (The Lofts shape).
  * Idempotent re-run preserves the row count.
  * Default visibility policy applied when caller doesn't supply one.
  * Forum-shape extensions (subject, target_artifact, open_questions,
    active_speaker_cap) flow through the fields blob.
  * close() stamps terminated_at; update() refuses to set it.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_upsert_persists_canonical_chat_room(
    rollback_session, fresh_ecosystem,
):
    from modules.models import SocialRoom
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    result = service.upsert_by_owner_scope_slug(
        slug="parity-lounge",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Parity Lounge",
        description="Created by integration parity tests",
        fields={
            "tags": ["test", "parity"],
            "featured": True,
        },
    )
    assert result.success, result.error
    assert result.created

    persisted = (
        rollback_session.query(SocialRoom)
        .filter(
            SocialRoom.owner_ecosystem_id == fresh_ecosystem.id,
            SocialRoom.scope == "ecosystem",
            SocialRoom.slug == "parity-lounge",
        )
        .first()
    )
    assert persisted is not None
    assert persisted.display_name == "Parity Lounge"
    assert persisted.tags == ["test", "parity"]
    assert persisted.featured is True
    assert persisted.room_format == "chat"  # default
    assert persisted.is_system_room is False  # default
    # Default visibility policy populated.
    assert isinstance(persisted.visibility_policy, dict)
    assert persisted.visibility_policy.get("discover") == "ecosystem_members"


def test_upsert_persists_forum_room(rollback_session, fresh_ecosystem):
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    result = service.upsert_by_owner_scope_slug(
        slug="parity-forum",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Parity Forum",
        fields={
            "room_format": "forum",
            "subject": "Q1 priorities",
            "target_artifact_description": "Ranked priorities doc",
            "open_questions": ["What's the deadline?", "Who's on point?"],
            "active_speaker_cap": 7,
            "termination_policy": {"max_idle_hours": 168},
        },
    )
    assert result.success, result.error
    assert result.entity.room_format == "forum"
    assert result.entity.subject == "Q1 priorities"
    assert result.entity.active_speaker_cap == 7
    assert result.entity.open_questions == ["What's the deadline?", "Who's on point?"]


def test_upsert_with_null_owner_for_platform_scope(rollback_session):
    """Platform-scoped rooms (The Lofts shape) have owner_ecosystem_id=None."""
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    result = service.upsert_by_owner_scope_slug(
        slug="parity-lofts",
        scope="platform",
        owner_ecosystem_id=None,
        display_name="Parity Lofts",
        fields={
            "visibility_policy": {
                "discover": "public",
                "join": "authenticated_any",
                "post": "authenticated_any",
                "reply": "authenticated_any",
            },
        },
    )
    assert result.success
    assert result.entity.owner_ecosystem_id is None
    assert result.entity.scope == "platform"
    assert result.entity.visibility_policy["discover"] == "public"


def test_upsert_is_idempotent(rollback_session, fresh_ecosystem):
    from modules.models import SocialRoom
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    first = service.upsert_by_owner_scope_slug(
        slug="idem-room",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Idem Room",
    )
    second = service.upsert_by_owner_scope_slug(
        slug="idem-room",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Idem Room",
    )
    assert first.success and second.success
    assert first.created
    assert not second.created
    assert not second.updated

    rows = (
        rollback_session.query(SocialRoom)
        .filter(
            SocialRoom.owner_ecosystem_id == fresh_ecosystem.id,
            SocialRoom.slug == "idem-room",
        )
        .all()
    )
    assert len(rows) == 1


def test_close_stamps_terminated_at(rollback_session, fresh_ecosystem):
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    create = service.upsert_by_owner_scope_slug(
        slug="closable",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Closable",
    )
    assert create.success
    assert create.entity.terminated_at is None

    closed = service.close(room_id=create.entity.id)
    assert closed.success
    assert closed.updated
    assert create.entity.terminated_at is not None

    # Idempotent close.
    second = service.close(room_id=create.entity.id)
    assert second.success
    assert not second.updated


def test_update_refuses_terminated_at(rollback_session, fresh_ecosystem):
    """terminated_at is in IGNORE_FIELDS; only close() can set it."""
    from modules.services.entity_management import SocialRoomService

    service = SocialRoomService(rollback_session, auto_commit=False)
    create = service.upsert_by_owner_scope_slug(
        slug="locked-lifecycle",
        scope="ecosystem",
        owner_ecosystem_id=fresh_ecosystem.id,
        display_name="Locked",
    )
    assert create.success
    assert create.entity.terminated_at is None

    update = service.update(
        room_id=create.entity.id,
        updates={"terminated_at": "2099-01-01", "display_name": "Locked v2"},
    )
    # The display_name update lands; terminated_at is silently dropped.
    assert update.success
    assert create.entity.terminated_at is None
    assert create.entity.display_name == "Locked v2"
