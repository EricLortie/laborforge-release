# modules/models/gitops.py
"""
GitOps Integration Models

Git-based agent configuration sync for infrastructure-as-code patterns.
Enables syncing agent definitions from git repositories.

- GitSyncSource: Registered git repository source for agent configurations
- GitSyncLog: Log of git sync operations
- GitPRReview: Tracks pull request reviews performed by agents
"""

from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Float,
    ForeignKey, Index, UniqueConstraint, TIMESTAMP
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from modules.models.base import Base


class GitSyncSource(Base):
    """
    Registered git repository source for agent configurations.

    Tracks git repositories that contain agent YAML definitions
    for automated or manual syncing.
    """
    __tablename__ = "git_sync_sources"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_git_sync_source_slug"),
        Index("ix_git_sync_source_ecosystem", "ecosystem_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    slug = Column(String(128), nullable=False, index=True)

    # Repository configuration
    repo_url = Column(String(500), nullable=False)
    branch = Column(String(128), default="main", nullable=False)
    path_pattern = Column(String(255), default="agents/**/*.yaml", nullable=False)

    # Target ecosystem
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)

    # Sync configuration
    sync_policy = Column(String(32), default="manual", nullable=False)
    install_mode = Column(String(32), default="upsert", nullable=False)

    # Authentication
    auth_type = Column(String(32), nullable=True)
    auth_secret_key = Column(String(255), nullable=True)

    # Sync state
    last_sync_sha = Column(String(64), nullable=True)
    last_sync_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_sync_status = Column(String(32), nullable=True)
    last_sync_error = Column(Text, nullable=True)

    # Statistics
    total_syncs = Column(Integer, default=0, nullable=False)
    successful_syncs = Column(Integer, default=0, nullable=False)
    agents_created_total = Column(Integer, default=0, nullable=False)
    agents_updated_total = Column(Integer, default=0, nullable=False)

    # PR Review settings
    enable_pr_review = Column(Boolean, default=False, nullable=False)
    pr_review_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    pr_auto_approve = Column(Boolean, default=False, nullable=False)
    pr_review_paths = Column(JSONB, nullable=True)

    # State
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    sync_logs = relationship("GitSyncLog", back_populates="source", cascade="all, delete-orphan")
    pr_review_agent = relationship("Agent", foreign_keys=[pr_review_agent_id])
    pr_reviews = relationship("GitPRReview", back_populates="source", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<GitSyncSource(slug='{self.slug}', repo='{self.repo_url}')>"


class GitSyncLog(Base):
    """
    Log of git sync operations.

    Records each sync attempt with detailed results for debugging
    and auditing.
    """
    __tablename__ = "git_sync_logs"
    __table_args__ = (
        Index("ix_git_sync_log_source", "source_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(Integer, ForeignKey("git_sync_sources.id", ondelete="CASCADE"), nullable=False)

    # Sync details
    commit_sha = Column(String(64), nullable=True)
    previous_sha = Column(String(64), nullable=True)

    # Trigger info
    trigger_type = Column(String(32), nullable=False)
    triggered_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Results
    status = Column(String(32), nullable=False)
    agents_created = Column(Integer, default=0, nullable=False)
    agents_updated = Column(Integer, default=0, nullable=False)
    agents_skipped = Column(Integer, default=0, nullable=False)
    agents_failed = Column(Integer, default=0, nullable=False)

    # Detailed results
    files_processed = Column(JSONB, default=[], nullable=True)
    errors = Column(JSONB, default=[], nullable=True)
    warnings = Column(JSONB, default=[], nullable=True)

    # Timing
    started_at = Column(TIMESTAMP(timezone=True), nullable=False)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    source = relationship("GitSyncSource", back_populates="sync_logs")
    triggered_by = relationship("User", foreign_keys=[triggered_by_user_id])

    def __repr__(self):
        return f"<GitSyncLog(id={self.id}, status='{self.status}', agents_created={self.agents_created})>"


class GitPRReview(Base):
    """
    Tracks pull request reviews performed by agents.

    Records each PR that has been reviewed to avoid duplicate reviews
    and provide audit trail of agent code review activity.
    """
    __tablename__ = "git_pr_reviews"
    __table_args__ = (
        UniqueConstraint("source_id", "pr_number", name="uq_git_pr_review_source_pr"),
        Index("ix_git_pr_review_source", "source_id"),
        Index("ix_git_pr_review_status", "review_status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(Integer, ForeignKey("git_sync_sources.id", ondelete="CASCADE"), nullable=False)

    # PR identification
    pr_number = Column(Integer, nullable=False)
    pr_title = Column(String(500), nullable=True)
    pr_author = Column(String(128), nullable=True)
    pr_head_sha = Column(String(64), nullable=True)
    pr_html_url = Column(String(500), nullable=True)

    # Review details
    review_status = Column(String(32), nullable=False)
    review_id = Column(Integer, nullable=True)
    review_body = Column(Text, nullable=True)
    review_comments = Column(JSONB, nullable=True)

    # Agent that performed review
    reviewed_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Timing
    pr_created_at = Column(TIMESTAMP(timezone=True), nullable=True)
    first_seen_at = Column(TIMESTAMP(timezone=True), nullable=False)
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # State tracking
    pr_state = Column(String(32), nullable=True)
    needs_rereview = Column(Boolean, default=False, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    source = relationship("GitSyncSource", back_populates="pr_reviews")
    reviewed_by_agent = relationship("Agent", foreign_keys=[reviewed_by_agent_id])

    def __repr__(self):
        return f"<GitPRReview(pr=#{self.pr_number}, status='{self.review_status}')>"
