"""Fresh-install gate assertions — only run after ``lf tools run fresh-install``.

The host orchestrator wipes volumes, runs reset or bootstrap, then executes::

    docker exec -e PYTEST_DB_MODE=shared \\
        -e FRESH_INSTALL_ADMIN_EMAIL=... \\
        laborforge-dev-api-1 \\
        pytest tests/integration/system/test_fresh_install_smoke.py -q
"""

from __future__ import annotations

import os

import pytest

from tests.integration.system.fresh_install_assertions import (
    assert_admin_ecosystem_and_agents,
    assert_auth_surface_ready,
    assert_needs_setup_false,
    assert_optional_chat_reply,
    assert_superuser_ready,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_seeded_db,
]

_SKIP_REASON = (
    "Fresh-install gate only runs after lf tools run fresh-install "
    "(sets FRESH_INSTALL_GATE=1)"
)


@pytest.fixture(autouse=True)
def _require_fresh_install_gate():
    if os.environ.get("FRESH_INSTALL_GATE", "").strip() != "1":
        pytest.skip(_SKIP_REASON)


def test_needs_setup_false():
    assert_needs_setup_false()


def test_admin_ecosystem_and_agents():
    assert_admin_ecosystem_and_agents()


def test_superuser_ready():
    assert_superuser_ready()


def test_auth_surface_ready():
    assert_auth_surface_ready()


def test_optional_chat_reply():
    assert_optional_chat_reply()
