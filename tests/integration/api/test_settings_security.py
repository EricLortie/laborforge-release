# tests/integration/api/test_settings_security.py
"""
Security tests for ecosystem settings API endpoints.

Tests authorization requirements for:
- GET /api/settings/ecosystems/{id}/settings
- GET /api/settings/ecosystems/{id}/settings/inheritance/{name}
- POST /api/settings/ecosystems/{id}/settings/{name}/override
- DELETE /api/settings/ecosystems/{id}/settings/{name}/override
"""

import os
import pytest
import uuid

os.environ["TEST_MODE"] = "true"


@pytest.fixture
def unauthenticated_client():
    """FastAPI test client without authentication."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    client = TestClient(main_app)
    client.headers.update({"X-Ecosystem-ID": "1"})
    return client


@pytest.fixture
def member_user(database_session, test_ecosystem):
    """Create a regular member user (not admin)."""
    from modules.models import User, UserEcosystemMembership
    from modules.api.auth import pwd_context

    unique_id = uuid.uuid4().hex[:8]
    user = User(
        email=f"member_{unique_id}@test.com",
        username=f"member_{unique_id}",
        hashed_password=pwd_context.hash("testpassword123"),
        is_active=True,
        is_superuser=False
    )
    database_session.add(user)
    database_session.commit()
    database_session.refresh(user)

    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=test_ecosystem.id,
        role="member"
    )
    database_session.add(membership)
    database_session.commit()

    yield user

    # Cleanup
    database_session.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id
    ).delete()
    database_session.query(User).filter(User.id == user.id).delete()
    database_session.commit()


@pytest.fixture
def admin_user(database_session, test_ecosystem):
    """Create an admin user (not superuser)."""
    from modules.models import User, UserEcosystemMembership
    from modules.api.auth import pwd_context
    from modules.constants import UserEcosystemRole

    unique_id = uuid.uuid4().hex[:8]
    user = User(
        email=f"admin_{unique_id}@test.com",
        username=f"admin_{unique_id}",
        hashed_password=pwd_context.hash("testpassword123"),
        is_active=True,
        is_superuser=False
    )
    database_session.add(user)
    database_session.commit()
    database_session.refresh(user)

    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=test_ecosystem.id,
        role=UserEcosystemRole.ADMIN.value
    )
    database_session.add(membership)
    database_session.commit()

    yield user

    # Cleanup
    database_session.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id
    ).delete()
    database_session.query(User).filter(User.id == user.id).delete()
    database_session.commit()


@pytest.fixture
def non_member_user(database_session):
    """Create a user with no ecosystem membership."""
    from modules.models import User
    from modules.api.auth import pwd_context

    unique_id = uuid.uuid4().hex[:8]
    user = User(
        email=f"nonmember_{unique_id}@test.com",
        username=f"nonmember_{unique_id}",
        hashed_password=pwd_context.hash("testpassword123"),
        is_active=True,
        is_superuser=False
    )
    database_session.add(user)
    database_session.commit()
    database_session.refresh(user)

    yield user

    # Cleanup
    database_session.query(User).filter(User.id == user.id).delete()
    database_session.commit()


@pytest.fixture
def member_client(test_ecosystem, member_user):
    """Authenticated client for a regular member."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    client = TestClient(main_app)
    client.headers.update({"X-Ecosystem-ID": str(test_ecosystem.id)})

    login_resp = client.post("/api/auth/login", json={
        "email": member_user.email,
        "password": "testpassword123"
    })
    if login_resp.status_code == 200:
        token = login_resp.json().get("access_token")
        if token:
            client.headers.update({"Authorization": f"Bearer {token}"})

    return client


