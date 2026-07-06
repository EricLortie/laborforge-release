from unittest.mock import MagicMock

from modules.services.local_coding_agent_registration_service import (
    LOCAL_CODING_AGENT_DEFAULT_ALLOWED_MCP_SERVERS,
    LocalCodingAgentRegistrationService,
)
from modules.services.local_agent_registration_service import (
    AGENT_TYPE_CONFIGS,
    AgentType,
    LocalAgentRegistrationService,
    PERMISSION_CATEGORIES,
)


def test_local_coding_agent_bootstrap_uses_generic_profile(monkeypatch):
    captured = {}

    def _fake_bootstrap(self, **kwargs):
        captured["display_name"] = self.config.display_name
        captured["slug_prefix"] = self.config.slug_prefix
        captured["kwargs"] = kwargs
        return {
            "success": True,
            "agent": {
                "id": 1,
                "slug": "local-coding-agent-test",
                "name": self.config.display_name,
            },
            "access": {"token_created": True},
        }

    monkeypatch.setattr(LocalAgentRegistrationService, "bootstrap", _fake_bootstrap)

    service = LocalCodingAgentRegistrationService(db=MagicMock())
    result = service.bootstrap()

    assert captured["display_name"] == "Local Coding Agent"
    assert captured["slug_prefix"] == "local-coding-agent"
    assert set(captured["kwargs"]["categories"]) == set(PERMISSION_CATEGORIES.keys())
    assert captured["kwargs"]["allowed_mcp_servers"] == LOCAL_CODING_AGENT_DEFAULT_ALLOWED_MCP_SERVERS
    assert result["admin_access"] is True
    assert "Local Coding Agent" in result["note"]


def test_local_coding_agent_type_config_exposes_platform_maintenance_allowlist():
    config = AGENT_TYPE_CONFIGS[AgentType.CLAUDE_CODE]

    assert config.display_name == "Local Coding Agent"
    assert config.slug_prefix == "local-coding-agent"
    assert config.default_allowed_mcp_servers, "Local Coding Agent must have at least one allowed MCP server"
    assert "platform-debug" in config.default_allowed_mcp_servers
    assert "search" in config.default_allowed_mcp_servers
    assert "memory" in config.default_allowed_mcp_servers
    assert set(config.recommended_categories) == set(PERMISSION_CATEGORIES.keys())
