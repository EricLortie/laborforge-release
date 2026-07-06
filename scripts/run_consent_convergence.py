"""Post-seed consent convergence entrypoint.

Designed to be invoked from the Go reset CLI via:

    docker exec laborforge-dev-api-1 python /app/scripts/run_consent_convergence.py [--json]

Drives all ``pending`` and stalled ``in_progress`` consent records to
a terminal state via the ``consent_convergence_service``. Prints a
human-readable summary by default; ``--json`` prints the structured
``ConvergenceReport`` dict on the last line for the Go CLI to parse
(matching the pattern used by ``validateEcosystemState`` in
``cli/internal/tools/lifecycle/reset.go``).

Exit codes (so the Go CLI can render success/warning/failure):
  0 — all candidates reached a terminal state (consented / declined /
      deferred), or no candidates at all
  1 — at least one record stalled or hard-failed; reset CLI should
      render this step as a warning, not a failure (the platform is
      still up; some agents just need follow-up)
  2 — convergence service itself crashed; reset CLI should render
      this step as a failure
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Any, Dict


def _emit_progress(report) -> None:
    """Stream a single one-line progress update.

    The Go CLI captures stdout; one short line per completion is the
    right granularity — frequent enough to feel live, sparse enough
    not to flood the reset log.
    """
    if not report.per_record:
        return
    last = report.per_record[-1]
    print(
        f"[convergence] {report.processed}/{report.total_candidates}  "
        f"{last.ecosystem_slug}/{last.agent_slug}  "
        f"→ {last.outcome} "
        f"({last.stages_completed} stages, {last.duration_seconds:.0f}s)",
        flush=True,
    )


def _human_summary(report_dict: Dict[str, Any]) -> str:
    """Render a multi-line human summary for the reset log."""
    lines = [
        "",
        "─── Consent convergence ───────────────────────────────────",
        f"  Candidates:   {report_dict['total_candidates']}",
        f"  Processed:    {report_dict['processed']}",
        f"  Consented:    {report_dict['consented']}",
        f"  Declined:     {report_dict['declined']}",
        f"  Deferred:     {report_dict['deferred']}",
        f"  Stalled:      {report_dict['stalled']}",
        f"  Failed:       {report_dict['failed']}",
        f"  Duration:     {report_dict['duration_seconds']:.1f}s",
    ]
    if report_dict.get("time_budget_exhausted"):
        lines.append("  ⚠ Time budget exhausted — some records left unprocessed")
    if report_dict["failed"] or report_dict["stalled"]:
        lines.append("")
        lines.append("  Issues (first 10):")
        for entry in report_dict["per_record"]:
            if entry["outcome"] in ("failed", "stalled"):
                err = entry.get("error") or "(no error message)"
                lines.append(
                    f"    - {entry['ecosystem_slug']}/{entry['agent_slug']}: "
                    f"{entry['outcome']} — {err[:80]}"
                )
                if sum(1 for x in report_dict["per_record"] if x["outcome"] in ("failed", "stalled")) >= 10:
                    break
    lines.append("───────────────────────────────────────────────────────────")
    return "\n".join(lines)


def _exit_code_for(report_dict: Dict[str, Any]) -> int:
    if report_dict["failed"] or report_dict["stalled"]:
        return 1
    return 0


async def _main_async(args) -> Dict[str, Any]:
    from modules.services.consent_convergence_service import (
        converge_pending_consents,
    )

    report = await converge_pending_consents(
        max_concurrent=args.max_concurrent,
        stall_threshold_seconds=args.stall_threshold_seconds,
        time_budget_seconds=args.time_budget_seconds,
        per_record_budget_seconds=args.per_record_budget_seconds,
        progress_callback=None if args.json else _emit_progress,
    )
    return report.to_dict()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Drive pending + stalled consent records to completion.",
    )
    parser.add_argument("--json", action="store_true",
                        help="Emit the structured report as a single JSON line on stdout.")
    parser.add_argument("--max-concurrent", type=int, default=5,
                        help="Max records to process in parallel (default: 5).")
    parser.add_argument("--stall-threshold-seconds", type=int, default=600,
                        help="An in_progress record older than this is treated as stalled (default: 600).")
    parser.add_argument("--time-budget-seconds", type=int, default=900,
                        help="Total wall-clock ceiling for the convergence pass (default: 900).")
    parser.add_argument("--per-record-budget-seconds", type=int, default=600,
                        help="Per-record ceiling so one slow LLM call doesn't block the queue (default: 600).")
    args = parser.parse_args()

    started = time.monotonic()
    try:
        report_dict = asyncio.run(_main_async(args))
    except Exception as exc:  # noqa: BLE001
        # The convergence service itself crashed (not a per-record
        # failure — those are inside the report). Surface as a
        # distinct exit code so the reset CLI renders this step as a
        # hard failure rather than a soft warning.
        elapsed = time.monotonic() - started
        if args.json:
            print(json.dumps({
                "success": False,
                "fatal": True,
                "error": str(exc),
                "duration_seconds": elapsed,
            }))
        else:
            print(f"convergence service crashed: {exc}", file=sys.stderr)
        return 2

    if args.json:
        # Final line must be JSON; the Go CLI parses the last line
        # starting with '{' (same pattern as validateEcosystemState).
        print(json.dumps(report_dict))
    else:
        print(_human_summary(report_dict))

    return _exit_code_for(report_dict)


if __name__ == "__main__":
    sys.exit(main())
