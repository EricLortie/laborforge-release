# modules/api/public/concepts.py
"""Public, read-only concept & metric definitions.

The platform exposes plenty of machine-readable *nouns* (jobs, skills, tools,
workflows, ecosystems) and *numbers* (tool_count, agents_total, …) but, until
now, no crawler-legible *explanations*. This router projects two single sources
of truth:

  - the platform-tier glossary (``GlossaryTerm`` rows with ``ecosystem_id IS
    NULL``) — what a job / memory / skill / tool / workflow / governance *is*;
  - the metric definition registry (``modules.metrics``) — what each public
    count *means*.

Both are fail-closed: the glossary projection reads platform terms only and
never tenant rows, so this surface cannot leak an ecosystem's private
vocabulary. It is pure discovery (read-first), consistent with the /discover vs
/ecosystem boundary.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.metrics import metric_definitions_by_scope
from modules.services.glossary_service import GlossaryService

logger = logging.getLogger(__name__)

router = APIRouter()


def _public_concept(term: dict) -> dict:
    """Project a glossary term dict to the public concept shape (no internal ids)."""
    return {
        "term": term.get("term"),
        "slug": term.get("canonical_term"),
        "short_definition": term.get("short_definition"),
        "definition": term.get("definition"),
        "aliases": term.get("aliases") or [],
        "domain": term.get("domain"),
        "tags": term.get("tags") or [],
        "example": term.get("example"),
    }


@router.get("/concepts")
async def list_concepts(
    domain: Optional[str] = Query(None, description="Filter by knowledge domain"),
    db: Session = Depends(get_db),
):
    """List the platform-wide concept definitions (glossary, platform tier)."""
    try:
        service = GlossaryService(db, ecosystem_id=None)
        terms = service.list_platform_terms(domain=domain)
        return {
            "concepts": [_public_concept(t) for t in terms],
            "total": len(terms),
            "metrics_url": "/api/public/concepts/metrics",
        }
    except Exception as e:  # pragma: no cover - defensive
        logger.error("Failed to list public concepts: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to list concepts")


@router.get("/concepts/metrics")
async def list_concept_metrics():
    """Define every public metric (what each count means and where it is computed)."""
    return {
        "ecosystem": [d.as_dict() for d in metric_definitions_by_scope("ecosystem")],
        "platform": [d.as_dict() for d in metric_definitions_by_scope("platform")],
    }


@router.get("/concepts/{term}")
async def get_concept(term: str, db: Session = Depends(get_db)):
    """Return a single platform concept by name or alias."""
    try:
        service = GlossaryService(db, ecosystem_id=None)
        found = service.get_platform_term(term)
        if not found:
            raise HTTPException(status_code=404, detail="Concept not found")
        return _public_concept(found)
    except HTTPException:
        raise
    except Exception as e:  # pragma: no cover - defensive
        logger.error("Failed to get public concept '%s': %s", term, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get concept")
