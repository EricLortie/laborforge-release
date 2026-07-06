"""
External Agents Seeder.

Seeds external agent providers and agents from integration packages under
`imports/packages/integrations/`.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.utils.api_base_url import get_api_base_url
from modules.openclaw_gate import is_openclaw_enabled
from modules.providers.external_agents.registry import ExternalAgentRegistry
from modules.providers.external_agents.types import (
    ExternalAgentConfig,
    ExternalAgentProviderType,
)

logger = logging.getLogger(__name__)

# Default package path
INTEGRATIONS_PACKAGE_DIR = Path("imports/packages/integrations")


def _openclaw_seeding_disabled_in_local_dev() -> bool:
    """
    OpenClaw/Molty seeding is OFF by default.

    External agent infrastructure (adapters, runtime client, registry entries)
    stays compiled and available — only the DB seeding of the default
    OpenClaw provider row and Molty agent is gated. Operators who want
    OpenClaw active opt in by setting ENABLE_OPENCLAW_SEEDING=1.

    Force-disable still honored via DISABLE_OPENCLAW_SEEDING=1 (redundant
    with the new default but kept for explicit-config ergonomics).
    """
    if is_openclaw_enabled():
        return False

    # Default: disabled. No environment sniffing — explicit opt-in only.
    return True


def _iter_visible_package_yaml_files(base_dir: Path) -> List[Path]:
    """Recursively list visible YAML files under a package directory."""
    if not base_dir.exists() or not base_dir.is_dir():
        return []

    yaml_files: List[Path] = []
    for path in base_dir.rglob("*"):
        if not path.is_file() or path.suffix not in (".yaml", ".yml"):
            continue
        if path.name == "index.yaml":
            continue

        relative_parts = path.relative_to(base_dir).parts
        if any(part.startswith("_") or part.startswith(".") for part in relative_parts):
            continue

        yaml_files.append(path)

    return sorted(yaml_files)


def seed_external_agents(
    db: Session,
    yaml_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Seed external agent providers and agents from integration packages.

    Args:
        db: Database session
        yaml_path: Unused legacy argument retained for call compatibility

    Returns:
        Dictionary with seeding results
    """
    results = {
        "providers_registered": [],
        "agents_created": 0,
        "agents_updated": 0,
        "agents_skipped": 0,
        "errors": [],
        "packages_loaded": [],
        "providers_skipped": [],
    }

    disable_openclaw = _openclaw_seeding_disabled_in_local_dev()
    if disable_openclaw:
        logger.info("[ExternalAgents] OpenClaw seeding disabled for this environment")

    if INTEGRATIONS_PACKAGE_DIR.exists():
        package_results = _seed_from_packages(db, disable_openclaw=disable_openclaw)
        results["packages_loaded"] = package_results.get("packages_loaded", [])
        results["providers_registered"].extend(package_results.get("providers_registered", []))
        results["providers_skipped"].extend(package_results.get("providers_skipped", []))
        results["agents_created"] += package_results.get("agents_created", 0)
        results["agents_updated"] += package_results.get("agents_updated", 0)
        results["agents_skipped"] += package_results.get("agents_skipped", 0)
        results["errors"].extend(package_results.get("errors", []))

    if not results["providers_registered"] and not results["packages_loaded"]:
        results["status"] = "skipped"
        results["reason"] = "no integration packages found"
    else:
        results["status"] = "success" if not results["errors"] else "partial"

    if results.get("providers_skipped"):
        results["providers_skipped"] = sorted(set(results["providers_skipped"]))

    return results


def _seed_from_packages(db: Session, disable_openclaw: bool = False) -> Dict[str, Any]:
    """
    Seed external agents from integration packages.

    Scans imports/packages/integrations/ for packages with manifest.json.
    """
    results = {
        "packages_loaded": [],
        "providers_registered": [],
        "providers_skipped": [],
        "agents_created": 0,
        "agents_updated": 0,
        "agents_skipped": 0,
        "errors": [],
    }

    if not INTEGRATIONS_PACKAGE_DIR.exists():
        return results

    for pkg_dir in INTEGRATIONS_PACKAGE_DIR.iterdir():
        if not pkg_dir.is_dir():
            continue
        if pkg_dir.name.startswith("_") or pkg_dir.name.startswith("."):
            continue

        manifest_path = pkg_dir / "manifest.json"
        if not manifest_path.exists():
            continue

        try:
            pkg_results = _load_integration_package(db, pkg_dir, disable_openclaw=disable_openclaw)
            results["packages_loaded"].append(pkg_dir.name)
            results["providers_registered"].extend(pkg_results.get("providers_registered", []))
            results["providers_skipped"].extend(pkg_results.get("providers_skipped", []))
            results["agents_created"] += pkg_results.get("agents_created", 0)
            results["agents_updated"] += pkg_results.get("agents_updated", 0)
            results["agents_skipped"] += pkg_results.get("agents_skipped", 0)
            results["errors"].extend(pkg_results.get("errors", []))
        except Exception as e:
            logger.error(f"[ExternalAgents] Failed to load package {pkg_dir.name}: {e}")
            results["errors"].append(f"Package {pkg_dir.name}: {e}")

    return results


