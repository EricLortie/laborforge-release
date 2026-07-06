# Privacy & Visibility Implementation Guide

## Quick Start: Making Your First Ecosystem Public

This guide provides practical implementation details for the Privacy & Visibility Architecture.

---

## 1. Database Migration

### Step 1: Create Migration File

```bash
alembic revision -m "add_privacy_visibility_system"
```

### Step 2: Migration Content

```python
"""add_privacy_visibility_system

Revision ID: XXXXX
Revises: 86f9b1eeb0b7
Create Date: 2025-XX-XX
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

def upgrade() -> None:
    # Ecosystem privacy fields
    op.add_column('ecosystems', sa.Column('visibility', sa.String(20), server_default='private', nullable=False))
    op.add_column('ecosystems', sa.Column('visibility_config', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('ecosystems', sa.Column('interaction_config', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('ecosystems', sa.Column('discoverable', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('indexable', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('verified', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('featured', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('fork_enabled', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('attribution_required', sa.Boolean, server_default=sa.text('true'), nullable=False))
    op.add_column('ecosystems', sa.Column('commercial_use_allowed', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('ecosystems', sa.Column('view_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('ecosystems', sa.Column('interaction_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('ecosystems', sa.Column('fork_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('ecosystems', sa.Column('forked_from_id', sa.Integer, sa.ForeignKey('ecosystems.id'), nullable=True))
    op.add_column('ecosystems', sa.Column('tags', sa.ARRAY(sa.String), server_default=sa.text("ARRAY[]::text[]"), nullable=False))
    op.add_column('ecosystems', sa.Column('categories', sa.ARRAY(sa.String), server_default=sa.text("ARRAY[]::text[]"), nullable=False))
    
    # Indexes for performance
    op.create_index('idx_ecosystems_visibility', 'ecosystems', ['visibility'], postgresql_where=sa.text('discoverable = true'))
    op.create_index('idx_ecosystems_tags', 'ecosystems', ['tags'], postgresql_using='gin')
    op.create_index('idx_ecosystems_categories', 'ecosystems', ['categories'], postgresql_using='gin')
    
    # Agent privacy fields
    op.add_column('agents', sa.Column('visibility', sa.String(20), server_default='inherit', nullable=False))
    op.add_column('agents', sa.Column('visibility_config', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('agents', sa.Column('interaction_config', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('agents', sa.Column('chat_enabled', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('agents', sa.Column('chat_rate_limit', JSONB, server_default=sa.text('\'{"per_hour": 10, "per_day": 100}\'::jsonb'), nullable=False))
    op.add_column('agents', sa.Column('fork_enabled', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('agents', sa.Column('embed_enabled', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('agents', sa.Column('view_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('agents', sa.Column('chat_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('agents', sa.Column('fork_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    op.add_column('agents', sa.Column('forked_from_id', sa.Integer, sa.ForeignKey('agents.id'), nullable=True))
    op.add_column('agents', sa.Column('public_description', sa.Text, nullable=True))
    op.add_column('agents', sa.Column('tags', sa.ARRAY(sa.String), server_default=sa.text("ARRAY[]::text[]"), nullable=False))
    
    op.create_index('idx_agents_visibility', 'agents', ['visibility'])
    op.create_index('idx_agents_chat_enabled', 'agents', ['chat_enabled'], postgresql_where=sa.text("visibility != 'private'"))
    
    # Conversation sharing
    op.add_column('conversations', sa.Column('visibility', sa.String(20), server_default='private', nullable=False))
    op.add_column('conversations', sa.Column('visibility_config', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('conversations', sa.Column('share_link_token', sa.String(64), nullable=True))
    op.add_column('conversations', sa.Column('share_link_expires_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column('share_link_password_hash', sa.String(255), nullable=True))
    op.add_column('conversations', sa.Column('embeddable', sa.Boolean, server_default=sa.text('false'), nullable=False))
    op.add_column('conversations', sa.Column('view_count', sa.Integer, server_default=sa.text('0'), nullable=False))
    
    op.create_index('idx_conversations_visibility', 'conversations', ['visibility'])
    op.create_index('idx_conversations_share_token', 'conversations', ['share_link_token'], postgresql_where=sa.text('share_link_token IS NOT NULL'))
    
    # Community tables
    op.create_table(
        'ecosystem_followers',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('ecosystem_id', sa.Integer, sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('notification_enabled', sa.Boolean, server_default=sa.text('true'), nullable=False),
        sa.Column('followed_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('ecosystem_id', 'user_id', name='uq_ecosystem_follower')
    )
    op.create_index('idx_ecosystem_followers_ecosystem', 'ecosystem_followers', ['ecosystem_id'])
    op.create_index('idx_ecosystem_followers_user', 'ecosystem_followers', ['user_id'])
    
    op.create_table(
        'ecosystem_reviews',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('ecosystem_id', sa.Integer, sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('rating', sa.Integer, nullable=False),
        sa.Column('title', sa.String(255), nullable=True),
        sa.Column('review_text', sa.Text, nullable=True),
        sa.Column('helpful_count', sa.Integer, server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('ecosystem_id', 'user_id', name='uq_ecosystem_review'),
        sa.CheckConstraint('rating >= 1 AND rating <= 5', name='ck_ecosystem_review_rating')
    )
    op.create_index('idx_ecosystem_reviews_ecosystem', 'ecosystem_reviews', ['ecosystem_id'])
    op.create_index('idx_ecosystem_reviews_rating', 'ecosystem_reviews', ['rating'])
    
    op.create_table(
        'agent_reviews',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('agent_id', sa.Integer, sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('rating', sa.Integer, nullable=False),
        sa.Column('review_text', sa.Text, nullable=True),
        sa.Column('use_case', sa.Text, nullable=True),
        sa.Column('performance_rating', sa.Integer, nullable=True),
        sa.Column('ease_of_use_rating', sa.Integer, nullable=True),
        sa.Column('helpful_count', sa.Integer, server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('agent_id', 'user_id', name='uq_agent_review'),
        sa.CheckConstraint('rating >= 1 AND rating <= 5', name='ck_agent_review_rating'),
        sa.CheckConstraint('performance_rating IS NULL OR (performance_rating >= 1 AND performance_rating <= 5)', name='ck_agent_review_performance'),
        sa.CheckConstraint('ease_of_use_rating IS NULL OR (ease_of_use_rating >= 1 AND ease_of_use_rating <= 5)', name='ck_agent_review_ease')
    )
    op.create_index('idx_agent_reviews_agent', 'agent_reviews', ['agent_id'])
    op.create_index('idx_agent_reviews_rating', 'agent_reviews', ['rating'])
    
    # Rate limiting
    op.create_table(
        'public_interaction_limits',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('identifier', sa.String(255), nullable=False),
        sa.Column('identifier_type', sa.String(20), nullable=False),
        sa.Column('resource_type', sa.String(50), nullable=False),
        sa.Column('resource_id', sa.Integer, nullable=False),
        sa.Column('interaction_count', sa.Integer, server_default=sa.text('0'), nullable=False),
        sa.Column('window_start', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('window_end', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.UniqueConstraint('identifier', 'resource_type', 'resource_id', 'window_start', name='uq_interaction_limit')
    )
    op.create_index('idx_public_interaction_limits_lookup', 'public_interaction_limits', 
                    ['identifier', 'resource_type', 'resource_id', 'window_end'])
    
    # Forks
    op.create_table(
        'ecosystem_forks',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('original_ecosystem_id', sa.Integer, sa.ForeignKey('ecosystems.id'), nullable=False),
        sa.Column('forked_ecosystem_id', sa.Integer, sa.ForeignKey('ecosystems.id'), nullable=False),
        sa.Column('forked_by_user_id', sa.Integer, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('fork_type', sa.String(20), server_default='full', nullable=False),
        sa.Column('customizations', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('forked_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('original_ecosystem_id', 'forked_ecosystem_id', name='uq_ecosystem_fork')
    )
    op.create_index('idx_ecosystem_forks_original', 'ecosystem_forks', ['original_ecosystem_id'])
    op.create_index('idx_ecosystem_forks_forked', 'ecosystem_forks', ['forked_ecosystem_id'])
    
    # Analytics
    op.create_table(
        'public_interactions',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('resource_type', sa.String(50), nullable=False),
        sa.Column('resource_id', sa.Integer, nullable=False),
        sa.Column('interaction_type', sa.String(50), nullable=False),
        sa.Column('user_id', sa.Integer, sa.ForeignKey('users.id'), nullable=True),
        sa.Column('identifier', sa.String(255), nullable=True),
        sa.Column('metadata', JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False)
    )
    op.create_index('idx_public_interactions_resource', 'public_interactions', 
                    ['resource_type', 'resource_id', 'interaction_type'])
    op.create_index('idx_public_interactions_user', 'public_interactions', ['user_id'], 
                    postgresql_where=sa.text('user_id IS NOT NULL'))
    op.create_index('idx_public_interactions_created', 'public_interactions', ['created_at'])


def downgrade() -> None:
    # Drop tables
    op.drop_table('public_interactions')
    op.drop_table('ecosystem_forks')
    op.drop_table('public_interaction_limits')
    op.drop_table('agent_reviews')
    op.drop_table('ecosystem_reviews')
    op.drop_table('ecosystem_followers')
    
    # Drop conversation columns
    op.drop_index('idx_conversations_share_token', 'conversations')
    op.drop_index('idx_conversations_visibility', 'conversations')
    op.drop_column('conversations', 'view_count')
    op.drop_column('conversations', 'embeddable')
    op.drop_column('conversations', 'share_link_password_hash')
    op.drop_column('conversations', 'share_link_expires_at')
    op.drop_column('conversations', 'share_link_token')
    op.drop_column('conversations', 'visibility_config')
    op.drop_column('conversations', 'visibility')
    
    # Drop agent columns
    op.drop_index('idx_agents_chat_enabled', 'agents')
    op.drop_index('idx_agents_visibility', 'agents')
    op.drop_column('agents', 'tags')
    op.drop_column('agents', 'public_description')
    op.drop_column('agents', 'forked_from_id')
    op.drop_column('agents', 'fork_count')
    op.drop_column('agents', 'chat_count')
    op.drop_column('agents', 'view_count')
    op.drop_column('agents', 'embed_enabled')
    op.drop_column('agents', 'fork_enabled')
    op.drop_column('agents', 'chat_rate_limit')
    op.drop_column('agents', 'chat_enabled')
    op.drop_column('agents', 'interaction_config')
    op.drop_column('agents', 'visibility_config')
    op.drop_column('agents', 'visibility')
    
    # Drop ecosystem columns
    op.drop_index('idx_ecosystems_categories', 'ecosystems')
    op.drop_index('idx_ecosystems_tags', 'ecosystems')
    op.drop_index('idx_ecosystems_visibility', 'ecosystems')
    op.drop_column('ecosystems', 'categories')
    op.drop_column('ecosystems', 'tags')
    op.drop_column('ecosystems', 'forked_from_id')
    op.drop_column('ecosystems', 'fork_count')
    op.drop_column('ecosystems', 'interaction_count')
    op.drop_column('ecosystems', 'view_count')
    op.drop_column('ecosystems', 'commercial_use_allowed')
    op.drop_column('ecosystems', 'attribution_required')
    op.drop_column('ecosystems', 'fork_enabled')
    op.drop_column('ecosystems', 'featured')
    op.drop_column('ecosystems', 'verified')
    op.drop_column('ecosystems', 'indexable')
    op.drop_column('ecosystems', 'discoverable')
    op.drop_column('ecosystems', 'interaction_config')
    op.drop_column('ecosystems', 'visibility_config')
    op.drop_column('ecosystems', 'visibility')
```

