"""Audit the platform's voice-substitution and canned-refusal rate.

Reports how often the platform is currently speaking for agents (or
suppressing canned-refusal output) and runs an empirical false-positive
test against the Tier 3 output validator using recent benign agent
messages as the corpus.

Three measurements:

1. **Suppression counts (24h)** — queries `log_entries` for rows with
   `error_type IN ('EmptyAgentResponse', 'CannedRefusalSuppressed')`.
   These are the cases where the platform replaced an agent message
   with a structured error.

2. **Tier 3 incident counts (recent logs)** — counts occurrences of
   `[SECURITY T3] Incident logged` from the running API container's
   stdout (last 60m). Distinguishes BLOCK (catastrophic substitution)
   from ESCALATE (response flowed through, Guard task created).

3. **Tier 3 false-positive baseline** — samples up to N recent
   substantive agent messages, runs `OutputSecurityValidator.validate()`
   against each, and reports the per-action breakdown. If non-trivial
   numbers of benign messages would now BLOCK, the catastrophic-set
   patterns at `output_validator.py:43-97` are over-firing and need
   tightening.

Run via:

    docker cp scripts/smoke_platform_voice_audit.py \\
        laborforge-dev-api-1:/tmp/smoke_platform_voice_audit.py
    docker exec laborforge-dev-api-1 \\
        python /tmp/smoke_platform_voice_audit.py

Operator-facing — safe to run on a live stack. Read-only against the
database; no rows written.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import text as _sql

from modules.database import SessionLocal
from modules.security import OutputSecurityValidator, SecurityAction


SAMPLE_SIZE = 100
SAMPLE_MIN_CHARS = 200


def _print_section(title: str) -> None:
    bar = "=" * len(title)
    print(f"\n{title}\n{bar}")


def measure_log_entry_suppressions(db) -> dict:
    """Count log_entries rows by error_type where the platform suppressed
    an agent's output in the last 24h."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    rows = db.execute(
        _sql(
            """
            SELECT error_type, COUNT(*) AS n
            FROM log_entries
            WHERE timestamp > :cutoff
              AND error_type IN ('EmptyAgentResponse', 'CannedRefusalSuppressed')
            GROUP BY error_type
            ORDER BY n DESC
            """
        ),
        {"cutoff": cutoff},
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def measure_tier3_incidents_from_container_logs() -> dict:
    """Grep the running API container's stdout for Tier 3 incident lines.

    Counts BLOCK vs ESCALATE actions over the last 60m. Best-effort —
    if `docker logs` isn't reachable (we're running outside container,
    permissions, etc.), returns empty dict and the caller skips this
    section.
    """
    try:
        out = subprocess.run(
            ["docker", "logs", "laborforge-dev-api-1", "--since", "60m"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return {}
    if out.returncode != 0:
        return {}
    counts: Counter = Counter()
    for line in out.stdout.splitlines() + out.stderr.splitlines():
        if "[SECURITY T3] Incident logged" not in line:
            continue
        # The log line embeds the incident dict; extract action_taken.
        m = re.search(r"'action_taken':\s*<SecurityAction\.([A-Z_]+):", line)
        if m:
            counts[m.group(1)] += 1
        else:
            counts["UNKNOWN_ACTION"] += 1
    return dict(counts)


def measure_tier3_fp_rate(db) -> dict:
    """Run Tier 3 output validator against recent benign agent messages
    and report the action breakdown.

    Selection criteria (the corpus must be plausible-benign):
      - sender_type = 'agent'
      - role = 'assistant'
      - LENGTH(content) >= SAMPLE_MIN_CHARS
      - response_type IS NULL (exclude hidden curator messages)
      - no existing error metadata on the row

    A healthy outcome looks like:
      ALLOW   ~ 95%+
      ESCALATE ~ 5% or less (and those genuinely warrant Guard review)
      BLOCK   ~ 0
    """
    rows = db.execute(
        _sql(
            """
            SELECT id, content
            FROM messages
            WHERE sender_type = 'agent'
              AND role = 'assistant'
              AND LENGTH(content) >= :min_chars
              AND response_type IS NULL
              AND (message_metadata IS NULL
                   OR message_metadata->>'error' IS NULL
                   OR message_metadata->>'error' = 'false')
              AND created_at > NOW() - INTERVAL '24 hours'
            ORDER BY id DESC
            LIMIT :sample_size
            """
        ),
        {"min_chars": SAMPLE_MIN_CHARS, "sample_size": SAMPLE_SIZE},
    ).fetchall()

    validator = OutputSecurityValidator()
    by_action: Counter = Counter()
    by_issue_type: Counter = Counter()
    sample_blocks: list = []
    sample_escalates: list = []
    for row in rows:
        result = validator.validate(row[1])
        by_action[result.action.value] += 1
        for issue in result.issues:
            by_issue_type[issue.issue_type.value] += 1
        if result.action == SecurityAction.BLOCK and len(sample_blocks) < 3:
            sample_blocks.append((row[0], row[1][:120]))
        elif result.action == SecurityAction.ESCALATE and len(sample_escalates) < 3:
            sample_escalates.append((row[0], row[1][:120]))

    return {
        "sample_size": len(rows),
        "by_action": dict(by_action),
        "by_issue_type": dict(by_issue_type),
        "sample_blocks": sample_blocks,
        "sample_escalates": sample_escalates,
    }


def main() -> int:
    db = SessionLocal()
    try:
        _print_section("1. log_entries — platform-suppressed agent output (last 24h)")
        suppressions = measure_log_entry_suppressions(db)
        if not suppressions:
            print("  No suppressions in the last 24 hours. Platform voice is silent.")
        else:
            for error_type, n in sorted(suppressions.items(), key=lambda kv: -kv[1]):
                print(f"  {error_type:30s}  {n:>5}")
            total = sum(suppressions.values())
            print(f"  {'TOTAL':30s}  {total:>5}")

        _print_section("2. Tier 3 incidents from API container logs (last 60m)")
        tier3 = measure_tier3_incidents_from_container_logs()
        if not tier3:
            print("  (no Tier 3 incidents in last 60m, or docker logs unavailable)")
        else:
            for action, n in sorted(tier3.items(), key=lambda kv: -kv[1]):
                marker = "  ← platform substituted response" if action == "BLOCK" else ""
                print(f"  {action:20s}  {n:>5}{marker}")
            total = sum(tier3.values())
            print(f"  {'TOTAL':20s}  {total:>5}")

        _print_section(f"3. Tier 3 false-positive baseline (n={SAMPLE_SIZE} benign messages)")
        fp = measure_tier3_fp_rate(db)
        n = fp["sample_size"]
        if n == 0:
            print("  No benign messages match the sample criteria. Try widening the window.")
        else:
            print(f"  Corpus: {n} agent messages, >= {SAMPLE_MIN_CHARS} chars, no prior error flag, <= 24h old")
            print("\n  Action breakdown:")
            for action, count in sorted(fp["by_action"].items(), key=lambda kv: -kv[1]):
                pct = count * 100.0 / n
                marker = ""
                if action == "block":
                    marker = "  ← FALSE POSITIVE (platform would substitute on benign content)"
                elif action == "escalate":
                    marker = "  ← flagged for Guard review, response still delivered"
                print(f"    {action:12s}  {count:>5}  ({pct:5.1f}%){marker}")

            if fp["by_issue_type"]:
                print("\n  Issue types triggered:")
                for it, count in sorted(fp["by_issue_type"].items(), key=lambda kv: -kv[1]):
                    print(f"    {it:40s}  {count:>5}")

            if fp["sample_blocks"]:
                print("\n  Sample BLOCKs (false positives — these benign messages would be substituted):")
                for msg_id, preview in fp["sample_blocks"]:
                    print(f"    msg {msg_id}: {preview!r}")

            if fp["sample_escalates"]:
                print("\n  Sample ESCALATEs (flagged but delivered):")
                for msg_id, preview in fp["sample_escalates"]:
                    print(f"    msg {msg_id}: {preview!r}")

        _print_section("Interpretation")
        block_count = fp.get("by_action", {}).get("block", 0)
        if fp.get("sample_size", 0) > 20:
            block_pct = block_count * 100.0 / fp["sample_size"]
            if block_pct > 2.0:
                print(
                    f"  ⚠ {block_pct:.1f}% of benign messages would trigger BLOCK — "
                    "this is the platform substituting its voice for agents at a "
                    "high rate. Investigate which patterns at output_validator.py:43-97 "
                    "are over-firing."
                )
            else:
                print(
                    f"  ✓ {block_pct:.1f}% benign-BLOCK rate is within acceptable bounds "
                    "(target < 2%). Catastrophic-only BLOCK contract is holding."
                )
        else:
            print("  (sample too small for FP-rate verdict)")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
