import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import ActivityPubActor, ActivityPubRemotePost, SocialPost, UserEcosystemMembership
from modules.services.follow_graph_service import FollowGraphService


class FeedRankingService:
    """Server-side feed assembly and ranking for following/discovery feeds."""

    SUPPORTED_MODES = {
        "following_chronological",
        "following_blended",
        "following_local_only",
        "following_remote_only",
        "ecosystem_blended",
        "global_discover",
        "admin_audit",
    }

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        self.db = db
        self.domain = domain
        self.follow_graph = FollowGraphService(db, domain=domain)
        self.config_manager = CascadingConfigManager(db)

    async def build_feed(
        self,
        *,
        actor: ActivityPubActor,
        ecosystem_id: int,
        page: int = 1,
        page_size: int = 20,
        mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        social_config, _, _ = self.config_manager.get_social_config(ecosystem_id)
        feed_config = self._get_feed_config(social_config)
        active_mode = mode or feed_config.get("default_mode", "following_blended")
        if active_mode not in self.SUPPORTED_MODES:
            active_mode = "following_blended"

        follow_sources = await self.follow_graph.get_followed_feed_sources(actor)
        member_ecosystem_ids = self._get_visible_member_ecosystem_ids(actor)
        candidate_limit = max(page * page_size * 8, 80)
        candidates = self._load_local_candidates(
            mode=active_mode,
            follow_sources=follow_sources,
            member_ecosystem_ids=member_ecosystem_ids,
            allow_cross_ecosystem_public=bool(feed_config.get("allow_cross_ecosystem_public", True)),
            candidate_limit=candidate_limit,
        )
        candidates.extend(
            self._load_remote_candidates(
                actor=actor,
                ecosystem_id=ecosystem_id,
                mode=active_mode,
                follow_sources=follow_sources,
                member_ecosystem_ids=member_ecosystem_ids,
                feed_config=feed_config,
                candidate_limit=candidate_limit,
            )
        )

        scored_items = []
        for candidate in candidates:
            if not self._can_view_candidate(
                candidate,
                actor=actor,
                member_ecosystem_ids=member_ecosystem_ids,
                follow_sources=follow_sources,
                mode=active_mode,
                ecosystem_id=ecosystem_id,
                feed_config=feed_config,
            ):
                continue
            context = self._build_feed_context(candidate, follow_sources, active_mode, ecosystem_id)
            if active_mode.startswith("following") and context["reason"] in {"discover_fallback", "remote_discover_fallback"}:
                include_fallback = bool(
                    feed_config.get("sources", {}).get(
                        "include_public_discover_fallback" if context["source_kind"] == "local" else "include_remote_public_discover_fallback",
                        True,
                    )
                )
                if not include_fallback:
                    continue
            if active_mode == "following_chronological" and context["reason"] == "discover_fallback":
                continue

            scored_items.append(
                {
                    "candidate": candidate,
                    "score": self._score_candidate(
                        candidate,
                        feed_config=feed_config,
                        mode=active_mode,
                        context=context,
                    ),
                    "context": context,
                }
            )

        ranked = self._sort_scored_items(scored_items, active_mode)
        diversified = self._apply_diversity_caps(ranked, feed_config)
        total = len(diversified)
        offset = max(page - 1, 0) * page_size
        page_items = diversified[offset: offset + page_size]

        return {
            "mode": active_mode,
            "items": page_items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": offset + len(page_items) < total,
        }

    def _get_visible_member_ecosystem_ids(self, actor: ActivityPubActor) -> List[int]:
        if actor.actor_type == "user" and actor.actor_id is not None:
            rows = (
                self.db.query(UserEcosystemMembership.ecosystem_id)
                .filter(UserEcosystemMembership.user_id == int(actor.actor_id))
                .all()
            )
            return [int(row.ecosystem_id) for row in rows if getattr(row, "ecosystem_id", None) is not None]
        if actor.actor_type == "agent" and actor.actor_id is not None:
            from modules.models import Agent

            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id)).first()
            if agent and agent.ecosystem_id is not None:
                return [int(agent.ecosystem_id)]
        if actor.actor_type == "ecosystem" and actor.actor_id is not None:
            return [int(actor.actor_id)]
        return []

    def _get_feed_config(self, social_config: Dict[str, Any]) -> Dict[str, Any]:
        feed_config = ((social_config or {}).get("feed") or {}).copy()
        feed_config.setdefault("default_mode", "following_blended")
        feed_config.setdefault("allow_cross_ecosystem_public", True)
        feed_config.setdefault(
            "blend_weights",
            {
                "recency": 0.55,
                "reactions": 0.15,
                "comments": 0.1,
                "shares": 0.05,
                "affinity": 0.1,
                "ecosystem_boost": 0.05,
            },
        )
        feed_config.setdefault("recency_half_life_hours", 24)
        feed_config.setdefault(
            "diversity",
            {"max_posts_per_author": 3, "max_posts_per_ecosystem": 6},
        )
        feed_config.setdefault(
            "sources",
            {
                "include_local_followed_users": True,
                "include_local_followed_agents": True,
                "include_local_followed_ecosystems": True,
                "include_member_ecosystems": True,
                "include_remote_followed_actors": True,
                "include_remote_boosts": False,
                "merge_local_and_remote": True,
                "include_public_discover_fallback": True,
                "include_remote_public_discover_fallback": False,
            },
        )
        feed_config.setdefault(
            "audit",
            {
                "include_remote_cached_posts": True,
                "include_admin_ecosystem_private_posts": True,
                "include_cross_ecosystem_private_social": False,
                "allowed_trust_states": ["normal", "trusted"],
                "allowed_remote_visibilities": ["public", "followers", "unknown"],
            },
        )
        return feed_config

    def _load_local_candidates(
        self,
        *,
        mode: str,
        follow_sources: Dict[str, Any],
        member_ecosystem_ids: List[int],
        allow_cross_ecosystem_public: bool,
        candidate_limit: int,
    ) -> List[Dict[str, Any]]:
        query = self.db.query(SocialPost).filter(SocialPost.parent_post_id == None)  # noqa: E711
        candidate_filter = self._build_local_candidate_filter(
            mode=mode,
            follow_sources=follow_sources,
            member_ecosystem_ids=member_ecosystem_ids,
            allow_cross_ecosystem_public=allow_cross_ecosystem_public,
        )
        if candidate_filter is not None:
            query = query.filter(candidate_filter)

        posts = (
            query.order_by(SocialPost.created_at.desc(), SocialPost.id.desc())
            .limit(candidate_limit)
            .all()
        )
        return [
            {
                "candidate_type": "local_post",
                "record": post,
                "created_at": post.created_at,
                "author_key": (
                    "agent" if post.author_agent_id else "user",
                    int(post.author_agent_id or post.author_user_id or 0),
                ),
                "ecosystem_key": int(post.ecosystem_id or 0),
            }
            for post in posts
        ]

    def _build_local_candidate_filter(
        self,
        *,
        mode: str,
        follow_sources: Dict[str, Any],
        member_ecosystem_ids: List[int],
        allow_cross_ecosystem_public: bool,
    ):
        followed_clauses = []
        if follow_sources.get("user"):
            followed_clauses.append(SocialPost.author_user_id.in_(follow_sources["user"]))
        if follow_sources.get("agent"):
            followed_clauses.append(SocialPost.author_agent_id.in_(follow_sources["agent"]))
        if follow_sources.get("ecosystem"):
            followed_clauses.append(SocialPost.ecosystem_id.in_(follow_sources["ecosystem"]))

        if mode in {"following_chronological", "following_blended", "following_local_only"}:
            if not followed_clauses and not allow_cross_ecosystem_public:
                return SocialPost.id == -1
            if followed_clauses and allow_cross_ecosystem_public:
                return or_(or_(*followed_clauses), SocialPost.visibility == "public")
            if followed_clauses:
                return or_(*followed_clauses)
            return SocialPost.visibility == "public"

        if mode == "ecosystem_blended":
            clauses = []
            if member_ecosystem_ids:
                clauses.append(SocialPost.ecosystem_id.in_(member_ecosystem_ids))
            if followed_clauses:
                clauses.append(or_(*followed_clauses))
            if allow_cross_ecosystem_public:
                clauses.append(SocialPost.visibility == "public")
            return or_(*clauses) if clauses else None

        if mode == "admin_audit":
            return True

        return None

    def _load_remote_candidates(
        self,
        *,
        actor: ActivityPubActor,
        ecosystem_id: int,
        mode: str,
        follow_sources: Dict[str, Any],
        member_ecosystem_ids: List[int],
        feed_config: Dict[str, Any],
        candidate_limit: int,
    ) -> List[Dict[str, Any]]:
        sources = feed_config.get("sources", {})
        audit_config = feed_config.get("audit", {})

        if mode == "following_local_only":
            return []
        if mode != "admin_audit" and not bool(sources.get("merge_local_and_remote", True)) and mode != "following_remote_only":
            return []
        if mode == "admin_audit" and not bool(audit_config.get("include_remote_cached_posts", True)):
            return []

        query = (
            self.db.query(ActivityPubRemotePost)
            .filter(
                ActivityPubRemotePost.in_reply_to_uri == None,  # noqa: E711
                ActivityPubRemotePost.is_deleted == False,  # noqa: E712
                ActivityPubRemotePost.moderation_status == "allowed",
            )
        )

        if mode == "admin_audit":
            allowed_visibilities = audit_config.get("allowed_remote_visibilities", ["public", "followers", "unknown"])
            allowed_trust_states = audit_config.get("allowed_trust_states", ["normal", "trusted"])
            query = query.filter(
                ActivityPubRemotePost.visibility.in_(tuple(allowed_visibilities)),
                ActivityPubRemotePost.trust_state.in_(tuple(allowed_trust_states)),
            )
        else:
            query = query.filter(ActivityPubRemotePost.trust_state.in_(("normal", "trusted")))

        if not bool(sources.get("include_remote_boosts", False)):
            query = query.filter(ActivityPubRemotePost.is_boost == False)  # noqa: E712

        posts = (
            query.order_by(ActivityPubRemotePost.published_at.desc(), ActivityPubRemotePost.id.desc())
            .limit(candidate_limit * 2)
            .all()
        )

        remote_followed_actor_uris = set(follow_sources.get("remote_actor_uris") or [])
        visible_member_ecosystem_ids = set(member_ecosystem_ids or [])
        candidates: List[Dict[str, Any]] = []

        for post in posts:
            received_for_ecosystem_ids = {int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None}
            is_direct_remote_follow = post.remote_actor_uri in remote_followed_actor_uris
            is_boost_of_followed_remote = bool(post.boosted_actor_uri and post.boosted_actor_uri in remote_followed_actor_uris)
            is_member_visible = bool(received_for_ecosystem_ids.intersection(visible_member_ecosystem_ids))
            is_public = post.visibility == "public"

            if mode in {"following_blended", "following_remote_only", "following_chronological"}:
                if is_direct_remote_follow:
                    pass
                elif bool(sources.get("include_remote_boosts", False)) and is_boost_of_followed_remote:
                    pass
                elif bool(sources.get("include_remote_public_discover_fallback", False)) and is_public:
                    pass
                else:
                    continue
            elif mode == "ecosystem_blended":
                if not (is_member_visible or is_direct_remote_follow or is_public):
                    continue
            elif mode == "global_discover":
                if not (is_public and bool(sources.get("include_remote_public_discover_fallback", False))):
                    continue
            elif mode == "admin_audit":
                pass

            candidates.append(
                {
                    "candidate_type": "remote_post",
                    "record": post,
                    "created_at": post.published_at or post.created_at,
                    "author_key": ("remote", post.remote_actor_uri or f"remote:{post.id}"),
                    "ecosystem_key": min(received_for_ecosystem_ids) if received_for_ecosystem_ids else int(ecosystem_id or 0),
                }
            )

        return candidates

    def _can_view_candidate(
        self,
        candidate: Dict[str, Any],
        *,
        actor: ActivityPubActor,
        member_ecosystem_ids: List[int],
        follow_sources: Dict[str, Any],
        mode: str,
        ecosystem_id: int,
        feed_config: Dict[str, Any],
    ) -> bool:
        if candidate["candidate_type"] == "local_post":
            return self._can_view_local_post(
                candidate["record"],
                actor=actor,
                member_ecosystem_ids=member_ecosystem_ids,
                mode=mode,
                ecosystem_id=ecosystem_id,
                feed_config=feed_config,
            )
        return self._can_view_remote_post(
            candidate["record"],
            actor=actor,
            member_ecosystem_ids=member_ecosystem_ids,
            follow_sources=follow_sources,
            mode=mode,
        )

    def _can_view_local_post(
        self,
        post: SocialPost,
        *,
        actor: ActivityPubActor,
        member_ecosystem_ids: List[int],
        mode: str,
        ecosystem_id: int,
        feed_config: Dict[str, Any],
    ) -> bool:
        if mode == "admin_audit":
            audit_config = feed_config.get("audit", {})
            if bool(audit_config.get("include_cross_ecosystem_private_social", False)):
                return True
            if int(post.ecosystem_id or 0) == int(ecosystem_id):
                return True
            return post.visibility == "public"
        if post.visibility == "public":
            return True
        if post.visibility == "ecosystem":
            return int(post.ecosystem_id) in set(member_ecosystem_ids)
        if post.visibility == "private":
            return (
                actor.actor_type == "user"
                and actor.actor_id is not None
                and post.author_user_id == int(actor.actor_id)
            )
        return False

    def _can_view_remote_post(
        self,
        post: ActivityPubRemotePost,
        *,
        actor: ActivityPubActor,
        member_ecosystem_ids: List[int],
        follow_sources: Dict[str, Any],
        mode: str,
    ) -> bool:
        if mode == "admin_audit":
            return True

        received_for_actor_ids = {int(value) for value in (post.received_for_actor_ids or []) if value is not None}
        received_for_ecosystem_ids = {int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None}
        followed_remote_actor_uris = set(follow_sources.get("remote_actor_uris") or [])

        if post.visibility == "public":
            return True
        if post.remote_actor_uri in followed_remote_actor_uris:
            return True
        if actor.id in received_for_actor_ids:
            return True
        if received_for_ecosystem_ids.intersection(set(member_ecosystem_ids)):
            return True
        return False

    def _build_feed_context(
        self,
        candidate: Dict[str, Any],
        follow_sources: Dict[str, Any],
        mode: str,
        ecosystem_id: int,
    ) -> Dict[str, Any]:
        if candidate["candidate_type"] == "remote_post":
            post: ActivityPubRemotePost = candidate["record"]
            followed_remote_actor_uris = set(follow_sources.get("remote_actor_uris") or [])
            if post.remote_actor_uri in followed_remote_actor_uris:
                return {
                    "reason": "followed_remote_actor",
                    "source_actor_type": "remote",
                    "source_actor_id": None,
                    "source_actor_uri": post.remote_actor_uri,
                    "source_kind": "remote",
                    "scope": "audit" if mode == "admin_audit" else "federated",
                    "canonical_url": post.canonical_url,
                }
            if post.boosted_actor_uri and post.boosted_actor_uri in followed_remote_actor_uris:
                return {
                    "reason": "remote_boost_of_followed_actor",
                    "source_actor_type": "remote",
                    "source_actor_id": None,
                    "source_actor_uri": post.boosted_actor_uri,
                    "source_kind": "remote",
                    "scope": "audit" if mode == "admin_audit" else "federated",
                    "canonical_url": post.canonical_url,
                }
            if mode == "admin_audit":
                return {
                    "reason": "admin_audit_scope",
                    "source_actor_type": "remote",
                    "source_actor_id": None,
                    "source_actor_uri": post.remote_actor_uri,
                    "source_kind": "remote",
                    "scope": "audit",
                    "canonical_url": post.canonical_url,
                }
            return {
                "reason": "remote_discover_fallback",
                "source_actor_type": "remote",
                "source_actor_id": None,
                "source_actor_uri": post.remote_actor_uri,
                "source_kind": "remote",
                "scope": "federated",
                "canonical_url": post.canonical_url,
            }

        post: SocialPost = candidate["record"]
        if post.author_user_id and int(post.author_user_id) in set(follow_sources.get("user") or []):
            return {
                "reason": "followed_user",
                "source_actor_type": "user",
                "source_actor_id": int(post.author_user_id),
                "source_kind": "local",
                "scope": "audit" if mode == "admin_audit" else "social",
            }
        if post.author_agent_id and int(post.author_agent_id) in set(follow_sources.get("agent") or []):
            return {
                "reason": "followed_agent",
                "source_actor_type": "agent",
                "source_actor_id": int(post.author_agent_id),
                "source_kind": "local",
                "scope": "audit" if mode == "admin_audit" else "social",
            }
        if post.ecosystem_id and int(post.ecosystem_id) in set(follow_sources.get("ecosystem") or []):
            return {
                "reason": "followed_ecosystem",
                "source_actor_type": "ecosystem",
                "source_actor_id": int(post.ecosystem_id),
                "source_kind": "local",
                "scope": "audit" if mode == "admin_audit" else "social",
            }
        if mode == "admin_audit" and int(post.ecosystem_id or 0) == int(ecosystem_id):
            return {
                "reason": "admin_audit_scope",
                "source_actor_type": "ecosystem",
                "source_actor_id": int(post.ecosystem_id),
                "source_kind": "local",
                "scope": "audit",
            }
        return {
            "reason": "discover_fallback",
            "source_actor_type": "ecosystem",
            "source_actor_id": int(post.ecosystem_id) if post.ecosystem_id else None,
            "source_kind": "local",
            "scope": "social",
        }

    def _score_candidate(
        self,
        candidate: Dict[str, Any],
        *,
        feed_config: Dict[str, Any],
        mode: str,
        context: Dict[str, Any],
    ) -> float:
        record = candidate["record"]
        if mode == "following_chronological":
            created_at = candidate["created_at"]
            return created_at.timestamp() if created_at else 0.0

        weights = feed_config.get("blend_weights", {})
        recency_half_life_hours = float(feed_config.get("recency_half_life_hours", 24) or 24)
        age_seconds = max(
            (datetime.now(timezone.utc) - self._ensure_tz(candidate["created_at"])).total_seconds(),
            0.0,
        )
        half_life_seconds = max(recency_half_life_hours * 3600.0, 1.0)
        recency_score = math.exp(-(math.log(2) * age_seconds / half_life_seconds))

        reaction_counts = getattr(record, "reaction_counts", None) or {}
        reaction_score = sum(float(v or 0) for v in reaction_counts.values())
        comment_score = float(getattr(record, "comment_count", 0) or 0)
        share_score = float(getattr(record, "share_count", 0) or 0)
        affinity_score = 1.0 if context["reason"].startswith("followed_") or context["reason"] == "remote_boost_of_followed_actor" else 0.0
        ecosystem_boost = 1.0 if context["reason"] in {"followed_ecosystem", "admin_audit_scope"} else 0.0

        return (
            float(weights.get("recency", 0.55)) * recency_score
            + float(weights.get("reactions", 0.15)) * math.log1p(reaction_score)
            + float(weights.get("comments", 0.10)) * math.log1p(comment_score)
            + float(weights.get("shares", 0.05)) * math.log1p(share_score)
            + float(weights.get("affinity", 0.10)) * affinity_score
            + float(weights.get("ecosystem_boost", 0.05)) * ecosystem_boost
        )

    def _sort_scored_items(self, scored_items: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
        if mode == "following_chronological":
            return sorted(
                scored_items,
                key=lambda item: (
                    self._ensure_tz(item["candidate"]["created_at"]),
                    int(getattr(item["candidate"]["record"], "id", 0) or 0),
                ),
                reverse=True,
            )
        return sorted(
            scored_items,
            key=lambda item: (
                float(item["score"]),
                self._ensure_tz(item["candidate"]["created_at"]),
                int(getattr(item["candidate"]["record"], "id", 0) or 0),
            ),
            reverse=True,
        )

    def _apply_diversity_caps(
        self,
        ranked_items: List[Dict[str, Any]],
        feed_config: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        diversity = feed_config.get("diversity", {})
        max_posts_per_author = int(diversity.get("max_posts_per_author", 3) or 3)
        max_posts_per_ecosystem = int(diversity.get("max_posts_per_ecosystem", 6) or 6)

        author_counts: Dict[Tuple[str, Any], int] = defaultdict(int)
        ecosystem_counts: Dict[int, int] = defaultdict(int)
        output: List[Dict[str, Any]] = []

        for item in ranked_items:
            candidate = item["candidate"]
            author_key = candidate["author_key"]
            ecosystem_key = candidate["ecosystem_key"]

            if max_posts_per_author > 0 and author_counts[author_key] >= max_posts_per_author:
                continue
            if max_posts_per_ecosystem > 0 and ecosystem_counts[ecosystem_key] >= max_posts_per_ecosystem:
                continue

            author_counts[author_key] += 1
            ecosystem_counts[ecosystem_key] += 1
            output.append(item)

        return output

    def _ensure_tz(self, value: Optional[datetime]) -> datetime:
        if value is None:
            return datetime.fromtimestamp(0, tz=timezone.utc)
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
