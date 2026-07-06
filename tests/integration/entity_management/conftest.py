"""Integration-test fixtures for ``modules.services.entity_management.*``.

These tests run against a real Postgres database (via the schema-isolated
test session set up by ``tests/conftest.py``) and exercise the four-door
convergence contract end-to-end: every public service method should
produce a row that the application's read paths and consistency
invariants accept.

Fixtures:

  * ``fresh_ecosystem`` -- function-scoped ecosystem with a unique slug,
    inserted via direct ORM (the rollback fixture below handles cleanup)
    so the test's *own* service-create-then-read shape is unambiguous.
  * ``rollback_session`` -- a session that wraps each test in a SAVEPOINT
    rolled back at teardown. Keeps integration tests hermetic.

Use ``rollback_session`` whenever a test creates rows; use
``database_session`` directly only for read-only assertions.
"""

from __future__ import annotations

import uuid
from typing import Iterator

import pytest


@pytest.fixture
def rollback_session(database_session):
    """Per-test session wrapped in a savepoint; rolls back at teardown.

    The base ``database_session`` is session-scoped; if a test commits
    inside it, the changes persist to the schema-isolated DB until the
    cleanup in ``tests/integration/conftest.py`` fires at session end.
    For parity tests that exercise *commit semantics* (the services
    auto-commit), we wrap each test in a SAVEPOINT and roll it back so
    one test's writes never leak into the next.
    """
    # Begin a SAVEPOINT. SQLAlchemy 2.x nested transaction.
    nested = database_session.begin_nested()
    try:
        yield database_session
    finally:
        # Roll back the SAVEPOINT; outer transaction stays clean.
        try:
            nested.rollback()
        except Exception:
            pass


@pytest.fixture
def fresh_ecosystem(rollback_session) -> Iterator:
    """Create a brand-new ecosystem with a unique slug for this test."""
    from modules.models import Ecosystem

    suffix = uuid.uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Parity Test {suffix}",
        slug=f"parity-test-{suffix}",
        description="Created by tests/integration/entity_management/",
        is_active=True,
    )
    rollback_session.add(ecosystem)
    rollback_session.flush()  # populate ecosystem.id; no commit
    yield ecosystem


@pytest.fixture
def fresh_admin_ecosystem(rollback_session) -> Iterator:
    """Find or create the admin ecosystem.

    Some service paths (system-agent cascade, etc.) need a real admin
    ecosystem to exist. Most stacks already have ``slug="admin"`` from
    the system seed; the fixture finds it if so, otherwise creates a
    stub inside the SAVEPOINT.
    """
    from modules.models import Ecosystem

    admin = (
        rollback_session.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    )
    if admin is not None:
        yield admin
        return

    admin = Ecosystem(
        name="Admin",
        slug="admin",
        description="System administration",
        is_active=True,
    )
    rollback_session.add(admin)
    rollback_session.flush()
    yield admin


@pytest.fixture
def fresh_mcp_definition(rollback_session) -> Iterator:
    """Create a brand-new MCPServerDefinition with a unique name.

    MCPInstanceService.upsert_by_instance_name validates the referenced
    definition exists; this fixture gives each test its own definition
    row so concurrent tests don't collide on the unique-name index.
    """
    from modules.models import MCPServerDefinition

    suffix = uuid.uuid4().hex[:8]
    definition = MCPServerDefinition(
        name=f"parity-mcp-{suffix}",
        display_name=f"Parity MCP {suffix}",
        description="Created by tests/integration/entity_management/",
        transport_type="sse",
        scope="ecosystem",
    )
    rollback_session.add(definition)
    rollback_session.flush()
    yield definition
