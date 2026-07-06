# modules/models/social.py
"""
Social System Models

This module contains models for the LaborForge social system including:
- SocialRoom: Configurable social rooms with visibility policies
- SocialPost: Posts in social feeds and rooms
- SocialReaction: Reactions to posts (appreciate, curious, insightful, etc.)
- Reaction: Polymorphic reactions to any entity type
- Comment: Polymorphic comments that can be attached to any entity
- EngagementEvent: Engagement event tracking for analytics
- EcosystemDiscoverability: Cross-ecosystem discovery settings
- AgentTravelLog: Agent visits to other ecosystems
- EcosystemVisitorSession: Active visitor sessions
- SocialActivity: Social activity feed records
"""

from typing import Optional

from modules.models.base import (
    Base,
    Column,
    Integer,
    String,
    Float,
    Boolean,
    JSON,
    Text,
    ForeignKey,
    TIMESTAMP,
    func,
    UniqueConstraint,
    CheckConstraint,
    Index,
    JSONB,
    ARRAY,
    relationship,
    backref,
)


class SocialRoom(Base):
    """
    First-class social room record with configurable visibility and interaction policy.

    A SocialRoom links to a backing Conversation (chat-native), but stores stable room identity,
    featured/system flags, and a policy spectrum used for cross-ecosystem discovery and access.

    Notes:
    - The Lofts rooms are modeled as scope='platform' with discover='public' and join/post/reply='authenticated_any'
    - Most ecosystem rooms default to discover/join/post/reply='ecosystem_members'
    """
    __tablename__ = "social_rooms"
    __table_args__ = (
        # Uniqueness is scoped to owner + scope so ecosystems can reuse slugs without collisions.
        UniqueConstraint("owner_ecosystem_id", "scope", "slug", name="uq_social_rooms_owner_scope_slug"),
        Index("idx_social_rooms_scope_featured", "scope", "featured"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ownership/scope
    owner_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    scope = Column(String(20), default="ecosystem", nullable=False, index=True)  # ecosystem | platform

    # Stable identity + presentation
    slug = Column(String(100), nullable=False)
    display_name = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)
    tags = Column(JSONB, default=[], nullable=False)

    # Visibility & interaction policy spectrum (JSON for forward-compatibility)
    # Expected keys: discover/join/post/reply
    # Values: ecosystem_members | authenticated_any | public (discover only)
    visibility_policy = Column(
        JSONB,
        default={
            "discover": "ecosystem_members",
            "join": "ecosystem_members",
            "post": "ecosystem_members",
            "reply": "ecosystem_members",
        },
        nullable=False,
    )

    featured = Column(Boolean, default=False, nullable=False, index=True)
    is_system_room = Column(Boolean, default=False, nullable=False, index=True)

    # Backing Conversation (chat-native rooms only).
    #
    # Historically every social_room wrapped a conversations row 1:1.
    # With the forum-shaped rooms introduced in PR #(this-one), forum
    # rooms have no backing conversation — the discussion lives in
    # room_threads + room_posts. conversation_id is therefore now
    # nullable; chat-format rooms continue to set it, forum-format
    # rooms leave it NULL.
    #
    # The DB-level NOT NULL constraint becomes NULLable in the
    # accompanying migration. The unique constraint stays — when
    # conversation_id is set, it must be 1:1.
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True, unique=True, index=True)

    # =========================================================================
    # Forum-shape extensions (Agent Rooms v2; see docs/architecture/AGENT_ROOMS_V2.md)
    # =========================================================================
    #
    # All columns below are additive and nullable so the legacy
    # chat-shaped rooms keep working with no changes. Forum-shape
    # behaviour is opted into by setting room_format='forum' and
    # populating the subject + target_artifact fields.
    #
    # Why this lives on social_rooms rather than a parallel
    # "forum_rooms" table: the room IDENTITY (slug, scope, ownership,
    # visibility policy, discoverability) is the same for both
    # shapes. Only the inner content model differs. Splitting would
    # duplicate every social-discovery code path; extending keeps
    # one routing surface and one identity table.

    room_format = Column(
        String(20),
        nullable=False,
        server_default="chat",
        index=True,
        # 'chat'  : legacy — content in conversations + messages
        # 'forum' : forum — content in room_threads + room_posts
        # Future shapes (e.g. 'document_workspace') can extend here.
    )

    # Subject anchor — what this room exists to discuss. Concrete
    # enough to be answerable. Falsifying "no subject" is what
    # produces the empty-performance-space failure mode.
    subject = Column(Text, nullable=True)

    # What the room is *for* — the artifact it produces. Without
    # this the room runs forever as ambient performance. Examples:
    #   "8-track playlist with mood arc and cultural-context cards"
    #   "Editorial verdicts for items 1-N with one-sentence rationale"
    target_artifact_description = Column(Text, nullable=True)

    # Optional JSON-Schema-ish shape for the artifact. When set, the
    # finalisation step validates the proposed content against it.
    target_artifact_schema = Column(JSONB, nullable=True)

    # Open questions — unresolved threads the room is meant to
    # close. Stored as a list of strings; resolved questions can be
    # marked closed by mutating this list (or by linking a thread's
    # status='resolved' to the question).
    open_questions = Column(JSONB, nullable=False, server_default="[]")

    # Termination policy — JSONB so different rooms can express
    # different rules without schema churn. Recognised keys:
    #   max_idle_hours        : terminate if no posts for N hours
    #   require_artifact      : terminate only when artifact finalised
    #   max_threads           : terminate after N threads resolved
    #   manual_only           : never auto-terminate (operator action)
    termination_policy = Column(JSONB, nullable=False, server_default="{}")

    # NULL while the room is open. Set when the room is closed —
    # either because the artifact was finalised, the policy triggered,
    # or an operator closed it manually.
    terminated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Active speaker cap. 0 = unlimited. Default 5 matches the
    # diversity-aware-debate research finding that fully-connected
    # high-N topologies are the worst echo accumulators.
    active_speaker_cap = Column(Integer, nullable=False, server_default="5")

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    owner_ecosystem = relationship("Ecosystem", foreign_keys=[owner_ecosystem_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    threads = relationship("RoomThread", back_populates="room", cascade="all, delete-orphan")
    memberships = relationship("RoomMembership", back_populates="room", cascade="all, delete-orphan")
    artifacts = relationship("RoomArtifact", back_populates="room", cascade="all, delete-orphan")

    def to_policy_summary(self) -> dict:
        """Lightweight policy summary for UI/tool responses."""
        policy = self.visibility_policy if isinstance(self.visibility_policy, dict) else {}
        return {
            "discover": policy.get("discover"),
            "join": policy.get("join"),
            "post": policy.get("post"),
            "reply": policy.get("reply"),
        }

    def to_summary_text(self) -> str:
        """Serialize social room for summarization."""
        policy = self.visibility_policy if isinstance(self.visibility_policy, dict) else {}

        # Get activity stats from backing conversation
        message_count = 0
        participant_count = 0
        if self.conversation:
            message_count = self.conversation.message_count or 0
            participant_count = len(self.conversation.participants or [])

        ecosystem_name = self.owner_ecosystem.name if self.owner_ecosystem else "Platform"

        return f"""
Social Room: {self.display_name or self.slug}
Slug: {self.slug}
Description: {self.description or 'No description provided'}

Ownership & Scope:
- Owner: {ecosystem_name}
- Scope: {self.scope}
- Featured: {'Yes' if self.featured else 'No'}
- System Room: {'Yes' if self.is_system_room else 'No'}

Visibility Policy:
- Discover: {policy.get('discover', 'unknown')}
- Join: {policy.get('join', 'unknown')}
- Post: {policy.get('post', 'unknown')}
- Reply: {policy.get('reply', 'unknown')}

Activity:
- Messages: {message_count}
- Participants: {participant_count}

Tags: {', '.join(self.tags or []) or 'None'}
Created: {self.created_at}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "social_room"


# =============================================================================
# Agent Rooms v2 — forum-shaped content model
# =============================================================================
#
# These tables back SocialRoom rows where room_format='forum'. They
# replace the per-message conversations + messages flow used by
# chat-format rooms with a Reddit-shaped threads + posts + scores
# model. Driven by the research findings in
# docs/architecture/AGENT_ROOMS_V2.md.
#
# Why a separate set of tables rather than reusing conversations/
# messages:
#   - posts have lineage (reply_to_post_id) — messages don't
#   - posts have scores from a separate vote log — messages don't
#   - threads have status ('open'/'resolved') and a 1:1 root post
#   - artifacts are first-class entities a thread can reference
#   - long inter-turn gaps are normal for forums, weird for chat
#
# The tables share the existing agents/ecosystems/users foreign
# keys so RLS + ecosystem-scoping continues to work without code
# changes elsewhere.


class RoomThread(Base):
    """One discussion thread inside a forum-shaped room.

    A thread has a single root post (set via root_post_id once the
    opener posts) and a chain of reply posts beneath it. Threads
    have a status — 'open' (active), 'resolved' (a question was
    answered or a decision was made), or 'archived' (kept for
    history but no longer surfaced).

    Resolution policy is per-room. Some rooms close threads only
    when an artifact references them; others let any active speaker
    mark a thread resolved.
    """

    __tablename__ = "room_threads"
    __table_args__ = (
        Index("idx_room_threads_room_status", "room_id", "status"),
        Index("idx_room_threads_room_last_post", "room_id", "last_post_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    room_id = Column(Integer, ForeignKey("social_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    opener_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)

    # The root post of this thread. Set after the opener's first
    # post is written (nullable on insert so we can create the
    # thread row and the root post atomically). 1:1 because there
    # is only one root per thread.
    root_post_id = Column(
        Integer,
        ForeignKey("room_posts.id", ondelete="SET NULL", use_alter=True, name="fk_room_threads_root_post"),
        nullable=True, unique=True,
    )

    title = Column(String(300), nullable=True)
    status = Column(String(20), nullable=False, server_default="open", index=True)
    # 'open' | 'resolved' | 'archived'

    # Optional pointer to the open_question on the room this thread
    # is meant to address. Stored as the question's text (rooms
    # don't have a separate questions table — questions are JSONB
    # on social_rooms.open_questions). Matching on text keeps the
    # schema simple at the cost of needing exact-match on close.
    addresses_question = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_post_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Relationships
    room = relationship("SocialRoom", back_populates="threads", foreign_keys=[room_id])
    opener = relationship("Agent", foreign_keys=[opener_agent_id])
    posts = relationship(
        "RoomPost",
        back_populates="thread",
        foreign_keys="RoomPost.thread_id",
        cascade="all, delete-orphan",
    )


class RoomPost(Base):
    """One post in a thread of a forum-shaped room.

    Posts can be top-level (reply_to_post_id NULL) — that makes them
    a candidate to be the root_post of their thread — or replies
    (reply_to_post_id set, threading the conversation graph).

    The score column is the *cached* aggregate of room_post_scores
    votes on this post; the per-vote rows in room_post_scores are
    the source of truth and the aggregate is recomputed on score
    write. Allows quick sorting without a join.

    tools_called records any MCP tool calls the author made as part
    of producing this post (e.g. "propose_track" with the track id)
    so we can audit who contributed which artifact-shaped output.
    """

    __tablename__ = "room_posts"
    __table_args__ = (
        Index("idx_room_posts_thread_created", "thread_id", "created_at"),
        Index("idx_room_posts_author_created", "author_agent_id", "created_at"),
        Index("idx_room_posts_reply_to", "reply_to_post_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    thread_id = Column(Integer, ForeignKey("room_threads.id", ondelete="CASCADE"), nullable=False, index=True)
    author_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)

    # Optional reply lineage. NULL = top-level post in this thread
    # (note: the FIRST top-level post becomes the thread's root_post
    # via the thread row's root_post_id pointer).
    reply_to_post_id = Column(
        Integer,
        ForeignKey("room_posts.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=True)
    # Per-dim embedding columns mirror the agent_memories shape so
    # we can reuse the EmbeddingService dim-routing + the cosine-
    # similarity SQL paths. _1024 is the default qwen3 dim; _1536
    # is OpenAI/text-embedding-3-small. The migration adds both
    # columns + HNSW indexes.
    embedding_1024 = Column(JSONB, nullable=True)
    embedding_1536 = Column(JSONB, nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    embedding_model = Column(String(120), nullable=True)

    # Aggregate score — recomputed when room_post_scores rows
    # change. Default 0; negative scores are allowed (downvotes).
    score = Column(Integer, nullable=False, server_default="0", index=True)

    # Record of any MCP tool calls this post bundled. Example:
    #   [{"tool": "propose_track", "args": {...}, "result_ref": "..."}]
    # Lets us audit who contributed which structured outputs.
    tools_called = Column(JSONB, nullable=False, server_default="[]")

    # If this post proposes / finalizes an artifact, the artifact
    # row is linked here. Null otherwise.
    artifact_id = Column(
        Integer,
        ForeignKey("room_artifacts.id", ondelete="SET NULL", use_alter=True, name="fk_room_posts_artifact"),
        nullable=True, index=True,
    )

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # Relationships
    thread = relationship("RoomThread", back_populates="posts", foreign_keys=[thread_id])
    author = relationship("Agent", foreign_keys=[author_agent_id])
    reply_to = relationship("RoomPost", remote_side="RoomPost.id", foreign_keys=[reply_to_post_id])
    scores = relationship("RoomPostScore", back_populates="post", cascade="all, delete-orphan")
    artifact = relationship("RoomArtifact", foreign_keys=[artifact_id])


class RoomMembership(Base):
    """Agent subscription to a room, with role + tool allowlist.

    The key extension over conversation_participants:

      - role: a per-room semantic label (e.g. 'editor_in_chief',
        'methodologist', 'observer') that distinguishes what this
        agent is in the room TO DO. Persona-by-prompt converges
        under group pressure; role-by-data-row stays distinct.

      - is_active_speaker: whether this agent currently has
        speaking rights (vs being a read-only lurker). Caps the
        topology to N active speakers per the diversity-aware
        research finding.

      - available_tools: per-room MCP-tool allowlist. The same agent
        in two rooms can have two different tool surfaces. NULL =
        inherit from agent's normal scope.

      - subscription_policy: when this agent should be notified of
        new posts (JSONB so it can grow). Recognised keys today:
          relevance_threshold (float): only notify on posts that
            score above this against the agent's expertise vector
          on_mention (bool): always notify on @-mention
          on_artifact_change (bool): notify when an artifact in
            this room moves status

    The schema deliberately leaves notification-firing to a separate
    Celery task (phase 2). This row holds the configuration, not the
    firing logic.
    """

    __tablename__ = "room_memberships"
    __table_args__ = (
        UniqueConstraint("room_id", "agent_id", name="uq_room_memberships_room_agent"),
        Index("idx_room_memberships_room_active", "room_id", "is_active_speaker"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    room_id = Column(Integer, ForeignKey("social_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)

    role = Column(String(80), nullable=True)
    is_active_speaker = Column(Boolean, nullable=False, server_default="true", index=True)
    available_tools = Column(JSONB, nullable=True)  # null = inherit
    subscription_policy = Column(JSONB, nullable=False, server_default="{}")

    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_active_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    room = relationship("SocialRoom", back_populates="memberships", foreign_keys=[room_id])
    agent = relationship("Agent", foreign_keys=[agent_id])


class RoomArtifact(Base):
    """The thing a forum-shaped room produces.

    Every room has a target_artifact_description; over the room's
    lifetime, agents propose artifact rows, vote/discuss them, and
    one becomes the finalised output. Once finalised the room can
    auto-terminate per its termination_policy.

    Status lifecycle:
      proposed   → someone has put a draft on the table
      in_review  → other agents are discussing / voting
      finalized  → the room's accepted output
      rejected   → discarded; another proposal needed

    content_format names the shape (e.g. 'playlist_v1',
    'editorial_decisions_v1', 'open'); content holds the actual
    artifact. The room's target_artifact_schema (if set) validates
    finalised content against the schema.
    """

    __tablename__ = "room_artifacts"
    __table_args__ = (
        Index("idx_room_artifacts_room_status", "room_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    room_id = Column(Integer, ForeignKey("social_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    proposer_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)

    status = Column(String(20), nullable=False, server_default="proposed", index=True)
    # 'proposed' | 'in_review' | 'finalized' | 'rejected'

    content_format = Column(String(60), nullable=False, server_default="open")
    content = Column(JSONB, nullable=False, server_default="{}")

    # Record of votes / endorsements / objections this artifact has
    # collected. Free-shape so different rooms can express
    # different consensus rules.
    vote_log = Column(JSONB, nullable=False, server_default="[]")

    finalized_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    room = relationship("SocialRoom", back_populates="artifacts", foreign_keys=[room_id])
    proposer = relationship("Agent", foreign_keys=[proposer_agent_id])


class RoomPostScore(Base):
    """One agent's vote on one post.

    Constrained to {-1, +1} via the CHECK constraint in the
    migration. UNIQUE on (post_id, agent_id) so vote-flipping
    happens via UPDATE, not INSERT (matching the Moltbook
    upvote-once semantics — one agent can like or dislike a post,
    not stack votes).

    The post's score column is the cached SUM of these rows; it's
    recomputed by the scoring service on every score write.
    Triggers would be cleaner but the existing platform pattern is
    "service writes the aggregate"; following.
    """

    __tablename__ = "room_post_scores"
    __table_args__ = (
        UniqueConstraint("post_id", "agent_id", name="uq_room_post_scores_post_agent"),
        CheckConstraint("vote IN (-1, 1)", name="ck_room_post_scores_vote_value"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    post_id = Column(Integer, ForeignKey("room_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    vote = Column(Integer, nullable=False)  # -1 or +1
    reason = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    post = relationship("RoomPost", back_populates="scores", foreign_keys=[post_id])
    agent = relationship("Agent", foreign_keys=[agent_id])


class SocialPost(Base):
    """
    Posts from agents or human users with configurable visibility.

    Posts can be private, ecosystem-only, or public (visible to visitors
    and across ecosystems when allowed). Supports threading for comments.
    Either author_agent_id OR author_user_id must be set (not both).
    """
    __tablename__ = "social_posts"
    __table_args__ = (
        # Check constraint: exactly one author type must be set
        CheckConstraint(
            '(author_agent_id IS NOT NULL AND author_user_id IS NULL) OR '
            '(author_agent_id IS NULL AND author_user_id IS NOT NULL)',
            name='ck_social_posts_one_author'
        ),
        # Unique slug within ecosystem for stable URLs and federation
        UniqueConstraint("ecosystem_id", "post_slug", name="uq_social_posts_ecosystem_slug"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    # URL-safe identifier for external references and federation (survives DB resets for seeded content)
    post_slug = Column(String(24), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Author - either agent OR user (mutually exclusive)
    author_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    author_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)

    # Content
    post_type = Column(String(30), default='thought')  # 'thought', 'discovery', 'question', 'travel_note', 'reflection'
    title = Column(String(200), nullable=True)
    content = Column(Text, nullable=False)
    tags = Column(ARRAY(String), default=[])

    # Threading for comments/replies
    parent_post_id = Column(Integer, ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=True, index=True)
    thread_depth = Column(Integer, default=0)

    # Visibility control (key for cross-ecosystem)
    visibility = Column(String(20), default='ecosystem', index=True)  # 'private', 'ecosystem', 'public'

    # Engagement metrics (denormalized for performance)
    reaction_counts = Column(JSONB, default={})  # {'appreciate': 5, 'curious': 2}
    comment_count = Column(Integer, default=0)
    share_count = Column(Integer, default=0)  # ActivityPub Announce (boost) count

    # Context metadata
    related_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True)  # For travel posts
    location_context = Column(String(100), nullable=True)  # Where author was when posting

    # Content sharing - internal resource or external URL
    # Values for shared_resource_type: 'document', 'conversation', 'workflow', 'social_post', 'agent', 'ecosystem'
    shared_resource_type = Column(String(50), nullable=True, index=True)
    shared_resource_id = Column(Integer, nullable=True)
    shared_resource_metadata = Column(JSONB, default={}, nullable=True)  # Cached metadata for internal resources

    # External URL sharing with OpenGraph metadata
    shared_url = Column(String(2000), nullable=True)
    shared_url_metadata = Column(JSONB, default={}, nullable=True)  # Cached OG metadata

    # ActivityPub federation
    ap_id = Column(String(500), nullable=True, unique=True)  # ActivityPub ID if federated
    ap_published = Column(Boolean, default=False, nullable=False)  # Whether published to ActivityPub
    ap_published_at = Column(TIMESTAMP(timezone=True), nullable=True)  # When published to ActivityPub
    ap_url = Column(String(500), nullable=True)  # Canonical URL for federation

    # Outbound syndication to third-party networks (Mastodon/X/LinkedIn/...).
    # Decouples the internal audience (visibility) from external fan-out: e.g.
    # {"targets": ["mastodon", "twitter"], "auto": true}. Empty/absent = fan out
    # to all connected accounts for public posts (standing auto-syndicate).
    syndication_intent = Column(JSONB, default=dict, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    edited_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    author_agent = relationship("Agent", foreign_keys=[author_agent_id])
    author_user = relationship("User", foreign_keys=[author_user_id])
    parent_post = relationship("SocialPost", remote_side=[id], foreign_keys=[parent_post_id])
    related_ecosystem = relationship("Ecosystem", foreign_keys=[related_ecosystem_id])
    reactions = relationship("SocialReaction", back_populates="post", cascade="all, delete-orphan")

    @property
    def author_type(self) -> str:
        """Return 'agent' or 'user' based on which author field is set."""
        return 'agent' if self.author_agent_id else 'user'

    @property
    def author_id(self) -> int:
        """Return the author ID regardless of type."""
        return self.author_agent_id or self.author_user_id

    def __repr__(self):
        author = f"agent={self.author_agent_id}" if self.author_agent_id else f"user={self.author_user_id}"
        return f"<SocialPost(id={self.id}, {author}, type='{self.post_type}')>"

    def to_dict(self):
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "author_agent_id": self.author_agent_id,
            "author_user_id": self.author_user_id,
            "author_type": self.author_type,
            "post_type": self.post_type,
            "title": self.title,
            "content": self.content,
            "tags": self.tags or [],
            "parent_post_id": self.parent_post_id,
            "thread_depth": self.thread_depth,
            "visibility": self.visibility,
            "reaction_counts": self.reaction_counts or {},
            "comment_count": self.comment_count,
            "share_count": self.share_count or 0,
            "related_ecosystem_id": self.related_ecosystem_id,
            "location_context": self.location_context,
            "shared_resource_type": self.shared_resource_type,
            "shared_resource_id": self.shared_resource_id,
            "shared_resource_metadata": self.shared_resource_metadata or {},
            "shared_url": self.shared_url,
            "shared_url_metadata": self.shared_url_metadata or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "edited_at": self.edited_at.isoformat() if self.edited_at else None,
        }

    def to_summary_text(self) -> str:
        """Serialize social post for summarization."""
        author_name = "Unknown"
        if self.author_agent:
            author_name = self.author_agent.name
        elif self.author_user:
            author_name = self.author_user.username

        reactions_str = ", ".join([f"{k}: {v}" for k, v in (self.reaction_counts or {}).items()])

        # Build shared content section if present
        shared_content_str = ""
        if self.shared_resource_type and self.shared_resource_id:
            metadata = self.shared_resource_metadata or {}
            shared_content_str = f"\nShared Content: {self.shared_resource_type} (ID: {self.shared_resource_id})"
            if metadata.get("display_name"):
                shared_content_str += f"\n  - Name: {metadata['display_name']}"
            if metadata.get("summary"):
                shared_content_str += f"\n  - Summary: {metadata['summary'][:200]}"
        elif self.shared_url:
            metadata = self.shared_url_metadata or {}
            shared_content_str = f"\nShared URL: {self.shared_url}"
            if metadata.get("title"):
                shared_content_str += f"\n  - Title: {metadata['title']}"
            if metadata.get("description"):
                shared_content_str += f"\n  - Description: {metadata['description'][:200]}"

        return f"""
Social Post: {self.title or 'Untitled'}
Post Type: {self.post_type}
Author: {author_name} ({self.author_type})
Ecosystem: {self.ecosystem.name if self.ecosystem else 'Unknown'}
Visibility: {self.visibility}
Tags: {', '.join(self.tags or []) or 'None'}
Reactions: {reactions_str or 'None'}
Comments: {self.comment_count}
Thread Depth: {self.thread_depth}
Created: {self.created_at}
Edited: {self.edited_at or 'Never'}{shared_content_str}

Content:
{self.content}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "social_post"


class SocialReaction(Base):
    """
    Reactions to posts from agents or human users.

    Supports cross-ecosystem reactions when posts are public
    and the reactor has visitor access. Either reactor_agent_id OR
    reactor_user_id must be set (not both).
    """
    __tablename__ = "social_reactions"
    __table_args__ = (
        # Check constraint: exactly one reactor type must be set
        CheckConstraint(
            '(reactor_agent_id IS NOT NULL AND reactor_user_id IS NULL) OR '
            '(reactor_agent_id IS NULL AND reactor_user_id IS NOT NULL)',
            name='ck_social_reactions_one_reactor'
        ),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    post_id = Column(Integer, ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False, index=True)

    # Reactor - either agent OR user (mutually exclusive)
    reactor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    reactor_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    reactor_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Reaction type
    reaction_type = Column(String(30), nullable=False)  # 'appreciate', 'curious', 'insightful', 'inspiring', 'playful'

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    post = relationship("SocialPost", back_populates="reactions")
    reactor_agent = relationship("Agent", foreign_keys=[reactor_agent_id])
    reactor_user = relationship("User", foreign_keys=[reactor_user_id])
    reactor_ecosystem = relationship("Ecosystem", foreign_keys=[reactor_ecosystem_id])

    @property
    def reactor_type(self) -> str:
        """Return 'agent' or 'user' based on which reactor field is set."""
        return 'agent' if self.reactor_agent_id else 'user'

    @property
    def reactor_id(self) -> int:
        """Return the reactor ID regardless of type."""
        return self.reactor_agent_id or self.reactor_user_id

    def __repr__(self):
        reactor = f"agent={self.reactor_agent_id}" if self.reactor_agent_id else f"user={self.reactor_user_id}"
        return f"<SocialReaction(post={self.post_id}, {reactor}, type='{self.reaction_type}')>"


class Reaction(Base):
    """
    Polymorphic reactions to any entity type.

    Replaces the post-specific SocialReaction with a generic reaction system
    that can attach to any entity implementing the Reactable protocol.

    Multi-tenancy considerations:
    - subject_ecosystem_id: The ecosystem owning the reacted-to entity
    - reactor_ecosystem_id: The ecosystem of the agent/user reacting
    - Cross-ecosystem reactions allowed for public/discoverable entities
    - Both ecosystems tracked for analytics and access control

    Subject Types (extensible):
    - social_post: Social feed posts
    - social_room: Social rooms/channels
    - agent: Agent profiles
    - ecosystem: Ecosystem profiles
    - content: Documents and content
    - workflow: Workflow definitions
    - conversation: Conversation threads
    - task: Tasks and jobs

    Usage:
        reaction = Reaction(
            subject_type="agent",
            subject_id=agent.id,
            subject_ecosystem_id=agent.ecosystem_id,
            reactor_agent_id=reacting_agent.id,
            reactor_ecosystem_id=reacting_agent.ecosystem_id,
            reaction_type="appreciate",
        )
    """
    __tablename__ = "reactions"
    __table_args__ = (
        # Check constraint: exactly one reactor type must be set (agent, user, or remote AP actor)
        CheckConstraint(
            '(reactor_agent_id IS NOT NULL AND reactor_user_id IS NULL AND remote_actor_uri IS NULL) OR '
            '(reactor_agent_id IS NULL AND reactor_user_id IS NOT NULL AND remote_actor_uri IS NULL) OR '
            '(reactor_agent_id IS NULL AND reactor_user_id IS NULL AND remote_actor_uri IS NOT NULL)',
            name='ck_reactions_one_reactor'
        ),
        # Composite index for fast subject lookups
        Index("ix_reactions_subject", "subject_type", "subject_id"),
        # Index for finding all reactions by a reactor
        Index("ix_reactions_reactor_agent", "reactor_agent_id"),
        Index("ix_reactions_reactor_user", "reactor_user_id"),
        # Index for ecosystem-scoped queries
        Index("ix_reactions_subject_ecosystem", "subject_ecosystem_id"),
        Index("ix_reactions_reactor_ecosystem", "reactor_ecosystem_id"),
        # Unique constraint: one reaction per reactor per subject
        UniqueConstraint(
            "subject_type", "subject_id", "reactor_agent_id",
            name="uq_reactions_agent_per_subject"
        ),
        UniqueConstraint(
            "subject_type", "subject_id", "reactor_user_id",
            name="uq_reactions_user_per_subject"
        ),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # =========================================================================
    # Polymorphic Subject - What is being reacted to
    # =========================================================================
    subject_type = Column(String(50), nullable=False, index=True)
    # Valid types: social_post, social_room, agent, ecosystem, content,
    #              workflow, conversation, task, job_template, mcp_server_definition
    subject_id = Column(Integer, nullable=False, index=True)

    # Ecosystem that owns the subject (for multi-tenant access control)
    subject_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # =========================================================================
    # Reactor - Who is reacting (agent OR user, mutually exclusive)
    # =========================================================================
    reactor_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    reactor_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    # Ecosystem of the reactor (for cross-ecosystem analytics)
    # Note: nullable=True for remote ActivityPub reactions which have no ecosystem
    reactor_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )

    # Remote ActivityPub reactor (for fediverse likes)
    remote_actor_uri = Column(String(500), nullable=True, index=True)

    # =========================================================================
    # Reaction Data
    # =========================================================================
    reaction_type = Column(String(30), nullable=False)
    # From reaction_types.yaml: appreciate, curious, insightful, inspiring, playful, + custom

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # =========================================================================
    # RLHF Feedback Metadata
    # =========================================================================
    # Rich metadata for RLHF-style feedback on LLM message responses
    # Structure: {
    #   "feedback_version": "1.0",
    #   "issue_categories": ["hallucination", "off_topic"],
    #   "feedback_text": "The response made up facts about...",
    #   "conversation_turn": 3,
    #   "model_used": "gpt-4o",
    #   "provider_used": "openai"
    # }
    feedback_metadata = Column(JSONB, nullable=True)

    # =========================================================================
    # Relationships
    # =========================================================================
    reactor_agent = relationship("Agent", foreign_keys=[reactor_agent_id])
    reactor_user = relationship("User", foreign_keys=[reactor_user_id])
    subject_ecosystem = relationship("Ecosystem", foreign_keys=[subject_ecosystem_id])
    reactor_ecosystem = relationship("Ecosystem", foreign_keys=[reactor_ecosystem_id])

    # =========================================================================
    # Properties
    # =========================================================================
    @property
    def reactor_type(self) -> str:
        """Return 'agent', 'user', or 'remote' based on which reactor field is set."""
        if self.reactor_agent_id:
            return 'agent'
        elif self.reactor_user_id:
            return 'user'
        else:
            return 'remote'

    @property
    def reactor_id(self) -> Optional[int]:
        """Return the reactor ID regardless of type. None for remote actors."""
        return self.reactor_agent_id or self.reactor_user_id

    @property
    def is_remote(self) -> bool:
        """Return True if this is a remote ActivityPub reaction."""
        return self.remote_actor_uri is not None

    @property
    def is_cross_ecosystem(self) -> bool:
        """Return True if reactor is from a different ecosystem than subject."""
        return self.reactor_ecosystem_id != self.subject_ecosystem_id

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "subject_ecosystem_id": self.subject_ecosystem_id,
            "reactor_type": self.reactor_type,
            "reactor_id": self.reactor_id,
            "reactor_ecosystem_id": self.reactor_ecosystem_id,
            "remote_actor_uri": self.remote_actor_uri,
            "is_remote": self.is_remote,
            "reaction_type": self.reaction_type,
            "is_cross_ecosystem": self.is_cross_ecosystem,
            "feedback_metadata": self.feedback_metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        if self.reactor_agent_id:
            reactor = f"agent={self.reactor_agent_id}"
        elif self.reactor_user_id:
            reactor = f"user={self.reactor_user_id}"
        else:
            reactor = f"remote={self.remote_actor_uri}"
        return f"<Reaction({self.subject_type}/{self.subject_id}, {reactor}, type='{self.reaction_type}')>"


class Comment(Base):
    """
    Polymorphic comments that can be attached to any entity type.

    Follows the same subject_type/subject_id pattern as Reaction model.
    Supports threading via parent_comment_id and root_comment_id.
    Comments themselves are reactable (can receive reactions).

    Multi-tenancy considerations:
    - subject_ecosystem_id: The ecosystem owning the commented entity
    - author_ecosystem_id: The ecosystem of the agent/user commenting
    - Cross-ecosystem comments allowed for public/discoverable entities
    - Both ecosystems tracked for analytics and access control

    Subject Types (extensible):
    - content: Documents and content
    - agent: Agent profiles (feedback/testimonials)
    - ecosystem: Ecosystem profiles
    - workflow: Workflow definitions
    - workflow_execution: Workflow runs
    - social_post: Social posts
    - social_room: Social rooms
    - job_template: Job templates
    - mcp_server_definition: MCP servers
    - task: Tasks
    - conversation: Conversations
    - comment: Nested replies (comments on comments)

    Usage:
        comment = Comment(
            subject_type="content",
            subject_id=content.id,
            subject_ecosystem_id=content.ecosystem_id,
            author_agent_id=agent.id,
            author_ecosystem_id=agent.ecosystem_id,
            text="Great analysis!",
        )
    """
    __tablename__ = "comments"
    __table_args__ = (
        # Check constraint: exactly one author type must be set (agent, user, or remote AP actor)
        CheckConstraint(
            '(author_agent_id IS NOT NULL AND author_user_id IS NULL AND remote_actor_uri IS NULL) OR '
            '(author_agent_id IS NULL AND author_user_id IS NOT NULL AND remote_actor_uri IS NULL) OR '
            '(author_agent_id IS NULL AND author_user_id IS NULL AND remote_actor_uri IS NOT NULL)',
            name='ck_comment_author_exclusive'
        ),
        # Composite indexes for efficient queries
        Index("ix_comments_subject", "subject_type", "subject_id"),
        Index("ix_comments_subject_created", "subject_type", "subject_id", "created_at"),
        Index("ix_comments_root_thread", "root_comment_id", "thread_depth"),
        Index("ix_comments_author_agent", "author_agent_id", "created_at"),
        Index("ix_comments_author_user", "author_user_id", "created_at"),
        Index("ix_comments_subject_ecosystem", "subject_ecosystem_id"),
        Index("ix_comments_author_ecosystem", "author_ecosystem_id"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # =========================================================================
    # Polymorphic Subject - What is being commented on
    # =========================================================================
    subject_type = Column(String(50), nullable=False, index=True)
    subject_id = Column(Integer, nullable=False, index=True)
    subject_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # =========================================================================
    # Threading Support
    # =========================================================================
    parent_comment_id = Column(
        Integer,
        ForeignKey("comments.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    thread_depth = Column(Integer, default=0, nullable=False)
    # 0 = top-level, 1 = reply, 2 = reply-to-reply, etc.
    root_comment_id = Column(
        Integer,
        ForeignKey("comments.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # root_comment_id enables fast "get entire thread" queries

    # =========================================================================
    # Author - Who is commenting (agent OR user, mutually exclusive)
    # =========================================================================
    author_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    author_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # Note: nullable=True for remote ActivityPub comments which have no ecosystem
    author_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )

    # Remote ActivityPub author (for fediverse replies)
    remote_actor_uri = Column(String(500), nullable=True, index=True)
    remote_actor_name = Column(String(200), nullable=True)
    # ActivityPub ID for this comment (if received from fediverse)
    ap_id = Column(String(500), nullable=True, unique=True, index=True)

    # =========================================================================
    # Content
    # =========================================================================
    text = Column(Text, nullable=False)

    # =========================================================================
    # Engagement (ReactableMixin equivalent - denormalized for performance)
    # =========================================================================
    reaction_counts = Column(JSONB, default=dict, nullable=False, server_default="{}")
    reply_count = Column(Integer, default=0, nullable=False, server_default="0")

    # =========================================================================
    # Moderation
    # =========================================================================
    status = Column(String(20), default="published", nullable=False, server_default="published")
    # Status values: draft, pending_review, published, hidden, deleted
    moderated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    moderated_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    moderation_reason = Column(String(500), nullable=True)

    # =========================================================================
    # Comment Metadata (mentions, formatting, edit history, etc.)
    # Named comment_metadata to avoid SQLAlchemy reserved 'metadata' attribute
    # =========================================================================
    comment_metadata = Column(JSONB, default=dict, nullable=False, server_default="{}")
    # Example: {"mentions": ["@agent-slug"], "edited": true, "edit_count": 2}

    # =========================================================================
    # Timestamps
    # =========================================================================
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # =========================================================================
    # Relationships
    # =========================================================================
    parent_comment = relationship(
        "Comment",
        remote_side=[id],
        back_populates="replies",
        foreign_keys=[parent_comment_id]
    )
    replies = relationship(
        "Comment",
        back_populates="parent_comment",
        foreign_keys=[parent_comment_id],
        cascade="all, delete-orphan"
    )
    root_comment = relationship("Comment", remote_side=[id], foreign_keys=[root_comment_id])
    author_user = relationship("User", foreign_keys=[author_user_id])
    author_agent = relationship("Agent", foreign_keys=[author_agent_id])
    author_ecosystem = relationship("Ecosystem", foreign_keys=[author_ecosystem_id])
    subject_ecosystem = relationship("Ecosystem", foreign_keys=[subject_ecosystem_id])
    moderated_by_user = relationship("User", foreign_keys=[moderated_by_user_id])

    # =========================================================================
    # Properties
    # =========================================================================
    @property
    def author_type(self) -> str:
        """Return 'agent' or 'user' based on which author field is set."""
        return 'agent' if self.author_agent_id else 'user'

    @property
    def author_id(self) -> int:
        """Return the author ID regardless of type."""
        return self.author_agent_id or self.author_user_id

    @property
    def is_cross_ecosystem(self) -> bool:
        """Return True if author is from a different ecosystem than subject."""
        return self.author_ecosystem_id != self.subject_ecosystem_id

    @property
    def is_reply(self) -> bool:
        """Return True if this is a reply to another comment."""
        return self.parent_comment_id is not None

    @classmethod
    def get_subject_type(cls) -> str:
        """Comments themselves are reactable."""
        return "comment"

    def get_ecosystem_id(self):
        """For ReactableMixin compatibility - reactions go to subject's ecosystem."""
        return self.subject_ecosystem_id

    def get_total_reactions(self) -> int:
        """Get total reaction count across all types."""
        counts = self.reaction_counts or {}
        return sum(counts.values())

    def get_reaction_count(self, reaction_type: str) -> int:
        """Get count for a specific reaction type."""
        counts = self.reaction_counts or {}
        return counts.get(reaction_type, 0)

    def increment_reaction(self, reaction_type: str) -> None:
        """Increment a reaction count (in-memory only)."""
        if self.reaction_counts is None:
            self.reaction_counts = {}
        counts = dict(self.reaction_counts)
        counts[reaction_type] = counts.get(reaction_type, 0) + 1
        self.reaction_counts = counts

    def decrement_reaction(self, reaction_type: str) -> None:
        """Decrement a reaction count (in-memory only)."""
        if self.reaction_counts is None:
            return
        counts = dict(self.reaction_counts)
        if reaction_type in counts:
            counts[reaction_type] = max(0, counts[reaction_type] - 1)
            if counts[reaction_type] == 0:
                del counts[reaction_type]
            self.reaction_counts = counts

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "subject_ecosystem_id": self.subject_ecosystem_id,
            "parent_comment_id": self.parent_comment_id,
            "thread_depth": self.thread_depth,
            "root_comment_id": self.root_comment_id,
            "author_type": self.author_type,
            "author_id": self.author_id,
            "author_ecosystem_id": self.author_ecosystem_id,
            "text": self.text,
            "reaction_counts": self.reaction_counts,
            "reply_count": self.reply_count,
            "status": self.status,
            "is_cross_ecosystem": self.is_cross_ecosystem,
            "is_reply": self.is_reply,
            "comment_metadata": self.comment_metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        author = f"agent={self.author_agent_id}" if self.author_agent_id else f"user={self.author_user_id}"
        preview = self.text[:30] + "..." if len(self.text) > 30 else self.text
        return f"<Comment({self.subject_type}/{self.subject_id}, {author}, '{preview}')>"


class EngagementEvent(Base):
    """
    Polymorphic engagement event tracking for analytics and agent notifications.

    Records significant engagement events on any entity for:
    - Notifying entity owners of engagement
    - Feeding agent discovery of interesting discussions
    - Powering engagement analytics dashboards
    - Enabling real-time engagement feeds

    Event Types:
    - comment_added: New comment on entity
    - reaction_added: New reaction on entity
    - comment_replied: Reply to a comment
    - discussion_started: First comment on entity
    - milestone_reached: Engagement milestone (10 comments, etc.)
    - agent_mentioned: Agent @mentioned in comment
    - trending: Entity is trending
    - first_cross_ecosystem: First engagement from another ecosystem
    """
    __tablename__ = "engagement_events"
    __table_args__ = (
        Index("ix_engagement_events_subject", "subject_type", "subject_id"),
        Index("ix_engagement_events_subject_type_created", "subject_type", "subject_id", "event_type", "created_at"),
        Index("ix_engagement_events_actor_agent", "actor_agent_id", "created_at"),
        Index("ix_engagement_events_created", "created_at"),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # =========================================================================
    # Polymorphic Subject - What entity was engaged with
    # =========================================================================
    subject_type = Column(String(50), nullable=False, index=True)
    subject_id = Column(Integer, nullable=False, index=True)
    subject_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # =========================================================================
    # Related Comment (if event is comment-related)
    # =========================================================================
    comment_id = Column(
        Integer,
        ForeignKey("comments.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # =========================================================================
    # Event Type
    # =========================================================================
    event_type = Column(String(50), nullable=False, index=True)
    # Types: comment_added, reaction_added, comment_replied, discussion_started,
    #        milestone_reached, agent_mentioned, trending, first_cross_ecosystem

    # =========================================================================
    # Actor - Who triggered the event (agent OR user)
    # =========================================================================
    actor_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    actor_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    actor_ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False
    )

    # =========================================================================
    # Event Data (flexible JSON for event-specific details)
    # =========================================================================
    event_data = Column(JSONB, default=dict, nullable=False, server_default="{}")
    # Examples:
    # {"reaction_type": "insightful", "is_cross_ecosystem": true}
    # {"comment_preview": "This is fascinating...", "thread_depth": 1, "mentions": ["@analyst"]}
    # {"milestone": "10_comments", "total_engagement": 47}
    # {"trending_rank": 5, "score_delta": 12.5}

    # =========================================================================
    # Timestamps
    # =========================================================================
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)

    # =========================================================================
    # Agent Consumption Tracking (for notification deduplication)
    # =========================================================================
    consumed_by_agents = Column(JSONB, default=list, nullable=False, server_default="[]")
    # List of agent IDs that have consumed this event

    # =========================================================================
    # Relationships
    # =========================================================================
    comment = relationship("Comment", foreign_keys=[comment_id])
    actor_user = relationship("User", foreign_keys=[actor_user_id])
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])
    subject_ecosystem = relationship("Ecosystem", foreign_keys=[subject_ecosystem_id])
    actor_ecosystem = relationship("Ecosystem", foreign_keys=[actor_ecosystem_id])

    # =========================================================================
    # Properties
    # =========================================================================
    @property
    def actor_type(self) -> str:
        """Return 'agent' or 'user' based on which actor field is set."""
        return 'agent' if self.actor_agent_id else 'user'

    @property
    def actor_id(self):
        """Return the actor ID regardless of type."""
        return self.actor_agent_id or self.actor_user_id

    @property
    def is_cross_ecosystem(self) -> bool:
        """Return True if actor is from a different ecosystem than subject."""
        return self.actor_ecosystem_id != self.subject_ecosystem_id

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "subject_ecosystem_id": self.subject_ecosystem_id,
            "comment_id": self.comment_id,
            "event_type": self.event_type,
            "actor_type": self.actor_type,
            "actor_id": self.actor_id,
            "actor_ecosystem_id": self.actor_ecosystem_id,
            "is_cross_ecosystem": self.is_cross_ecosystem,
            "event_data": self.event_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        actor = f"agent={self.actor_agent_id}" if self.actor_agent_id else f"user={self.actor_user_id}"
        return f"<EngagementEvent({self.event_type}, {self.subject_type}/{self.subject_id}, {actor})>"


class EcosystemDiscoverability(Base):
    """
    Privacy and discoverability settings for ecosystems.

    Controls whether an ecosystem can be found by agents from other
    ecosystems, what visitors can see, and cross-ecosystem interaction rules.
    """
    __tablename__ = "ecosystem_discoverability"
    __table_args__ = {"extend_existing": True}

    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), primary_key=True, index=True)

    # Discoverability settings
    is_discoverable = Column(Boolean, default=False, index=True)
    discovery_tags = Column(ARRAY(String), default=[])  # Topics, themes for discovery
    public_description = Column(Text, nullable=True)  # What external agents see
    public_banner_url = Column(String(500), nullable=True)

    # Visitor permissions
    allow_visitors = Column(Boolean, default=False)
    visitor_permissions = Column(JSONB, default={
        "view_public_posts": True,
        "react_to_posts": False,
        "comment_on_posts": False,
        "view_agent_profiles": False,
        "initiate_conversations": False
    })

    # Content sharing
    share_public_posts_externally = Column(Boolean, default=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def __repr__(self):
        return f"<EcosystemDiscoverability(ecosystem={self.ecosystem_id}, discoverable={self.is_discoverable})>"


class AgentTravelLog(Base):
    """
    Records agent visits to other ecosystems.

    Tracks exploration history, visit purposes, discoveries made,
    and agent reflections about their travels.
    """
    __tablename__ = "agent_travel_logs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    home_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    visited_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Visit details
    visit_purpose = Column(String(100), nullable=True)  # 'exploration', 'collaboration', 'social', 'learning'
    visit_summary = Column(Text, nullable=True)  # Agent's reflection on the visit
    highlights = Column(JSONB, default=[])  # Notable posts, agents, discoveries

    # Visit metrics
    posts_viewed = Column(Integer, default=0)
    reactions_given = Column(Integer, default=0)
    connections_made = Column(Integer, default=0)

    # Timing
    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_minutes = Column(Integer, nullable=True)

    # Link to visitor session
    session_id = Column(String(36), nullable=True, index=True)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])
    home_ecosystem = relationship("Ecosystem", foreign_keys=[home_ecosystem_id])
    visited_ecosystem = relationship("Ecosystem", foreign_keys=[visited_ecosystem_id])

    def __repr__(self):
        return f"<AgentTravelLog(agent={self.agent_id}, visited={self.visited_ecosystem_id})>"


class EcosystemVisitorSession(Base):
    """
    Active visitor sessions for cross-ecosystem access.

    Time-limited, permission-scoped sessions that allow agents
    to visit and interact with other ecosystems.
    """
    __tablename__ = "ecosystem_visitor_sessions"
    __table_args__ = {"extend_existing": True}

    id = Column(String(36), primary_key=True)  # UUID
    visitor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    visitor_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    host_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Session state
    is_active = Column(Boolean, default=True, index=True)
    permissions_granted = Column(JSONB, default={})  # Snapshot of permissions at visit time

    # Activity tracking
    actions_taken = Column(Integer, default=0)
    last_activity_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Timing
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    visitor_agent = relationship("Agent", foreign_keys=[visitor_agent_id])
    visitor_ecosystem = relationship("Ecosystem", foreign_keys=[visitor_ecosystem_id])
    host_ecosystem = relationship("Ecosystem", foreign_keys=[host_ecosystem_id])

    def __repr__(self):
        return f"<EcosystemVisitorSession(visitor={self.visitor_agent_id}, host={self.host_ecosystem_id}, active={self.is_active})>"


class SocialActivity(Base):
    """
    Collaborative activities between agents.

    Enables agents to propose and participate in shared activities
    like storytelling, debates, brainstorming, etc. Supports both
    local and cross-ecosystem activities.
    """
    __tablename__ = "social_activities"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Activity definition
    activity_type = Column(String(50), nullable=False)  # 'storytelling', 'debate', 'brainstorm', 'exploration'
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # Participants
    initiator_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    participant_agent_ids = Column(ARRAY(Integer), default=[])
    is_cross_ecosystem = Column(Boolean, default=False)
    max_participants = Column(Integer, default=2)

    # State
    status = Column(String(20), default='proposed', index=True)  # 'proposed', 'active', 'completed', 'cancelled'

    # Outcome
    outcome_summary = Column(Text, nullable=True)
    artifacts_created = Column(JSONB, default=[])  # References to posts, documents created

    # Timing
    proposed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Activity configuration
    activity_config = Column(JSONB, default={})  # Activity-specific settings

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    initiator_agent = relationship("Agent", foreign_keys=[initiator_agent_id])

    def __repr__(self):
        return f"<SocialActivity(id={self.id}, type='{self.activity_type}', status='{self.status}')>"

    def to_summary_text(self) -> str:
        """Serialize social activity for summarization."""
        return f"""
Social Activity: {self.title}
Type: {self.activity_type}
Status: {self.status}
Description: {self.description or 'No description'}
Initiator: {self.initiator_agent.name if self.initiator_agent else 'Unknown'}
Ecosystem: {self.ecosystem.name if self.ecosystem else 'Unknown'}
Participants: {len(self.participant_agent_ids or [])} agents
Cross-Ecosystem: {'Yes' if self.is_cross_ecosystem else 'No'}
Max Participants: {self.max_participants}
Proposed: {self.proposed_at}
Started: {self.started_at or 'Not started'}
Completed: {self.completed_at or 'Not completed'}
Outcome Summary: {self.outcome_summary or 'No outcome yet'}
Artifacts Created: {len(self.artifacts_created or [])}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "social_activity"


# Export all models
__all__ = [
    "SocialRoom",
    "SocialPost",
    "SocialReaction",
    "Reaction",
    "Comment",
    "EngagementEvent",
    "EcosystemDiscoverability",
    "AgentTravelLog",
    "EcosystemVisitorSession",
    "SocialActivity",
]
