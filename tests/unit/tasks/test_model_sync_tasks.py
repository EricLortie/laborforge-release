import logging
from unittest.mock import patch

from modules.tasks import model_sync_tasks
from modules.tasks.model_sync_tasks import is_openrouter_configured, sync_model_pricing


def test_is_openrouter_configured_uses_imported_api_keys_when_env_missing():
    with patch.dict("os.environ", {}, clear=True):
        with patch(
            "modules.import_api_keys.APIKeyImporter.load_api_keys_config",
            return_value={"openrouter": {"api_key": "sk-or-test"}},
        ):
            assert is_openrouter_configured() is True


def test_is_openrouter_configured_rejects_placeholder_file_values():
    with patch.dict("os.environ", {}, clear=True):
        with patch(
            "modules.import_api_keys.APIKeyImporter.load_api_keys_config",
            return_value={"openrouter": {"api_key": "placeholder-openrouter"}},
        ):
            assert is_openrouter_configured() is False


def test_sync_model_pricing_skip_path_is_loud(caplog):
    """Regression: previously a DEBUG-level silent skip. The dynamic pricing
    system is entirely gated on OpenRouter, so the operator MUST see the
    gate when the key is missing. The skip path must:
      1. Log at WARNING (operator sees in logs / log aggregator)
      2. Emit a timeline event (operator sees in admin UI)
      3. Return ``skip_alarmed: True`` so callers can detect the alarm path
    """
    with patch.object(model_sync_tasks, "is_openrouter_configured", return_value=False):
        with patch.object(model_sync_tasks, "_emit_sync_skip_timeline_event") as emit_mock:
            with caplog.at_level(logging.WARNING, logger=model_sync_tasks.logger.name):
                # Celery task `bind=True` means we'd normally pass `self` but
                # the function body never uses it; calling .run() bypasses
                # the celery harness entirely for unit-test purposes.
                result = sync_model_pricing.run()

    assert result["status"] == "skipped"
    assert result["skip_alarmed"] is True
    assert "OPENROUTER_API_KEY" in result["reason"] or "OpenRouter" in result["reason"]
    emit_mock.assert_called_once()
    emit_kwargs = emit_mock.call_args.kwargs
    assert emit_kwargs["reason"] == "openrouter_not_configured"
    # WARNING-level log must mention the env var so the operator knows the fix
    warning_records = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("OPENROUTER_API_KEY" in r.getMessage() for r in warning_records)


def test_sync_model_pricing_skip_emit_is_non_fatal(caplog):
    """The skip-emit helper must never raise — if the timeline insert itself
    fails (DB unreachable in early bootstrap, table missing on a partial
    schema), the task should still return its skip dict cleanly.
    """
    with patch.object(model_sync_tasks, "is_openrouter_configured", return_value=False):
        with patch(
            "modules.timeline.emitters.emit_model_event",
            side_effect=RuntimeError("timeline table missing"),
        ):
            with patch.object(model_sync_tasks, "SessionLocal") as session_local:
                # Even if emit raises, the task call must still return the skip dict.
                # SessionLocal() is called inside the helper; mock it to return a
                # context-manager-style db that won't choke on .commit/.close.
                fake_db = session_local.return_value
                fake_db.commit.return_value = None
                fake_db.close.return_value = None
                result = sync_model_pricing.run()

    assert result["status"] == "skipped"
    assert result["skip_alarmed"] is True
