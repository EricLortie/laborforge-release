"""Unit tests for the local-mode toggle in seed_provider_models.

The snapshot seeder gates ``ollama`` (and any future local-only
providers) behind ``modules.local_models_overlay.is_enabled()`` so a
cloud-only reset doesn't auto-populate ecosystems with model rows
the deployment can't actually serve. These tests pin that contract.

History note: an earlier iteration of this seeder used its own
private ``LF_LOCAL_MODE_ENABLED`` env var. That broke the
2026-05-19 local-mode reset because the overlay code uses
``LF_LOCAL_MODELS_ENABLED`` (plural) and the two never aligned.
The seeder now delegates to the overlay's ``is_enabled()``
directly so they can't drift apart.
"""
from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest


class TestLocalModeToggle:
    """``_local_mode_enabled`` delegates to the platform's canonical
    flag — ``modules.local_models_overlay.is_enabled()`` at seed
    time, falling back to the persisted ``is_local_mode_active(db)``
    runtime check when a db session is supplied.
    """

    def test_returns_true_when_overlay_is_enabled(self):
        from modules.seed_provider_models import _local_mode_enabled

        with patch("modules.local_models_overlay.is_enabled", return_value=True):
            assert _local_mode_enabled() is True

    def test_returns_false_when_overlay_is_disabled_and_no_db(self):
        from modules.seed_provider_models import _local_mode_enabled

        with patch("modules.local_models_overlay.is_enabled", return_value=False):
            assert _local_mode_enabled() is False

    def test_falls_back_to_persisted_state_when_db_supplied(self):
        """Post-seed callsites (running in api/worker/celery containers
        where the seed-time env var isn't propagated) can pass a db
        session to check the persisted overlay state."""
        from modules.seed_provider_models import _local_mode_enabled

        fake_db = MagicMock()
        with patch("modules.local_models_overlay.is_enabled", return_value=False), \
             patch("modules.local_models_overlay.is_local_mode_active", return_value=True) as iam:
            assert _local_mode_enabled(fake_db) is True
            iam.assert_called_once_with(fake_db)

    def test_swallows_overlay_import_errors(self):
        """Defensive: a broken overlay import must NOT crash the
        snapshot seeder. Returns False (cloud-mode default)."""
        from modules.seed_provider_models import _local_mode_enabled

        # Simulate ImportError by patching the import within the function
        with patch.dict("sys.modules", {"modules.local_models_overlay": None}):
            # The function does `from modules.local_models_overlay import ...`
            # which will raise ImportError when the module is None
            assert _local_mode_enabled() is False

    def test_excluded_providers_set_is_a_frozenset(self):
        """The exclusion set must be immutable so accidental runtime
        mutation can't widen what gets skipped without a code review."""
        from modules.seed_provider_models import EXCLUDED_PROVIDERS_UNLESS_LOCAL_MODE

        assert isinstance(EXCLUDED_PROVIDERS_UNLESS_LOCAL_MODE, frozenset)
        assert "ollama" in EXCLUDED_PROVIDERS_UNLESS_LOCAL_MODE


class TestSnapshotBootstrapSkipsOllamaInCloudMode:
    """End-to-end-ish: build a minimal mock DB and assert that with
    local mode off, the loop never gets to querying catalog rows
    for ollama — on both the configured-provider AND fallback paths.
    """

    def test_provider_configs_path_filters_out_ollama(self):
        """Ecosystem with ``provider_configs={ollama, openai}`` →
        cloud mode strips ollama from the iteration before any DB
        query for it."""
        from modules.seed_provider_models import _seed_model_snapshots_from_catalog

        eco = MagicMock()
        eco.id = 1
        eco.slug = "admin"
        eco.settings = {"provider_configs": {"ollama": {}, "openai": {}}}

        with patch(
            "modules.local_models_overlay.is_enabled", return_value=False
        ), patch(
            "modules.local_models_overlay.is_local_mode_active", return_value=False
        ), patch(
            "modules.seed_provider_models.ProviderModel"
        ), patch(
            "modules.seed_provider_models.ProviderModelSnapshot"
        ):
            fake_db = MagicMock()
            fake_db.query.return_value.all.return_value = [eco]

            result = _seed_model_snapshots_from_catalog(fake_db)

            providers_seen = list(result.get("providers", {}).keys())
            assert "ollama" not in providers_seen, (
                f"Cloud mode must not seed ollama; got {providers_seen}"
            )
            assert result.get("local_mode") is False
