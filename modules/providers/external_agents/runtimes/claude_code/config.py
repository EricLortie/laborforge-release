"""
Claude Code Runtime Configuration

Handles configuration loading and validation for Claude Code integration.
"""

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class ClaudeCodeConfig:
    """Configuration for Claude Code runtime."""

    # Connection settings
    gateway_url: str = "http://claude-code:8090"
    timeout_seconds: int = 600
    max_turns: int = 25

    # Authentication
    api_key: Optional[str] = None

    # Git configuration
    git_user_name: str = "Claude Code Agent"
    git_user_email: str = "claude-agent@laborforge.io"

    # Workspace - defaults to /app (the LaborForge codebase)
    workspace_path: str = "/app"
    workspace_mount: Optional[str] = None

    # Tool restrictions
    allowed_tools: List[str] = field(default_factory=lambda: [
        "Read", "Write", "Edit", "Bash", "Glob", "Grep",
        "WebSearch", "WebFetch", "Task", "TodoWrite"
    ])

    # Network settings
    allow_network: bool = True
    allowed_domains: List[str] = field(default_factory=lambda: [
        "github.com", "gitlab.com", "bitbucket.org",
        "pypi.org", "npmjs.com", "registry.npmjs.org",
        "api.anthropic.com"
    ])

    # Agent configuration
    agent_name: str = "Claude Code Developer"
    agent_description: str = "Senior developer and DevOps engineer capable of complex development tasks"

    # Capabilities
    capabilities: List[str] = field(default_factory=lambda: [
        "code_generation", "code_review", "debugging",
        "refactoring", "testing", "git_operations",
        "devops", "documentation", "architecture"
    ])

    # Session settings
    session_timeout_minutes: int = 60
    max_concurrent_sessions: int = 5

    # Retry settings
    max_retries: int = 3
    retry_delay_seconds: float = 1.0

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ClaudeCodeConfig":
        """Create config from dictionary."""
        return cls(
            gateway_url=data.get("gateway_url", cls.gateway_url),
            timeout_seconds=data.get("timeout_seconds", 600),
            max_turns=data.get("max_turns", 25),
            api_key=data.get("api_key"),
            git_user_name=data.get("git_user_name", "Claude Code Agent"),
            git_user_email=data.get("git_user_email", "claude-agent@laborforge.io"),
            workspace_path=data.get("workspace_path", "/workspace"),
            workspace_mount=data.get("workspace_mount"),
            allowed_tools=data.get("allowed_tools", [
                "Read", "Write", "Edit", "Bash", "Glob", "Grep",
                "WebSearch", "WebFetch", "Task", "TodoWrite"
            ]),
            allow_network=data.get("allow_network", True),
            allowed_domains=data.get("allowed_domains", [
                "github.com", "gitlab.com", "bitbucket.org",
                "pypi.org", "npmjs.com", "registry.npmjs.org",
                "api.anthropic.com"
            ]),
            agent_name=data.get("agent_name", "Claude Code Developer"),
            agent_description=data.get("agent_description",
                "Senior developer and DevOps engineer capable of complex development tasks"),
            capabilities=data.get("capabilities", [
                "code_generation", "code_review", "debugging",
                "refactoring", "testing", "git_operations",
                "devops", "documentation", "architecture"
            ]),
            session_timeout_minutes=data.get("session_timeout_minutes", 60),
            max_concurrent_sessions=data.get("max_concurrent_sessions", 5),
            max_retries=data.get("max_retries", 3),
            retry_delay_seconds=data.get("retry_delay_seconds", 1.0),
        )

    @classmethod
    def from_env(cls) -> "ClaudeCodeConfig":
        """Create config from environment variables."""
        return cls(
            gateway_url=os.environ.get("CLAUDE_CODE_GATEWAY_URL", "http://claude-code:8090"),
            timeout_seconds=int(os.environ.get("CLAUDE_CODE_TIMEOUT", "600")),
            max_turns=int(os.environ.get("CLAUDE_CODE_MAX_TURNS", "25")),
            api_key=os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_API_KEY"),
            git_user_name=os.environ.get("CLAUDE_CODE_GIT_USER_NAME", "Claude Code Agent"),
            git_user_email=os.environ.get("CLAUDE_CODE_GIT_USER_EMAIL", "claude-agent@laborforge.io"),
            workspace_path=os.environ.get("CLAUDE_CODE_WORKSPACE", "/workspace"),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary (excluding sensitive data)."""
        return {
            "gateway_url": self.gateway_url,
            "timeout_seconds": self.timeout_seconds,
            "max_turns": self.max_turns,
            "git_user_name": self.git_user_name,
            "git_user_email": self.git_user_email,
            "workspace_path": self.workspace_path,
            "allowed_tools": self.allowed_tools,
            "allow_network": self.allow_network,
            "agent_name": self.agent_name,
            "capabilities": self.capabilities,
            "session_timeout_minutes": self.session_timeout_minutes,
            "max_concurrent_sessions": self.max_concurrent_sessions,
        }


# Global config instance
_config: Optional[ClaudeCodeConfig] = None


def get_claude_code_config() -> ClaudeCodeConfig:
    """Get Claude Code configuration (singleton)."""
    global _config

    if _config is None:
        # Try to load from config file first
        config_paths = [
            Path("/app/config/claude_code.json"),
            Path("config/claude_code.json"),
            Path.home() / ".claude" / "laborforge_config.json",
        ]

        for config_path in config_paths:
            if config_path.exists():
                try:
                    with open(config_path) as f:
                        data = json.load(f)
                    _config = ClaudeCodeConfig.from_dict(data)
                    logger.info(f"Loaded Claude Code config from {config_path}")
                    return _config
                except Exception as e:
                    logger.warning(f"Failed to load config from {config_path}: {e}")

        # Fall back to environment variables
        _config = ClaudeCodeConfig.from_env()
        logger.info("Loaded Claude Code config from environment")

    return _config


def reset_config():
    """Reset config (for testing)."""
    global _config
    _config = None
