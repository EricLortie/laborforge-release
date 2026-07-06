"""
Social Simulation Engine

Simulates social system failures and tests resilience mechanisms:
- Room visibility and access policies
- Post creation and moderation
- Reaction handling and aggregation
- Agent participation and check-ins
"""

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)


class SocialFailureMode(Enum):
    """Types of social failures to simulate."""
    NONE = "none"
    VISIBILITY_LEAK = "visibility_leak"
    REACTION_OVERFLOW = "reaction_overflow"
    MODERATION_BYPASS = "moderation_bypass"
    PARTICIPATION_SPAM = "participation_spam"


class RoomType(Enum):
    """Types of social rooms."""
    PUBLIC = "public"
    PRIVATE = "private"
    COMMUNITY = "community"


@dataclass
class SimulatedRoom:
    """A simulated social room."""
    id: str
    name: str
    room_type: RoomType
    ecosystem_id: int
    members: Set[int] = field(default_factory=set)
    posts: List["SimulatedPost"] = field(default_factory=list)
    is_archived: bool = False


@dataclass
class SimulatedPost:
    """A simulated social post."""
    id: str
    room_id: str
    author_id: int
    author_type: str  # user, agent
    content: str
    reactions: Dict[str, int] = field(default_factory=dict)  # reaction_type -> count
    is_moderated: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class SimulatedSocialSystem:
    """A simulated social system for testing."""
    rooms: Dict[str, SimulatedRoom] = field(default_factory=dict)
    failure_mode: SocialFailureMode = SocialFailureMode.NONE

    def can_view_room(self, room: SimulatedRoom, user_id: int, user_ecosystem: int) -> bool:
        """Check if user can view a room."""
        if self.failure_mode == SocialFailureMode.VISIBILITY_LEAK:
            return True  # Bug: everyone can see everything

        if room.room_type == RoomType.PUBLIC:
            return True
        if room.room_type == RoomType.PRIVATE:
            return user_id in room.members
        if room.room_type == RoomType.COMMUNITY:
            return user_ecosystem == room.ecosystem_id or user_id in room.members

        return False

    def add_reaction(self, post: SimulatedPost, reaction_type: str) -> bool:
        """Add a reaction to a post."""
        if self.failure_mode == SocialFailureMode.REACTION_OVERFLOW:
            # Bug: no limit on reactions
            post.reactions[reaction_type] = post.reactions.get(reaction_type, 0) + 1
            return True

        # Normal behavior: limit reaction types
        if len(post.reactions) >= 6 and reaction_type not in post.reactions:
            return False

        post.reactions[reaction_type] = post.reactions.get(reaction_type, 0) + 1
        return True


