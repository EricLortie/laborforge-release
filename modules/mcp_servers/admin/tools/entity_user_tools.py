"""Admin MCP tools for platform-user creation (AEP Phase 3).

``create_user`` is an **admin-agent capability**, not a human-only flow:
under the oversight policy document the ``admin.create_user`` capability
is pinned at ``dual_control``, so in enforced mode the dispatcher demands
multi-party approval before this tool runs; the ``UserService`` guard
additionally refuses non-system callers regardless of oversight mode
(defense in depth — exactly the ``create_ecosystem`` pattern).

Multi-tenancy: every write builds a ``CallerContext`` from the calling
agent and routes through the entity-management service; this module never
touches the ORM directly.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers.admin.tools.entity_jobs_tools import _build_caller_context

logger = logging.getLogger(__name__)


class EntityUserToolsMixin:
    """Platform-user creation tools for the admin MCP server."""

    @mcp_tool(
        name="create_user",
        title="Create User",
        description=(
            "Create a platform user account (system/admin agents only). "
            "Optionally grants membership in a target ecosystem. The "
            "account is created without superuser rights — always. When "
            "no password is supplied the account is created password-less "
            "(invitation shape) and the human completes setup through the "
            "normal invite/reset flow. Under AEP oversight this capability "
            "(admin.create_user) is pinned at dual_control."
        ),
    )
    async def _create_user(
        self,
        email: str,
        username: Optional[str] = None,
        password: Optional[str] = None,
        target_ecosystem_id: Optional[int] = None,
        role_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a platform user via the UserService spine.

        Args:
            email: Required; unique across the platform.
            username: Optional; derived from the email local-part when
                omitted (numeric-suffix uniqueness).
            password: Optional initial password; omit for the
                invitation-shaped password-less account.
            target_ecosystem_id: Optional ecosystem to grant membership in.
            role_slug: Membership role when target_ecosystem_id is given.
            ecosystem_id: Calling agent's ecosystem (auto-populated).
            agent_id: Calling agent (auto-populated).
        """
        if not email or not str(email).strip():
            return {"status": "error", "error": "email is required"}

        db = self._get_db_session()
        try:
            from modules.services.entity_management import UserService

            caller = _build_caller_context(db, agent_id)
            result = UserService(db, caller=caller).create(
                email=str(email).strip(),
                username=username,
                password=password,
                ecosystem_id=target_ecosystem_id,
                role_slug=role_slug,
            )
            if not result.success:
                return {"status": "error", "error": result.error}

            user = result.entity
            return {
                "status": "success",
                "user_id": user.id,
                "email": user.email,
                "username": user.username,
                "is_active": bool(user.is_active),
                "password_set": bool(password),
                "membership_ecosystem_id": target_ecosystem_id,
                "note": (
                    "Account created without superuser rights. "
                    + (
                        "Password-less (invitation shape): the human completes "
                        "setup via the invite/reset flow."
                        if not password
                        else "Initial password set."
                    )
                ),
            }
        finally:
            db.close()


__all__ = ["EntityUserToolsMixin"]
