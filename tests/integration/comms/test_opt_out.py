"""Integration tests for the opt-out registry against real Postgres.

Covers:
  - record_opt_out → row exists with revoked_at NULL
  - is_opted_out reflects state
  - record_opt_in → row's revoked_at is set; is_opted_out flips to False
  - process_inbound full flow for STOP and START keywords
  - normalization: same recipient under different formats hits the
    unique constraint as expected
"""

from __future__ import annotations

import pytest

from modules.comms.compliance import OptOutService
from modules.models import CommsOptOut


@pytest.fixture
def service(database_session):
    return OptOutService(database_session)


@pytest.fixture(autouse=True)
def _cleanup(database_session, test_ecosystem):
    yield
    database_session.query(CommsOptOut).filter(
        CommsOptOut.ecosystem_id == test_ecosystem.id
    ).delete(synchronize_session=False)
    database_session.commit()


def test_record_opt_out_creates_row(database_session, service, test_ecosystem):
    row = service.record_opt_out(
        ecosystem_id=test_ecosystem.id,
        channel="sms", recipient="+15551234567",
        keyword="STOP",
    )
    database_session.commit()
    assert row.recipient_address == "+15551234567"
    assert row.revoked_at is None
    assert row.reason == "STOP"
    assert row.source == "inbound_keyword"


def test_is_opted_out_reflects_state(database_session, service, test_ecosystem):
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is False

    service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567", keyword="STOP",
    )
    database_session.commit()

    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is True


def test_normalization_treats_formatted_phones_as_equivalent(
    database_session, service, test_ecosystem,
):
    # Record opt-out using one format ...
    service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="whatsapp:+1 (555) 123-4567",
        keyword="STOP",
    )
    database_session.commit()
    # ... and look up via a totally different format. Both must
    # normalize to +15551234567 and hit the same row.
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567",
    ) is True
    # And the unique constraint should prevent a second row in the same
    # logical address space.
    second = service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+1-555-123-4567",
        keyword="UNSUBSCRIBE",
    )
    database_session.commit()
    # Same row updated, not a new one.
    assert (
        database_session.query(CommsOptOut)
        .filter(
            CommsOptOut.ecosystem_id == test_ecosystem.id,
            CommsOptOut.channel == "sms",
        )
        .count()
    ) == 1


def test_record_opt_in_revokes_existing(database_session, service, test_ecosystem):
    service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567", keyword="STOP",
    )
    database_session.commit()

    revoked = service.record_opt_in(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567",
    )
    database_session.commit()

    assert revoked is not None
    assert revoked.revoked_at is not None
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is False


def test_record_opt_in_no_existing_row_returns_none(
    database_session, service, test_ecosystem,
):
    revoked = service.record_opt_in(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567",
    )
    assert revoked is None


def test_process_inbound_stop_records(database_session, service, test_ecosystem):
    out_kw, in_kw = service.process_inbound(
        ecosystem_id=test_ecosystem.id, channel="sms",
        from_address="+15551234567",
        body="STOP",
    )
    database_session.commit()
    assert out_kw == "STOP"
    assert in_kw is None
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is True


def test_process_inbound_start_revokes(database_session, service, test_ecosystem):
    service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567", keyword="STOP",
    )
    database_session.commit()

    out_kw, in_kw = service.process_inbound(
        ecosystem_id=test_ecosystem.id, channel="sms",
        from_address="+15551234567",
        body="START",
    )
    database_session.commit()
    assert out_kw is None
    assert in_kw == "START"
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is False


def test_process_inbound_non_keyword_is_noop(database_session, service, test_ecosystem):
    out_kw, in_kw = service.process_inbound(
        ecosystem_id=test_ecosystem.id, channel="sms",
        from_address="+15551234567",
        body="hello, can you help me?",
    )
    assert (out_kw, in_kw) == (None, None)
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="sms", recipient="+15551234567",
    ) is False


def test_isolation_per_ecosystem_and_channel(database_session, service, test_ecosystem):
    # Opt out of SMS in this ecosystem.
    service.record_opt_out(
        ecosystem_id=test_ecosystem.id, channel="sms",
        recipient="+15551234567", keyword="STOP",
    )
    database_session.commit()
    # WhatsApp from same number, same ecosystem — independent.
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id, channel="whatsapp",
        recipient="+15551234567",
    ) is False
    # SMS from same number, different ecosystem — independent.
    assert service.is_opted_out(
        ecosystem_id=test_ecosystem.id + 99999,  # nonexistent
        channel="sms", recipient="+15551234567",
    ) is False