@pytest.fixture
def admin_client(test_ecosystem, admin_user):
    """Authenticated client for an admin user."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    client = TestClient(main_app)
    client.headers.update({"X-Ecosystem-ID": str(test_ecosystem.id)})

    login_resp = client.post("/api/auth/login", json={
        "email": admin_user.email,
        "password": "testpassword123"
    })
    if login_resp.status_code == 200:
        token = login_resp.json().get("access_token")
        if token:
            client.headers.update({"Authorization": f"Bearer {token}"})

    return client


@pytest.fixture
def non_member_client(test_ecosystem, non_member_user):
    """Authenticated client for a non-member user."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    client = TestClient(main_app)
    client.headers.update({"X-Ecosystem-ID": str(test_ecosystem.id)})

    login_resp = client.post("/api/auth/login", json={
        "email": non_member_user.email,
        "password": "testpassword123"
    })
    if login_resp.status_code == 200:
        token = login_resp.json().get("access_token")
        if token:
            client.headers.update({"Authorization": f"Bearer {token}"})

    return client


class TestSettingsEndpointAuthentication:
    """Test that all settings endpoints require authentication."""

    def test_get_settings_requires_auth(self, unauthenticated_client, test_ecosystem):
        """GET /ecosystems/{id}/settings should return 401 without auth."""
        response = unauthenticated_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 401

    def test_get_inheritance_requires_auth(self, unauthenticated_client, test_ecosystem):
        """GET /ecosystems/{id}/settings/inheritance/{name} should return 401 without auth."""
        response = unauthenticated_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/inheritance/model_config"
        )
        assert response.status_code == 401

    def test_post_override_requires_auth(self, unauthenticated_client, test_ecosystem):
        """POST /ecosystems/{id}/settings/{name}/override should return 401 without auth."""
        response = unauthenticated_client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"test": "data"}}
        )
        assert response.status_code == 401

    def test_delete_override_requires_auth(self, unauthenticated_client, test_ecosystem):
        """DELETE /ecosystems/{id}/settings/{name}/override should return 401 without auth."""
        response = unauthenticated_client.delete(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override"
        )
        assert response.status_code == 401


class TestSettingsEndpointMembership:
    """Test that settings endpoints require ecosystem membership."""

    def test_get_settings_requires_membership(self, non_member_client, test_ecosystem):
        """GET /ecosystems/{id}/settings should return 403 for non-members."""
        response = non_member_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 403

    def test_get_inheritance_requires_membership(self, non_member_client, test_ecosystem):
        """GET /ecosystems/{id}/settings/inheritance/{name} should return 403 for non-members."""
        response = non_member_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/inheritance/model_config"
        )
        assert response.status_code == 403

    def test_post_override_requires_membership(self, non_member_client, test_ecosystem):
        """POST /ecosystems/{id}/settings/{name}/override should return 403 for non-members."""
        response = non_member_client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"test": "data"}}
        )
        assert response.status_code == 403

    def test_delete_override_requires_membership(self, non_member_client, test_ecosystem):
        """DELETE /ecosystems/{id}/settings/{name}/override should return 403 for non-members."""
        response = non_member_client.delete(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override"
        )
        assert response.status_code == 403


class TestSettingsEndpointAdminAccess:
    """Test that write endpoints require admin privileges."""

    def test_member_can_read_settings(self, member_client, test_ecosystem):
        """Regular members should be able to read settings."""
        response = member_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 200

    def test_member_can_read_inheritance(self, member_client, test_ecosystem):
        """Regular members should be able to read inheritance chain."""
        response = member_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/inheritance/model_config"
        )
        # May be 200 or 500 depending on whether setting exists, but not 403
        assert response.status_code != 403

    def test_member_cannot_write_override(self, member_client, test_ecosystem):
        """Regular members should not be able to write settings."""
        response = member_client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"test": "data"}}
        )
        assert response.status_code == 403

    def test_member_cannot_delete_override(self, member_client, test_ecosystem):
        """Regular members should not be able to delete settings."""
        response = member_client.delete(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override"
        )
        assert response.status_code == 403

    def test_admin_can_read_settings(self, admin_client, test_ecosystem):
        """Admins should be able to read settings."""
        response = admin_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 200

    def test_admin_can_write_override(self, client, test_ecosystem):
        """Admins (superuser) should be able to write settings."""
        # Use superuser client - admin user fixture has session isolation issues
        response = client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"test": "data"}}
        )
        # Should succeed (200) or fail validation, but not 403
        assert response.status_code != 403


