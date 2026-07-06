"""Tests for launch-proof persona coverage via scheduled bootstrap tasks."""

from unittest.mock import MagicMock

from modules.services.platform_integrity_service import _count_launch_persona_bootstrap_tasks


def test_count_launch_persona_bootstrap_tasks_returns_scalar():
    """ORM chain ends in scalar(); zero-or-none becomes 0."""
    db = MagicMock()
    chain = MagicMock()
    db.query.return_value = chain
    chain.filter.return_value = chain
    chain.scalar.return_value = None

    assert _count_launch_persona_bootstrap_tasks(db, 99) == 0

    chain.scalar.return_value = 7
    assert _count_launch_persona_bootstrap_tasks(db, 99) == 7
