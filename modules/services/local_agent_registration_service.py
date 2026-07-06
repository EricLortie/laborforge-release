"""
Local Coding Agent Registration Service

Generic registration service for local coding agents/IDEs (Claude Code, Cursor,
Windsurf, VS Code, etc.) to integrate with LaborForge.

This service:
1. Creates/manages local agent registrations with configurable permissions
2. Supports multiple concurrent registrations (per-project tokens)
3. Uses secure credential storage (env vars → secrets provider → fallback file)
4. Provides workspace/project scoping
5. Supports both HTTP REST API and MCP SSE transports

Security Model:
- Tokens are stored hashed in the database (SHA-256)
- Local storage uses environment variables (preferred) or secrets provider
- File storage is a last resort and warns appropriately
- Each registration can have scoped permissions
- Brute force protection at the gateway level
- Full audit logging of all actions

Usage:
    # For environment variable storage (recommended):
    export LABORFORGE_LOCAL_AGENT_TOKEN="lf_ext_..."

    # For per-project config (creates .laborforge/agent.json - gitignored):
    service = LocalAgentRegistrationService(db, project_root="/path/to/project")
    result = service.bootstrap(
        agent_type="claude-code",
        categories=["read", "write"],  # Scoped permissions
    )
"""

import hashlib
import logging
import os
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, Any, Optional, List

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, ExternalAgentAccess
from modules.utils.api_base_url import get_api_base_url
from modules.providers.external_agents.types import (
    InteractionMode,
    AgentCapability,
    validate_capabilities,
    get_supported_capabilities,
)

logger = logging.getLogger(__name__)

_TRUSTED_LOCAL_AGENT_RUNTIME_LIMITS = {
    "requests_per_minute": 300,
    "requests_per_hour": 10000,
    "actions_per_minute": 300,
    "actions_per_hour": 10000,
    "actions_per_day": 50000,
    "max_concurrent_actions": 8,
    "max_action_points": 50000,
    "regeneration_rate": 2500,
}


class AgentType(str, Enum):
    """Supported local coding agent types."""
    CLAUDE_CODE = "claude-code"
    CURSOR = "cursor"
    WINDSURF = "windsurf"
    VSCODE = "vscode"
    GENERIC = "generic"


class CredentialStorage(str, Enum):
    """Where credentials are stored."""
    ENVIRONMENT = "environment"      # Environment variable (most secure for local)
    SECRETS_PROVIDER = "secrets"     # Platform secrets provider (GCP, AWS, etc.)
    PROJECT_FILE = "project_file"    # Per-project .laborforge/agent.json
    GLOBAL_FILE = "global_file"      # Global config/local_agent_access.json


@dataclass
class AgentTypeConfig:
    """Configuration for a specific agent type."""
    slug_prefix: str
    display_name: str
    description: str
    default_capabilities: List[str]
    # Recommended permission scopes (users can override)
    recommended_categories: List[str] = field(default_factory=lambda: ["read"])
    # Tools this agent type commonly needs
    recommended_tools: List[str] = field(default_factory=list)
    # Default interaction mode for this agent type
    default_interaction_mode: str = InteractionMode.HTTP_SERVICE.value
    # Default declared capabilities for the interaction mode
    default_declared_capabilities: List[str] = field(default_factory=list)
    # Default MCP servers this agent type can access
    default_allowed_mcp_servers: List[str] = field(default_factory=list)
    # Default explicit tool policy layered on top of server/category access
    default_tool_policy: Dict[str, Any] = field(default_factory=dict)


