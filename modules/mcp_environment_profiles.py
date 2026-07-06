"""
MCP Server Environment Profiles

Defines which MCP servers should be seeded/started in each environment.
This provides a clean separation between local development and production.

Environments:
- local: Developer workstation with full local software (OBS, DaVinci, etc.)
- dev: Development/staging server (no local software integrations)
- prod: Production server (public-facing, no experimental features)

Usage:
    from modules.mcp_environment_profiles import get_servers_for_environment

    servers = get_servers_for_environment('dev')

Environment-specific overlays (e.g., imports/packages/environments/production/manifest.json)
can define `disabled_mcp_servers` to exclude servers from the profile.
"""

import json
import os
import logging
from pathlib import Path
from typing import Dict, Set, List, Any

logger = logging.getLogger(__name__)


# =============================================================================
# CORE SERVERS - Always seeded in all environments
# =============================================================================
# These are seeded regardless of profile or skip flags. `scratchpad` in
# particular is structurally required: agents rely on it for shared working
# state across virtually every multi-step workflow, so it cannot be opted
# out of via env vars below.
CORE_SERVERS = {
    # Internal platform servers (always needed)
    'admin',
    'content',
    'memory',
    'workflow',
    'social',
    'discovery',
    'collaboration',
    'communication',
    'human_interaction',
    'vector',
    'search',
    'media',
    'calendar',
    'ontology',
    'projects',
    'skills',
    'seo',
    'security',
    'versioning',
    'donations',
    'jobs',
    'org-structure',
    'registration',
    'reports',
    'analytics',
    'diagnostics',
    'platform-debug',
    'mcp_management',
    'external-skills',
    'agent_control',  # Agent orchestration - core platform feature
    'campaigns',      # Campaign/sprint management - multi-phase project coordination
    'scratchpad',     # Multi-agent shared structured working state (outline/citations/decisions/...)
}


# =============================================================================
# SKIP-FLAG ENV VAR MAP - keeps seeder aligned with CLI reset profile
# =============================================================================
# The reset CLI exports these env vars based on its Skip* flags (see
# `cli/internal/tools/lifecycle/reset_options.go`). When set, the matching
# servers are removed from the active set so that what the seeder writes to
# `mcp_server_instances` matches what compose actually starts. Without this,
# you end up with seeded instances pointing at containers that aren't
# running, which surfaces as MCP-server degradation states.
_SKIP_ENV_VAR_TO_SERVERS: Dict[str, Set[str]] = {
    # Browser automation: SkipBrowser → SKIP_BROWSER_AUTOMATION
    "SKIP_BROWSER_AUTOMATION": {"browser", "playwright"},
    # Vision/image analysis: SkipVision → SKIP_VISION_CAPABILITIES
    "SKIP_VISION_CAPABILITIES": {"vision"},
    # ActivityPub federation: SkipFederation → SKIP_FEDERATION
    "SKIP_FEDERATION": {"federation"},
    # Claude Code coding agent: SkipClaudeCode → SKIP_CLAUDE_CODE
    "SKIP_CLAUDE_CODE": {"coding_agent"},
    # Tenant-gated external integration: the `liminal-game` MCP is owned
    # by the `polygone` ecosystem (see liminal-game/manifest.json,
    # target_ecosystems). The CLI exports SKIP_LIMINAL_GAMING=1 when
    # polygone is not in the active seed_contracts.yaml profile so the
    # platform doesn't carry a permanently-degraded MCPServerInstance row
    # pointing at a container the reset never starts. See
    # cli/internal/tools/lifecycle/seed_contract.go for the polygone-in-
    # seed check.
    "SKIP_LIMINAL_GAMING": {"liminal-game"},
}


