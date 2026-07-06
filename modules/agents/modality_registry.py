"""Capability → user-facing modality registry (chat UX Phase 3).

Single source of truth mapping the agent capability taxonomy
(`imports/packages/platform/system/capability_taxonomy.yaml` — the
``category.action`` strings stored on ``Agent.capabilities``) onto the
user-facing "modalities" a person can pick when starting a conversation. The
radial composer bubbles and the conversation-start launchpad both read from
here so they surface a consistent set.

This module is intentionally dependency-light (stdlib only): it holds the
registry *and* the pure decision logic (``evaluate_modalities``) so the bulk of
the behaviour is unit-testable without the ORM. The DB-bound gathering of an
agent's declared capabilities, runnable tool surface, fusion grant, etc. lives
in ``modules.services.agent_modality_service`` and calls into here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

# How a modality is gated to an agent:
#   "always"   — always available (plain text chat)
#   "tool"     — needs the capability AND a real tool backing it in the agent's
#                resolved surface (the strong, no-dead-tiles gate)
#   "declared" — needs the capability declared on the agent (no tool-surface
#                check; for ambient traits like memory)
#   "fusion"   — the multi-model deliberation grant (checked separately)
#   "manual"   — the service decides via a named predicate (e.g. voice config)
GateKind = str


@dataclass(frozen=True)
class Modality:
    key: str
    label: str
    icon: str  # icon hint; the frontend maps it to a GameTheme/Tabler glyph
    gate: GateKind
    capabilities: Tuple[str, ...] = ()
    description: str = ""
    # Optional launch hints, wired in Phase 4 (kept nullable here so Phase 3
    # stays "what can this agent do", not "what does picking it do").
    operating_mode: Optional[str] = None
    presentation_mode: Optional[str] = None
    manual_check: Optional[str] = None  # predicate name when gate == "manual"
    # True when this is a conversation START mode a person picks (chat / voice /
    # image / video). The launchpad shows ONLY start modes; the rest of the
    # registry (memory, web search, deep research, documents, code, email,
    # ask-a-panel, analyze-image) are capabilities the agent exercises *within* a
    # conversation, not things a human selects up front.
    start_mode: bool = False


MODALITY_REGISTRY: Tuple[Modality, ...] = (
    Modality(
        key="chat", label="Chat", icon="message", gate="always",
        description="Just talk to the agent.", start_mode=True,
    ),
    Modality(
        key="voice", label="Voice", icon="microphone", gate="manual",
        manual_check="voice", presentation_mode="voice",
        description="Talk out loud in a live voice session.", start_mode=True,
    ),
    Modality(
        key="web_search", label="Web search", icon="search", gate="tool",
        capabilities=("knowledge.web_search",),
        description="Quick grounded answers from the web.",
    ),
    Modality(
        key="deep_research", label="Deep research", icon="telescope", gate="tool",
        capabilities=("web.browse", "web.extract", "web.screenshot"),
        description="Browse and synthesize across multiple sources.",
    ),
    Modality(
        key="generate_image", label="Generate image", icon="photo", gate="tool",
        capabilities=("media.generate_image",),
        description="Create images from a prompt.", start_mode=True,
    ),
    Modality(
        key="analyze_image", label="Analyze image", icon="photo-scan", gate="tool",
        capabilities=("media.analyze_image", "media.extract_text"),
        description="Describe or extract text from images you attach.",
    ),
    Modality(
        key="generate_video", label="Generate video", icon="video", gate="tool",
        capabilities=("media.generate_video",),
        description="Create short videos from a prompt.", start_mode=True,
    ),
    Modality(
        key="documents", label="Documents", icon="file-text", gate="tool",
        capabilities=("content.search", "content.read", "content.summarize"),
        description="Work over documents and knowledge.",
    ),
    Modality(
        key="code", label="Code", icon="code", gate="tool",
        capabilities=("integration.code", "terminal.execute"),
        description="Run and reason about code.",
    ),
    Modality(
        key="email", label="Email", icon="mail", gate="tool",
        capabilities=("communication.email",),
        description="Draft and send email.",
    ),
    Modality(
        key="deliberate", label="Ask a panel", icon="users", gate="fusion",
        description="Get a multi-model deliberation on a hard question.",
    ),
    Modality(
        key="memory", label="Memory", icon="brain", gate="declared",
        capabilities=("memory.persist", "memory.recall"),
        description="Remembers across conversations.",
    ),
)


def _category(cap: str) -> str:
    return cap.split(".", 1)[0] if "." in cap else cap


def capability_satisfied(required: str, owned: Iterable[str]) -> bool:
    """Whether ``required`` (a concrete ``category.action`` string) is granted by
    ``owned``, honoring the taxonomy's wildcard / category grants: exact match,
    a bare category grant (``media``), a wildcard (``media.*``), or global ``*``.
    """
    if not required:
        return False
    owned_set = {str(c).strip() for c in owned if str(c or "").strip()}
    if "*" in owned_set:
        return True
    if required in owned_set:
        return True
    cat = _category(required)
    if cat in owned_set:
        return True
    if f"{cat}.*" in owned_set:
        return True
    return False


def modality_capabilities_satisfied(modality: Modality, owned: Iterable[str]) -> bool:
    """True if ANY of the modality's capabilities is satisfied by ``owned``."""
    owned_set = set(owned)
    return any(capability_satisfied(cap, owned_set) for cap in modality.capabilities)


