"""InstinctService — the reflex invocation rail for Instinct agents.

An Instinct is an agent whose identity is a closed output contract (see
``docs/architecture/INSTINCTS.md``). There are two execution rails:

- **Reflex** (this module): a single, cheap, constrained LLM call with NO
  conversation, NO message rows, NO graph, NO memory, NO tool selection. This
  is the "stepping point inside an ongoing turn or workflow" path — it is a
  plain function call on the caller's DB session, invocable from a parent
  agent's graph node, a workflow step, or an MCP tool.
- **Capable** (the existing ``SubAgentExecutor`` / ``summon_bot``): Bot and
  friends, which need tools and iteration. Not this module.

The reflex path mirrors ``modules.evals.judge.judge_response_llm`` — the proven
lightweight pattern — but generalises it over the contract registry and hardens
it for first-class use: cheapest-tier model resolution, cost attribution to the
Instinct itself, output validation against the contract, and a best-effort
timeline event. It never raises into the caller's turn: failures come back as
``InstinctResult(ok=False, error=...)``.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.services.instinct_contracts import InstinctContract, get_contract

logger = logging.getLogger(__name__)

# Marker conventions (kept in sync with docs/architecture/INSTINCTS.md and the
# seeded agent packages). An agent is an Instinct when it carries the settings
# block; the tag is the cheap discovery/filter signal.
INSTINCT_TAG = "instinct"
DEFAULT_TIER = "background"


# ---------------------------------------------------------------------------
# Classification helpers (also used by the API read model — §4 of the doc)
# ---------------------------------------------------------------------------


def spec_from_settings(settings: Any) -> Dict[str, Any]:
    """Return the ``settings.instinct`` block from a raw settings value, or {}."""
    if isinstance(settings, dict):
        spec = settings.get("instinct")
        if isinstance(spec, dict):
            return spec
    return {}


def classify_from_fields(settings: Any, tags: Any = None) -> str:
    """Compute the ``agent_class`` discriminator from raw settings/tags.

    The single source of truth for "is this an Instinct?", derivable without
    an ORM object so the API read model (AgentRead) and AgentSnapshot can both
    use it. ``settings.instinct`` is the authoritative marker; the tag is the
    cheap fallback signal. Returns ``"instinct"`` or ``"standard"``.
    """
    if spec_from_settings(settings):
        return "instinct"
    if tags:
        try:
            if INSTINCT_TAG in tags:
                return "instinct"
        except TypeError:
            pass
    return "standard"


def get_instinct_spec(agent: Any) -> Dict[str, Any]:
    """Return the ``settings.instinct`` block for an agent, or {}."""
    return spec_from_settings(getattr(agent, "settings", None))


def is_instinct(agent: Any) -> bool:
    """True when the agent is an Instinct (settings block present, or tag set)."""
    return classify_from_fields(
        getattr(agent, "settings", None), getattr(agent, "tags", None)
    ) == "instinct"


def classify_agent(agent: Any) -> str:
    """Computed ``agent_class`` discriminator for the API/frontend.

    Returns ``"instinct"`` or ``"standard"``. Kept here (not on the model) so
    the representation stays swappable without a schema change.
    """
    return classify_from_fields(
        getattr(agent, "settings", None), getattr(agent, "tags", None)
    )


def instinct_reflex_kind(agent: Any) -> Optional[str]:
    """The reflex contract kind for an agent, or None.

    Returns None for non-instincts AND for the capable-end Instinct (Bot),
    whose ``reflex`` flag is false / whose kind has no reflex contract.
    """
    spec = get_instinct_spec(agent)
    if not spec:
        return None
    if spec.get("reflex") is False:
        return None
    kind = spec.get("kind")
    return kind if get_contract(kind) else None


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class InstinctResult:
    ok: bool
    kind: Optional[str]
    slug: str
    output: Optional[Dict[str, Any]] = None
    raw: Optional[str] = None
    error: Optional[str] = None
    latency_ms: Optional[int] = None
    tier: Optional[str] = None
    model: Optional[str] = None
    provider: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "kind": self.kind,
            "slug": self.slug,
            "output": self.output,
            "error": self.error,
            "latency_ms": self.latency_ms,
            "tier": self.tier,
            "model": self.model,
            "provider": self.provider,
        }


# ---------------------------------------------------------------------------
# JSON extraction (tolerant — mirrors the evaluator judge's parser)
# ---------------------------------------------------------------------------


def _extract_json(raw: str) -> Optional[Dict[str, Any]]:
    """Tolerant parse: plain JSON, ```json fenced blocks, or first {...} block."""
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        nl = text.find("\n")
        if nl != -1:
            text = text[nl + 1:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[start: i + 1])
                    return parsed if isinstance(parsed, dict) else None
                except Exception:
                    return None
    return None


# ---------------------------------------------------------------------------
# Prompt assembly (minimal — the Instinct's seeded instructions ARE the spec)
# ---------------------------------------------------------------------------


def _build_system_prompt(agent: Any, contract: InstinctContract) -> str:
    parts = [
        getattr(agent, "persona", None),
        getattr(agent, "instructions", None),
        contract.directive,
    ]
    return "\n\n".join(p.strip() for p in parts if p and str(p).strip())


def _build_user_message(typed_input: Dict[str, Any], contract: InstinctContract) -> str:
    payload = json.dumps(typed_input, indent=2, ensure_ascii=False, default=str)
    return f"Input:\n{payload}\n\n{contract.directive}"


# ---------------------------------------------------------------------------
# Output validation
# ---------------------------------------------------------------------------


def _validate_output(
    contract: InstinctContract,
    parsed: Dict[str, Any],
    typed_input: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate ``parsed`` against the contract model. Raises on violation."""
    model = contract.output_model.model_validate(parsed)
    validated = model.model_dump()

    # Router enforces the dynamic, caller-supplied label set.
    if contract.kind == "router":
        labels = [str(x) for x in (typed_input.get("labels") or [])]
        if labels and validated.get("label") not in labels:
            raise ValueError(
                f"router returned label {validated.get('label')!r} "
                f"which is not one of {labels}"
            )
    return validated


# ---------------------------------------------------------------------------
# Agent resolution
# ---------------------------------------------------------------------------


def _resolve_instinct_agent(db: Session, slug: str):
    """Resolve an Instinct agent by slug. Slug is globally unique on the model."""
    from modules.models import Agent

    return db.query(Agent).filter(Agent.slug == slug).first()


# ---------------------------------------------------------------------------
# Audit (best-effort)
# ---------------------------------------------------------------------------


def _audit(db: Session, agent: Any, result: InstinctResult, caller_agent_id: Optional[int]) -> None:
    try:
        from modules.timeline.emitters import emit_agent_event

        emit_agent_event(
            agent_id=agent.id,
            event_type="instinct_invoked",
            data={
                "instinct_slug": result.slug,
                "kind": result.kind,
                "ok": result.ok,
                "error": result.error,
                "latency_ms": result.latency_ms,
                "tier": result.tier,
                "model": result.model,
                "caller_agent_id": caller_agent_id,
            },
            db=db,
        )
    except Exception as exc:  # never let audit failure break a reflex
        logger.debug("[INSTINCT] audit emit failed for %s: %s", result.slug, exc)


# ---------------------------------------------------------------------------
# Plugin-scorer delegation (deterministic instincts)
# ---------------------------------------------------------------------------


def _invoke_via_plugin_scorer(
    db: Session,
    agent: Any,
    slug: str,
    kind: Optional[str],
    contract: InstinctContract,
    scorer: str,
    typed_input: Dict[str, Any],
    caller_agent_id: Optional[int],
) -> "InstinctResult":
    """Compute an instinct's output via a tenant plugin instead of the LLM.

    ``scorer`` is ``"plugin:<slug>.<entry_point>"``. The plugin runs sandboxed;
    its output is mapped to the contract shape (the ``*_score`` value becomes
    ``score`` for the ``metric`` contract) and validated. Zero LLM cost.
    """
    started = time.perf_counter()
    ref = scorer[len("plugin:"):]
    if "." not in ref:
        return InstinctResult(ok=False, kind=kind, slug=slug, error=f"invalid_plugin_scorer:{scorer!r}")
    plugin_slug, entry_point = ref.split(".", 1)

    try:
        from modules.services.plugin_runtime import PluginRuntime

        pres = PluginRuntime(db).invoke(
            plugin_slug, entry_point, typed_input, ecosystem_id=agent.ecosystem_id
        )
    except Exception as exc:
        result = InstinctResult(ok=False, kind=kind, slug=slug, error=f"plugin_scorer_failed: {exc}")
        _audit(db, agent, result, caller_agent_id)
        return result

    latency_ms = int((time.perf_counter() - started) * 1000)
    if not pres.ok:
        result = InstinctResult(
            ok=False, kind=kind, slug=slug,
            error=f"plugin_scorer: {pres.error}", latency_ms=latency_ms,
        )
        _audit(db, agent, result, caller_agent_id)
        return result

    # Map the plugin output to the contract shape: surface a ``*_score`` value as
    # ``score`` when the contract expects it (the metric contract).
    out = dict(pres.output or {})
    if "score" not in out:
        score_val = next((v for k, v in out.items() if k.endswith("_score")), None)
        if score_val is not None:
            out["score"] = score_val

    try:
        validated = _validate_output(contract, out, typed_input)
    except Exception as exc:
        result = InstinctResult(
            ok=False, kind=kind, slug=slug, raw=str(out)[:500],
            error=f"contract_violation: {exc}", latency_ms=latency_ms,
        )
        _audit(db, agent, result, caller_agent_id)
        return result

    result = InstinctResult(
        ok=True, kind=kind, slug=slug, output=validated, latency_ms=latency_ms,
        tier="plugin", model=f"plugin:{plugin_slug}.{entry_point}", provider="plugin",
    )
    _audit(db, agent, result, caller_agent_id)
    return result


# ---------------------------------------------------------------------------
# The reflex invocation
# ---------------------------------------------------------------------------


def invoke_instinct(
    db: Session,
    slug: str,
    typed_input: Dict[str, Any],
    *,
    caller_agent_id: Optional[int] = None,
    caller_conversation_id: Optional[int] = None,
    tier: Optional[str] = None,
    billing_ecosystem_id: Optional[int] = None,
) -> InstinctResult:
    """Invoke a reflex Instinct: one constrained LLM call, no conversation.

    Args:
        db: open DB session (the caller's — nothing is committed here except a
            best-effort timeline event).
        slug: the Instinct agent's slug (e.g. "gonogo").
        typed_input: the thing to judge/route/react-to. For ``router`` it must
            include a ``labels`` list.
        caller_agent_id: the agent invoking this Instinct (for audit + cost).
        caller_conversation_id: the parent conversation, if any (cost trace).
        tier: override the model tier (default: spec tier, else "background").

    Returns:
        InstinctResult. Never raises into the caller — failures are returned.
    """
    agent = _resolve_instinct_agent(db, slug)
    if agent is None:
        return InstinctResult(ok=False, kind=None, slug=slug, error="instinct_not_found")

    # Respect the degradation system — never auto-run a disabled agent.
    if not getattr(agent, "enabled", True):
        return InstinctResult(ok=False, kind=None, slug=slug, error="instinct_disabled")

    spec = get_instinct_spec(agent)
    kind = spec.get("kind")
    contract = get_contract(kind)
    if contract is None:
        return InstinctResult(
            ok=False, kind=kind, slug=slug,
            error=f"no_reflex_contract_for_kind:{kind!r}",
        )
    if spec.get("reflex") is False:
        return InstinctResult(
            ok=False, kind=kind, slug=slug,
            error="not_a_reflex_instinct (use the SubAgentExecutor rail)",
        )

    # Plugin scorer: settings.instinct.scorer = "plugin:<slug>.<entry_point>"
    # computes the instinct's output deterministically via a tenant plugin
    # instead of an LLM. The plugin output is mapped to the contract shape and
    # validated. See docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
    scorer = spec.get("scorer")
    if isinstance(scorer, str) and scorer.startswith("plugin:"):
        return _invoke_via_plugin_scorer(
            db, agent, slug, kind, contract, scorer, typed_input, caller_agent_id
        )

    eco_id = agent.ecosystem_id
    tier_name = (tier or spec.get("tier") or DEFAULT_TIER)

    # Resolve the model. Instinct packages deliberately omit an explicit model
    # (no hardcoded model names in YAML — see CLAUDE.md), so the cheapest tier
    # is resolved here at call time, falling back to the ecosystem's configured
    # text_generation model via the cascade. Fail-closed to the agent's own
    # columns last.
    provider, model = agent.provider, agent.model
    try:
        from modules.providers.unified_model_resolver import get_unified_resolver

        resolver = get_unified_resolver()
        override = resolver.resolve_tier_override(eco_id, agent.id, tier_name)
        if override:
            provider, model = override
        if not provider or not model:
            provider = provider or resolver.get_provider_for_capability(
                eco_id, agent_id=agent.id, capability="text_generation"
            )
            model = model or resolver.get_model_for_capability(
                eco_id, agent_id=agent.id, capability="text_generation"
            )
    except Exception as exc:
        logger.debug("[INSTINCT] model resolution for %s: %s", slug, exc)

    system_prompt = _build_system_prompt(agent, contract)
    user_message = _build_user_message(typed_input, contract)

    started = time.perf_counter()
    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.factory import get_llm_client
        from modules.providers.litellm_cost_callback import call_context

        cfg = CascadingConfigManager(db).get_all_settings_for_ecosystem(eco_id)
        llm = get_llm_client(
            provider=provider,
            cfg=cfg,
            ecosystem_id=eco_id,
            agent_id=agent.id,
            model=model,
        )
        with call_context(
            # Attribute cost to the CALLER ecosystem when provided (e.g. a tenant
            # gutcheck consuming a platform instinct), else the instinct's home eco.
            ecosystem_id=billing_ecosystem_id or eco_id,
            agent_id=agent.id,
            conversation_id=caller_conversation_id,
            is_platform_agent_call=bool(getattr(agent, "is_platform_agent", False)),
            operation=f"instinct.{kind}",
            extra_metadata={
                "instinct_slug": slug,
                "caller_agent_id": caller_agent_id,
                "billing_ecosystem_id": billing_ecosystem_id,
            },
        ):
            raw = llm.chat([
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ]) or ""
    except Exception as exc:
        logger.warning("[INSTINCT] %s invocation failed: %s", slug, exc)
        result = InstinctResult(
            ok=False, kind=kind, slug=slug, error=f"invocation_failed: {exc}",
            tier=tier_name, model=model, provider=provider,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        _audit(db, agent, result, caller_agent_id)
        return result

    latency_ms = int((time.perf_counter() - started) * 1000)

    parsed = _extract_json(raw)
    if parsed is None:
        result = InstinctResult(
            ok=False, kind=kind, slug=slug, raw=raw[:500],
            error="unparseable_output", latency_ms=latency_ms,
            tier=tier_name, model=model, provider=provider,
        )
        _audit(db, agent, result, caller_agent_id)
        return result

    try:
        validated = _validate_output(contract, parsed, typed_input)
    except Exception as exc:
        result = InstinctResult(
            ok=False, kind=kind, slug=slug, raw=raw[:500],
            error=f"contract_violation: {exc}", latency_ms=latency_ms,
            tier=tier_name, model=model, provider=provider,
        )
        _audit(db, agent, result, caller_agent_id)
        return result

    result = InstinctResult(
        ok=True, kind=kind, slug=slug, output=validated, raw=raw[:500],
        latency_ms=latency_ms, tier=tier_name, model=model, provider=provider,
    )
    _audit(db, agent, result, caller_agent_id)
    return result


def list_instincts(db: Session, *, reflex_only: bool = False) -> List[Any]:
    """List Instinct agents (admin/platform + any tenant ones). Cheap helper."""
    from modules.models import Agent

    agents = db.query(Agent).all()
    out = []
    for a in agents:
        if not is_instinct(a):
            continue
        if reflex_only and instinct_reflex_kind(a) is None:
            continue
        out.append(a)
    return out
