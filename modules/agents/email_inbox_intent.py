"""Canonical parsing for the agent ``email_inbox`` authoring block.

An agent package (`agent.yaml`) or ecosystem-bundled agent YAML can declare
that the agent should own an email inbox. This module turns the author-facing
shorthand into one canonical *intent* dict that is stored on
``agent.settings['email_inbox']`` and later actioned (idempotently) by
``AgentInboxProvisioningService.reconcile`` once the ecosystem's email
providers exist.

Storing the *intent* (not provisioning inline) is deliberate: at seed time
agents are created **before** email providers (yaml_seeder step 3.5 vs 7.5),
so the binding can't be made at agent-create time. The reconcile pass runs
after both exist. The same intent also lets a runtime-created agent (REST/MCP)
carry its inbox request forward to be provisioned the moment a provider is
available.

This module is intentionally pure (no DB, no I/O) so it can be unit-tested in
isolation and imported from any seed/import/runtime path without side effects.

Author-facing shorthand (all of these normalize to the same canonical dict)::

    # 1. Bare truthy -> compose an address on the ecosystem's default provider,
    #    local-part = agent slug.
    email_inbox: true

    # 2. String with "@" -> bind to an existing external address.
    email_inbox: founder@example.org

    # 3. String without "@" -> compose with an explicit local-part.
    email_inbox: support

    # 4. Full form.
    email_inbox:
      mode: external            # or "compose" (default)
      address: founder@example.org   # required when mode=external
      local_part: support       # compose only; defaults to the agent slug
      provider: "Gmail (DWD)"   # EmailProvider display_name OR provider_name;
                                # omit to use the ecosystem's default provider
      mailbox_name: "Support"   # display label for the binding
      primary: true             # default true
"""

from __future__ import annotations

from typing import Any, Dict, Optional


VALID_MODES = ("compose", "external")


class EmailInboxIntentError(ValueError):
    """Raised when an ``email_inbox`` block is structurally invalid.

    A ``ValueError`` subclass so existing broad ``except (ValueError, ...)``
    handlers in seed paths keep working, but specific enough that the seeder
    can log it as a binding-intent problem rather than a generic parse error.
    """


def _clean_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_email_inbox_intent(raw: Any) -> Optional[Dict[str, Any]]:
    """Normalize an author-supplied ``email_inbox`` value to a canonical dict.

    Returns ``None`` when nothing was declared (absent / falsy), so callers
    can simply skip. Raises :class:`EmailInboxIntentError` for declared-but-
    malformed input — that's an authoring bug worth surfacing loudly rather
    than silently dropping an agent's mailbox request.

    The canonical dict shape::

        {
          "mode": "compose" | "external",
          "local_part": Optional[str],   # compose only
          "address": Optional[str],      # external only (required there)
          "provider": Optional[str],     # display_name or provider_name
          "mailbox_name": Optional[str],
          "primary": bool,
        }
    """
    # Absent / explicitly off.
    if raw is None or raw is False:
        return None

    # Shorthand 1: bare truthy -> compose with defaults.
    if raw is True:
        return _canonical(mode="compose")

    # Shorthand 2/3: a bare string.
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        if "@" in text:
            return _canonical(mode="external", address=text)
        return _canonical(mode="compose", local_part=text)

    # Full form.
    if isinstance(raw, dict):
        mode = (_clean_str(raw.get("mode")) or "compose").lower()
        if mode not in VALID_MODES:
            raise EmailInboxIntentError(
                f"email_inbox.mode must be one of {VALID_MODES}, got {mode!r}"
            )

        address = _clean_str(raw.get("address"))
        local_part = _clean_str(raw.get("local_part"))

        if mode == "external" and not address:
            raise EmailInboxIntentError(
                "email_inbox.mode=external requires a non-empty 'address'"
            )
        if mode == "compose" and address:
            # An address only makes sense in external mode; flag rather than
            # silently ignore so the author notices the contradiction.
            raise EmailInboxIntentError(
                "email_inbox.address is only valid with mode=external "
                "(use local_part for compose mode)"
            )

        primary = raw.get("primary", True)
        return _canonical(
            mode=mode,
            local_part=local_part,
            address=address,
            provider=_clean_str(raw.get("provider")),
            connection=_clean_str(raw.get("connection")),
            mailbox_name=_clean_str(raw.get("mailbox_name")),
            primary=bool(primary),
        )

    raise EmailInboxIntentError(
        f"email_inbox must be a string, bool, or mapping; got {type(raw).__name__}"
    )


def _canonical(
    *,
    mode: str,
    local_part: Optional[str] = None,
    address: Optional[str] = None,
    provider: Optional[str] = None,
    connection: Optional[str] = None,
    mailbox_name: Optional[str] = None,
    primary: bool = True,
) -> Dict[str, Any]:
    """Build the canonical intent dict, omitting None-valued optional keys."""
    intent: Dict[str, Any] = {"mode": mode, "primary": primary}
    if local_part is not None:
        intent["local_part"] = local_part
    if address is not None:
        intent["address"] = address
    if provider is not None:
        intent["provider"] = provider
    if connection is not None:
        intent["connection"] = connection
    if mailbox_name is not None:
        intent["mailbox_name"] = mailbox_name
    return intent