def _evaluate_one(
    m: Modality,
    declared: set,
    surface_caps: Optional[set],
    fusion: bool,
    manual_flags: Dict[str, bool],
) -> Tuple[bool, Optional[str]]:
    """Decide a single modality's availability. Returns (enabled, reason)."""
    if m.gate == "always":
        return True, None
    if m.gate == "fusion":
        return (True, None) if fusion else (False, "not_granted")
    if m.gate == "manual":
        return (True, None) if manual_flags.get(m.manual_check or "", False) else (False, "unavailable")

    # Capability-backed gates: the agent must declare a matching capability.
    if not modality_capabilities_satisfied(m, declared):
        return False, "capability_missing"
    if m.gate == "declared":
        return True, None

    # gate == "tool": require a live tool backing the capability, when the
    # surface is known. If the surface couldn't be resolved (None), fall back to
    # declared-only so a transient discovery hiccup never blanks the launcher.
    if surface_caps is not None:
        if any(capability_satisfied(c, surface_caps) for c in m.capabilities):
            return True, None
        return False, "no_tool"
    return True, None


def evaluate_modalities(
    *,
    declared: Iterable[str],
    surface_caps: Optional[Iterable[str]],
    fusion: bool = False,
    manual_flags: Optional[Dict[str, bool]] = None,
    mode_allowed_capabilities: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Resolve the registry against an agent's already-gathered signals.

    Pure (no DB): the service layer gathers ``declared`` (agent.capabilities),
    ``surface_caps`` (capabilities backed by the resolved tool surface; ``None``
    if it couldn't be determined), ``fusion`` (deliberation grant),
    ``manual_flags`` (e.g. ``{"voice": True}``), and an optional active operating
    mode's ``mode_allowed_capabilities`` (which can only *narrow*).
    """
    declared_set = {str(c).strip() for c in declared if str(c or "").strip()}
    surface_set: Optional[set] = (
        {str(c).strip() for c in surface_caps if str(c or "").strip()}
        if surface_caps is not None
        else None
    )
    surface_verified = surface_set is not None
    flags = manual_flags or {}
    mode_allowed = (
        [str(c).strip() for c in mode_allowed_capabilities if str(c or "").strip()]
        if mode_allowed_capabilities is not None
        else None
    )

    results: List[Dict[str, Any]] = []
    for m in MODALITY_REGISTRY:
        enabled, reason = _evaluate_one(m, declared_set, surface_set, fusion, flags)
        # Active operating mode narrows (never grants): drop capability-backed
        # modalities the mode doesn't allow.
        if enabled and mode_allowed is not None and m.capabilities:
            if not any(capability_satisfied(c, mode_allowed) for c in m.capabilities):
                enabled, reason = False, "mode_restricted"
        results.append({
            "key": m.key,
            "label": m.label,
            "icon": m.icon,
            "description": m.description,
            "enabled": enabled,
            "reason": None if enabled else reason,
            "operating_mode": m.operating_mode,
            "presentation_mode": m.presentation_mode,
            "start_mode": m.start_mode,
            "surface_verified": surface_verified,
        })
    return results


__all__ = [
    "Modality",
    "MODALITY_REGISTRY",
    "capability_satisfied",
    "modality_capabilities_satisfied",
    "evaluate_modalities",
]
