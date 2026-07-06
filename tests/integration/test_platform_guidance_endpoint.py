"""
GET /api/public/platform/guidance — the landing page's platform art-project
statement (the admin ecosystem's settings.guidance, visibility-gated).
"""

import pytest


def test_platform_guidance_contract(client, database_session):
    """Anonymous call returns 200 with a `statement` (string or null)."""
    resp = client.get("/api/public/platform/guidance")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "statement" in body
    assert body["statement"] is None or isinstance(body["statement"], str)


def test_platform_guidance_returns_admin_public_statement(client, database_session):
    """A public guidance statement on the admin ecosystem surfaces to anonymous."""
    from modules.models import Ecosystem

    eco = database_session.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if eco is None:
        pytest.skip("no admin ecosystem in test DB")

    original = dict(eco.settings or {})
    patched = dict(eco.settings or {})
    patched["guidance"] = {
        "visibility": "public",
        "statement": "Test platform guidance — integration marker.",
    }
    eco.settings = patched
    database_session.commit()
    try:
        resp = client.get("/api/public/platform/guidance")
        assert resp.status_code == 200, resp.text
        assert resp.json().get("statement") == "Test platform guidance — integration marker."
    finally:
        eco.settings = original
        database_session.commit()


def test_platform_guidance_internal_statement_hidden_from_anonymous(client, database_session):
    """An internal-visibility statement must NOT leak to an anonymous caller."""
    from modules.models import Ecosystem

    eco = database_session.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if eco is None:
        pytest.skip("no admin ecosystem in test DB")

    original = dict(eco.settings or {})
    patched = dict(eco.settings or {})
    patched["guidance"] = {
        "visibility": "internal",
        "statement": "Operators only — should not appear.",
    }
    eco.settings = patched
    database_session.commit()
    try:
        resp = client.get("/api/public/platform/guidance")
        assert resp.status_code == 200, resp.text
        assert resp.json().get("statement") is None
    finally:
        eco.settings = original
        database_session.commit()
