"""
Ecosystem Readiness Validation Service

Validates that an ecosystem is ready for activation after seeding.
This prevents activating ecosystems whose agents cannot actually execute.

Checks performed:
1. Has at least one enabled agent
2. All enabled agents have resolved model configurations
3. Required MCP servers have discovered tools
4. LLM provider is configured and accessible
"""

import logging
from typing import Dict, Any, List, Optional, Set
from dataclasses import dataclass, field
from sqlalchemy.orm import Session
from sqlalchemy import or_

from modules.models import (
    Agent,
    Ecosystem,
    EcosystemVectorProvider,
    FileStorageProvider,
    MCPServerInstance,
    MCPServerDefinition,
    MCPDiscoveredTool,
    DegradationState,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass
class ReadinessCheck:
    """Result of a single readiness check."""
    name: str
    passed: bool
    detail: str
    severity: str = "error"  # "error" blocks activation, "warning" logs but allows


@dataclass
class ReadinessReport:
    """Complete readiness report for an ecosystem."""
    ecosystem_id: int
    ecosystem_slug: str
    ready: bool
    checks: List[ReadinessCheck] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ecosystem_id": self.ecosystem_id,
            "ecosystem_slug": self.ecosystem_slug,
            "ready": self.ready,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "detail": c.detail,
                    "severity": c.severity,
                }
                for c in self.checks
            ],
            "failed_checks": [c.name for c in self.checks if not c.passed and c.severity == "error"],
            "warnings": [c.name for c in self.checks if not c.passed and c.severity == "warning"],
        }


# Mapping from agent capabilities to required MCP servers
CAPABILITY_TO_MCP_SERVERS = {
    "content.read": {"content"},
    "content.search": {"content"},
    "content.create": {"content"},
    "content.analyze": {"content"},
    "content.summarize": {"content"},
    "memory.persist": {"memory"},
    "memory.recall": {"memory"},
    "memory.list": {"memory"},
    "memory.delete": {"memory"},
    "social.post": {"social"},
    "social.message": {"social"},
    "social.react": {"social"},
    "social.discover_agents": {"social"},
    "social.discover_rooms": {"social"},
    "workflow.trigger": {"workflow"},
    "workflow.status": {"workflow"},
    "workflow.create_task": {"workflow"},
    "workflow.list_tasks": {"workflow"},
    "ontology.read": {"ontology"},
    "ontology.search": {"ontology"},
    "ontology.glossary": {"ontology"},
    "admin.diagnostics": {"diagnostics", "admin"},
    "admin.platform_stats": {"admin"},
    "admin.logs": {"admin"},
    "testing.simulate": {"simulation"},
    "testing.validate": {"simulation", "diagnostics"},
}


