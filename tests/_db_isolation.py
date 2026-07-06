"""Connection-scoped SAVEPOINT isolation for tests that write to Postgres.

Why
---
The naive fixture pattern fails silently:

    @pytest.fixture
    def db():
        s = SessionLocal()
        try: yield s
        finally: s.rollback(); s.close()

The `rollback()` only rolls back the CURRENT transaction. The moment a test
does ``db.commit()`` (which most realistic test bodies do, because the
code under test requires committed state) the row becomes durable. Every
test run leaves persistent fixture data in the live DB — agents,
ecosystems, summaries, etc. The platform's monitoring loops
(degradation, comms, integrity checks) then treat those as real tenants
and waste compute broadcasting incident-comms to them.

Concrete blast radius observed on 2026-05-23: 59 leaked test ecosystems
in the live dev DB driving 61% of incident-degradation-comms workflow
executions over a 2-hour window. The platform spent more compute on
phantoms than on real tenants.

The fix
-------
Wrap each test in an outer connection-level transaction. Re-bind the
shared ``modules.database.SessionLocal`` sessionmaker to that connection
with ``join_transaction_mode='create_savepoint'``. Every ``SessionLocal()``
call anywhere in the codebase — fixtures, code-under-test, Celery tasks
spawned via ``.apply()``, services that open their own session — joins
the same connection's outer transaction as a SAVEPOINT. The test can
commit as much as it likes; everything goes to a savepoint that the
fixture's outer rollback wipes at teardown.

Why the rebind (not a monkey-patch on the SessionLocal name)
------------------------------------------------------------
The naive approach is ``modules.database.SessionLocal = MyFakeFactory``.
That fails for the realistic case: most modules do
``from modules.database import SessionLocal`` at load time, which binds
the name in *their* namespace to the original sessionmaker object.
Replacing the attribute on ``modules.database`` doesn't propagate.

But every importer holds the SAME sessionmaker object — and a
sessionmaker is configurable in-place via ``.configure()``. Re-binding
the engine on that shared object reaches every caller through one
indirection, regardless of where they imported it from.

Usage
-----
Just request ``db_session`` from any test under ``tests/unit/``. The
fixture is auto-discovered via ``tests/unit/conftest.py``.

For existing tests that have local ``def db(): SessionLocal() ...``
fixtures, rewrite them as:

    @pytest.fixture
    def db(db_session):
        return db_session

Caveats
-------
- Direct Postgres ``LISTEN`` / ``NOTIFY`` is NOT transactional and
  WILL leak across the savepoint. None of the LaborForge code under
  test relies on this today.
- Tests that legitimately need cross-transaction visibility (e.g.
  verifying isolation behavior across connections) shouldn't use
  this fixture — they need a different setup.
- ``AdminSessionLocal`` is rebound too, since it's the same shape
  and lives in the same module. Tests that exercise the
  laborforge_admin role still join the outer transaction.
"""
from __future__ import annotations

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session


@pytest.fixture
def db_session():
    """SAVEPOINT-isolated session whose writes — including writes by any
    code-under-test that opens its own SessionLocal — are rolled back
    at teardown.
    """
    from modules import database as _db

    connection = _db.engine.connect()
    outer = connection.begin()

    # Re-bind the shared sessionmaker(s) to our test connection with
    # ``join_transaction_mode='create_savepoint'``. Every SessionLocal()
    # call in any module — including ones that imported the name at
    # module load time — now creates a session that joins the outer
    # transaction as a SAVEPOINT.
    #
    # Note: we re-bind the SAME sessionmaker object rather than
    # replacing the name, because most modules do
    # ``from modules.database import SessionLocal`` (bind by reference)
    # at import time, so replacing the attribute on the module wouldn't
    # propagate. The object's ``.configure()`` reaches every reference
    # through one indirection.
    saved_local_bind = _db.SessionLocal.kw.get("bind")
    saved_local_jtm = _db.SessionLocal.kw.get("join_transaction_mode")
    _db.SessionLocal.configure(
        bind=connection, join_transaction_mode="create_savepoint"
    )

    saved_admin_bind = None
    saved_admin_jtm = None
    rebound_admin = False
    admin_local = getattr(_db, "AdminSessionLocal", None)
    if admin_local is not None and admin_local is not _db.SessionLocal:
        saved_admin_bind = admin_local.kw.get("bind")
        saved_admin_jtm = admin_local.kw.get("join_transaction_mode")
        admin_local.configure(
            bind=connection, join_transaction_mode="create_savepoint"
        )
        rebound_admin = True

    # The test gets one session directly (its writes also savepoint).
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    try:
        yield session
    finally:
        session.close()
        # Restore sessionmakers to their original engine bindings so
        # subsequent tests / application code see the normal world.
        _db.SessionLocal.configure(
            bind=saved_local_bind,
            join_transaction_mode=saved_local_jtm or "conditional_savepoint",
        )
        if rebound_admin:
            admin_local.configure(
                bind=saved_admin_bind,
                join_transaction_mode=saved_admin_jtm or "conditional_savepoint",
            )
        if outer.is_active:
            outer.rollback()
        connection.close()
