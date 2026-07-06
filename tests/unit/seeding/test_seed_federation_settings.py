"""Tests for federation config seeding from YAML."""

from modules.models import FederationConfig
from modules.seeding.seed_federation_settings import (
    federation_config_fields_from_yaml,
    load_federation_settings_yaml,
    seed_federation_settings,
)


def test_load_federation_settings_yaml_has_master_enabled():
    settings = load_federation_settings_yaml()
    assert settings.get("master", {}).get("enabled") is True
    assert "inbound" in settings
    assert "outbound" in settings


def test_federation_config_fields_from_yaml_maps_sections():
    settings = load_federation_settings_yaml()
    fields = federation_config_fields_from_yaml(settings)
    assert fields["federation_enabled"] is True
    assert fields["inbound_settings"].get("enabled") is True
    assert fields["outbound_settings"].get("enabled") is True
    assert fields["is_active"] is True


def test_seed_federation_settings_creates_row(db_session):
    db_session.query(FederationConfig).delete()
    db_session.commit()

    result = seed_federation_settings(db_session)

    assert result["action"] == "created"
    assert result["federation_enabled"] is True
    row = (
        db_session.query(FederationConfig)
        .filter(FederationConfig.is_active == True)  # noqa: E712
        .first()
    )
    assert row is not None
    assert row.federation_enabled is True
    assert row.inbound_settings.get("a2a", {}).get("enabled") is True


def test_seed_federation_settings_is_idempotent(db_session):
    db_session.query(FederationConfig).delete()
    db_session.commit()

    first = seed_federation_settings(db_session)
    second = seed_federation_settings(db_session)

    assert first["action"] == "created"
    assert second["action"] == "updated"
    assert db_session.query(FederationConfig).count() == 1
