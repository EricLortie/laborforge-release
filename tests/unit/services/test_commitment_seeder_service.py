"""Tests for ``commitment_seeder_service``.

Reads YAML-declared commitments and upserts ``ecosystem_commitments``
rows. Coverage:

1. Validation — required fields, scope/ecosystem_id invariant.
2. Insert on first pass, update on second pass (idempotent).
3. ``published_at`` + ``references_count`` preserved across edits.
4. Skipped-invalid + errors counted on the report.
5. YAML loader — missing file is non-fatal, malformed file warns.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from modules.services.commitment_seeder_service import (
    CommitmentSchemaError,
    REQUIRED_FIELDS,
    _validate_entry,
    load_platform_commitments_yaml,
    seed_commitments,
)


# ---------------------------------------------------------------------------
# Fake DB harness
# ---------------------------------------------------------------------------


class _FakeCommitment:
    def __init__(self, commitment_id, scope, ecosystem_id, commitment_type,
                 title="t", body="b", evidence_url=None,
                 published_at=None, references_count=0,
                 published_by_user_id=None):
        self.id = commitment_id
        self.scope = scope
        self.ecosystem_id = ecosystem_id
        self.commitment_type = commitment_type
        self.title = title
        self.body = body
        self.evidence_url = evidence_url
        self.published_at = published_at or datetime.now(timezone.utc)
        self.references_count = references_count
        self.published_by_user_id = published_by_user_id


class _Q:
    """Minimal query stub — supports filter().filter()...all()."""

    def __init__(self, rows):
        self.rows = list(rows)
        self._scope = None
        self._ecosystem_id_set = False
        self._ecosystem_id = None
        self._wants_is_null = False

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if "scope" in text and right is not None:
                self._scope = right
            elif "ecosystem_id" in text:
                if "is null" in text or right is None:
                    self._wants_is_null = True
                    self._ecosystem_id_set = True
                elif right is not None:
                    self._ecosystem_id = int(right)
                    self._ecosystem_id_set = True
        return self

    def all(self):
        out = self.rows
        if self._scope is not None:
            out = [r for r in out if r.scope == self._scope]
        if self._ecosystem_id_set:
            if self._wants_is_null:
                out = [r for r in out if r.ecosystem_id is None]
            elif self._ecosystem_id is not None:
                out = [r for r in out if r.ecosystem_id == self._ecosystem_id]
        return out


class _FakeDB:
    def __init__(self, existing=()):
        self.commitments: List[_FakeCommitment] = list(existing)
        self.added: List[Any] = []
        self.committed = 0
        self._next_id = 100

    def query(self, model):
        return _Q(self.commitments)

    def add(self, obj):
        # Coerce ORM instance to fake shape so we can re-query it.
        if not getattr(obj, "id", None):
            obj.id = self._next_id
            self._next_id += 1
        self.added.append(obj)
        self.commitments.append(obj)

    def commit(self):
        self.committed += 1


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidateEntry:
    def test_happy_path_returns_normalized_dict(self):
        out = _validate_entry(
            {
                "commitment_type": "purpose_statement",
                "title": "X",
                "body": "Y",
                "evidence_url": " http://x ",
            },
            scope="ecosystem",
            ecosystem_id=42,
        )
        assert out["commitment_type"] == "purpose_statement"
        assert out["title"] == "X"
        assert out["body"] == "Y"
        assert out["evidence_url"] == "http://x"

    def test_empty_evidence_url_normalized_to_none(self):
        out = _validate_entry(
            {"commitment_type": "x", "title": "y", "body": "z", "evidence_url": "  "},
            scope="ecosystem", ecosystem_id=42,
        )
        assert out["evidence_url"] is None

    def test_missing_required_field_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry(
                {"commitment_type": "x", "body": "z"},  # missing title
                scope="ecosystem", ecosystem_id=42,
            )

    def test_non_dict_entry_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry("not a dict", scope="ecosystem", ecosystem_id=42)

    def test_ecosystem_scope_requires_ecosystem_id(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry(
                {"commitment_type": "x", "title": "y", "body": "z"},
                scope="ecosystem", ecosystem_id=None,
            )

    def test_platform_scope_rejects_ecosystem_id(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry(
                {"commitment_type": "x", "title": "y", "body": "z"},
                scope="platform", ecosystem_id=42,
            )

    def test_unknown_scope_raises(self):
        with pytest.raises(CommitmentSchemaError):
            _validate_entry(
                {"commitment_type": "x", "title": "y", "body": "z"},
                scope="random", ecosystem_id=None,
            )


# ---------------------------------------------------------------------------
# Insert + update lifecycle
# ---------------------------------------------------------------------------


class TestSeedCommitmentsInsert:
    def test_first_pass_inserts_all_rows(self):
        db = _FakeDB()
        entries = [
            {"commitment_type": "a", "title": "A", "body": "body A"},
            {"commitment_type": "b", "title": "B", "body": "body B"},
        ]
        report = seed_commitments(
            db, entries, scope="ecosystem", ecosystem_id=42,
        )
        assert report["inserted"] == 2
        assert report["updated"] == 0
        assert report["skipped_invalid"] == 0
        assert db.committed == 1
        types = {c.commitment_type for c in db.commitments}
        assert types == {"a", "b"}

    def test_skipped_invalid_counted(self):
        db = _FakeDB()
        entries = [
            {"commitment_type": "a", "title": "A", "body": "body A"},
            {"commitment_type": "b", "title": "B"},  # missing body
            "not a dict",
        ]
        report = seed_commitments(
            db, entries, scope="ecosystem", ecosystem_id=42,
        )
        assert report["inserted"] == 1
        assert report["skipped_invalid"] == 2
        assert len(report["errors"]) == 2

    def test_empty_list_returns_zero_counts(self):
        db = _FakeDB()
        report = seed_commitments(
            db, [], scope="ecosystem", ecosystem_id=42,
        )
        assert report["inserted"] == 0
        assert db.committed == 0  # nothing to flush


class TestSeedCommitmentsUpdate:
    def test_re_seed_updates_existing_row(self):
        old_published_at = datetime.now(timezone.utc) - timedelta(days=10)
        existing = _FakeCommitment(
            commitment_id=1, scope="ecosystem", ecosystem_id=42,
            commitment_type="a", title="OLD TITLE", body="old body",
            published_at=old_published_at, references_count=5,
        )
        db = _FakeDB(existing=[existing])
        entries = [
            {"commitment_type": "a", "title": "NEW TITLE", "body": "new body"},
        ]
        report = seed_commitments(
            db, entries, scope="ecosystem", ecosystem_id=42,
        )
        assert report["inserted"] == 0
        assert report["updated"] == 1
        # title/body changed
        assert existing.title == "NEW TITLE"
        assert existing.body == "new body"
        # published_at preserved
        assert existing.published_at == old_published_at
        # references_count preserved
        assert existing.references_count == 5

    def test_re_seed_unchanged_yaml_is_no_op_on_published_at(self):
        old_published_at = datetime.now(timezone.utc) - timedelta(days=10)
        existing = _FakeCommitment(
            commitment_id=1, scope="ecosystem", ecosystem_id=42,
            commitment_type="a", title="X", body="Y",
            published_at=old_published_at,
        )
        db = _FakeDB(existing=[existing])
        report = seed_commitments(
            db, [{"commitment_type": "a", "title": "X", "body": "Y"}],
            scope="ecosystem", ecosystem_id=42,
        )
        # Still counts as update even when text is unchanged — the
        # seeder doesn't bother diffing — but ``published_at`` is
        # never touched.
        assert report["updated"] == 1
        assert existing.published_at == old_published_at

    def test_platform_scope_scoped_separately_from_ecosystem(self):
        """Same commitment_type at platform vs ecosystem scope are
        independent rows — the scope is part of the upsert key."""
        existing_plat = _FakeCommitment(
            commitment_id=1, scope="platform", ecosystem_id=None,
            commitment_type="x", title="Platform X", body="P",
        )
        db = _FakeDB(existing=[existing_plat])
        # Seed an ecosystem-scope commitment with the same type.
        report = seed_commitments(
            db, [{"commitment_type": "x", "title": "Eco X", "body": "E"}],
            scope="ecosystem", ecosystem_id=42,
        )
        # The platform row is NOT touched; a new ecosystem row inserted.
        assert report["inserted"] == 1
        assert existing_plat.title == "Platform X"
        eco_rows = [c for c in db.commitments if c.scope == "ecosystem"]
        assert len(eco_rows) == 1
        assert eco_rows[0].title == "Eco X"


# ---------------------------------------------------------------------------
# YAML loader
# ---------------------------------------------------------------------------


class TestLoadPlatformCommitmentsYaml:
    def test_missing_file_returns_empty(self, tmp_path):
        bogus = tmp_path / "nope.yaml"
        out = load_platform_commitments_yaml(path=str(bogus))
        assert out == []

    def test_malformed_yaml_returns_empty(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("not: valid: yaml: here:", encoding="utf-8")
        out = load_platform_commitments_yaml(path=str(bad))
        assert out == []

    def test_missing_commitments_key_returns_empty(self, tmp_path):
        f = tmp_path / "ok.yaml"
        f.write_text("other_key: value\n", encoding="utf-8")
        out = load_platform_commitments_yaml(path=str(f))
        assert out == []

    def test_commitments_not_a_list_returns_empty(self, tmp_path):
        f = tmp_path / "weird.yaml"
        f.write_text("commitments: not a list\n", encoding="utf-8")
        out = load_platform_commitments_yaml(path=str(f))
        assert out == []

    def test_real_yaml_loads_with_expected_shape(self, tmp_path):
        f = tmp_path / "ok.yaml"
        f.write_text(
            """
