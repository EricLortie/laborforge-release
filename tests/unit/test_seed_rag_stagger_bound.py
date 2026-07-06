"""Regression guard: the per-document RAG dispatch stagger during seeding must
be BOUNDED below the post-seed content audit window.

Bug (2026-06-13 prod_launch): queue_pending_rag_tasks staggered RAG dispatch by
global_idx * 3 seconds with no cap. For 724 docs that's a ~36-minute ETA tail,
but the strict content audit waited only 300s — so most docs stayed
vector_processing_status='queued' and the seed returned exit 14. (The worker
also hoards future-dated ETA tasks instead of draining the backlog.) Only a real
full prod_launch surfaces it (oss_minimal is admin-only with minimal content).
"""

import inspect
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_rag_seed_stagger_cap_is_bounded_and_under_audit_window():
    from modules.yaml_seeder import RAG_SEED_STAGGER_CAP_SECONDS

    # A huge corpus must still dispatch within the cap, not minutes out.
    assert min(10_000 * 3, RAG_SEED_STAGGER_CAP_SECONDS) == RAG_SEED_STAGGER_CAP_SECONDS
    # Cap must fit inside even a minimal (legacy 300s) audit window with margin.
    assert 0 < RAG_SEED_STAGGER_CAP_SECONDS <= 300


def test_queue_pending_rag_tasks_uses_bounded_stagger():
    from modules.yaml_seeder import YAMLSeeder

    src = inspect.getsource(YAMLSeeder.queue_pending_rag_tasks)
    assert "min(global_idx * 3, RAG_SEED_STAGGER_CAP_SECONDS)" in src, (
        "RAG seed dispatch must cap the stagger via RAG_SEED_STAGGER_CAP_SECONDS."
    )


def test_content_audit_timeout_default_covers_stagger():
    from modules.yaml_seeder import RAG_SEED_STAGGER_CAP_SECONDS

    run_seed_src = (REPO / "scripts" / "seed" / "run_seed.py").read_text(encoding="utf-8")
    m = re.search(r'POST_SEED_CONTENT_AUDIT_TIMEOUT_SECONDS",\s*"(\d+)"', run_seed_src)
    assert m, "content-audit timeout default not found in run_seed.py"
    default_timeout = int(m.group(1))
    assert default_timeout >= RAG_SEED_STAGGER_CAP_SECONDS * 2
    assert default_timeout >= 900
