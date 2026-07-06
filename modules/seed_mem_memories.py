"""
Seed Mem's operational memories.

Mem's understanding of its own role lives in
`imports/packages/agents/mem/seed_memories.yaml`. This module loads that file
and persists each entry via the standard memory provider so the write
classifier runs and embeddings are generated normally.

Idempotent — re-running is safe. Each entry's content_hash will be detected
as a duplicate by the write classifier and either short-circuited or written
as a `duplicate` verdict pointing at the existing row.

Intended invocation: post-reset, after `modules.seed_complete_database` has
seeded the Mem agent into the admin ecosystem. Either run via the lf CLI
(when wired in) or directly:

    docker exec laborforge-dev-api-1 python -c "
    from modules.database import SessionLocal
    from modules.seed_mem_memories import seed_mem_memories
    db = SessionLocal()
    try:
        print(seed_mem_memories(db))
    finally:
        db.close()
    "
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import yaml
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


# The seed YAML lives alongside the Mem package so the agent's identity and
# its operational self-understanding stay co-located. When working on Mem,
# you edit one folder.
_SEED_YAML_PATH = (
    Path("imports") / "packages" / "agents" / "mem" / "seed_memories.yaml"
)


def seed_mem_memories(db: Session) -> Dict[str, Any]:
    """
    Persist Mem's operational memories defined in seed_memories.yaml.

    Returns a summary dict:
        {
          "skipped": bool,
          "reason": str | None,
          "created": int,
          "errors": list[str],
        }
    """
    summary: Dict[str, Any] = {
        "skipped": False,
        "reason": None,
        "created": 0,
        "errors": [],
    }

    from modules.models import Agent

    mem_agent = (
        db.query(Agent)
        .filter(
            Agent.slug == "mem",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.is_platform_agent == True,  # noqa: E712
        )
        .first()
    )
    if mem_agent is None:
        summary["skipped"] = True
        summary["reason"] = (
            "Mem agent not found in admin ecosystem. Run "
            "`python -m modules.seed_complete_database` first."
        )
        logger.warning("[MEM_SEED] %s", summary["reason"])
        return summary

    # Resolve the seed file from CWD (typical: API container `/app`) or
    # absolute path. The path is the same in every environment.
    yaml_path = _SEED_YAML_PATH
    if not yaml_path.exists():
        # Fallback: try resolving from this module's location upward.
        candidate = Path(__file__).resolve().parent.parent / yaml_path
        if candidate.exists():
            yaml_path = candidate

    if not yaml_path.exists():
        summary["skipped"] = True
        summary["reason"] = f"seed YAML not found at {yaml_path!s}"
        logger.warning("[MEM_SEED] %s", summary["reason"])
        return summary

    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        summary["skipped"] = True
        summary["reason"] = f"failed to parse {yaml_path!s}: {exc}"
        logger.warning("[MEM_SEED] %s", summary["reason"])
        return summary

    entries: List[Dict[str, Any]] = data.get("memories") or []
    if not entries:
        summary["skipped"] = True
        summary["reason"] = "seed YAML has no `memories` entries"
        return summary

    from modules.providers.memory import get_memory_provider

    store = get_memory_provider(db, ADMIN_ECOSYSTEM_ID)

    for idx, entry in enumerate(entries):
        try:
            content = (entry.get("content") or "").strip()
            if not content:
                summary["errors"].append(f"entry {idx}: empty content")
                continue

            importance = float(entry.get("importance", 0.7))
            if not (0.0 <= importance <= 1.0):
                summary["errors"].append(
                    f"entry {idx}: importance {importance} out of range"
                )
                continue

            category = entry.get("category", "stewardship")
            is_institutional = bool(entry.get("is_institutional", False))

            namespace = (ADMIN_ECOSYSTEM_ID, "agent", int(mem_agent.id), category)

            store.put(
                namespace,
                str(uuid.uuid4()),
                {
                    "text": content,
                    "importance": importance,
                    "saved_at": datetime.now(timezone.utc).isoformat(),
                },
                is_institutional=is_institutional,
            )
            summary["created"] += 1

        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"entry {idx}: {exc}")
            logger.warning("[MEM_SEED] entry %d failed: %s", idx, exc)

    logger.info(
        "[MEM_SEED] created=%d errors=%d (Mem agent_id=%d)",
        summary["created"], len(summary["errors"]), int(mem_agent.id),
    )
    return summary


if __name__ == "__main__":
    # Direct invocation:  docker exec laborforge-dev-api-1 python -m modules.seed_mem_memories
    #
    # agent_memories is RLS-protected (FORCE ROW LEVEL SECURITY) and writes
    # require BYPASSRLS — i.e. the laborforge_admin role, not laborforge_app.
    # Use AdminSessionLocal here, mirroring the save_agent_memory MCP tool.
    import json
    from modules.database import AdminSessionLocal

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    db = AdminSessionLocal()
    try:
        result = seed_mem_memories(db)
        print(json.dumps(result, indent=2, default=str))
    finally:
        db.close()
