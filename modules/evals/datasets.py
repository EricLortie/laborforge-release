"""EvalDataset creation — the parent half of the eval-authoring spine.

``promote_to_eval`` (admin eval tools) can append test cases to a dataset
but errors when the parent doesn't exist — so a QA agent could grow
human-made suites but never start one. This module is the canonical
creation function, consumed by the ``create_eval_dataset`` MCP tool (and
available to the REST path for convergence). Kept outside ``mcp_servers``
per the no-direct-ORM-in-tools rule.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def create_dataset(
    db: Session,
    *,
    slug: str,
    name: str,
    description: Optional[str] = None,
    agent_slug: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    rubric: Optional[Dict[str, Any]] = None,
    tags: Optional[List[str]] = None,
    source: str = "agent",
    created_by_user_id: Optional[int] = None,
):
    """Create an EvalDataset. Raises ``ValueError`` on a duplicate slug.

    ``slug`` is globally unique (matching the model). ``source`` records
    the door: "manual" (REST), "seed", "promoted", or "agent" (MCP).
    """
    from modules.models import EvalDataset

    slug = (slug or "").strip()
    if not slug:
        raise ValueError("slug is required")
    if not name or not str(name).strip():
        raise ValueError("name is required")

    existing = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
    if existing is not None:
        raise ValueError(f"Dataset '{slug}' already exists")

    dataset = EvalDataset(
        slug=slug,
        name=str(name).strip(),
        description=description,
        agent_slug=agent_slug,
        ecosystem_id=ecosystem_id,
        rubric=rubric,
        tags=list(tags or []),
        source=source,
        created_by_user_id=created_by_user_id,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    logger.info(
        "Created EvalDataset '%s' (id=%s, source=%s, agent_slug=%s)",
        slug, dataset.id, source, agent_slug,
    )
    return dataset


__all__ = ["create_dataset"]
