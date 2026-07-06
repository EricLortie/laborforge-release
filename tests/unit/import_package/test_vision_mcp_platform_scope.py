"""Pin the regression: the `vision` MCP server package must declare
``scope: platform`` in BOTH its ``manifest.json`` AND ``server.yaml``,
and the package reader must surface platform-scope to the seeder.

The bug
-------
The vision package shipped with a scope mismatch:

  - ``manifest.json``: ``"scope": "ecosystem"``
  - ``server.yaml``:   ``scope: platform``

``MCPServerPackageReader.get_install_config()`` writes
``config["scope"] = self.manifest.scope`` (see reader.py:1707), so the
manifest wins. The resulting ``MCPServerDefinition.scope = "ecosystem"``
contradicts the platform-shared image-analysis runtime that the
``mcp-vision`` container actually exposes.

Downstream blast radius:

  - The job-install validator (``is_server_configured``) is invoked by
    jobs that declare ``required_mcp_servers: vision`` with the
    *platform* contract; the lookup mismatches the ``ecosystem`` row
    and the install is rejected with "tenant activation is not
    configured".
  - The seeder's tenancy inference (``_infer_classification``) for an
    ``ecosystem``-scoped definition with no shared_runtime_endpoint
    in ``mcp_connection`` (vision currently exposes only the
    compose-managed url through the env profile) routes through the
    tenant-runtime branch instead of the shared one — neither path
    creates the single platform-wide instance the runtime actually
    needs.

Observed live on the 2026-05-23 reset:
  - 0 ``vision`` instances in ``mcp_server_instances``
  - Every job declaring ``vision`` blocked at install time
  - ``mcp-vision`` container running healthy (the only physical runtime
    is platform-shared, exactly matching ``scope=platform``)

The fix
-------
Set ``"scope": "platform"`` in ``imports/packages/mcp_servers/vision/manifest.json``
so the reader surfaces platform-scope to the seeder, the tenancy profile
resolves to ``shared_runtime=True``, and ``_seed_mcp_by_definition``
creates exactly one platform-wide instance with ``ecosystem_id=None``.

This module pins the manifest, the server.yaml, AND the reader output
so a future package edit can't silently break any of them in isolation.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from modules.import_package.reader import MCPServerPackageReader
from modules.mcp.tenancy import build_tenancy_metadata_from_config

VISION_PKG = Path("/app/imports/packages/mcp_servers/vision")


@pytest.fixture
def vision_pkg() -> MCPServerPackageReader:
    """Real package on disk — the live regression case."""
    return MCPServerPackageReader(VISION_PKG)


def test_vision_manifest_declares_platform_scope():
    """The manifest is the source of truth for the reader (see
    reader.py:1707). It MUST say platform."""
    manifest = json.loads((VISION_PKG / "manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("scope") == "platform", (
        f"vision/manifest.json must declare scope='platform'; got {manifest.get('scope')!r}. "
        "The reader merges manifest.scope onto the install config — if this is "
        "'ecosystem', the seeded MCPServerDefinition.scope will mismatch the "
        "platform-shared `mcp-vision` runtime and downstream job-install "
        "validation will reject every job that requires vision."
    )


def test_vision_server_yaml_declares_platform_scope():
    """server.yaml must agree with manifest.json. The reader prefers
    manifest, but a divergent server.yaml is a future-bug magnet."""
    server_yaml = yaml.safe_load((VISION_PKG / "server.yaml").read_text(encoding="utf-8"))
    assert server_yaml.get("scope") == "platform", (
        f"vision/server.yaml must declare scope: platform; got {server_yaml.get('scope')!r}. "
        "Keeping manifest.json and server.yaml in sync prevents drift if the "
        "reader's source-of-truth ever changes."
    )


def test_vision_install_config_resolves_to_platform_scope(vision_pkg):
    """The reader's install-config output is what the seeder consumes.
    Pin platform-scope at the exact integration boundary."""
    config = vision_pkg.get_install_config()
    assert config.get("scope") == "platform"


def test_vision_tenancy_classifies_as_shared_runtime(vision_pkg):
    """The seeder branches on ``tenancy_profile.shared_runtime`` —
    platform-scope vision MUST land in the shared_runtime branch so
    ``_seed_mcp_by_definition`` creates one instance with
    ``ecosystem_id=None`` rather than fanning out per-ecosystem rows."""
    config = vision_pkg.get_install_config()
    cap_meta = build_tenancy_metadata_from_config(config)
    tenancy = cap_meta.get("tenancy") or {}
    assert tenancy.get("shared_runtime") is True, (
        f"vision tenancy.shared_runtime must be True for the seeder's "
        f"shared-runtime branch to fire; got {tenancy!r}. Without this, "
        "no `vision-mcp-server` instance is created and every job that "
        "declares the vision MCP gets blocked at install time."
    )


def test_vision_is_in_local_and_prod_environment_profiles():
    """The env-profile gate decides whether the seeder is invoked for
    vision at all. Pin that both LOCAL and PROD profiles include vision —
    without this, even a correctly-scoped definition never seeds an
    instance."""
    from modules.mcp_environment_profiles import LOCAL_SERVERS, PROD_SERVERS

    assert "vision" in LOCAL_SERVERS, (
        "vision must be in LOCAL_SERVERS so local-dev resets seed the "
        "platform instance for image-analysis-capable jobs to install."
    )
    assert "vision" in PROD_SERVERS, (
        "vision must be in PROD_SERVERS so production seeds the "
        "platform instance for image-analysis-capable jobs."
    )
