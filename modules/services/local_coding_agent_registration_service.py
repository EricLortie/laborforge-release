"""
Local Coding Agent Registration Service.

Bootstraps the trusted generic local coding agent profile used by Claude Code,
Cursor, this coding assistant, or similar local runtimes that need broad
platform access for diagnostics, smoke testing, and maintenance.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, List

from sqlalchemy.orm import Session

from modules.mcp_environment_profiles import get_current_environment
from modules.services.local_agent_registration_service import (
    LocalAgentRegistrationService,
    AgentType,
    CredentialStorage,
    PERMISSION_CATEGORIES,
    get_local_agent_token,
)

logger = logging.getLogger(__name__)


# Hostname-hash suffix on the auto-generated slug means each reset spawns a
# new ``local-coding-agent-<hash>`` row in the admin ecosystem. The bootstrap
# never touched the *previous* rows, so they piled up — every reset added one
# stale + active ``is_platform_agent`` row that the
# ``jobs.agents_without_jobs`` integrity check then flagged as a degraded
# agent. This LIKE pattern + the deactivate sweep below close the loop:
# only the freshly-registered row stays active; older ones go inactive (with
# their ExternalAgentAccess tokens disabled) but are preserved for history /
# audit.
LOCAL_CODING_AGENT_SLUG_PATTERN = "local-coding-agent-%"


LOCAL_CODING_AGENT_DEFAULT_CATEGORIES = list(PERMISSION_CATEGORIES.keys())
# The local coding agent IS the dev maintenance profile — it operates as
# admin and should reach every tool the platform exposes. The wildcard
# bypasses ``ExternalToolGateway``'s server-allowlist filter so admin
# tools (admin-mcp, discovery-mcp, diagnostics-mcp, etc.) are visible
# without having to enumerate every server here. This profile is dev-only
# (not seeded in prod), so the broad scope is correct by design — prod
# external agents go through ``ExternalAgentAccess`` rows with explicit
# server lists.
#
# The previous explicit list left admin/discovery/diagnostics tools
# silently dropped from the local agent's catalog, so smoke tests and
# admin-side tooling reported "tool not found" for every admin tool.
LOCAL_CODING_AGENT_DEFAULT_ALLOWED_MCP_SERVERS = ["*"]


class LocalCodingAgentRegistrationService(LocalAgentRegistrationService):
    """
    Specialized service for bootstrapping the trusted local coding agent.

    This extends the generic LocalAgentRegistrationService with:
    - Default admin permissions (all categories)
    - Explicit MCP server visibility for platform debugging and smoke tests
    - Compatibility with the historical Claude Code token/bootstrap flow
    """

    def __init__(
        self,
        db: Session,
        project_root: Optional[Path] = None,
    ):
        super().__init__(
            db=db,
            project_root=project_root,
            agent_type=AgentType.CLAUDE_CODE,
        )

    def bootstrap(
        self,
        categories: Optional[List[str]] = None,
        project_id: Optional[str] = None,
        storage: CredentialStorage = CredentialStorage.GLOBAL_FILE,
        force: bool = False,
        interaction_mode: Optional[str] = None,
        declared_capabilities: Optional[List[str]] = None,
        allowed_mcp_servers: Optional[List[str]] = None,
        mode_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Bootstrap the generic local coding agent with admin capabilities."""
        if categories is None:
            categories = LOCAL_CODING_AGENT_DEFAULT_CATEGORIES

        result = super().bootstrap(
            categories=categories,
            project_id=project_id,
            storage=storage,
            force=force,
            interaction_mode=interaction_mode,
            declared_capabilities=declared_capabilities,
            allowed_mcp_servers=allowed_mcp_servers or LOCAL_CODING_AGENT_DEFAULT_ALLOWED_MCP_SERVERS,
            mode_config=mode_config,
        )

        if result.get("success"):
            result["admin_access"] = True
            result["platform_maintenance"] = True
            result["note"] = (
                "Local Coding Agent registered with admin categories and an explicit MCP "
                "server allowlist for platform maintenance and smoke testing."
            )

            # Sweep up stale rows from prior bootstrap runs. The auto-generated
            # slug embeds a hostname hash so each reset mints a brand-new agent
            # row + token; without this sweep the admin ecosystem accumulates
            # one extra ``is_platform_agent=True`` row per reset, all flagged by
            # ``jobs.agents_without_jobs``. Run only when we successfully
            # created/updated a row so we know which id to spare.
            current_agent_id = (result.get("agent") or {}).get("id")
            if current_agent_id is not None:
                try:
                    deactivated = self._deactivate_stale_local_coding_agents(
                        keep_agent_id=current_agent_id,
                    )
                    if deactivated:
                        result["deactivated_stale_agents"] = deactivated
                except Exception as exc:
                    # Cleanup is best-effort. A failure here must not roll back
                    # the successful registration above; the operator can
                    # always re-run the bootstrap (or run the cleanup directly)
                    # to mop up later.
                    logger.warning(
                        "[LOCAL_CODING_AGENT] stale-agent cleanup failed "
                        "(non-fatal): %s", exc, exc_info=True,
                    )

        return result

    def _deactivate_stale_local_coding_agents(
        self,
        keep_agent_id: int,
    ) -> List[Dict[str, Any]]:
        """Deactivate any ``local-coding-agent-*`` rows other than ``keep_agent_id``.

        The hostname-hashed slug means every fresh bootstrap mints a new
        agent row even on the same dev box; the prior rows are now stale.
        We do NOT hard-delete them — preserving history matters for
        audit logs and for understanding what tokens were in play at
        what time. We DO flip ``is_active=False`` on the agent row and
        on any attached ``ExternalAgentAccess`` so:

        - The ``jobs.agents_without_jobs`` integrity check (which
          filters on ``Agent.enabled``) stops counting them.
        - Their tokens stop authenticating against
          ``ExternalToolGateway.authenticate`` (gates on
          ``access.enabled``).

        Symmetric with what ``LocalAgentRegistrationService.bootstrap``
        creates: an Agent row in the admin ecosystem with
        ``is_platform_agent=True`` plus an ExternalAgentAccess row keyed
        to it. Anything else attached to a stale agent (lifecycle rows,
        audit logs, etc.) is left intact — those are append-only
        history that should survive the agent's retirement.

        Args:
            keep_agent_id: The agent row to leave alone (the one we
                just registered). Required so we never accidentally
                deactivate the current registration.

        Returns:
            List of ``{"agent_id", "slug", "had_access_row"}`` entries
            describing what was deactivated. Empty list if nothing was
            stale.
        """
        from modules.models import Agent, ExternalAgentAccess

        admin_eco = self.get_admin_ecosystem()
        if admin_eco is None:
            return []

        stale_agents = (
            self.db.query(Agent)
            .filter(
                Agent.ecosystem_id == admin_eco.id,
                Agent.slug.like(LOCAL_CODING_AGENT_SLUG_PATTERN),
                Agent.is_platform_agent.is_(True),
                Agent.id != keep_agent_id,
                Agent.enabled.is_(True),
            )
            .all()
        )

        if not stale_agents:
            return []

        now = datetime.now(timezone.utc)
        deactivated: List[Dict[str, Any]] = []

        for agent in stale_agents:
            agent.enabled = False  # synonym for ``is_active``

            access = (
                self.db.query(ExternalAgentAccess)
                .filter(ExternalAgentAccess.agent_id == agent.id)
                .first()
            )
            if access is not None:
                access.enabled = False
                access.updated_at = now

            deactivated.append({
                "agent_id": agent.id,
                "slug": agent.slug,
                "had_access_row": access is not None,
            })

            logger.info(
                "[LOCAL_CODING_AGENT] deactivated stale registration "
                "agent_id=%s slug=%s (superseded by agent_id=%s)",
                agent.id, agent.slug, keep_agent_id,
            )

        self.db.commit()
        return deactivated


