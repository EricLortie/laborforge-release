"""Drift guard: every server in `SERVER_MAP` must be in `allowed_hosts`.

The MCP framework's `transport_security` rejects inbound requests whose
HTTP `Host` header isn't in `TRANSPORT_SECURITY.allowed_hosts`. The
api container reaches each MCP container at the docker-compose service
name (e.g. `http://mcp-ecosystem-ui:8080`), so every server that gets
its own container must have both `mcp-<name>` and `mcp-<name>:8080`
entries in the allowed_hosts list.

`SERVER_MAP` (module-level in `mcp_entrypoint`) is the canonical list
of MCP servers. `TRANSPORT_SECURITY.allowed_hosts` is maintained
separately at module load time. The two have drifted before — most
recently `ecosystem-ui` was added to the server map (PR #213) but never
to `allowed_hosts`, so every tool-discovery call to mcp-ecosystem-ui
returned 421 Misdirected Request and the instance landed in error.

This test makes that drift impossible to ship: it fails fast at unit-
test time if `SERVER_MAP` ever names a server whose docker hostname
isn't in `allowed_hosts`.
"""

from __future__ import annotations

import pytest


# Servers in SERVER_MAP that aren't expected to have a container — they
# share an image with another server (alias) or live in an opt-in overlay
# file that doesn't ship by default. Aliases resolve to the same class so
# the canonical name is what gets a container; the alias is just for
# back-compat lookup.
EXPECTED_NO_CONTAINER = {
    # Aliases — same module, same class, same docker container
    "ecosystem_ui",          # alias of ecosystem-ui (underscore → dash)
    "webmcp_gateway",        # legacy name, container is mcp-platform-gateway
    "platform_debug",        # alias of platform-debug
    # Overlay-only servers — not in the default compose graph
    "claude_code",           # only when docker-compose.claude-code.yml is loaded
    # Inline / no-container (legacy registrations kept for compat)
    "browser",               # disabled per modules/mcp_environment_profiles.py
    "playwright",            # not in default dev compose
    # Registered ahead of their container — SERVER_MAP entry exists but no
    # compose service ships yet, no environment profile seeds an instance,
    # and no package points a URL at it. Remove from here (and add the
    # allowed_hosts entries) when the container lands.
    # (docs/plans/INTEGRATION_CREDENTIALS_PLUMBING_PLAN.md)
    "integration-self",
    "integration_self",      # underscore alias, same class
}


def _service_name_for(server_key: str) -> str:
    """Map a SERVER_MAP key to its docker-compose service name.

    Service names use dashes; SERVER_MAP keys may use either. The
    framework canonicalizes both at registration time, so we have to
    match either form against allowed_hosts.
    """
    return "mcp-" + server_key.replace("_", "-")


def test_every_server_in_map_has_allowed_host_entry():
    """`SERVER_MAP` keys ↔ `TRANSPORT_SECURITY.allowed_hosts` must agree."""
    from modules.mcp_servers._framework import mcp_entrypoint

    if not mcp_entrypoint.HAS_TRANSPORT_SECURITY:
        pytest.skip("MCP transport_security not available — drift check N/A")

    keys = set(mcp_entrypoint.SERVER_MAP.keys())
    assert keys, "SERVER_MAP is empty — drift guard has nothing to check"

    allowed = set(mcp_entrypoint.TRANSPORT_SECURITY.allowed_hosts)

    missing = []
    for key in sorted(keys):
        if key in EXPECTED_NO_CONTAINER:
            continue
        service = _service_name_for(key)
        if service not in allowed:
            missing.append(f"  - {key!r}: '{service}' not in allowed_hosts")
        if f"{service}:8080" not in allowed:
            missing.append(f"  - {key!r}: '{service}:8080' not in allowed_hosts")

    if missing:
        pytest.fail(
            "Servers registered in SERVER_MAP but missing from "
            "TRANSPORT_SECURITY.allowed_hosts. Inbound HTTP requests to "
            "these containers will be rejected with 421 Misdirected Request "
            "(FastMCP DNS-rebinding protection). Add the missing entries "
            "to allowed_hosts in modules/mcp_servers/_framework/mcp_entrypoint.py:\n"
            + "\n".join(missing)
        )
