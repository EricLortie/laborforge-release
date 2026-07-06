"""
Scheduler Executors (Stub)

NOTE: APScheduler has been removed. These stubs exist for backward compatibility.
All scheduling is now handled by Celery Beat.
"""


class JobExecutor:
    """Stub job executor base class."""

    def __init__(self, **kwargs):
        pass

    async def start(self):
        pass

    async def stop(self):
        pass


class AsyncJobExecutor(JobExecutor):
    """Stub async job executor."""

    def __init__(self, max_concurrent_jobs: int = 10, **kwargs):
        self.max_concurrent_jobs = max_concurrent_jobs


class ThreadPoolJobExecutor(JobExecutor):
    """Stub thread pool job executor."""

    def __init__(self, max_workers: int = 5, **kwargs):
        self.max_workers = max_workers