def _load_integration_package(db: Session, pkg_dir: Path, disable_openclaw: bool = False) -> Dict[str, Any]:
    """
    Load a single integration package.

    Args:
        db: Database session
        pkg_dir: Path to the package directory

    Returns:
        Dictionary with loading results
    """
    results = {
        "providers_registered": [],
        "providers_skipped": [],
        "agents_created": 0,
        "agents_updated": 0,
        "agents_skipped": 0,
        "errors": [],
    }

    # Load manifest
    manifest_path = pkg_dir / "manifest.json"
    with open(manifest_path) as f:
        manifest = json.load(f)

    package_id = manifest.get("package_id", pkg_dir.name)
    logger.info(f"[ExternalAgents] Loading integration package: {manifest.get('display_name', package_id)}")

    if disable_openclaw and package_id == "openclaw":
        logger.info("[ExternalAgents] Skipping OpenClaw integration package in local dev")
        results["providers_skipped"].append("openclaw")
        return results

    # Load provider config
    provider_path = pkg_dir / "provider.yaml"
    if provider_path.exists():
        with open(provider_path) as f:
            provider_config = yaml.safe_load(f) or {}

        provider_id = provider_config.get("id", package_id)

        if provider_config.get("enabled", True):
            try:
                _register_provider(provider_id, provider_config)
                results["providers_registered"].append(provider_id)
                logger.info(f"[ExternalAgents] Registered provider from package: {provider_id}")
            except Exception as e:
                logger.warning(f"[ExternalAgents] Failed to register provider {provider_id}: {e}")
                results["errors"].append(f"Provider {provider_id}: {e}")

    # Check provider type - external_registered providers don't create Agent records
    # They register via the invitation/registration flow and get ExternalAgentAccess records
    provider_type = provider_config.get("type", "")
    if provider_type == "external_registered":
        logger.info(
            f"[ExternalAgents] Provider '{package_id}' is external_registered - "
            f"agents register via invitation flow, skipping agent creation"
        )
        return results

    # Load agents for providers that create Agent records (openclaw, etc.)
    agents_dir = pkg_dir / "agents"
    if agents_dir.exists() and package_id in results["providers_registered"]:
        agent_config_files = _iter_visible_package_yaml_files(agents_dir)
        for agent_config_path in agent_config_files:
            with open(agent_config_path) as f:
                agent_config = yaml.safe_load(f) or {}

            if not isinstance(agent_config, dict):
                logger.warning(f"[ExternalAgents] Agent config did not parse as an object: {agent_config_path}")
                results["agents_skipped"] += 1
                continue

            if not agent_config.get("enabled", True):
                results["agents_skipped"] += 1
                continue

            # Add laborforge config if not present
            if "laborforge" not in agent_config:
                agent_config["laborforge"] = {"expose": True, "ecosystem": "admin"}

            try:
                agent_results = _seed_openclaw_agents(db, [agent_config], provider_config)
                results["agents_created"] += agent_results.get("created", 0)
                results["agents_updated"] += agent_results.get("updated", 0)
                results["agents_skipped"] += agent_results.get("skipped", 0)
                results["errors"].extend(agent_results.get("errors", []))
            except Exception as e:
                logger.error(f"[ExternalAgents] Failed to seed agent from package: {e}")
                results["errors"].append(str(e))
                results["agents_skipped"] += 1

    return results
