"""Pin the regression: MCPServerPackageReader.get_install_config() must
populate capability_metadata.secret_details with the manifest's
structured required_secrets so downstream seeders can resolve values.

The bug
-------
`get_install_config` set ``config['required_secrets']`` to
``self.manifest.required_secrets`` (a list of structured dicts like
``[{'key': 'LIMINAL_AUTH_SECRET', 'env_var': ..., 'acquisition_method':
'generate'}]``) but never populated ``config['capability_metadata']
['secret_details']`` with the same data.

Downstream, ``modules/seed_mcp_instances.py:_seed_external_docker_mcp_instances``
reads ``capability_metadata.get('secret_details', [])`` — empty — and
the inner loop in ``_resolve_external_secrets`` never runs. The
instance's ``secrets`` JSONB is written as ``{}``. The install
validator's ``is_server_configured`` filter then can't find the
required secret in any of its 6 lookup locations and rejects the
install with "tenant activation is not configured".

Observed live on the 2026-05-23 reset: liminal-game polygone install
blocked, despite both Liminal container being healthy AND the JWT
auth contract working end-to-end against the same instance (PR #406's
smoke verified this). The install-time check just couldn't see the
secret because of this mirror gap.

The fix
-------
`get_install_config` now also writes ``capability_metadata.secret_details``
to mirror the structured form, plus ``capability_metadata.package_id``
which downstream uses for ecosystem_secrets namespacing. Uses
``setdefault`` so it doesn't clobber any prior population.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.import_package.reader import MCPServerPackageReader


@pytest.fixture
def liminal_game_pkg() -> MCPServerPackageReader:
    """Real package on disk — the live regression case."""
    return MCPServerPackageReader(
        Path("/app/imports/packages/mcp_servers/liminal-game")
    )


def test_get_install_config_mirrors_secret_details(liminal_game_pkg):
    """The load-bearing assertion: structured secrets are in both
    required_secrets (for the definition's column) AND
    capability_metadata.secret_details (for downstream secret
    resolution)."""
    config = liminal_game_pkg.get_install_config()

    rs = config.get("required_secrets")
    assert isinstance(rs, list) and rs, "required_secrets should be present and non-empty"

    cap_meta = config.get("capability_metadata") or {}
    sd = cap_meta.get("secret_details")
    assert sd == rs, (
        "capability_metadata.secret_details must mirror required_secrets so "
        "_seed_external_docker_mcp_instances can resolve values"
    )


def test_get_install_config_populates_package_id_for_namespacing(liminal_game_pkg):
    """package_id is used as the ecosystem_secrets namespace by
    _resolve_external_secrets. Without it the namespace falls back to
    the server name, which usually works but is the wrong layer to
    rely on accidentally."""
    config = liminal_game_pkg.get_install_config()
    cap_meta = config.get("capability_metadata") or {}
    assert cap_meta.get("package_id") == "liminal-game"


def test_get_install_config_does_not_clobber_existing_secret_details(tmp_path):
    """Defensive: if a package's server.yaml already wrote
    secret_details under capability_metadata for some reason, the new
    code uses setdefault so the prior value wins. Pinning this so a
    future package can override the manifest mirror if needed without
    a surprise regression."""
    pkg_dir = tmp_path / "fake-pkg"
    pkg_dir.mkdir()

    # Minimal manifest.json (matches the real package manifest shape)
    (pkg_dir / "manifest.json").write_text(json.dumps({
        "format_version": "1.0",
        "package_id": "fake-pkg",
        "package_type": "mcp_server",
        "description": "Test fixture package",
        "server_display_name": "Test Fixture",
        "name": "fake-pkg",
        "server_name": "fake-pkg",
        "display_name": "Fake Pkg",
        "version": "0.1.0",
        "scope": "ecosystem",
        "is_internal": False,
        "is_official": False,
        "provides_capabilities": [],
        "required_secrets": [
            {"key": "FAKE_KEY", "env_var": "FAKE_KEY", "acquisition_method": "environment"}
        ],
    }))

    # server.yaml that pre-populates capability_metadata.secret_details
    # with a different shape — the reader should NOT overwrite it.
    (pkg_dir / "server.yaml").write_text(
        "display_name: Fake Pkg\n"
        "transport_type: sse\n"
        "scope: ecosystem\n"
        "is_internal: false\n"
        "capability_metadata:\n"
        "  secret_details:\n"
        "    - key: CUSTOM_OVERRIDE\n"
        "      env_var: CUSTOM_OVERRIDE\n"
    )

    reader = MCPServerPackageReader(pkg_dir)
    cfg = reader.get_install_config()
    sd = (cfg.get("capability_metadata") or {}).get("secret_details")
    # The pre-existing secret_details from server.yaml must win
    assert isinstance(sd, list) and sd
    assert sd[0].get("key") == "CUSTOM_OVERRIDE", (
        "server.yaml's secret_details should not be clobbered by the mirror "
        f"from manifest.json; got {sd}"
    )


def test_get_install_config_handles_empty_required_secrets(tmp_path):
    """No required_secrets → no secret_details added (don't write an
    empty list and falsely satisfy downstream checks that look for
    the key's presence)."""
    pkg_dir = tmp_path / "no-secrets-pkg"
    pkg_dir.mkdir()
    (pkg_dir / "manifest.json").write_text(json.dumps({
        "format_version": "1.0",
        "package_id": "no-secrets-pkg",
        "package_type": "mcp_server",
        "description": "Test fixture package",
        "server_display_name": "Test Fixture",
        "name": "no-secrets-pkg",
        "server_name": "no-secrets-pkg",
        "display_name": "No Secrets",
        "version": "0.1.0",
        "scope": "ecosystem",
        "is_internal": True,
        "is_official": False,
        "provides_capabilities": [],
        "required_secrets": [],
    }))
    (pkg_dir / "server.yaml").write_text("display_name: NoSecrets\n")

    reader = MCPServerPackageReader(pkg_dir)
    cfg = reader.get_install_config()
    cap_meta = cfg.get("capability_metadata") or {}
    # secret_details should be absent (not an empty list), so downstream
    # iterators treat it as "no secrets to resolve" rather than "empty
    # set to validate against".
    assert "secret_details" not in cap_meta
