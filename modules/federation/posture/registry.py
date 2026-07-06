"""Facet builder registry.

Builders register themselves (via ``modules.federation.posture.facets``); the
document builder iterates ``all_builders()``. Adding a facet never touches the
envelope/signing/serving code.
"""

from __future__ import annotations

from typing import List

from modules.federation.posture.base import FacetBuilder

_BUILDERS: List[FacetBuilder] = []


def register(builder: FacetBuilder) -> None:
    # Idempotent by facet_type so repeated imports don't double-register.
    if any(b.facet_type == builder.facet_type for b in _BUILDERS):
        return
    _BUILDERS.append(builder)


def all_builders() -> List[FacetBuilder]:
    # Importing the facets package triggers registration as a side effect.
    import modules.federation.posture.facets  # noqa: F401

    return list(_BUILDERS)


def reset() -> None:
    """Test hook."""
    _BUILDERS.clear()
