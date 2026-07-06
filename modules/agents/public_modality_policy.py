"""Public/viewer gating for the conversation-start launchpad.

The Launchpad (and the radial composer) read an agent's effective modalities. On
*authenticated member* surfaces the viewer gets the full set their permissions
allow. On *public* surfaces (logged-out discover chat, or an authenticated
non-member) we additionally gate by a **public modality policy** so anonymous
traffic isn't handed cost-incurring or side-effecting modes (image/video
generation, code execution, email) by default.

The policy is **operator-configurable** and cascades:

    agent.settings["public_modalities"]  →  ecosystem.settings["public_modalities"]
    →  DEFAULT_PUBLIC_MODALITY_KEYS

Each entry is a modality ``key`` from ``modules.agents.modality_registry``.

Gating does not *remove* modes — it marks the non-public ones ``requires_auth``
so the UI can show them as discoverable-but-locked ("Sign in to use") rather than
hiding capability. Members/superusers bypass gating entirely.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

# Sensible defaults: converse / read / research modes are public; generation,
# execution, and side-effecting modes default to sign-in-gated. Operators widen
# or narrow this per agent or per ecosystem.
DEFAULT_PUBLIC_MODALITY_KEYS: frozenset = frozenset(
    {
        "chat",           # text — always
        "voice",          # talk to the agent
        "web_search",     # read the web
        "deep_research",  # research
        "analyze_image",  # read an image (not generate)
        "documents",      # read documents
        "memory",         # the agent's continuity
    }
)


def _settings_keys(src: Any) -> Optional[Set[str]]:
    settings = getattr(src, "settings", None)
    if isinstance(settings, dict):
        pm = settings.get("public_modalities")
        if isinstance(pm, list):
            return {str(k).strip() for k in pm if str(k or "").strip()}
    return None


def resolve_public_modality_keys(agent: Any, ecosystem: Any = None) -> Set[str]:
    """The set of modality keys offered to a public/anonymous viewer for this
    agent. Agent override wins over ecosystem override wins over the default.
    """
    for src in (agent, ecosystem):
        keys = _settings_keys(src)
        if keys is not None:
            return keys
    return set(DEFAULT_PUBLIC_MODALITY_KEYS)


def gate_modalities_for_public(
    modalities: List[Dict[str, Any]], allowed_keys: Set[str]
) -> List[Dict[str, Any]]:
    """Annotate each modality with ``requires_auth`` for a public viewer.

    ``requires_auth`` is True when the mode is outside the public policy — the UI
    shows it locked rather than hiding it. ``enabled`` (the agent-capability
    truth) is left untouched.
    """
    gated: List[Dict[str, Any]] = []
    for m in modalities:
        entry = dict(m)
        entry["requires_auth"] = m.get("key") not in allowed_keys
        gated.append(entry)
    return gated


def mark_unrestricted(modalities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Member/superuser path: nothing is auth-gated. Kept explicit so every
    modalities payload carries a uniform ``requires_auth`` field for the UI."""
    out: List[Dict[str, Any]] = []
    for m in modalities:
        entry = dict(m)
        entry["requires_auth"] = False
        out.append(entry)
    return out


__all__ = [
    "DEFAULT_PUBLIC_MODALITY_KEYS",
    "resolve_public_modality_keys",
    "gate_modalities_for_public",
    "mark_unrestricted",
]
