"""
Production Integration Agent provisioning.

The dev "local coding agent"
(:mod:`modules.services.local_coding_agent_registration_service`) mints a
broad-access admin-tier credential (all categories, all MCP servers) and is
refused in prod by design — its threat model assumes a controlled dev box.

This module is its prod-safe counterpart. It provisions a **least-privilege**
``ExternalAgentAccess`` row so an external operator agent (e.g. Claude) can call
the platform's MCP tools and connect with platform agents *in production*,
without ever creating a wildcard-admin credential.

Differences from the dev bootstrap:

* **Allowed in prod** — no environment refusal; running in prod is the point.
* **No wildcard scopes** — an explicit category set (never ``admin``), a curated
  MCP-server allowlist (never ``["*"]``), a tool denylist, a mandatory token
  expiry, and an optional source-IP allowlist.
* **Same gateway** — consumed by the generic ``/api/external/tools/*`` gateway,
  which is mounted in prod and enforces every scope per-request (hashed token,
  expiry, IP allowlist, Redis rate limits, interaction-mode gating, server
  allowlist, category perms, tool_policy, Osprey risk gate, full audit log).

Provision via the ``lf agent provision`` CLI (see ``cli/internal/cli/agent.go``),
which calls this function inside the API container.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, ExternalAgentAccess
from modules.providers.external_agents.tool_gateway import generate_access_token
from modules.utils.api_base_url import get_api_base_url
from modules.providers.external_agents.types import AgentCapability, InteractionMode

logger = logging.getLogger(__name__)

DEFAULT_AGENT_NAME = "Production Integration Agent"
DEFAULT_AGENT_SLUG = "prod-integration-agent"
DEFAULT_TTL_DAYS = 90

VALID_CATEGORIES = {"read", "write", "agent", "workflow", "admin"}

# Least-privilege default scopes for an external ops/integration agent:
#   read     -> inspect platform state + read-only diagnostics
#   agent    -> connect with platform agents (invoke/message/voice — see the
#               direct-collaboration carve-out in
#               tool_gateway._infer_tool_category, which classifies
#               send_message_to_agent/invoke_agent/voice_chat_with_agent as
#               ``agent`` rather than ``write``)
#   workflow -> trigger and inspect workflows
# Deliberately NO ``write`` (no content/memory mutation) and NO ``admin``
# (no integrity_run / recovery / destructive control).
DEFAULT_CATEGORIES = ["read", "agent", "workflow"]

# Curated, integration-safe MCP server allowlist. Excludes admin / security /
# credential / registration / mcp_management / entity_management servers and all
# privileged dev-only servers (terminal / vm_provisioning / browser / ...).
# Never ``"*"``. Mirrors the integration-safe subset of
# ``modules.mcp_environment_profiles.PROD_SERVERS``.
DEFAULT_ALLOWED_MCP_SERVERS = [
    # read / knowledge
    "content", "memory", "vector", "search", "media", "ontology",
    "skills", "external-skills", "discovery", "projects", "campaigns",
    "reports", "analytics", "jobs", "donations", "calendar", "seo",
    "versioning", "org-structure",
    # agent connection / collaboration
    "collaboration", "communication", "social", "human_interaction", "scratchpad",
    # workflow
    "workflow",
    # read-only diagnostics (destructive tools here are admin-categorized and
    # blocked by the category exclusion + the denylist below)
    "diagnostics", "platform-debug",
    # cross-ecosystem read aggregation
    "platform-gateway",
]

# Belt-and-suspenders denylist for known destructive/privileged tools that could
# otherwise be reachable on an allowed server. The ``admin`` category is already
# excluded by default, so these are mostly redundant — but explicit is better.
DEFAULT_TOOL_DENYLIST = [
    "platform_recovery_execute",
    "platform_integrity_run",
    "platform_test_run",
]

# Declared capabilities are advertisement, not authorization (the gateway gates
# on categories / servers / tool_policy). ``MCP_TOOLS`` is REQUIRED for direct
# tool execution; the rest describe intent. All are valid for ``mcp_direct``.
DEFAULT_DECLARED_CAPABILITIES = [
    AgentCapability.MCP_TOOLS.value,
    AgentCapability.MEMORY_ACCESS.value,
    AgentCapability.RAG_SEARCH.value,
    AgentCapability.WORKFLOW_EXECUTE.value,
    AgentCapability.INITIATE_CONVERSATIONS.value,
    AgentCapability.AGENT_COLLABORATION.value,
    AgentCapability.MULTI_TURN.value,
]


def get_admin_ecosystem(db: Session) -> Optional[Ecosystem]:
    """Return the admin ecosystem (the prod integration agent's home)."""
    return db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()


def provision_prod_integration_agent(
    db: Session,
    *,
    name: str = DEFAULT_AGENT_NAME,
    slug: str = DEFAULT_AGENT_SLUG,
    categories: Optional[List[str]] = None,
    allowed_mcp_servers: Optional[List[str]] = None,
    tool_denylist: Optional[List[str]] = None,
    allowed_ip_ranges: Optional[List[str]] = None,
    ttl_days: int = DEFAULT_TTL_DAYS,
    callback_base_url: Optional[str] = None,
    requests_per_minute: int = 60,
    requests_per_hour: int = 1000,
    tool_calls_per_minute: int = 120,
    force: bool = False,
) -> Dict[str, Any]:
    """Provision (or rotate) the least-privilege production integration agent.

    Idempotent: the agent identity is keyed by ``slug`` in the admin ecosystem.
    A token is minted when the access row is newly created or ``force=True``;
    otherwise the existing token is left in place and scopes are updated. The raw
    token is returned ONCE (``token``) and never stored — only its hash persists.

    Hard guardrails (this path must never produce a broad-access credential):
      * ``"*"`` MCP-server allowlist is rejected.
      * the ``admin`` category is rejected.
      * a positive ``ttl_days`` is required (prod credentials must expire).

    Returns a dict with ``success`` and, on success, ``agent_id``/``agent_slug``/
    ``token``/``token_minted``/``expires_at``/``categories``/
    ``allowed_mcp_servers``/``allowed_ip_ranges``; on failure ``success=False``
    and ``error``.
    """
    categories = list(categories) if categories else list(DEFAULT_CATEGORIES)
    allowed_mcp_servers = (
        list(allowed_mcp_servers) if allowed_mcp_servers else list(DEFAULT_ALLOWED_MCP_SERVERS)
    )
    tool_denylist = (
        list(tool_denylist) if tool_denylist is not None else list(DEFAULT_TOOL_DENYLIST)
    )
    allowed_ip_ranges = list(allowed_ip_ranges) if allowed_ip_ranges else []

    # ── Guardrails ───────────────────────────────────────────────────────────
    if "*" in allowed_mcp_servers:
        return {
            "success": False,
            "error": "wildcard ('*') MCP server allowlist is not permitted for the prod integration agent",
        }
    if "admin" in categories:
        return {
            "success": False,
            "error": "'admin' category is not permitted for the prod integration agent",
        }
    bad = set(categories) - VALID_CATEGORIES
    if bad:
        return {"success": False, "error": f"invalid categories: {sorted(bad)}"}
    if ttl_days <= 0:
        return {
            "success": False,
            "error": "ttl_days must be positive — a prod credential must expire",
        }

    admin_eco = get_admin_ecosystem(db)
    if not admin_eco:
        return {
            "success": False,
            "error": "Admin ecosystem not found. Run database seeding first.",
        }

    # ── Agent identity (system agent in the admin ecosystem) ─────────────────
    agent = (
        db.query(Agent)
        .filter(Agent.ecosystem_id == admin_eco.id, Agent.slug == slug)
        .first()
    )
    agent_created = False
    if not agent:
        agent = Agent(
            name=name,
            slug=slug,
            ecosystem_id=admin_eco.id,
            public_description=(
                "Least-privilege external integration agent for production ops "
                "and agent connection."
            ),
            provider="external",
            enabled=True,
            is_platform_agent=True,
            settings={
                "agent_type": "prod-integration-agent",
                "registered_via": "prod_integration_provision",
                "registered_at": datetime.now(timezone.utc).isoformat(),
            },
            capabilities=["platform_diagnostics", "mcp_inspection", "agent_collaboration"],
        )
        db.add(agent)
        agent_created = True
        db.commit()
        db.refresh(agent)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=ttl_days)
    tool_policy = {"mode": "denylist", "denied_tools": tool_denylist} if tool_denylist else {}

    def _apply_scopes(access: ExternalAgentAccess) -> None:
        access.allowed_tool_categories = categories
        access.allowed_mcp_servers = allowed_mcp_servers
        access.tool_policy = tool_policy
        access.allowed_ip_ranges = allowed_ip_ranges
        access.interaction_mode = InteractionMode.MCP_DIRECT.value
        access.declared_capabilities = DEFAULT_DECLARED_CAPABILITIES
        access.requests_per_minute = requests_per_minute
        access.requests_per_hour = requests_per_hour
        access.tool_calls_per_minute = tool_calls_per_minute
        access.enabled = True
        if callback_base_url:
            access.callback_base_url = callback_base_url
        access.updated_at = now

    existing = (
        db.query(ExternalAgentAccess)
        .filter(ExternalAgentAccess.agent_id == agent.id)
        .first()
    )

    raw_token = ""
    token_minted = False

    if existing and not force:
        # Update scopes, keep the existing token (and its expiry) intact.
        _apply_scopes(existing)
        access = existing
    else:
        raw_token, token_hash = generate_access_token()
        token_minted = True
        if existing:
            existing.access_token = token_hash
            existing.token_expires_at = expires_at
            _apply_scopes(existing)
            access = existing
        else:
            access = ExternalAgentAccess(
                agent_id=agent.id,
                access_token=token_hash,
                token_expires_at=expires_at,
                callback_base_url=callback_base_url or get_api_base_url(default=None),
                allowed_tool_categories=categories,
                allowed_mcp_servers=allowed_mcp_servers,
                tool_policy=tool_policy,
                allowed_ip_ranges=allowed_ip_ranges,
                interaction_mode=InteractionMode.MCP_DIRECT.value,
                declared_capabilities=DEFAULT_DECLARED_CAPABILITIES,
                requests_per_minute=requests_per_minute,
                requests_per_hour=requests_per_hour,
                tool_calls_per_minute=tool_calls_per_minute,
                enabled=True,
            )
            db.add(access)

    db.commit()
    db.refresh(access)

    logger.info(
        "[PROD_INTEGRATION_AGENT] provisioned agent_id=%s slug=%s categories=%s "
        "servers=%d ip_ranges=%d token_minted=%s expires_at=%s",
        agent.id,
        agent.slug,
        categories,
        len(allowed_mcp_servers),
        len(allowed_ip_ranges),
        token_minted,
        access.token_expires_at.isoformat() if access.token_expires_at else None,
    )

    return {
        "success": True,
        "action": "created" if agent_created else "updated",
        "agent_id": agent.id,
        "agent_slug": agent.slug,
        "agent_name": agent.name,
        "token": raw_token,  # empty string unless token_minted is True
        "token_minted": token_minted,
        "expires_at": access.token_expires_at.isoformat() if access.token_expires_at else None,
        "categories": categories,
        "allowed_mcp_servers": allowed_mcp_servers,
        "allowed_ip_ranges": allowed_ip_ranges,
        "interaction_mode": access.interaction_mode,
    }
