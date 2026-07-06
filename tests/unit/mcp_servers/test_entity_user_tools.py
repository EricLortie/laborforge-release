"""Unit tests for the create_user admin MCP tool (AEP Phase 3)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.admin.tools.entity_user_tools import EntityUserToolsMixin

MOD = "modules.mcp_servers.admin.tools.entity_user_tools"


class _Host(EntityUserToolsMixin):
    def __init__(self, db):
        self._db = db

    def _get_db_session(self):
        return self._db


def _user(uid=42):
    return SimpleNamespace(
        id=uid, email="a@example.org", username="a", is_active=True,
    )


class TestCreateUserTool:
    @pytest.mark.asyncio
    async def test_requires_email(self):
        result = await _Host(MagicMock())._create_user(email="", agent_id=1)
        assert result["status"] == "error"
        assert "email" in result["error"]

    @pytest.mark.asyncio
    async def test_routes_through_service_with_caller(self):
        service = MagicMock()
        service.create.return_value = SimpleNamespace(
            success=True, entity=_user(), error=None, warnings=[],
        )
        caller = object()
        with patch(
            "modules.services.entity_management.UserService", return_value=service,
        ) as US, patch(f"{MOD}._build_caller_context", return_value=caller):
            result = await _Host(MagicMock())._create_user(
                email="a@example.org",
                target_ecosystem_id=7,
                role_slug="member",
                agent_id=3,
            )
        assert result["status"] == "success"
        assert result["user_id"] == 42
        assert result["password_set"] is False
        assert "without superuser rights" in result["note"]
        # CallerContext plumbed into the service constructor.
        _, kwargs = US.call_args
        assert kwargs["caller"] is caller
        # Membership args forwarded.
        _, ckwargs = service.create.call_args
        assert ckwargs["ecosystem_id"] == 7
        assert ckwargs["role_slug"] == "member"

    @pytest.mark.asyncio
    async def test_service_refusal_surfaces(self):
        service = MagicMock()
        service.create.return_value = SimpleNamespace(
            success=False, entity=None,
            error="Only system agents or superusers may create users; ...",
        )
        with patch(
            "modules.services.entity_management.UserService", return_value=service,
        ), patch(f"{MOD}._build_caller_context", return_value=None):
            result = await _Host(MagicMock())._create_user(
                email="a@example.org", agent_id=3,
            )
        assert result["status"] == "error"
        assert "system agents" in result["error"]

    @pytest.mark.asyncio
    async def test_password_never_echoed(self):
        service = MagicMock()
        service.create.return_value = SimpleNamespace(
            success=True, entity=_user(), error=None, warnings=[],
        )
        with patch(
            "modules.services.entity_management.UserService", return_value=service,
        ), patch(f"{MOD}._build_caller_context", return_value=None):
            result = await _Host(MagicMock())._create_user(
                email="a@example.org", password="s3cret", agent_id=3,
            )
        assert result["password_set"] is True
        assert "s3cret" not in str(result)