---

## 2. Model Updates

### Update `modules/models.py`

```python
from sqlalchemy import Column, Integer, String, Boolean, Text, ARRAY, TIMESTAMP, func
from sqlalchemy.dialects.postgresql import JSONB

class Ecosystem(Base):
    # ... existing fields ...
    
    # Privacy and visibility
    visibility = Column(String(20), default='private', nullable=False)
    visibility_config = Column(JSONB, default={}, nullable=False)
    interaction_config = Column(JSONB, default={}, nullable=False)
    discoverable = Column(Boolean, default=False, nullable=False)
    indexable = Column(Boolean, default=False, nullable=False)
    verified = Column(Boolean, default=False, nullable=False)
    featured = Column(Boolean, default=False, nullable=False)
    
    # Forking
    fork_enabled = Column(Boolean, default=False, nullable=False)
    attribution_required = Column(Boolean, default=True, nullable=False)
    commercial_use_allowed = Column(Boolean, default=False, nullable=False)
    forked_from_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    
    # Metrics
    view_count = Column(Integer, default=0, nullable=False)
    interaction_count = Column(Integer, default=0, nullable=False)
    fork_count = Column(Integer, default=0, nullable=False)
    
    # Discovery
    tags = Column(ARRAY(String), default=[], nullable=False)
    categories = Column(ARRAY(String), default=[], nullable=False)
    
    # Relationships
    forked_from = relationship("Ecosystem", remote_side="Ecosystem.id", backref="forks")
    followers = relationship("EcosystemFollower", back_populates="ecosystem")
    reviews = relationship("EcosystemReview", back_populates="ecosystem")


class Agent(Base):
    # ... existing fields ...
    
    # Privacy
    visibility = Column(String(20), default='inherit', nullable=False)
    visibility_config = Column(JSONB, default={}, nullable=False)
    interaction_config = Column(JSONB, default={}, nullable=False)
    
    # Public interaction
    chat_enabled = Column(Boolean, default=False, nullable=False)
    chat_rate_limit = Column(JSONB, default={"per_hour": 10, "per_day": 100}, nullable=False)
    fork_enabled = Column(Boolean, default=False, nullable=False)
    embed_enabled = Column(Boolean, default=False, nullable=False)
    
    # Public description
    public_description = Column(Text, nullable=True)
    tags = Column(ARRAY(String), default=[], nullable=False)
    
    # Metrics
    view_count = Column(Integer, default=0, nullable=False)
    chat_count = Column(Integer, default=0, nullable=False)
    fork_count = Column(Integer, default=0, nullable=False)
    forked_from_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    # Relationships
    forked_from = relationship("Agent", remote_side="Agent.id", backref="forks")
    reviews = relationship("AgentReview", back_populates="agent")


class Conversation(Base):
    # ... existing fields ...
    
    # Visibility
    visibility = Column(String(20), default='private', nullable=False)
    visibility_config = Column(JSONB, default={}, nullable=False)
    
    # Sharing
    share_link_token = Column(String(64), unique=True, nullable=True)
    share_link_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    share_link_password_hash = Column(String(255), nullable=True)
    embeddable = Column(Boolean, default=False, nullable=False)
    
    # Metrics
    view_count = Column(Integer, default=0, nullable=False)


# New models
class EcosystemFollower(Base):
    __tablename__ = "ecosystem_followers"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_enabled = Column(Boolean, default=True, nullable=False)
    followed_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    ecosystem = relationship("Ecosystem", back_populates="followers")
    user = relationship("User")


class EcosystemReview(Base):
    __tablename__ = "ecosystem_reviews"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating = Column(Integer, nullable=False)
    title = Column(String(255), nullable=True)
    review_text = Column(Text, nullable=True)
    helpful_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    ecosystem = relationship("Ecosystem", back_populates="reviews")
    user = relationship("User")


class AgentReview(Base):
    __tablename__ = "agent_reviews"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating = Column(Integer, nullable=False)
    review_text = Column(Text, nullable=True)
    use_case = Column(Text, nullable=True)
    performance_rating = Column(Integer, nullable=True)
    ease_of_use_rating = Column(Integer, nullable=True)
    helpful_count = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    agent = relationship("Agent", back_populates="reviews")
    user = relationship("User")
```

