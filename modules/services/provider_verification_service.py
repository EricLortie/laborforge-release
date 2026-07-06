"""Provider verification service.

Runs the "is this provider's connection actually working?" check for
non-OAuth providers. For an IMAP/SMTP/app-password EmailProvider, that
means attempting an IMAP LOGIN (and optionally an SMTP login) against
the stored credentials. The result transitions the row's
``verification_status`` from ``"unverified"`` to ``"verified"`` on
success or ``"failed"`` (with the error captured in
``verification_error``) on failure.

The notification side is handled by
``AgentOAuthNotificationService.sync_provider_verification_notifications``
— this service drives the state, that service surfaces it to humans.
Wired together via the verification REST endpoint
(``POST /api/email-providers/{id}/verify``).

Design constraints:

- **Tenant isolation.** Service is scoped to one ecosystem; refuses
  to verify providers in other ecosystems.
- **Fail-closed transitions.** Any exception during the test marks
  ``verification_status="failed"`` with the exception text in
  ``verification_error``. Silent success on a broken test would be
  much worse than a noisy failure.
- **Network timeouts.** All connection attempts have explicit 10s
  timeouts so a hung mail server doesn't pin the API worker.
- **Notification sync on every transition.** Whether the test passes
  or fails, the notification surface is updated so operators see
  the result immediately.
- **Pluggable for tests.** A ``verifier`` injection point lets tests
  swap in a fake instead of doing real network calls.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class ProviderVerificationError(RuntimeError):
    """Base class for provider verification failures."""


class ProviderNotFound(ProviderVerificationError):
    """Provider row not found in this ecosystem."""


class ProviderWrongEcosystem(ProviderVerificationError):
    """Provider exists but in a different ecosystem (tenant isolation)."""


# ---------------------------------------------------------------------------
# Result + verifier signatures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class VerificationResult:
    """Outcome of a single verification attempt.

    ``status`` is the value the EmailProvider row will hold after
    this transition. ``error`` is None on success or a human-readable
    description of what failed.
    """

    provider_id: int
    status: str  # "verified" | "failed"
    error: Optional[str]
    checked_at_iso: str
    detail: Dict[str, Any] = field(default_factory=dict)


# A verifier: takes a provider's connection config + credentials,
# returns (success: bool, error_message_or_none: Optional[str],
# detail: dict).
#
# Production verifier does the real IMAP/SMTP connect; tests inject a
# fake that returns whatever outcome the test wants without doing
# network I/O.
Verifier = Callable[[Dict[str, Any]], tuple[bool, Optional[str], Dict[str, Any]]]


def _default_imap_verifier(config: Dict[str, Any]) -> tuple[bool, Optional[str], Dict[str, Any]]:
    """Real IMAP verifier — attempts an IMAP LOGIN against the stored creds.

    Returns (success, error, detail). ``detail`` carries enough info
    to render a "we tried, here's what we got" message in the admin
    UI without exposing the password.

    Catches every exception class and translates to error string —
    a verifier-side failure becomes a clean ``status="failed"`` rather
    than propagating to the request handler.
    """
    import imaplib
    import socket

    imap_host = config.get("imap_host")
    imap_port = int(config.get("imap_port", 993))
    imap_username = config.get("imap_username") or config.get("smtp_username")
    imap_password = config.get("imap_password") or config.get("smtp_password")
    use_ssl = config.get("use_ssl", True)

    if not imap_host:
        return False, "imap_host is not configured", {"reason": "missing_imap_host"}
    if not imap_username or not imap_password:
        return False, "IMAP credentials are not configured", {
            "reason": "missing_credentials",
            "has_username": bool(imap_username),
            "has_password": bool(imap_password),
        }

    imap = None
    try:
        if use_ssl:
            imap = imaplib.IMAP4_SSL(imap_host, imap_port, timeout=10)
        else:
            imap = imaplib.IMAP4(imap_host, imap_port, timeout=10)

        # IMAP LOGIN. On Gmail with a wrong password this surfaces as
        # imaplib.IMAP4.error: AUTHENTICATIONFAILED.
        imap.login(imap_username, imap_password)

        # Confirm we can list INBOX (one folder) so we know the
        # LOGIN actually unlocked the mailbox vs. just authenticated.
        status, _data = imap.select("INBOX", readonly=True)
        if status != "OK":
            return False, f"IMAP SELECT INBOX returned {status}", {
                "reason": "select_inbox_failed",
                "imap_status": status,
            }

        return True, None, {
            "imap_host": imap_host,
            "imap_port": imap_port,
            "use_ssl": use_ssl,
            "operation": "LOGIN + SELECT INBOX",
        }
    except imaplib.IMAP4.error as e:
        # Credential / protocol error.
        return False, f"IMAP authentication failed: {e}", {
            "reason": "imap_auth_error",
            "imap_host": imap_host,
        }
    except (socket.gaierror, socket.timeout) as e:
        return False, f"IMAP network error: {e}", {
            "reason": "network_error",
            "imap_host": imap_host,
        }
    except OSError as e:
        return False, f"IMAP connection failed: {e}", {
            "reason": "connection_failed",
            "imap_host": imap_host,
        }
    except Exception as e:  # noqa: BLE001 — verifier-side boundary
        return False, f"IMAP verification raised: {e}", {
            "reason": "unexpected_error",
            "imap_host": imap_host,
        }
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class ProviderVerificationService:
    """Run connection verification + drive the verification_status field.

    Usage::

        svc = ProviderVerificationService(db, ecosystem_id=42)
        result = svc.verify_email_provider(provider_id=200)
        if result.status == "verified":
            ... operator UI shows "Connected!"
        else:
            ... operator UI shows result.error

    Tests can inject ``verifier=...`` to substitute a fake that doesn't
    do real IMAP I/O.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        *,
        verifier: Optional[Verifier] = None,
    ):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        self._verifier = verifier or _default_imap_verifier

    def verify_email_provider(self, provider_id: int) -> VerificationResult:
        """Run verification on the given EmailProvider; persist the result.

        Steps:
          1. Look up the row, scope-check ecosystem.
          2. Assemble the connection config from inbound_config /
             provider_config (operator may have populated either).
          3. Run the verifier.
          4. Transition verification_status + verification_error +
             verification_last_checked_at on the row. Commit.
          5. Sync verification notifications so the operator sees the
             transition (cleanup on success, refresh with error on
             failure).

        Notification sync failures are non-fatal — the verification
        result itself is the load-bearing artifact.
        """
        from modules.models import EmailProvider

        provider = (
            self.db.query(EmailProvider)
            .filter(EmailProvider.id == provider_id)
            .first()
        )
        if provider is None:
            raise ProviderNotFound(f"EmailProvider {provider_id} not found")
        if int(provider.ecosystem_id) != self.ecosystem_id:
            raise ProviderWrongEcosystem(
                f"EmailProvider {provider_id} belongs to ecosystem "
                f"{provider.ecosystem_id}, not {self.ecosystem_id}"
            )

        # Assemble the test config. We accept the credentials from
        # either inbound_config (where the seeder writes them for the
        # IMAP path) or provider_config (where the existing UI flow
        # writes them). For SMTP-only providers (no inbound) we fall
        # through to the provider_config slot.
        #
        # If either config carries a ``secrets_ref`` pointer, hydrate
        # it to plaintext for the verifier call. Passing the pointer
        # straight through would leak to the verifier and produce a
        # bogus "missing imap_password" error.
        from modules.services.email_provider_runtime import (
            MissingCredentialError,
            hydrate_secrets_ref,
        )

        try:
            inbound_config = hydrate_secrets_ref(
                self.db,
                self.ecosystem_id,
                provider.inbound_config or {},
                field_prefix="imap",
            )
            provider_config = hydrate_secrets_ref(
                self.db,
                self.ecosystem_id,
                provider.provider_config or {},
                field_prefix="smtp",
            )
        except MissingCredentialError as e:
            # No credential in the store but a ref points at one — this
            # is "failed" verification, not an exception bubble.
            now = datetime.now(timezone.utc)
            provider.verification_last_checked_at = now
            provider.verification_status = "failed"
            provider.verification_error = str(e)
            self.db.commit()
            return VerificationResult(
                provider_id=int(provider_id),
                status="failed",
                error=str(e),
                checked_at_iso=now.isoformat(),
                detail={"reason": "missing_credential"},
            )

        test_config = {**provider_config, **inbound_config}

        now = datetime.now(timezone.utc)
        try:
            success, error, detail = self._verifier(test_config)
        except Exception as e:  # noqa: BLE001
            logger.exception("Verifier raised for provider %s", provider_id)
            success = False
            error = f"Verifier exception: {e}"
            detail = {"reason": "verifier_uncaught_exception"}

        provider.verification_last_checked_at = now
        if success:
            provider.verification_status = "verified"
            provider.verification_error = None
        else:
            provider.verification_status = "failed"
            provider.verification_error = error
        self.db.commit()

        result = VerificationResult(
            provider_id=int(provider_id),
            status=provider.verification_status,
            error=provider.verification_error,
            checked_at_iso=now.isoformat(),
            detail=detail or {},
        )

        # Drive notifications to reflect the new state. Non-fatal on
        # failure — the verification result itself is what callers
        # care about; notification refresh is a side effect.
        try:
            from modules.services.agent_oauth_notification_service import (
                AgentOAuthNotificationService,
            )
            AgentOAuthNotificationService(
                self.db, self.ecosystem_id,
            ).sync_provider_verification_notifications(
                provider_type="email", provider=provider,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to sync verification notifications for provider %s: %s",
                provider_id, e,
            )

        logger.info(
            "Verified EmailProvider %s in ecosystem %s: status=%s error=%r",
            provider_id, self.ecosystem_id, result.status, error,
        )
        return result