def bootstrap_local_coding_agent(db: Session, force: bool = False) -> Dict[str, Any]:
    """Bootstrap the Local Coding Agent as the trusted maintenance profile.

    Environment gate: returns ``{"success": False, "error": ...}`` when
    the platform is running in production. The local coding agent is a
    broad-access dev maintenance profile (admin categories, all MCP
    servers visible, no explicit allowlist) — its threat model assumes
    a controlled dev/local box, not a public-facing prod control plane.
    Production external-agent integrations go through ``ExternalAgentAccess``
    rows with explicit server lists, not this profile.

    Every documented call site (CLI reset, FastAPI startup task, manual
    Celery trigger, the three superuser HTTP endpoints, the MCP server
    tool) eventually funnels through this function, so gating here
    catches every path. The endpoints themselves are *also* gated at
    router level in ``runtime/api.py`` as defense in depth.

    Per the platform's "no operator-facing env knobs for safety
    properties" rule (see memory note feedback_no_operator_env_knobs.md
    and modules/mcp_environment_profiles.py::get_current_environment),
    the gate uses ``get_current_environment()``. There is no override
    env var by design; if you legitimately need this in a non-local
    environment, fix the upstream environment classification.
    """
    env = get_current_environment()
    if env == "prod":
        logger.warning(
            "[LOCAL_CODING_AGENT] bootstrap refused in environment=%s. "
            "This profile is dev-only; external integrations in prod go "
            "through ExternalAgentAccess rows with explicit MCP server lists.",
            env,
        )
        return {
            "success": False,
            "error": "local_coding_agent bootstrap disabled in prod environment",
            "environment": env,
            "remediation": (
                "Local coding agent is dev/local-only by design. For a "
                "production external-agent integration, create an "
                "ExternalAgentAccess row with explicit allowed_mcp_servers."
            ),
        }

    service = LocalCodingAgentRegistrationService(db)
    return service.bootstrap(force=force)


def get_local_coding_agent_status(db: Session) -> Dict[str, Any]:
    """Get Local Coding Agent registration status."""
    service = LocalCodingAgentRegistrationService(db)
    status = service.get_status()
    if status.get("registered"):
        status["admin_access"] = True
        status["platform_maintenance"] = True
    return status


def get_local_coding_agent_access_token() -> Optional[str]:
    """Get the Local Coding Agent access token for API calls."""
    return get_local_agent_token(agent_type=AgentType.CLAUDE_CODE)


def verify_stored_token(db: Session) -> Optional[Dict[str, Any]]:
    """Verify Local Coding Agent's stored token is still valid."""
    service = LocalCodingAgentRegistrationService(db)
    return service.verify_stored_token()
