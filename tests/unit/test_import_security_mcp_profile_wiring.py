"""Source-pin regression for the import_security MCP wiring.

Pre-launch the package was disabled in two places at once:

1. ``imports/packages/mcp_servers/import-security/server.yaml`` declared
   ``enabled: false``. The flag is mirrored into
   ``capability_metadata.seed_enabled`` by ``build_tenancy_metadata_from_config``,
   and ``_definition_seed_enabled`` short-circuits ``_seed_mcp_by_definition``
   when it's false — no ``mcp_server_instances`` row is ever created.

2. ``modules/mcp_environment_profiles.py`` did not list ``import_security``
   in any ``*_SERVERS`` set. Even with the YAML re-enabled, the env profile
   gate inside ``get_platform_servers_for_environment`` filters it out at
   seed time. (Same trap that lets a healthy-looking definition exist in the
   DB with zero instances downstream — see
   ``test_seed_stdio_mcp_profile_gate.py`` for the symmetric case.)

The job package ``imports/packages/jobs/import-security-reviewer/job.yaml``
declares ``import_security`` as a required platform MCP definition, so
missing instances surface as ``jobs.installs.blocked`` at every reset
until both gates open.

These checks read the source files directly (no DB, no fixtures) so they
run under ``pytest --noconftest`` and fail at the point of regression
rather than at integration time.
"""

from __future__ import annotations

from pathlib import Path

import yaml


# Resolve the repo root from this test file's location:
#   <repo>/tests/unit/test_import_security_mcp_profile_wiring.py
_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROFILE_FILE = _REPO_ROOT / "modules" / "mcp_environment_profiles.py"
_PACKAGE_YAML = (
    _REPO_ROOT
    / "imports"
    / "packages"
    / "mcp_servers"
    / "import-security"
    / "server.yaml"
)
_JOB_YAML = (
    _REPO_ROOT
    / "imports"
    / "packages"
    / "jobs"
    / "import-security-reviewer"
    / "job.yaml"
)


def test_package_yaml_declares_enabled_true():
    """The top-level ``enabled`` flag must be truthy.

    ``modules/mcp/tenancy.py`` reads this as ``config.get("enabled", True)``
    and stores it as ``capability_metadata.seed_enabled``. If it's false,
    ``_seed_mcp_by_definition`` skips the definition and no instance row is
    written — Guard's approval/rejection flows then have no MCP surface.
    """
    assert _PACKAGE_YAML.exists(), f"Missing package YAML: {_PACKAGE_YAML}"
    config = yaml.safe_load(_PACKAGE_YAML.read_text(encoding="utf-8"))

    assert config.get("name") == "import_security", (
        "Package name must stay 'import_security' — it's the join key used "
        "by the import-security-reviewer job's mcp_requirements and by the "
        "env profile set membership check."
    )
    # ``enabled`` defaults to True when omitted (per
    # MCPServerEntry.enabled in modules/import_package/models.py); both
    # 'true' and absence are acceptable, 'false' is not.
    enabled = config.get("enabled", True)
    assert enabled is True, (
        "import-security must declare enabled: true (or omit the field) so "
        "build_tenancy_metadata_from_config writes seed_enabled=true. With "
        "enabled: false, the package-approval/rejection tools never get a "
        "live MCP instance."
    )


def test_env_profile_includes_import_security_for_dev_and_local():
    """``import_security`` must be in DEV_SERVERS so the profile gate lets
    the seeder create an instance row.

    LOCAL_SERVERS inherits from DEV_SERVERS via set union, so checking DEV
    transitively covers both dev and local workstation deploys — the two
    environments where the ``mcp-import-security`` compose service exists
    today (docker/docker-compose.dev.yml).
    """
    # Import after path setup so this test stays runnable with --noconftest
    # and doesn't trigger conftest.py side effects.
    from modules.mcp_environment_profiles import (
        DEV_SERVERS,
        LOCAL_SERVERS,
    )

    assert "import_security" in DEV_SERVERS, (
        "import_security missing from DEV_SERVERS — Guard's package-review "
        "workflow needs a seeded MCP instance, and the env profile gate is "
        "what lets seed_mcp_instances create one. Compose service exists at "
        "docker/docker-compose.dev.yml::mcp-import-security."
    )
    # LOCAL inherits DEV by set union; this assertion makes that contract
    # explicit so a future refactor that breaks the inheritance fails here.
    assert "import_security" in LOCAL_SERVERS, (
        "import_security missing from LOCAL_SERVERS — should inherit from "
        "DEV_SERVERS via set union. If this fails check the LOCAL_SERVERS "
        "definition still does `LOCAL_SERVERS = DEV_SERVERS | {...}`."
    )


def test_env_profile_excludes_import_security_from_prod_until_compose_ships():
    """``import_security`` must stay out of PROD_SERVERS until the prod
    compose file ships an ``mcp-import-security`` service.

    Adding it to PROD now would have the seeder write an
    ``mcp_server_instances`` row pointing at ``mcp-import-security:8080``
    which resolves to nothing in prod, mirroring the playwright/browser
    failure mode the existing DEV_SERVERS comment block warns about. When
    a prod service is added, drop this test along with adding the server
    to PROD_SERVERS.
    """
    from modules.mcp_environment_profiles import PROD_SERVERS

    assert "import_security" not in PROD_SERVERS, (
        "import_security in PROD_SERVERS without a corresponding "
        "mcp-import-security service in docker/docker-compose.yml — this "
        "creates a stranded instance row that points at a non-existent "
        "container, the exact failure mode the playwright/browser comments "
        "in DEV_SERVERS document."
    )


def test_reviewer_job_still_requires_import_security():
    """The job package's mcp_requirements must still name ``import_security``
    so the wiring fix actually unblocks the install.

    If someone renames the MCP server but doesn't update the job, the env
    profile addition alone won't unblock anything; this pin catches that
    drift.
    """
    assert _JOB_YAML.exists(), f"Missing job YAML: {_JOB_YAML}"
    job = yaml.safe_load(_JOB_YAML.read_text(encoding="utf-8"))

    requirements = (job.get("mcp_requirements") or {}).get("requirements") or []
    required_names = {
        req.get("definitionName")
        for req in requirements
        if req.get("required") is True
    }
    assert "import_security" in required_names, (
        "import-security-reviewer job no longer requires 'import_security' — "
        "either the rename needs to land in env profile + package YAML, or "
        "this pin should be retired."
    )