---

## 3. Permission System

### Create `modules/permissions/visibility.py`

```python
from typing import Optional, Dict, Any
from dataclasses import dataclass
from datetime import datetime, timedelta
from modules.models import Ecosystem, Agent, Conversation, User
from modules.database import SessionLocal

@dataclass
class PermissionSet:
    """Represents what a viewer can do with a resource."""
    view: bool = False
    interact: bool = False
    edit: bool = False
    delete: bool = False
    manage_permissions: bool = False
    fork: bool = False
    rate: bool = False
    limited: bool = False
    rate_limited: bool = False
    
    @classmethod
    def none(cls):
        return cls()
    
    @classmethod
    def all(cls):
        return cls(
            view=True, interact=True, edit=True, 
            delete=True, manage_permissions=True, 
            fork=True, rate=True
        )
    
    @classmethod
    def intersect(cls, perm1: 'PermissionSet', perm2: 'PermissionSet') -> 'PermissionSet':
        """Return intersection of two permission sets."""
        return cls(
            view=perm1.view and perm2.view,
            interact=perm1.interact and perm2.interact,
            edit=perm1.edit and perm2.edit,
            delete=perm1.delete and perm2.delete,
            manage_permissions=perm1.manage_permissions and perm2.manage_permissions,
            fork=perm1.fork and perm2.fork,
            rate=perm1.rate and perm2.rate,
            limited=perm1.limited or perm2.limited,
            rate_limited=perm1.rate_limited or perm2.rate_limited
        )


class VisibilityChecker:
    """Checks visibility and permissions for resources."""
    
    def __init__(self, db: SessionLocal):
        self.db = db
    
    def check_ecosystem_access(
        self, 
        ecosystem: Ecosystem, 
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """Check what access a viewer has to an ecosystem."""
        
        # Owner check
        if viewer and self._is_owner(ecosystem, viewer):
            return PermissionSet.all()
        
        # Ecosystem admin check
        if viewer and self._is_ecosystem_admin(ecosystem, viewer):
            return PermissionSet(
                view=True, edit=True, delete=True,
                manage_permissions=True, interact=True,
                fork=True, rate=False
            )
        
        # Member check
        if viewer and self._is_ecosystem_member(ecosystem, viewer):
            return PermissionSet(
                view=True,
                interact=True,
                edit=False,
                fork=ecosystem.fork_enabled
            )
        
        # Public visibility checks
        if ecosystem.visibility == 'private':
            return PermissionSet.none()
        
        elif ecosystem.visibility == 'unlisted':
            return PermissionSet(
                view=True,
                interact=ecosystem.interaction_config.get('unlisted_interaction', False)
            )
        
        elif ecosystem.visibility == 'read-only':
            return PermissionSet(
                view=True,
                interact=False,
                fork=ecosystem.fork_enabled
            )
        
        elif ecosystem.visibility in ('interactive', 'community'):
            # Check rate limits
            identifier = str(viewer.id) if viewer else ip_address
            if self._check_rate_limit(identifier, 'ecosystem', ecosystem.id):
                return PermissionSet(
                    view=True,
                    interact=True,
                    fork=ecosystem.fork_enabled,
                    rate=True,
                    limited=True
                )
            else:
                return PermissionSet(
                    view=True,
                    interact=False,
                    rate_limited=True
                )
        
        elif ecosystem.visibility == 'template':
            return PermissionSet(
                view=True,
                interact=True,
                fork=True,
                rate=False
            )
        
        return PermissionSet.none()
    
    def check_agent_access(
        self,
        agent: Agent,
        viewer: Optional[User] = None,
        ip_address: Optional[str] = None
    ) -> PermissionSet:
        """Check agent access, considering ecosystem permissions."""
        
        # Get ecosystem permissions first
        ecosystem = agent.ecosystem
        ecosystem_perms = self.check_ecosystem_access(ecosystem, viewer, ip_address)
        
        # If agent uses inherited visibility
        if agent.visibility == 'inherit':
            return ecosystem_perms
        
        # Agent-specific permissions
        if viewer and self._is_owner(agent.ecosystem, viewer):
            return PermissionSet.all()
        
        # Resolve agent-specific visibility
        if agent.visibility == 'private':
            agent_perms = PermissionSet.none()
        elif agent.visibility == 'unlisted':
            agent_perms = PermissionSet(view=True, interact=agent.chat_enabled)
        elif agent.visibility == 'read-only':
            agent_perms = PermissionSet(view=True, interact=False)
        elif agent.visibility in ('interactive', 'community'):
            identifier = str(viewer.id) if viewer else ip_address
            if agent.chat_enabled and self._check_rate_limit(identifier, 'agent', agent.id):
                agent_perms = PermissionSet(
                    view=True, interact=True, fork=agent.fork_enabled,
                    rate=True, limited=True
                )
            else:
                agent_perms = PermissionSet(view=True, rate_limited=True)
        else:
            agent_perms = PermissionSet.none()
        
        # Return intersection of ecosystem and agent permissions
        return PermissionSet.intersect(ecosystem_perms, agent_perms)
    
    def _is_owner(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user owns the ecosystem."""
        # Simplified - adjust based on your ownership model
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.role == 'owner'
        ).first()
        return membership is not None
    
    def _is_ecosystem_admin(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user is an admin of the ecosystem."""
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.role == 'admin'
        ).first()
        return membership is not None
    
    def _is_ecosystem_member(self, ecosystem: Ecosystem, user: User) -> bool:
        """Check if user is a member of the ecosystem."""
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem.id,
            UserEcosystemMembership.user_id == user.id
        ).first()
        return membership is not None
    
    def _check_rate_limit(
        self, 
        identifier: str, 
        resource_type: str, 
        resource_id: int
    ) -> bool:
        """Check if identifier has exceeded rate limit."""
        from modules.models import PublicInteractionLimit
        
        now = datetime.utcnow()
        window_start = now - timedelta(hours=1)
        
        # Get or create limit record
        limit_record = self.db.query(PublicInteractionLimit).filter(
            PublicInteractionLimit.identifier == identifier,
            PublicInteractionLimit.resource_type == resource_type,
            PublicInteractionLimit.resource_id == resource_id,
            PublicInteractionLimit.window_end > now
        ).first()
        
        # Get applicable limit (simplified)
        limit = 10  # Default: 10 per hour
        
        if not limit_record:
            # Create new record
            limit_record = PublicInteractionLimit(
                identifier=identifier,
                identifier_type='ip' if '.' in identifier else 'user',
                resource_type=resource_type,
                resource_id=resource_id,
                interaction_count=1,
                window_start=now,
                window_end=now + timedelta(hours=1)
            )
            self.db.add(limit_record)
            self.db.commit()
            return True
        
        # Check limit
        if limit_record.interaction_count < limit:
            limit_record.interaction_count += 1
            self.db.commit()
            return True
        
        return False
```

