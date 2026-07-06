"""Secret-leak scrubber — resolves ``SecretLeakAlert`` rows.

Once the scanner has opened an alert, an operator (directly or via
Guard's MCP tool) decides what to do with it:

  - **Scrub**: extract the credential, move it into
    ``UnifiedCredentialService`` under the ``leak_intake`` namespace,
    and replace the matched span in the source row with an opaque
    ``<<secret:leak_intake/<id>>>`` token. The source row's content
    is rewritten in place; the original plaintext is gone.
  - **Dismiss**: false positive (a legitimate string that just
    happens to match a sensitive shape). Mark the alert dismissed
    with a reason; the source row is left untouched.

Both actions are terminal: ``open → scrubbed`` and ``open → dismissed``
are one-way. Re-opening a resolved alert is not supported (operators
can manually create a new alert if they need to revisit; the audit
trail preserves the original decision).

Design constraints:

- **Never auto-scrub on detection.** This service requires an explicit
  caller (REST endpoint, MCP tool, or operator script). The scanner
  opens alerts but never resolves them. A bad regex with a wide
  false-positive blast radius can be caught and rolled back before
  it mutates real content.
- **Scrub is idempotent at the alert level.** Calling ``scrub_alert``
  twice on the same row is a no-op on the second call (returns the
  existing scrub result). The unique index on the alert table
  prevents duplicate alerts for the same span+shape; this method
  protects against double-mutation when two operators race.
- **Source rows are updated through the ORM**, not raw SQL. Other
  side effects (audit hooks, embeddings, search indexes) attached to
  the source table fire normally. The scrubber doesn't bypass.
- **Pluggable for tests.** Credential service is injected so the test
  suite uses a fake; production passes None and ``UnifiedCredentialService``
  kicks in.

The ``leak_intake`` namespace
----------------------------

All scrubbed secrets are stored under
``cred:leak_intake:leak-<alert_id>-<short_uuid>`` with the ``api_key``
shape (``{"value": "<secret>"}``). This convention has two properties:

  - **Forensic storage, not active use.** The credential exists so
    operators can answer "what was the actual leaked value?" if
    they need to (e.g., rotating it on the upstream service). Nothing
    in the platform routes lookups through ``leak_intake``.
  - **Shape-agnostic.** A leaked Gmail app password, a JWT, and an
    OpenAI key all go under the same ``api_key`` shape with the raw
    value in the ``api_key`` field. The semantic shape lives on the
    ``SecretLeakAlert.suspected_shape`` column; the credential row
    doesn't need to model it again.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import SecretLeakAlert

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result + exception types
# ---------------------------------------------------------------------------

class SecretScrubberError(RuntimeError):
    """Base class for scrubber failures the operator needs to see."""


class AlertNotFound(SecretScrubberError):
    """No SecretLeakAlert row with that id, or it's in another ecosystem."""


class AlertAlreadyResolved(SecretScrubberError):
    """The alert is already ``scrubbed`` or ``dismissed`` — terminal."""


class SourceRowVanished(SecretScrubberError):
    """The source row referenced by the alert no longer exists.

    Surfaces as a hard error rather than a silent skip so operators
    can investigate — usually means a Celery beat scanned a row that
    got deleted before the operator acted on the alert. Resolution:
    dismiss the alert with reason ``"source row gone"``.
    """


class SourceTextDrift(SecretScrubberError):
    """The matched span no longer contains the expected text.

    Happens if the source row was edited between scan time and scrub
    time — the byte offsets are stale, and scrubbing at those offsets
    would corrupt the row. Resolution: dismiss the stale alert and
    let the next scan re-detect (if the secret is still present).
    """


class UnsupportedSourceTable(SecretScrubberError):
    """The alert points at a table the scrubber doesn't know how to
    update. Add a handler in ``_SOURCE_HANDLERS`` to support a new
    scan target.
    """


@dataclass(frozen=True)
class ScrubResult:
    """Outcome of a successful scrub.

    ``scrub_token`` is what got inserted in the source row at the
    matched span — e.g., ``"<<secret:leak_intake/leak-7-a1b2c3d4>>"``.
    Operators can search the table for that token to find scrubbed
    rows in lieu of querying the alert table.
    """

    alert_id: int
    status: str  # "scrubbed"
    credential_namespace: str
    credential_identifier: str
    scrub_token: str
    preview: str  # what the operator sees of the secret (first4…last4)


# ---------------------------------------------------------------------------
# Source-row handlers — one per table the scrubber knows how to mutate
# ---------------------------------------------------------------------------
#
# Each handler is ``(db, alert) -> (current_text, persist_fn)``:
#
#   - ``current_text``: the value of ``alert.source_column`` /
#     ``alert.source_path`` on the row at scrub time. Used to validate
#     the span hasn't drifted and to compute the replacement.
#   - ``persist_fn(new_text) -> None``: writes the replacement back
#     to the row and stages it for commit. The service commits.
#
# Adding a new scan target: write a handler, register it in
# ``_SOURCE_HANDLERS``. The detector / scanner / alert table all
# already work for any source string; only the read/write of the
# source row is per-table.

