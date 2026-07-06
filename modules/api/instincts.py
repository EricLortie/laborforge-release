"""Instincts / gutcheck REST API.

Read + run surface for the instinct gutcheck panel, ecosystem-scoped and
member-gated (a gutcheck spends LLM budget, so it is not a public read):

    GET  /api/instincts            -> the instincts + profiles this ecosystem can use
    POST /api/instincts/gutcheck   -> run a curated panel and return verdicts

Both delegate to ``GutcheckService`` (see
``modules/services/gutcheck_service.py`` and
``docs/architecture/INSTINCT_GUTCHECK.md``). Availability is tenant-scoped:
platform instincts cascade to every ecosystem; a tenant never sees another
tenant's private instincts. Cost is attributed to the caller ecosystem.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import User
from modules.services.gutcheck_service import GutcheckService

router = APIRouter(prefix="/instincts", tags=["instincts"])
logger = logging.getLogger(__name__)


class GutcheckRequest(BaseModel):
    target: Any = Field(..., description="The thing to judge — a dict (used as "
                                         "each instinct's input) or a string "
                                         "(wrapped automatically).")
    instincts: Optional[List[str]] = Field(
        None, description="Explicit instinct slugs to run (validated against "
                          "availability). Mutually informative with `profile`.")
    profile: Optional[str] = Field(
        None, description="A named profile to run. If neither `instincts` nor "
                          "`profile` is given, the ecosystem default is used.")
    tier: Optional[str] = Field(
        None, description="Optional model-tier override (default: each "
                          "instinct's configured tier).")


@router.get("")
async def list_instincts(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List the instincts + gutcheck profiles available to this ecosystem."""
    require_ecosystem_membership(db, user, ecosystem_id)
    return GutcheckService(db, ecosystem_id).list_available()


@router.post("/gutcheck")
async def run_gutcheck(
    payload: GutcheckRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Run a curated instinct panel against the target and return the verdicts."""
    require_ecosystem_membership(db, user, ecosystem_id)

    def _run() -> Dict[str, Any]:
        from modules.database import SessionLocal

        session = SessionLocal()
        try:
            svc = GutcheckService(session, ecosystem_id)
            result = svc.run(
                target=payload.target,
                instincts=payload.instincts,
                profile=payload.profile,
                tier=payload.tier,
            )
            return result.to_dict()
        finally:
            session.close()

    # The panel makes blocking LLM round-trips — run it off the event loop.
    return await run_in_threadpool(_run)
