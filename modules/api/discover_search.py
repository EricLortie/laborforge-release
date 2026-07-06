"""Standardized free-text search for the public ``/discover`` endpoints.

Phase 0 of the discovery search-first refactor
(``docs/architecture/DISCOVERY_SEARCH_REFACTOR.md``): one helper plus one
per-entity field declaration replaces the copy-pasted
``or_(Model.x.ilike(...), ...)`` chains scattered across
``modules/api/discover.py`` (six entities, eleven call sites).

This phase is a behaviour-preserving extraction with one deliberate
standardization: every endpoint for a given entity now searches the *same*
field set. Previously the ecosystem-scoped job/skill variants omitted ``slug``
and the global content list matched ``filename`` only; they now match the full
declared set (a strict superset — only ever more results).

Field weights (``A`` > ``B`` > ``C``) are declared now so a later phase can add
relevance ranking and broaden coverage (agent capabilities/tags, content
title/summary, …) without touching any call site:

* ``A`` — identity (name / title / slug / key): strongest signal
* ``B`` — facets (tags / capabilities / category): added in a later phase
* ``C`` — prose (description / summary): weakest signal
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

from modules.models import (
    Agent,
    Content,
    Ecosystem,
    InternalProject,
    JobTemplate,
    LangGraphWorkflow,
    Skill,
)

# Per-entity searchable columns tagged with a weight tier. Phase 0 uses only the
# column list (unranked OR-of-ILIKE); the tiers are declared ahead of ranking.
SEARCH_FIELDS: dict[str, List[Tuple[ColumnElement, str]]] = {
    "ecosystem": [(Ecosystem.name, "A"), (Ecosystem.slug, "A"), (Ecosystem.description, "C")],
    "agent": [(Agent.name, "A"), (Agent.slug, "A"), (Agent.public_description, "C")],
    "content": [(Content.filename, "A"), (Content.slug, "A")],
    "job": [(JobTemplate.display_name, "A"), (JobTemplate.slug, "A"), (JobTemplate.description, "C")],
    "skill": [(Skill.name, "A"), (Skill.slug, "A"), (Skill.description, "C")],
    "workflow": [(LangGraphWorkflow.name, "A"), (LangGraphWorkflow.slug, "A"), (LangGraphWorkflow.description, "C")],
    "project": [(InternalProject.name, "A"), (InternalProject.key, "A"), (InternalProject.description, "C")],
}


def search_columns(entity: str) -> List[ColumnElement]:
    """The ORM columns searched for ``entity`` (empty list for an unknown entity)."""
    return [col for col, _weight in SEARCH_FIELDS.get(entity, [])]


def build_discovery_search(entity: str, term: Optional[str]) -> Optional[ColumnElement]:
    """OR-of-ILIKE filter across ``entity``'s declared searchable columns.

    Returns ``None`` when there is no usable term or the entity declares no
    search fields, so callers can skip ``.filter(...)`` entirely. The match
    pattern is ``%term%`` — identical to the inline chains this replaces.
    """
    if not term:
        return None
    columns = search_columns(entity)
    if not columns:
        return None
    pattern = f"%{term}%"
    return or_(*[col.ilike(pattern) for col in columns])
