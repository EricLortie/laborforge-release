"""Shared definitions for which ecosystems are treated as \"core platform\" vs infra exceptions.

Seeded `Ecosystem.is_platform` (from ecosystem YAML) is **true only** for admin, brand, and social.
The polygone ecosystem is not a governance platform ecosystem but still uses VM / game-session APIs
and admin credential fallback; code paths that gate on `is_platform` for those capabilities should use
`ecosystem_allows_vm_game_infra` instead of raw `is_platform`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modules.models import Ecosystem

# Product / seed contract: only these have `is_platform: true` in imports.
CORE_PLATFORM_ECOSYSTEM_SLUGS = frozenset({"admin", "brand", "social"})

# Slugs that are not core platform ecosystems but must pass VM + game-session gates.
# This is a DEV/LOCAL concept: the VM provisioning + game-session stack runs in
# development, where polygone is the game ecosystem and needs admin credential
# fallback. In PRODUCTION that stack is not launched, so a leftover polygone seed
# must be an ordinary non-platform tenant — NOT inherit platform credentials or the
# donated key pool. Resolve through ``vm_game_infra_slugs()`` (env-gated) rather
# than reading this constant directly.
VM_GAME_INFRA_ECOSYSTEM_SLUGS = frozenset({"polygone"})


def vm_game_infra_slugs() -> frozenset:
    """VM/game-infra exception slugs that apply in THIS environment.

    Dev/local: the VM/game stack runs, so these ecosystems get platform-infra
    treatment (admin credential fallback + VM/game gates). Production: empty —
    the stack isn't launched there, so these are plain non-platform tenants.
    Fail-CLOSED via ``is_production`` (unknown env → production → empty).
    """
    try:
        from modules.security.environment import is_production

        if is_production():
            return frozenset()
    except Exception:
        # If we can't classify the environment, treat as production (no exception).
        return frozenset()
    return VM_GAME_INFRA_ECOSYSTEM_SLUGS


def ecosystem_allows_vm_game_infra(ecosystem: "Ecosystem") -> bool:
    """True if ecosystem may use VM provisioning and game-session HTTP APIs."""
    if ecosystem is None:
        return False
    if bool(getattr(ecosystem, "is_platform", False)):
        return True
    slug = getattr(ecosystem, "slug", None) or ""
    return slug in vm_game_infra_slugs()