class EcosystemReadinessValidator:
    """
    Validates that an ecosystem is ready for activation.

    Called AFTER seeding, BEFORE ecosystem activation.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._ecosystem: Optional[Ecosystem] = None

    @property
    def ecosystem(self) -> Optional[Ecosystem]:
        if self._ecosystem is None:
            self._ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()
        return self._ecosystem

    def validate(self, strict: bool = True) -> ReadinessReport:
        """
        Run all readiness checks for an ecosystem.

        Args:
            strict: If True, all checks must pass for ready=True.
                   If False, only "error" severity checks block readiness.

        Returns:
            ReadinessReport with all check results
        """
        if not self.ecosystem:
            return ReadinessReport(
                ecosystem_id=self.ecosystem_id,
                ecosystem_slug="unknown",
                ready=False,
                checks=[
                    ReadinessCheck(
                        name="ecosystem_exists",
                        passed=False,
                        detail=f"Ecosystem {self.ecosystem_id} not found"
                    )
                ]
            )

        checks = [
            self._check_has_enabled_agents(),
            self._check_agent_models_resolved(),
            self._check_llm_provider_configured(),
            self._check_provider_routing_isolated(),
        ]

        # MCP check is a warning, not a blocker
        mcp_check = self._check_required_mcp_instances()
        checks.append(mcp_check)

        # Economy/background model tier availability — warning, not a blocker.
        # Surfaces a missing tier default on reset without disabling the
        # ecosystem (per-job tiering fails closed to the agent's own model).
        checks.append(self._check_model_tiers_configured())

        # Determine overall readiness
        if strict:
            ready = all(c.passed for c in checks)
        else:
            # Only "error" severity blocks readiness
            ready = all(c.passed for c in checks if c.severity == "error")

        report = ReadinessReport(
            ecosystem_id=self.ecosystem_id,
            ecosystem_slug=self.ecosystem.slug,
            ready=ready,
            checks=checks,
        )

        # Log the result
        if ready:
            logger.info(
                f"[READINESS] Ecosystem '{self.ecosystem.slug}' passed all readiness checks"
            )
        else:
            failed = [c.name for c in checks if not c.passed]
            logger.warning(
                f"[READINESS] Ecosystem '{self.ecosystem.slug}' failed readiness checks: {failed}"
            )

        return report

    def _check_has_enabled_agents(self) -> ReadinessCheck:
        """Ecosystem must have at least one enabled agent."""
        count = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        ).count()

        return ReadinessCheck(
            name="has_enabled_agents",
            passed=count > 0,
            detail=f"{count} enabled agent(s)" if count > 0 else "No enabled agents"
        )

    def _check_agent_models_resolved(self) -> ReadinessCheck:
        """All enabled agents must have resolved (non-null) model configs."""
        from modules.providers.unified_model_resolver import get_unified_resolver

        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        ).all()

        if not agents:
            return ReadinessCheck(
                name="agent_models_resolved",
                passed=True,  # Vacuously true if no agents
                detail="No enabled agents to check"
            )

        invalid_agents = []

        for agent in agents:
            # If agent has explicit model and provider, it's valid
            if agent.model and agent.provider:
                continue

            # Otherwise, check that model resolution works
            try:
                resolver = get_unified_resolver()
                resolved = resolver.get_model_for_capability(
                    self.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation",
                )

                if not resolved:
                    invalid_agents.append(f"{agent.slug} (no model resolved)")
            except Exception as e:
                invalid_agents.append(f"{agent.slug} (error: {str(e)[:50]})")

        if invalid_agents:
            return ReadinessCheck(
                name="agent_models_resolved",
                passed=False,
                detail=f"Agents without resolved models: {invalid_agents}"
            )

        return ReadinessCheck(
            name="agent_models_resolved",
            passed=True,
            detail=f"All {len(agents)} agent(s) have resolved models"
        )

    def _check_llm_provider_configured(self) -> ReadinessCheck:
        """At least one LLM provider must be configured for the ecosystem."""
        from modules.cascading_config import CascadingConfigManager

        try:
            config_manager = CascadingConfigManager(self.db)

            # Check if ecosystem or system has model_config for text_generation
            model_config = config_manager.get_default_model_config(
                self.ecosystem_id,
                "text_generation"
            )

            if model_config and model_config.get("model"):
                return ReadinessCheck(
                    name="llm_provider_configured",
                    passed=True,
                    detail=f"Provider: {model_config.get('provider', 'unknown')}, Model: {model_config.get('model')}"
                )

            # Check admin ecosystem as fallback
            admin_config = config_manager.get_default_model_config(
                ADMIN_ECOSYSTEM_ID,
                "text_generation"
            )

            if admin_config and admin_config.get("model"):
                return ReadinessCheck(
                    name="llm_provider_configured",
                    passed=True,
                    detail=f"Inherited from admin - Provider: {admin_config.get('provider', 'unknown')}, Model: {admin_config.get('model')}"
                )

            return ReadinessCheck(
                name="llm_provider_configured",
                passed=False,
                detail="No LLM provider configured for ecosystem or system"
            )

        except Exception as e:
            return ReadinessCheck(
                name="llm_provider_configured",
                passed=False,
                detail=f"Error checking provider: {str(e)[:100]}"
            )

    def _check_model_tiers_configured(self) -> ReadinessCheck:
        """The background/economy model tier should resolve (directly or
        inherited from admin) so per-job tiering can steer work to the cheap
        tier. Non-blocking: absence only means a job requesting the 'background'
        tier fails closed to the agent's own model — see
        ``UnifiedModelResolver.resolve_tier_override``."""
        from modules.cascading_config import CascadingConfigManager

        try:
            cfg = CascadingConfigManager(self.db).get_default_model_config(
                self.ecosystem_id, "background_text_generation"
            )
            if cfg and cfg.get("model"):
                return ReadinessCheck(
                    name="model_tiers_configured",
                    passed=True,
                    detail=f"Economy tier resolves: {cfg.get('provider', '?')}/{cfg.get('model')}",
                )
            return ReadinessCheck(
                name="model_tiers_configured",
                passed=False,
                severity="warning",
                detail=(
                    "No 'background_text_generation' (economy tier) model configured "
                    "for ecosystem or admin; jobs requesting the 'background' tier "
                    "fall back to each agent's own model"
                ),
            )
        except Exception as e:
            return ReadinessCheck(
                name="model_tiers_configured",
                passed=False,
                severity="warning",
                detail=f"Error checking model tiers: {str(e)[:100]}",
            )

    def _check_provider_routing_isolated(self) -> ReadinessCheck:
        """Default storage and vector providers should include explicit isolation metadata."""
        from modules.provider_isolation import get_provider_isolation_profile

        profile = get_provider_isolation_profile(self.ecosystem)
        missing: List[str] = []

        storage_provider = self.db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == self.ecosystem_id,
            FileStorageProvider.is_default == True,  # noqa: E712
            FileStorageProvider.is_active == True,  # noqa: E712
        ).first()
        if not storage_provider:
            missing.append("storage provider")
        else:
            provider_config = storage_provider.provider_config or {}
            if provider_config.get("data_plane") != profile.data_plane:
                missing.append("storage data_plane")
            if provider_config.get("surface_scope") != profile.surface:
                missing.append("storage surface_scope")
            if provider_config.get("storage_prefix") != profile.storage_prefix:
                missing.append("storage storage_prefix")

        vector_provider = self.db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.ecosystem_id == self.ecosystem_id,
            EcosystemVectorProvider.is_default == True,  # noqa: E712
            EcosystemVectorProvider.is_active == True,  # noqa: E712
        ).first()
        if not vector_provider:
            missing.append("vector provider")
        else:
            connection_config = vector_provider.connection_config or {}
            if connection_config.get("data_plane") != profile.data_plane:
                missing.append("vector data_plane")
            if connection_config.get("surface_scope") != profile.surface:
                missing.append("vector surface_scope")
            if connection_config.get("namespace_prefix") != profile.vector_namespace:
                missing.append("vector namespace_prefix")

        if missing:
            return ReadinessCheck(
                name="provider_routing_isolated",
                passed=False,
                detail=f"Missing provider isolation metadata: {', '.join(missing)}",
            )

        return ReadinessCheck(
            name="provider_routing_isolated",
            passed=True,
            detail=f"Storage/vector routing isolated for {profile.data_plane}:{profile.surface}",
        )

    def _check_required_mcp_instances(self) -> ReadinessCheck:
        """
        Required MCP instances should have discovered tools.

        This is a WARNING, not an error - MCP servers may still be starting up.
        """
        # Get all enabled agents' capabilities
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        ).all()

        # Collect required MCP servers from capabilities
        required_servers: Set[str] = set()
        for agent in agents:
            for cap in (agent.capabilities or []):
                if cap in CAPABILITY_TO_MCP_SERVERS:
                    required_servers.update(CAPABILITY_TO_MCP_SERVERS[cap])
                # Handle wildcard capabilities like "memory.*"
                elif cap.endswith(".*"):
                    base_cap = cap[:-2]
                    for full_cap, servers in CAPABILITY_TO_MCP_SERVERS.items():
                        if full_cap.startswith(f"{base_cap}."):
                            required_servers.update(servers)

        if not required_servers:
            return ReadinessCheck(
                name="required_mcp_instances",
                passed=True,
                detail="No MCP servers required by agent capabilities",
                severity="warning"
            )

        # Check which required servers have discovered tools
        missing = []
        for server_name in required_servers:
            # Look for platform-scoped or ecosystem-scoped instance
            instance = self.db.query(MCPServerInstance).join(
                MCPServerDefinition,
                MCPServerInstance.definition_id == MCPServerDefinition.id
            ).filter(
                MCPServerDefinition.name == server_name,
                or_(
                    MCPServerInstance.ecosystem_id == self.ecosystem_id,
                    MCPServerInstance.ecosystem_id == None  # Platform scope
                ),
                MCPServerInstance.enabled == True
            ).first()

            if not instance:
                missing.append(f"{server_name}: not found")
            else:
                # Check if tools exist in discovery table
                tool_count = self.db.query(MCPDiscoveredTool).filter(
                    MCPDiscoveredTool.server_instance_id == instance.id
                ).count()
                if tool_count == 0:
                    missing.append(f"{server_name}: no tools discovered")

        if missing:
            return ReadinessCheck(
                name="required_mcp_instances",
                passed=False,
                detail=f"MCP servers not ready: {missing}",
                severity="warning"  # Warning only - don't block activation
            )

        return ReadinessCheck(
            name="required_mcp_instances",
            passed=True,
            detail=f"All {len(required_servers)} required MCP server(s) have tools",
            severity="warning"
        )


def validate_ecosystem_readiness(db: Session, ecosystem_id: int) -> ReadinessReport:
    """
    Convenience function to validate ecosystem readiness.

    Args:
        db: Database session
        ecosystem_id: Ecosystem to validate

    Returns:
        ReadinessReport
    """
    validator = EcosystemReadinessValidator(db, ecosystem_id)
    return validator.validate()


def validate_all_ecosystems_readiness(db: Session) -> Dict[str, ReadinessReport]:
    """
    Validate readiness for all inactive ecosystems.

    Returns:
        Dict mapping ecosystem slug to ReadinessReport
    """
    results = {}

    ecosystems = db.query(Ecosystem).filter(
        Ecosystem.is_active == False
    ).all()

    for ecosystem in ecosystems:
        validator = EcosystemReadinessValidator(db, ecosystem.id)
        results[ecosystem.slug] = validator.validate()

    return results
