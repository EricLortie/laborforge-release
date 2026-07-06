"""Unit tests for Osprey enforcement service."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from modules.integrations.osprey.enforcement_service import EnforcementService


def _make_verdict(effects=None, applied=False):
    v = MagicMock()
    v.id = 1
    v.verdict_id = "v-1"
    v.ecosystem_id = 42
    v.effects = effects or []
    v.applied = applied
    v.applied_at = None
    return v


class TestApplyVerdict:
    def test_skip_already_applied(self):
        db = MagicMock()
        svc = EnforcementService(db)
        verdict = _make_verdict(applied=True)

        results = svc.apply_verdict(verdict)
        assert results == []
        db.add.assert_not_called()

    def test_idempotent_skip(self):
        db = MagicMock()
        existing = MagicMock()
        existing.id = 99
        existing.status = "applied"
        db.query.return_value.filter.return_value.first.return_value = existing

        svc = EnforcementService(db)
        verdict = _make_verdict(effects=[{"effect_type": "label_add", "target_type": "agent", "target_id": "1", "params": {}}])
        results = svc.apply_verdict(verdict)

        assert len(results) == 1
        assert results[0]["skipped"] is True

    def test_unsupported_effect_skipped(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        svc = EnforcementService(db)
        verdict = _make_verdict(effects=[{"effect_type": "destroy_world", "target_type": "agent", "target_id": "1", "params": {}}])
        results = svc.apply_verdict(verdict)

        assert len(results) == 1
        assert results[0]["status"] == "skipped"

    def test_label_add_applied(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        svc = EnforcementService(db)
        verdict = _make_verdict(effects=[{"effect_type": "label_add", "target_type": "agent", "target_id": "1", "params": {"label": "safe"}}])
        results = svc.apply_verdict(verdict)

        assert len(results) == 1
        assert results[0]["status"] == "applied"
        assert verdict.applied is True

    def test_reject_applied(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        svc = EnforcementService(db)
        verdict = _make_verdict(effects=[{"effect_type": "reject", "target_type": "tool", "target_id": "send_email", "params": {"message": "Blocked"}}])
        results = svc.apply_verdict(verdict)

        assert results[0]["status"] == "applied"
