"""
Scheduler Configuration (Stub)

NOTE: APScheduler has been removed. This stub exists for backward compatibility.
All scheduling is now handled by Celery Beat.
"""
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional
import os


@dataclass
class SchedulerConfig:
    """Stub scheduler configuration for backward compatibility."""

    # All fields have sensible defaults since they're not used
    max_concurrent_jobs: int = 10
    task_poll_interval: int = 30
    coalesce_policy: str = "latest"
    max_running_jobs_per_task: int = 1
    misfire_grace_time: Optional[timedelta] = None
    default_job_executor: str = "async"
    async_executor_max_jobs: int = 10
    thread_executor_max_workers: int = 5

    # Circuit breaker and retry configuration
    default_max_retries: int = 3
    circuit_breaker_threshold: int = 5  # Open circuit after N consecutive failures
    circuit_breaker_reset_time: timedelta = field(default_factory=lambda: timedelta(minutes=5))
    backoff_base_delay: int = 30  # Base delay in seconds for exponential backoff
    backoff_max_delay: int = 3600  # Max delay (1 hour)

    @classmethod
    def from_env(cls) -> "SchedulerConfig":
        """Load config from environment (stub - returns defaults)."""
        return cls()

    def validate(self):
        """Validate configuration (stub - always passes)."""
        pass

    def should_open_circuit(self, consecutive_failures: int) -> bool:
        """Determine if circuit breaker should open based on failure count."""
        return consecutive_failures >= self.circuit_breaker_threshold

    def get_backoff_delay(self, failure_count: int) -> int:
        """Calculate exponential backoff delay for retries."""
        delay = self.backoff_base_delay * (2 ** failure_count)
        return min(delay, self.backoff_max_delay)
