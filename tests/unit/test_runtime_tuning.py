"""Tests for the shared runtime_tuning helpers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules import runtime_tuning


def setup_function(_fn):
    runtime_tuning.reset_cache()


def test_resolve_runtime_config_returns_default_when_db_is_none():
    assert runtime_tuning.resolve_runtime_config(
        "anything", ecosystem_id=1, db=None, default={"x": 1}
    ) == {"x": 1}


def test_resolve_runtime_config_returns_default_when_ecosystem_is_none():
    assert runtime_tuning.resolve_runtime_config(
        "anything", ecosystem_id=None, db=MagicMock(), default={"x": 1}
    ) == {"x": 1}


def test_resolve_runtime_config_dispatches_to_get_X_config():
    """Method `get_prompt_runtime_config` on CascadingConfigManager should be called."""
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_prompt_runtime_config.return_value = {"prompt_reserve_tokens": 12345}

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_runtime_config(
            "prompt_runtime", ecosystem_id=42, db=db, default={}
        )
    assert out == {"prompt_reserve_tokens": 12345}
    fake_mgr.get_prompt_runtime_config.assert_called_once_with(42)


def test_resolve_runtime_config_unwraps_tuple_return_shape():
    """Some legacy get_*_config methods return (dict, source, inherited)."""
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_legacy_config.return_value = ({"hello": "world"}, "ecosystem", False)

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_runtime_config(
            "legacy", ecosystem_id=1, db=db, default={}
        )
    assert out == {"hello": "world"}


def test_resolve_runtime_config_returns_default_when_method_missing():
    db = MagicMock()
    fake_mgr = MagicMock(spec=[])  # no methods

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_runtime_config(
            "nonexistent_group", ecosystem_id=1, db=db, default={"fallback": True}
        )
    assert out == {"fallback": True}


def test_resolve_runtime_config_returns_default_on_exception():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_buggy_config.side_effect = RuntimeError("db down")

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_runtime_config(
            "buggy", ecosystem_id=1, db=db, default={"fallback": True}
        )
    assert out == {"fallback": True}


def test_resolve_path_walks_dotted_paths():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_agent_memory_config.return_value = {
        "limits": {"hit_rate_threshold": 0.42},
    }

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_path(
            "agent_memory", "limits.hit_rate_threshold", 1, db, default=0.6
        )
    assert out == 0.42


def test_resolve_path_returns_default_on_missing_key():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_agent_memory_config.return_value = {"limits": {}}

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_path(
            "agent_memory", "limits.hit_rate_threshold", 1, db, default=0.6
        )
    assert out == 0.6


def test_resolve_path_returns_default_on_intermediate_non_dict():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_agent_memory_config.return_value = {"limits": "not a dict"}

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_path(
            "agent_memory", "limits.hit_rate_threshold", 1, db, default=0.6
        )
    assert out == 0.6


def test_resolve_setting_returns_default_when_db_is_none():
    assert runtime_tuning.resolve_setting(
        "memory_window", ecosystem_id=1, db=None, default=20
    ) == 20


def test_resolve_setting_returns_default_when_ecosystem_is_none():
    assert runtime_tuning.resolve_setting(
        "memory_window", ecosystem_id=None, db=MagicMock(), default=20
    ) == 20


def test_resolve_setting_dispatches_to_get_setting():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_setting.return_value = 42

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_setting(
            "memory_window", ecosystem_id=1, db=db, default=20
        )
    assert out == 42
    fake_mgr.get_setting.assert_called_once_with(1, "memory_window", 20)


def test_resolve_setting_returns_default_on_exception():
    db = MagicMock()
    fake_mgr = MagicMock()
    fake_mgr.get_setting.side_effect = RuntimeError("db down")

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr):
        out = runtime_tuning.resolve_setting(
            "memory_window", ecosystem_id=1, db=db, default=20
        )
    assert out == 20


def test_cached_admin_runtime_config_caches_first_result():
    fake_mgr = MagicMock()
    fake_mgr.get_curator_runtime_config.return_value = {"debounce_seconds": 30}

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr) as mgr_cls, \
         patch("modules.database.SessionLocal") as session_local:
        session_local.return_value.__enter__.return_value = MagicMock()
        session_local.return_value.__exit__.return_value = False

        first = runtime_tuning.cached_admin_runtime_config(
            "curator_runtime", default={"debounce_seconds": 10}
        )
        second = runtime_tuning.cached_admin_runtime_config(
            "curator_runtime", default={"debounce_seconds": 10}
        )

    assert first == {"debounce_seconds": 30}
    assert second == {"debounce_seconds": 30}
    # The CascadingConfigManager should have been instantiated exactly once
    # (second call hit the cache).
    assert mgr_cls.call_count == 1


def test_cached_admin_runtime_config_caches_failure_to_avoid_repeat_io():
    """If the resolver fails on first call, the default is cached so we don't
    keep retrying the DB on every access."""
    with patch("modules.cascading_config.CascadingConfigManager", side_effect=RuntimeError("kaboom")), \
         patch("modules.database.SessionLocal") as session_local:
        session_local.return_value.__enter__.return_value = MagicMock()
        session_local.return_value.__exit__.return_value = False

        first = runtime_tuning.cached_admin_runtime_config(
            "broken", default={"k": 1}
        )
        second = runtime_tuning.cached_admin_runtime_config(
            "broken", default={"k": 1}
        )

    assert first == {"k": 1}
    assert second == {"k": 1}


def test_reset_cache_clears_state():
    fake_mgr = MagicMock()
    fake_mgr.get_anything_config.return_value = {"a": 1}

    with patch("modules.cascading_config.CascadingConfigManager", return_value=fake_mgr), \
         patch("modules.database.SessionLocal") as session_local:
        session_local.return_value.__enter__.return_value = MagicMock()
        session_local.return_value.__exit__.return_value = False

        runtime_tuning.cached_admin_runtime_config("anything", default={"a": 0})
        assert "anything" in runtime_tuning._PROCESS_CACHE

        runtime_tuning.reset_cache()
        assert "anything" not in runtime_tuning._PROCESS_CACHE
