"""Unit tests for SocialRoomService."""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.social_room_service import (
    DEFAULT_ECOSYSTEM_VISIBILITY_POLICY,
    SR_IGNORE_FIELDS,
    SR_ROW_FIELDS,
    SocialRoomService,
)


# ---------------------------------------------------------------------------
# Required-field validation
# ---------------------------------------------------------------------------


class TestRequiredFieldValidation:
    def _service(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return SocialRoomService(db, auto_commit=False)

    def test_missing_slug_with_no_display_name_fails(self):
        result = self._service().upsert_by_owner_scope_slug(
            slug="", scope="ecosystem", owner_ecosystem_id=1,
        )
        assert not result.success
        assert "slug" in (result.error or "").lower()

    def test_missing_slug_derives_from_display_name(self):
        db = MagicMock()
        chain = db.query.return_value.filter.return_value
        chain.filter.return_value = chain
        chain.first.return_value = None
        service = SocialRoomService(db, auto_commit=True)
        result = service.upsert_by_owner_scope_slug(
            slug="",
            scope="ecosystem",
            owner_ecosystem_id=1,
            display_name="My Awesome Room",
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.slug == "my-awesome-room"


# ---------------------------------------------------------------------------
# upsert_by_owner_scope_slug -- create + update
# ---------------------------------------------------------------------------


class TestUpsertCreate:
    def _build_db(self, existing=None):
        db = MagicMock()
        chain = db.query.return_value.filter.return_value
        chain.filter.return_value = chain  # 2nd .filter() for owner_ecosystem_id
        chain.first.return_value = existing
        return db

    def test_create_with_default_visibility_policy(self):
        db = self._build_db(existing=None)
        service = SocialRoomService(db, auto_commit=True)
        result = service.upsert_by_owner_scope_slug(
            slug="lounge",
            scope="ecosystem",
            owner_ecosystem_id=5,
            display_name="Lounge",
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.scope == "ecosystem"
        assert added.visibility_policy == DEFAULT_ECOSYSTEM_VISIBILITY_POLICY
        assert added.room_format == "chat"
        assert added.is_system_room is False

    def test_create_with_fields_blob_passthrough(self):
        db = self._build_db(existing=None)
        service = SocialRoomService(db, auto_commit=True)
        result = service.upsert_by_owner_scope_slug(
            slug="planning-2024",
            scope="ecosystem",
            owner_ecosystem_id=5,
            display_name="Planning 2024",
            fields={
                "room_format": "forum",
                "subject": "Q1 product priorities",
                "target_artifact_description": "Ranked priorities doc",
                "open_questions": ["What's the launch date?"],
                "active_speaker_cap": 8,
                # IGNORED:
                "terminated_at": "2099-01-01",
                "id": 9999,
                # Unknown:
                "bogus": "danger",
            },
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.room_format == "forum"
        assert added.subject == "Q1 product priorities"
        assert added.active_speaker_cap == 8
        assert added.terminated_at is None or not hasattr(added, "terminated_at")
        assert not hasattr(added, "bogus")

    def test_create_with_null_owner_for_platform_room(self):
        db = self._build_db(existing=None)
        service = SocialRoomService(db, auto_commit=True)
        result = service.upsert_by_owner_scope_slug(
            slug="the-lofts",
            scope="platform",
            owner_ecosystem_id=None,
            display_name="The Lofts",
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
        added = db.add.call_args[0][0]
        assert added.owner_ecosystem_id is None
        assert added.scope == "platform"
        assert added.visibility_policy["discover"] == "public"


class TestUpsertUpdate:
    def _existing(self):
        existing = MagicMock()
        existing.id = 99
        existing.slug = "lounge"
        existing.scope = "ecosystem"
        existing.owner_ecosystem_id = 5
        existing.display_name = "Lounge"
        existing.description = None
        existing.tags = []
        existing.visibility_policy = dict(DEFAULT_ECOSYSTEM_VISIBILITY_POLICY)
        existing.featured = False
        existing.is_system_room = False
        existing.conversation_id = None
        existing.room_format = "chat"
        existing.subject = None
        existing.target_artifact_description = None
        existing.target_artifact_schema = None
        existing.open_questions = []
        existing.termination_policy = {}
        existing.active_speaker_cap = 5
        existing.terminated_at = None
        return existing

    def test_update_in_place_when_present(self):
        existing = self._existing()
        db = MagicMock()
        chain = db.query.return_value.filter.return_value
        chain.filter.return_value = chain
        chain.first.return_value = existing
        service = SocialRoomService(db, auto_commit=True)

        result = service.upsert_by_owner_scope_slug(
            slug="lounge",
            scope="ecosystem",
            owner_ecosystem_id=5,
            display_name="Lounge (renamed)",
            fields={"featured": True},
        )
        assert result.success
        db.add.assert_not_called()
        assert existing.display_name == "Lounge (renamed)"
        assert existing.featured is True


# ---------------------------------------------------------------------------
# close() lifecycle helper
# ---------------------------------------------------------------------------


class TestClose:
    def test_close_stamps_terminated_at(self):
        row = MagicMock(id=1, terminated_at=None)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SocialRoomService(db, auto_commit=True)

        result = service.close(room_id=1)
        assert result.success
        assert row.terminated_at is not None

    def test_close_idempotent_on_already_closed(self):
        from datetime import datetime, timezone

        existing_ts = datetime.now(timezone.utc)
        row = MagicMock(id=1, terminated_at=existing_ts)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SocialRoomService(db, auto_commit=True)

        result = service.close(room_id=1)
        assert result.success
        # Timestamp unchanged.
        assert row.terminated_at == existing_ts

    def test_update_cannot_set_terminated_at(self):
        """Regular update() must refuse to touch terminated_at."""
        row = MagicMock(id=1, terminated_at=None, slug="x")
        for f in SR_ROW_FIELDS:
            if not hasattr(row, f):
                setattr(row, f, None)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SocialRoomService(db, auto_commit=True)
        result = service.update(
            room_id=1,
            updates={"terminated_at": "2099-01-01"},
        )
        # The update sees no allowed changes -> success_no_change.
        assert result.success
        assert row.terminated_at is None


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_row_and_ignore_are_disjoint(self):
        overlap = set(SR_ROW_FIELDS) & set(SR_IGNORE_FIELDS)
        assert overlap == set()

    def test_terminated_at_is_ignored(self):
        # Hot test -- terminated_at MUST be in IGNORE_FIELDS so callers
        # can't bypass close() via update().
        assert "terminated_at" in SR_IGNORE_FIELDS

    def test_forum_columns_are_writable(self):
        for required in (
            "room_format", "subject", "target_artifact_description",
            "open_questions", "termination_policy", "active_speaker_cap",
        ):
            assert required in SR_ROW_FIELDS