# Agent type configurations
AGENT_TYPE_CONFIGS: Dict[AgentType, AgentTypeConfig] = {
    AgentType.CLAUDE_CODE: AgentTypeConfig(
        slug_prefix="local-coding-agent",
        display_name="Local Coding Agent",
        description="Generic local coding agent profile for Claude Code, Cursor, and similar IDE/runtime integrations",
        # The CLAUDE_CODE profile has two roles in practice:
        #   1) IDE-adjacent code work — what the type implies and most
        #      users see from the surface.
        #   2) Platform-maintenance + diagnostics — the admin-allowlist
        #      role this agent runs in by default (see the
        #      recommended_tools and default_allowed_mcp_servers below).
        # The original list only described role 1. The May 2026 identity
        # coherence audit caught the gap: the actual tool calls were
        # 68×mcp_get_registry_stats, 6×platform_integrity_run,
        # 3×platform_integrity_latest — all diagnostic, none of which
        # matched the four declared capabilities. Adding the
        # diagnostics/audit capabilities here closes the false-positive
        # without weakening any access control (capabilities are
        # advertisement, not authorization — the admin allowlist below
        # is what actually gates tool access).
        default_capabilities=[
            "code_analysis",
            "bug_fixing",
            "testing",
            "refactoring",
            "platform_diagnostics",
            "mcp_inspection",
            "smoke_testing",
            "integrity_audit",
            "log_analysis",
        ],
        recommended_categories=["read", "write", "agent", "workflow", "admin"],
        recommended_tools=["search_code", "analyze_logs", "run_tests", "smoke_test_platform"],
        # The bootstrapped local coding agent has direct MCP access with an
        # explicit platform-maintenance allowlist for diagnostics and smoke testing.
        default_interaction_mode=InteractionMode.MCP_DIRECT.value,
        default_declared_capabilities=[
            AgentCapability.MCP_TOOLS.value,
            AgentCapability.MEMORY_ACCESS.value,
            AgentCapability.RAG_SEARCH.value,
            AgentCapability.WORKFLOW_EXECUTE.value,
            AgentCapability.INITIATE_CONVERSATIONS.value,
            AgentCapability.CODE_EXECUTION.value,
            AgentCapability.FILE_SYSTEM.value,
            AgentCapability.GIT_OPERATIONS.value,
            AgentCapability.SHELL_ACCESS.value,
            AgentCapability.LONG_RUNNING.value,
            AgentCapability.MULTI_TURN.value,
            AgentCapability.AGENT_COLLABORATION.value,
        ],
        default_allowed_mcp_servers=[
            "platform-debug",
            "search",
            "memory",
            "content",
            "workflow",
            "social",
            "collaboration",
            "platform-gateway",
            "ontology",
        ],
        default_tool_policy={
            "mode": "denylist",
            "denied_tools": ["platform_recovery_execute"],
        },
    ),
    AgentType.CURSOR: AgentTypeConfig(
        slug_prefix="cursor",
        display_name="Cursor IDE",
        description="AI-powered code editor",
        default_capabilities=["code_completion", "code_analysis", "refactoring"],
        recommended_categories=["read", "write"],
        # Cursor can also hit MCP directly when configured
        default_interaction_mode=InteractionMode.MCP_DIRECT.value,
        default_declared_capabilities=[
            AgentCapability.MCP_TOOLS.value,
            AgentCapability.RAG_SEARCH.value,
            AgentCapability.CODE_EXECUTION.value,
            AgentCapability.FILE_SYSTEM.value,
            AgentCapability.MULTI_TURN.value,
        ],
        default_allowed_mcp_servers=["search", "memory", "content"],
    ),
    AgentType.WINDSURF: AgentTypeConfig(
        slug_prefix="windsurf",
        display_name="Windsurf IDE",
        description="Codeium's AI-native IDE",
        default_capabilities=["code_completion", "code_analysis"],
        recommended_categories=["read", "write"],
        default_interaction_mode=InteractionMode.MCP_DIRECT.value,
        default_declared_capabilities=[
            AgentCapability.MCP_TOOLS.value,
            AgentCapability.RAG_SEARCH.value,
            AgentCapability.CODE_EXECUTION.value,
            AgentCapability.FILE_SYSTEM.value,
        ],
        default_allowed_mcp_servers=["search", "memory", "content"],
    ),
    AgentType.VSCODE: AgentTypeConfig(
        slug_prefix="vscode",
        display_name="VS Code",
        description="Visual Studio Code with AI extensions",
        default_capabilities=["code_analysis"],
        recommended_categories=["read"],
        # VS Code with extensions is more limited by default
        default_interaction_mode=InteractionMode.MCP_DIRECT.value,
        default_declared_capabilities=[
            AgentCapability.MCP_TOOLS.value,
            AgentCapability.RAG_SEARCH.value,
        ],
        default_allowed_mcp_servers=["search", "content"],
    ),
    AgentType.GENERIC: AgentTypeConfig(
        slug_prefix="local-agent",
        display_name="Local Coding Agent",
        description="Generic local development agent",
        default_capabilities=["code_analysis"],
        recommended_categories=["read"],
        # Generic defaults to http_service for safety
        default_interaction_mode=InteractionMode.HTTP_SERVICE.value,
        default_declared_capabilities=[
            AgentCapability.RECEIVE_TASKS.value,
            AgentCapability.CALLBACK_TOOLS.value,
            AgentCapability.MULTI_TURN.value,
        ],
        default_allowed_mcp_servers=[],
    ),
}


