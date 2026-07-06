"""
Per-ecosystem call-to-action buttons — tenant-configurable buttons surfaced on
the public ecosystem profile (header today; other placements later).

Home: ``ecosystems.settings["cta_buttons"]`` — a list of buttons, each shaped:

    {
      "id": "watch-live",                       # optional; defaults to cta-<index>
      "label": "Watch live",                    # required
      "action": { ... },                        # required (see action types)
      "icon": "player-play",                    # optional (renderer maps to an icon)
      "variant": "primary" | "secondary",       # optional; default "secondary"
      "visibility": "public" | "authenticated" | "internal",  # optional; default "public"
      "placement": "header" | "stream" | ...,   # optional; default "header"
      "order": 0                                 # optional; defaults to list index
    }

Living in the settings JSONB means it is editable through every path that
already writes settings (no migration), mirroring ``ecosystem_guidance``.

Action types (validated; anything malformed drops the button):
  - ``{"type": "chat", "agent_slug"?: str, "mode"?: "text"|"voice"}``
        chat with the ecosystem's primary agent (no slug) or a specific agent.
  - ``{"type": "url", "url": str, "target"?: "_blank"|"_self"}``
        external link. Only ``http(s)`` is accepted — ``javascript:``/``data:``
        and other schemes are rejected (XSS guard on tenant-supplied input).
  - ``{"type": "route", "path": str}``
        internal SPA path (must start with ``/``).
  - ``{"type": "tab", "tab": str}``
        switch to a tab on the same profile.

Visibility gates where a button may surface. Unlike guidance (which can carry a
sensitive internal note and fails closed to ``internal``), a *missing*
visibility defaults to ``public`` — buttons are calls to action, meant to be
seen — but an *invalid* value still fails closed to ``internal`` so a typo never
leaks an intentionally-restricted button.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

CTA_VISIBILITY_LEVELS = ("public", "authenticated", "internal")
CTA_VARIANTS = ("primary", "secondary")
_DEFAULT_PLACEMENT = "header"


def _resolve_visibility(raw: Any) -> str:
    if raw is None:
        return "public"
    if raw in CTA_VISIBILITY_LEVELS:
        return raw
    return "internal"  # invalid → fail closed


def _normalize_action(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    atype = raw.get("type")
    if atype == "chat":
        action: Dict[str, Any] = {"type": "chat"}
        slug = raw.get("agent_slug")
        if isinstance(slug, str) and slug.strip():
            action["agent_slug"] = slug.strip()
        if raw.get("mode") in ("text", "voice"):
            action["mode"] = raw["mode"]
        return action
    if atype == "url":
        url = raw.get("url")
        if not isinstance(url, str):
            return None
        clean = url.strip()
        # External links only over http(s); reject javascript:/data:/etc.
        if not (clean.startswith("https://") or clean.startswith("http://")):
            return None
        target = raw.get("target") if raw.get("target") in ("_blank", "_self") else "_blank"
        return {"type": "url", "url": clean, "target": target}
    if atype == "route":
        path = raw.get("path")
        if not isinstance(path, str) or not path.startswith("/"):
            return None
        return {"type": "route", "path": path.strip()}
    if atype == "tab":
        tab = raw.get("tab")
        if not isinstance(tab, str) or not tab.strip():
            return None
        return {"type": "tab", "tab": tab.strip()}
    return None


def _normalize_button(raw: Any, index: int) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    action = _normalize_action(raw.get("action"))
    if action is None:
        return None
    variant = raw.get("variant") if raw.get("variant") in CTA_VARIANTS else "secondary"
    icon = raw.get("icon").strip() if isinstance(raw.get("icon"), str) and raw.get("icon").strip() else None
    placement = (
        raw.get("placement").strip()
        if isinstance(raw.get("placement"), str) and raw.get("placement").strip()
        else _DEFAULT_PLACEMENT
    )
    order = raw.get("order")
    if not isinstance(order, (int, float)) or isinstance(order, bool):
        order = index
    bid = raw.get("id").strip() if isinstance(raw.get("id"), str) and raw.get("id").strip() else f"cta-{index}"
    return {
        "id": bid,
        "label": label.strip(),
        "action": action,
        "icon": icon,
        "variant": variant,
        "visibility": _resolve_visibility(raw.get("visibility")),
        "placement": placement,
        "order": order,
    }


def extract_cta_buttons(settings: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalized CTA buttons from an ecosystem's settings; malformed entries dropped."""
    if not isinstance(settings, dict):
        return []
    raw = settings.get("cta_buttons")
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for i, item in enumerate(raw):
        nb = _normalize_button(item, i)
        if nb is not None:
            out.append(nb)
    return out


def resolve_cta_buttons_for_viewer(
    settings: Optional[Dict[str, Any]],
    *,
    is_authenticated: bool,
    is_member: bool,
    placement: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Buttons this viewer may see, filtered by visibility (and optional placement),
    sorted by ``order``. The returned dicts carry what the renderer needs —
    id, label, action, icon, variant, placement. ``visibility`` is applied here
    (not leaked); ``placement`` is kept so one API payload can serve every
    surface and the frontend renderer filters by it. ``order`` is pre-applied.
    """
    buttons = extract_cta_buttons(settings)
    visible: List[Dict[str, Any]] = []
    for b in buttons:
        if placement is not None and b["placement"] != placement:
            continue
        v = b["visibility"]
        allowed = (
            v == "public"
            or (v == "authenticated" and is_authenticated)
            or (v == "internal" and is_member)
        )
        if not allowed:
            continue
        visible.append(b)
    visible.sort(key=lambda x: x["order"])
    return [{k: b[k] for k in ("id", "label", "action", "icon", "variant", "placement")} for b in visible]
