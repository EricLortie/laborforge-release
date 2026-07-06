"""
Capability-based provider dispatch.

PR 8 of the integration-providers initiative.

Agent code asks the platform for a provider by capability name, not by
kind:

    >>> from modules.services.capability_dispatch_service import dispatch
    >>> handle = dispatch(agent_id=42, capability="send_email",
    ...                   db=db, ecosystem_id=1)
    >>> # handle.provider is the chosen ORM row; the caller calls into
    >>> # the appropriate service with it.

Resolution path, in order of precedence:

1. **Explicit agent binding.** If the agent has a binding to a provider
   whose kind declares the requested capability (via
   ``ProviderKindConfig.declared_capabilities``), use it.
2. **Per-agent override.** Bindings can carry a ``provider_override_id``;
   when set it wins over the primary FK.
3. **Ecosystem default.** If the agent has no binding for any matching
   kind, fall back to the ecosystem's default provider for the first
   kind that declares the capability (alphabetical kind order for
   determinism).
4. **None.** No matching provider — caller decides whether to raise or
   degrade gracefully.

This service intentionally does NOT replace any existing agent flow in
this PR — the dispatch surface lands first so agent code can migrate
onto it incrementally. The "agent does ``dispatch("send_email", ...)``"
flows are a follow-up.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import ProviderKindConfig
from modules.api._provider_kinds.registry import load_all_kinds

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DispatchResult:
    """Outcome of a ``dispatch`` call.

    Attributes:
        provider: The ORM row chosen — caller invokes the actual service
            against it.
        kind: The kind slug the provider belongs to.
        capability: The requested capability that was matched.
        source: How we picked this provider. One of:
            - ``"agent_binding"`` — explicit binding from this agent.
            - ``"agent_binding_override"`` — agent's binding had a
              provider_override_id set.
            - ``"ecosystem_default"`` — agent had no binding;
              fell back to the ecosystem's default provider for the
              kind.
    """

    provider: Any
    kind: str
    capability: str
    source: str


class NoCapableProviderError(LookupError):
    """Raised when ``dispatch_or_raise`` finds no provider for a
    requested capability. Carries enough context for the caller to log
    or surface a sensible error."""

    def __init__(
        self,
        capability: str,
        agent_id: int,
        ecosystem_id: int,
        kinds_checked: List[str],
    ):
        super().__init__(
            f"No provider found for capability {capability!r} "
            f"(agent={agent_id}, ecosystem={ecosystem_id}, "
            f"kinds_with_capability={kinds_checked!r})"
        )
        self.capability = capability
        self.agent_id = agent_id
        self.ecosystem_id = ecosystem_id
        self.kinds_checked = kinds_checked


def kinds_for_capability(capability: str) -> List[ProviderKindConfig]:
    """Return all kinds whose YAML declares this capability.

    Sorted alphabetically by kind slug for deterministic precedence
    when an agent has no binding and we have to pick by ecosystem
    default. Returns empty list if no kind declares it.
    """
    out: List[ProviderKindConfig] = []
    for slug in sorted(load_all_kinds()):
        cfg = load_all_kinds()[slug]
        if capability in cfg.declared_capabilities:
            out.append(cfg)
    return out


def dispatch(
    agent_id: int,
    capability: str,
    db: Session,
    ecosystem_id: int,
    alias: Optional[str] = None,
) -> Optional[DispatchResult]:
    """Pick the best provider for ``capability`` for ``agent_id``.

    Returns ``None`` if no kind declares the capability OR no provider
    matches. Use ``dispatch_or_raise`` if you want an exception instead.

    Args:
        alias: Optional human-readable binding alias (e.g. "work" /
            "personal"). When set, only bindings with a matching
            ``alias`` column are considered in step 1; the ecosystem
            default fallback is still considered unless
            ``alias`` is given. This lets agents say "send via my work
            email" rather than guessing which binding row to use.
    """
    candidate_kinds = kinds_for_capability(capability)
    if not candidate_kinds:
        return None

    # Step 1: walk the agent's bindings. For each kind that declares the
    # capability AND has a binding model, look for an agent binding
    # (optionally filtered by alias).
    for cfg in candidate_kinds:
        if cfg.binding_model_cls is None or cfg.binding_provider_fk_attr is None:
            continue
        binding = _find_agent_binding(db, agent_id, cfg, alias=alias)
        if binding is None:
            continue
        provider = _resolve_provider_from_binding(db, binding, cfg)
        if provider is None:
            continue
        if _used_override(binding, cfg):
            source = "agent_binding_override"
        elif alias is not None:
            source = "agent_binding_alias"
        else:
            source = "agent_binding"
        return DispatchResult(
            provider=provider, kind=cfg.kind, capability=capability, source=source
        )

    # If an alias was requested but no binding matched, do NOT fall
    # through to the ecosystem default — that would silently route to
    # the wrong account. Return None so the caller can surface a clear
    # "no work_email binding configured" error.
    if alias is not None:
        return None

    # Step 2: fall back to the ecosystem's default provider for the
    # first kind that declares the capability.
    for cfg in candidate_kinds:
        provider = _ecosystem_default(db, ecosystem_id, cfg)
        if provider is not None:
            return DispatchResult(
                provider=provider,
                kind=cfg.kind,
                capability=capability,
                source="ecosystem_default",
            )

    return None


def dispatch_or_raise(
    agent_id: int,
    capability: str,
    db: Session,
    ecosystem_id: int,
    alias: Optional[str] = None,
) -> DispatchResult:
    """Same as ``dispatch`` but raises ``NoCapableProviderError`` instead
    of returning None."""
    result = dispatch(agent_id, capability, db, ecosystem_id, alias=alias)
    if result is not None:
        return result
    candidate_kinds = [c.kind for c in kinds_for_capability(capability)]
    raise NoCapableProviderError(
        capability=capability,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        kinds_checked=candidate_kinds,
    )


# ──────────────────────────────────────────────────────────────────────
# Internals
# ──────────────────────────────────────────────────────────────────────


def _find_agent_binding(
    db: Session,
    agent_id: int,
    cfg: ProviderKindConfig,
    alias: Optional[str] = None,
) -> Any:
    """Find the agent's binding row for this kind (if any).

    When ``alias`` is given, only bindings with a matching ``alias``
    column are returned. When ``alias`` is None, returns any binding
    (the first by SQL ordering).
    """
    Binding = cfg.binding_model_cls
    q = db.query(Binding).filter(getattr(Binding, "agent_id") == agent_id)
    if alias is not None:
        q = q.filter(getattr(Binding, "alias") == alias)
    return q.first()


def _used_override(binding: Any, cfg: ProviderKindConfig) -> bool:
    if cfg.binding_override_fk_attr is None:
        return False
    return getattr(binding, cfg.binding_override_fk_attr, None) is not None


def _resolve_provider_from_binding(
    db: Session, binding: Any, cfg: ProviderKindConfig
) -> Any:
    """Look up the actual provider row pointed to by a binding.

    Honors the override FK if set, else uses the primary FK.
    """
    Model = cfg.model_cls
    override_id = (
        getattr(binding, cfg.binding_override_fk_attr, None)
        if cfg.binding_override_fk_attr
        else None
    )
    if override_id is not None:
        return db.query(Model).filter(Model.id == override_id).first()
    primary_id = getattr(binding, cfg.binding_provider_fk_attr, None)
    if primary_id is None:
        return None
    return db.query(Model).filter(Model.id == primary_id).first()


def _ecosystem_default(
    db: Session, ecosystem_id: int, cfg: ProviderKindConfig
) -> Any:
    """Return the ecosystem's current default provider for this kind."""
    Model = cfg.model_cls
    return (
        db.query(Model)
        .filter(
            Model.ecosystem_id == ecosystem_id,
            Model.is_default.is_(True),
        )
        .first()
    )


# ──────────────────────────────────────────────────────────────────────
# Introspection helper used by the capability-listing endpoint
# ──────────────────────────────────────────────────────────────────────


def declared_capabilities_by_kind() -> Dict[str, List[str]]:
    """``{kind_slug: [capability, ...]}`` for the introspection endpoint
    to surface. Each kind's order matches its YAML declaration."""
    return {
        slug: list(cfg.declared_capabilities)
        for slug, cfg in load_all_kinds().items()
    }
