# Base conftest.py - Minimal configuration for all test types
#
# Goals:
# - Non-destructive by default: run against the existing Postgres DB but inside an isolated schema.
# - No Docker operations: tests should not drop databases or wipe volumes.
# - Postgres only: the ORM uses Postgres-only types (e.g., JSONB).

import os
import uuid
from contextlib import contextmanager
from typing import Optional

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

# Set basic test environment
os.environ["TEST_MODE"] = "true"

# IMPORTANT: In Docker, DATABASE_URL should already be set; otherwise fall back to the same default
# as the application.
_BASE_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:postgres@postgres:5432/app_db",
)

# Schema creation + drop require CREATE privilege on the database, which the
# RLS-enforced `laborforge_app` role deliberately does NOT have. Route schema-
# level DDL through ADMIN_DATABASE_URL (the BYPASSRLS role) when it's set,
# falling back to DATABASE_URL for single-role dev setups.
_SCHEMA_ADMIN_URL = os.environ.get("ADMIN_DATABASE_URL", _BASE_DATABASE_URL)


def _build_database_url_with_search_path(database_url: str, schema: str) -> str:
    """
    Return a DATABASE_URL that sets Postgres search_path to a dedicated schema.

    This isolates all ORM operations without needing per-connection setup.

    ``public`` stays at the END of the search_path so types installed by
    extensions there (pgvector's ``vector``, used by the embedding columns, and
    its operators) resolve — extensions are per-database and cannot be
    re-installed into the test schema. Object creation still targets the
    isolated schema (the first entry), and once create_all succeeds every ORM
    table exists there and shadows its public counterpart.

    CAUTION: the fallback also means an unqualified reference to a table that
    does NOT exist in the isolated schema resolves to the real ``public``
    table. That is why ``_bootstrap_postgres_schema`` creates tables with
    ``checkfirst=False`` (checkfirst would see public's tables through the
    fallback and skip creation entirely) and then verifies the isolated schema
    really contains the tables before letting any test run.
    """
    url = make_url(database_url)
    query = dict(url.query)

    # PostgreSQL libpq "options" parameter lets us set runtime GUCs.
    # Example: options=-csearch_path=myschema,public
    existing_options = query.get("options")
    search_path_opt = f"-csearch_path={schema},public"

    if existing_options:
        if search_path_opt not in str(existing_options):
            query["options"] = f"{existing_options} {search_path_opt}"
    else:
        query["options"] = search_path_opt

    # IMPORTANT:
    # `str(URL)` / `URL.__str__` in SQLAlchemy masks passwords as `***`.
    # We MUST render the full URL for DB connections.
    return url.set(query=query).render_as_string(hide_password=False)


