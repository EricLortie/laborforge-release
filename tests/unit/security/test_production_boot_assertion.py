"""Tests for the fail-closed environment classifier and production boot assertion.

Pins the launch-prep security posture change: the platform's dangerous dev
conveniences used to gate on inconsistent readings of ENVIRONMENT (some modules
fail-open on unset). Now:

- ``modules.security.environment`` classifies unset/unknown as PRODUCTION.
- ``assert_production_safety`` refuses to boot a production(-shaped) process
  with dev-default secrets, an active local-auth bypass, or an unloadable
  GCP secrets provider — and refuses a "development" claim that carries
  production-only configuration (fingerprint cross-check).
"""

from __future__ import annotations

import pytest

from modules.security import environment as env_mod
from modules.security import production_boot_assertion as pba


GOOD = "x" * 48  # comfortably above every minimum length


def _clear_relevant_env(monkeypatch):
    for name in (
        "ENVIRONMENT",
        "SECRETS_PROVIDER",
        "DEFAULT_STORAGE_PROVIDER",
        "CLOUD_OPS_RUNNER_SHARED_SECRET",
        "LABORFORGE_LOCAL_AUTH_BYPASS",
        "APP_SECRET",
        "AUTH_SECRET",
        "REFRESH_SECRET",
        "INTERNAL_SERVICE_JWT_SECRET",
        "GUEST_SESSION_SECRET_KEY",
        "VOICE_SIDECAR_JWT_SECRET",
        "OAUTH2_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)


def _make_production_clean(monkeypatch, tmp_path, component_secrets=("APP_SECRET", "INTERNAL_SERVICE_JWT_SECRET")):
    """Production env with strong secrets and no bypass artifacts."""
    _clear_relevant_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name in component_secrets:
        monkeypatch.setenv(name, GOOD)
    # The dev image used in tests ships modules/dev — neutralize runtime-shape
    # checks so we exercise the env/secret logic in isolation.
    monkeypatch.setattr(pba, "_dev_module_present", lambda: False)
    monkeypatch.setenv(
        "LABORFORGE_LOCAL_AUTH_BYPASS_MARKER", str(tmp_path / "absent.flag")
    )


# --------------------------------------------------------------------------- #
# Environment classifier — fail-closed
# --------------------------------------------------------------------------- #

def test_unset_environment_is_production(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert env_mod.get_effective_environment() == "production"
    assert env_mod.is_production() is True


def test_empty_environment_is_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "   ")
    assert env_mod.is_production() is True


def test_unknown_environment_is_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "porduction")  # typo stays strict
    assert env_mod.is_production() is True


@pytest.mark.parametrize("env", ["development", "dev", "local", "test", "testing", "Development"])
def test_dev_environments_are_not_production(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    assert env_mod.is_production() is False


def test_explicit_argument_is_classified_fail_closed():
    assert env_mod.is_production("") is True
    assert env_mod.is_production("staging") is True
    assert env_mod.is_production("development") is False


# --------------------------------------------------------------------------- #
# Fingerprint cross-check — dev claim + production configuration refuses boot
# --------------------------------------------------------------------------- #

def test_dev_claim_with_production_fingerprint_raises(monkeypatch):
    _clear_relevant_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("SECRETS_PROVIDER", "gcp")
    with pytest.raises(RuntimeError, match="production-only configuration"):
        pba.assert_production_safety(component="api")


def test_dev_claim_with_ops_runner_secret_raises(monkeypatch):
    _clear_relevant_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("CLOUD_OPS_RUNNER_SHARED_SECRET", GOOD)
    with pytest.raises(RuntimeError, match="CLOUD_OPS_RUNNER_SHARED_SECRET"):
        pba.assert_production_safety(component="worker")


def test_clean_dev_environment_passes_silently(monkeypatch):
    _clear_relevant_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    pba.assert_production_safety(component="api")  # no raise


# --------------------------------------------------------------------------- #
# Production checks
# --------------------------------------------------------------------------- #

def test_production_with_strong_secrets_passes(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    pba.assert_production_safety(component="worker")  # no raise


def test_unset_environment_enforces_production_checks(monkeypatch, tmp_path):
    """The headline fail-closed behavior: no ENVIRONMENT at all → production
    strictness (missing required secrets refuse boot)."""
    _clear_relevant_env(monkeypatch)
    monkeypatch.setattr(pba, "_dev_module_present", lambda: False)
    monkeypatch.setenv("LABORFORGE_LOCAL_AUTH_BYPASS_MARKER", str(tmp_path / "absent.flag"))
    with pytest.raises(RuntimeError, match="APP_SECRET is required"):
        pba.assert_production_safety(component="worker")


def test_production_rejects_known_dev_default_secret(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    monkeypatch.setenv("AUTH_SECRET", "dev-auth-secret-change-in-production")
    with pytest.raises(RuntimeError, match="AUTH_SECRET is set to a known dev-default"):
        pba.assert_production_safety(component="worker")


def test_production_rejects_short_secret(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    monkeypatch.setenv("APP_SECRET", "short")
    with pytest.raises(RuntimeError, match="APP_SECRET must be at least 32"):
        pba.assert_production_safety(component="worker")


def test_production_rejects_local_auth_bypass(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    monkeypatch.setenv("LABORFORGE_LOCAL_AUTH_BYPASS", "I_UNDERSTAND_LOCAL_AUTH_BYPASS")
    with pytest.raises(RuntimeError, match="LABORFORGE_LOCAL_AUTH_BYPASS"):
        pba.assert_production_safety(component="worker")


def test_production_rejects_bypass_marker_file(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    marker = tmp_path / "bypass.flag"
    marker.write_text("on")
    monkeypatch.setenv("LABORFORGE_LOCAL_AUTH_BYPASS_MARKER", str(marker))
    with pytest.raises(RuntimeError, match="marker file exists"):
        pba.assert_production_safety(component="worker")


def test_production_rejects_dev_module_in_runtime(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    monkeypatch.setattr(pba, "_dev_module_present", lambda: True)
    with pytest.raises(RuntimeError, match="modules.dev.local_auth"):
        pba.assert_production_safety(component="worker")


def test_production_gcp_provider_requires_importable_client(monkeypatch, tmp_path):
    _make_production_clean(monkeypatch, tmp_path)
    monkeypatch.setenv("SECRETS_PROVIDER", "gcp")
    monkeypatch.setattr(pba, "_gcp_secret_manager_importable", lambda: False)
    with pytest.raises(RuntimeError, match="google-cloud-secret-manager"):
        pba.assert_production_safety(component="worker")


def test_problems_are_aggregated(monkeypatch, tmp_path):
    """All violations are reported together, not one boot at a time."""
    _clear_relevant_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(pba, "_dev_module_present", lambda: False)
    monkeypatch.setenv("LABORFORGE_LOCAL_AUTH_BYPASS_MARKER", str(tmp_path / "absent.flag"))
    monkeypatch.setenv("APP_SECRET", "dev-only-insecure-key-do-not-use-in-production")
    # INTERNAL_SERVICE_JWT_SECRET missing entirely
    with pytest.raises(RuntimeError) as exc:
        pba.assert_production_safety(component="worker")
    message = str(exc.value)
    assert "APP_SECRET is set to a known dev-default" in message
    assert "INTERNAL_SERVICE_JWT_SECRET is required" in message
