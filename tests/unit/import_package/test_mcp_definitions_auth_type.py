"""Drift guard: seed_mcp_definitions must persist auth_type from the manifest.

The seeder reads `auth_type` from the manifest into the config dict but
historically never wrote it to MCPServerDefinition.auth_type on create
OR update. Every definition silently defaulted to the column default
(`static`) regardless of what the package declared — which is why
liminal-game's `shared_secret_jwt` auth_type didn't persist after
PR #220 added the enum value. The auth_minter dispatched on
auth_type, but auth_type read `static` from the DB and the JWT
minter never fired.

This test guards against any future regression that drops auth_type
from the write path again.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def _config(**overrides):
    base = {
        "display_name": "Test Server",
        "description": "test",
        "transport_type": "http",
        "scope": "platform",
        "is_internal": True,
        "is_official": False,
        "required_secrets": [],
        "config_schema": {},
        "default_permissions": {},
        "default_capability_tags": [],
        "auth_type": "shared_secret_jwt",
    }
    base.update(overrides)
    return base


def _empty_db():
    """A db mock where the first() lookup returns None (create branch)."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    return db


def _db_with_existing(definition):
    """A db mock where the first() lookup returns an existing definition (update branch)."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = definition
    return db


def test_create_branch_persists_auth_type(monkeypatch):
    """A brand-new definition must receive auth_type from the manifest."""
    from modules.seed_mcp_definitions import _seed_server_definition

    # build_tenancy_metadata_from_config is called internally; stub it out so
    # we don't depend on the full metadata schema for this focused test.
    monkeypatch.setattr(
        "modules.seed_mcp_definitions.build_tenancy_metadata_from_config",
        lambda _cfg: {},
    )

    db = _empty_db()
    created = {}

    def _capture_add(definition):
        # Capture every attribute set on the new definition for assertion.
        created["auth_type"] = definition.auth_type

    db.add.side_effect = _capture_add

    # Stub MCPServerDefinition constructor so we don't need a real ORM session.
    class _FakeDef:
        # Class-level `name` mirrors the ORM column descriptor. The seeder's
        # existence lookup evaluates `MCPServerDefinition.name == server_key`
        # at class level (the result is a no-op against the MagicMock query),
        # so the attribute merely has to exist on the class — without it the
        # filter expression raises AttributeError before the create branch runs.
        name = None

        def __init__(self, **kw):
            for k, v in kw.items():
                setattr(self, k, v)
            # Mirror the columns the function reads back later.
            self.capability_metadata = kw.get("capability_metadata") or {}
            self.default_action_point_cost = kw.get("default_action_point_cost", 5)
    monkeypatch.setattr("modules.seed_mcp_definitions.MCPServerDefinition", _FakeDef)

    _seed_server_definition(db, "test-server", _config(auth_type="shared_secret_jwt"))
    assert created["auth_type"] == "shared_secret_jwt", (
        "auth_type from the manifest was not persisted to the new definition. "
        "Check _seed_server_definition's create branch."
    )


def test_update_branch_persists_auth_type(monkeypatch):
    """An existing definition's auth_type must be updated from the manifest."""
    from modules.seed_mcp_definitions import _seed_server_definition

    monkeypatch.setattr(
        "modules.seed_mcp_definitions.build_tenancy_metadata_from_config",
        lambda _cfg: {},
    )

    # Start the existing row at a different value so the update is observable.
    existing = MagicMock()
    existing.auth_type = "static"
    existing.capability_metadata = {}
    db = _db_with_existing(existing)

    _seed_server_definition(db, "test-server", _config(auth_type="oauth"))

    assert existing.auth_type == "oauth", (
        "auth_type from the manifest was not persisted to the existing definition. "
        "Check _seed_server_definition's update branch."
    )


def test_default_when_manifest_omits_auth_type(monkeypatch):
    """Missing auth_type in the manifest falls back to 'none', not 'static'.

    `'static'` is the column default in the schema, but the seeder should
    write an explicit value so the DB reflects what the seeder believes,
    not whatever the column happened to default to.
    """
    from modules.seed_mcp_definitions import _seed_server_definition

    monkeypatch.setattr(
        "modules.seed_mcp_definitions.build_tenancy_metadata_from_config",
        lambda _cfg: {},
    )

    existing = MagicMock()
    existing.auth_type = "static"  # leftover from old data
    existing.capability_metadata = {}
    db = _db_with_existing(existing)

    config = _config()
    del config["auth_type"]  # manifest omits the field
    _seed_server_definition(db, "test-server", config)

    assert existing.auth_type == "none", (
        "When the manifest omits auth_type, the seeder should default to 'none' "
        "explicitly rather than leaving the prior value or the column default."
    )
