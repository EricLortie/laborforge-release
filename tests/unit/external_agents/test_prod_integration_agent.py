"""Unit tests for the Production Integration Agent.

Covers the parts that need no DB/migration:
  * ExternalAgentAccess.is_ip_allowed (source-IP allowlist logic)
  * _infer_tool_category carve-out (direct agent-collab tools -> "agent")
  * provision_prod_integration_agent guardrails (no wildcard / no admin / TTL)

The full provision -> authenticate -> IP-deny round trip is a DB-backed
integration test (needs the allowed_ip_ranges migration applied).
"""
from unittest.mock import MagicMock

from modules.models import ExternalAgentAccess
from modules.providers.external_agents.tool_gateway import _infer_tool_category
from modules.services.prod_integration_agent_service import (
    DEFAULT_ALLOWED_MCP_SERVERS,
    DEFAULT_CATEGORIES,
    provision_prod_integration_agent,
)


# ─── is_ip_allowed ────────────────────────────────────────────────────────────


def _access(ip_ranges):
    a = ExternalAgentAccess()
    a.allowed_ip_ranges = ip_ranges
    return a


def test_ip_allowlist_empty_is_unrestricted():
    # No allowlist => any IP allowed (dev profile / legacy rows unaffected).
    assert _access(None).is_ip_allowed("203.0.113.7") is True
    assert _access([]).is_ip_allowed("203.0.113.7") is True
    assert _access([]).is_ip_allowed(None) is True


def test_ip_allowlist_exact_match():
    a = _access(["203.0.113.7"])
    assert a.is_ip_allowed("203.0.113.7") is True
    assert a.is_ip_allowed("203.0.113.8") is False


def test_ip_allowlist_cidr_match():
    a = _access(["10.0.0.0/8", "192.168.1.0/24"])
    assert a.is_ip_allowed("10.4.5.6") is True
    assert a.is_ip_allowed("192.168.1.42") is True
    assert a.is_ip_allowed("172.16.0.1") is False


def test_ip_allowlist_fails_closed_on_missing_or_garbage_ip():
    a = _access(["10.0.0.0/8"])
    assert a.is_ip_allowed(None) is False  # configured allowlist + no IP -> deny
    assert a.is_ip_allowed("") is False
    assert a.is_ip_allowed("not-an-ip") is False


def test_ip_allowlist_ipv6():
    a = _access(["2001:db8::/32"])
    assert a.is_ip_allowed("2001:db8::1") is True
    assert a.is_ip_allowed("2001:dead::1") is False


# ─── direct agent-collaboration categorization carve-out ──────────────────────


def test_direct_collab_tools_are_agent_category():
    # These would otherwise match the "send_" write prefix / fall through; the
    # carve-out classifies them as "agent" so a read,agent,workflow credential
    # can connect with platform agents without the broad "write" category.
    assert _infer_tool_category("send_message_to_agent", "collaboration", []) == "agent"
    assert _infer_tool_category("invoke_agent", "collaboration", []) == "agent"
    assert _infer_tool_category("voice_chat_with_agent", "collaboration", []) == "agent"


def test_other_send_tools_still_write():
    # The carve-out is scoped to the enumerated collab primitives; a generic
    # send_* tool must still be a write.
    assert _infer_tool_category("send_email", "communication", []) == "write"


# ─── provision_prod_integration_agent guardrails ──────────────────────────────
# Each guardrail returns before the DB is touched, so a MagicMock db is fine.


def test_provision_rejects_wildcard_servers():
    res = provision_prod_integration_agent(
        MagicMock(), allowed_mcp_servers=["*"]
    )
    assert res["success"] is False
    assert "wildcard" in res["error"]


def test_provision_rejects_admin_category():
    res = provision_prod_integration_agent(
        MagicMock(), categories=["read", "admin"]
    )
    assert res["success"] is False
    assert "admin" in res["error"]


def test_provision_rejects_invalid_category():
    res = provision_prod_integration_agent(
        MagicMock(), categories=["read", "bogus"]
    )
    assert res["success"] is False
    assert "invalid categories" in res["error"]


def test_provision_rejects_nonpositive_ttl():
    res = provision_prod_integration_agent(MagicMock(), ttl_days=0)
    assert res["success"] is False
    assert "ttl_days" in res["error"]


def test_default_scopes_are_least_privilege():
    # Defensive: the defaults must never include admin or a wildcard server.
    assert "admin" not in DEFAULT_CATEGORIES
    assert "write" not in DEFAULT_CATEGORIES
    assert "*" not in DEFAULT_ALLOWED_MCP_SERVERS
    assert "admin" not in DEFAULT_ALLOWED_MCP_SERVERS
