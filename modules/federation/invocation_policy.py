"""Federation invocation access policy.

The federation analog of *"public agents can be chatted with anonymously"*.

When a caller invokes an agent over A2A (``POST /a2a/v1/`` → ``SendMessage``),
this module decides whether that caller's **federation trust tier** is permitted
to invoke **that agent**. It mirrors the public-chat access model: a genuinely
public, openly-chattable agent is invocable by anyone (including an anonymous /
unsigned federation caller), while a private or members-only agent requires a
trusted peer.

The policy is configurable and resolves through cascading config, so different
agents and ecosystems get different behavior without code changes::

    agent.settings["federation_invocation_access"]          (most specific)
      -> ecosystem.settings["federation_invocation_access"]
        -> admin-ecosystem.settings["federation_invocation_access"]
          -> a default DERIVED from the agent's already-seeded
             access_level / chat_policy                      (least specific)

Because the default is derived from ``access_level`` — itself seeded from the
agent package (the ``access_policy:`` block) — a node gets sensible per-agent
*variety* with zero extra configuration, and an operator can override at any
level (including seeding ``federation_invocation_access`` straight into a
package's ecosystem/agent ``settings``).

Modes (most-open -> most-closed):

    ``public``   any caller, including anonymous / unsigned (mirrors public chat)
    ``peers``    any verified peer (trust_level ``verified`` or ``trusted``)
    ``trusted``  trusted peers only
    ``blocked``  no federated invocation at all
    ``inherit``  defer to the next level in the cascade

Caller tiers (derived from the *verified* identity on the request, never from an
unverified header):

    ``internal``   in-process call (no external caller_info) — always allowed
    ``anonymous``  no verified peer identity (unsigned, unknown, or low-trust)
    ``verified``   signature-verified peer with trust_level ``verified``
    ``trusted``    signature-verified peer with trust_level ``trusted``
    ``blocked``    peer explicitly blocked — always denied
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Concrete (non-``inherit``) policy modes.
VALID_MODES = ("public", "peers", "trusted", "blocked")
_INHERIT = "inherit"
_SETTINGS_KEY = "federation_invocation_access"

# Caller tier ordering and the minimum tier each mode admits.
_TIER_RANK = {"anonymous": 0, "verified": 1, "trusted": 2}
_MODE_MIN_TIER = {"public": "anonymous", "peers": "verified", "trusted": "trusted"}


def _mode_from_settings(settings: Optional[Dict[str, Any]]) -> Optional[str]:
    """Pull a concrete invocation mode out of a settings dict.

    Accepts either the short form ``{"federation_invocation_access": "peers"}``
    or the richer ``{"federation_invocation_access": {"mode": "peers"}}``.
    Returns ``None`` when absent or set to ``inherit`` so the caller keeps
    cascading to the next level.
    """
    if not isinstance(settings, dict):
        return None
    raw = settings.get(_SETTINGS_KEY)
    if isinstance(raw, dict):
        raw = raw.get("mode")
    if not isinstance(raw, str):
        return None
    mode = raw.strip().lower()
    return mode if mode in VALID_MODES else None  # 'inherit'/junk -> keep cascading


def _derived_default_mode(agent: Any, ecosystem: Any) -> str:
    """Default invocation mode derived from the agent's web access posture.

    Mirrors *"could an anonymous web user chat this agent?"* — if yes, the
    federation analog is ``public``; otherwise it tightens with the agent's
    access level. This is the zero-config fallback that gives each agent
    sensible per-agent variety straight from its seeded ``access_policy``.
    """
    access = getattr(agent, "access_level", None) or _INHERIT
    if access == _INHERIT:
        access = (getattr(ecosystem, "access_level", None) if ecosystem else None) or "private"
    chat = getattr(agent, "chat_policy", None) or ""

    # Anonymous web chat is allowed -> anonymous federation invocation is too.
    if access == "public" and chat in ("open", "rate_limited"):
        return "public"
    # Not publicly reachable at all -> no federated invocation by default.
    if access in ("private", "none"):
        return "blocked"
    # Tighter-than-public (members / link-only), or chat switched off ->
    # only an operator-trusted peer may invoke by default.
    if access in ("members", "direct_link") or chat == "disabled":
        return "trusted"
    # Needs auth on the web (authenticated, or public+authenticated chat) ->
    # any verified peer.
    return "peers"


def resolve_invocation_mode(db, agent: Any) -> str:
    """Resolve the effective federation invocation mode for an agent.

    Cascade: ``agent.settings`` -> ``ecosystem.settings`` ->
    ``admin-ecosystem.settings`` -> derived-from-access_level default. Each
    level may set ``inherit`` (or omit the key) to defer to the next.
    """
    # 1. Per-agent explicit override.
    mode = _mode_from_settings(getattr(agent, "settings", None))
    if mode:
        return mode

    ecosystem = getattr(agent, "ecosystem", None)

    # 2. Ecosystem-level override.
    mode = _mode_from_settings(getattr(ecosystem, "settings", None))
    if mode:
        return mode

    # 3. Admin-ecosystem (platform) default — only when this agent is not
    #    already in the admin ecosystem (that case is covered by step 2).
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.models import Ecosystem

        if not ecosystem or getattr(ecosystem, "id", None) != ADMIN_ECOSYSTEM_ID:
            admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            mode = _mode_from_settings(getattr(admin, "settings", None))
            if mode:
                return mode
    except Exception:
        logger.debug("[A2A] admin-ecosystem invocation-policy lookup failed", exc_info=True)

    # 4. Derived default.
    return _derived_default_mode(agent, ecosystem)


def caller_tier(db, caller_info: Optional[Dict[str, Any]]) -> str:
    """Map an A2A caller's *verified* identity to a federation trust tier.

    ``caller_info`` is the dict produced by the A2A server's
    ``_extract_caller_info``: it carries a peer ``instance_id`` + ``verified``
    flag only after a valid Ed25519 signature check, so an unsigned, unknown,
    replayed, or otherwise unverifiable caller lands here as ``anonymous``.
    A ``None`` ``caller_info`` means an in-process call (no external request).
    """
    if not caller_info:
        return "internal"

    instance_id = caller_info.get("instance_id")
    if not instance_id or not caller_info.get("verified"):
        return "anonymous"

    try:
        from modules.models import FederatedPeer

        peer = (
            db.query(FederatedPeer)
            .filter(FederatedPeer.instance_id == instance_id)
            .first()
        )
    except Exception:
        logger.debug("[A2A] peer trust lookup failed", exc_info=True)
        peer = None

    trust = (getattr(peer, "trust_level", None) or "unknown") if peer else "unknown"
    if trust == "blocked":
        return "blocked"
    if trust == "trusted":
        return "trusted"
    if trust == "verified":
        return "verified"
    # Signature-verified but not yet blessed (trust_level ``unknown``) -> treat
    # as anonymous for invocation gating: fail closed, only ``public`` agents.
    return "anonymous"


def is_invocation_allowed(mode: str, tier: str) -> bool:
    """Decide whether a caller ``tier`` may invoke an agent under ``mode``."""
    if tier == "internal":
        return True
    if tier == "blocked" or mode == "blocked":
        return False
    # Unknown mode -> fail safe to the ``peers`` threshold (verified peer).
    min_tier = _MODE_MIN_TIER.get(mode, "verified")
    return _TIER_RANK.get(tier, 0) >= _TIER_RANK[min_tier]


def evaluate(db, agent: Any, caller_info: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolve the policy + caller tier and return a decision record.

    Returns a dict ``{allowed, mode, tier}`` — the single entry point the A2A
    executor uses so the resolve/tier/allow steps stay consistent and logged
    together.
    """
    tier = caller_tier(db, caller_info)
    mode = resolve_invocation_mode(db, agent)
    return {"allowed": is_invocation_allowed(mode, tier), "mode": mode, "tier": tier}
