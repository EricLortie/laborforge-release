"""Agent hot-reload service.

Reloads a single agent's definition from its source YAML package without a
full reseed. Operator-facing dev-velocity tool — edit the agent's
`agent.yaml` in `imports/packages/agents/<slug>/`, then call this service to
push the change into the running platform's DB.

Mechanics:
  1. Look up the Agent row by id.
  2. Locate its source package at `imports/packages/agents/<slug>/` and
     verify the manifest's `target_ecosystem` matches the agent's ecosystem
     slug. This prevents accidentally reloading from a stale or mismatched
     package on disk.
  3. Snapshot the hot-reload-relevant fields, run
     `AgentPackageInstaller.install_from_path(force=True)`, and diff to
     report which fields actually changed.

Limitations (documented for callers):
  - Agents not sourced from a package (created via API only, or seeded
    inline in an ecosystem package) cannot be hot-reloaded — there's no
    `imports/packages/agents/<slug>/` to read from. The service returns a
    ReloadResult with `success=False` and a clear error.
  - The installer overwrites the full agent attribute set declared in
    `_build_agent_attrs` (persona, instructions, capabilities, tools,
    model, provider, settings, access policy, etc.). If you want a
    safer "persona-only" reload, that's a follow-up; v1 trusts the YAML
    as the source of truth.
  - Live conversations using the agent will see the new persona on the
    next prompt assembly (the unified prompt builder reads agent
    fields fresh per turn). Mid-turn behavior is unaffected because
    the prompt is already in flight.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem
from modules.import_package.reader import AgentPackageReader, PackageValidationError
from modules.services.agent_package_service import (
    AgentPackageError,
    AgentPackageInstaller,
)

logger = logging.getLogger(__name__)


DEFAULT_PACKAGES_ROOT = Path("imports/packages/agents")


HOT_RELOAD_DIFF_FIELDS = (
    "persona",
    "instructions",
    "capabilities",
    "tools",
    "model",
    "provider",
    "confidence",
    "enabled",
    "memory_scope",
    "public_description",
    "tags",
)


@dataclass
class ReloadResult:
    """Outcome of an agent hot-reload attempt.

    A successful reload reports which fields actually changed (so callers
    can decide whether to surface a "no-op" message). A failed reload
    populates `error` and leaves the agent's DB row untouched.
    """

    success: bool
    agent_id: int
    agent_slug: Optional[str] = None
    ecosystem_slug: Optional[str] = None
    package_path: Optional[str] = None
    changed_fields: List[str] = field(default_factory=list)
    error: Optional[str] = None


def locate_agent_package(
    agent_slug: str,
    ecosystem_slug: str,
    packages_root: Optional[Path] = None,
) -> Optional[Path]:
    """Locate the source package directory for an agent, if one exists.

    Returns the package directory path iff:
      - `<packages_root>/<agent_slug>/manifest.json` exists
      - the manifest declares `target_ecosystem == ecosystem_slug`

    The ecosystem-match check is the safety guard: a package can be
    renamed or its target ecosystem changed independently of the DB row,
    and we refuse to load from a package that doesn't match what's
    currently installed.
    """
    root = packages_root or DEFAULT_PACKAGES_ROOT
    candidate = root / agent_slug
    if not candidate.is_dir():
        return None
    try:
        reader = AgentPackageReader(candidate)
    except PackageValidationError as exc:
        logger.debug("Agent package at %s is invalid: %s", candidate, exc)
        return None
    if reader.manifest.target_ecosystem != ecosystem_slug:
        logger.debug(
            "Package at %s targets ecosystem %r but agent lives in %r — refusing to reload",
            candidate,
            reader.manifest.target_ecosystem,
            ecosystem_slug,
        )
        return None
    return candidate


def _snapshot_agent_fields(agent: Agent) -> Dict[str, Any]:
    """Capture the hot-reload-relevant fields for before/after diffing."""
    return {field_name: getattr(agent, field_name, None) for field_name in HOT_RELOAD_DIFF_FIELDS}


def _normalize_for_diff(value: Any) -> Any:
    """Reduce semantically-equivalent shapes to a single form for diffing.

    The AgentPackageInstaller path normalizes some fields on write (strips
    trailing whitespace from `instructions` etc, auto-populates `tools`
    from None to []). Re-running the installer on an unchanged YAML
    produces DB writes that are byte-different from the previous DB state
    even though the YAML content didn't change — a naive `before != after`
    diff reports churn that isn't operationally meaningful.

    Normalizations:
      - **Strings**: `.strip()`, empty-string → None. Trailing-newline-only
        diffs disappear; YAML's literal-block scalars (`|`) commonly add
        a trailing newline that the seeder strips.
      - **Lists**: `None` ≡ `[]`. The seeder writes `[]` where YAML omits
        the key; both should compare equal.
      - **Everything else** (bool, int, float): pass through unchanged.

    Operators get a `changed_fields=[]` no-op signal when the YAML truly
    matched, and the noise from seed-time normalization stays out of
    the diff output.
    """
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    if value is None or isinstance(value, list):
        return value or []
    return value


def reload_agent_from_yaml(
    db: Session,
    agent_id: int,
    *,
    user_id: Optional[int] = None,
    packages_root: Optional[Path] = None,
) -> ReloadResult:
    """Reload a single agent's definition from its source YAML package.

    Args:
        db: Active database session. The caller owns commit/rollback; this
            function commits via `AgentPackageInstaller` on success.
        agent_id: ID of the Agent to reload.
        user_id: Optional user id recorded on the version snapshot the
            installer writes. Pass the operator's id when called from an
            HTTP endpoint.
        packages_root: Override for the packages root directory. Defaults
            to `imports/packages/agents`. Tests can pass a tempdir.

    Returns:
        ReloadResult — `success=True` with `changed_fields` when the
        reload landed, `success=False` with `error` otherwise. The DB
        is left untouched on failure.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        return ReloadResult(success=False, agent_id=agent_id, error="Agent not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    if ecosystem is None:
        return ReloadResult(
            success=False,
            agent_id=agent_id,
            agent_slug=agent.slug,
            error=f"Ecosystem {agent.ecosystem_id} not found for agent {agent.slug!r}",
        )

    package_path = locate_agent_package(
        agent_slug=agent.slug,
        ecosystem_slug=ecosystem.slug,
        packages_root=packages_root,
    )
    if package_path is None:
        return ReloadResult(
            success=False,
            agent_id=agent_id,
            agent_slug=agent.slug,
            ecosystem_slug=ecosystem.slug,
            error=(
                f"No matching agent package found at "
                f"{(packages_root or DEFAULT_PACKAGES_ROOT)}/{agent.slug} "
                f"for ecosystem {ecosystem.slug!r}. Agents created via API "
                f"or seeded inline in an ecosystem package cannot be "
                f"hot-reloaded."
            ),
        )

    before = _snapshot_agent_fields(agent)

    try:
        installer = AgentPackageInstaller(db, user_id=user_id)
        installer.install_from_path(
            package_path=package_path,
            target_ecosystem_id=ecosystem.id,
            force=True,
        )
    except (AgentPackageError, PackageValidationError) as exc:
        # The installer rolls back its own writes on PackageValidationError;
        # AgentPackageError is raised before any writes happen.
        return ReloadResult(
            success=False,
            agent_id=agent_id,
            agent_slug=agent.slug,
            ecosystem_slug=ecosystem.slug,
            package_path=str(package_path),
            error=f"Reload failed: {exc}",
        )

    db.refresh(agent)
    after = _snapshot_agent_fields(agent)
    changed = sorted(
        name
        for name in HOT_RELOAD_DIFF_FIELDS
        if _normalize_for_diff(before[name]) != _normalize_for_diff(after[name])
    )

    logger.info(
        "Hot-reloaded agent %r (id=%s) from %s; changed_fields=%s",
        agent.slug,
        agent_id,
        package_path,
        changed,
    )

    return ReloadResult(
        success=True,
        agent_id=agent_id,
        agent_slug=agent.slug,
        ecosystem_slug=ecosystem.slug,
        package_path=str(package_path),
        changed_fields=changed,
    )
