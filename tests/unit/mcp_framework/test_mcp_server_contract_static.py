from pathlib import Path

import pytest


# Real server modules (the historical "mcp_server/<name>_server.py" paths in this
# guardrail never existed — the servers live under modules/mcp_servers/<name>/server.py).
MIGRATED_MCP_SERVERS = [
    "modules/mcp_servers/content/server.py",
    "modules/mcp_servers/communication/server.py",
    "modules/mcp_servers/workflow/server.py",
    "modules/mcp_servers/vector/server.py",
    "modules/mcp_servers/analytics/server.py",
    "modules/mcp_servers/admin/server.py",
]


@pytest.mark.unit
@pytest.mark.mcp
def test_migrated_mcp_servers_do_not_return_json_string_dumps():
    """
    Guardrail: migrated MCP servers should not *return* json.dumps(...) strings.
    They should return dict payloads and let the MCP wrapper decide formatting.

    Checks the precise anti-pattern (``return json.dumps(``) rather than any
    ``json.dumps(`` — incidental serialization of a content field to a string
    is legitimate and not what this guards against.
    """
    root = Path(".")
    for rel in MIGRATED_MCP_SERVERS:
        p = root / rel
        assert p.exists(), f"Missing file: {rel}"
        content = p.read_text(encoding="utf-8")
        assert "return json.dumps(" not in content, f"{rel} returns a json.dumps(...) string"


@pytest.mark.unit
@pytest.mark.mcp
def test_migrated_mcp_servers_do_not_mint_fallback_internal_jwts():
    """
    Guardrail: migrated MCP servers should not call generate_internal_jwt inside tools.
    Authorization should be forwarded from MCP context (set by MCPClientManager).
    """
    root = Path(".")
    for rel in MIGRATED_MCP_SERVERS:
        p = root / rel
        assert p.exists(), f"Missing file: {rel}"
        content = p.read_text(encoding="utf-8")
        assert "generate_internal_jwt(" not in content, f"{rel} still mints internal JWTs"
