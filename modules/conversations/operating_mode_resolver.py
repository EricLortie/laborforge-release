"""Runtime resolver for agent operating modes (Capability A / A7).

Resolves the active OperatingMode for a turn from ``conversation_metadata``, gated
by the agent's ``mode_policy`` — mirroring the model_tier override chain
(``resolve_tier_override`` gated by ``model_override_policy``). Fail-closed: an
unknown or forbidden mode resolves to ``None`` (no mode applied = current
behavior).

A mode **narrows, never grants**. The caller (``graph_factory._get_agent_tools``)
intersects the resolved mode's ``tool_policy.allowed_tools`` with the agent's
existing tool surface via ``modules.agents.lifecycle.is_tool_allowed`` — this
module only *resolves* the mode and exposes the narrowing patterns.

A third resolution layer (after an explicit mode and the agent's own default) is the
per-ecosystem, public-vs-private **context default** (``resolve_context_default_mode``,
backed by ``CascadingConfigManager.get_operating_modes_config``): a public/anonymous
chat boots into a constrained, pinned read-only posture by default; an authenticated
chat gets the full surface. See docs/architecture/OPERATING_MODE_DEFAULTS.md.

See docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md (Part III, A7).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Public/anonymous chats must never silently fall back to the FULL tool surface. When a
# public conversation's configured default mode is missing or forbidden, the resolver
# floors at this read-only mode (fail-TIGHT). Private/authenticated contexts fail OPEN
# (no mode = full surface; trusted). See docs/architecture/OPERATING_MODE_DEFAULTS.md.
PUBLIC_FAILSAFE_MODE = "investigate"


def _mode_policy(agent: Any) -> Any:
    """Read the agent's mode_policy from settings (no migration; mirrors the
    model_override_policy pattern)."""
    settings = getattr(agent, "settings", None) or {}
    if isinstance(settings, dict):
        return settings.get("mode_policy")
    return None


def is_mode_allowed_for_agent(agent: Any, slug: str) -> bool:
    """Whether the agent's ``mode_policy`` permits entering mode ``slug``.

    Policy (``agent.settings["mode_policy"]``):
      - ``None`` / ``"allow"`` (default): any mode is permitted.
      - ``"deny"``: modes are disabled for this agent.
      - ``{"allowlist": [slugs]}``: only those slugs are permitted.

    Any other shape is treated as fail-closed (deny).
    """
    if not slug:
        return False
    policy = _mode_policy(agent)
    if policy in (None, "allow"):
        return True
    if policy == "deny":
        return False
    if isinstance(policy, dict):
        allowed = policy.get("allowlist")
        if isinstance(allowed, list):
            return slug in allowed
        # A dict carrying only config (default / pinned) and NO allowlist is not a
        # restriction — permit any mode (B-2). An ``allowlist`` is the only
        # deny-by-omission shape; ``"deny"`` (the string) is the explicit block.
        return True
    return False


def default_mode_for_agent(agent: Any) -> Optional[str]:
    """The agent's default operating-mode slug (B-2), or ``None``.

    An agent may declare ``agent.settings["mode_policy"]["default"]`` to **boot
    into** a mode: when a conversation carries no explicit ``operating_mode``, the
    resolver (and the control-tool gate) fall back to this default. Combined with a
    pin, "boots into ``respond``, pinned" is the complete customer-facing contract.

    Returns the default only if it is also permitted by the agent's own
    ``mode_policy`` (a default contradicting an allowlist is ignored, never silently
    forced). ``None`` when no default is set or the policy is not a dict.
    """
    policy = _mode_policy(agent)
    if not isinstance(policy, dict):
        return None
    default = policy.get("default")
    if isinstance(default, str) and default.strip():
        slug = default.strip()
        return slug if is_mode_allowed_for_agent(agent, slug) else None
    return None


def _lookup_mode(db: Any, agent: Any, slug: Optional[str]) -> Optional[Any]:
    """Look an OperatingMode up by slug — the agent's ecosystem first, then the
    system scope (``owner_ecosystem_id IS NULL``). ``None`` on miss / no slug / no db."""
    if not slug or db is None:
        return None
    from modules.models import OperatingMode

    eco_id = getattr(agent, "ecosystem_id", None)
    mode = None
    if eco_id is not None:
        mode = (
            db.query(OperatingMode)
            .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id == eco_id)
            .first()
        )
    if mode is None:
        mode = (
            db.query(OperatingMode)
            .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id.is_(None))
            .first()
        )
    return mode


def _is_public_context(conversation: Any) -> bool:
    """Whether this turn is a PUBLIC/anonymous exposure vs an authenticated member chat.

    Public when an anonymous visitor drives it (``conversation_metadata['guest_session_id']``)
    or the conversation is world-readable (``access_level == 'public'``). ``'authenticated'``
    (a logged-in non-member) is treated as PRIVATE. Pure read of the conversation object.
    """
    if conversation is None:
        return False
    meta = getattr(conversation, "conversation_metadata", None)
    if isinstance(meta, dict) and meta.get("guest_session_id"):
        return True
    access = (getattr(conversation, "access_level", None) or "").strip().lower()
    return access == "public"


def resolve_context_default_mode(
    db: Any, agent: Any, conversation: Any
) -> "tuple[Optional[Any], bool]":
    """The cascading public/private DEFAULT mode for this turn — ``(mode, pinned)``.

    The third resolution layer (after an explicit ``operating_mode`` and the agent's
    own ``mode_policy['default']``): reads the agent ecosystem's
    ``operating_modes.default_public`` / ``default_private`` (cascading ecosystem ->
    admin -> platform defaults, via ``CascadingConfigManager.get_operating_modes_config``)
    keyed by whether the turn is public.

    Fail-safe is **asymmetric**: a public agent must never end up on the full tool
    surface by misconfiguration, so if its *configured* mode is missing or forbidden
    this floors at ``PUBLIC_FAILSAFE_MODE`` (read-only), pinned. Private contexts fail
    OPEN (``(None, False)`` = full surface; trusted). When NO public mode is configured
    for the ecosystem (rollout not yet enabled), public is left unconstrained too — the
    feature is opt-in per ecosystem. ``pinned`` is only ever ``True`` when a mode is
    actually returned. Never raises.
    """
    if db is None or agent is None or conversation is None:
        return None, False
    try:
        is_public = _is_public_context(conversation)
        eco_id = getattr(agent, "ecosystem_id", None)
        if eco_id is None:
            return None, False
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db).get_operating_modes_config(eco_id) or {}
        entry = cfg.get("default_public" if is_public else "default_private")
        slug: Optional[str] = None
        pinned = is_public  # public defaults to pinned unless the config overrides it
        if isinstance(entry, str):
            slug = entry.strip() or None
        elif isinstance(entry, dict):
            raw = entry.get("mode")
            slug = raw.strip() if isinstance(raw, str) and raw.strip() else None
            if entry.get("pinned") is not None:
                pinned = bool(entry.get("pinned"))

        mode = (
            _lookup_mode(db, agent, slug)
            if (slug and is_mode_allowed_for_agent(agent, slug))
            else None
        )
        if mode is None and is_public and slug:
            # A CONFIGURED public mode that won't resolve (missing / forbidden) must not
            # silently widen to the full surface — floor at read-only, pinned. When NO
            # public mode is configured for the ecosystem, public is left unconstrained:
            # the feature is opt-in per ecosystem (see get_operating_modes_config).
            mode = _lookup_mode(db, agent, PUBLIC_FAILSAFE_MODE)
            pinned = True
        return mode, (pinned and mode is not None)
    except Exception as exc:  # never break the turn
        logger.warning("resolve_context_default_mode failed: %s", exc)
        return None, False


def is_mode_pinned(
    agent: Any,
    conversation_metadata: Optional[Dict[str, Any]],
    slug: Optional[str],
    conversation: Any = None,
    db: Any = None,
) -> bool:
    """Whether the active mode is **pinned** — the agent cannot exit or switch it itself.

    A pinned mode withholds the ``enter_mode`` / ``exit_mode`` control tools (in
    ``graph_factory._build_operating_mode_tools``), so the agent is locked to the
    mode's scope until an **external** actor changes it: the operator mode-set
    endpoint, a schedule, a supervisor, or an approved escalation (Wave C). This is
    the *enforced* (vs. cooperative) posture for untrusted / customer-facing agents.

    Three sources pin — any is sufficient:
      1. **Per-conversation:** ``conversation_metadata["operating_mode_pinned"] is True``
         (written by the operator endpoint / schedule / supervisor at activation).
      2. **Per-agent policy:** ``agent.settings["mode_policy"]["pinned"]`` lists ``slug``.
      3. **Context default:** the active mode came from a *pinned* public/private context
         default (e.g. a public chat's read-only floor) — requires ``conversation`` + ``db``.

    Fail-SAFE default is **not pinned** (cooperative — today's behavior). Pinning
    traps the agent, so it must be an explicit opt-in, never inferred or defaulted:
    a bug here should leave the agent *free*, not *stuck*.

    Pure for sources 1–2 (no DB); source 3 reads the cascading context default.
    """
    if not slug:
        return False
    meta = conversation_metadata if isinstance(conversation_metadata, dict) else {}
    if meta.get("operating_mode_pinned") is True:
        return True
    policy = _mode_policy(agent)
    if isinstance(policy, dict):
        pinned = policy.get("pinned")
        if isinstance(pinned, list) and slug in pinned:
            return True
    # A pinned context default (e.g. a public chat's read-only floor) also pins, even
    # though no metadata flag or mode_policy lists it — so a public agent can't escape.
    if conversation is not None and db is not None:
        try:
            ctx_mode, ctx_pinned = resolve_context_default_mode(db, agent, conversation)
            if ctx_pinned and getattr(ctx_mode, "slug", None) == slug:
                return True
        except Exception:
            pass
    return False


def resolve_operating_mode(
    db: Any,
    agent: Any,
    conversation_metadata: Optional[Dict[str, Any]],
    conversation: Any = None,
) -> Optional[Any]:
    """Resolve the active OperatingMode for this turn, or ``None``.

    Precedence, most-specific wins: (1) an explicit ``operating_mode`` slug in
    ``conversation_metadata`` (UI selector / orchestration / escalation); (2) the
    agent's own ``mode_policy['default']`` (B-2 boot mode); (3) — when ``conversation``
    is supplied — the ecosystem's cascading public/private context default
    (``resolve_context_default_mode``); (4) ``None`` (no mode = full surface).

    Each candidate slug is gated by the agent's ``mode_policy`` and looked up in the
    agent's ecosystem then the system scope. Fail-closed on any miss/error — except a
    PUBLIC context, which fails *tight* to a read-only floor (see
    ``resolve_context_default_mode``). Backward-compatible: callers that don't pass
    ``conversation`` get the original explicit+agent-default behavior unchanged.
    """
    try:
        slug = (conversation_metadata or {}).get("operating_mode")
        if not slug and agent is not None:
            slug = default_mode_for_agent(agent)  # B-2: boot into the agent's default mode

        # (1)/(2): an explicit or agent-default slug, when permitted and found, wins.
        if slug and agent is not None and db is not None:
            if is_mode_allowed_for_agent(agent, slug):
                mode = _lookup_mode(db, agent, slug)
                if mode is not None:
                    return mode
                logger.info(
                    "operating_mode %r not found (eco=%s); trying context default",
                    slug, getattr(agent, "ecosystem_id", None),
                )
            else:
                logger.info(
                    "operating_mode %r refused for agent %s by mode_policy; trying context default",
                    slug, getattr(agent, "id", None),
                )

        # (3): cascading public/private context default — only when the conversation is
        # available to read the context from. Also the public fail-tight floor.
        if conversation is not None:
            mode, _pinned = resolve_context_default_mode(db, agent, conversation)
            return mode

        return None
    except Exception as exc:  # fail-closed — a resolver error must never break the turn
        logger.warning("resolve_operating_mode failed (no mode applied): %s", exc)
        return None


def mode_allowed_tool_patterns(mode: Any) -> Optional[List[str]]:
    """The allowed-tool patterns a *strict* mode narrows the surface to, or ``None``.

    ``None`` means "do not filter" — i.e. the mode is advisory, or declares no
    ``tool_policy.allowed_tools``. The caller passes these patterns to
    ``is_tool_allowed`` for the final intersection (modes only narrow).
    """
    if mode is None:
        return None
    if getattr(mode, "enforcement", "strict") == "advisory":
        return None
    tool_policy = getattr(mode, "tool_policy", None) or {}
    if not isinstance(tool_policy, dict):
        return None
    allowed = tool_policy.get("allowed_tools")
    if isinstance(allowed, list) and allowed:
        return allowed
    return None


def scope_tools_to_mode(tools: List[Any], mode: Any) -> "tuple[List[Any], bool]":
    """Narrow ``tools`` to the strict mode's allowed-tool allowlist.

    Returns ``(scoped_tools, applied)``. ``applied`` is ``False`` and ``tools`` is
    returned unchanged when the mode is advisory, ``None``, or declares no
    ``allowed_tools`` (i.e. ``mode_allowed_tool_patterns`` yields ``None``) — the
    "do not filter" signal. Otherwise a tool is kept only if its name matches the
    mode's allowlist via ``is_tool_allowed`` — the same matcher lifecycle
    restrictions use. Modes only ever **narrow**: the result is always a subset of
    the input, never a superset (least-privilege; no tool is granted back).

    Pure (no DB, no I/O) so the hot-path scoping logic is unit-testable in
    isolation from ``graph_factory._get_agent_tools``.
    """
    patterns = mode_allowed_tool_patterns(mode)
    if not patterns:
        return tools, False
    from modules.agents.lifecycle import is_tool_allowed

    scoped = [
        t
        for t in tools
        if is_tool_allowed(tool_name=getattr(t, "name", ""), allowed=patterns)
    ]
    return scoped, True


# ---------------------------------------------------------------------------
# Structural scoping (Wave B): a strict mode also narrows JOBS, CAPABILITIES,
# and WORKFLOWS — not just tools. These mirror the tool_policy primitives above
# (strict-gated, narrow-only, fail-soft) and are wired into
# graph_factory._get_agent_tools behind an opt-in per-ecosystem flag.
# ---------------------------------------------------------------------------

def structural_scoping_enabled(db: Any, ecosystem_id: Optional[int]) -> bool:
    """Whether an ecosystem has opted into enforcing a strict mode's STRUCTURAL
    policies (``job_policy`` / ``capability_policy`` / ``workflow_policy``) at
    runtime — not just ``tool_policy``.

    Opt-in per ecosystem via
    ``ecosystem.settings["operating_modes"]["enforce_structural_scoping"] = true``
    (rides the existing cascading ``operating_modes`` config). Default **OFF**:
    today's behavior (only ``tool_policy`` is enforced) is preserved until a
    tenant explicitly enables it. Fail-soft ``False`` so a config error can never
    silently widen *or* break a turn.
    """
    if db is None or ecosystem_id is None:
        return False
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db).get_operating_modes_config(int(ecosystem_id)) or {}
        return bool(cfg.get("enforce_structural_scoping", False))
    except Exception as exc:  # never break the turn
        logger.debug("structural_scoping_enabled check failed: %s", exc)
        return False


def _mode_is_strict(mode: Any) -> bool:
    """A mode enforces (filters) only when present and not ``advisory``."""
    return mode is not None and getattr(mode, "enforcement", "strict") != "advisory"


def _mode_allowlist(mode: Any, policy_attr: str, key: str) -> Optional[List[str]]:
    """A strict mode's narrowing allowlist from ``getattr(mode, policy_attr)[key]``,
    or ``None`` ("do not filter") when the mode is advisory / missing the policy /
    declares an empty list. Generalizes ``mode_allowed_tool_patterns``.
    """
    if not _mode_is_strict(mode):
        return None
    policy = getattr(mode, policy_attr, None) or {}
    if not isinstance(policy, dict):
        return None
    vals = policy.get(key)
    if isinstance(vals, list) and vals:
        return [str(v).strip() for v in vals if str(v or "").strip()]
    return None


def mode_allowed_job_categories(mode: Any) -> Optional[List[str]]:
    """A strict mode's ``job_policy.allowed_job_categories``, or ``None`` (no filter)."""
    return _mode_allowlist(mode, "job_policy", "allowed_job_categories")


def mode_allowed_capabilities(mode: Any) -> Optional[List[str]]:
    """A strict mode's ``capability_policy.allowed_capabilities``, or ``None`` (no filter)."""
    return _mode_allowlist(mode, "capability_policy", "allowed_capabilities")


def mode_allowed_workflow_categories(mode: Any) -> Optional[List[str]]:
    """A strict mode's ``workflow_policy.categories_allowed``, or ``None`` (no filter).

    NOTE: the runtime workflow surface is built outside graph_factory's tool
    assembly (the workflow discovery/invocation path), so this primitive is
    provided for that wiring but is not yet consumed there — see
    docs/architecture/CHAT_UX_REFINEMENT_PLAN.md (Phase 5 follow-up).
    """
    return _mode_allowlist(mode, "workflow_policy", "categories_allowed")


def job_category_allowed(category: Optional[str], allowed_categories: Optional[List[str]]) -> bool:
    """Whether a job of ``category`` survives a mode's allowed-category narrowing.

    ``allowed_categories is None`` → no filtering (keep). A blank/unknown category
    fails **OPEN** (kept): this opt-in v1 favors not silently dropping a job whose
    category we couldn't read over a strict lock; callers log when it happens.
    """
    if allowed_categories is None:
        return True
    cat = (category or "").strip()
    if not cat:
        return True  # fail-open on unknown category
    return cat in allowed_categories


def scope_capabilities_to_mode(capabilities: List[Any], mode: Any) -> "tuple[List[Any], bool]":
    """Narrow an agent's declared ``capabilities`` to a strict mode's
    ``capability_policy.allowed_capabilities``. Returns ``(scoped, applied)``.

    ``applied`` is ``False`` and ``capabilities`` returned unchanged when the mode
    is advisory / ``None`` / declares no ``allowed_capabilities``. Otherwise a
    capability is kept only if the mode's allowlist permits it under the taxonomy's
    exact / category / wildcard / global semantics (so an allowlist entry like
    ``media`` or ``media.*`` keeps ``media.generate_image``). Narrow-only.
    """
    allowed = mode_allowed_capabilities(mode)
    if not allowed:
        return capabilities, False
    from modules.agents.modality_registry import capability_satisfied

    scoped = [c for c in capabilities if capability_satisfied(str(c), allowed)]
    return scoped, True