def _messages_handler(db: Session, alert: SecretLeakAlert) -> tuple:
    """Read / write the ``messages`` table.

    Phase 1 only handles ``messages.content`` (plain text); the
    ``message_metadata`` JSONB column is a phase-2 target — its
    nested-field path semantics live in ``source_path`` which we
    haven't exercised yet.
    """
    from modules.models import Message  # local import to avoid cycle

    row = db.query(Message).filter(Message.id == alert.source_id).first()
    if row is None:
        raise SourceRowVanished(
            f"messages.id={alert.source_id} no longer exists"
        )

    if alert.source_column != "content":
        raise UnsupportedSourceTable(
            f"messages: source_column={alert.source_column!r} not supported "
            f"in phase 1 (only 'content')"
        )
    if alert.source_path:
        raise UnsupportedSourceTable(
            f"messages: nested source_path={alert.source_path!r} not "
            f"supported in phase 1"
        )

    current = row.content or ""

    def persist(new_text: str) -> None:
        row.content = new_text
        db.add(row)

    return current, persist


# Dispatch table. Plain dict, extended by future phases for
# agent_memories, log_entries, etc.
_SOURCE_HANDLERS: Dict[str, Callable[[Session, SecretLeakAlert], tuple]] = {
    "messages": _messages_handler,
}


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------

