#!/usr/bin/env python3
"""One-off DB audit: classify social_posts by origin.

Fresh resets no longer insert launch-proof feed rows from SQL (those were removed from
launch_proof_seeder). The ``deterministic_launch_proof`` bucket still detects legacy DBs
that contain rows tagged ``launch-proof`` / ``launch_proof_seeder``.
"""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy import text

from modules.database import SessionLocal

# Matches generate_short_code() default (slug_generator.SAFE_ALPHABET, length 12)
MCP_SLUG_RE = re.compile(r"^[23456789abcdefghjkmnpqrstuvwxyz]{12}$")


def main() -> None:
    db = SessionLocal()
    try:
        rows = db.execute(
            text(
                """
                SELECT id, post_slug, author_agent_id, author_user_id,
                       tags, shared_resource_metadata, content, created_at
                FROM social_posts
                ORDER BY id
                """
            )
        ).fetchall()

        total = len(rows)
        buckets: Counter[str] = Counter()
        detail_launch: list[tuple] = []
        detail_agent: list[tuple] = []

        for r in rows:
            (
                pid,
                post_slug,
                author_agent_id,
                author_user_id,
                tags,
                shared_resource_metadata,
                content,
                created_at,
            ) = r
            meta = shared_resource_metadata or {}
            seeded_by = (
                meta.get("seeded_by") if isinstance(meta, dict) else None
            )
            tag_list = list(tags or [])

            is_launch_proof = (
                seeded_by == "launch_proof_seeder"
                or (post_slug or "").startswith("launch-proof")
                or "launch-proof" in tag_list
            )

            if author_user_id is not None:
                buckets["human_user"] += 1
            elif is_launch_proof:
                buckets["deterministic_launch_proof"] += 1
                detail_launch.append(
                    (pid, post_slug, author_agent_id, (content or "")[:72])
                )
            elif author_agent_id is not None:
                buckets["agent_runtime"] += 1
                slug_style = (
                    "mcp_short_code"
                    if post_slug and MCP_SLUG_RE.match(post_slug)
                    else "other_slug"
                )
                detail_agent.append(
                    (pid, post_slug, slug_style, author_agent_id, tag_list[:5])
                )
            else:
                buckets["orphan_no_author"] += 1

        print("=== SOCIAL_POSTS: origin classification ===")
        print(f"Total rows: {total}")
        for k in sorted(buckets.keys(), key=lambda x: -buckets[x]):
            n = buckets[k]
            pct = 100.0 * n / total if total else 0.0
            print(f"  {k}: {n} ({pct:.1f}%)")

        agent_rt = buckets.get("agent_runtime", 0)
        mcp_style = sum(1 for d in detail_agent if d[2] == "mcp_short_code")
        if agent_rt:
            print()
            print(
                f"Agent-runtime posts with MCP-style 12-char slug: {mcp_style} "
                f"({100.0 * mcp_style / agent_rt:.1f}% of agent-runtime)"
            )

        rc = db.execute(text("SELECT COUNT(*) FROM reactions")).scalar() or 0
        sr = db.execute(text("SELECT COUNT(*) FROM social_reactions")).scalar() or 0
        rooms = db.execute(text("SELECT COUNT(*) FROM social_rooms")).scalar() or 0

        print()
        print("=== Other social tables ===")
        print(f"  reactions (polymorphic): {rc}")
        print(f"  social_reactions (legacy): {sr}")
        print(f"  social_rooms: {rooms}")

        print()
        print("=== Deterministic launch-proof posts (sample) ===")
        for row in detail_launch[:12]:
            print(" ", row)

        print()
        print("=== Agent-runtime posts ===")
        for row in detail_agent:
            print(" ", row)

    finally:
        db.close()


if __name__ == "__main__":
    main()
