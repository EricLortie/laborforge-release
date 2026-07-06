"""Regression test for AsyncDatabaseTask awaiting `async def` tasks.

Celery's Task.__call__ returns whatever run() returns; for an async task that's
an un-awaited coroutine, which Celery then can't serialize ("Object of type
coroutine is not JSON serializable"). AsyncDatabaseTask must run the coroutine
to completion so async tasks actually execute. This was a latent bug: the image
hopper tasks were the first async tasks on this base to actually be enqueued.
"""

from __future__ import annotations

import asyncio

from modules.celery_app import celery_app
from modules.tasks.base import AsyncDatabaseTask


@celery_app.task(base=AsyncDatabaseTask, bind=True, name="tests.async_base_echo")
async def _async_base_echo(self, value):
    return {"echoed": value}


def test_async_database_task_awaits_coroutine():
    # Invoking the task synchronously (as a worker does via __call__) must yield
    # the awaited dict, not a raw coroutine.
    result = _async_base_echo(41)
    assert not asyncio.iscoroutine(result), "async task returned an un-awaited coroutine"
    assert result == {"echoed": 41}