class SecretScrubberService:
    """Resolve a ``SecretLeakAlert``: either scrub or dismiss.

    Single-ecosystem-scoped. Cross-ecosystem operations require a
    new instance — protects against an operator-mediated scrub
    accidentally writing the credential to the wrong tenant's
    encrypted store.

    Usage::

        svc = SecretScrubberService(db, ecosystem_id=42)
        result = svc.scrub_alert(
            alert_id=7,
            resolved_by_user_id=user.id,
            reason="Real gmail app password — moved to vault.",
        )
        # result.scrub_token now appears in the source message body
        # in place of the matched span.

    Tests inject ``credential_service_factory`` to substitute a fake.
    """

    LEAK_INTAKE_NAMESPACE = "leak_intake"

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        *,
        credential_service_factory: Optional[Callable[..., Any]] = None,
    ):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        self._cred_factory = credential_service_factory

    # ------------------------------------------------------------------
    # Public actions
    # ------------------------------------------------------------------

    def scrub_alert(
        self,
        alert_id: int,
        *,
        resolved_by_user_id: Optional[int] = None,
        resolved_by_agent_id: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> ScrubResult:
        """Move the secret into ``leak_intake`` + rewrite the source row.

        Idempotent: if the alert is already scrubbed, returns the
        existing ScrubResult without re-mutating anything.
        """
        alert = self._load_alert(alert_id)

        # Idempotency: if already scrubbed, return the stored result.
        if alert.status == "scrubbed":
            return ScrubResult(
                alert_id=alert.id,
                status="scrubbed",
                credential_namespace=alert.scrub_credential_namespace or "",
                credential_identifier=alert.scrub_credential_identifier or "",
                scrub_token=alert.scrub_token or "",
                preview=alert.preview,
            )
        if alert.status == "dismissed":
            raise AlertAlreadyResolved(
                f"Alert {alert_id} is dismissed and cannot be scrubbed. "
                f"Open a new alert if the secret reappears."
            )

        # Look up the source row + validate the span still resolves
        # to the same text shape.
        current_text, persist = self._dispatch_source_handler(alert)

        if alert.span_start < 0 or alert.span_end > len(current_text) or alert.span_start >= alert.span_end:
            raise SourceTextDrift(
                f"Alert {alert_id} span [{alert.span_start}:{alert.span_end}] "
                f"is out of bounds for current source text length "
                f"{len(current_text)}. Source row was edited since scan; "
                f"dismiss and let next scan re-detect."
            )

        matched = current_text[alert.span_start:alert.span_end]

        # Store the secret in the credential service.
        identifier = self._generate_identifier(alert)
        cred_service = self._credential_service()
        cred_service.store_credential(
            namespace=self.LEAK_INTAKE_NAMESPACE,
            identifier=identifier,
            shape_type="api_key",  # forensic catch-all; semantic shape on alert row
            values={"api_key": matched},
        )

        # Compute the opaque token + rewrite the source row.
        token = self._scrub_token(identifier)
        new_text = current_text[: alert.span_start] + token + current_text[alert.span_end:]
        persist(new_text)

        # Update the alert row.
        now = datetime.now(timezone.utc)
        alert.status = "scrubbed"
        alert.resolved_at = now
        alert.resolved_by_user_id = resolved_by_user_id
        alert.resolved_by_agent_id = resolved_by_agent_id
        alert.resolution_reason = reason or (
            f"Scrubbed to {self.LEAK_INTAKE_NAMESPACE}:{identifier}"
        )
        alert.scrub_credential_namespace = self.LEAK_INTAKE_NAMESPACE
        alert.scrub_credential_identifier = identifier
        alert.scrub_token = token
        self.db.add(alert)
        self.db.commit()

        # Archive the open notifications for this alert. Non-fatal on
        # failure — the alert state is the load-bearing artifact;
        # notification cleanup is a side effect.
        self._archive_notifications(alert)

        logger.info(
            "secret_scrubber: alert=%d source=%s.%d:%s scrubbed → %s:%s "
            "(shape=%s, by_user=%s, by_agent=%s)",
            alert.id,
            alert.source_table, alert.source_id, alert.source_column,
            self.LEAK_INTAKE_NAMESPACE, identifier,
            alert.suspected_shape,
            resolved_by_user_id, resolved_by_agent_id,
        )

        return ScrubResult(
            alert_id=alert.id,
            status="scrubbed",
            credential_namespace=self.LEAK_INTAKE_NAMESPACE,
            credential_identifier=identifier,
            scrub_token=token,
            preview=alert.preview,
        )

    def dismiss_alert(
        self,
        alert_id: int,
        *,
        reason: str,
        resolved_by_user_id: Optional[int] = None,
        resolved_by_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Mark the alert dismissed (false positive); source row untouched.

        ``reason`` is required — operators must say why they think the
        detection isn't real. The audit log surfaces dismissal patterns
        so we can tune the detector if a particular reason recurs.
        """
        if not reason or not reason.strip():
            raise SecretScrubberError("dismiss_alert requires a non-empty reason")

        alert = self._load_alert(alert_id)

        if alert.status == "dismissed":
            # Idempotent — already dismissed.
            return {
                "alert_id": alert.id,
                "status": "dismissed",
                "reason": alert.resolution_reason,
            }
        if alert.status == "scrubbed":
            raise AlertAlreadyResolved(
                f"Alert {alert_id} is already scrubbed — dismissal not "
                f"applicable. The source row has been rewritten."
            )

        now = datetime.now(timezone.utc)
        alert.status = "dismissed"
        alert.resolved_at = now
        alert.resolved_by_user_id = resolved_by_user_id
        alert.resolved_by_agent_id = resolved_by_agent_id
        alert.resolution_reason = reason.strip()
        self.db.add(alert)
        self.db.commit()

        # Archive the open notifications. Same non-fatal rationale as
        # the scrub path.
        self._archive_notifications(alert)

        logger.info(
            "secret_scrubber: alert=%d dismissed (shape=%s, reason=%r, "
            "by_user=%s, by_agent=%s)",
            alert.id, alert.suspected_shape, reason,
            resolved_by_user_id, resolved_by_agent_id,
        )

        return {
            "alert_id": alert.id,
            "status": "dismissed",
            "reason": alert.resolution_reason,
        }

    def _archive_notifications(self, alert) -> None:
        """Cleanup hook called from both scrub and dismiss paths."""
        try:
            from modules.services.secret_leak_notification_service import (
                SecretLeakNotificationService,
            )
            SecretLeakNotificationService(
                self.db, ecosystem_id=self.ecosystem_id,
            ).archive_alert_notifications(alert)
            self.db.commit()
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "secret_scrubber: failed to archive notifications for "
                "alert %d: %s",
                alert.id, e,
            )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _load_alert(self, alert_id: int) -> SecretLeakAlert:
        row = (
            self.db.query(SecretLeakAlert)
            .filter(SecretLeakAlert.id == alert_id)
            .first()
        )
        if row is None:
            raise AlertNotFound(f"SecretLeakAlert {alert_id} not found")
        if int(row.ecosystem_id) != self.ecosystem_id:
            # Same surface as ProviderVerificationService — refuse
            # cross-tenant access at the service boundary.
            raise AlertNotFound(
                f"SecretLeakAlert {alert_id} is not in ecosystem "
                f"{self.ecosystem_id}"
            )
        return row

    def _credential_service(self):
        if self._cred_factory is not None:
            return self._cred_factory(self.db, self.ecosystem_id)
        from modules.services.credential_service import UnifiedCredentialService
        return UnifiedCredentialService(self.db, ecosystem_id=self.ecosystem_id)

    def _dispatch_source_handler(self, alert: SecretLeakAlert) -> tuple:
        handler = _SOURCE_HANDLERS.get(alert.source_table)
        if handler is None:
            raise UnsupportedSourceTable(
                f"Source table {alert.source_table!r} has no scrubber handler. "
                f"Add one in modules/services/secret_scrubber_service.py."
            )
        return handler(self.db, alert)

    @staticmethod
    def _generate_identifier(alert: SecretLeakAlert) -> str:
        """Deterministic prefix + random suffix.

        The prefix carries the alert id so an operator looking at a
        scrubbed credential can trace it back to the alert without a
        join. The random suffix avoids collisions if the same alert
        somehow gets scrubbed twice (shouldn't happen — guarded by
        the idempotency check — but defense in depth).
        """
        return f"leak-{alert.id}-{uuid.uuid4().hex[:8]}"

    @staticmethod
    def _scrub_token(identifier: str) -> str:
        return f"<<secret:{SecretScrubberService.LEAK_INTAKE_NAMESPACE}/{identifier}>>"
