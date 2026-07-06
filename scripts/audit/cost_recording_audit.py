"""Compare UnifiedCostRecord vs ProviderCallAttempt to find where tokens are lost."""
from __future__ import annotations

from sqlalchemy import func

from modules.database import SessionLocal
from modules.models import ProviderCallAttempt, UnifiedCostRecord


def main() -> None:
    db = SessionLocal()
    try:
        attempts_total = db.query(func.count(ProviderCallAttempt.id)).scalar() or 0
        cost_total = db.query(func.count(UnifiedCostRecord.id)).scalar() or 0
        print(f"ProviderCallAttempt: {attempts_total}")
        print(f"UnifiedCostRecord:   {cost_total}")
        print()

        print("=== Attempts per message_id distribution (succeeded LLM only) ===")
        # Group attempts by message_id and count rows. Multiple attempts per
        # message_id means tool-call rounds; only the last persists in
        # UnifiedCostRecord because `_find_existing_record` returns ANY
        # cost row for that message_id and `_update_existing_record` runs
        # in REPLACE mode (accumulate_duplicate=False).
        rows = (
            db.query(
                ProviderCallAttempt.message_id,
                func.count(),
                func.coalesce(func.sum(ProviderCallAttempt.input_tokens), 0),
                func.coalesce(func.sum(ProviderCallAttempt.output_tokens), 0),
            )
            .filter(
                ProviderCallAttempt.status == "succeeded",
                ProviderCallAttempt.modality == "llm",
                ProviderCallAttempt.message_id.isnot(None),
            )
            .group_by(ProviderCallAttempt.message_id)
            .all()
        )
        buckets: dict[int, int] = {}
        total_in = 0
        total_out = 0
        total_attempts = 0
        most_attempts = (0, None)
        for mid, n, ti, to in rows:
            buckets[n] = buckets.get(n, 0) + 1
            total_in += int(ti)
            total_out += int(to)
            total_attempts += n
            if n > most_attempts[0]:
                most_attempts = (n, mid)
        print(f"  message_ids with at least one LLM attempt: {len(rows)}")
        print(f"  total LLM attempts on those messages:        {total_attempts}")
        print(f"  total input tokens (from attempts):         {total_in:,}")
        print(f"  total output tokens (from attempts):        {total_out:,}")
        print(f"  busiest message_id had {most_attempts[0]} LLM round-trips")
        print()
        print("  attempts_per_message_id distribution:")
        for k in sorted(buckets):
            print(f"    {k} attempt(s):  {buckets[k]} message_id(s)")
        print()

        print("=== Cost records vs attempts for THE SAME message_ids ===")
        # For each message_id, sum tokens from attempts vs from cost records.
        # If cost records are in REPLACE mode, cost-record tokens will look
        # like the LAST attempt only.
        sample_count = 0
        attempts_sum_in = 0
        attempts_sum_out = 0
        cost_sum_in = 0
        cost_sum_out = 0
        message_ids_with_multiple_attempts = [
            mid for mid, n, _, _ in rows if n >= 3
        ]
        print(f"  message_ids with >= 3 LLM round-trips: {len(message_ids_with_multiple_attempts)}")
        for mid in message_ids_with_multiple_attempts[:200]:
            att = (
                db.query(
                    func.count(),
                    func.coalesce(func.sum(ProviderCallAttempt.input_tokens), 0),
                    func.coalesce(func.sum(ProviderCallAttempt.output_tokens), 0),
                )
                .filter(
                    ProviderCallAttempt.status == "succeeded",
                    ProviderCallAttempt.modality == "llm",
                    ProviderCallAttempt.message_id == mid,
                )
                .first()
            )
            cost = (
                db.query(
                    func.count(),
                    func.coalesce(func.sum(UnifiedCostRecord.input_tokens), 0),
                    func.coalesce(func.sum(UnifiedCostRecord.output_tokens), 0),
                )
                .filter(
                    UnifiedCostRecord.modality == "llm",
                    UnifiedCostRecord.message_id == mid,
                )
                .first()
            )
            attempts_sum_in += int(att[1])
            attempts_sum_out += int(att[2])
            cost_sum_in += int(cost[1])
            cost_sum_out += int(cost[2])
            if sample_count < 5:
                print(
                    f"  msg={mid}  attempts: n={att[0]} in={int(att[1]):,} out={int(att[2]):,} | "
                    f"cost_rows: n={cost[0]} in={int(cost[1]):,} out={int(cost[2]):,}"
                )
                sample_count += 1
        print()
        print(f"  SUM over {len(message_ids_with_multiple_attempts[:200])} multi-round message_ids:")
        print(f"    attempts: in={attempts_sum_in:,}  out={attempts_sum_out:,}  (truth from network)")
        print(f"    cost:     in={cost_sum_in:,}  out={cost_sum_out:,}  (what UnifiedCostRecord recorded)")
        if attempts_sum_in:
            print(f"    cost/attempts ratio: in={cost_sum_in/attempts_sum_in:.2f}x  out={cost_sum_out/attempts_sum_out:.2f}x")

    finally:
        db.close()


if __name__ == "__main__":
    main()
