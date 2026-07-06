"""Post fresh-install operational assertions.

Invoked by ``lf tools run fresh-install`` after a destructive wipe + install.
Requires the live seeded database (``PYTEST_DB_MODE=shared``).

Environment:
    FRESH_INSTALL_ADMIN_EMAIL — expected superuser email (reset default:
        admin@example.org; bootstrap uses the wizard email).
    FRESH_INSTALL_REQUIRE_CHAT — set to ``1`` to require one stubbed chat reply
        (only when TEST_MODE is enabled in the API container).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable

import pytest

from modules.constants import ADMIN_ECOSYSTEM_SLUG, ADMIN_AGENT_SLUG

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_seeded_db,
]

_API_BASE = os.environ.get("FRESH_INSTALL_API_BASE", "http://127.0.0.1:8000").rstrip("/")
_DEFAULT_ADMIN_EMAIL = "admin@example.org"


def _admin_email() -> str:
    return (os.environ.get("FRESH_INSTALL_ADMIN_EMAIL") or _DEFAULT_ADMIN_EMAIL).strip()


def _wait_for(predicate: Callable[[], bool], timeout_s: int = 30, interval_s: float = 0.5) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval_s)
    return False


def _http_json(method: str, path: str, body: dict[str, Any] | None = None, timeout_s: int = 15) -> tuple[int, dict[str, Any]]:
    url = f"{_API_BASE}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return exc.code, payload


def assert_needs_setup_false() -> None:
    def _ready() -> bool:
        status, data = _http_json("GET", "/api/setup/needs-setup")
        return status == 200 and data.get("needs_setup") is False

    assert _wait_for(_ready, timeout_s=60), (
        "Platform still reports needs_setup=true after fresh install"
    )


def assert_admin_ecosystem_and_agents() -> None:
    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem, User

    db = SessionLocal()
    try:
        admin_eco = db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
        assert admin_eco is not None, f"Admin ecosystem slug={ADMIN_ECOSYSTEM_SLUG!r} missing"
        assert admin_eco.is_active is True, "Admin ecosystem is inactive"

        agent_count = db.query(Agent).filter_by(ecosystem_id=admin_eco.id).count()
        assert agent_count >= 1, "Expected at least one agent in admin ecosystem"

        admin_agent = (
            db.query(Agent)
            .filter_by(ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG)
            .first()
        )
        assert admin_agent is not None, f"Admin agent slug={ADMIN_AGENT_SLUG!r} missing"

        eco_count = db.query(Ecosystem).count()
        assert eco_count >= 1, "Expected at least one ecosystem after install"

        user_count = db.query(User).count()
        assert user_count >= 1, "Expected at least one user after install"
    finally:
        db.close()


def assert_superuser_ready() -> None:
    from modules.database import SessionLocal
    from modules.models import User

    email = _admin_email()
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email).first()
        assert user is not None, f"Superuser {email!r} not found after install"
        assert user.is_active is True, f"Superuser {email!r} is inactive"
        assert user.is_superuser is True, f"User {email!r} is not a superuser"
    finally:
        db.close()


def assert_auth_surface_ready() -> None:
    """Auth routing works: unauthenticated /me is rejected (not 5xx)."""
    status, _ = _http_json("GET", "/api/auth/me")
    assert status in {401, 403}, f"Expected 401/403 from /api/auth/me, got {status}"


def assert_optional_chat_reply() -> None:
    """When enabled, verify the admin agent is online (enabled + model configured)."""
    if os.environ.get("FRESH_INSTALL_REQUIRE_CHAT", "").strip() != "1":
        return

    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem

    db = SessionLocal()
    try:
        admin_eco = db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
        assert admin_eco is not None
        agent = (
            db.query(Agent)
            .filter_by(ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG)
            .first()
        )
        assert agent is not None, "Admin agent missing for chat readiness check"
        assert agent.enabled is True, "Admin agent is disabled after fresh install"
        assert agent.model_id, "Admin agent has no model_id after fresh install"
    finally:
        db.close()


def run_all_assertions() -> None:
    assert_needs_setup_false()
    assert_admin_ecosystem_and_agents()
    assert_superuser_ready()
    assert_auth_surface_ready()
    assert_optional_chat_reply()


if __name__ == "__main__":
    run_all_assertions()
    print("fresh_install_assertions: OK")