def _env_flag(name: str) -> bool:
    """Truthy env-var check that matches the CLI's exported values ('1', 'true', 'yes')."""
    raw = os.environ.get(name, "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _servers_excluded_by_env() -> Set[str]:
    """Collect servers excluded by the CLI's reset Skip flags (CORE_SERVERS are not skippable)."""
    excluded: Set[str] = set()
    for env_var, servers in _SKIP_ENV_VAR_TO_SERVERS.items():
        if _env_flag(env_var):
            excluded.update(servers)
    return excluded - CORE_SERVERS


# =============================================================================
# DEV SERVERS - Additional servers for dev/staging environments
# =============================================================================
DEV_SERVERS = CORE_SERVERS | {
    # Infrastructure testing
    'terminal',
    'simulation',

    # UI automation (for testing)
    'ui_control',

    # Platform gateway (cross-ecosystem aggregator, formerly webmcp-gateway)
    'platform-gateway',

    # Entity management (admin operations)
    'entity_management',

    # Federation (container is running in dev)
    'federation',

    # Package import security surface. Guard agent uses the analyzer tools
    # (scan_capabilities, scan_instructions, calculate_risk_score, ...) and
    # the operator-facing approval actions (approve_import, reject_import,
    # get_pending_reviews, ...) to run the package-review workflow. The
    # import-security-reviewer job package declares this MCP as a required
    # platform definition, so without it the job install is blocked at
    # every reset. Container is `mcp-import-security` in
    # docker/docker-compose.dev.yml (no prod compose service yet — keep
    # this out of PROD_SERVERS until the prod compose file ships one,
    # following the same rule as playwright/browser).
    'import_security',

    # Platform tenant UI bridge. CRUDs ui:// HTML/Remote-DOM assets per
    # ecosystem so tenants can ship and author inline UI artifacts without
    # adding any platform code. All ecosystems get an instance; the asset
    # tools enforce ecosystem boundary from request context.
    'ecosystem-ui',

    # Component-composer surface. Validates `[card]…[/card]` shortcode
    # markup so agents declaring `ui.compose` can self-check before
    # emitting. Catalog lives in modules/services/component_shortcodes/
    # and is mirrored in frontend/src/lib/markdown/shortcodeRegistry.ts.
    # Stateless and lightweight — matches ecosystem-ui's pattern (dev
    # first, prod after the compose service is added).
    'ui-compose',

    # Browser automation. The `browser` MCP is a router (sse, runs in
    # the mcp-browser container) that delegates the actual mouse-clicks
    # and form-fills to the `playwright` MCP. The `playwright` MCP is
    # stdio-spawned by the mcp-runtime gateway, which ships chromium +
    # @playwright/mcp pre-installed (see mcp_runtime/Dockerfile). Both
    # are seeded together because each is useless without the other —
    # the router has nothing to delegate to without playwright; the
    # playwright MCP isn't surfaced to agents without the router's
    # session-lifecycle layer.
    #
    # SKIP_BROWSER_AUTOMATION (CLI flag SkipBrowser) excludes both,
    # matching what compose actually starts on a skip-browser reset.
    'browser',
    'playwright',
}


# =============================================================================
# LOCAL SERVERS - Developer workstation with full capabilities
# =============================================================================
LOCAL_SERVERS = DEV_SERVERS | {
    # Vision/image analysis (requires ML models)
    'vision',

    # VM provisioning (Docker-in-Docker)
    'vm_provisioning',

    # External tenant integration: The Liminal game platform (POLYGONE).
    # Reference Level-1 external integration. Seeded by default for
    # graceful degradation — if the container is down the instance just
    # stays in `external` status and tool calls degrade gracefully.
    #
    # The CLI auto-activates the docker `gaming` compose profile (and
    # starts the `liminal-mcp` container) when the active seed_contracts
    # profile includes `polygone` — see
    # cli/internal/tools/lifecycle/seed_contract.go and the
    # MCPCategoryGaming branch of shouldIncludeMCPServer. If polygone is
    # NOT in the seed (e.g. `lf reset --profile minimal`, or
    # SEED_ECOSYSTEM_SLUGS excludes it), the CLI exports
    # SKIP_LIMINAL_GAMING=1 and `liminal-game` is dropped from this set
    # via _SKIP_ENV_VAR_TO_SERVERS above — no permanently-degraded row.
    'liminal-game',

    # NOTE: computer_control disabled until WebSocket connection management
    # is fixed. Code preserved in mcp_servers/computer_control/ and cli/internal/cli/control.go
    # Re-enable by uncommenting when ready:
    # 'computer_control',

    # Browser automation (browser, playwright) is inherited from DEV_SERVERS;
    # the runtime gateway image bundles chromium so spawning works out of
    # the box on local. No additional local-only config needed.
}


# =============================================================================
# PROD SERVERS - Production (conservative, stable servers only)
# =============================================================================
# Note:
# - privileged workstation-only servers stay out of prod/dev by profile
# - the `mcp-runtime` gateway is infrastructure, not a seeded MCP server definition
PROD_SERVERS = CORE_SERVERS | {
    # UI control for automated testing
    'ui_control',

    # Platform gateway for cross-ecosystem aggregation (formerly webmcp-gateway)
    'platform-gateway',

    # Vision for image analysis (if configured)
    'vision',

    # Federation for cross-instance communication
    'federation',

    # Entity management for admin
    'entity_management',

    # Component-composer surface. Validates `[card]…[/card]` shortcode
    # markup so agents declaring `ui.compose` can self-check before
    # emitting. Stateless and lightweight (no tenant data, no secrets,
    # two tools). Served in prod by the `mcp-pool-platform` container
    # (the signed package URL points at the pool), matching the dev pilot.
    'ui-compose',
}


# =============================================================================
# USER-SCOPED SERVERS - Only seeded when configured in api_keys.yaml
# These run on user's local machine, not in Docker
# =============================================================================
USER_SCOPED_SERVERS = {
    'obs-studio',
    'davinci-resolve',
    'unity-mcp',
}


# =============================================================================
# DISABLED BY DEFAULT - Require explicit API keys or configuration
# =============================================================================
CREDENTIAL_GATED_SERVERS = {
    'browserbase',  # Requires BROWSERBASE_API_KEY
    'firecrawl',    # Requires FIRECRAWL_API_KEY
}


PRIVILEGED_DEV_ONLY_SERVERS = {
    'terminal',
    'vm_provisioning',
    'coding_agent',
}


# =============================================================================
# DOCKER-PROFILE-GATED SERVERS - Run as separate containers behind named
# Docker compose profiles (e.g. "gaming"). Listed here for documentation /
# discoverability; whether they're seeded in a given environment is decided
# in each environment profile above.
#
# `liminal-game` is seeded in LOCAL_SERVERS by default so the platform
# always has the instance row when its owning tenant (polygone) is in the
# seed — graceful degradation via instance.status='external' handles the
# case where the gaming compose profile is briefly down. The CLI activates
# the `gaming` compose profile (and starts liminal-mcp) automatically
# when polygone is in the active seed contract; if polygone is excluded
# the CLI exports SKIP_LIMINAL_GAMING=1 which removes liminal-game from
# the seeded set above, so the operator never sees a permanently-degraded
# row pointing at a container the reset deliberately didn't start. See
# cli/internal/tools/lifecycle/seed_contract.go for the polygone check.
# =============================================================================
DOCKER_PROFILE_SERVERS = {
    'liminal-game',  # Auto-activated when polygone is in the active seed profile
}


# =============================================================================
# ADMIN-ONLY SERVERS - Matches the CLI's AdminOnlyMCPServices() set
# =============================================================================
# Used when the CLI runs `lf reset --profile admin_only` and exports
# LABORFORGE_ENV=admin_only. Brings up the platform-admin tier plus the
# federation surface so two admin-only instances can talk to each other.
#
# Must stay in sync with cli/internal/tools/lifecycle/reset_options.go ::
# AdminOnlyMCPServices(). The reconciliation pattern is the same as
# DEV_SERVERS / LOCAL_SERVERS — small set, manually maintained, drift caught
# by the cross-language invariant test
# (cli/internal/tools/lifecycle/mcp_manifest_loader_test.go ::
# TestAdminOnlyProfileProducesCoherentSet).
ADMIN_ONLY_SERVERS = {
    # Platform admin
    'admin',
    'platform-debug',
    'diagnostics',
    'agent_control',
    'versioning',
    'mcp_management',
    'entity_management',
    'registration',

    # Federation (the point of admin-only)
    'federation',
    'platform-gateway',

    # Core memory + content surfaces
    'memory',
    'content',
    'workflow',
    'vector',
    'search',
    'skills',
    'scratchpad',
    'jobs',

    # Human-loop + comms
    'human_interaction',
    'communication',

    # Tenant UI bridges (lightweight, no tenant data)
    'ecosystem-ui',
    'ui-compose',

    # Pool atomicity: versioning + ui-compose live in the mcp-pool-platform
    # pooled container together with seo/donations/simulation. The pool is the
    # atomic STARTABLE unit, so an environment that needs any member starts
    # (and therefore should seed) all of them — they're light, stateless
    # platform servers.
    'seo',
    'donations',
    'simulation',
}


# =============================================================================
# ENVIRONMENT PROFILES
# =============================================================================
ENVIRONMENT_PROFILES = {
    'local': LOCAL_SERVERS,
    'dev': DEV_SERVERS,
    'prod': PROD_SERVERS,
    'minimal': CORE_SERVERS,
    'admin_only': ADMIN_ONLY_SERVERS,
}

# Map environment names to their manifest directories
ENVIRONMENT_MANIFEST_DIRS = {
    'prod': 'production',
    'production': 'production',
    'dev': 'development',
    'development': 'development',
    'local': 'local',
}


def get_current_environment() -> str:
    """
    Resolve the MCP environment profile name ('local', 'dev', 'prod',
    'minimal', 'admin_only').

    Precedence:
    1. An explicit ``LABORFORGE_ENV`` is honored (with the common-variation
       mapping below). This is how the dev compose (``LABORFORGE_ENV=local``)
       and the CLI reset profiles select their profile.
    2. When ``LABORFORGE_ENV`` is unset/empty, derive from the canonical
       fail-closed environment classifier (``modules.security.environment``):
       an unset/unrecognized ``ENVIRONMENT`` is *production*. A deployment
       that names no MCP profile therefore resolves to ``'prod'`` — NOT
       ``'dev'``.

    Why fail-closed matters here: the production compose hardcodes
    ``ENVIRONMENT=production`` but does not set ``LABORFORGE_ENV``. The old
    ``'dev'`` default meant a prod seed silently registered dev-only MCP
    servers (terminal, browser, playwright, simulation, vm_provisioning,
    ecosystem-ui, import_security) that have no production containers. Those
    instances are permanently unreachable, fail tool discovery, and drive a
    ``task_failure_rate`` degradation cascade that blocks autonomous work.
    (Observed in the laborforge.io launch, 2026-06-13.)
    """
    raw = (os.environ.get('LABORFORGE_ENV') or '').strip().lower()

    if not raw:
        # No explicit MCP env: derive from the canonical fail-closed
        # ENVIRONMENT classifier (unset/unknown ENVIRONMENT -> 'production').
        from modules.security.environment import get_effective_environment
        raw = get_effective_environment()

    if raw in ENVIRONMENT_PROFILES:
        return raw

    # Map classifier outputs / common variations onto profile names.
    env_mapping = {
        'development': 'dev',
        'test': 'dev',
        'testing': 'dev',
        'workstation': 'local',
        'production': 'prod',
    }

    # Fail closed: anything unrecognized (incl. 'staging', typos) -> prod.
    return env_mapping.get(raw, 'prod')


def _get_imports_base_path() -> Path:
    """Get the base path for imports directory."""
    # Try relative to this file first
    module_dir = Path(__file__).parent
    project_root = module_dir.parent

    imports_path = project_root / "imports" / "packages" / "environments"
    if imports_path.exists():
        return imports_path

    # Fallback to current working directory
    cwd_imports = Path.cwd() / "imports" / "packages" / "environments"
    if cwd_imports.exists():
        return cwd_imports

    return imports_path  # Return default even if not exists


def load_environment_manifest(environment: str) -> Dict[str, Any]:
    """
    Load environment-specific manifest if it exists.

    Args:
        environment: Environment name (e.g., 'prod', 'dev', 'local')

    Returns:
        Manifest dictionary with keys like 'disabled_mcp_servers', or empty dict
    """
    manifest_dir = ENVIRONMENT_MANIFEST_DIRS.get(environment)
    if not manifest_dir:
        return {}

    manifest_path = _get_imports_base_path() / manifest_dir / "manifest.json"

    if not manifest_path.exists():
        logger.debug(f"No manifest found at {manifest_path}")
        return {}

    try:
        with open(manifest_path, 'r') as f:
            manifest = json.load(f)
            logger.debug(f"Loaded environment manifest: {manifest_path}")
            return manifest
    except Exception as e:
        logger.warning(f"Failed to load environment manifest {manifest_path}: {e}")
        return {}


def get_servers_for_environment(environment: str = None) -> Set[str]:
    """
    Get the set of MCP servers that should be seeded for an environment.

    Applies environment manifest overrides (disabled_mcp_servers) if present.

    Args:
        environment: Environment name ('local', 'dev', 'prod', 'minimal')
                    If None, auto-detects from LABORFORGE_ENV

    Returns:
        Set of server names to seed
    """
    if environment is None:
        environment = get_current_environment()

    # Get base servers for environment
    servers = ENVIRONMENT_PROFILES.get(environment, DEV_SERVERS).copy()

    # Apply manifest overrides
    manifest = load_environment_manifest(environment)
    disabled = set(manifest.get("disabled_mcp_servers", []))

    # Apply CLI reset Skip-flag exclusions. The reset CLI exports env vars
    # like SKIP_BROWSER_AUTOMATION based on operator-selected toggles; honor
    # them here so seeded instances always match the running container set.
    env_excluded = _servers_excluded_by_env()

    notes: List[str] = []
    if disabled:
        servers = servers - disabled
        notes.append(f"manifest-disabled: {', '.join(sorted(disabled))}")
    if env_excluded:
        servers = servers - env_excluded
        notes.append(f"skip-flag excluded: {', '.join(sorted(env_excluded))}")

    if notes:
        logger.info(
            "MCP environment profile '%s': %d servers (%s)",
            environment, len(servers), "; ".join(notes),
        )
    else:
        logger.info(f"MCP environment profile '{environment}': {len(servers)} servers")

    return servers


def should_seed_server(server_name: str, environment: str = None) -> bool:
    """
    Check if a specific server should be seeded in the given environment.

    Args:
        server_name: Name of the MCP server
        environment: Environment name (auto-detected if None)

    Returns:
        True if server should be seeded
    """
    servers = get_servers_for_environment(environment)
    return server_name in servers


def get_skipped_servers(environment: str = None) -> Set[str]:
    """
    Get servers that would be skipped in this environment.

    Useful for logging what's NOT being seeded.
    """
    if environment is None:
        environment = get_current_environment()

    all_possible = LOCAL_SERVERS | USER_SCOPED_SERVERS | CREDENTIAL_GATED_SERVERS | DOCKER_PROFILE_SERVERS
    active = get_servers_for_environment(environment)

    return all_possible - active


def list_environments() -> List[str]:
    """List available environment profiles."""
    return list(ENVIRONMENT_PROFILES.keys())


def is_privileged_dev_only_server(server_name: str) -> bool:
    """Return True for servers that should stay out of shared/prod control planes."""
    return server_name in PRIVILEGED_DEV_ONLY_SERVERS


# For backwards compatibility
def get_platform_servers_for_environment(environment: str = None) -> List[str]:
    """
    Get platform servers as a list (for compatibility with existing code).

    Excludes user-scoped and credential-gated servers.
    """
    servers = get_servers_for_environment(environment)
    # Exclude user-scoped servers (handled separately)
    return sorted(servers - USER_SCOPED_SERVERS - CREDENTIAL_GATED_SERVERS)
