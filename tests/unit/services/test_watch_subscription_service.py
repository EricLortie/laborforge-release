from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.email_providers.base import InboundEmail
from modules.models import CalendarProvider, ConnectedAccount, Ecosystem, EmailProvider, InboundEvent, IntegrationWatch
from modules.services.watch_subscription_service import WatchSubscriptionService


@pytest.fixture
def db() -> Session:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def watch_test_ecosystem(db: Session) -> Ecosystem:
    slug = "watch-test-ecosystem"
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Watch Test Ecosystem",
            slug=slug,
            description="Test ecosystem for integration watches",
            access_level="private",
            is_active=True,
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


def test_ensure_email_provider_watch_creates_hybrid_watch(db: Session, watch_test_ecosystem: Ecosystem):
    connected_account = ConnectedAccount(
        ecosystem_id=watch_test_ecosystem.id,
        provider_type="google",
        account_email="eric.watch@example.com",
        account_name="Eric Watch",
        granted_scopes=["email"],
        enabled_services=["email"],
        is_active=True,
    )
    db.add(connected_account)
    db.commit()
    db.refresh(connected_account)

    provider = EmailProvider(
        ecosystem_id=watch_test_ecosystem.id,
        provider_name="google_mail",
        display_name="Eric Gmail",
        provider_config={"from_address": "eric.watch@example.com"},
        connected_account_id=connected_account.id,
        is_default=False,
        is_active=True,
        supports_inbound=True,
        inbound_config={"method": "api_poll", "polling_interval": 60},
        oauth_status="authenticated",
        oauth_connected_at=datetime.now(timezone.utc),
        oauth_expires_at=datetime.now(timezone.utc),
        oauth_scopes=["openid", "email"],
    )
    db.add(provider)
    db.commit()
    db.refresh(provider)

    watch = WatchSubscriptionService(db, watch_test_ecosystem.id).ensure_email_provider_watch(provider)
    db.commit()
    db.refresh(watch)

    assert watch.provider_type == "email"
    assert watch.provider_name == "google_mail"
    assert watch.provider_id == provider.id
    assert watch.mode == "hybrid"
    assert watch.status == "watching"
    assert watch.resource_id == "eric.watch@example.com"
    assert watch.connected_account_id == connected_account.id
    assert len(watch.deliveries) == 1
    assert watch.deliveries[0].delivery_type == "service"
    assert watch.deliveries[0].target_service == "inbound_email"


def test_record_inbound_email_event_deduplicates_by_message_id(db: Session, watch_test_ecosystem: Ecosystem):
    provider = EmailProvider(
        ecosystem_id=watch_test_ecosystem.id,
        provider_name="smtp",
        display_name="Support SMTP",
        provider_config={"from_address": "support@example.com"},
        is_default=False,
        is_active=True,
        supports_inbound=True,
        inbound_config={
            "method": "imap",
            "imap_host": "imap.example.com",
            "imap_username": "support@example.com",
            "imap_password": "secret",
            "polling_interval": 60,
        },
        oauth_status="not_required",
    )
    db.add(provider)
    db.commit()
    db.refresh(provider)

    service = WatchSubscriptionService(db, watch_test_ecosystem.id)
    watch = service.ensure_email_provider_watch(provider)
    db.commit()
    db.refresh(watch)

    inbound_email = InboundEmail(
        from_email="customer@example.com",
        to_email="support@example.com",
        subject="Need help",
        body_text="Can you help me?",
        message_id="<message-123@example.com>",
        provider_name="smtp",
    )

    first_event = service.record_inbound_email_event(
        watch=watch,
        provider=provider,
        inbound_email=inbound_email,
        delivery_mode="poll",
    )
    db.commit()
    db.refresh(first_event)

    second_event = service.record_inbound_email_event(
        watch=watch,
        provider=provider,
        inbound_email=inbound_email,
        delivery_mode="poll",
    )
    db.commit()

    assert first_event.id == second_event.id
    assert db.query(InboundEvent).filter(InboundEvent.watch_id == watch.id).count() == 1
    assert db.query(IntegrationWatch).filter(IntegrationWatch.id == watch.id).first().last_event_at is not None


def test_ensure_calendar_provider_watch_tracks_connected_account_and_sync_state(db: Session, watch_test_ecosystem: Ecosystem):
    connected_account = ConnectedAccount(
        ecosystem_id=watch_test_ecosystem.id,
        provider_type="google",
        account_email="calendar.watch@example.com",
        account_name="Calendar Watch",
        granted_scopes=["email", "calendar"],
        enabled_services=["calendar"],
        is_active=True,
    )
    db.add(connected_account)
    db.commit()
    db.refresh(connected_account)

    provider = CalendarProvider(
        ecosystem_id=watch_test_ecosystem.id,
        provider_name="google_calendar",
        display_name="Eric Calendar",
        provider_config={"sync_interval_minutes": 15},
        connected_account_id=connected_account.id,
        is_default=False,
        is_active=True,
        oauth_status="authenticated",
        oauth_connected_at=datetime.now(timezone.utc),
        oauth_expires_at=datetime.now(timezone.utc),
        oauth_scopes=["openid", "email", "https://www.googleapis.com/auth/calendar"],
        default_calendar_id="primary",
        sync_enabled=True,
        last_sync_at=datetime.now(timezone.utc),
    )
    db.add(provider)
    db.commit()
    db.refresh(provider)

    watch = WatchSubscriptionService(db, watch_test_ecosystem.id).ensure_calendar_provider_watch(provider)
    db.commit()
    db.refresh(watch)

    assert watch.provider_type == "calendar"
    assert watch.provider_name == "google_calendar"
    assert watch.provider_id == provider.id
    assert watch.resource_id == "calendar.watch@example.com"
    assert watch.connected_account_id == connected_account.id
    assert watch.mode == "poll"
    assert watch.status == "watching"
    assert watch.cursor_state["default_calendar_id"] == "primary"