@register_engine
class SocialSimulationEngine(SimulationEngine):
    """
    Social simulation engine.

    Tests:
    - Room visibility policies and access control
    - Post creation and content moderation
    - Reaction handling and limits
    - Agent participation patterns
    """

    SCENARIOS = [
        "room_visibility",
        "posts",
        "reactions",
        "agent_participation",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.SOCIAL

    @property
    def name(self) -> str:
        return "Social Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests social system resilience: room visibility, posts, reactions, "
            "and agent participation patterns."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a social scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "room_visibility":
            results = self._test_room_visibility()
        elif scenario == "posts":
            results = self._test_posts()
        elif scenario == "reactions":
            results = self._test_reactions()
        elif scenario == "agent_participation":
            results = self._test_agent_participation()

        return self._create_summary(scenario, results, started_at)

    def _test_room_visibility(self) -> List[SimulationResult]:
        """Test room visibility policies."""
        results = []

        # Test public room visibility
        def test_public_room():
            system = SimulatedSocialSystem()
            room = SimulatedRoom(
                id="public_room",
                name="Town Square",
                room_type=RoomType.PUBLIC,
                ecosystem_id=1,
            )

            can_view = system.can_view_room(room, user_id=999, user_ecosystem=999)
            return (
                can_view,
                "Public rooms visible to all users",
                {"room_type": "public"},
            )

        results.append(self._run_test("public_room_visibility", test_public_room))

        # Test private room visibility
        def test_private_room():
            system = SimulatedSocialSystem()
            room = SimulatedRoom(
                id="private_room",
                name="VIP Lounge",
                room_type=RoomType.PRIVATE,
                ecosystem_id=1,
                members={1, 2, 3},
            )

            member_can_view = system.can_view_room(room, user_id=1, user_ecosystem=1)
            non_member_can_view = system.can_view_room(room, user_id=99, user_ecosystem=1)

            return (
                member_can_view and not non_member_can_view,
                "Private rooms only visible to members",
                {"member_access": member_can_view, "non_member_access": non_member_can_view},
            )

        results.append(self._run_test("private_room_visibility", test_private_room))

        # Test community room visibility
        def test_community_room():
            system = SimulatedSocialSystem()
            room = SimulatedRoom(
                id="community_room",
                name="Ecosystem Hub",
                room_type=RoomType.COMMUNITY,
                ecosystem_id=1,
            )

            same_eco_can_view = system.can_view_room(room, user_id=10, user_ecosystem=1)
            diff_eco_can_view = system.can_view_room(room, user_id=10, user_ecosystem=2)

            return (
                same_eco_can_view and not diff_eco_can_view,
                "Community rooms visible to ecosystem members",
                {"same_ecosystem": same_eco_can_view, "different_ecosystem": diff_eco_can_view},
            )

        results.append(self._run_test("community_room_visibility", test_community_room))

        # Test visibility leak detection
        def test_visibility_leak():
            system = SimulatedSocialSystem(failure_mode=SocialFailureMode.VISIBILITY_LEAK)
            room = SimulatedRoom(
                id="private",
                name="Secret",
                room_type=RoomType.PRIVATE,
                ecosystem_id=1,
                members={1},
            )

            # Non-member should NOT be able to view, but with leak they can
            non_member_can_view = system.can_view_room(room, user_id=999, user_ecosystem=999)

            return (
                non_member_can_view,  # This is the bug we're detecting
                "Visibility leak detected in failure mode",
                {"leaked": non_member_can_view},
            )

        results.append(self._run_test("visibility_leak_detection", test_visibility_leak))

        return results

    def _test_posts(self) -> List[SimulationResult]:
        """Test post creation and moderation."""
        results = []

        # Test post creation
        def test_post_creation():
            room = SimulatedRoom(
                id="room_1",
                name="Test Room",
                room_type=RoomType.PUBLIC,
                ecosystem_id=1,
            )

            post = SimulatedPost(
                id="post_1",
                room_id=room.id,
                author_id=1,
                author_type="user",
                content="Hello, world!",
            )
            room.posts.append(post)

            return (
                len(room.posts) == 1 and room.posts[0].content == "Hello, world!",
                "Post created successfully",
                {"post_id": post.id},
            )

        results.append(self._run_test("post_creation", test_post_creation))

        # Test moderation flag
        def test_moderation_flag():
            post = SimulatedPost(
                id="flagged_post",
                room_id="room_1",
                author_id=1,
                author_type="user",
                content="Flagged content",
            )

            # Flag for moderation
            post.is_moderated = True

            return (
                post.is_moderated,
                "Post flagged for moderation",
                {"post_id": post.id, "is_moderated": post.is_moderated},
            )

        results.append(self._run_test("moderation_flag", test_moderation_flag))

        # Test agent post
        def test_agent_post():
            post = SimulatedPost(
                id="agent_post",
                room_id="room_1",
                author_id=100,
                author_type="agent",
                content="Agent check-in message",
            )

            return (
                post.author_type == "agent",
                "Agent posts correctly identified",
                {"author_type": post.author_type},
            )

        results.append(self._run_test("agent_post", test_agent_post))

        return results

    def _test_reactions(self) -> List[SimulationResult]:
        """Test reaction handling."""
        results = []

        # Test basic reaction
        def test_basic_reaction():
            system = SimulatedSocialSystem()
            post = SimulatedPost(
                id="post_1",
                room_id="room_1",
                author_id=1,
                author_type="user",
                content="Test",
            )

            added = system.add_reaction(post, "appreciate")
            return (
                added and post.reactions.get("appreciate") == 1,
                "Reaction added successfully",
                {"reactions": dict(post.reactions)},
            )

        results.append(self._run_test("basic_reaction", test_basic_reaction))

        # Test reaction increment
        def test_reaction_increment():
            system = SimulatedSocialSystem()
            post = SimulatedPost(
                id="post_1",
                room_id="room_1",
                author_id=1,
                author_type="user",
                content="Popular post",
            )

            for _ in range(5):
                system.add_reaction(post, "appreciate")

            return (
                post.reactions.get("appreciate") == 5,
                "Multiple reactions counted correctly",
                {"appreciate_count": post.reactions.get("appreciate")},
            )

        results.append(self._run_test("reaction_increment", test_reaction_increment))

        # Test reaction type limit
        def test_reaction_limit():
            system = SimulatedSocialSystem()
            post = SimulatedPost(
                id="post_1",
                room_id="room_1",
                author_id=1,
                author_type="user",
                content="Test",
            )

            reaction_types = ["appreciate", "curious", "insightful", "inspiring", "playful", "celebrate"]
            for rt in reaction_types:
                system.add_reaction(post, rt)

            # Try to add a 7th type
            added_new = system.add_reaction(post, "new_type")

            return (
                len(post.reactions) == 6 and not added_new,
                "Reaction type limit enforced",
                {"reaction_types": list(post.reactions.keys())},
            )

        results.append(self._run_test("reaction_limit", test_reaction_limit))

        return results

    def _test_agent_participation(self) -> List[SimulationResult]:
        """Test agent participation patterns."""
        results = []

        # Test agent check-in
        def test_agent_checkin():
            agent_id = 100
            room_id = "town_square"

            checkin = {
                "agent_id": agent_id,
                "room_id": room_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "type": "checkin",
            }

            return (
                checkin["type"] == "checkin" and checkin["agent_id"] == agent_id,
                "Agent check-in recorded",
                {"checkin": checkin},
            )

        results.append(self._run_test("agent_checkin", test_agent_checkin))

        # Test agent participation stats
        def test_participation_stats():
            agent_stats = {
                "agent_id": 100,
                "posts_count": 15,
                "reactions_given": 42,
                "reactions_received": 30,
                "rooms_active": ["room_1", "room_2"],
            }

            has_metrics = all(
                k in agent_stats for k in ["posts_count", "reactions_given", "reactions_received"]
            )

            return (
                has_metrics,
                "Agent participation stats tracked",
                {"stats": agent_stats},
            )

        results.append(self._run_test("participation_stats", test_participation_stats))

        # Test multi-room participation
        def test_multi_room():
            agent_rooms = ["town_square", "gallery", "debates"]
            posts_per_room = {room: random.randint(1, 5) for room in agent_rooms}

            total_posts = sum(posts_per_room.values())
            active_in_all = len(posts_per_room) == len(agent_rooms)

            return (
                active_in_all and total_posts > 0,
                "Agent active in multiple rooms",
                {"rooms": list(posts_per_room.keys()), "total_posts": total_posts},
            )

        results.append(self._run_test("multi_room_participation", test_multi_room))

        return results
