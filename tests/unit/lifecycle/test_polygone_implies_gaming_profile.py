"""Source-pin: CLI SKIP_LIMINAL_GAMING wiring matches Python seeder.

The CLI's reset flow (cli/internal/tools/lifecycle/reset_options.go ::
GetEnvVars) exports ``SKIP_LIMINAL_GAMING=1`` when the active seed
profile excludes ``polygone``. The Python seeder must honor that env
var by dropping ``liminal-game`` from the in-environment server set,
or the CLI's compose-up decision and the seeder's instance-row write
will disagree — the operator ends up with a permanently-degraded
``liminal-game-*`` MCPServerInstance row pointing at a container the
reset deliberately didn't start.

The matching Go test is
``cli/internal/tools/lifecycle/seed_contract_test.go ::
TestGetEnvVarsExportsSkipLiminalGamingForNonPolygoneProfiles``.

This file pins the Python half: SKIP_LIMINAL_GAMING is registered in
``_SKIP_ENV_VAR_TO_SERVERS`` and successfully removes ``liminal-game``
from ``get_servers_for_environment('local')``.
"""

from __future__ import annotations

import importlib
import os

import pytest


@pytest.fixture
def env_profiles_module(monkeypatch):
    """Reload the module under a clean env so a stale SKIP_* from another
    test (or the CI shell) doesn't poison the assertions."""
    for var in (
        "SKIP_LIMINAL_GAMING",
        "SKIP_FEDERATION",
        "SKIP_VISION_CAPABILITIES",
        "SKIP_BROWSER_AUTOMATION",
        "SKIP_CLAUDE_CODE",
        "LABORFORGE_ENV",
    ):
        monkeypatch.delenv(var, raising=False)
    import modules.mcp_environment_profiles as mod
    importlib.reload(mod)
    return mod


def test_skip_liminal_gaming_is_registered(env_profiles_module):
    """The env var the CLI exports must be in the seeder's skip-flag map."""
    mod = env_profiles_module
    assert "SKIP_LIMINAL_GAMING" in mod._SKIP_ENV_VAR_TO_SERVERS, (
        "SKIP_LIMINAL_GAMING must be registered in _SKIP_ENV_VAR_TO_SERVERS so "
        "the CLI's polygone-not-in-seed signal removes liminal-game from the "
        "seeded set. See cli/internal/tools/lifecycle/reset_options.go :: "
        "GetEnvVars for the producer side."
    )
    assert mod._SKIP_ENV_VAR_TO_SERVERS["SKIP_LIMINAL_GAMING"] == {"liminal-game"}, (
        "SKIP_LIMINAL_GAMING must map exactly to {'liminal-game'} — adding "
        "other servers to this set silently changes what the CLI's polygone "
        "gate excludes."
    )


def test_liminal_game_seeded_by_default_in_local(env_profiles_module):
    """Without the skip env var, liminal-game is in the local profile
    (graceful degradation when polygone IS seeded)."""
    mod = env_profiles_module
    assert "liminal-game" in mod.LOCAL_SERVERS, (
        "liminal-game must stay in LOCAL_SERVERS by default — the CLI relies "
        "on it being present when polygone is in the seed."
    )
    servers = mod.get_servers_for_environment("local")
    assert "liminal-game" in servers


def test_skip_liminal_gaming_drops_liminal_game(env_profiles_module, monkeypatch):
    """With SKIP_LIMINAL_GAMING=1 set, liminal-game is excluded —
    matching the CLI's compose-up decision when polygone is not seeded."""
    mod = env_profiles_module
    monkeypatch.setenv("SKIP_LIMINAL_GAMING", "1")
    servers = mod.get_servers_for_environment("local")
    assert "liminal-game" not in servers, (
        f"SKIP_LIMINAL_GAMING=1 must remove liminal-game from the local "
        f"environment server set; got {sorted(servers)}"
    )


def test_skip_liminal_gaming_does_not_affect_other_servers(env_profiles_module, monkeypatch):
    """Defensive: the skip flag only removes liminal-game, not unrelated
    servers (regression check for typos in the env-var → server set map)."""
    mod = env_profiles_module
    monkeypatch.setenv("SKIP_LIMINAL_GAMING", "1")
    servers = mod.get_servers_for_environment("local")
    # A handful of always-present surfaces that must survive the skip flag
    for must_have in ("admin", "memory", "content", "workflow"):
        assert must_have in servers, (
            f"SKIP_LIMINAL_GAMING accidentally dropped {must_have!r} — "
            f"check _SKIP_ENV_VAR_TO_SERVERS['SKIP_LIMINAL_GAMING'] for typos. "
            f"Got: {sorted(servers)}"
        )


def test_skip_env_var_to_servers_no_core_collision(env_profiles_module):
    """Sanity check: no skip flag targets a server in CORE_SERVERS — the
    seeder explicitly subtracts CORE_SERVERS from excluded so this is
    self-healing, but the intent of each skip flag is to remove a non-core
    surface and a collision usually means the flag was misconfigured."""
    mod = env_profiles_module
    for env_var, servers in mod._SKIP_ENV_VAR_TO_SERVERS.items():
        overlap = servers & mod.CORE_SERVERS
        assert not overlap, (
            f"{env_var} targets core server(s) {sorted(overlap)} — skip "
            f"flags should remove optional surfaces, not core platform ones. "
            f"(The CORE_SERVERS subtraction in _servers_excluded_by_env "
            f"masks this at runtime, but the intent is wrong.)"
        )