def _register_provider(provider_name: str, config: Dict[str, Any]) -> None:
    """
    Register an external agent provider with the registry.

    Args:
        provider_name: Name of the provider (e.g., "openclaw", "elevenlabs")
        config: Provider configuration from YAML
    """
    # Map provider type strings to enum
    type_mapping = {
        "local_runtime": ExternalAgentProviderType.LOCAL_RUNTIME,
        "managed_service": ExternalAgentProviderType.MANAGED_SERVICE,
        "a2a_native": ExternalAgentProviderType.A2A_NATIVE,
        "framework": ExternalAgentProviderType.FRAMEWORK,
    }

    provider_type = type_mapping.get(
        config.get("type", "local_runtime"),
        ExternalAgentProviderType.LOCAL_RUNTIME
    )

    # Build base URL
    base_url = config.get("gateway_url") or config.get("api_base_url")

    # Get interaction mode (new field)
    interaction_mode = config.get("interaction_mode", "http_service")

    # Get capabilities from YAML structure
    capabilities_config = config.get("capabilities", {})
    declared_capabilities = capabilities_config.get("declared", [])
    elevated_capabilities = capabilities_config.get("elevated", [])
    allowed_mcp_servers = capabilities_config.get("allowed_mcp_servers", [])
    tool_policy = capabilities_config.get("tool_policy") or {}
    tool_policy = capabilities_config.get("tool_policy") or {}

    # Get rate limits from defaults
    defaults = config.get("defaults", {})
    laborforge_access = defaults.get("laborforge_access", {})
    rate_limits = laborforge_access.get("rate_limits", {})

    # Create config object with all new fields
    agent_config = ExternalAgentConfig(
        provider_type=provider_type,
        provider_name=provider_name,
        enabled=config.get("enabled", True),
        base_url=base_url,
        timeout_seconds=defaults.get("timeout_seconds", 30),
        interaction_mode=interaction_mode,
        declared_capabilities=declared_capabilities,
        elevated_capabilities=elevated_capabilities,
        allowed_mcp_servers=allowed_mcp_servers,
        requests_per_minute=rate_limits.get("requests_per_minute", 60),
        tool_calls_per_minute=rate_limits.get("tool_calls_per_minute", 120),
        settings=defaults,
        laborforge_access=laborforge_access,
    )

    # Register with the registry
    ExternalAgentRegistry.configure_provider(provider_name, agent_config)

    logger.info(
        f"[ExternalAgents] Registered provider {provider_name}: "
        f"mode={interaction_mode}, capabilities={len(declared_capabilities)}, "
        f"mcp_servers={allowed_mcp_servers}"
    )

    # Import and register the appropriate adapter (if available)
    # Adapters are optional - provider config is registered even without an adapter
    if provider_name == "openclaw":
        from modules.providers.external_agents.adapters.openclaw import OpenClawA2AAdapter
        ExternalAgentRegistry.register_provider("openclaw", OpenClawA2AAdapter)
    elif provider_name == "elevenlabs_convai":
        # ElevenLabs ConvAI adapter not yet implemented
        logger.debug(f"[ExternalAgents] ElevenLabs ConvAI provider registered (adapter pending)")
    elif provider_name == "federation":
        # Federation uses A2A protocol directly, no adapter needed
        logger.debug(f"[ExternalAgents] Federation provider registered (A2A native)")
    elif provider_name == "claude_code":
        # Claude Code uses MCP direct mode
        logger.debug(f"[ExternalAgents] Claude Code provider registered (MCP direct)")


