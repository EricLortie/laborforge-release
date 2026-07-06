"""Unit tests for the ``CoWriteRunner`` (PR #13a of the Phase 1
sequence in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

The runner is pure (never opens / closes / commits a transaction)
so these tests mock the SQLAlchemy ``Session`` and use lightweight
stand-in classes for the ORM models. The integration with real
``ConnectedAccount`` rows is covered by the bind_self_to_channel
integration tests (PR #10) once both PRs are on main.
"""

from __future__ import annotations

import sys
import types
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest

from modules.api._provider_kinds.kind_config import CoWriteDescriptor
from modules.services.co_write_runner import (
    CoWriteResult,
    CoWriteRunner,
    _resolve_model_cls,
    build_connected_account_payload,
)


# ---------------------------------------------------------------------------
# Test ORM stand-ins
# ---------------------------------------------------------------------------


class _FakeColumn:
    """Stand-in for a SQLAlchemy column so ``==`` produces a filter
    expression the mock query can record.
    """

    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return ("==", self.name, other)


class _FakeRow:
    """Generic ORM-like row. ``id`` populated by the runner's
    ``db.flush()`` simulation.
    """

    ecosystem_id = _FakeColumn("ecosystem_id")
    account_email = _FakeColumn("account_email")
    provider_type = _FakeColumn("provider_type")

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)
        self.id = None  # set on flush


class _FakeRowNoTenantColumn(_FakeRow):
    """For tests where the model has no ``ecosystem_id`` column."""

    ecosystem_id = None  # not a column

    def __init__(self, **kwargs):
        kwargs.pop("ecosystem_id", None)
        super().__init__(**kwargs)


class _FakePrimary:
    """Primary ``*Provider`` row with a link-back field."""

    def __init__(self):
        self.id = 100
        self.connected_account_id = None


# ---------------------------------------------------------------------------
# DB mock
# ---------------------------------------------------------------------------


class _MockDb:
    def __init__(self, *, existing=None):
        self._existing = existing
        self.added: List[Any] = []
        self.flushes = 0
        self.next_id = 500

    def query(self, model_cls):
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.first.return_value = self._existing
        self.last_query_chain = chain
        self.last_query_model = model_cls
        return chain

    def add(self, row):
        self.added.append(row)

    def flush(self):
        self.flushes += 1
        for row in self.added:
            if row.id is None:
                row.id = self.next_id
                self.next_id += 1


# ---------------------------------------------------------------------------
# _resolve_model_cls
# ---------------------------------------------------------------------------


class TestResolveModelCls:
    def test_resolves_dotted_path(self):
        # Inject a fake module into sys.modules so we don't depend on
        # the heavy ``modules.models`` import.
        fake = types.ModuleType("modules._test_co_write_fake")
        fake.TargetCls = type("TargetCls", (), {})
        sys.modules["modules._test_co_write_fake"] = fake
        try:
            cls = _resolve_model_cls(
                "modules._test_co_write_fake.TargetCls"
            )
            assert cls is fake.TargetCls
        finally:
            del sys.modules["modules._test_co_write_fake"]

    def test_rejects_no_dot(self):
        with pytest.raises(ValueError, match="dotted path"):
            _resolve_model_cls("NoDots")

    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="dotted path"):
            _resolve_model_cls("")

    def test_unimportable_module_raises(self):
        with pytest.raises(ValueError, match="not importable"):
            _resolve_model_cls("modules._no_such_module.X")

    def test_missing_class_raises(self):
        fake = types.ModuleType("modules._test_co_write_fake2")
        sys.modules["modules._test_co_write_fake2"] = fake
        try:
            with pytest.raises(ValueError, match="not found"):
                _resolve_model_cls(
                    "modules._test_co_write_fake2.NoSuchCls"
                )
        finally:
            del sys.modules["modules._test_co_write_fake2"]


# ---------------------------------------------------------------------------
# Helper to patch model resolution for the rest of the tests
# ---------------------------------------------------------------------------


@pytest.fixture
def patch_resolve(monkeypatch):
    def _patch(model_cls):
        monkeypatch.setattr(
            "modules.services.co_write_runner._resolve_model_cls",
            lambda dotted: model_cls,
        )

    return _patch


