"""Unit tests for the HIPAA BAA enforcement helpers (closes P0-1)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.comms.compliance import (
    BAA_COMPLIANCE_TAG,
    HIPAABAAViolation,
    enforce_baa,
    is_baa_eligible,
    is_healthcare_mode,
)


# ----- is_baa_eligible -----------------------------------------------------


def test_baa_eligible_when_yaml_lists_the_tag():
    assert is_baa_eligible({
        "compliance": ["tcpa", "gdpr", "hipaa_baa_eligible"],
    }) is True


def test_baa_eligible_when_alternate_key_used():
    """Some YAMLs may use compliance_tags instead of compliance."""
    assert is_baa_eligible({
        "compliance_tags": ["hipaa_baa_eligible"],
    }) is True


def test_baa_eligible_when_tag_is_string_not_list():
    """Tolerate the unusual single-string YAML shape."""
    assert is_baa_eligible({"compliance": "hipaa_baa_eligible"}) is True


def test_baa_eligible_case_insensitive():
    assert is_baa_eligible({"compliance": ["HIPAA_BAA_ELIGIBLE"]}) is True


def test_baa_not_eligible_when_tag_absent():
    assert is_baa_eligible({"compliance": ["gdpr", "tcpa"]}) is False


def test_baa_not_eligible_when_compliance_missing():
    assert is_baa_eligible({"capabilities": ["messaging.send"]}) is False


def test_baa_not_eligible_for_empty_or_none():
    assert is_baa_eligible(None) is False
    assert is_baa_eligible({}) is False


def test_baa_compliance_tag_constant_is_canonical():
    """Sanity check — the constant matches what we look for."""
    assert BAA_COMPLIANCE_TAG == "hipaa_baa_eligible"


# ----- is_healthcare_mode -------------------------------------------------


def test_healthcare_mode_reads_cascading_config():
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = True
        assert is_healthcare_mode(db, ecosystem_id=42) is True
        MockCascade.return_value.get_setting.assert_called_once_with(
            42, "compliance.healthcare_mode", default=False,
        )


def test_healthcare_mode_default_false_when_unset():
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = False
        assert is_healthcare_mode(db, ecosystem_id=42) is False


def test_healthcare_mode_returns_false_on_cascade_error():
    """Defensive: cascade failure → False (fail-open). Refusing every
    legitimate send because the cascade reader transiently failed is
    worse than briefly failing to enforce."""
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.side_effect = RuntimeError("db gone")
        assert is_healthcare_mode(db, ecosystem_id=42) is False


def test_healthcare_mode_false_when_cascading_config_unimportable():
    import sys
    monkeypatch_modules = {"modules.cascading_config": None}
    db = MagicMock()
    # Use built-in patch.dict for sys.modules.
    original = sys.modules.get("modules.cascading_config", "MISSING")
    try:
        sys.modules["modules.cascading_config"] = None
        assert is_healthcare_mode(db, ecosystem_id=42) is False
    finally:
        if original == "MISSING":
            sys.modules.pop("modules.cascading_config", None)
        else:
            sys.modules["modules.cascading_config"] = original


# ----- enforce_baa --------------------------------------------------------


def test_enforce_baa_allows_non_healthcare_tenant():
    """When the tenant isn't in healthcare mode, BAA eligibility doesn't
    matter — the gate is open."""
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = False
        result = enforce_baa(
            db=db, ecosystem_id=1, channel="telegram",
            provider_name="telegram",
            provider_config={},  # no BAA, but doesn't matter
        )
    assert result is None  # allowed


def test_enforce_baa_allows_healthcare_tenant_on_baa_provider():
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = True
        result = enforce_baa(
            db=db, ecosystem_id=1, channel="whatsapp",
            provider_name="twilio_whatsapp",
            provider_config={"compliance": ["hipaa_baa_eligible"]},
        )
    assert result is None


def test_enforce_baa_refuses_healthcare_tenant_on_non_baa_provider():
    """The actual gate firing — refuses + returns a useful reason."""
    db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = True
        result = enforce_baa(
            db=db, ecosystem_id=1, channel="telegram",
            provider_name="telegram",
            provider_config={"compliance": ["gdpr"]},  # no BAA
        )
    assert result is not None
    assert "healthcare" in result.lower()
    assert "telegram" in result
    assert "BAA-eligible" in result


def test_hipaa_baa_violation_is_runtime_error_subclass():
    """Caller code that catches RuntimeError keeps working."""
    assert issubclass(HIPAABAAViolation, RuntimeError)


# ----- factory integration -----------------------------------------------


def test_factory_raises_violation_for_healthcare_tenant_on_non_baa():
    """The messaging factory raises HIPAABAAViolation rather than
    returning a working provider object — agent's tool call gets a
    clear typed error."""
    from modules.messaging_providers import get_messaging_provider

    inst = MagicMock()
    inst.id = 1
    inst.state = "healthy"
    inst.enabled = True
    inst.provider_name = "telegram"
    inst.channel = "telegram"
    inst.config = {
        "telegram_bot_token": "fake",
        "compliance": ["gdpr"],  # not BAA
    }

    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = inst
    db.query.return_value = chain

    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = True  # healthcare mode

        with pytest.raises(HIPAABAAViolation, match="healthcare"):
            get_messaging_provider(name="telegram", ecosystem_id=1, db=db)


def test_factory_allows_baa_provider_for_healthcare_tenant():
    from modules.messaging_providers import get_messaging_provider

    inst = MagicMock()
    inst.id = 1
    inst.state = "healthy"
    inst.enabled = True
    inst.provider_name = "twilio_whatsapp"
    inst.channel = "whatsapp"
    inst.config = {
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "fake",
        "twilio_whatsapp_number": "+15551234567",
        "compliance": ["hipaa_baa_eligible"],
    }

    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = inst
    db.query.return_value = chain

    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = True
        provider = get_messaging_provider(
            name="twilio_whatsapp", ecosystem_id=1, db=db,
        )
    assert provider is not None