---

## 4. API Endpoints

### Create `modules/api/public.py`

```python
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from modules.database import get_db
from modules.models import Ecosystem, Agent, User
from modules.permissions.visibility import VisibilityChecker, PermissionSet
from modules.api.auth import get_current_user_optional

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/ecosystems")
async def get_public_ecosystems(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    category: Optional[str] = None,
    tags: Optional[List[str]] = Query(None),
    search: Optional[str] = None,
    sort_by: str = Query("recent", regex="^(recent|popular|rating|alphabetical)$"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """Get list of public ecosystems."""
    
    query = db.query(Ecosystem).filter(
        Ecosystem.visibility.in_(['read-only', 'interactive', 'community', 'template']),
        Ecosystem.discoverable == True
    )
    
    # Filter by category
    if category:
        query = query.filter(Ecosystem.categories.contains([category]))
    
    # Filter by tags
    if tags:
        query = query.filter(Ecosystem.tags.overlap(tags))
    
    # Search
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            (Ecosystem.name.ilike(search_pattern)) |
            (Ecosystem.description.ilike(search_pattern))
        )
    
    # Sort
    if sort_by == "recent":
        query = query.order_by(Ecosystem.created_at.desc())
    elif sort_by == "popular":
        query = query.order_by(Ecosystem.view_count.desc())
    elif sort_by == "alphabetical":
        query = query.order_by(Ecosystem.name.asc())
    
    ecosystems = query.offset(skip).limit(limit).all()
    
    # Sanitize based on permissions
    checker = VisibilityChecker(db)
    result = []
    for eco in ecosystems:
        perms = checker.check_ecosystem_access(eco, viewer)
        if perms.view:
            result.append(_sanitize_ecosystem(eco, perms))
    
    return result


@router.get("/ecosystems/{ecosystem_slug}")
async def get_public_ecosystem(
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """Get a specific public ecosystem."""
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    checker = VisibilityChecker(db)
    perms = checker.check_ecosystem_access(ecosystem, viewer)
    
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Increment view count
    ecosystem.view_count += 1
    db.commit()
    
    return _sanitize_ecosystem(ecosystem, perms, detailed=True)


def _sanitize_ecosystem(ecosystem: Ecosystem, perms: PermissionSet, detailed: bool = False):
    """Remove sensitive data based on permissions."""
    
    data = {
        "id": ecosystem.id,
        "slug": ecosystem.slug,
        "name": ecosystem.name,
        "description": ecosystem.description,
        "logo_url": ecosystem.logo_url,
        "tags": ecosystem.tags,
        "categories": ecosystem.categories,
        "visibility": ecosystem.visibility,
        "view_count": ecosystem.view_count if ecosystem.visibility_config.get("show_activity_metrics", False) else None,
        "created_at": ecosystem.created_at if ecosystem.visibility_config.get("show_creation_date", True) else None,
    }
    
    if detailed:
        data.update({
            "website_url": ecosystem.website_url,
            "verified": ecosystem.verified,
            "featured": ecosystem.featured,
            "fork_enabled": ecosystem.fork_enabled,
            "attribution_required": ecosystem.attribution_required,
        })
        
        # Include agents if allowed
        if ecosystem.visibility_config.get("show_agents", True):
            data["agents"] = [
                {"id": agent.id, "slug": agent.slug, "name": agent.name}
                for agent in ecosystem.agents
                if agent.visibility != 'private'
            ]
    
    return data
```

---

**(Document continues with sections on Frontend Implementation, Rate Limiting, Testing, and Deployment...)**

**Status**: Implementation guide ready for Phase 1 development
**Next**: Review and begin migration creation

