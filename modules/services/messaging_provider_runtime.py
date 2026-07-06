"""Messaging-provider credential runtime.

Brings messaging-provider secret storage (Telegram bot tokens, Twilio auth
tokens, webhook secret tokens) to parity with the communication-provider
(Slack/Discord) system: sensitive values live in the encrypted
``UnifiedCredentialService`` store, **not** plaintext in
``CommsProviderInstance.config`` (a plain JSONB column).

Why this exists
===============

The ``CommsProviderInstance`` row already carries a ``secrets_ref`` column
(``f"comms:{channel}:{provider_name}"``) that was always *meant* to point
into an encrypted secrets store, but nothing resolved it — the send /
inbound / validation paths read ``config["telegram_bot_token"]`` directly.
This module is the resolution layer that finally uses ``secrets_ref``.

Storage model
=============

Each secret field is stored as its own shape-validated ``api_key``
credential (the existing generic "single opaque secret string" shape — a
bot/auth token is exactly that), keyed off ``secrets_ref``:

    secrets_ref = "comms:telegram:telegram"
        namespace = "comms"
        base identifier = "telegram:telegram"
        per-field key  = cred:comms:telegram:telegram:telegram_bot_token

Non-secret connection settings (Twilio account SID, WhatsApp sender number,
messaging-service SID, ``webhook_url``, the ``_inbound_offset`` poll cursor)
stay in ``config`` — they're identifiers/bookkeeping, not credentials, and
keeping them in the JSONB blob preserves the admin UI's ability to display
them.

Two operations
==============

- :func:`persist_messaging_secrets` — write path (create/update). Moves the
  secret fields out of an incoming config dict into the encrypted store and
  returns a sanitized config with those fields stripped, so plaintext is
  never persisted to JSONB. Only strips a field it actually managed to
  store — a storage failure leaves the value in ``config`` (legacy plaintext)
  rather than losing the token.
- :func:`hydrate_messaging_secrets` — read path (send/inbound/validate/test).
  Returns a copy of config with the secret fields merged back in from the
  store.

Back-compat / migration
=======================

Pre-existing rows carry the token as plaintext in ``config`` with nothing in
the store. :func:`hydrate_messaging_secrets` falls back to whatever is
already in ``config`` when the store has no value, so those rows keep
working unchanged. The next create/update through the API re-persists the
secrets into the store and strips the plaintext (lazy migration). For a
one-shot migration of existing rows without an edit, call
:func:`migrate_instance_secrets`.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Config keys that are genuine credentials (encrypt these) vs. identifiers /
# connection settings that stay in the JSONB blob. Keyed by ``provider_name``.
# Account SIDs, phone numbers, and messaging-service SIDs are deliberately
# NOT here — they're semi-public identifiers Twilio shows in its dashboard,
# and keeping them in ``config`` lets the settings UI display them.
_SECRET_FIELDS: Dict[str, Tuple[str, ...]] = {
    "telegram": ("telegram_bot_token", "webhook_secret_token"),
    "twilio_whatsapp": ("twilio_auth_token",),
    "twilio_rcs": ("twilio_auth_token",),
}

# The shape each secret field is stored under. A bot/auth/webhook token is a
# single opaque secret string — the canonical ``api_key`` shape.
_SHAPE = "api_key"


def secret_fields_for(provider_name: str) -> Tuple[str, ...]:
    """Return the config keys treated as encrypted secrets for a provider.

    Unknown providers return an empty tuple — the caller then treats the
    whole config as non-secret (safe default; nothing gets stripped or
    hydrated).
    """
    return _SECRET_FIELDS.get(str(provider_name or "").lower(), ())


def _namespace_and_base(secrets_ref: Optional[str]) -> Tuple[str, str]:
    """Split ``comms:telegram:telegram`` → namespace ``comms``, base
    ``telegram:telegram``.

    The credential store keys as ``cred:{namespace}:{identifier}``; we use the
    first segment of ``secrets_ref`` as the namespace and the remainder as the
    per-instance base, then append the field name to build the identifier.
    """
    ref = (secrets_ref or "").strip()
    if not ref:
        return "comms", ""
    namespace, sep, rest = ref.partition(":")
    if not sep:
        return "comms", ref
    return (namespace or "comms"), rest


def _field_identifier(base: str, field: str) -> str:
    return f"{base}:{field}" if base else field


def persist_messaging_secrets(
    db: Session,
    ecosystem_id: int,
    *,
    provider_name: str,
    secrets_ref: str,
    config: Optional[Dict[str, Any]],
    created_by_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Move secret fields out of ``config`` into the encrypted store.

    Args:
        db: SQLAlchemy session.
        ecosystem_id: Owning ecosystem (scopes the credential store).
        provider_name: e.g. ``"telegram"`` — selects which fields are secret.
        secrets_ref: The instance's ``secrets_ref`` pointer.
        config: Incoming config (create) or merged config (update). Secret
            fields may be present as plaintext; they get stored + stripped.
        created_by_user_id: Actor, for the credential audit trail.

    Returns:
        A shallow copy of ``config`` with successfully-stored secret fields
        removed. A field whose store *failed* is left in the returned config
        so the token is never lost — it degrades to legacy plaintext and the
        hydrate path still finds it.
    """
    out = dict(config or {})
    fields = secret_fields_for(provider_name)
    if not fields:
        return out

    from modules.services.credential_service import UnifiedCredentialService

    svc = UnifiedCredentialService(db, ecosystem_id)
    namespace, base = _namespace_and_base(secrets_ref)

    for field in fields:
        if field not in out:
            continue
        value = out.get(field)
        if value in (None, ""):
            # Empty means "clear it" — drop any stored credential and strip.
            try:
                svc.delete_credential(namespace, _field_identifier(base, field))
            except Exception as exc:  # noqa: BLE001 — best-effort cleanup
                logger.warning(
                    "[MSG_SECRETS] failed clearing %s for eco=%s: %s",
                    field, ecosystem_id, exc,
                )
            out.pop(field, None)
            continue
        try:
            stored = svc.store_credential(
                namespace=namespace,
                identifier=_field_identifier(base, field),
                shape_type=_SHAPE,
                values={"api_key": str(value)},
                created_by_user_id=created_by_user_id,
            )
        except Exception as exc:  # noqa: BLE001 — never lose the token
            logger.warning(
                "[MSG_SECRETS] store raised for %s (eco=%s); keeping plaintext "
                "in config as fallback: %s",
                field, ecosystem_id, exc,
            )
            stored = False
        if stored:
            out.pop(field, None)
        else:
            logger.warning(
                "[MSG_SECRETS] could not persist %s to encrypted store for "
                "eco=%s; leaving legacy plaintext in config.",
                field, ecosystem_id,
            )
    return out


