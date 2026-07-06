"""
Fixtures for memory integration tests.

Two parallel DB fixtures:
  - `admin_db` uses AdminSessionLocal (BYPASSRLS role). Setup, teardown,
    cross-tenant assertions, and anything that needs to see all rows.
  - `app_db` uses SessionLocal (RLS-enforced `laborforge_app` role). Used to
    exercise queries the way the API actually issues them.

The RLS listener (modules.database_rls.install_rls_listener) is installed at
test-session startup so `rls_ecosystem_context()` actually issues
`SET LOCAL app.ecosystem_id` on every transaction begin. Without this, tests
would appear to pass (superuser bypasses RLS) but not exercise the isolation
we care about.

Embeddings are stubbed to deterministic 1536-dim vectors derived from the
text — we don't need real OpenAI calls to exercise the pipeline, and stubbing
keeps the tests fast, offline, and reproducible. The LLM call inside the
write classifier is stubbed similarly to return caller-chosen verdicts.
"""
from __future__ import annotations

import hashlib
import random
import uuid
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy.orm import Session

from modules.database import SessionLocal, AdminSessionLocal
from modules.database_rls import install_rls_listener, rls_ecosystem_context
from modules.models import Agent, Ecosystem


# -----------------------------------------------------------------------------
# Session-level setup
# -----------------------------------------------------------------------------

@pytest.fixture(scope="session", autouse=True)
def _install_rls_listener_for_memory_tests():
    """
    Ensure the RLS SQLAlchemy listener is installed exactly once per test
    session. Idempotent — real module behavior — so safe if the API process
    already installed it.
    """
    install_rls_listener()
    yield


# -----------------------------------------------------------------------------
# DB sessions
# -----------------------------------------------------------------------------

@pytest.fixture
def admin_db():
    """BYPASSRLS session for cross-tenant setup / teardown / assertions."""
    session: Session = AdminSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def app_db():
    """
    RLS-enforced session (the `laborforge_app` role in production). Tests
    exercising isolation wrap their queries in `rls_ecosystem_context(...)`
    — without it, the RLS policy treats the session as tenant-less and
    returns zero rows (that's the point).
    """
    session: Session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# -----------------------------------------------------------------------------
# Test data
# -----------------------------------------------------------------------------

def _make_ecosystem(
    admin_db: Session,
    *,
    slug_suffix: str,
    embedding_model: str = "openrouter:openai/text-embedding-3-small",
) -> Ecosystem:
    """Create a throwaway ecosystem with the canonical 1536-dim embedder set."""
    # Both name and slug MUST be globally unique — bake the same suffix into
    # both so parallel/repeat test runs don't collide even if a prior run's
    # teardown didn't complete.
    suffix_unique = f"{slug_suffix}-{uuid.uuid4().hex[:10]}"
    eco = Ecosystem(
        name=f"Memory Test {suffix_unique}",
        slug=f"memtest-{suffix_unique}",
        description="Throwaway ecosystem for memory integration tests",
        is_active=True,
        settings={
            "capability_models": {"embedding": embedding_model},
            "memory": {
                "vector_index": {"provider": "pgvector-hnsw", "config": {}},
                "reranker": {"provider": "none", "config": {}},
                "write_classifier_mode": "inline",
            },
        },
    )
    admin_db.add(eco)
    admin_db.commit()
    admin_db.refresh(eco)
    return eco


def _make_agent(
    admin_db: Session,
    *,
    ecosystem: Ecosystem,
    slug_base: str,
    is_system: bool = False,
) -> Agent:
    """
    Create a test agent. The agents.slug column carries a global UNIQUE
    constraint, so we suffix a uuid; the capability-gate role heuristic
    matches on a prefix (e.g. `the-historian-abc123` still contains
    `the-historian`) via normalize-and-compare in capability_gate.py.
    """
    slug = f"{slug_base}-{uuid.uuid4().hex[:8]}"
    agent = Agent(
        name=slug.replace("-", " ").title(),
        slug=slug,
        ecosystem_id=ecosystem.id,
        provider="openai",
        model="test-model",
        persona="Test agent for memory integration tests",
        enabled=True,
        is_platform_agent=is_system,
    )
    admin_db.add(agent)
    admin_db.commit()
    admin_db.refresh(agent)
    return agent


@pytest.fixture
def ecosystem(admin_db):
    eco = _make_ecosystem(admin_db, slug_suffix="primary")
    yield eco
    # Teardown: cascade deletes agent_memories, memory_links, etc. via FK.
    try:
        admin_db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete()
        admin_db.commit()
    except Exception:
        admin_db.rollback()


@pytest.fixture
def other_ecosystem(admin_db):
    eco = _make_ecosystem(admin_db, slug_suffix="other")
    yield eco
    try:
        admin_db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete()
        admin_db.commit()
    except Exception:
        admin_db.rollback()


@pytest.fixture
def plain_agent(admin_db, ecosystem):
    """Agent without institutional-write capability (default)."""
    return _make_agent(admin_db, ecosystem=ecosystem, slug_base="plain-tester")


@pytest.fixture
def historian_agent(admin_db, ecosystem):
    """
    Agent whose slug matches the institutional-write heuristic in
    modules/memory/capability_gate.py (the-historian, the-strategist, admin,
    the-manager, chronicler, admin-agent).
    """
    return _make_agent(admin_db, ecosystem=ecosystem, slug_base="the-historian", is_system=True)


# -----------------------------------------------------------------------------
# Deterministic stubs for embeddings + write classifier
# -----------------------------------------------------------------------------

MEMORY_EMBEDDING_DIM = 1536


