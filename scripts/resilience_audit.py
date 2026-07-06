"""Audit the platform's resilience-path state and recent fault handling.

Operator-facing snapshot of how the platform is currently coping with
failures. Read-only against the database; no rows written.

Four measurements:

1. **Tool circuit breakers** — `tool_circuit_breakers` table. Reports any
   open or half-open circuits (tool currently hidden from agent discovery)
   plus a count of closed circuits with recent failures. Open circuits
   mean a tool is actively being protected from agents; investigate the
   underlying MCP instance health before assuming agent breakage.

2. **Degradation states** — `degradation_states` table. Reports any
   scopes (agent, ecosystem, MCP instance, platform) currently in a
   non-healthy status. Includes the threshold key, the actual value at
   trigger, and the recovery mode. This is the same surface
   `health_comprehensive` reads.

3. **Recent error_type distribution** — `log_entries` table, last 24h.
   Histogram of what's failing and how often. Aggregate spikes here are
   the leading signal that one of the other surfaces is about to flip.

4. **Failure-classification breakdown** — sample of recent log_entries
   error messages, run through `classify_tool_circuit_failure`, reports
   the resulting (should_record × error_type) breakdown. Lets you see
   whether the classifier is correctly distinguishing business failures
   (which shouldn't trip circuits) from infrastructure failures (which
   should), against live data.

Run via (matches the platform-voice audit's pattern; uses /tmp inside the
container to avoid bind-mount writes to the host checkout):

    docker cp scripts/resilience_audit.py \\
        laborforge-dev-api-1:/tmp/resilience_audit.py
    docker exec laborforge-dev-api-1 \\
        python /tmp/resilience_audit.py
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import text as _sql

from modules.database import SessionLocal
from modules.mcp.tool_execution import classify_tool_circuit_failure


SAMPLE_SIZE = 200
LOOKBACK_HOURS = 24


def _print_section(title: str) -> None:
    bar = "=" * len(title)
    print(f"\n{title}\n{bar}")


def measure_tool_circuit_breakers(db) -> dict:
    """Snapshot the tool_circuit_breakers table. Reports counts by state
    and the specific open / half-open entries with their consecutive
    failure counts."""
    rows = db.execute(
        _sql(
            """
            SELECT state, COUNT(*) AS n
            FROM tool_circuit_breakers
            GROUP BY state
            ORDER BY state
            """
        )
    ).fetchall()
    state_counts = {r[0]: r[1] for r in rows}

    open_rows = db.execute(
        _sql(
            """
            SELECT tool_name, mcp_instance_id, state,
                   consecutive_failures, failure_count
            FROM tool_circuit_breakers
            WHERE state IN ('open', 'half_open')
            ORDER BY consecutive_failures DESC
            LIMIT 25
            """
        )
    ).fetchall()
    return {
        "state_counts": state_counts,
        "open_or_half_open": [
            {
                "tool_name": r[0],
                "mcp_instance_id": r[1],
                "state": r[2],
                "consecutive_failures": r[3],
                "failure_count": r[4],
            }
            for r in open_rows
        ],
    }


def measure_degradation_states(db) -> dict:
    """Snapshot of degradation_states for non-healthy scopes."""
    rows = db.execute(
        _sql(
            """
            SELECT scope, entity_id, status, reason,
                   threshold_key, actual_value, recovery_mode
            FROM degradation_states
            WHERE status != 'healthy'
            ORDER BY status, scope, entity_id
            LIMIT 50
            """
        )
    ).fetchall()
    return [
        {
            "scope": r[0],
            "entity_id": r[1],
            "status": r[2],
            "reason": (r[3] or "")[:80],
            "threshold_key": r[4],
            "actual_value": r[5],
            "recovery_mode": r[6],
        }
        for r in rows
    ]


def measure_recent_error_types(db) -> dict:
    """Histogram of log_entries.error_type over the lookback window."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    rows = db.execute(
        _sql(
            """
            SELECT error_type, COUNT(*) AS n
            FROM log_entries
            WHERE timestamp > :cutoff
              AND error_type IS NOT NULL
              AND error_type != ''
            GROUP BY error_type
            ORDER BY n DESC
            LIMIT 30
            """
        ),
        {"cutoff": cutoff},
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def measure_classifier_breakdown_on_recent_errors(db) -> dict:
    """Run classify_tool_circuit_failure against a sample of recent
    error messages and report the breakdown.

    This exercises the real classifier against real production-shape
    error strings, surfacing the share of recent failures that would
    trip a tool circuit (should_record=True) versus those that the
    classifier correctly identifies as business failures."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    # `log_entries.level` is an integer column matching Python logging's
    # numeric levels (WARNING=30, ERROR=40, CRITICAL=50). String labels
    # were a wrong assumption in v1 of this script.
    rows = db.execute(
        _sql(
            """
            SELECT message
            FROM log_entries
            WHERE timestamp > :cutoff
              AND level >= 30
              AND message IS NOT NULL
              AND LENGTH(message) > 0
            ORDER BY timestamp DESC
            LIMIT :limit
            """
        ),
        {"cutoff": cutoff, "limit": SAMPLE_SIZE},
    ).fetchall()

    by_outcome: Counter = Counter()
    sample_circuit_tripping: list = []
    for row in rows:
        should_record, error_type = classify_tool_circuit_failure(row[0])
        key = ("circuit" if should_record else "business", error_type)
        by_outcome[key] += 1
        if should_record and len(sample_circuit_tripping) < 5:
            sample_circuit_tripping.append((error_type, (row[0] or "")[:120]))

    return {
        "sample_size": len(rows),
        "by_outcome": {f"{k[0]}/{k[1]}": v for k, v in by_outcome.most_common()},
        "sample_circuit_tripping": sample_circuit_tripping,
    }


def main() -> int:
    db = SessionLocal()
    try:
        _print_section("1. Tool circuit breakers (current state)")
        circuits = measure_tool_circuit_breakers(db)
        if not circuits["state_counts"]:
            print("  No tool circuit-breaker rows yet (no tool calls have failed).")
        else:
            for state, n in sorted(circuits["state_counts"].items(), key=lambda kv: -kv[1]):
                marker = "  ← tool hidden from agents" if state == "open" else ""
                print(f"  {state:12s}  {n:>5}{marker}")
        if circuits["open_or_half_open"]:
            print("\n  Currently open / half-open:")
            for c in circuits["open_or_half_open"]:
                print(
                    f"    {c['tool_name']:30s}  inst={c['mcp_instance_id']:>4}  "
                    f"state={c['state']:9s}  consec_fail={c['consecutive_failures']:>3}  "
                    f"total_fail={c['failure_count']}"
                )

        _print_section("2. Degradation states (non-healthy scopes)")
        degradations = measure_degradation_states(db)
        if not degradations:
            print("  No scopes in a non-healthy state. Platform integrity is clean.")
        else:
            for d in degradations:
                actual = f"{d['actual_value']:.2f}" if d["actual_value"] is not None else "-"
                print(
                    f"  scope={d['scope']:12s}  entity={str(d['entity_id'] or '-'):>5}  "
                    f"status={d['status']:11s}  recovery={d['recovery_mode']:8s}  "
                    f"key={d['threshold_key'] or '-':40s}  actual={actual}"
                )
                if d["reason"]:
                    print(f"    reason: {d['reason']}")

        _print_section(f"3. Recent error_types in log_entries (last {LOOKBACK_HOURS}h)")
        error_types = measure_recent_error_types(db)
        if not error_types:
            print("  No errors logged in the window. Unusual but not impossible on a quiet stack.")
        else:
            for et, n in sorted(error_types.items(), key=lambda kv: -kv[1])[:20]:
                print(f"  {et:40s}  {n:>5}")

        _print_section(f"4. Failure classification on recent error messages (n={SAMPLE_SIZE})")
        classifier = measure_classifier_breakdown_on_recent_errors(db)
        n = classifier["sample_size"]
        if n == 0:
            print("  No error/warning messages match the sample criteria.")
        else:
            print(f"  Corpus: {n} most-recent ERROR/WARNING messages, last {LOOKBACK_HOURS}h")
            print("\n  Outcome breakdown (circuit-tripping vs business):")
            for key, count in classifier["by_outcome"].items():
                pct = count * 100.0 / n
                marker = "  ← would trip tool circuit" if key.startswith("circuit/") else ""
                print(f"    {key:30s}  {count:>5}  ({pct:5.1f}%){marker}")
            if classifier["sample_circuit_tripping"]:
                print("\n  Sample circuit-tripping messages (these would record a failure):")
                for et, preview in classifier["sample_circuit_tripping"]:
                    print(f"    [{et}] {preview!r}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