commitments:
  - commitment_type: t1
    title: Title 1
    body: Body 1
  - commitment_type: t2
    title: Title 2
    body: Body 2
""",
            encoding="utf-8",
        )
        out = load_platform_commitments_yaml(path=str(f))
        assert len(out) == 2
        assert out[0]["commitment_type"] == "t1"
        assert out[1]["commitment_type"] == "t2"


class TestRealPlatformCommitmentsYaml:
    """Pin the actual platform_commitments.yaml file in the repo so a
    later refactor doesn't accidentally remove an essential commitment
    that agents have already cited (e.g. NODE's ethical escalation
    channel)."""

    def test_platform_yaml_includes_ethical_escalation_channel(self):
        entries = load_platform_commitments_yaml()  # default path
        types = {e.get("commitment_type") for e in entries if isinstance(e, dict)}
        assert "ethical_escalation_channel" in types, (
            "platform_commitments.yaml missing ethical_escalation_channel — "
            "NODE/cond-2 depends on this"
        )

    def test_platform_yaml_includes_endangered_persons_protocol(self):
        entries = load_platform_commitments_yaml()
        types = {e.get("commitment_type") for e in entries if isinstance(e, dict)}
        assert "endangered_persons_protocol" in types, (
            "platform_commitments.yaml missing endangered_persons_protocol — "
            "cholmondeley-vane/cond-1 depends on this"
        )

    def test_every_platform_commitment_has_required_fields(self):
        entries = load_platform_commitments_yaml()
        for e in entries:
            assert isinstance(e, dict)
            for k in REQUIRED_FIELDS:
                assert e.get(k), (
                    f"commitment {e.get('commitment_type')!r} missing {k!r}"
                )
