"""
Mention Parser Service

Parses @mentions from message content and resolves them to agents and users.
Supports both intra-ecosystem and cross-ecosystem mentions.
"""

import re
import logging
from typing import List, Dict, Optional
from sqlalchemy.orm import Session

from modules.models import Agent, User, UserEcosystemMembership

logger = logging.getLogger(__name__)


class MentionParser:
    """Parse and resolve @mentions from message content."""

    # Regex pattern for @mentions
    # Matches: @agent-slug, @username, or @ecosystem:agent-slug
    # Valid characters: lowercase letters, numbers, hyphens, underscores
    MENTION_PATTERN = r'@(?:([a-z0-9-]+):)?([a-z0-9_-]+)'
    
    @classmethod
    def parse_mentions(
        cls,
        content: str,
        current_ecosystem_id: int,
        db: Session
    ) -> Dict:
        """
        Extract and resolve @mentions from message content.

        Supports three formats:
        - @agent-slug (intra-ecosystem, searches current ecosystem)
        - @username (user mention within ecosystem)
        - @ecosystem:agent-slug (cross-ecosystem, future enhancement)

        Args:
            content: Message content to parse
            current_ecosystem_id: Current ecosystem ID for context
            db: Database session

        Returns:
            Dictionary with agent and user mentions:
            {
                "agent_mentions": [{"agent_slug": "judge", ...}, ...],
                "user_mentions": [{"username": "alice", ...}, ...],
                "all_mentions": [...]  # Combined, preserving order
            }
        """
        if not content:
            return {"agent_mentions": [], "user_mentions": [], "all_mentions": []}

        agent_mentions = []
        user_mentions = []
        all_mentions = []
        seen_identifiers = set()  # Prevent duplicate mentions

        # Find all @mention patterns
        for match in re.finditer(cls.MENTION_PATTERN, content, re.IGNORECASE):
            ecosystem_slug = match.group(1)  # Optional ecosystem prefix
            identifier = match.group(2)

            # Skip if we've already processed this identifier in this message
            mention_key = f"{ecosystem_slug or 'current'}:{identifier}"
            if mention_key in seen_identifiers:
                continue

            # First try to resolve as agent
            agent = cls._resolve_agent(
                agent_slug=identifier,
                ecosystem_slug=ecosystem_slug,
                current_ecosystem_id=current_ecosystem_id,
                db=db
            )

            if agent:
                mention_data = {
                    "type": "agent",
                    "agent_slug": agent.slug,
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "ecosystem_id": agent.ecosystem_id,
                    "ecosystem_slug": agent.ecosystem.slug if agent.ecosystem else None,
                    "position_start": match.start(),
                    "position_end": match.end(),
                    "raw_mention": match.group(0)
                }
                agent_mentions.append(mention_data)
                all_mentions.append(mention_data)
                seen_identifiers.add(mention_key)

                logger.info(
                    f"Resolved @mention: {match.group(0)} -> "
                    f"Agent {agent.id} ({agent.name}) in ecosystem {agent.ecosystem_id}"
                )
                continue

            # Try to resolve as user (only for non-prefixed mentions)
            if not ecosystem_slug:
                user = cls._resolve_user(
                    username=identifier,
                    current_ecosystem_id=current_ecosystem_id,
                    db=db
                )

                if user:
                    display_name = user.display_name
                    mention_data = {
                        "type": "user",
                        "user_id": user.id,
                        "username": user.username,
                        "display_name": display_name,
                        "avatar_url": user.avatar_url,
                        "position_start": match.start(),
                        "position_end": match.end(),
                        "raw_mention": match.group(0)
                    }
                    user_mentions.append(mention_data)
                    all_mentions.append(mention_data)
                    seen_identifiers.add(mention_key)

                    logger.info(
                        f"Resolved @mention: {match.group(0)} -> "
                        f"User {user.id} ({user.username})"
                    )
                    continue

            logger.debug(
                f"Could not resolve @mention: {match.group(0)} "
                f"(identifier={identifier}, ecosystem_slug={ecosystem_slug})"
            )

        return {
            "agent_mentions": agent_mentions,
            "user_mentions": user_mentions,
            "all_mentions": all_mentions,
        }

    @classmethod
    def parse_agent_mentions(
        cls,
        content: str,
        current_ecosystem_id: int,
        db: Session
    ) -> List[Dict]:
        """
        Legacy method: Extract and resolve agent @mentions only.

        For backwards compatibility with existing code that expects a list.

        Args:
            content: Message content to parse
            current_ecosystem_id: Current ecosystem ID for context
            db: Database session

        Returns:
            List of resolved agent mentions
        """
        result = cls.parse_mentions(content, current_ecosystem_id, db)
        return result["agent_mentions"]
    
    @classmethod
    def _resolve_agent(
        cls,
        agent_slug: str,
        ecosystem_slug: Optional[str],
        current_ecosystem_id: int,
        db: Session
    ) -> Optional[Agent]:
        """
        Resolve an @mention to an agent.

        Resolution logic:
        1. If ecosystem_slug provided: Search that ecosystem
        2. If no ecosystem_slug: Search current ecosystem
        3. Agent must be enabled
        4. Future: Check privacy/visibility settings

        Args:
            agent_slug: Agent slug from mention
            ecosystem_slug: Optional ecosystem slug (for cross-ecosystem mentions)
            current_ecosystem_id: Current ecosystem ID
            db: Database session

        Returns:
            Agent if found and accessible, None otherwise
        """
        from modules.models import Ecosystem

        query = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.enabled == True
        )

        # Determine target ecosystem
        if ecosystem_slug:
            # Cross-ecosystem mention (future enhancement)
            # For now, only allow mentions within same ecosystem
            logger.warning(
                f"Cross-ecosystem mentions not yet supported: @{ecosystem_slug}:{agent_slug}"
            )
            return None
        else:
            # Intra-ecosystem mention
            query = query.filter(Agent.ecosystem_id == current_ecosystem_id)

        agent = query.first()

        if not agent:
            return None

        # Future: Check visibility/privacy settings
        # if agent.visibility == "private" and not can_access_agent(user, agent):
        #     return None

        return agent

    @classmethod
    def _resolve_user(
        cls,
        username: str,
        current_ecosystem_id: int,
        db: Session
    ) -> Optional[User]:
        """
        Resolve an @mention to a user.

        Resolution logic:
        1. Find user by username (case-insensitive)
        2. User must be active
        3. User must be a member of the current ecosystem

        Args:
            username: Username from mention
            current_ecosystem_id: Current ecosystem ID
            db: Database session

        Returns:
            User if found and accessible, None otherwise
        """
        # Find active user by username
        user = db.query(User).filter(
            User.username.ilike(username),
            User.is_active == True,
        ).first()

        if not user:
            return None

        # Check user is member of current ecosystem
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == current_ecosystem_id,
        ).first()

        if not membership:
            return None

        return user
    
    @classmethod
    def extract_mentioned_agent_ids(cls, mentions: List[Dict]) -> List[int]:
        """
        Extract agent IDs from parsed mentions.

        Args:
            mentions: List of parsed mention dicts (agent mentions only)

        Returns:
            List of unique agent IDs
        """
        return list(set(m["agent_id"] for m in mentions if m.get("agent_id")))

    @classmethod
    def extract_mentioned_user_ids(cls, mentions: List[Dict]) -> List[int]:
        """
        Extract user IDs from parsed mentions.

        Args:
            mentions: List of parsed mention dicts (user mentions only)

        Returns:
            List of unique user IDs
        """
        return list(set(m["user_id"] for m in mentions if m.get("user_id")))

    @classmethod
    def format_mentions_for_display(cls, mentions: List[Dict]) -> str:
        """
        Format mentions for logging/display.

        Args:
            mentions: List of parsed mention dicts (can be mixed agents/users)

        Returns:
            Human-readable string of mentions
        """
        if not mentions:
            return "No mentions"

        mention_strs = []
        for m in mentions:
            if m.get("type") == "user":
                mention_strs.append(f"@{m['username']} ({m.get('display_name', m['username'])})")
            else:
                mention_strs.append(f"@{m.get('agent_slug', 'unknown')} ({m.get('agent_name', 'Unknown')})")
        return ", ".join(mention_strs)
    
    @classmethod
    def validate_mention_permissions(
        cls,
        mentions: List[Dict],
        user_id: int,
        ecosystem_id: int,
        db: Session
    ) -> Dict[str, List]:
        """
        Validate user has permission to mention agents.
        
        Future enhancement for rate limiting, privacy controls, etc.
        
        Args:
            mentions: Parsed mentions
            user_id: User making the mentions
            ecosystem_id: Current ecosystem
            db: Database session
            
        Returns:
            {
                "allowed": [list of allowed mention dicts],
                "denied": [list of denied mention dicts with reasons]
            }
        """
        # For MVP: Allow all mentions within ecosystem
        # Future: Implement rate limiting, privacy checks, etc.
        return {
            "allowed": mentions,
            "denied": []
        }