# ---------------------------------------------------------------------------
# Insert path
# ---------------------------------------------------------------------------


class TestInsertNewRow:
    def test_new_row_inserted_and_id_populated(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="connected_account",
            model_cls_path="modules.models.ConnectedAccount",
            dedup_by=("provider_type", "account_email"),
            link_field_on_primary="connected_account_id",
        )
        primary = _FakePrimary()
        payload: Dict[str, Any] = {
            "provider_type": "google",
            "account_email": "alice@example.com",
            "granted_scopes": ["calendar.events"],
        }

        results = runner.run(
            co_writes=[desc],
            primary_row=primary,
            payloads={"connected_account": payload},
            ecosystem_id=42,
        )

        assert len(results) == 1
        r = results[0]
        assert isinstance(r, CoWriteResult)
        assert r.name == "connected_account"
        assert r.reused is False
        assert r.row_id == 500
        # Auto-stamped ecosystem_id on the inserted row.
        added = db.added[0]
        assert added.ecosystem_id == 42
        assert added.account_email == "alice@example.com"
        # Link-back populated on primary.
        assert primary.connected_account_id == 500
        # Flush happened so id is set.
        assert db.flushes == 1

    def test_payload_can_override_ecosystem_id(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="connected_account",
            model_cls_path="modules.models.ConnectedAccount",
            dedup_by=(),
        )
        payload = {
            "provider_type": "google",
            "account_email": "a@b.com",
            "granted_scopes": [],
            "ecosystem_id": 999,  # explicit override
        }
        runner.run(
            co_writes=[desc],
            primary_row=_FakePrimary(),
            payloads={"connected_account": payload},
            ecosystem_id=42,
        )
        assert db.added[0].ecosystem_id == 999

    def test_model_without_ecosystem_col_not_stamped(
        self, patch_resolve
    ):
        patch_resolve(_FakeRowNoTenantColumn)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="x",
            model_cls_path="ignored",
            dedup_by=(),
        )
        runner.run(
            co_writes=[desc],
            primary_row=_FakePrimary(),
            payloads={"x": {"provider_type": "y"}},
            ecosystem_id=42,
        )
        # No ecosystem_id on the row.
        assert not hasattr(db.added[0], "ecosystem_id") or \
            db.added[0].ecosystem_id is None


# ---------------------------------------------------------------------------
# Dedup / reuse path
# ---------------------------------------------------------------------------


class TestReusePath:
    def test_existing_row_reused_and_not_inserted(self, patch_resolve):
        patch_resolve(_FakeRow)
        existing = _FakeRow(provider_type="google", account_email="a@b.com")
        existing.id = 9001
        db = _MockDb(existing=existing)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="connected_account",
            model_cls_path="ignored",
            dedup_by=("provider_type", "account_email"),
            link_field_on_primary="connected_account_id",
        )
        primary = _FakePrimary()
        results = runner.run(
            co_writes=[desc],
            primary_row=primary,
            payloads={
                "connected_account": {
                    "provider_type": "google",
                    "account_email": "a@b.com",
                    "granted_scopes": [],
                }
            },
            ecosystem_id=42,
        )

        assert results[0].reused is True
        assert results[0].row_id == 9001
        assert primary.connected_account_id == 9001
        # Nothing inserted.
        assert db.added == []
        assert db.flushes == 0

    def test_missing_dedup_field_raises(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="x",
            model_cls_path="ignored",
            dedup_by=("provider_type", "account_email"),
        )
        with pytest.raises(ValueError, match="dedup field"):
            runner.run(
                co_writes=[desc],
                primary_row=_FakePrimary(),
                payloads={"x": {"provider_type": "google"}},
                # account_email missing
                ecosystem_id=42,
            )

    def test_unknown_dedup_column_raises(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="x",
            model_cls_path="ignored",
            dedup_by=("nonexistent_col",),
        )
        with pytest.raises(ValueError, match="not a column"):
            runner.run(
                co_writes=[desc],
                primary_row=_FakePrimary(),
                payloads={"x": {"nonexistent_col": "v"}},
                ecosystem_id=42,
            )


