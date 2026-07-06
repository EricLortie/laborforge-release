"""
Scheduler Datastores (Stub)

NOTE: APScheduler has been removed. These stubs exist for backward compatibility.
All scheduling is now handled by Celery Beat.
"""


class SchedulerDataStore:
    """Stub datastore base class."""
    pass


class SQLAlchemyDataStore(SchedulerDataStore):
    """Stub SQLAlchemy datastore."""
    pass
