"""Phase 2: check_activity_allowed pauses ambient categories while an ecosystem
is provisioning, but never blocks interactive_chat on that basis."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.activity_control.gates import check_activity_allowed


def _db():
    # All Ecosystem lookups return an active eco with no activity_control pause.
    eco = SimpleNamespace(id=5, is_active=True, settings={}, slug="brand")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = eco
    return db


def _provisioning(value):
    return patch(
        "modules.services.activity_readiness.is_ecosystem_provisioning",
        return_value=value,
    )


def test_provisioning_blocks_autonomous_tasks():
    with _provisioning(True):
        d = check_activity_allowed(_db(), ecosystem_id=5, category="autonomous_tasks")
    assert d.allowed is False
    assert d.scope == "ecosystem"
    assert "provisioning" in d.reason.lower()


def test_provisioning_does_not_block_interactive_chat():
    with _provisioning(True):
        d = check_activity_allowed(_db(), ecosystem_id=5, category="interactive_chat")
    assert d.allowed is True


def test_not_provisioning_allows_autonomous_tasks():
    with _provisioning(False):
        d = check_activity_allowed(_db(), ecosystem_id=5, category="autonomous_tasks")
    assert d.allowed is True


def test_provisioning_block_keeps_chat_open_in_block_map():
    with _provisioning(True):
        d = check_activity_allowed(_db(), ecosystem_id=5, category="agent_to_agent")
    assert d.allowed is False
    assert d.block.get("interactive_chat") is False
    assert d.block.get("autonomous_tasks") is True
