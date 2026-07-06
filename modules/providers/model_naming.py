"""Shared model-id naming helpers for ``ProviderModel`` catalog lookups.

OpenRouter (and some providers) store vendor-prefixed model ids
("deepseek/deepseek-v4-pro") in the catalog, while agents are configured with
the bare, canonical id ("deepseek-v4-pro"). Any exact ``(provider, model_name)``
lookup against ``ProviderModel`` therefore misses for those agents and silently
falls back to wrong metadata — most painfully a tiny heuristic context window
(16k instead of the real 1M), which floored the prompt budget at 4096 and
truncated every agent's prompt (see #909). 16 of 17 agents hit this.

This mirrors ``lifecycle.validators.agent_model.provider_model_snapshot_match``,
which already solved the identical mismatch for the ``ProviderModelSnapshot``
table. Catalog (``ProviderModel``) read-paths must share THIS one matcher rather
than each re-rolling exact-match-plus-ad-hoc-fallback — the recurring lesson
from #780: when ≥2 paths resolve model ids, they must share a matcher.

Use it ONLY on resolve/read paths. Upsert / sync / admin-update-by-id paths
must keep exact ``(provider, model_name)`` matching — there you are addressing
one specific catalog row by its canonical id and a fuzzy match could clobber
the wrong row.
"""

from __future__ import annotations


def bare_model_name(model: str) -> str:
    """Return the vendor-prefix-stripped model id.

    The segment after the last ``/`` — ``deepseek/deepseek-v4-pro`` →
    ``deepseek-v4-pro``; an already-bare id is returned unchanged; falsy input
    yields ``""``.
    """
    return (model or "").rsplit("/", 1)[-1]


def provider_model_match(model: str):
    """SQLAlchemy filter matching a ``ProviderModel`` row to ``model`` by exact
    ``model_id`` / ``model_name`` OR by vendor-prefix-insensitive bare name.

    Callers MUST still scope the query to a single ``provider`` (and any
    availability filter) exactly as the snapshot matcher requires: a bare-name
    match can then only resolve within that provider's own catalog, so it
    cannot smuggle in a genuinely-absent model id.
    """
    from sqlalchemy import func, or_

    from modules.models import ProviderModel

    bare = bare_model_name(model)
    return or_(
        ProviderModel.model_id == model,
        ProviderModel.model_name == model,
        func.regexp_replace(ProviderModel.model_id, "^.*/", "") == bare,
        func.regexp_replace(ProviderModel.model_name, "^.*/", "") == bare,
    )


def canonical_breaker_model(model):
    """Canonical bare-native key for a circuit-breaker / health-metric row.

    Mirrors ``bare_model_name`` but PRESERVES ``None`` — the provider-level
    circuit breaker is keyed ``(provider, model=None, ecosystem_id=None)`` and
    must not collapse to ``""``. Used at the breaker *write* boundary
    (``ProviderHealthService.record_call``) so one logical model maps to one
    breaker key regardless of whether the call path passed the bare id
    ("deepseek-v4-pro") or the provider-routed id ("deepseek/deepseek-v4-pro").

    Read/credit paths that must match breakers keyed under EITHER form (e.g.
    the health probe's ``record_probe_result``) deliberately do NOT use this —
    they match leniently across both forms instead.
    """
    return bare_model_name(model) if model else model
