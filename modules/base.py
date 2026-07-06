from datetime import datetime, timezone

from sqlalchemy.orm import declarative_base

Base = declarative_base()


def utc_now() -> datetime:
    """Return the current UTC time as a timezone-aware datetime.

    Canonical implementation — import from here instead of redefining.
    """
    return datetime.now(timezone.utc)
