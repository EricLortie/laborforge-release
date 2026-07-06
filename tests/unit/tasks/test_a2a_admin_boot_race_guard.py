"""Regression test: A2A Agent Card refresh skips gracefully before seed.

The May 2026 reset audit showed `refresh_agent_card_cache` firing a
`logger.exception` traceback with "Admin ecosystem (id=1) not found" once
per boot, because Celery beat runs the task on a 5-minute cadence and can
fire before the seeder finishes creating the admin ecosystem.

The fix detects that exact race up-front and returns a `skipped` status
with an info-level log, instead of letting `PlatformInstanceService.
ensure_instance_identity()` raise ValueError and producing a full traceback
in `log_entries`.

This source-level test pins:
- The task imports `Ecosystem` + `ADMIN_ECOSYSTEM_ID`.
- The task queries for the admin ecosystem and bails early when missing.
- The early-bail uses `logger.info`, not `logger.exception`, and returns
  the documented skip status.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3] / "modules" / "tasks" / "a2a_tasks.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_refresh_imports_admin_ecosystem_dependencies():
    source = _read_source()

    assert "from modules.models import Ecosystem" in source, (
        "refresh_agent_card_cache must import Ecosystem to detect the boot race."
    )
    assert "from modules.constants import ADMIN_ECOSYSTEM_ID" in source, (
        "Use ADMIN_ECOSYSTEM_ID constant, don't hardcode 1."
    )


def test_refresh_skips_when_admin_missing():
    source = _read_source()

    refresh_idx = source.find("def refresh_agent_card_cache")
    assert refresh_idx >= 0, "refresh_agent_card_cache must still exist"
    body = source[refresh_idx : refresh_idx + 4000]

    assert "Ecosystem.id == ADMIN_ECOSYSTEM_ID" in body, (
        "Must query for the admin ecosystem explicitly before generating the card."
    )
    assert '"reason": "admin_ecosystem_not_seeded"' in body, (
        "Early-skip must return the documented reason so operators can recognize "
        "the boot-race case in task logs."
    )
    # The whole point of the fix is to demote the exception-level traceback.
    # The remaining `logger.exception` in the outer except is fine — only the
    # boot-race path should use info-level logging.
    skip_return_idx = body.find('"admin_ecosystem_not_seeded"')
    assert skip_return_idx >= 0
    # Look upward from the skip-return for the matching logger call. Use a
    # generous window so multi-line log calls (the case here) are captured.
    pre_window = body[max(0, skip_return_idx - 600) : skip_return_idx]
    assert "logger.info" in pre_window, (
        "The admin-missing branch must use logger.info, not logger.exception, "
        "so a boot-time race stops looking like a real failure in log_entries."
    )
    assert "logger.exception" not in pre_window, (
        "The early-skip path must NOT call logger.exception; that's reserved "
        "for the outer catch-all handler so real failures still produce a "
        "full traceback."
    )