def hydrate_messaging_secrets(
    db: Session,
    ecosystem_id: int,
    *,
    provider_name: str,
    secrets_ref: Optional[str],
    config: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Return a copy of ``config`` with secret fields merged in from the store.

    The encrypted store is the source of truth: a value found there
    overrides any (stale) plaintext left in ``config``. When the store has
    nothing for a field, whatever is already in ``config`` is kept — that's
    the back-compat path for pre-migration rows.
    """
    out = dict(config or {})
    fields = secret_fields_for(provider_name)
    if not fields:
        return out

    from modules.services.credential_service import UnifiedCredentialService

    try:
        svc = UnifiedCredentialService(db, ecosystem_id)
    except Exception as exc:  # noqa: BLE001 — fall back to whatever config holds
        logger.warning(
            "[MSG_SECRETS] credential service unavailable for eco=%s: %s",
            ecosystem_id, exc,
        )
        return out

    namespace, base = _namespace_and_base(secrets_ref)
    for field in fields:
        try:
            cred = svc.get_credential(
                namespace=namespace,
                identifier=_field_identifier(base, field),
                expected_shape=_SHAPE,
            )
        except Exception as exc:  # noqa: BLE001 — keep any plaintext fallback
            logger.warning(
                "[MSG_SECRETS] resolve failed for %s (eco=%s): %s",
                field, ecosystem_id, exc,
            )
            continue
        if cred:
            value = cred.get("api_key")
            if value not in (None, ""):
                out[field] = value
    return out


def delete_messaging_secrets(
    db: Session,
    ecosystem_id: int,
    *,
    provider_name: str,
    secrets_ref: Optional[str],
) -> None:
    """Remove all encrypted secrets for an instance (called on row delete).

    Idempotent + best-effort: a missing credential is a no-op, and a backend
    error is logged rather than raised so it never blocks the row deletion.
    """
    fields = secret_fields_for(provider_name)
    if not fields:
        return

    from modules.services.credential_service import UnifiedCredentialService

    try:
        svc = UnifiedCredentialService(db, ecosystem_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[MSG_SECRETS] credential service unavailable during delete "
            "(eco=%s): %s",
            ecosystem_id, exc,
        )
        return

    namespace, base = _namespace_and_base(secrets_ref)
    for field in fields:
        try:
            svc.delete_credential(namespace, _field_identifier(base, field))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[MSG_SECRETS] failed deleting %s (eco=%s): %s",
                field, ecosystem_id, exc,
            )


def migrate_instance_secrets(
    db: Session,
    inst,
    *,
    created_by_user_id: Optional[int] = None,
) -> bool:
    """One-shot: move a legacy row's plaintext secrets into the store.

    Idempotent — safe to call on already-migrated rows (nothing to strip).
    Mutates ``inst.config`` in place; the caller commits. Returns True if the
    config was changed (a secret was moved out).
    """
    before = dict(inst.config or {})
    sanitized = persist_messaging_secrets(
        db,
        int(inst.ecosystem_id),
        provider_name=str(inst.provider_name),
        secrets_ref=str(inst.secrets_ref or ""),
        config=before,
        created_by_user_id=created_by_user_id,
    )
    if sanitized != before:
        inst.config = sanitized
        return True
    return False