def _deterministic_embedding(text: str) -> List[float]:
    """
    Return a pseudo-random but content-derived 1536-dim vector. Semantically
    similar texts don't get similar vectors — this stub is purely for code-
    path coverage. For semantic-similarity tests that need real geometry, use
    the `semantic_embedder` fixture instead.
    """
    seed = int.from_bytes(
        hashlib.sha256((text or "").encode("utf-8")).digest()[:8],
        "big",
    )
    rng = random.Random(seed)
    return [rng.gauss(0, 1) for _ in range(MEMORY_EMBEDDING_DIM)]


def _semantic_embedding(text: str) -> List[float]:
    """
    A crude but stable semantic stub: hash words into buckets in a 1536-dim
    space, so texts sharing words end up with similar vectors. Good enough to
    exercise the cosine-ordering code path without hitting a real API.
    """
    vec = [0.0] * MEMORY_EMBEDDING_DIM
    for word in (text or "").lower().split():
        h = int.from_bytes(
            hashlib.sha256(word.encode("utf-8")).digest()[:4], "big"
        )
        vec[h % MEMORY_EMBEDDING_DIM] += 1.0
    # L2 normalize so cosine distance is well-behaved.
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


@pytest.fixture
def stub_embedder(monkeypatch):
    """Deterministic non-semantic stub. Fast; avoids provider calls."""
    monkeypatch.setattr(
        "modules.conversations.memory_store.LaborForgeMemoryStore._get_embedding",
        lambda self, text: _deterministic_embedding(text),
    )


@pytest.fixture
def semantic_embedder(monkeypatch):
    """Weak semantic stub — similar words → similar vectors."""
    monkeypatch.setattr(
        "modules.conversations.memory_store.LaborForgeMemoryStore._get_embedding",
        lambda self, text: _semantic_embedding(text),
    )


class ClassifierStub:
    """
    Record-and-replay stub for `modules.memory.write_classifier._classify_llm`.

    Tests set `.next_verdict` / `.next_target_id` before triggering a write,
    then assert on `.calls` afterwards. No real LLM hit. Default verdict is
    `independent` so tests that don't care still behave sanely.
    """
    def __init__(self) -> None:
        from modules.memory.write_classifier import WriteVerdict
        self._WriteVerdict = WriteVerdict
        self.calls: List[Dict[str, Any]] = []
        self.next_verdict = WriteVerdict.INDEPENDENT
        self.next_target_id: Optional[str] = None
        self.next_reason = "stub"
        self.next_confidence = 1.0

    def __call__(
        self,
        *,
        _db,
        ecosystem_id,
        new_content,
        memory_type,
        about_entity_type,
        about_entity_id,
        candidates,
    ):
        from modules.memory.write_classifier import WriteClassification
        self.calls.append({
            "ecosystem_id": ecosystem_id,
            "content": new_content,
            "memory_type": memory_type,
            "candidate_count": len(candidates),
            "candidate_ids": [c["memory_id"] for c in candidates],
        })
        target = self.next_target_id
        if target is None and candidates and self.next_verdict != self._WriteVerdict.INDEPENDENT:
            # If the test didn't specify a target but did ask for a verdict
            # that needs one, pick the highest-similarity candidate.
            target = candidates[0]["memory_id"]
        return WriteClassification(
            verdict=self.next_verdict,
            target_memory_id=target,
            reason=self.next_reason,
            confidence=float(self.next_confidence),
            candidate_ids=[c["memory_id"] for c in candidates],
        )


@pytest.fixture
def stub_classifier(monkeypatch, admin_db):
    """
    Replace the LLM-classification step with a controllable stub. Also
    short-circuits `_find_candidates` to always return every non-self memory
    in the target's (ecosystem, about_entity, memory_type) scope — so tests
    don't depend on the weak deterministic embedder clearing the 0.75 cosine
    threshold. The real classifier path remains under integration coverage
    via smoke tests; these tests are specifically exercising the verdict
    application logic in apply_classification.
    """
    from sqlalchemy import text as _sql_text

    stub = ClassifierStub()
    monkeypatch.setattr(
        "modules.memory.write_classifier._classify_llm",
        stub,
    )

    def _always_find_candidates(
        db,
        *,
        ecosystem_id,
        new_embedding,
        about_entity_type,
        about_entity_id,
        memory_type,
        exclude_memory_id=None,
        threshold=0.0,
        limit=5,
    ):
        where = ["ecosystem_id = :eco", "valid_to IS NULL"]
        params = {"eco": ecosystem_id, "lim": int(limit)}
        if about_entity_type and about_entity_id:
            where.append("about_entity_type = :at AND about_entity_id = :aid")
            params["at"] = about_entity_type
            params["aid"] = about_entity_id
        if memory_type:
            where.append("memory_type = :mt")
            params["mt"] = memory_type
        if exclude_memory_id:
            where.append("memory_id != :xmid")
            params["xmid"] = exclude_memory_id
        sql = _sql_text(f"""
            SELECT memory_id, content, importance_score, memory_type,
                   about_entity_type, about_entity_id,
                   valid_from, valid_to, created_at, updated_at,
                   0.99 AS similarity
            FROM agent_memories
            WHERE {' AND '.join(where)}
            ORDER BY created_at DESC
            LIMIT :lim
        """)
        rows = db.execute(sql, params).fetchall()
        return [
            {
                "memory_id": r.memory_id,
                "content": r.content,
                "similarity": 0.99,
                "importance_score": float(r.importance_score or 0.0),
                "memory_type": r.memory_type,
                "about_entity_type": r.about_entity_type,
                "about_entity_id": r.about_entity_id,
                "valid_from": r.valid_from,
                "valid_to": r.valid_to,
                "created_at": r.created_at,
                "updated_at": r.updated_at,
            }
            for r in rows
        ]

    monkeypatch.setattr(
        "modules.memory.write_classifier._find_candidates",
        _always_find_candidates,
    )
    return stub
