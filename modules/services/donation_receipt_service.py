"""Donation receipt number issuance.

Consumes :class:`GaplessSequenceService` to assign per-ecosystem,
yearly-restarting receipt numbers to :class:`DonationLedgerEntry`
rows on settlement. Mandated by tax-deductibility rules in
jurisdictions like Canada (CRA) where charities must issue
sequentially-numbered receipts with no gaps.

Receipt format (default)::

    R-{ecosystem_slug}-{year}-{padded_value}

Examples::

    R-laborforge-2026-000001
    R-laborforge-2026-000002
    R-hipster-energy-2026-000001    # tenants get independent sequences
    R-laborforge-2027-000001        # year-restart

The format string is configurable per ecosystem via the donation
config's ``settings.donations.receipt_format`` (not yet exposed in
the admin UI — Phase A5). The default is sensible for both
platform-level and tenant donations.

Why this is its own service, not inside DonationLedgerService:

1. The ledger writes happen in webhook context where Stripe gives
   us 30 seconds before retry. Receipt issuance is downstream and
   shouldn't block the webhook ack.
2. Receipts can be re-issued (legal name change, donor request)
   without re-recording the underlying settlement.
3. The sequencer is a shared platform primitive — subscription
   invoices and per-action receipts will instantiate their own
   parallel consumer services using the same sequencer.

Failure mode: if receipt issuance fails (sequencer DB issue), the
ledger row stays committed with ``receipt_number=NULL`` and the
integrity audit (see GaplessSequenceService.audit_integrity) will
flag the drift. Operator can re-issue via
``assign_receipt_number(entry, force=True)``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import DonationLedgerEntry, Ecosystem
from modules.services.gapless_sequence_service import GaplessSequenceService

logger = logging.getLogger(__name__)


# The sequence kind. Must match a key in
# ``GaplessSequenceService.PERIOD_RESTART_POLICY`` so the period
# semantics (yearly restart) are honored.
DONATION_RECEIPT_KIND = "donation_receipt"

# Default format. ``{value:0Nd}`` pads the sequence to N digits;
# 6 supports up to 999,999 receipts per ecosystem per year, which
# is sufficient headroom for any realistic non-profit launch.
DEFAULT_RECEIPT_FORMAT = "R-{ecosystem_slug}-{year}-{value:06d}"


class DonationReceiptError(Exception):
    """Receipt issuance failed cleanly. Caller decides retry policy."""


class DonationReceiptService:
    """Issue receipt numbers for settled donation ledger entries."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        self._sequencer = GaplessSequenceService(db, ecosystem_id=self.ecosystem_id)

    def assign_receipt_number(
        self,
        entry: DonationLedgerEntry,
        *,
        force: bool = False,
        now: Optional[datetime] = None,
    ) -> str:
        """Assign + persist a receipt number on a ledger entry.

        Idempotent by default: an entry that already has
        ``receipt_number`` set is returned unchanged. Pass
        ``force=True`` to re-issue (the previous number is
        overwritten — caller is responsible for compliance
        implications; the sequencer will not re-use the previous
        integer).

        Args:
            entry: The settled DonationLedgerEntry. Must belong to
                this service's ``ecosystem_id``.
            force: When True, re-issue even if ``receipt_number``
                is already set. Burns a sequence integer.
            now: Override the current time for testing. Used to
                derive the year for the format string + the
                sequencer's period key.

        Returns:
            The assigned receipt number string.

        Raises:
            DonationReceiptError: cross-ecosystem entry, entry not
                in a settle-eligible state, or sequencer failure.
        """
        if entry.ecosystem_id != self.ecosystem_id:
            raise DonationReceiptError(
                f"Entry id={entry.id} ecosystem_id={entry.ecosystem_id} "
                f"does not belong to receipt service "
                f"ecosystem_id={self.ecosystem_id}"
            )

        if entry.state != "settled":
            raise DonationReceiptError(
                f"Entry id={entry.id} state={entry.state!r}; receipts "
                f"only issue for settled entries"
            )

        if entry.receipt_number and not force:
            logger.debug(
                "Entry id=%d already has receipt_number=%r; not re-issuing",
                entry.id, entry.receipt_number,
            )
            return entry.receipt_number

        now = now or datetime.now(timezone.utc)

        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == self.ecosystem_id)
            .first()
        )
        if not ecosystem:
            raise DonationReceiptError(
                f"Ecosystem {self.ecosystem_id} not found"
            )

        # Atomically advance the per-ecosystem yearly sequence.
        try:
            value = self._sequencer.next_value(
                DONATION_RECEIPT_KIND,
                consumer_ref=f"donation_ledger_entry:{entry.id}",
                now=now,
            )
        except Exception as exc:
            logger.exception(
                "Sequencer failed for donation receipt: ecosystem=%d entry=%d",
                self.ecosystem_id, entry.id,
            )
            raise DonationReceiptError(
                f"Sequencer failure for ecosystem {self.ecosystem_id}: {exc}"
            ) from exc

        receipt_format = self._receipt_format_for_ecosystem(ecosystem)
        try:
            receipt_number = receipt_format.format(
                ecosystem_slug=ecosystem.slug,
                year=now.year,
                month=f"{now.month:02d}",
                value=value,
            )
        except (KeyError, IndexError, ValueError) as exc:
            raise DonationReceiptError(
                f"Bad receipt_format {receipt_format!r}: {exc}"
            ) from exc

        entry.receipt_number = receipt_number
        entry.receipt_issued_at = now
        self.db.flush()

        logger.info(
            "Issued receipt %s for ledger entry id=%d (ecosystem=%s, value=%d)",
            receipt_number, entry.id, ecosystem.slug, value,
        )
        return receipt_number

    def _receipt_format_for_ecosystem(self, ecosystem: Ecosystem) -> str:
        """Read the ecosystem's preferred receipt format string.

        Looks at ``ecosystem.settings["donations"]["receipt_format"]``;
        falls back to :data:`DEFAULT_RECEIPT_FORMAT`. Custom
        formats receive the following keyword arguments:

          - ``ecosystem_slug``
          - ``year``
          - ``month`` (zero-padded string "01".."12")
          - ``value`` (int — the gapless sequence value)

        Operator-defined formats should always include ``value``
        (otherwise the receipt isn't unique). The format is not
        validated here — bad strings surface as DonationReceiptError
        at the format() call.
        """
        settings = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
        donations = settings.get("donations") or {}
        fmt = donations.get("receipt_format")
        if isinstance(fmt, str) and fmt.strip():
            return fmt
        return DEFAULT_RECEIPT_FORMAT


def assign_receipt_number_for_entry(
    db: Session, entry: DonationLedgerEntry, *, force: bool = False
) -> Optional[str]:
    """Module-level convenience wrapper.

    Useful for one-off issuance from webhook handlers that already
    have the ledger entry but don't want to instantiate the service
    explicitly. Returns the receipt number on success, None on
    soft-failure (logs + swallows DonationReceiptError so the
    webhook ack doesn't fail).

    Hard exceptions still propagate — the caller's outer try/except
    handles them.
    """
    service = DonationReceiptService(db, ecosystem_id=entry.ecosystem_id)
    try:
        return service.assign_receipt_number(entry, force=force)
    except DonationReceiptError as exc:
        logger.warning(
            "Soft-failed to assign receipt for entry id=%d: %s", entry.id, exc
        )
        return None