def _ensure_schema_exists(base_database_url: str, schema: str) -> None:
    # Autocommit required for CREATE SCHEMA / DROP SCHEMA in many Postgres configs.
    # Always use the admin URL for DDL so the RLS-enforced app role doesn't
    # need CREATE privilege on the database.
    admin_engine = create_engine(_SCHEMA_ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
            # Grant usage/create on the new schema to BOTH roles so tests can
            # use either — the app role (to exercise RLS) and the admin role
            # (for setup). Without USAGE, even SELECT fails.
            conn.execute(text(f'GRANT USAGE, CREATE ON SCHEMA "{schema}" TO PUBLIC'))
    finally:
        admin_engine.dispose()


def _drop_schema(base_database_url: str, schema: str) -> None:
    admin_engine = create_engine(_SCHEMA_ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    finally:
        admin_engine.dispose()


# A single Base.metadata.create_all() of the full ORM (~355 tables) takes an
# AccessExclusiveLock on every new relation — table, PK/unique/explicit index,
# sequence, and toast table + toast index — inside ONE transaction. Measured on
# this schema that is ~5,400 relation locks per create_all.
#
# Postgres sizes its SERVER-WIDE lock table at
# ``max_locks_per_transaction * (max_connections + max_prepared_transactions)``
# (12,800 slots at the pg15 defaults used here), so barely ~2 such create_all
# transactions fit at once. When several pytest processes bootstrap isolated
# schemas in parallel (slop-audit burn-down, CI fan-out) they collide and the
# whole server fails with ``out of shared memory / max_locks_per_transaction`` —
# which previously forced pure-unit runs onto PYTEST_DB_MODE=shared.
#
# Serialize the create_all across processes with a Postgres session-level
# advisory lock: at most one full-schema create runs at a time, so peak lock
# usage stays at a single create_all's worth no matter how many pytest workers
# run. The lock is held on a dedicated AUTOCOMMIT connection and auto-releases
# if the process dies, so a crashed run can't wedge the others. This is the
# correctness fix; raising max_locks_per_transaction (docker compose) is the
# complementary headroom fix for the single-run and app-reset DDL paths.
_SCHEMA_BOOTSTRAP_LOCK_KEY = 0x4C46_5343  # "LFSC" — stable arbitrary advisory key


@contextmanager
def _serialized_schema_bootstrap():
    """Hold a cross-process advisory lock for the duration of a create_all.

    Blocks until no other pytest process is mid-bootstrap, bounding the whole
    server's test-induced lock pressure to one full-schema create at a time.
    """
    lock_engine = create_engine(_SCHEMA_ADMIN_URL, isolation_level="AUTOCOMMIT")
    conn = lock_engine.connect()
    try:
        # pg_advisory_lock is session-scoped (not tied to a txn) and blocks
        # until acquired — this is the serialization point.
        conn.execute(
            text("SELECT pg_advisory_lock(:k)"),
            {"k": _SCHEMA_BOOTSTRAP_LOCK_KEY},
        )
        yield
    finally:
        try:
            conn.execute(
                text("SELECT pg_advisory_unlock(:k)"),
                {"k": _SCHEMA_BOOTSTRAP_LOCK_KEY},
            )
        except Exception:
            # Closing the connection releases the session lock regardless.
            pass
        conn.close()
        lock_engine.dispose()


def _get_or_create_pytest_schema() -> Optional[str]:
    """
    Determine whether to use schema isolation and return the schema name.

    Controls:
    - PYTEST_DB_MODE:
        - "schema" (default): isolated schema per run (recommended)
        - "shared": use the DB as-is (dangerous; can mutate dev data)
    - PYTEST_SCHEMA: explicit schema name (optional)
    """
    mode = os.getenv("PYTEST_DB_MODE", "schema").strip().lower()
    if mode != "schema":
        return None

    schema = os.getenv("PYTEST_SCHEMA")
    if schema:
        return schema

    return f"pytest_{uuid.uuid4().hex[:12]}"


# Configure DATABASE_URL for the run (schema-isolated by default)
_schema = _get_or_create_pytest_schema()
if _schema:
    _ensure_schema_exists(_BASE_DATABASE_URL, _schema)
    os.environ["PYTEST_SCHEMA"] = _schema
    os.environ["DATABASE_URL"] = _build_database_url_with_search_path(_BASE_DATABASE_URL, _schema)
else:
    os.environ["DATABASE_URL"] = _BASE_DATABASE_URL

# Expose shared test fixtures defined in tests/_fakes/. pytest only
# auto-discovers fixtures from conftest files; importing them here makes
# them available to every test under tests/ without per-file imports.
#
# IMPORTANT: this import MUST stay below the DATABASE_URL rewrite above.
# tests/_fakes/llm.py imports modules.providers.base, which transitively
# imports modules.database — whose engine is a module-level singleton built
# from DATABASE_URL at import time. Importing it earlier pins the app engine
# to the raw (shared, non-isolated) database for the whole test run.
from tests._fakes.llm import fake_llm  # noqa: F401,E402

# NOTE: marker registration lives in pytest.ini (single source of truth).
# This conftest previously re-registered unit/integration/performance/e2e/mcp
# via pytest_configure — duplicating pytest.ini — and was the only registration
# for requires_seeded_db, which now lives in pytest.ini too.


def pytest_collection_modifyitems(config, items):
    """Automatically mark tests based on their location."""
    for item in items:
        # Mark tests based on their directory
        if "tests/unit" in str(item.fspath):
            item.add_marker(pytest.mark.unit)
        elif "tests/integration" in str(item.fspath):
            item.add_marker(pytest.mark.integration)
        elif "tests/performance" in str(item.fspath):
            item.add_marker(pytest.mark.performance)
        elif "tests/e2e" in str(item.fspath):
            item.add_marker(pytest.mark.e2e)


def _env_flag(name: str) -> bool:
    """Interpret common boolean-ish env var values."""
    value = os.getenv(name, "").strip().lower()
    return value in ("1", "true", "yes", "on")


def pytest_runtest_setup(item):
    """
    Gold-standard safety gates:
    - Don't accidentally run tests that require external resources (network/LLMs/Docker/running API)
    - These can be enabled explicitly via env vars for local runs and CI pipelines
    """
    if item.get_closest_marker("requires_network") and not _env_flag("PYTEST_ENABLE_NETWORK"):
        pytest.skip("requires network; set PYTEST_ENABLE_NETWORK=1 to enable")

    if item.get_closest_marker("requires_llm") and not _env_flag("PYTEST_ENABLE_LLM"):
        pytest.skip("requires configured LLM; set PYTEST_ENABLE_LLM=1 to enable")

    if item.get_closest_marker("requires_docker") and not _env_flag("PYTEST_ENABLE_DOCKER"):
        pytest.skip("requires Docker; set PYTEST_ENABLE_DOCKER=1 to enable")

    if item.get_closest_marker("requires_running_api") and not _env_flag("PYTEST_ENABLE_RUNNING_API"):
        pytest.skip("requires a separately running API server; set PYTEST_ENABLE_RUNNING_API=1 to enable")

    if item.get_closest_marker("requires_seeded_db"):
        mode = os.getenv("PYTEST_DB_MODE", "schema").strip().lower()
        if mode != "shared":
            pytest.skip(
                "requires the live seeded database; set PYTEST_DB_MODE=shared "
                '(or run: lf tools run smoke --args \'{"suite":"core"}\')'
            )


@pytest.fixture(scope="session", autouse=True)
def _bootstrap_postgres_schema():
    """
    Ensure all ORM tables exist inside the test schema.

    For tests, we use create_all() for speed and isolation in a separate schema.
    Production uses the frozen baseline migration approach.
    """
    # Special case: reset smoke runs against the real seeded DB.
    # Do NOT create tables or manage schemas here; the reset already bootstrapped schema.
    if os.getenv("LABORFORGE_RESET_SMOKE", "").strip().lower() in ("1", "true", "yes", "on"):
        yield
        return

    # Import only after DATABASE_URL is finalized above.
    from modules.database import Base

    # IMPORTANT: create a FRESH engine from the rewritten DATABASE_URL
    # (which includes the search_path to the isolated test schema).
    # Do NOT use `modules.database.engine` — it's a module-level
    # singleton that may have been created BEFORE the conftest rewrote
    # DATABASE_URL (e.g. if any pytest-collected file triggered an
    # import of modules.database at load time). Using the cached
    # engine causes create_all to target the PUBLIC schema and fail
    # with "relation already exists" on every subsequent test run.
    schema_url = os.environ.get("DATABASE_URL", _BASE_DATABASE_URL)
    schema_engine = create_engine(schema_url)

    # Serialize the create_all across concurrent pytest processes so their
    # combined relation locks can't exhaust the server-wide lock table (see
    # _serialized_schema_bootstrap). Acquire the advisory lock OUTSIDE the
    # create_all try/except so a genuine lock-acquisition failure surfaces
    # instead of being mistaken for a benign "already exists".
    with _serialized_schema_bootstrap():
        try:
            # checkfirst=False is load-bearing: the search_path falls back to
            # ``public`` (for pgvector types), so checkfirst's existence probe
            # would see the real public tables and skip creation entirely —
            # silently pointing every test at the shared database.
            Base.metadata.create_all(bind=schema_engine, checkfirst=False)
        except Exception as e:
            # Log but don't fail — the schema may already exist from a
            # prior run (e.g. PYTEST_KEEP_SCHEMA=true).
            import logging
            logging.getLogger("conftest").warning(
                "create_all in test schema failed (may already exist): %s", e
            )

    # Isolation guard: refuse to run if the isolated schema does not actually
    # contain the tables — unqualified queries would otherwise fall through to
    # the shared ``public`` schema and tests would read/write real data.
    schema = os.getenv("PYTEST_SCHEMA")
    if schema:
        with schema_engine.connect() as conn:
            present = conn.execute(
                text("SELECT to_regclass(:qname)"),
                {"qname": f'"{schema}".ecosystems'},
            ).scalar()
        if not present:
            schema_engine.dispose()
            raise RuntimeError(
                f"Test schema bootstrap failed: no tables in isolated schema "
                f"{schema!r}. Refusing to run tests against the shared database."
            )

    yield

    # Cleanup: drop the schema unless explicitly kept for debugging.
    schema = os.getenv("PYTEST_SCHEMA")
    keep = os.getenv("PYTEST_KEEP_SCHEMA", "false").strip().lower() in ("1", "true", "yes")
    mode = os.getenv("PYTEST_DB_MODE", "schema").strip().lower()

    try:
        schema_engine.dispose()
    except Exception:
        pass

    if schema and mode == "schema" and not keep:
        _drop_schema(_BASE_DATABASE_URL, schema)
