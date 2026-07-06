"""Unit tests for ``database_health.is_undefined_table_error``.

Used by startup hooks to demote the brief "tables not yet created" window
between Postgres availability and Alembic completing ``upgrade head`` from
WARNING/ERROR stack traces to a single INFO line.

These tests pin:

  - psycopg2 (sync driver) UndefinedTable is detected
  - asyncpg (async driver) UndefinedTableError is detected
  - Non-ProgrammingError exceptions are NOT detected (don't suppress real errors)
  - ProgrammingError with a different inner cause is NOT detected
  - ProgrammingError with no inner cause is NOT detected
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import ProgrammingError, OperationalError


def _make_pgerror(inner_class_name: str) -> ProgrammingError:
    """Build a ProgrammingError whose ``.orig`` mimics a driver exception.

    We don't import psycopg2/asyncpg directly because (a) only one is loaded
    at a time in a given runtime and (b) constructing the real exception
    types with valid args is driver-specific. The helper classifies by
    ``type(inner).__name__``, so we build a real instance of a
    dynamically-named Exception subclass — a MagicMock will not do, because
    ``type(mock)`` is always ``MagicMock`` regardless of an assigned
    ``__class__``.
    """
    inner_cls = type(inner_class_name, (Exception,), {})
    inner = inner_cls("boom")
    pg = ProgrammingError("stmt", {}, inner)
    return pg


# ---------------------------------------------------------------------------
# Positive cases — the helper SHOULD return True
# ---------------------------------------------------------------------------


def test_psycopg2_undefined_table_detected():
    from modules.database_health import is_undefined_table_error
    err = _make_pgerror("UndefinedTable")
    assert is_undefined_table_error(err) is True


def test_asyncpg_undefined_table_error_detected():
    from modules.database_health import is_undefined_table_error
    err = _make_pgerror("UndefinedTableError")
    assert is_undefined_table_error(err) is True


# ---------------------------------------------------------------------------
# Negative cases — the helper MUST return False so real failures stay loud
# ---------------------------------------------------------------------------


def test_other_programming_error_not_detected():
    """A syntax error or other ProgrammingError must not be misclassified —
    those are real bugs that should keep their full stack trace."""
    from modules.database_health import is_undefined_table_error
    err = _make_pgerror("SyntaxError")
    assert is_undefined_table_error(err) is False


def test_operational_error_not_detected():
    """A connection/timeout failure is a different class; helper must
    not swallow it."""
    from modules.database_health import is_undefined_table_error
    err = OperationalError("stmt", {}, Exception("connection refused"))
    assert is_undefined_table_error(err) is False


def test_arbitrary_exception_not_detected():
    from modules.database_health import is_undefined_table_error
    assert is_undefined_table_error(RuntimeError("boom")) is False
    assert is_undefined_table_error(ValueError("nope")) is False


def test_programming_error_with_no_orig_not_detected():
    """Defensive: don't blow up if ``.orig`` is missing or None."""
    from modules.database_health import is_undefined_table_error
    err = ProgrammingError("stmt", {}, None)
    assert is_undefined_table_error(err) is False
