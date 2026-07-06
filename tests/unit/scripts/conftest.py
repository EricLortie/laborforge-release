"""Override root session DB bootstrap — these tests are pure Python, no ORM."""

import pytest


@pytest.fixture(scope="session", autouse=True)
def _bootstrap_postgres_schema():
    yield
