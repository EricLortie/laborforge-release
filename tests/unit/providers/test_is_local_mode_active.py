"""Unit tests for modules/local_models_overlay.is_local_mode_active.

``is_local_mode_active`` is the runtime observable check that replaces
``is_enabled()`` from any code path that runs in the long-running
api/worker/celery-beat containers. The env-var-based check returns False
in those containers because ``LF_LOCAL_MODELS_ENABLED`` is set on the
seed subprocess only — it's not propagated through docker-compose.

The observable signal: a ``ProviderModel`` row with
``data_source = 'local_models_overlay'`` exists in the database. The
seed-time ``ensure_local_model_rows()`` writes these specifically to
mark "the overlay was applied here," so their presence is unambiguous.

Cover the gating, the explicit-session path, the implicit-session path,
and the fail-closed behavior on DB error.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from modules.local_models_overlay import is_local_mode_active


def _mock_session(has_overlay_row: bool) -> MagicMock:
    """Build a session stub whose query returns one row (or none)."""
    db = MagicMock()
    first = MagicMock() if has_overlay_row else None
    db.query.return_value.filter.return_value.first.return_value = first
    db.close = MagicMock()
    return db


def test_returns_true_when_overlay_row_present_with_explicit_session():
    db = _mock_session(has_overlay_row=True)
    assert is_local_mode_active(db) is True
    # Caller-owned session is NOT closed by this function.
    db.close.assert_not_called()


def test_returns_false_when_no_overlay_row_with_explicit_session():
    db = _mock_session(has_overlay_row=False)
    assert is_local_mode_active(db) is False
    db.close.assert_not_called()


def test_opens_and_closes_session_when_none_passed():
    """The convenience path: no db arg, function manages its own session."""
    db = _mock_session(has_overlay_row=True)
    with patch("modules.database.SessionLocal", return_value=db):
        assert is_local_mode_active() is True
    # Self-opened session MUST be closed even on success.
    db.close.assert_called_once()


def test_fail_closed_on_db_error():
    """Transient DB hiccup must NOT flip the platform into local-mode wording.

    The function is used to gate prompt-context strings; a False positive
    would tell agents "you're on local models, be brief" on a perfectly
    healthy cloud-routed reset. Fail-closed = safer default.
    """
    db = MagicMock()
    db.query.side_effect = RuntimeError("connection refused")
    db.close = MagicMock()
    assert is_local_mode_active(db) is False


def test_fail_closed_when_session_factory_raises():
    """No-db path with a broken SessionLocal — still fail-closed, no crash."""
    with patch(
        "modules.database.SessionLocal",
        side_effect=RuntimeError("pool exhausted"),
    ):
        assert is_local_mode_active() is False
