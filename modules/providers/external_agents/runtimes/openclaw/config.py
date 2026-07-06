"""
OpenClaw Configuration Generator

Generates openclaw.json configuration file based on LaborForge settings,
API keys, and agent definitions.

The generated config includes:
- LLM provider settings (using LaborForge's API keys)
- Agent definitions (from agents.yaml with provider=openclaw)
- Sandbox settings
- LaborForge platform integration (MCP tools, memory, RAG access)
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class OpenClawConfigGenerator:
    """
    Generates OpenClaw configuration from LaborForge settings.

    Configuration is written to the OpenClaw config volume and
    used by the OpenClaw container on startup.
    """

    def __init__(
        self,
        db: Optional[Session] = None,
        config_path: Optional[str] = None,
    ):
        """
        Initialize the config generator.

        Args:
            db: Database session for reading agent/provider configs
            config_path: Path to write config (default: /app/data/openclaw)
        """
        self.db = db
        self.config_path = Path(config_path or "/app/data/openclaw")

    def generate_config(
        self,
        api_keys: Optional[Dict[str, str]] = None,
        agents: Optional[List[Dict[str, Any]]] = None,
        settings: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Generate OpenClaw configuration.

        Args:
            api_keys: LLM provider API keys
            agents: Agent definitions to include
            settings: Additional settings overrides

        Returns:
            Complete openclaw.json configuration
        """
        config = {
            # Environment variables (API keys)
            "env": self._generate_env_config(api_keys),

            # Model provider settings
            "models": self._generate_model_config(api_keys),

            # Agent definitions
            "agents": self._generate_agents_config(agents),

            # Sandbox settings
            "sandbox": self._generate_sandbox_config(settings),

            # LaborForge integration
            "laborforge": self._generate_laborforge_config(settings, agents),

            # Gateway settings
            "gateway": {
                "host": "0.0.0.0",
                "port": 18789,
                "bridge": {
                    "enabled": True,
                    "port": 18790,
                },
            },

            # Logging
            "logging": {
                "level": os.getenv("OPENCLAW_LOG_LEVEL", "info"),
                "format": "json",
            },
        }

        return config

    def _generate_env_config(
        self,
        api_keys: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Generate environment variable configuration."""
        from modules.utils.api_base_url import get_api_base_url

        api_keys = api_keys or {}

        return {
            "shellEnv": {
                "enabled": True,
                "timeoutMs": 15000,
            },
            "vars": {
                # API keys from LaborForge
                "ANTHROPIC_API_KEY": api_keys.get("anthropic", os.getenv("ANTHROPIC_API_KEY", "")),
                "OPENAI_API_KEY": api_keys.get("openai", os.getenv("OPENAI_API_KEY", "")),
                "OPENROUTER_API_KEY": api_keys.get("openrouter", os.getenv("OPENROUTER_API_KEY", "")),
                "GOOGLE_API_KEY": api_keys.get("google", os.getenv("GOOGLE_API_KEY", "")),
                # LaborForge integration
                "LABORFORGE_API_URL": get_api_base_url(),
                "LABORFORGE_INTERNAL_TOKEN": os.getenv("INTERNAL_SERVICE_JWT_SECRET", ""),
            },
        }

    def _generate_model_config(
        self,
        api_keys: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Generate model provider configuration."""
        api_keys = api_keys or {}

        providers = {}

        # Add providers based on available API keys
        if api_keys.get("anthropic") or os.getenv("ANTHROPIC_API_KEY"):
            providers["anthropic"] = {
                "enabled": True,
                "apiKey": "${ANTHROPIC_API_KEY}",
            }

        if api_keys.get("openai") or os.getenv("OPENAI_API_KEY"):
            providers["openai"] = {
                "enabled": True,
                "apiKey": "${OPENAI_API_KEY}",
            }

        if api_keys.get("openrouter") or os.getenv("OPENROUTER_API_KEY"):
            providers["openrouter"] = {
                "enabled": True,
                "apiKey": "${OPENROUTER_API_KEY}",
            }

        if api_keys.get("google") or os.getenv("GOOGLE_API_KEY"):
            providers["google"] = {
                "enabled": True,
                "apiKey": "${GOOGLE_API_KEY}",
            }

        return {
            "providers": providers,
            "defaults": {
                "primary": os.getenv("OPENCLAW_DEFAULT_MODEL", "openrouter/google/gemini-2.5-flash"),
                "fallbacks": ["openrouter/google/gemini-2.5-flash-lite"],
            },
        }

    def _generate_agents_config(
        self,
        agents: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Generate agents configuration."""
        agent_list = []

        # Default main agent
        main_agent = {
            "id": "main",
            "default": True,
            "name": "LaborForge Assistant",
            "workspace": "/data/agents/main",
            "model": os.getenv("OPENCLAW_DEFAULT_MODEL", "openrouter/google/gemini-2.5-flash"),
            "identity": {
                "name": "Molty",
                "emoji": "🦞",
            },
            "sandbox": {
                "mode": "all",
                "scope": "agent",
            },
            "tools": {
                "allow": ["read", "write", "edit", "sessions_list", "sessions_history"],
                "deny": ["gateway", "exec", "browser"],
            },
        }
        agent_list.append(main_agent)

        # Add custom agents from LaborForge
        if agents:
            for agent in agents:
                agent_config = self._translate_laborforge_agent(agent)
                if agent_config:
                    agent_list.append(agent_config)

        return {
            "list": agent_list,
            "defaults": {
                "workspace": "/data/agents",
                "sandbox": {
                    "mode": os.getenv("OPENCLAW_SANDBOX_MODE", "all"),
                    "network": os.getenv("OPENCLAW_SANDBOX_NETWORK", "none"),
                    "memoryLimit": os.getenv("OPENCLAW_SANDBOX_MEMORY_LIMIT", "512m"),
                    "cpuLimit": os.getenv("OPENCLAW_SANDBOX_CPU_LIMIT", "0.5"),
                },
                "tools": {
                    "allow": ["read", "write", "edit", "sessions_list", "sessions_history"],
                    "deny": ["gateway", "exec", "browser"],
                },
            },
        }

    def _translate_laborforge_agent(
        self,
        agent: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Translate a LaborForge agent definition to OpenClaw format.

        Args:
            agent: LaborForge agent definition

        Returns:
            OpenClaw agent config or None if not translatable
        """
        slug = agent.get("slug")
        if not slug:
            return None

        # Build OpenClaw agent config
        config = {
            "id": slug,
            "name": agent.get("name", slug),
            "workspace": f"/data/agents/{slug}",
        }

        # Model
        if agent.get("model"):
            config["model"] = agent["model"]

        # Identity from persona
        if agent.get("persona"):
            config["identity"] = {
                "name": agent.get("name", slug),
            }

        # Instructions become system prompt
        if agent.get("instructions"):
            config["systemPrompt"] = agent["instructions"]

        # Tool permissions
        tools = agent.get("tools", [])
        if tools:
            # Map LaborForge tool permissions to OpenClaw
            allow = []
            deny = []

            for tool in tools:
                tool_name = tool if isinstance(tool, str) else tool.get("name", "")
                if tool_name.startswith("openclaw:"):
                    # OpenClaw-specific tool
                    allow.append(tool_name.replace("openclaw:", ""))
                elif tool_name in ["browser", "exec", "gateway"]:
                    # Potentially dangerous - check if explicitly allowed
                    if agent.get("elevated_capabilities"):
                        allow.append(tool_name)
                    else:
                        deny.append(tool_name)

            if allow or deny:
                config["tools"] = {}
                if allow:
                    config["tools"]["allow"] = allow
                if deny:
                    config["tools"]["deny"] = deny

        # Sandbox settings from agent capabilities
        capabilities = agent.get("capabilities", {})
        if capabilities.get("browser_automation"):
            config["sandbox"] = {"mode": "all", "scope": "agent"}
            if "tools" not in config:
                config["tools"] = {}
            config["tools"]["allow"] = config["tools"].get("allow", []) + ["browser"]

        return config

    def _generate_sandbox_config(
        self,
        settings: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generate sandbox configuration."""
        settings = settings or {}

        return {
            "enabled": True,
            "default": {
                "mode": settings.get("sandbox_mode", os.getenv("OPENCLAW_SANDBOX_MODE", "all")),
                "scope": settings.get("sandbox_scope", "agent"),
                "network": settings.get("sandbox_network", os.getenv("OPENCLAW_SANDBOX_NETWORK", "none")),
                "memoryLimit": settings.get("memory_limit", os.getenv("OPENCLAW_SANDBOX_MEMORY_LIMIT", "512m")),
                "cpuLimit": settings.get("cpu_limit", os.getenv("OPENCLAW_SANDBOX_CPU_LIMIT", "0.5")),
            },
            "images": {
                "default": "ghcr.io/openclaw/openclaw-sandbox:latest",
                "browser": "ghcr.io/openclaw/openclaw-sandbox-browser:latest",
            },
        }

    def _generate_laborforge_config(
        self,
        settings: Optional[Dict[str, Any]] = None,
        agents: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Generate LaborForge integration configuration.

        This enables OpenClaw agents to access LaborForge capabilities:
        - MCP tools
        - Memory system
        - RAG/content search
        - Agent Invitation Protocol (registration)
        """
        from modules.utils.api_base_url import get_api_base_url

        settings = settings or {}
        lf_access = settings.get("laborforge_access", {})
        api_url = get_api_base_url()

        config = {
            "enabled": True,
            "apiUrl": api_url,
            "authToken": "${LABORFORGE_INTERNAL_TOKEN}",
            "ecosystem": os.getenv("OPENCLAW_LABORFORGE_ECOSYSTEM", "admin"),

            # Platform access settings
            "access": {
                "mcpTools": lf_access.get("mcp_tools", True),
                "memory": lf_access.get("memory", True),
                "rag": lf_access.get("rag", True),
            },

            # Rate limits for LaborForge API calls
            "rateLimits": {
                "requestsPerMinute": lf_access.get("requests_per_minute", 30),
                "toolCallsPerMinute": lf_access.get("tool_calls_per_minute", 60),
            },

            # MCP server connection
            "mcp": {
                "enabled": lf_access.get("mcp_tools", True),
                "serverUrl": os.getenv("MCP_GATEWAY_URL", "http://mcp:3000"),
            },

            # Agent Invitation Protocol
            # Agents can use these to accept invitations and onboard
            "registration": {
                "enabled": True,
                "mcpServerUrl": f"{api_url}/mcp/registration",
                "lookupEndpoint": f"{api_url}/api/agent-invitations/lookup",
                "runtimeEndpoint": f"{api_url}/api/agent-invitations/for-runtime/openclaw",
            },
        }

        # Fetch pending invitations for agents if database session available
        if self.db and agents:
            invitations = self._fetch_pending_invitations(agents)
            if invitations:
                config["pendingInvitations"] = invitations

        return config

    def _fetch_pending_invitations(
        self,
        agents: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Fetch pending invitations for the given agents.

        Args:
            agents: List of agent configs to check for invitations

        Returns:
            List of pending invitation info
        """
        if not self.db:
            return []

        from modules.seed_external_agents import get_pending_invitation_for_agent

        invitations = []
        for agent_config in agents:
            agent_id = agent_config.get("id")
            if not agent_id:
                continue

            invite_info = get_pending_invitation_for_agent(
                db=self.db,
                agent_slug=agent_id,
            )

            if invite_info:
                invitations.append({
                    "agentId": agent_id,
                    **invite_info,
                })

        return invitations

    def write_config(
        self,
        api_keys: Optional[Dict[str, str]] = None,
        agents: Optional[List[Dict[str, Any]]] = None,
        settings: Optional[Dict[str, Any]] = None,
    ) -> Path:
        """
        Generate and write OpenClaw configuration to file.

        Args:
            api_keys: LLM provider API keys
            agents: Agent definitions
            settings: Additional settings

        Returns:
            Path to the written config file
        """
        config = self.generate_config(api_keys, agents, settings)

        # Ensure config directory exists
        self.config_path.mkdir(parents=True, exist_ok=True)

        config_file = self.config_path / "openclaw.json"

        with open(config_file, "w") as f:
            json.dump(config, f, indent=2)

        logger.info(f"[OpenClaw] Config written to {config_file}")
        return config_file

    def load_agents_from_db(self) -> List[Dict[str, Any]]:
        """
        Load OpenClaw-enabled agents from database.

        Queries agents with provider='openclaw' or
        external_agent_provider='openclaw'.
        """
        if not self.db:
            return []

        try:
            from modules.models import Agent

            agents = self.db.query(Agent).filter(
                Agent.is_active == True,
                Agent.enabled == True,
                # Look for agents configured for OpenClaw
                # This could be in provider field or metadata
            ).all()

            result = []
            for agent in agents:
                # Check if this agent should be exposed to OpenClaw
                metadata = agent.metadata or {}
                if (
                    agent.provider == "openclaw" or
                    metadata.get("external_agent_provider") == "openclaw"
                ):
                    result.append({
                        "slug": agent.slug,
                        "name": agent.name,
                        "model": agent.model,
                        "persona": agent.persona,
                        "instructions": agent.instructions,
                        "tools": agent.tools or [],
                        "capabilities": metadata.get("capabilities", {}),
                        "elevated_capabilities": metadata.get("elevated_capabilities", False),
                    })

            return result

        except Exception as e:
            logger.error(f"[OpenClaw] Failed to load agents from DB: {e}")
            return []

    def load_api_keys_from_config(self) -> Dict[str, str]:
        """
        Load API keys from LaborForge's api_keys.yaml.
        """
        try:
            import yaml

            config_path = Path("/app/config/api_keys.yaml")
            if not config_path.exists():
                # Try relative path for local dev
                config_path = Path("config/api_keys.yaml")

            if not config_path.exists():
                logger.warning("[OpenClaw] api_keys.yaml not found")
                return {}

            with open(config_path) as f:
                config = yaml.safe_load(f) or {}

            api_keys = {}

            # Extract API keys from provider configs
            providers = config.get("providers", {})
            for provider_name, provider_config in providers.items():
                if isinstance(provider_config, dict):
                    api_key = provider_config.get("api_key")
                    if api_key and api_key != "placeholder":
                        api_keys[provider_name] = api_key

            return api_keys

        except Exception as e:
            logger.error(f"[OpenClaw] Failed to load API keys: {e}")
            return {}


def generate_openclaw_config(
    db: Optional[Session] = None,
    config_path: Optional[str] = None,
) -> Path:
    """
    Convenience function to generate OpenClaw configuration.

    Args:
        db: Database session
        config_path: Path to write config

    Returns:
        Path to the written config file
    """
    generator = OpenClawConfigGenerator(db, config_path)

    # Load from database and config files
    api_keys = generator.load_api_keys_from_config()
    agents = generator.load_agents_from_db() if db else []

    return generator.write_config(api_keys=api_keys, agents=agents)