def _seed_openclaw_agents(
    db: Session,
    agents: List[Dict[str, Any]],
    provider_config: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Seed OpenClaw agents into the database.

    Args:
        db: Database session
        agents: List of agent configurations from YAML
        provider_config: OpenClaw provider configuration

    Returns:
        Dictionary with results (created, updated, skipped, errors)
    """
    results = {
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "errors": [],
    }

    # Get the admin ecosystem for seeding
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin_ecosystem:
        results["errors"].append("Admin ecosystem not found")
        return results

    for agent_config in agents:
        try:
            # Get agent identifiers
            agent_id = agent_config.get("id")
            if not agent_id:
                logger.warning("[OpenClaw] Agent missing 'id' field, skipping")
                results["skipped"] += 1
                continue

            # Check if agent should be exposed to LaborForge
            laborforge_config = agent_config.get("laborforge", {})
            if not laborforge_config.get("expose", True):
                logger.debug(f"[OpenClaw] Agent '{agent_id}' not exposed to LaborForge, skipping")
                results["skipped"] += 1
                continue

            # Determine target ecosystem
            target_ecosystem_slug = laborforge_config.get("ecosystem", "admin")
            if target_ecosystem_slug == "admin":
                ecosystem_id = ADMIN_ECOSYSTEM_ID
            else:
                target_eco = db.query(Ecosystem).filter(Ecosystem.slug == target_ecosystem_slug).first()
                if not target_eco:
                    logger.warning(f"[OpenClaw] Ecosystem '{target_ecosystem_slug}' not found, using admin")
                    ecosystem_id = ADMIN_ECOSYSTEM_ID
                else:
                    ecosystem_id = target_eco.id

            # Create slug from agent id
            slug = f"openclaw-{agent_id}"
            name = agent_config.get("name", agent_id.title())

            # Check if agent already exists
            existing = db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == ecosystem_id,
            ).first()

            if existing:
                agent = existing
                results["updated"] += 1
            else:
                agent = Agent(
                    slug=slug,
                    ecosystem_id=ecosystem_id,
                )
                db.add(agent)
                results["created"] += 1

            # Update agent fields
            agent.name = name

            # Fallback configuration for when OpenClaw isn't running
            # This allows specifying a different provider/model for local LLM fallback
            fallback_config = agent_config.get("fallback", laborforge_config.get("fallback", {}))
            fallback_provider = fallback_config.get("provider", "openrouter")
            fallback_model = fallback_config.get("model")

            # If no explicit fallback model, try to derive from agent model
            # But validate it's in correct OpenRouter format if using openrouter provider
            if not fallback_model:
                agent_model = agent_config.get("model", provider_config.get("defaults", {}).get("model", ""))
                if fallback_provider == "openrouter":
                    # OpenRouter models need provider/model format (e.g., anthropic/claude-3-5-sonnet)
                    # If the model doesn't look like an OpenRouter model, do not invent one.
                    if "/" in agent_model and not agent_model.startswith("openrouter/"):
                        fallback_model = agent_model
                    else:
                        logger.warning(
                            f"[OpenClaw] Agent '{agent_id}' model '{agent_model}' may not be valid for "
                            "OpenRouter fallback. Leaving agent model unset so runtime resolution uses "
                            "the configured ecosystem/provider default."
                        )
                else:
                    fallback_model = agent_model

            agent.provider = fallback_provider
            agent.model = fallback_model or None
            agent.persona = agent_config.get("persona", "").strip()
            agent.instructions = agent_config.get("instructions", "").strip()
            agent.is_active = True
            # Respect enabled field from config (default True for backward compatibility)
            agent.enabled = agent_config.get("enabled", True)
            agent.visibility = laborforge_config.get("visibility", "private")
            agent.is_platform_agent = False

            # Build settings with OpenClaw-specific config
            # Note: Agent model uses 'settings' column, not 'metadata'
            identity = agent_config.get("identity", {})
            sandbox = agent_config.get("sandbox", {})
            tools = agent_config.get("tools", {})

            # Merge with existing settings
            # NOTE: Must create a NEW dict to trigger SQLAlchemy change detection on JSON column
            existing_settings = dict(agent.settings or {})
            existing_settings.update({
                "external_agent_provider": "openclaw",
                "openclaw_agent_id": agent_id,
                "openclaw_config": {
                    "identity": {
                        "name": identity.get("name", name),
                        "emoji": identity.get("emoji", "🤖"),
                    },
                    "sandbox": {
                        "mode": sandbox.get("mode", "all"),
                        "scope": sandbox.get("scope", "agent"),
                    },
                    "tools": {
                        "allow": tools.get("allow", []),
                        "deny": tools.get("deny", []),
                    },
                    "elevated_capabilities": laborforge_config.get("elevated_capabilities", False),
                },
                # Fallback configuration for when OpenClaw is unavailable
                "external_fallback_enabled": fallback_config.get("enabled", True),
                "external_fallback_provider": fallback_provider,
                "external_fallback_model": fallback_model,
            })
            agent.settings = existing_settings  # Assign new dict to trigger change detection

            db.flush()
            logger.info(f"[OpenClaw] Seeded agent: {name} ({slug}) -> ecosystem_id={ecosystem_id}")

            # Trigger consent workflow for newly created external agents
            if not existing:
                try:
                    from modules.services.agent_lifecycle_service import (
                        seed_agent_with_consent,
                        CreationPathway,
                    )
                    seed_agent_with_consent(db, agent, creation_pathway=CreationPathway.EXTERNAL_AGENT)
                except Exception as consent_err:
                    logger.warning(f"[OpenClaw] Consent workflow error for {slug}: {consent_err}")

            # Create ExternalAgentAccess for LaborForge callback access
            # This allows the external agent to call back into LaborForge tools
            laborforge_access_config = agent_config.get("laborforge", {})
            provider_defaults = provider_config.get("defaults", {}).get("laborforge_access", {})

            # Merge default laborforge_access with agent-specific config
            effective_access = {**provider_defaults, **laborforge_access_config}

            if effective_access.get("mcp_tools", False) or effective_access.get("memory", False) or effective_access.get("rag", False):
                _create_external_agent_access(
                    db=db,
                    agent=agent,
                    access_config=effective_access,
                    provider_config=provider_config,  # Pass provider config for mode/capabilities
                )

        except Exception as e:
            logger.error(f"[OpenClaw] Failed to seed agent: {e}")
            results["errors"].append(str(e))
            results["skipped"] += 1

    db.commit()
    return results


def _create_external_agent_access(
    db: Session,
    agent: Agent,
    access_config: Dict[str, Any],
    provider_config: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Create or update ExternalAgentAccess for an external agent.

    This allows the agent to call back into LaborForge and execute tools.

    Args:
        db: Database session
        agent: Agent to create access for
        access_config: Access configuration from YAML (laborforge_access section)
        provider_config: Provider configuration for interaction_mode and capabilities
    """
    from modules.providers.external_agents.tool_gateway import create_external_access

    # Build list of allowed tool categories based on access config
    categories = []

    # RAG access -> read category
    if access_config.get("rag", False):
        categories.append("read")

    # Memory access -> read and write categories
    if access_config.get("memory", False):
        if "read" not in categories:
            categories.append("read")
        categories.append("write")

    # MCP tools access -> read, agent categories
    if access_config.get("mcp_tools", False):
        if "read" not in categories:
            categories.append("read")
        categories.append("agent")

    # Workflow access (if specified)
    if access_config.get("workflows", False):
        categories.append("workflow")

    # Admin access (restricted, explicit only)
    if access_config.get("admin", False):
        categories.append("admin")

    if not categories:
        logger.debug(f"[ExternalAgents] No tool access requested for {agent.slug}")
        return

    # Get rate limits from config
    rate_limits = access_config.get("rate_limits", {})
    requests_per_minute = rate_limits.get("requests_per_minute", 30)
    requests_per_hour = rate_limits.get("requests_per_hour", 1000)
    tool_calls_per_minute = rate_limits.get("tool_calls_per_minute", 120)

    # Get interaction mode and capabilities from provider config
    provider_config = provider_config or {}
    interaction_mode = provider_config.get("interaction_mode", "http_service")
    capabilities_config = provider_config.get("capabilities", {})
    declared_capabilities = capabilities_config.get("declared", [])
    elevated_capabilities = capabilities_config.get("elevated", [])
    allowed_mcp_servers = capabilities_config.get("allowed_mcp_servers", [])

    # Determine callback base URL (how external agent reaches LaborForge).
    # For production, set LABORFORGE_API_URL=https://laborforge.io
    callback_base_url = get_api_base_url()

    try:
        access, raw_token = create_external_access(
            db=db,
            agent_id=agent.id,
            categories=categories,
            callback_base_url=callback_base_url,
            requests_per_minute=requests_per_minute,
            requests_per_hour=requests_per_hour,
            # New fields for interaction mode and capabilities
            interaction_mode=interaction_mode,
            declared_capabilities=declared_capabilities,
            elevated_capabilities=elevated_capabilities,
            allowed_mcp_servers=allowed_mcp_servers,
            tool_policy=tool_policy,
            tool_calls_per_minute=tool_calls_per_minute,
        )
        # Note: access.access_token contains the hash, raw_token is the plaintext (only for new records)
        token_preview = raw_token[:20] if raw_token else access.access_token[:20]
        logger.info(
            f"[ExternalAgents] Created/updated external access for {agent.slug}: "
            f"mode={interaction_mode}, categories={categories}, "
            f"capabilities={len(declared_capabilities)} (token: {token_preview}...)"
        )
    except Exception as e:
        logger.warning(f"[ExternalAgents] Failed to create external access for {agent.slug}: {e}")


def check_openclaw_available() -> bool:
    """
    Check if OpenClaw is available and configured.

    Returns:
        True if OpenClaw is installed and responsive
    """
    import os
    from pathlib import Path

    # Check if OpenClaw data directory exists
    data_paths = [
        Path("/app/data/openclaw"),
        Path("data/openclaw"),
    ]

    for path in data_paths:
        if path.exists() and (path / "openclaw.json").exists():
            return True

    # Check environment variable
    if os.getenv("OPENCLAW_GATEWAY_URL"):
        return True

    return False


# ─── Agent Invitation Flow ────────────────────────────────────────────────────

def seed_external_agent_invitations(
    db: Session,
    use_invitation_flow: bool = True,
) -> Dict[str, Any]:
    """
    Seed invitations for external agents instead of directly creating them.

    This implements the Agent Invitation Protocol where:
    1. LaborForge creates PendingAgentInvite records
    2. External agents (like OpenClaw's Molty) connect to Registration MCP Server
    3. Agents accept invitations to complete onboarding

    Args:
        db: Database session
        use_invitation_flow: If True, create invitations. If False, use legacy direct seeding.

    Returns:
        Dictionary with seeding results
    """
    import secrets
    from datetime import datetime, timezone, timedelta
    from modules.models import PendingAgentInvite, Ecosystem, User

    results = {
        "invitations_created": [],
        "invitations_skipped": [],
        "errors": [],
        "status": "success",
    }

    if not use_invitation_flow:
        # Fall back to legacy direct seeding
        return seed_external_agents(db)

    # Get admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin_ecosystem:
        results["errors"].append("Admin ecosystem not found")
        results["status"] = "error"
        return results

    # Get admin user for invitation attribution
    admin_user = db.query(User).filter(User.is_superuser == True).first()

    # Load integration packages to find agents to invite
    if not INTEGRATIONS_PACKAGE_DIR.exists():
        results["status"] = "skipped"
        results["reason"] = "No integrations package directory found"
        return results

    for pkg_dir in INTEGRATIONS_PACKAGE_DIR.iterdir():
        if not pkg_dir.is_dir() or pkg_dir.name.startswith("_"):
            continue

        manifest_path = pkg_dir / "manifest.json"
        if not manifest_path.exists():
            continue

        try:
            with open(manifest_path) as f:
                manifest = json.load(f)

            # Load provider config
            provider_path = pkg_dir / "provider.yaml"
            if not provider_path.exists():
                continue

            with open(provider_path) as f:
                provider_config = yaml.safe_load(f)

            # Get A2A endpoint for the provider
            gateway_url = provider_config.get("gateway_url", "")

            # Get default laborforge access settings
            defaults = provider_config.get("defaults", {})
            laborforge_access = defaults.get("laborforge_access", {})

            # Process agents
            agents_dir = pkg_dir / "agents"
            if not agents_dir.exists():
                continue

            for agent_file in agents_dir.glob("*.yaml"):
                try:
                    with open(agent_file) as f:
                        agent_config = yaml.safe_load(f)

                    if not agent_config:
                        continue

                    # Check if agent should be exposed to LaborForge
                    lf_config = agent_config.get("laborforge", {})
                    if not lf_config.get("expose", False):
                        results["invitations_skipped"].append({
                            "agent": agent_config.get("id", agent_file.stem),
                            "reason": "not exposed to LaborForge",
                        })
                        continue

                    agent_id = agent_config.get("id", agent_file.stem)
                    agent_name = agent_config.get("name", agent_id.title())

                    # Check if invitation already exists
                    existing_invite = (
                        db.query(PendingAgentInvite)
                        .filter(
                            PendingAgentInvite.suggested_name == agent_name,
                            PendingAgentInvite.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        )
                        .first()
                    )

                    if existing_invite:
                        results["invitations_skipped"].append({
                            "agent": agent_id,
                            "reason": f"invitation already exists (status: {existing_invite.status})",
                            "invite_id": existing_invite.id,
                        })
                        continue

                    # Check if agent already registered
                    existing_agent = (
                        db.query(Agent)
                        .filter(
                            Agent.slug == agent_id,
                            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                            Agent.provider == "external",
                        )
                        .first()
                    )

                    if existing_agent:
                        results["invitations_skipped"].append({
                            "agent": agent_id,
                            "reason": "agent already registered",
                            "agent_id": existing_agent.id,
                        })
                        continue

                    # Build tool categories from laborforge_access
                    categories = []
                    if laborforge_access.get("rag", False):
                        categories.append("read")
                    if laborforge_access.get("memory", False):
                        if "read" not in categories:
                            categories.append("read")
                        categories.append("write")
                    if laborforge_access.get("mcp_tools", False):
                        if "read" not in categories:
                            categories.append("read")
                        categories.append("agent")

                    if not categories:
                        categories = ["read", "write", "agent"]  # Default

                    # Get rate limits
                    rate_limits = laborforge_access.get("rate_limits", {})

                    # Build A2A endpoint for this agent
                    agent_endpoint = f"{gateway_url}/a2a/{agent_id}" if gateway_url else None

                    # Mint a fresh registration token. The seed run is the
                    # one and only time the raw token is exposed (we surface
                    # it in ``results["invitations_created"]`` for the seed
                    # report); the database holds only the hash.
                    from modules.security.token_security import generate_registration_token
                    raw_registration_token, registration_token_hash = generate_registration_token()

                    invite = PendingAgentInvite(
                        registration_token_hash=registration_token_hash,
                        agent_endpoint=agent_endpoint,
                        suggested_name=agent_name,
                        ecosystem_id=ADMIN_ECOSYSTEM_ID,
                        invited_by_user_id=admin_user.id if admin_user else None,
                        offered_categories=categories,
                        offered_rate_limits={
                            "rpm": rate_limits.get("requests_per_minute", 30),
                            "rph": rate_limits.get("tool_calls_per_minute", 60) * 60,  # Convert to per hour
                        },
                        expires_at=datetime.now(timezone.utc) + timedelta(days=365),  # Long expiry for seeded invitations
                    )
                    db.add(invite)
                    db.flush()

                    logger.info(
                        f"[ExternalAgents] Created invitation for {agent_name} "
                        f"(token: {raw_registration_token[:20]}...)"
                    )

                    results["invitations_created"].append({
                        "agent": agent_id,
                        "name": agent_name,
                        "invite_id": invite.id,
                        "token": raw_registration_token,
                        "endpoint": agent_endpoint,
                        "categories": categories,
                    })

                except Exception as e:
                    logger.error(f"[ExternalAgents] Failed to create invitation for {agent_file}: {e}")
                    results["errors"].append(f"{agent_file}: {e}")

        except Exception as e:
            logger.error(f"[ExternalAgents] Failed to process package {pkg_dir.name}: {e}")
            results["errors"].append(f"Package {pkg_dir.name}: {e}")

    db.commit()

    if results["errors"]:
        results["status"] = "partial"
    elif not results["invitations_created"]:
        results["status"] = "skipped"

    return results


def get_pending_invitation_for_agent(
    db: Session,
    agent_slug: str,
    ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
) -> Optional[Dict[str, Any]]:
    """
    Get pending invitation info for an external agent.

    Used by OpenClaw or other external runtimes to retrieve invitation
    details for their agents.

    Args:
        db: Database session
        agent_slug: Agent slug/ID (e.g., "molty")
        ecosystem_id: Ecosystem to check (defaults to admin)

    Returns:
        Invitation info dict or None if no pending invitation
    """
    from modules.models import PendingAgentInvite

    # Try matching by suggested_name (case-insensitive)
    invite = (
        db.query(PendingAgentInvite)
        .filter(
            PendingAgentInvite.ecosystem_id == ecosystem_id,
            PendingAgentInvite.status == "pending",
            PendingAgentInvite.suggested_name.ilike(agent_slug),
        )
        .first()
    )

    if not invite:
        # Try exact slug match
        invite = (
            db.query(PendingAgentInvite)
            .filter(
                PendingAgentInvite.ecosystem_id == ecosystem_id,
                PendingAgentInvite.status == "pending",
                PendingAgentInvite.suggested_name.ilike(f"%{agent_slug}%"),
            )
            .first()
        )

    if not invite:
        return None

    base_url = get_api_base_url()

    # Raw token never re-emerges from the database; this lookup confirms an
    # invite exists for ``agent_slug`` but cannot hand out the credential.
    # External runtimes must use the token they received OOB at seed time.
    return {
        "invite_id": invite.id,
        "registration_token": None,
        "mcp_server_url": f"{base_url}/mcp/registration",
        "ecosystem_id": invite.ecosystem_id,
        "suggested_name": invite.suggested_name,
        "offered_categories": invite.offered_categories,
        "offered_rate_limits": invite.offered_rate_limits,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
    }
