"""
Pytest configuration for security tests.

Provides database session fixture for tests that need database access.
"""

import pytest
from typing import Generator

from sqlalchemy.orm import Session

from modules.database import SessionLocal, engine


@pytest.fixture(scope="function")
def db() -> Generator[Session, None, None]:
    """
    Create database session for security tests.

    Each test gets a fresh session that rolls back after completion
    to maintain test isolation.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        # Rollback any uncommitted changes to maintain isolation
        session.rollback()
        session.close()
