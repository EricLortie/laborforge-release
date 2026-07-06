import pytest

from modules.security.secret_config import get_required_secret


def test_get_required_secret_returns_env_value_when_valid(monkeypatch):
    monkeypatch.setenv("TEST_SECRET", "very-strong-secret-value")
    value = get_required_secret(
        env_name="TEST_SECRET",
        environment="production",
        disallowed_values={"CHANGE_ME"},
        dev_fallback="dev-fallback",
        min_length=16,
    )
    assert value == "very-strong-secret-value"


def test_get_required_secret_raises_in_production_when_missing(monkeypatch):
    monkeypatch.delenv("TEST_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="TEST_SECRET must be set"):
        get_required_secret(
            env_name="TEST_SECRET",
            environment="production",
            disallowed_values={"CHANGE_ME"},
            dev_fallback="dev-fallback",
            min_length=16,
        )


def test_get_required_secret_raises_in_production_when_placeholder(monkeypatch):
    monkeypatch.setenv("TEST_SECRET", "CHANGE_ME")
    with pytest.raises(RuntimeError, match="TEST_SECRET must be set"):
        get_required_secret(
            env_name="TEST_SECRET",
            environment="production",
            disallowed_values={"CHANGE_ME"},
            dev_fallback="dev-fallback",
            min_length=16,
        )


def test_get_required_secret_uses_dev_fallback_in_non_production(monkeypatch):
    monkeypatch.delenv("TEST_SECRET", raising=False)
    value = get_required_secret(
        env_name="TEST_SECRET",
        environment="development",
        disallowed_values={"CHANGE_ME"},
        dev_fallback="dev-fallback",
        min_length=16,
    )
    assert value == "dev-fallback"
