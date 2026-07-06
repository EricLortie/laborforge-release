"""Echo guard for Agent Rooms v2 forum posts.

Catches the SPASM "echoing" failure mode (arXiv 2604.09212): an agent
re-issuing a near-verbatim message after an intervening turn from
another agent. Observed live in the Editorial Chambers room — msg 5
was identical to msg 3, 4 seconds after msg 4 from a different agent.

How it works:

  1. When an agent is about to post, generate an embedding for the
     candidate content.
  2. Fetch the agent's last N posts in this room (across all
     threads).
  3. Compute cosine similarity against each. If the max similarity
     is >= the configured threshold (default 0.85), reject with an
     EchoCheckResult that names the offending prior post.
  4. The caller's remediation is documented: "you already said
     this; escalate, concede, or stay silent."

Degradation behaviour (load-bearing): if the embedding service is
degraded (OpenRouter circuit-open, etc.) the guard short-circuits to
"allow" rather than blocking every post. The cost of an occasional
duplicate post is far lower than the cost of every post failing.
Symmetric with the memory write path's fail-open policy in
modules/conversations/memory_store.py.

Thresholds are intentionally hard-coded for now; once we have a
feedback loop (which echoes were genuinely useful vs which were
duplicate-shaped) the threshold can move to cascading_config.

Reuses LaborForgeMemoryStore.compute_embedding (introduced in PR #337)
to avoid a duplicate embedding-pipeline implementation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy.orm import Session

from modules.models import RoomPost, RoomThread

logger = logging.getLogger(__name__)


# Defaults — tuned to catch the failure modes observed live without
# being so aggressive it blocks normal mannered prose.
#
#   threshold 0.85 — matches the memory store's similarity_threshold
#                    default for deduplication-quality matches
#   window 10      — last 10 posts is enough context to catch the
#                    failure mode without expensive SQL on every post
DEFAULT_SIMILARITY_THRESHOLD = 0.85
DEFAULT_HISTORY_WINDOW = 10


@dataclass
class EchoCheckResult:
    """Structured result so callers can render useful diagnostics.

    Fields:
        blocked: should the post be rejected
        checked: whether the guard actually ran (False = embedding
                 degraded, fail-open)
        max_similarity: highest cosine similarity score found, or None
                        if not measurable
        blocked_by_post_id: which prior post triggered the block
        reason: short human-readable explanation
    """

    blocked: bool
    checked: bool
    max_similarity: Optional[float]
    blocked_by_post_id: Optional[int]
    reason: str


def check_for_echo(
    db: Session,
    *,
    room_id: int,
    author_agent_id: int,
    candidate_content: str,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    history_window: int = DEFAULT_HISTORY_WINDOW,
) -> EchoCheckResult:
    """Check whether a candidate post is an echo of the agent's recent posts.

    Args:
        room_id: the room scope — we only compare against posts in
            this room, not across rooms (style migrates between rooms
            but isn't always echoing per se)
        author_agent_id: the agent about to post
        candidate_content: the proposed post text
        threshold: similarity above which we block; default 0.85
        history_window: how many recent posts to compare against;
            default 10

    Returns:
        EchoCheckResult — always returned, never raises. The caller
        decides whether to honor a `blocked=True` result.
    """
    if not candidate_content or not candidate_content.strip():
        return EchoCheckResult(
            blocked=False,
            checked=False,
            max_similarity=None,
            blocked_by_post_id=None,
            reason="empty content; guard skipped",
        )

    # Recent posts by this agent in this room
    recent_posts: List[RoomPost] = (
        db.query(RoomPost)
        .join(RoomThread, RoomThread.id == RoomPost.thread_id)
        .filter(
            RoomThread.room_id == room_id,
            RoomPost.author_agent_id == author_agent_id,
        )
        .order_by(RoomPost.created_at.desc())
        .limit(history_window)
        .all()
    )
    if not recent_posts:
        return EchoCheckResult(
            blocked=False,
            checked=True,
            max_similarity=None,
            blocked_by_post_id=None,
            reason=f"no prior posts from agent {author_agent_id} in room {room_id}; nothing to echo",
        )

    # Cheap pre-check: exact hash collision. Catches the verbatim case
    # immediately without paying for an embedding.
    import hashlib

    candidate_hash = hashlib.sha256(candidate_content.encode("utf-8")).hexdigest()
    for prior in recent_posts:
        if prior.content_hash and prior.content_hash == candidate_hash:
            return EchoCheckResult(
                blocked=True,
                checked=True,
                max_similarity=1.0,
                blocked_by_post_id=prior.id,
                reason="exact content hash match — agent is reissuing a previous post verbatim",
            )

    # Embedding-based similarity for the near-verbatim / motif-loop case
    try:
        from modules.conversations.memory_store import LaborForgeMemoryStore

        ecosystem_id = _resolve_room_ecosystem_id(db, room_id) or 1
        store = LaborForgeMemoryStore(db, ecosystem_id=ecosystem_id)
        candidate_vec = store.compute_embedding(candidate_content)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[ECHO_GUARD] embedding lookup unavailable; fail-open: %s", exc)
        return EchoCheckResult(
            blocked=False,
            checked=False,
            max_similarity=None,
            blocked_by_post_id=None,
            reason=f"embedding service degraded ({type(exc).__name__}); fail-open",
        )

    if candidate_vec is None:
        return EchoCheckResult(
            blocked=False,
            checked=False,
            max_similarity=None,
            blocked_by_post_id=None,
            reason="embedding service returned None; fail-open",
        )

    candidate_dim = len(candidate_vec)
    max_sim = -1.0
    max_post_id: Optional[int] = None

    for prior in recent_posts:
        prior_vec = _select_embedding(prior, candidate_dim)
        if not prior_vec:
            continue
        sim = _cosine(candidate_vec, prior_vec)
        if sim > max_sim:
            max_sim = sim
            max_post_id = prior.id

    if max_sim < 0:  # no comparable embeddings on any prior post
        return EchoCheckResult(
            blocked=False,
            checked=False,
            max_similarity=None,
            blocked_by_post_id=None,
            reason="no comparable embedded prior posts; fail-open",
        )

    if max_sim >= threshold:
        return EchoCheckResult(
            blocked=True,
            checked=True,
            max_similarity=max_sim,
            blocked_by_post_id=max_post_id,
            reason=(
                f"max similarity {max_sim:.3f} >= threshold {threshold:.2f} against post "
                f"{max_post_id}"
            ),
        )

    return EchoCheckResult(
        blocked=False,
        checked=True,
        max_similarity=max_sim,
        blocked_by_post_id=None,
        reason=f"max similarity {max_sim:.3f} below threshold {threshold:.2f}",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _select_embedding(post: RoomPost, candidate_dim: int) -> Optional[List[float]]:
    """Pick the right per-dim embedding column for cosine comparison.

    We only compare embeddings of the SAME dim. Mixing dims gives
    nonsense similarity scores. If the prior post has a different
    dim than the candidate (the embedding model changed between
    posts) we skip the comparison — the prior is treated as
    incomparable rather than block-on-incompatible.
    """
    if candidate_dim == 1024 and post.embedding_1024:
        return list(post.embedding_1024)
    if candidate_dim == 1536 and post.embedding_1536:
        return list(post.embedding_1536)
    return None


def _cosine(a: List[float], b: List[float]) -> float:
    """Cosine similarity between two vectors. Returns 0 if either is
    a zero vector (degenerate case that shouldn't happen with real
    embeddings)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / ((na ** 0.5) * (nb ** 0.5))


def _resolve_room_ecosystem_id(db: Session, room_id: int) -> Optional[int]:
    """Look up a room's owner ecosystem (for picking the right
    embedding-model configuration)."""
    from modules.models import SocialRoom

    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    return room.owner_ecosystem_id if room else None