# Permission category definitions
PERMISSION_CATEGORIES = {
    "read": "Search, retrieval, and listing operations",
    "write": "Create, update, and delete operations",
    "agent": "Agent communication and collaboration",
    "workflow": "Workflow management and execution",
    "admin": "System administration and diagnostics",
}


def get_env_token_name(agent_type: AgentType, project_id: Optional[str] = None) -> str:
    """Get environment variable name for token storage."""
    base = f"LABORFORGE_{agent_type.value.upper().replace('-', '_')}_TOKEN"
    if project_id:
        return f"{base}_{project_id.upper()}"
    return base


def get_project_config_path(project_root: Optional[Path] = None) -> Path:
    """Get path to project-specific config file."""
    if project_root:
        return project_root / ".laborforge" / "agent.json"
    return Path.cwd() / ".laborforge" / "agent.json"


def get_global_config_path() -> Path:
    """Get path to global config file."""
    return Path("config/local_agent_access.json")


class LocalAgentRegistrationService:
    """
    Service for registering and managing local coding agent integrations.

    Supports multiple agent types, per-project scoping, and secure credential storage.
    """

    def __init__(
        self,
        db: Session,
        project_root: Optional[Path] = None,
        agent_type: AgentType = AgentType.GENERIC,
    ):
        """
        Initialize service.

        Args:
            db: Database session
            project_root: Optional project root for per-project scoping
            agent_type: Type of coding agent
        """
        self.db = db
        self.project_root = Path(project_root) if project_root else None
        self.agent_type = agent_type
        self.config = AGENT_TYPE_CONFIGS.get(agent_type, AGENT_TYPE_CONFIGS[AgentType.GENERIC])

    def get_admin_ecosystem(self) -> Optional[Ecosystem]:
        """Get the admin ecosystem."""
        return self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()

    def generate_agent_slug(self, project_id: Optional[str] = None) -> str:
        """Generate unique slug for this agent registration."""
        base = self.config.slug_prefix
        if project_id:
            return f"{base}-{project_id}"
        # For global registration, add hostname hash
        import socket
        hostname_hash = hashlib.sha256(socket.gethostname().encode()).hexdigest()[:8]
        return f"{base}-{hostname_hash}"

    def find_existing_agent(self, slug: str) -> Optional[Agent]:
        """Find existing agent by slug."""
        admin_eco = self.get_admin_ecosystem()
        if not admin_eco:
            return None

        return (
            self.db.query(Agent)
            .filter(
                Agent.ecosystem_id == admin_eco.id,
                Agent.slug == slug,
            )
            .first()
        )

    def load_stored_token(
        self,
        project_id: Optional[str] = None,
    ) -> tuple[Optional[str], CredentialStorage]:
        """
        Load stored access token from available storage locations.

        Priority:
        1. Environment variable (most secure for local dev)
        2. Project-specific file (.laborforge/agent.json)
        3. Global config file (config/local_agent_access.json)

        Returns:
            Tuple of (token, storage_type) or (None, None)
        """
        # 1. Check environment variable
        env_name = get_env_token_name(self.agent_type, project_id)
        env_token = os.getenv(env_name)
        if env_token:
            return env_token, CredentialStorage.ENVIRONMENT

        # Also check generic env var
        generic_env = os.getenv("LABORFORGE_LOCAL_AGENT_TOKEN")
        if generic_env:
            return generic_env, CredentialStorage.ENVIRONMENT

        # 2. Check project-specific file
        if self.project_root:
            project_config = get_project_config_path(self.project_root)
            if project_config.exists():
                try:
                    with open(project_config) as f:
                        config = json.load(f)
                        token = config.get("access_token")
                        if token:
                            return token, CredentialStorage.PROJECT_FILE
                except Exception as e:
                    logger.warning(f"Failed to load project config: {e}")

        # 3. Check global config file
        global_config = get_global_config_path()
        if global_config.exists():
            try:
                with open(global_config) as f:
                    config = json.load(f)
                    token = config.get("access_token")
                    if token:
                        return token, CredentialStorage.GLOBAL_FILE
            except Exception as e:
                logger.warning(f"Failed to load global config: {e}")

        return None, None

    def save_token(
        self,
        token: str,
        agent_id: int,
        agent_slug: str,
        storage: CredentialStorage = CredentialStorage.PROJECT_FILE,
        project_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Save access token to specified storage.

        Args:
            token: The raw access token
            agent_id: Agent ID
            agent_slug: Agent slug
            storage: Where to save
            project_id: Optional project identifier
            metadata: Optional additional metadata

        Returns:
            True if saved successfully
        """
        if storage == CredentialStorage.ENVIRONMENT:
            env_name = get_env_token_name(self.agent_type, project_id)
            logger.warning(
                f"Token generated. Set environment variable to store securely:\n"
                f"  export {env_name}=\"{token}\"\n"
                f"Add this to your shell profile or .envrc for persistence."
            )
            # Can't actually set env vars persistently, just log instructions
            return True

        config_data = {
            "access_token": token,
            "agent_id": agent_id,
            "agent_slug": agent_slug,
            "agent_type": self.agent_type.value,
            "registered_at": datetime.now(timezone.utc).isoformat(),
            "storage_type": storage.value,
            "metadata": metadata or {},
        }

        if storage == CredentialStorage.PROJECT_FILE:
            config_path = get_project_config_path(self.project_root)
        else:
            config_path = get_global_config_path()

        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)

            with open(config_path, "w") as f:
                json.dump(config_data, f, indent=2)

            # Set restrictive permissions
            try:
                os.chmod(config_path, 0o600)
            except OSError:
                pass  # Windows doesn't support Unix permissions

            # Warn about file storage security
            if storage in (CredentialStorage.PROJECT_FILE, CredentialStorage.GLOBAL_FILE):
                logger.warning(
                    f"Token saved to {config_path}. "
                    f"Ensure this file is gitignored and consider using environment "
                    f"variables for better security."
                )

            return True

        except Exception as e:
            logger.error(f"Failed to save token: {e}")
            return False

    def verify_stored_token(self) -> Optional[Dict[str, Any]]:
        """
        Verify stored token is still valid.

        Returns:
            Token info dict if valid, None otherwise
        """
        from modules.providers.external_agents.tool_gateway import ExternalToolGateway

        token, storage = self.load_stored_token()
        if not token:
            return None

        gateway = ExternalToolGateway(self.db)
        success, access, error = gateway.authenticate(token)

        if success and access:
            self._sync_runtime_limits(access.agent, access)
            return {
                "valid": True,
                "agent_id": access.agent_id,
                "agent_slug": access.agent.slug if access.agent else None,
                "enabled": access.enabled,
                "categories": access.allowed_tool_categories,
                "storage": storage.value if storage else None,
                # Mode-aware info
                "interaction_mode": access.interaction_mode,
                "declared_capabilities": access.declared_capabilities or [],
                "allowed_mcp_servers": access.allowed_mcp_servers or [],
            }

        return None

    def _get_runtime_limits(self) -> Optional[Dict[str, int]]:
        """Return scoped runtime limits for trusted local agents."""
        if self.agent_type == AgentType.CLAUDE_CODE:
            return dict(_TRUSTED_LOCAL_AGENT_RUNTIME_LIMITS)
        return None

    def _sync_runtime_limits(
        self,
        agent: Optional[Agent],
        access: Optional[ExternalAgentAccess],
    ) -> None:
        """Ensure trusted local agents keep their elevated smoke-test quota profile."""
        limits = self._get_runtime_limits()
        if not limits or agent is None or access is None:
            return

        access.requests_per_minute = max(access.requests_per_minute or 0, limits["requests_per_minute"])
        access.requests_per_hour = max(access.requests_per_hour or 0, limits["requests_per_hour"])

        try:
            from modules.resource_management.quota_manager import QuotaManager

            quota = QuotaManager(self.db)._get_or_create_agent_quota(agent.id)
            if quota is None:
                return

            quota.actions_per_minute = max(quota.actions_per_minute or 0, limits["actions_per_minute"])
            quota.actions_per_hour = max(quota.actions_per_hour or 0, limits["actions_per_hour"])
            quota.actions_per_day = max(quota.actions_per_day or 0, limits["actions_per_day"])
            quota.max_concurrent_actions = max(
                quota.max_concurrent_actions or 0,
                limits["max_concurrent_actions"],
            )
            quota.max_action_points = max(quota.max_action_points or 0, limits["max_action_points"])
            quota.current_action_points = max(quota.current_action_points or 0, quota.max_action_points)
            quota.regeneration_rate = max(quota.regeneration_rate or 0, limits["regeneration_rate"])
            quota.rate_limit_enabled = True
            quota.action_points_enabled = True
            self.db.commit()
        except Exception as exc:
            logger.warning("Failed to sync trusted local agent runtime limits: %s", exc)
            self.db.rollback()

    def bootstrap(
        self,
        categories: Optional[List[str]] = None,
        project_id: Optional[str] = None,
        storage: CredentialStorage = CredentialStorage.PROJECT_FILE,
        force: bool = False,
        interaction_mode: Optional[str] = None,
        declared_capabilities: Optional[List[str]] = None,
        allowed_mcp_servers: Optional[List[str]] = None,
        mode_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Bootstrap local agent registration with mode-aware capability scoping.

        This is the main entry point. It:
        1. Creates/gets the agent in admin ecosystem
        2. Creates/gets the access token with specified permissions
        3. Validates capabilities against the interaction mode
        4. Saves the token to the specified storage

        Args:
            categories: Permission categories (defaults to recommended for agent type)
            project_id: Optional project identifier for scoping
            storage: Where to store the token
            force: Force regenerate token even if exists
            interaction_mode: How the agent interacts (mcp_direct, http_service, etc.)
            declared_capabilities: Capabilities this agent will use
            allowed_mcp_servers: MCP servers this agent can access (for mcp_direct/hybrid)
            mode_config: Additional mode-specific configuration

        Returns:
            Bootstrap result with agent info and status

        Environment gate
        -----------------
        Every local-agent profile under this service (Claude Code,
        Cursor, Windsurf, VS Code, generic) mints an
        ``is_platform_agent=True`` row in the admin ecosystem with broad
        permission categories and (typically) ``allowed_mcp_servers=["*"]``.
        That threat model assumes a controlled dev/local box. Refuse in
        prod here at the funnel — PR #344 added the same gate at the
        ``bootstrap_local_coding_agent`` wrapper but the other agent
        types (cursor/windsurf/vscode/generic) call this method
        directly without going through that wrapper. Lifting the gate
        here covers every type uniformly. Defense-in-depth: the HTTP
        routers that thinly wrap these are also unmounted in prod
        (runtime/api.py); the bootstrap funnel makes the policy
        contractual regardless of caller (CLI, Celery task, MCP tool,
        direct Python).

        Per the platform's ``feedback_no_operator_env_knobs.md``: no
        override env var. The gate uses ``get_current_environment()``
        which derives from ``LABORFORGE_ENV`` via the canonical
        classification table.
        """
        try:
            from modules.mcp_environment_profiles import get_current_environment

            env = get_current_environment()
            if env == "prod":
                logger.warning(
                    "[LOCAL_AGENT_REG] bootstrap refused in environment=%s "
                    "for agent_type=%s. This profile is dev-only; "
                    "production external-agent integrations go through "
                    "ExternalAgentAccess rows with explicit MCP server lists.",
                    env, getattr(self, "agent_type", "unknown"),
                )
                return {
                    "success": False,
                    "error": "local agent bootstrap disabled in prod environment",
                    "environment": env,
                    "agent_type": getattr(self.agent_type, "value", str(getattr(self, "agent_type", "unknown"))),
                    "remediation": (
                        "Local agent profiles are dev/local-only by design. For "
                        "a production external-agent integration, create an "
                        "ExternalAgentAccess row with explicit allowed_mcp_servers."
                    ),
                }

            admin_eco = self.get_admin_ecosystem()
            if not admin_eco:
                return {
                    "success": False,
                    "error": "Admin ecosystem not found. Run database seeding first.",
                }

            # Use recommended categories if not specified
            if categories is None:
                categories = self.config.recommended_categories

            # Validate categories
            invalid_cats = set(categories) - set(PERMISSION_CATEGORIES.keys())
            if invalid_cats:
                return {
                    "success": False,
                    "error": f"Invalid categories: {invalid_cats}. Valid: {list(PERMISSION_CATEGORIES.keys())}",
                }

            # Set default interaction mode from config if not provided
            if interaction_mode is None:
                interaction_mode = self.config.default_interaction_mode

            # Validate interaction mode
            valid_modes = [m.value for m in InteractionMode]
            if interaction_mode not in valid_modes:
                return {
                    "success": False,
                    "error": f"Invalid interaction_mode: {interaction_mode}. Valid: {valid_modes}",
                }

            # Set default declared capabilities from config if not provided
            if declared_capabilities is None:
                declared_capabilities = self.config.default_declared_capabilities.copy()

            # Validate declared capabilities against the interaction mode
            valid_caps, invalid_caps = validate_capabilities(interaction_mode, declared_capabilities)
            if invalid_caps:
                logger.warning(
                    f"Some capabilities not supported for mode {interaction_mode}: {invalid_caps}. "
                    f"Using only valid capabilities: {valid_caps}"
                )
                declared_capabilities = valid_caps

            # Set default allowed MCP servers from config if not provided
            if allowed_mcp_servers is None:
                allowed_mcp_servers = self.config.default_allowed_mcp_servers.copy()

            # MCP servers only relevant for mcp_direct and hybrid modes
            if interaction_mode not in [InteractionMode.MCP_DIRECT.value, InteractionMode.HYBRID.value]:
                if allowed_mcp_servers:
                    logger.warning(
                        f"allowed_mcp_servers ignored for mode {interaction_mode} "
                        f"(only applicable to mcp_direct and hybrid modes)"
                    )
                    allowed_mcp_servers = []

            # Generate slug
            slug = self.generate_agent_slug(project_id)

            # Check for existing registration
            existing_agent = self.find_existing_agent(slug)

            if existing_agent and not force:
                # Check if we have a valid token
                token_info = self.verify_stored_token()
                if token_info and token_info.get("valid"):
                    existing_access = (
                        self.db.query(ExternalAgentAccess)
                        .filter(ExternalAgentAccess.agent_id == existing_agent.id)
                        .first()
                    )
                    self._sync_runtime_limits(existing_agent, existing_access)
                    return {
                        "success": True,
                        "action": "existing",
                        "agent": {
                            "id": existing_agent.id,
                            "slug": existing_agent.slug,
                            "name": existing_agent.name,
                        },
                        "token_valid": True,
                        "categories": token_info.get("categories", []),
                        "storage": token_info.get("storage"),
                    }

            # Create or update agent
            if existing_agent:
                agent = existing_agent
                agent.name = self.config.display_name
                agent.public_description = self.config.description
                agent_created = False
            else:
                agent = Agent(
                    name=self.config.display_name,
                    slug=slug,
                    ecosystem_id=admin_eco.id,
                    public_description=self.config.description,
                    provider="external",
                    enabled=True,
                    is_platform_agent=True,
                    settings={
                        "agent_type": self.agent_type.value,
                        "registered_via": "local_bootstrap",
                        "registered_at": datetime.now(timezone.utc).isoformat(),
                        "project_id": project_id,
                    },
                    capabilities=self.config.default_capabilities,
                )
                self.db.add(agent)
                agent_created = True

            self.db.commit()
            self.db.refresh(agent)

            # Trigger consent workflow for newly created local agents
            if agent_created:
                try:
                    from modules.services.agent_lifecycle_service import (
                        AgentLifecycleService,
                        CreationPathway,
                    )
                    lifecycle_service = AgentLifecycleService(self.db)
                    lifecycle_service.on_agent_created(
                        agent=agent,
                        creation_pathway=CreationPathway.AGENT_REGISTRATION,
                    )
                except Exception as consent_err:
                    logger.warning(f"Consent workflow error: {consent_err}")

            # Create/update access token
            from modules.providers.external_agents.tool_gateway import generate_access_token

            existing_access = (
                self.db.query(ExternalAgentAccess)
                .filter(ExternalAgentAccess.agent_id == agent.id)
                .first()
            )

            raw_token, token_hash = generate_access_token()

            if existing_access:
                existing_access.access_token = token_hash
                existing_access.allowed_tool_categories = categories
                existing_access.updated_at = datetime.now(timezone.utc)
                existing_access.enabled = True
                # Update mode-aware fields
                existing_access.interaction_mode = interaction_mode
                existing_access.declared_capabilities = declared_capabilities
                existing_access.allowed_mcp_servers = allowed_mcp_servers
                existing_access.tool_policy = self.config.default_tool_policy or {}
                existing_access.mode_config = mode_config or {}
                access = existing_access
                token_created = True  # Always true since we're regenerating
            else:
                access = ExternalAgentAccess(
                    agent_id=agent.id,
                    access_token=token_hash,
                    callback_base_url=get_api_base_url(),
                    allowed_tool_categories=categories,
                    requests_per_minute=60,  # Reasonable default
                    requests_per_hour=1000,
                    enabled=True,
                    # Mode-aware fields
                    interaction_mode=interaction_mode,
                    declared_capabilities=declared_capabilities,
                    allowed_mcp_servers=allowed_mcp_servers,
                    tool_policy=self.config.default_tool_policy or {},
                    mode_config=mode_config or {},
                )
                self.db.add(access)
                token_created = True

            self.db.commit()
            self.db.refresh(access)
            self._sync_runtime_limits(agent, access)
            self.db.refresh(access)

            # Save token
            self.save_token(
                token=raw_token,
                agent_id=agent.id,
                agent_slug=agent.slug,
                storage=storage,
                project_id=project_id,
                metadata={
                    "categories": categories,
                    "agent_type": self.agent_type.value,
                },
            )

            logger.info(
                f"Local agent registered: type={self.agent_type.value}, "
                f"slug={agent.slug}, categories={categories}, "
                f"mode={interaction_mode}, capabilities={len(declared_capabilities)}"
            )

            return {
                "success": True,
                "action": "created" if agent_created else "updated",
                "agent": {
                    "id": agent.id,
                    "slug": agent.slug,
                    "name": agent.name,
                    "ecosystem_id": admin_eco.id,
                },
                "access": {
                    "categories": categories,
                    "rate_limits": {
                        "rpm": access.requests_per_minute,
                        "rph": access.requests_per_hour,
                    },
                    "token_created": token_created,
                    # Mode-aware info
                    "interaction_mode": interaction_mode,
                    "declared_capabilities": declared_capabilities,
                    "allowed_mcp_servers": allowed_mcp_servers,
                    "supported_capabilities": get_supported_capabilities(interaction_mode),
                },
                "storage": storage.value,
                "security_note": (
                    "Token saved. For better security, consider using environment "
                    "variables instead of file storage."
                    if storage in (CredentialStorage.PROJECT_FILE, CredentialStorage.GLOBAL_FILE)
                    else None
                ),
            }

        except Exception as e:
            logger.error(f"Local agent bootstrap failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }

    def get_status(self) -> Dict[str, Any]:
        """
        Get current registration status.

        Returns:
            Status dict with agent and access info
        """
        # Try to find agent with various possible slugs
        possible_slugs = [
            self.generate_agent_slug(),
            self.generate_agent_slug(project_id="default"),
            f"{self.config.slug_prefix}-developer",  # Legacy
        ]

        agent = None
        for slug in possible_slugs:
            agent = self.find_existing_agent(slug)
            if agent:
                break

        if not agent:
            return {
                "registered": False,
                "agent_type": self.agent_type.value,
                "message": f"No {self.config.display_name} agent registered. Run bootstrap to register.",
            }

        # Check access
        access = (
            self.db.query(ExternalAgentAccess)
            .filter(ExternalAgentAccess.agent_id == agent.id)
            .first()
        )

        # Verify stored token
        token_info = self.verify_stored_token()

        return {
            "registered": True,
            "agent_type": self.agent_type.value,
            "agent": {
                "id": agent.id,
                "slug": agent.slug,
                "name": agent.name,
                "enabled": agent.enabled,
                "ecosystem_id": agent.ecosystem_id,
            },
            "access": {
                "exists": access is not None,
                "enabled": access.enabled if access else False,
                "categories": access.allowed_tool_categories if access else [],
                "total_requests": access.total_requests if access else 0,
                "last_request_at": (
                    access.last_request_at.isoformat()
                    if access and access.last_request_at else None
                ),
                # Mode-aware info
                "interaction_mode": access.interaction_mode if access else None,
                "declared_capabilities": access.declared_capabilities if access else [],
                "allowed_mcp_servers": access.allowed_mcp_servers if access else [],
            },
            "token": {
                "stored": token_info is not None,
                "valid": token_info.get("valid", False) if token_info else False,
                "storage": token_info.get("storage") if token_info else None,
            },
        }


# Convenience functions for common agent types

def bootstrap_local_agent(
    db: Session,
    agent_type: AgentType = AgentType.GENERIC,
    categories: Optional[List[str]] = None,
    project_root: Optional[Path] = None,
    force: bool = False,
    interaction_mode: Optional[str] = None,
    declared_capabilities: Optional[List[str]] = None,
    allowed_mcp_servers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Bootstrap a local coding agent registration with mode-aware capabilities.

    Args:
        db: Database session
        agent_type: Type of coding agent
        categories: Permission categories
        project_root: Optional project root for per-project scoping
        force: Force regeneration
        interaction_mode: How agent interacts (mcp_direct, http_service, etc.)
        declared_capabilities: Capabilities this agent will use
        allowed_mcp_servers: MCP servers this agent can access

    Returns:
        Bootstrap result
    """
    service = LocalAgentRegistrationService(
        db=db,
        project_root=project_root,
        agent_type=agent_type,
    )
    return service.bootstrap(
        categories=categories,
        force=force,
        interaction_mode=interaction_mode,
        declared_capabilities=declared_capabilities,
        allowed_mcp_servers=allowed_mcp_servers,
    )


def get_local_agent_status(
    db: Session,
    agent_type: AgentType = AgentType.GENERIC,
    project_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Get local agent registration status.

    Args:
        db: Database session
        agent_type: Type of coding agent
        project_root: Optional project root

    Returns:
        Status dict
    """
    service = LocalAgentRegistrationService(
        db=db,
        project_root=project_root,
        agent_type=agent_type,
    )
    return service.get_status()


def get_local_agent_token(
    agent_type: AgentType = AgentType.GENERIC,
    project_root: Optional[Path] = None,
) -> Optional[str]:
    """
    Get stored local agent access token.

    This is used by MCP servers and clients to authenticate API calls.
    Does not require database access - reads from local storage only.

    Args:
        agent_type: Type of coding agent
        project_root: Optional project root

    Returns:
        Access token if available
    """
    # Create minimal service just for token loading
    class MinimalService:
        def __init__(self):
            self.project_root = Path(project_root) if project_root else None
            self.agent_type = agent_type

    service = MinimalService()

    # Check environment variable first
    env_name = get_env_token_name(agent_type)
    env_token = os.getenv(env_name)
    if env_token:
        return env_token

    generic_env = os.getenv("LABORFORGE_LOCAL_AGENT_TOKEN")
    if generic_env:
        return generic_env

    # Check project file
    if service.project_root:
        project_config = get_project_config_path(service.project_root)
        if project_config.exists():
            try:
                with open(project_config) as f:
                    config = json.load(f)
                    return config.get("access_token")
            except Exception:
                pass

    # Check global file
    global_config = get_global_config_path()
    if global_config.exists():
        try:
            with open(global_config) as f:
                config = json.load(f)
                return config.get("access_token")
        except Exception:
            pass

    return None