# ---------------------------------------------------------------------------
# Link-back
# ---------------------------------------------------------------------------


class TestLinkBack:
    def test_no_link_field_means_primary_untouched(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="x",
            model_cls_path="ignored",
            dedup_by=(),
            link_field_on_primary=None,
        )
        primary = _FakePrimary()
        runner.run(
            co_writes=[desc],
            primary_row=primary,
            payloads={"x": {"provider_type": "google"}},
            ecosystem_id=42,
        )
        # Primary's only writable attr stays None.
        assert primary.connected_account_id is None

    def test_missing_link_field_on_primary_raises(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc = CoWriteDescriptor(
            name="x",
            model_cls_path="ignored",
            dedup_by=(),
            link_field_on_primary="this_does_not_exist",
        )
        primary = object()  # bare object — no attributes
        with pytest.raises(ValueError, match="link-back"):
            runner.run(
                co_writes=[desc],
                primary_row=primary,
                payloads={"x": {"provider_type": "google"}},
                ecosystem_id=42,
            )


# ---------------------------------------------------------------------------
# Skipped descriptor
# ---------------------------------------------------------------------------


class TestSkip:
    def test_descriptor_without_payload_is_skipped(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        desc_present = CoWriteDescriptor(
            name="present",
            model_cls_path="ignored",
            dedup_by=(),
        )
        desc_missing = CoWriteDescriptor(
            name="missing",
            model_cls_path="ignored",
            dedup_by=(),
        )
        results = runner.run(
            co_writes=[desc_present, desc_missing],
            primary_row=_FakePrimary(),
            payloads={"present": {"provider_type": "google"}},
            ecosystem_id=42,
        )
        assert len(results) == 1
        assert results[0].name == "present"


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


class TestOrdering:
    def test_results_match_descriptor_order(self, patch_resolve):
        patch_resolve(_FakeRow)
        db = _MockDb(existing=None)
        runner = CoWriteRunner(db)

        descs = [
            CoWriteDescriptor(
                name=f"co_{i}", model_cls_path="ignored", dedup_by=()
            )
            for i in range(3)
        ]
        payloads = {
            f"co_{i}": {"provider_type": "google"} for i in range(3)
        }
        results = runner.run(
            co_writes=descs,
            primary_row=_FakePrimary(),
            payloads=payloads,
            ecosystem_id=42,
        )
        assert [r.name for r in results] == ["co_0", "co_1", "co_2"]
        # row_ids strictly increasing because of insertion order.
        ids = [r.row_id for r in results]
        assert ids == sorted(ids)


# ---------------------------------------------------------------------------
# build_connected_account_payload helper
# ---------------------------------------------------------------------------


class TestPayloadHelper:
    def test_minimum_payload(self):
        payload = build_connected_account_payload(
            provider_type="google",
            account_email="alice@example.com",
            granted_scopes=["calendar.events"],
        )
        assert payload["provider_type"] == "google"
        assert payload["account_email"] == "alice@example.com"
        assert payload["granted_scopes"] == ["calendar.events"]
        assert payload["enabled_services"] == []
        assert payload["is_active"] is True
        assert payload["connection_metadata"] == {}

    def test_full_payload(self):
        payload = build_connected_account_payload(
            provider_type="microsoft",
            account_email="bob@example.com",
            granted_scopes=["mail.read", "mail.send"],
            enabled_services=["outlook"],
            account_name="Bob",
            account_id_external="ms-uid-123",
            account_photo_url="https://example.com/p.jpg",
            owner_agent_id=42,
        )
        assert payload["account_name"] == "Bob"
        assert payload["account_id_external"] == "ms-uid-123"
        assert payload["enabled_services"] == ["outlook"]
        assert payload["owner_agent_id"] == 42

    def test_scopes_coerced_to_list(self):
        # Tuple input → list output (so JSONB column gets a list).
        payload = build_connected_account_payload(
            provider_type="google",
            account_email="a@b.com",
            granted_scopes=("a", "b"),
        )
        assert payload["granted_scopes"] == ["a", "b"]
        assert isinstance(payload["granted_scopes"], list)
