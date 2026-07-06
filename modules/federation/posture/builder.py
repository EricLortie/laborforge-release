"""
Posture document builder.

Runs all registered facet builders and assembles the unsigned envelope. Signing
(with the node's instance key) is done by
``PlatformInstanceService.sign_posture_document`` — see ``service.py``.

A facet builder that raises is logged and omitted: one broken facet must never
take down the whole document (and thus the public ``/api/public/posture``
endpoint).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.federation.posture import registry
from modules.federation.posture.base import FacetBuildContext
from modules.federation.posture.schema import POSTURE_VERSION

logger = logging.getLogger(__name__)


def build_unsigned_document(
    db: Session, *, base_url: Optional[str] = None
) -> Dict[str, Any]:
    ctx = FacetBuildContext(db=db, base_url=base_url)
    facets = []
    for builder in registry.all_builders():
        try:
            facet = builder.build(ctx)
            if facet is not None:
                facets.append(facet.to_dict())
        except Exception as e:
            logger.warning(
                "posture: facet builder %s failed: %s",
                getattr(builder, "facet_type", "?"),
                e,
            )
    return {
        "posture_version": POSTURE_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "facets": facets,
    }
