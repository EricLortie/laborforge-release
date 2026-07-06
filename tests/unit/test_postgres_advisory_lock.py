import pytest


@pytest.mark.unit
def test_is_checkpointer_duplicate_type_error_matches():
    from modules.utils.postgres_advisory_lock import is_checkpointer_duplicate_type_error

    class DummyErr(Exception):
        pass

    e1 = DummyErr('duplicate key value violates unique constraint "pg_type_typname_nsp_index"')
    assert is_checkpointer_duplicate_type_error(e1) is True

    e2 = DummyErr("Key (typname, typnamespace)=(checkpoints, 2200) already exists.")
    assert is_checkpointer_duplicate_type_error(e2) is True

    e3 = DummyErr("some other error")
    assert is_checkpointer_duplicate_type_error(e3) is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_postgres_advisory_lock_noop_when_psycopg_missing(monkeypatch):
    """
    Ensure the helper is safe even if psycopg isn't importable (no-op).
    """
    import modules.utils.postgres_advisory_lock as lockmod

    monkeypatch.setattr(lockmod, "_HAS_PSYCOPG", False, raising=False)

    async with lockmod.postgres_advisory_lock(conn_str="postgresql://invalid", lock_name="x"):
        assert True