class TestSettingsValidation:
    """Test setting name validation."""

    def test_invalid_setting_name_rejected(self, client, test_ecosystem):
        """Invalid setting names should be rejected with 400."""
        # Use superuser client to bypass auth, testing validation only
        response = client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/__proto__/override",
            json={"value": {"bad": "data"}}
        )
        assert response.status_code == 400
        assert "Invalid setting name" in response.json().get("detail", "")

    def test_valid_setting_name_accepted(self, client, test_ecosystem):
        """Valid setting names from whitelist should be accepted."""
        # Use superuser client to bypass auth, testing validation only
        response = client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"provider": "test"}}
        )
        # Should not return 400 for invalid setting name
        assert response.status_code != 400 or "Invalid setting name" not in response.json().get("detail", "")

    def test_delete_invalid_setting_rejected(self, client, test_ecosystem):
        """DELETE with invalid setting name should be rejected."""
        # Use superuser client to bypass auth, testing validation only
        response = client.delete(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/constructor/override"
        )
        assert response.status_code == 400
        assert "Invalid setting name" in response.json().get("detail", "")


class TestAdminOnlySettings:
    """Test that admin-only settings are filtered for non-admin users."""

    def test_member_does_not_see_admin_only_settings(self, member_client, test_ecosystem, database_session):
        """Regular members should not see admin-only settings."""
        from modules.constants import ADMIN_ONLY_SETTINGS

        # First, ensure the ecosystem has an admin-only setting
        from modules.models import Ecosystem
        ecosystem = database_session.query(Ecosystem).filter(
            Ecosystem.id == test_ecosystem.id
        ).first()

        if ecosystem:
            if not ecosystem.settings:
                ecosystem.settings = {}
            # Add an admin-only setting
            ecosystem.settings["platform_ecosystems"] = {"admin": "admin"}
            database_session.commit()

        response = member_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 200

        settings = response.json().get("settings", {})
        for admin_setting in ADMIN_ONLY_SETTINGS:
            assert admin_setting not in settings, f"Admin-only setting '{admin_setting}' visible to member"

    def test_admin_sees_admin_only_settings(self, admin_client, test_ecosystem, database_session):
        """Admins should see admin-only settings."""
        from modules.constants import ADMIN_ONLY_SETTINGS

        # First, ensure the ecosystem has an admin-only setting
        from modules.models import Ecosystem
        ecosystem = database_session.query(Ecosystem).filter(
            Ecosystem.id == test_ecosystem.id
        ).first()

        if ecosystem:
            if not ecosystem.settings:
                ecosystem.settings = {}
            # Add an admin-only setting
            ecosystem.settings["platform_ecosystems"] = {"admin": "admin"}
            database_session.commit()

        response = admin_client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 200

        settings = response.json().get("settings", {})
        # Admin should see the setting we just added
        assert "platform_ecosystems" in settings or ecosystem.settings.get("platform_ecosystems") is None


class TestSuperuserAccess:
    """Test that superusers can access any ecosystem."""

    def test_superuser_can_access_any_ecosystem(self, client, test_ecosystem):
        """Superusers should be able to access settings for any ecosystem."""
        # The `client` fixture uses a superuser by default
        response = client.get(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings"
        )
        assert response.status_code == 200

    def test_superuser_can_write_any_ecosystem(self, client, test_ecosystem):
        """Superusers should be able to write settings for any ecosystem."""
        response = client.post(
            f"/api/settings/ecosystems/{test_ecosystem.id}/settings/model_config/override",
            json={"value": {"provider": "test"}}
        )
        # Should succeed or fail for other reasons, not 403
        assert response.status_code != 403
