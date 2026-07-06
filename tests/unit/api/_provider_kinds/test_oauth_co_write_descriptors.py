"""PR #14: verify the calendar / email kind YAML co-write descriptors
agree with the ``ConnectedAccount`` model they target.

These tests caught two real bugs at PR-time:

1. ``dedup_by: [provider_type, external_account_id]`` — the column
   is ``account_id_external``, not ``external_account_id``. The
   dedup lookup would have raised ``AttributeError`` mid-install
   ceremony.
2. ``dedup_by`` didn't match the model's unique constraint
   ``UniqueConstraint("ecosystem_id", "provider_type",
   "account_email")``. A reuse path looking up by
   ``(provider_type, external_account_id)`` could silently miss
   and insert a duplicate row, then the unique constraint would
   raise on commit and the whole multi-row install would roll
   back.

Both YAMLs were corrected to ``dedup_by: [provider_type,
account_email]`` so the runner finds the existing
``ConnectedAccount`` on reuse and dodges the unique-constraint
collision on insert.

The tests below enforce the invariant going forward — every
``dedup_by`` field listed must be a real column on the target
model, AND the listed fields plus ``ecosystem_id`` must cover the
model's unique constraint (otherwise dedup is incomplete).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import pytest
import yaml


_KIND_YAML_SEARCH_DIRS = [
    Path("/app/imports/packages/platform/system/provider_kinds"),
    Path("imports/packages/platform/system/provider_kinds"),
]


def _load_kind_yaml(slug: str) -> Dict[str, Any]:
    for d in _KIND_YAML_SEARCH_DIRS:
        candidate = d / f"{slug}.yaml"
        if candidate.is_file():
            return yaml.safe_load(candidate.read_text(encoding="utf-8"))
    pytest.skip(f"{slug}.yaml not present in this environment")


def _co_writes_for(slug: str) -> List[Dict[str, Any]]:
    data = _load_kind_yaml(slug)
    block = data.get("integration_self") or {}
    return block.get("co_writes") or []


# Cached so we only resolve the model once.
@pytest.fixture(scope="module")
def connected_account_model():
    from modules._models_core import ConnectedAccount
    return ConnectedAccount


def _columns(model) -> Set[str]:
    return {col.name for col in model.__table__.columns}


def _unique_constraint_field_sets(model) -> List[Tuple[str, ...]]:
    """Return every (column, column, ...) tuple covered by a unique
    constraint on the model.
    """
    out: List[Tuple[str, ...]] = []
    for c in model.__table__.constraints:
        # SQLAlchemy 1.x/2.x: UniqueConstraint exposes ``.columns``
        # (a ColumnCollection). Skip primary keys and FKs.
        cls_name = type(c).__name__
        if cls_name == "UniqueConstraint":
            out.append(tuple(col.name for col in c.columns))
    return out


# ---------------------------------------------------------------------------
# Per-kind co-write descriptor sanity
# ---------------------------------------------------------------------------


class TestCalendarCoWrite:
    def test_calendar_has_connected_account_co_write(self):
        co_writes = _co_writes_for("calendar")
        names = {cw["name"] for cw in co_writes}
        assert "connected_account" in names, (
            "calendar kind must declare a connected_account co-write — "
            "Google + Microsoft Outlook installs depend on it"
        )

    def test_dedup_fields_are_real_columns(self, connected_account_model):
        cols = _columns(connected_account_model)
        for cw in _co_writes_for("calendar"):
            if cw["name"] != "connected_account":
                continue
            for field in cw.get("dedup_by") or []:
                assert field in cols, (
                    f"dedup_by field {field!r} is not a column on "
                    f"ConnectedAccount (columns: {sorted(cols)})"
                )

    def test_dedup_covers_a_real_unique_constraint(
        self, connected_account_model
    ):
        ucs = _unique_constraint_field_sets(connected_account_model)
        for cw in _co_writes_for("calendar"):
            if cw["name"] != "connected_account":
                continue
            dedup = set(cw.get("dedup_by") or [])
            # The runner adds ecosystem_id automatically.
            effective = dedup | {"ecosystem_id"}
            assert any(set(uc) == effective for uc in ucs), (
                f"co-write dedup_by + ecosystem_id = {sorted(effective)} "
                f"doesn't match any ConnectedAccount UniqueConstraint "
                f"(unique sets: {ucs}). Without a matching UC the dedup "
                f"lookup is racy and the insert path can trip a unique "
                f"violation under concurrent installs."
            )

    def test_link_field_is_a_real_column_on_primary(self):
        from modules._models_core import CalendarProvider
        primary_cols = _columns(CalendarProvider)
        for cw in _co_writes_for("calendar"):
            link = cw.get("link_field_on_primary")
            if link:
                assert link in primary_cols, (
                    f"link_field_on_primary {link!r} is not a column on "
                    f"CalendarProvider — runner will raise at install time"
                )


class TestEmailCoWrite:
    def test_email_has_connected_account_co_write(self):
        names = {cw["name"] for cw in _co_writes_for("email")}
        assert "connected_account" in names, (
            "email kind must declare a connected_account co-write — "
            "Gmail + Microsoft Mail installs depend on it"
        )

    def test_dedup_fields_are_real_columns(self, connected_account_model):
        cols = _columns(connected_account_model)
        for cw in _co_writes_for("email"):
            if cw["name"] != "connected_account":
                continue
            for field in cw.get("dedup_by") or []:
                assert field in cols, (
                    f"dedup_by field {field!r} is not a column on "
                    f"ConnectedAccount (columns: {sorted(cols)})"
                )

    def test_dedup_covers_a_real_unique_constraint(
        self, connected_account_model
    ):
        ucs = _unique_constraint_field_sets(connected_account_model)
        for cw in _co_writes_for("email"):
            if cw["name"] != "connected_account":
                continue
            dedup = set(cw.get("dedup_by") or [])
            effective = dedup | {"ecosystem_id"}
            assert any(set(uc) == effective for uc in ucs), (
                f"co-write dedup_by + ecosystem_id = {sorted(effective)} "
                f"doesn't match any ConnectedAccount UniqueConstraint "
                f"(unique sets: {ucs})."
            )

    def test_link_field_is_a_real_column_on_primary(self):
        from modules._models_core import EmailProvider
        primary_cols = _columns(EmailProvider)
        for cw in _co_writes_for("email"):
            link = cw.get("link_field_on_primary")
            if link:
                assert link in primary_cols, (
                    f"link_field_on_primary {link!r} is not a column on "
                    f"EmailProvider — runner will raise at install time"
                )


# ---------------------------------------------------------------------------
# Cross-kind consistency: same connected_account dedup shape everywhere
# ---------------------------------------------------------------------------


class TestCrossKindConsistency:
    def test_calendar_and_email_dedup_match(self):
        """If the dedup shapes drift, an OAuth install of Gmail
        won't reuse the ConnectedAccount that a previous Calendar
        install of the same Google account already created — every
        Google install would create a duplicate row.
        """
        cal = next(
            (cw for cw in _co_writes_for("calendar")
             if cw["name"] == "connected_account"),
            None,
        )
        email = next(
            (cw for cw in _co_writes_for("email")
             if cw["name"] == "connected_account"),
            None,
        )
        if cal is None or email is None:
            pytest.skip(
                "connected_account co-write missing on one of the kinds"
            )
        assert cal["dedup_by"] == email["dedup_by"], (
            f"calendar dedup_by {cal['dedup_by']!r} != "
            f"email dedup_by {email['dedup_by']!r} — reuse path is broken"
        )
