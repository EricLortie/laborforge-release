"""
Facet builder contract.

A posture document is an extensible list of facets. Each facet is produced by a
``FacetBuilder`` registered in ``registry.py``. To add a new posture signal
(e.g. data residency, mode enforcement, compliance attestations) you write one
``FacetBuilder`` and register it — the envelope, signing, serving, and the
receiver's forward-compatible ignore-unknown behaviour all stay unchanged.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from modules.federation.posture.schema import PostureFacet


@dataclass
class FacetBuildContext:
    """Inputs available to every facet builder.

    Intentionally small; extend with optional fields as new facets need them
    (keeping it backward-compatible for existing builders).
    """

    db: Session
    base_url: Optional[str] = None


class FacetBuilder(ABC):
    #: Stable wire identifier for this facet (e.g. ``"governance_agents"``).
    facet_type: str = ""
    #: Bumped when the facet's ``data`` shape changes incompatibly.
    schema_version: int = 1

    @abstractmethod
    def build(self, ctx: FacetBuildContext) -> Optional[PostureFacet]:
        """Return the facet, or ``None`` to omit it from the document.

        A builder raising is caught by the document builder and the facet is
        omitted — a single broken facet must never take down the whole posture
        document (and thus the public endpoint).
        """
        raise NotImplementedError
