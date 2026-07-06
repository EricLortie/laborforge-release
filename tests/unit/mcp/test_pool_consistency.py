"""Consistency pins for the pooled MCP topology.

Three artifacts must agree for a pooled server to work, and nothing else
enforces it:

1. The pool's compose service lists its members in ``MCP_SERVERS``.
2. Each member package's ``server.yaml`` ``mcp_connection.url`` points at the
   pool host with the member's mount path (``http://<pool>:8080/<member>/mcp/``).
3. Each member name resolves in the entrypoint's ``SERVER_MAP`` (else the pool
   refuses to boot, by design).

A drift in any direction strands seeded instances at unreachable URLs — the
exact failure class the per-container registry tests exist for, extended to
pools. SERVER_MAP is read via ``ast`` so this test imports no server modules.

Also pins host-port uniqueness across the dev compose — two services
publishing the same 127.0.0.1 port fail ``compose up`` only at runtime.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import yaml


def _repo_root() -> Path:
    env = os.getenv("LABORFORGE_REPO_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3]


def _load_compose() -> dict:
    path = _repo_root() / "docker" / "docker-compose.dev.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _server_map_keys() -> set[str]:
    """Parse SERVER_MAP keys out of the entrypoint without importing it."""
    path = (
        _repo_root()
        / "modules"
        / "mcp_servers"
        / "_framework"
        / "mcp_entrypoint.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SERVER_MAP":
                    return {
                        ast.literal_eval(k)
                        for k in node.value.keys  # type: ignore[union-attr]
                        if isinstance(k, ast.Constant)
                    }
    raise AssertionError("SERVER_MAP assignment not found in mcp_entrypoint.py")


def _pools(compose: dict) -> dict[str, list[str]]:
    """Pool service name -> member list, from MCP_SERVERS env entries."""
    pools: dict[str, list[str]] = {}
    for name, svc in compose.get("services", {}).items():
        env = svc.get("environment") or {}
        if isinstance(env, list):
            env = dict(item.split("=", 1) for item in env if "=" in item)
        raw = env.get("MCP_SERVERS")
        if raw:
            pools[name] = [t.strip() for t in str(raw).split(",") if t.strip()]
    return pools


def _package_pool_urls() -> dict[str, tuple[str, str]]:
    """package dir name -> (pool service, mount segment) for every package
    whose server.yaml URL targets a pooled host (mcp-pool-*)."""
    out: dict[str, tuple[str, str]] = {}
    pkg_root = _repo_root() / "imports" / "packages" / "mcp_servers"
    pattern = re.compile(r"http://(mcp-pool-[a-z0-9-]+):8080/([a-z0-9_-]+)/mcp/?")
    for pkg_dir in sorted(pkg_root.iterdir()):
        server_yaml = pkg_dir / "server.yaml"
        if not server_yaml.is_file():
            continue
        match = pattern.search(server_yaml.read_text(encoding="utf-8"))
        if match:
            out[pkg_dir.name] = (match.group(1), match.group(2))
    return out


def test_pool_members_resolve_in_server_map():
    compose = _load_compose()
    keys = _server_map_keys()
    pools = _pools(compose)
    assert pools, "no pooled MCP services found in dev compose"
    for pool, members in pools.items():
        unknown = [m for m in members if m not in keys]
        assert not unknown, (
            f"{pool} lists members not in SERVER_MAP: {unknown} — "
            "the pool would refuse to boot"
        )


def test_pooled_package_urls_match_compose_membership():
    compose = _load_compose()
    pools = _pools(compose)
    for pkg, (pool, segment) in _package_pool_urls().items():
        assert pool in pools, (
            f"package {pkg} points at pool {pool!r} which is not a compose service"
        )
        assert segment in pools[pool], (
            f"package {pkg} mounts at /{segment} but {pool}'s MCP_SERVERS "
            f"({pools[pool]}) does not include it — seeded instance would 404"
        )


def test_compose_membership_has_backing_packages():
    """Reverse direction: every MCP_SERVERS member is claimed by some package
    URL, so a member can't silently run without a seedable instance."""
    pools = _pools(_load_compose())
    claimed: dict[str, set[str]] = {}
    for _pkg, (pool, segment) in _package_pool_urls().items():
        claimed.setdefault(pool, set()).add(segment)
    for pool, members in pools.items():
        missing = [m for m in members if m not in claimed.get(pool, set())]
        assert not missing, (
            f"{pool} runs members with no package URL pointing at them: {missing}"
        )


def test_dev_compose_host_ports_unique():
    compose = _load_compose()
    seen: dict[str, str] = {}
    for name, svc in compose.get("services", {}).items():
        for entry in svc.get("ports") or []:
            match = re.match(r"(?:127\.0\.0\.1:)?(\d+):\d+", str(entry))
            if not match:
                continue
            port = match.group(1)
            assert port not in seen, (
                f"host port {port} published by both {seen[port]} and {name}"
            )
            seen[port] = name
