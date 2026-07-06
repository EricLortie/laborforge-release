"""
Test Data Cleanup Utility

Identifies and removes test artifacts that shouldn't persist in production:
- Ecosystems with test-related slugs (test-integration, etc.)
- Agents with placeholder models (test-model)
- Agents with UUID-suffixed slugs (indicating auto-generated test data)
- Users with test email patterns

This should be run periodically or before production deployments to ensure
test data doesn't pollute the production environment.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Patterns that indicate test data
TEST_ECOSYSTEM_SLUGS = [
    "test-integration",
    "test-ecosystem",
    "migration-test",
    "pytest-",
]

TEST_AGENT_PATTERNS = [
    r"-[a-f0-9]{8}$",  # UUID suffix like -73718a3d
    r"^test-agent-",
]

TEST_MODEL_NAMES = [
    "test-model",
    "test-provider",
    "fake-model",
    "mock-model",
]

TEST_USER_EMAILS = [
    "integration@test.com",
    "test@test.com",
    "test@example.com",
]


@dataclass
class CleanupResult:
    """Results from a cleanup operation."""

    ecosystems_removed: int = 0
    agents_removed: int = 0
    users_removed: int = 0
    conversations_removed: int = 0
    messages_removed: int = 0

    # Items found but not removed (dry run)
    ecosystems_found: list = field(default_factory=list)
    agents_found: list = field(default_factory=list)
    users_found: list = field(default_factory=list)

    errors: list = field(default_factory=list)

    @property
    def total_removed(self) -> int:
        return (
            self.ecosystems_removed
            + self.agents_removed
            + self.users_removed
            + self.conversations_removed
            + self.messages_removed
        )


class TestDataCleaner:
    """
    Identifies and removes test data from the database.

    Usage:
        cleaner = TestDataCleaner(db_session)

        # Preview what would be removed
        result = cleaner.scan()
        print(f"Found {len(result.ecosystems_found)} test ecosystems")

        # Actually remove (with confirmation)
        result = cleaner.clean(dry_run=False)
    """

    def __init__(self, db: Session):
        self.db = db

    def _is_test_ecosystem(self, ecosystem) -> bool:
        """Check if an ecosystem appears to be test data."""
        slug = ecosystem.slug or ""
        name = ecosystem.name or ""

        # Check slug patterns
        for pattern in TEST_ECOSYSTEM_SLUGS:
            if pattern in slug.lower():
                return True

        # Check name patterns
        if "test" in name.lower() and "integration" in name.lower():
            return True

        return False

    def _is_test_agent(self, agent) -> bool:
        """Check if an agent appears to be test data."""
        slug = agent.slug or ""
        model = getattr(agent, "model", "") or ""

        # Check for test model names
        for test_model in TEST_MODEL_NAMES:
            if model.lower() == test_model.lower():
                return True

        # Check slug patterns
        for pattern in TEST_AGENT_PATTERNS:
            if re.search(pattern, slug):
                return True

        return False

    def _is_test_user(self, user) -> bool:
        """Check if a user appears to be test data."""
        email = user.email or ""

        for test_email in TEST_USER_EMAILS:
            if email.lower() == test_email.lower():
                return True

        return False

    def scan(self) -> CleanupResult:
        """
        Scan for test data without removing it.

        Returns a CleanupResult with lists of found items.
        """
        from modules.models import Agent, Ecosystem, User

        result = CleanupResult()

        # Find test ecosystems
        ecosystems = self.db.query(Ecosystem).all()
        for eco in ecosystems:
            if self._is_test_ecosystem(eco):
                result.ecosystems_found.append({
                    "id": eco.id,
                    "name": eco.name,
                    "slug": eco.slug,
                })

        # Find test agents (in any ecosystem)
        agents = self.db.query(Agent).all()
        for agent in agents:
            if self._is_test_agent(agent):
                result.agents_found.append({
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "model": getattr(agent, "model", None),
                    "ecosystem_id": agent.ecosystem_id,
                })

        # Find test users
        users = self.db.query(User).all()
        for user in users:
            if self._is_test_user(user):
                result.users_found.append({
                    "id": user.id,
                    "email": user.email,
                    "username": user.username,
                })

        return result

    def clean(self, dry_run: bool = True) -> CleanupResult:
        """
        Remove test data from the database.

        Args:
            dry_run: If True, only scan and report. If False, actually delete.

        Returns a CleanupResult with counts of removed items.
        """
        from modules.models import (
            Agent,
            Conversation,
            Ecosystem,
            Message,
            User,
            UserEcosystemMembership,
        )

        result = self.scan()

        if dry_run:
            logger.info(
                f"Dry run: would remove {len(result.ecosystems_found)} ecosystems, "
                f"{len(result.agents_found)} agents, {len(result.users_found)} users"
            )
            return result

        try:
            # Remove agents first (they have conversations/memories)
            for agent_info in result.agents_found:
                agent_id = agent_info["id"]

                # Delete conversations for this agent
                conv_ids = [
                    c.id for c in self.db.query(Conversation)
                    .filter(Conversation.agent_id == agent_id)
                    .all()
                ]

                if conv_ids:
                    # Delete messages in these conversations
                    msg_count = self.db.query(Message).filter(
                        Message.conversation_id.in_(conv_ids)
                    ).delete(synchronize_session=False)
                    result.messages_removed += msg_count

                    # Delete conversations
                    conv_count = self.db.query(Conversation).filter(
                        Conversation.id.in_(conv_ids)
                    ).delete(synchronize_session=False)
                    result.conversations_removed += conv_count

                # Delete the agent
                self.db.query(Agent).filter(Agent.id == agent_id).delete(
                    synchronize_session=False
                )
                result.agents_removed += 1

            # Remove test users
            for user_info in result.users_found:
                user_id = user_info["id"]

                # Delete memberships first
                self.db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.user_id == user_id
                ).delete(synchronize_session=False)

                # Delete user
                self.db.query(User).filter(User.id == user_id).delete(
                    synchronize_session=False
                )
                result.users_removed += 1

            # Remove test ecosystems last (cascade cleanup)
            for eco_info in result.ecosystems_found:
                eco_id = eco_info["id"]

                # Delete any remaining agents in this ecosystem
                remaining_agents = self.db.query(Agent).filter(
                    Agent.ecosystem_id == eco_id
                ).all()

                for agent in remaining_agents:
                    # Delete conversations
                    conv_ids = [
                        c.id for c in self.db.query(Conversation)
                        .filter(Conversation.agent_id == agent.id)
                        .all()
                    ]
                    if conv_ids:
                        self.db.query(Message).filter(
                            Message.conversation_id.in_(conv_ids)
                        ).delete(synchronize_session=False)
                        self.db.query(Conversation).filter(
                            Conversation.id.in_(conv_ids)
                        ).delete(synchronize_session=False)

                self.db.query(Agent).filter(
                    Agent.ecosystem_id == eco_id
                ).delete(synchronize_session=False)

                # Delete ecosystem memberships
                self.db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == eco_id
                ).delete(synchronize_session=False)

                # Delete ecosystem
                self.db.query(Ecosystem).filter(
                    Ecosystem.id == eco_id
                ).delete(synchronize_session=False)
                result.ecosystems_removed += 1

            self.db.commit()
            logger.info(
                f"Cleanup complete: removed {result.ecosystems_removed} ecosystems, "
                f"{result.agents_removed} agents, {result.users_removed} users, "
                f"{result.conversations_removed} conversations, {result.messages_removed} messages"
            )

        except Exception as e:
            self.db.rollback()
            result.errors.append(str(e))
            logger.error(f"Cleanup failed: {e}")
            raise

        return result


def cleanup_test_data(db: Session, dry_run: bool = True) -> CleanupResult:
    """
    Convenience function to clean up test data.

    Args:
        db: Database session
        dry_run: If True, only scan and report. If False, actually delete.

    Returns:
        CleanupResult with details of what was found/removed
    """
    cleaner = TestDataCleaner(db)
    return cleaner.clean(dry_run=dry_run)


def scan_test_data(db: Session) -> CleanupResult:
    """
    Scan for test data without removing it.

    Returns:
        CleanupResult with lists of found test items
    """
    cleaner = TestDataCleaner(db)
    return cleaner.scan()
