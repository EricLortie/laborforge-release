"""Unit tests for UserService — the admin-agent create_user spine.

Pure-Python (MagicMock db). The load-bearing assertions: is_superuser is
structurally unsettable, only platform-level callers pass, and the row
shape mirrors the REST register path.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.entity_management.types import CallerContext
from modules.services.entity_management.user_service import (
    USER_DEFAULTS,
    USER_IGNORE_FIELDS,
    USER_ROW_FIELDS,
    UserService,
)

HASH_PATCH = "modules.security.passwords.hash_password"
MEMBERSHIP_PATCH = "modules.participation.ensure_user_membership"


def _db(first_results):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.side_effect = list(first_results)
    db.query.return_value.filter_by.return_value.first.side_effect = list(first_results)
    return db


def _service(db=None, caller=None):
    return UserService(db if db is not None else MagicMock(), caller=caller)


class TestConstants:
    def test_row_and_ignore_disjoint(self):
        assert set(USER_ROW_FIELDS) & set(USER_IGNORE_FIELDS) == set()

    def test_privilege_and_password_columns_are_ignored(self):
        assert "is_superuser" in USER_IGNORE_FIELDS
        assert "hashed_password" in USER_IGNORE_FIELDS
        assert "is_superuser" not in USER_ROW_FIELDS

    def test_defaults_mirror_rest_register_shape(self):
        assert USER_DEFAULTS["timezone"] == "UTC"
        assert USER_DEFAULTS["language_preference"] == "en"
        assert USER_DEFAULTS["ui_theme"] == "light"
        assert USER_DEFAULTS["notification_preferences"]["email_notifications"] is True
        assert USER_DEFAULTS["privacy_settings"]["profile_public"] is False


class TestPlatformGuard:
    def test_tenant_caller_refused(self):
        caller = CallerContext(agent_id=5, ecosystem_id=2, is_platform_agent=False)
        result = _service(caller=caller).create(email="a@example.org")
        assert not result.success
        assert "system agents or superusers" in (result.error or "")

    def test_system_caller_allowed(self):
        caller = CallerContext(agent_id=1, ecosystem_id=1, is_platform_agent=True)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter_by.return_value.first.return_value = None
        result = _service(db=db, caller=caller).create(email="a@example.org")
        assert result.success, result.error

    def test_trusted_internal_allowed(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter_by.return_value.first.return_value = None
        result = _service(db=db).create(email="a@example.org")
        assert result.success, result.error


class TestCreate:
    def _ok_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter_by.return_value.first.return_value = None
        return db

    def test_invalid_email_fails(self):
        assert not _service(db=self._ok_db()).create(email="nope").success
        assert not _service(db=self._ok_db()).create(email="").success

    def test_duplicate_email_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(id=1)
        result = _service(db=db).create(email="a@example.org")
        assert not result.success
        assert "already exists" in result.error

    def test_username_derived_from_email(self):
        db = self._ok_db()
        result = _service(db=db).create(email="harmonizer@example.org")
        assert result.success
        added = db.add.call_args[0][0]
        assert added.username == "harmonizer"
        assert added.email == "harmonizer@example.org"

    def test_username_uniqueness_counter(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None  # email free
        db.query.return_value.filter_by.return_value.first.side_effect = [
            SimpleNamespace(id=1),  # "taken" exists
            None,                   # "taken1" free
        ]
        result = _service(db=db).create(email="taken@example.org")
        assert result.success
        assert db.add.call_args[0][0].username == "taken1"

    def test_is_superuser_hard_pinned_even_via_blob(self):
        db = self._ok_db()
        result = _service(db=db).create(
            email="a@example.org",
            fields={"is_superuser": True, "hashed_password": "sneaky", "ui_theme": "dark"},
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.is_superuser is False          # privilege escalation impossible
        assert added.hashed_password == ""          # blob can't inject a hash
        assert added.ui_theme == "dark"             # legit ROW field passes

    def test_password_hashed_with_canonical_helper(self):
        db = self._ok_db()
        with patch(HASH_PATCH, return_value="HASHED") as hasher:
            result = _service(db=db).create(email="a@example.org", password="s3cret")
        assert result.success
        hasher.assert_called_once_with("s3cret")
        assert db.add.call_args[0][0].hashed_password == "HASHED"

    def test_no_password_creates_invitation_shape(self):
        db = self._ok_db()
        with patch(HASH_PATCH) as hasher:
            result = _service(db=db).create(email="a@example.org")
        assert result.success
        hasher.assert_not_called()
        assert db.add.call_args[0][0].hashed_password == ""

    def test_defaults_applied(self):
        db = self._ok_db()
        result = _service(db=db).create(email="a@example.org")
        added = db.add.call_args[0][0]
        assert added.is_active is True
        assert added.timezone == "UTC"
        assert added.login_count == 0
        assert added.notification_preferences == USER_DEFAULTS["notification_preferences"]

    def test_membership_granted_when_ecosystem_given(self):
        db = self._ok_db()
        with patch(MEMBERSHIP_PATCH, return_value=SimpleNamespace(id=9)) as member:
            result = _service(db=db).create(
                email="a@example.org", ecosystem_id=7, role_slug="member",
            )
        assert result.success
        _, kwargs = member.call_args
        assert kwargs["ecosystem_id"] == 7
        assert kwargs["role_slug"] == "member"
        assert any("ecosystem 7" in w for w in result.warnings)

    def test_no_membership_when_no_ecosystem(self):
        db = self._ok_db()
        with patch(MEMBERSHIP_PATCH) as member:
            result = _service(db=db).create(email="a@example.org")
        assert result.success
        member.assert_not_called()

    def test_error_rolls_back(self):
        db = self._ok_db()
        db.add.side_effect = RuntimeError("boom")
        result = _service(db=db).create(email="a@example.org")
        assert not result.success
        db.rollback.assert_called_once()
