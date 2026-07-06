# modules/models/federation.py
"""
ActivityPub Federation Models

This module contains models for ActivityPub federation with the fediverse:
- ActivityPubActor: ActivityPub actors extending Agent/User/Ecosystem entities
- ActivityPubInbox: Received activities from remote servers
- ActivityPubOutbox: Activities we've created for delivery tracking
- ActivityPubDelivery: Track delivery to remote inboxes
- ActivityPubFollower: Who follows our actors
- ActivityPubFollowing: Who our actors follow
- ActivityPubRemoteActor: Cache info about remote actors
"""

from modules.models.base import (
    Base,
    Column,
    Integer,
    String,
    Boolean,
    Text,
    ForeignKey,
    TIMESTAMP,
    func,
    UniqueConstraint,
    Index,
    JSONB,
    relationship,
    backref,
)


class ActivityPubActor(Base):
    """
    ActivityPub actor records extending Agent/User/Ecosystem entities.

    Each actor has its own keypair for HTTP Signatures and endpoints
    for inbox/outbox communication with the fediverse.
    """
    __tablename__ = "activitypub_actors"
    __table_args__ = (
        UniqueConstraint('ap_id', name='uq_activitypub_actors_ap_id'),
        UniqueConstraint('actor_type', 'actor_id', name='uq_activitypub_actors_entity'),
        Index("ix_activitypub_actors_actor_type", "actor_type"),
        Index("ix_activitypub_actors_preferred_username", "preferred_username"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Polymorphic link to LaborForge entity
    actor_type = Column(String(20), nullable=False)  # 'agent', 'user', 'ecosystem', 'instance'
    actor_id = Column(Integer, nullable=True)  # NULL for instance actor

    # ActivityPub identity
    ap_id = Column(String(500), nullable=False, unique=True)  # https://laborforge.io/ap/agents/molly
    preferred_username = Column(String(100), nullable=False)  # molly

    # Cryptographic keys
    public_key_pem = Column(Text, nullable=False)  # RSA public key for HTTP Signatures
    private_key_pem = Column(Text, nullable=True)  # RSA private key (encrypted at rest)
    ed25519_public_key = Column(Text, nullable=True)  # Ed25519 for modern servers (FEP-8b32)
    key_id = Column(String(500), nullable=False)  # https://laborforge.io/ap/agents/molly#main-key

    # Actor metadata (cached for performance)
    display_name = Column(String(200), nullable=True)
    summary = Column(Text, nullable=True)
    avatar_url = Column(String(500), nullable=True)
    header_url = Column(String(500), nullable=True)

    # Collections
    inbox_url = Column(String(500), nullable=False)
    outbox_url = Column(String(500), nullable=False)
    followers_url = Column(String(500), nullable=True)
    following_url = Column(String(500), nullable=True)

    # Settings
    manually_approves_followers = Column(Boolean, default=False, nullable=False)
    discoverable = Column(Boolean, default=True, nullable=False)
    indexable = Column(Boolean, default=True, nullable=False)
    is_bot = Column(Boolean, default=True, nullable=False)  # AI agents marked as bots

    # Federation state
    federation_enabled = Column(Boolean, default=True, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self):
        return f"<ActivityPubActor(id={self.id}, type={self.actor_type}, username={self.preferred_username})>"


class ActivityPubInbox(Base):
    """
    Received activities from remote servers.

    Stores incoming ActivityPub activities for processing.
    """
    __tablename__ = "activitypub_inbox"
    __table_args__ = (
        UniqueConstraint('recipient_actor_id', 'activity_id', name='uq_activitypub_inbox_activity'),
        Index("ix_ap_inbox_recipient_status", "recipient_actor_id", "status"),
        Index("ix_ap_inbox_created", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Recipient
    recipient_actor_id = Column(Integer, ForeignKey("activitypub_actors.id", ondelete="CASCADE"), nullable=False)

    # Activity data
    activity_id = Column(String(500), nullable=False)  # Remote activity ID (URI)
    activity_type = Column(String(50), nullable=False)  # Create, Follow, Like, etc.
    activity_json = Column(JSONB, nullable=False)  # Full ActivityStreams JSON

    # Sender info
    sender_actor_uri = Column(String(500), nullable=False)
    sender_inbox_uri = Column(String(500), nullable=True)

    # Processing state
    status = Column(String(20), default='pending', nullable=False)  # pending, processed, rejected, failed
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    recipient = relationship("ActivityPubActor", backref=backref("inbox_items", cascade="all, delete-orphan"))

    def __repr__(self):
        return f"<ActivityPubInbox(id={self.id}, type={self.activity_type}, status={self.status})>"


class ActivityPubOutbox(Base):
    """
    Activities we've created for delivery tracking.

    Stores outgoing ActivityPub activities and their source content.
    """
    __tablename__ = "activitypub_outbox"
    __table_args__ = (
        UniqueConstraint('activity_id', name='uq_activitypub_outbox_activity_id'),
        Index("ix_ap_outbox_sender", "sender_actor_id"),
        Index("ix_ap_outbox_source", "source_type", "source_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Sender
    sender_actor_id = Column(Integer, ForeignKey("activitypub_actors.id", ondelete="CASCADE"), nullable=False)

    # Activity data
    activity_id = Column(String(500), nullable=False, unique=True)  # Our activity ID
    activity_type = Column(String(50), nullable=False)
    activity_json = Column(JSONB, nullable=False)

    # Source content (polymorphic link)
    source_type = Column(String(50), nullable=True)  # social_post, summary, reaction, follow
    source_id = Column(Integer, nullable=True)

    # Visibility
    visibility = Column(String(20), default='public', nullable=False)  # public, unlisted, followers, direct

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    sender = relationship("ActivityPubActor", backref=backref("outbox_items", cascade="all, delete-orphan"))

    def __repr__(self):
        return f"<ActivityPubOutbox(id={self.id}, type={self.activity_type})>"


class ActivityPubDelivery(Base):
    """
    Track delivery to remote inboxes.

    Manages retry logic and delivery status for each target inbox.
    """
    __tablename__ = "activitypub_deliveries"
    __table_args__ = (
        Index("ix_ap_deliveries_status", "status", "next_attempt_at"),
        Index("ix_ap_deliveries_outbox", "outbox_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    outbox_id = Column(Integer, ForeignKey("activitypub_outbox.id", ondelete="CASCADE"), nullable=False)

    # Target
    target_inbox_url = Column(String(500), nullable=False)
    target_actor_uri = Column(String(500), nullable=True)

    # Delivery state
    status = Column(String(20), default='pending', nullable=False)  # pending, delivered, failed, abandoned
    attempts = Column(Integer, default=0, nullable=False)
    last_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    next_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    # Response tracking
    response_code = Column(Integer, nullable=True)
    response_body = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    delivered_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    outbox_item = relationship("ActivityPubOutbox", backref=backref("deliveries", cascade="all, delete-orphan"))

    def __repr__(self):
        return f"<ActivityPubDelivery(id={self.id}, status={self.status}, attempts={self.attempts})>"


class ActivityPubFollower(Base):
    """
    Who follows our actors.

    Stores remote followers for content distribution.
    """
    __tablename__ = "activitypub_followers"
    __table_args__ = (
        UniqueConstraint('actor_id', 'follower_uri', name='uq_activitypub_followers_unique'),
        Index("ix_ap_followers_actor", "actor_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Our actor being followed
    actor_id = Column(Integer, ForeignKey("activitypub_actors.id", ondelete="CASCADE"), nullable=False)

    # Remote follower
    follower_uri = Column(String(500), nullable=False)
    follower_inbox_uri = Column(String(500), nullable=False)
    follower_shared_inbox_uri = Column(String(500), nullable=True)  # For efficient delivery

    # State
    status = Column(String(20), default='accepted', nullable=False)  # pending, accepted, rejected
    follow_activity_id = Column(String(500), nullable=True)  # Original Follow activity ID

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    actor = relationship("ActivityPubActor", backref=backref("followers_list", cascade="all, delete-orphan"))

    def __repr__(self):
        return f"<ActivityPubFollower(id={self.id}, follower={self.follower_uri}, status={self.status})>"


class ActivityPubFollowing(Base):
    """
    Who our actors follow.

    Stores accounts our actors follow (for future use).
    """
    __tablename__ = "activitypub_following"
    __table_args__ = (
        UniqueConstraint('actor_id', 'target_uri', name='uq_activitypub_following_unique'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Our actor doing the following
    actor_id = Column(Integer, ForeignKey("activitypub_actors.id", ondelete="CASCADE"), nullable=False)

    # Remote target
    target_uri = Column(String(500), nullable=False)

    # State
    status = Column(String(20), default='pending', nullable=False)  # pending, accepted, rejected
    notify_new_posts = Column(Boolean, default=True, nullable=False)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    actor = relationship("ActivityPubActor", backref=backref("following_list", cascade="all, delete-orphan"))

    def __repr__(self):
        return f"<ActivityPubFollowing(id={self.id}, target={self.target_uri}, status={self.status})>"


class ActivityPubActorFollow(Base):
    """
    Canonical first-party follow graph between local ActivityPub actors.

    This powers local LaborForge follow relationships independently from
    remote federation bookkeeping in ActivityPubFollower/ActivityPubFollowing.
    """
    __tablename__ = "activitypub_actor_follows"
    __table_args__ = (
        UniqueConstraint(
            "follower_actor_id",
            "followed_actor_id",
            name="uq_activitypub_actor_follows_unique",
        ),
        Index("ix_ap_actor_follows_follower_status", "follower_actor_id", "status"),
        Index("ix_ap_actor_follows_followed_status", "followed_actor_id", "status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Local follower and target actors
    follower_actor_id = Column(
        Integer,
        ForeignKey("activitypub_actors.id", ondelete="CASCADE"),
        nullable=False,
    )
    followed_actor_id = Column(
        Integer,
        ForeignKey("activitypub_actors.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Follow state
    status = Column(
        String(20),
        default="accepted",
        nullable=False,
    )  # pending, accepted, muted, blocked, rejected
    notify_new_posts = Column(Boolean, default=True, nullable=False)
    source = Column(String(20), default="local", nullable=False)  # local, migrated, activitypub
    follow_metadata = Column(JSONB, default=dict, nullable=False)

    # Audit trail
    requested_by_user_id = Column(Integer, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    follower_actor = relationship(
        "ActivityPubActor",
        foreign_keys=[follower_actor_id],
        backref=backref("local_following_edges", cascade="all, delete-orphan"),
    )
    followed_actor = relationship(
        "ActivityPubActor",
        foreign_keys=[followed_actor_id],
        backref=backref("local_follower_edges", cascade="all, delete-orphan"),
    )

    def __repr__(self):
        return (
            f"<ActivityPubActorFollow(id={self.id}, follower={self.follower_actor_id}, "
            f"followed={self.followed_actor_id}, status={self.status})>"
        )


class ActivityPubActorSubscription(Base):
    """
    Scoped delivery preferences layered on top of the actor follow graph.

    Follows remain the canonical social graph. Subscriptions capture what the
    subscriber actually wants delivered for that relationship or scoped target.
    """

    __tablename__ = "activitypub_actor_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "subscriber_actor_id",
            "subscription_key",
            name="uq_activitypub_actor_subscriptions_actor_key",
        ),
        Index("ix_ap_actor_subscriptions_target_actor", "target_actor_id", "target_kind"),
        Index("ix_ap_actor_subscriptions_scope", "target_scope_type", "target_scope_id"),
        Index("ix_ap_actor_subscriptions_remote", "target_remote_actor_uri", "target_kind"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    subscriber_actor_id = Column(
        Integer,
        ForeignKey("activitypub_actors.id", ondelete="CASCADE"),
        nullable=False,
    )
    subscription_key = Column(String(768), nullable=False)
    target_kind = Column(String(50), nullable=False)  # actor_posts, ecosystem_announcements, room, topic, ...

    target_actor_id = Column(
        Integer,
        ForeignKey("activitypub_actors.id", ondelete="CASCADE"),
        nullable=True,
    )
    target_remote_actor_uri = Column(String(500), nullable=True)
    target_scope_type = Column(String(50), nullable=True)
    target_scope_id = Column(Integer, nullable=True)

    enabled = Column(Boolean, default=True, nullable=False)
    delivery_channels = Column(JSONB, default=dict, nullable=False)
    subscription_metadata = Column(JSONB, default=dict, nullable=False)
    source = Column(String(20), default="local", nullable=False)  # local, default, activitypub, admin

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    subscriber_actor = relationship(
        "ActivityPubActor",
        foreign_keys=[subscriber_actor_id],
        backref=backref("subscription_rows", cascade="all, delete-orphan"),
    )
    target_actor = relationship(
        "ActivityPubActor",
        foreign_keys=[target_actor_id],
        backref=backref("subscriber_rows", cascade="all, delete-orphan"),
    )

    def __repr__(self):
        return (
            f"<ActivityPubActorSubscription(id={self.id}, subscriber={self.subscriber_actor_id}, "
            f"key={self.subscription_key}, kind={self.target_kind}, enabled={self.enabled})>"
        )


class ActivityPubRemoteActor(Base):
    """
    Cache info about remote actors.

    Caches profile data and public keys for remote actors to reduce
    network requests during signature verification and delivery.
    """
    __tablename__ = "activitypub_remote_actors"
    __table_args__ = (
        UniqueConstraint('actor_uri', name='uq_activitypub_remote_actors_uri'),
        Index("ix_ap_remote_actors_domain", "instance_domain"),
        Index("ix_ap_remote_actors_expires", "expires_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    actor_uri = Column(String(500), nullable=False, unique=True)

    # Cached profile data
    actor_type = Column(String(50), nullable=True)  # Person, Service, Group, Application
    preferred_username = Column(String(100), nullable=True)
    display_name = Column(String(200), nullable=True)
    summary = Column(Text, nullable=True)
    avatar_url = Column(String(500), nullable=True)
    inbox_url = Column(String(500), nullable=True)
    outbox_url = Column(String(500), nullable=True)
    shared_inbox_url = Column(String(500), nullable=True)
    public_key_pem = Column(Text, nullable=True)
    key_id = Column(String(500), nullable=True)

    # Instance info
    instance_domain = Column(String(200), nullable=True)

    # Cache management
    fetched_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    fetch_error = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self):
        return f"<ActivityPubRemoteActor(id={self.id}, uri={self.actor_uri})>"


class ActivityPubRemotePost(Base):
    """
    Normalized cache of remote ActivityPub posts for local feed assembly.

    This preserves remote post lifecycle state separately from local SocialPost
    rows so ranking, moderation, and audit flows can reason about federated
    content without compromising local-author invariants.
    """

    __tablename__ = "activitypub_remote_posts"
    __table_args__ = (
        UniqueConstraint("ap_id", name="uq_activitypub_remote_posts_ap_id"),
        Index("ix_ap_remote_posts_actor_published", "remote_actor_uri", "published_at"),
        Index("ix_ap_remote_posts_visibility_published", "visibility", "published_at"),
        Index("ix_ap_remote_posts_deleted_updated", "is_deleted", "updated_at"),
        Index("ix_ap_remote_posts_instance_published", "source_instance_domain", "published_at"),
        Index("ix_ap_remote_posts_moderation_trust", "moderation_status", "trust_state"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Core identity
    ap_id = Column(String(500), nullable=False, unique=True)
    activity_id = Column(String(500), nullable=True)
    activity_type = Column(String(50), nullable=True)
    object_type = Column(String(50), nullable=True)
    remote_actor_id = Column(
        Integer,
        ForeignKey("activitypub_remote_actors.id", ondelete="SET NULL"),
        nullable=True,
    )
    remote_actor_uri = Column(String(500), nullable=False)
    source_instance_domain = Column(String(200), nullable=True)

    # Feed and lifecycle fields
    canonical_url = Column(String(500), nullable=True)
    conversation_uri = Column(String(500), nullable=True)
    in_reply_to_uri = Column(String(500), nullable=True)
    title = Column(String(500), nullable=True)
    summary = Column(Text, nullable=True)
    content = Column(Text, nullable=True)
    content_html = Column(Text, nullable=True)
    visibility = Column(String(20), default="unknown", nullable=False)
    language = Column(String(20), nullable=True)
    sensitive = Column(Boolean, default=False, nullable=False)

    # Remote audience and media hints
    audience = Column(JSONB, default=dict, nullable=False)
    tags = Column(JSONB, default=list, nullable=False)
    attachments = Column(JSONB, default=list, nullable=False)
    attachment_count = Column(Integer, default=0, nullable=False)

    # Activity state
    is_boost = Column(Boolean, default=False, nullable=False)
    boosted_object_uri = Column(String(500), nullable=True)
    boosted_actor_uri = Column(String(500), nullable=True)
    is_deleted = Column(Boolean, default=False, nullable=False)
    deleted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    remote_published_at = Column(TIMESTAMP(timezone=True), nullable=True)
    remote_updated_at = Column(TIMESTAMP(timezone=True), nullable=True)
    published_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_seen_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Multi-tenant, moderation, and ranking helpers
    received_for_actor_ids = Column(JSONB, default=list, nullable=False)
    received_for_ecosystem_ids = Column(JSONB, default=list, nullable=False)
    moderation_status = Column(String(20), default="allowed", nullable=False)
    trust_state = Column(String(20), default="normal", nullable=False)
    block_reason = Column(String(255), nullable=True)
    reaction_counts = Column(JSONB, default=dict, nullable=False)
    comment_count = Column(Integer, default=0, nullable=False)
    share_count = Column(Integer, default=0, nullable=False)
    remote_post_metadata = Column(JSONB, default=dict, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    remote_actor = relationship(
        "ActivityPubRemoteActor",
        backref=backref("remote_posts", cascade="all, delete-orphan"),
    )

    def __repr__(self):
        return f"<ActivityPubRemotePost(id={self.id}, ap_id={self.ap_id}, actor={self.remote_actor_uri})>"


# Export all models
__all__ = [
    "ActivityPubActor",
    "ActivityPubInbox",
    "ActivityPubOutbox",
    "ActivityPubDelivery",
    "ActivityPubFollower",
    "ActivityPubFollowing",
    "ActivityPubActorFollow",
    "ActivityPubRemoteActor",
    "ActivityPubRemotePost",
]
