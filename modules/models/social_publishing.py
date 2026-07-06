# modules/models/social_publishing.py
"""Outbound social-publishing (syndication) models.

- ``SocialPublishingAccount``: a per-ecosystem / per-agent connected external
  social account (Mastodon / X / LinkedIn / ...). A mirror of
  ``CommunicationProvider`` (chat), scoped to broadcast publishing. Supports
  both ecosystem-level (one brand account per tenant) and agent-level
  (``agent_id`` set) identities via the nullable ``agent_id``.
- ``SocialSyndication``: a per-(post, account) delivery/status ledger — the
  generalization of ``SocialPost.ap_published`` (a single boolean, fediverse-
  only) into a per-network status row with retry state.
"""
from __future__ import annotations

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
)


class SocialPublishingAccount(Base):
    """A connected external social account used for outbound syndication."""

    __tablename__ = "social_publishing_accounts"
    __table_args__ = (
        Index("ix_social_pub_acct_eco_provider", "ecosystem_id", "provider_name"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # null = ecosystem-level (shared brand account); set = agent-scoped identity.
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)

    provider_name = Column(String(40), nullable=False)  # 'mastodon', 'twitter', ...
    display_name = Column(String(200), nullable=True)  # e.g. '@laborforge@mastodon.social'
    # Non-secret config: {instance_url, handle, page_id, ...}. The token itself
    # lives in the encrypted UnifiedCredentialService store under
    # credential_key_prefix — never in this JSONB blob.
    provider_config = Column(JSONB, nullable=False, default=dict)

    is_default = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # OAuth networks (X / LinkedIn / Meta): needs_auth | connected | expired | revoked
    oauth_status = Column(String(30), default="needs_auth", nullable=False)
    oauth_scopes = Column(JSONB, default=list, nullable=False)
    # Token / app-password networks (Mastodon / Bluesky): unverified | verified | failed
    verification_status = Column(String(30), default="unverified", nullable=False)

    capabilities = Column(JSONB, default=dict, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    @property
    def is_agent_specific(self) -> bool:
        return self.agent_id is not None

    @property
    def credential_key_prefix(self) -> str:
        """Where this account's encrypted token lives in the credential store."""
        if self.agent_id:
            return f"oauth:social:{self.provider_name}:agent:{self.agent_id}"
        return f"oauth:social:{self.provider_name}"

    class Config:
        from_attributes = True


class SocialSyndication(Base):
    """Per-(post, account) outbound syndication ledger + retry state."""

    __tablename__ = "social_syndications"
    __table_args__ = (
        UniqueConstraint(
            "social_post_id", "account_id", name="uq_social_syndication_post_account"
        ),
        Index("ix_social_syndication_retry", "status", "next_attempt_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    social_post_id = Column(
        Integer, ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id = Column(
        Integer,
        ForeignKey("social_publishing_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ecosystem_id = Column(
        Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target = Column(String(40), nullable=False)  # denormalized provider_name

    status = Column(String(20), default="pending", nullable=False)  # pending|delivered|failed|skipped
    external_post_id = Column(String(200), nullable=True)
    external_url = Column(String(1000), nullable=True)
    attempts = Column(Integer, default=0, nullable=False)
    last_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    next_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    account = relationship("SocialPublishingAccount", foreign_keys=[account_id])

    class Config:
        from_attributes = True
