"""
Shared helpers for per-purpose ecosystem-bootstrap seeders.

Each per-purpose seeder (social rooms, intro post, shareable conversation,
memory bootstrap) needs the same primitives:
  - Pick a capable agent for the work
  - Check whether an agent declares a given capability
  - Locate the admin agent (used as `created_by_agent_id` on system tasks)
  - Load the ecosystem's `memory_bootstrap_prompts` from its yaml

Extracted here so adding a new per-purpose seeder is a one-file addition,
not a copy-paste of these primitives.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


# Search roots to locate ecosystem YAML files. First match wins.
_IMPORTS_SEARCH_ROOTS: List[Path] = [
    Path("/app/imports/packages/platform/ecosystems"),  # in-container path
    Path(__file__).resolve().parents[2] / "imports" / "packages" / "platform" / "ecosystems",
    Path.cwd() / "imports" / "packages" / "platform" / "ecosystems",
]


def load_memory_bootstrap_prompts(ecosystem_slug: str) -> List[Dict[str, Any]]:
    """Read `memory_bootstrap_prompts` from imports/.../{slug}/ecosystem.yaml.

    Returns [] if the file isn't found, doesn't parse, or doesn't define
    bootstrap prompts. Never raises — best-effort enrichment of the
    memory-bootstrap task description.
    """
    override = os.environ.get("LABORFORGE_IMPORTS_PATH")
    candidates: List[Path] = []
    if override:
        candidates.append(
            Path(override)
            / "packages"
            / "platform"
            / "ecosystems"
            / ecosystem_slug
            / "ecosystem.yaml"
        )
    for root in _IMPORTS_SEARCH_ROOTS:
        candidates.append(root / ecosystem_slug / "ecosystem.yaml")

    for path in candidates:
        try:
            if not path.exists():
                continue
            with path.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            prompts = data.get("memory_bootstrap_prompts") or []
            if not isinstance(prompts, list):
                logger.warning(
                    "memory_bootstrap_prompts in %s is not a list; skipping",
                    path,
                )
                return []
            cleaned: List[Dict[str, Any]] = []
            for p in prompts:
                if isinstance(p, dict) and (p.get("prompt") or "").strip():
                    cleaned.append(p)
            return cleaned
        except yaml.YAMLError as e:
            logger.warning("Could not parse %s for bootstrap prompts: %s", path, e)
            return []
        except Exception as e:  # noqa: BLE001
            logger.debug("Could not read %s: %s", path, e)
            continue
    return []


def pick_primary_agent(db: Session, ecosystem: Ecosystem) -> Optional[Agent]:
    """Return the ecosystem's primary agent if it exists and is enabled,
    otherwise the first enabled agent by id.

    Use this when the seeder doesn't care about capabilities (e.g., memory
    bootstrap, where the seeder does its own capability check). For
    capability-gated work, prefer `pick_capable_agent_in_ecosystem`.
    """
    if getattr(ecosystem, "primary_agent_id", None):
        a = db.query(Agent).filter(Agent.id == ecosystem.primary_agent_id).first()
        if a and bool(getattr(a, "enabled", True)):
            return a
    return (
        db.query(Agent)
        .filter(Agent.ecosystem_id == ecosystem.id, Agent.enabled.is_(True))
        .order_by(Agent.id.asc())
        .first()
    )


def agent_has_capability(agent: Agent, *capability_options: str) -> bool:
    """Return True iff the agent declares at least one of the given
    capabilities (literal match or wildcard parent).

    Examples:
        agent_has_capability(agent, "social.post")       # literal
        agent_has_capability(agent, "social.create_room", "social.*")  # any
        agent_has_capability(agent, "memory.persist", "memory.*", "*")

    Wildcard rules:
      - "*" matches everything (agent has total access).
      - "<prefix>.*" matches any capability that starts with "<prefix>.".
      - Agent's own declared capabilities can also use wildcards
        (e.g. "memory.*"), in which case the requested capability matches
        if its prefix family aligns.
    """
    raw = getattr(agent, "capabilities", None) or []
    if isinstance(raw, str):
        # Defensive: tolerate JSON-string storage
        import json as _json

        try:
            raw = _json.loads(raw)
        except Exception:
            return False
    if not isinstance(raw, (list, tuple)):
        return False

    # Normalize the agent's declared caps once.
    declared: set[str] = set()
    declared_wildcards: set[str] = set()  # e.g. "social" from "social.*"
    has_total_wildcard = False
    for cap in raw:
        if not isinstance(cap, str):
            continue
        cap = cap.strip()
        if not cap:
            continue
        if cap == "*":
            has_total_wildcard = True
            continue
        if cap.endswith(".*"):
            declared_wildcards.add(cap[:-2])  # "social.*" -> "social"
            continue
        declared.add(cap)

    if has_total_wildcard:
        return True

    for requested in capability_options:
        if not requested:
            continue
        if requested == "*":
            # Caller asked for any cap; if agent has anything, match.
            if declared or declared_wildcards:
                return True
            continue
        if requested.endswith(".*"):
            # Caller wants the prefix family. Match if agent has any cap
            # under that prefix or declares the family wildcard.
            prefix = requested[:-2]
            if prefix in declared_wildcards:
                return True
            for cap in declared:
                if cap.startswith(f"{prefix}."):
                    return True
            continue
        # Literal request
        if requested in declared:
            return True
        # Or covered by a wildcard parent the agent declared.
        prefix_parts = requested.split(".")
        for i in range(len(prefix_parts) - 1, 0, -1):
            ancestor = ".".join(prefix_parts[:i])
            if ancestor in declared_wildcards:
                return True
    return False


def pick_capable_agent_in_ecosystem(
    db: Session,
    ecosystem: Ecosystem,
    *capability_options: str,
    prefer_primary: bool = True,
) -> Optional[Agent]:
    """Pick an agent in this ecosystem that has the required capability.

    Resolution order:
      1. The primary agent if `prefer_primary` and they declare the capability.
      2. Any other enabled agent in the ecosystem with the capability,
         picked by id ASC for determinism.
      3. None if no agent qualifies.

    Returns None — the caller must handle "no capable agent" (typically by
    skipping that ecosystem with a logged reason, never by silently picking
    a wrong agent).
    """
    candidates = (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.enabled.is_(True),
        )
        .order_by(Agent.id.asc())
        .all()
    )
    if not candidates:
        return None

    primary_id = getattr(ecosystem, "primary_agent_id", None)

    if prefer_primary and primary_id:
        primary = next((a for a in candidates if a.id == primary_id), None)
        if primary and agent_has_capability(primary, *capability_options):
            return primary

    for agent in candidates:
        if agent_has_capability(agent, *capability_options):
            return agent

    return None


def get_admin_system_agent(db: Session) -> Optional[Agent]:
    """Locate the platform's `admin` agent for use as `created_by_agent_id`."""
    return (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.slug == "admin",
        )
        .first()
    )
