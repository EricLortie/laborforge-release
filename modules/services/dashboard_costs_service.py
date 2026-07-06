from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import Float, and_, case, cast, func, literal, or_
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    Ecosystem,
    Message,
    ProviderModel,
    SearchCost,
    User,
    VideoGenerationCost,
)
from modules.utils import utcnow, parse_time_range

logger = logging.getLogger(__name__)


def _token_split_expr(total_tokens_expr):
    input_tokens_expr = case(
        (Message.input_tokens.isnot(None), cast(Message.input_tokens, Float)),
        else_=cast(total_tokens_expr, Float) * literal(0.7),
    )
    output_tokens_expr = case(
        (Message.output_tokens.isnot(None), cast(Message.output_tokens, Float)),
        else_=cast(total_tokens_expr, Float) * literal(0.3),
    )
    return input_tokens_expr, output_tokens_expr


class DashboardCostsService:
    """
    Computes dashboard-ready costs with first-class "unknown pricing" support.

    This intentionally:
    - returns **known** spend in USD
    - returns unknown counts/units when pricing is missing
    - does not fabricate $0 when pricing is unavailable
    """

    def __init__(self, db: Session):
        self.db = db
        self._ecosystem_cache: Dict[int, str] = {}

    def _get_ecosystem_name(self, eco_id: int) -> str:
        """Get ecosystem name from cache or database."""
        if eco_id in self._ecosystem_cache:
            return self._ecosystem_cache[eco_id]
        # Cache miss - this should be rare if we prefetch
        eco = self.db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
        name = eco.name if eco else str(eco_id)
        self._ecosystem_cache[eco_id] = name
        return name

    def _prefetch_ecosystems(self) -> None:
        """Prefetch all ecosystems to avoid N+1 queries in cost aggregation."""
        ecosystems = self.db.query(Ecosystem.id, Ecosystem.name).all()
        self._ecosystem_cache = {eco.id: eco.name for eco in ecosystems}

    def get_costs(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str = "7d",
    ) -> Dict[str, Any]:
        if scope not in ("platform", "ecosystem"):
            raise ValueError("scope must be 'platform' or 'ecosystem'")

        # Prefetch ecosystems to avoid O(n) queries in cost aggregation loops
        if scope == "platform":
            self._prefetch_ecosystems()

        window = parse_time_range(time_range)
        start = utcnow() - window

        costs_by_provider: Dict[str, float] = {}
        costs_by_ecosystem: Dict[str, float] = {}
        unknown_units_by_type: Dict[str, float] = {}
        unknown_cost_count = 0
        known_total = 0.0

        # -----------------------------
        # LLM costs (derived from pricing catalog)
        # -----------------------------
        provider_expr = func.coalesce(Message.provider_used, literal("unknown"))
        total_tokens_expr = cast(Message.tokens_used, Float)
        input_tokens_expr, output_tokens_expr = _token_split_expr(total_tokens_expr)

        has_full_pricing_expr = and_(
            ProviderModel.input_price_per_1m_tokens.isnot(None),
            ProviderModel.output_price_per_1m_tokens.isnot(None),
        )

        cost_expr = (
            (input_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.input_price_per_1m_tokens, Float)
            + (output_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.output_price_per_1m_tokens, Float)
        )

        llm_base = (
            self.db.query(
                provider_expr.label("provider"),
                Conversation.ecosystem_id.label("ecosystem_id"),
                func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).label("known_cost"),
                func.sum(case((has_full_pricing_expr, literal(0)), else_=literal(1))).label("unknown_count"),
                func.sum(
                    case((has_full_pricing_expr, literal(0.0)), else_=(input_tokens_expr + output_tokens_expr))
                ).label("unknown_tokens"),
            )
            .select_from(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .outerjoin(
                ProviderModel,
                and_(
                    ProviderModel.provider == Message.provider_used,
                    ProviderModel.model_name == Message.model_used,
                    ProviderModel.is_available == True,  # noqa: E712
                ),
            )
            .filter(
                Message.created_at >= start,
                Message.tokens_used.isnot(None),
                Message.tokens_used > 0,
            )
        )

        if scope == "ecosystem":
            llm_base = llm_base.filter(Conversation.ecosystem_id == ecosystem_id)

        llm_rows = llm_base.group_by(provider_expr, Conversation.ecosystem_id).all()
        for r in llm_rows:
            provider = str(r.provider)
            eco_id = int(r.ecosystem_id or 0)
            known = float(r.known_cost or 0.0)
            ucount = int(r.unknown_count or 0)
            utokens = float(r.unknown_tokens or 0.0)

            if known > 0:
                costs_by_provider[provider] = costs_by_provider.get(provider, 0.0) + known
                known_total += known

                if scope == "platform" and eco_id:
                    eco_key = self._get_ecosystem_name(eco_id)
                    costs_by_ecosystem[eco_key] = costs_by_ecosystem.get(eco_key, 0.0) + known

            if ucount > 0:
                unknown_cost_count += ucount
                unknown_units_by_type["llm_tokens"] = unknown_units_by_type.get("llm_tokens", 0.0) + utokens

        # -----------------------------
        # Search costs (explicit)
        # -----------------------------
        search_q = self.db.query(SearchCost).filter(SearchCost.created_at >= start)
        if scope == "ecosystem":
            search_q = search_q.filter(SearchCost.ecosystem_id == ecosystem_id)

        for provider, eco_id, cost_sum in (
            search_q.with_entities(SearchCost.provider, SearchCost.ecosystem_id, func.sum(SearchCost.cost))
            .group_by(SearchCost.provider, SearchCost.ecosystem_id)
            .all()
        ):
            if not provider:
                continue
            c = float(cost_sum or 0.0)
            if c <= 0:
                continue
            costs_by_provider[provider] = costs_by_provider.get(provider, 0.0) + c
            known_total += c

            if scope == "platform" and eco_id:
                eco_key = self._get_ecosystem_name(eco_id)
                costs_by_ecosystem[eco_key] = costs_by_ecosystem.get(eco_key, 0.0) + c

        # -----------------------------
        # Video costs (explicit)
        # -----------------------------
        video_q = self.db.query(VideoGenerationCost).filter(VideoGenerationCost.created_at >= start)
        if scope == "ecosystem":
            video_q = video_q.filter(VideoGenerationCost.ecosystem_id == ecosystem_id)

        for provider, eco_id, cost_sum in (
            video_q.with_entities(VideoGenerationCost.provider, VideoGenerationCost.ecosystem_id, func.sum(VideoGenerationCost.cost))
            .group_by(VideoGenerationCost.provider, VideoGenerationCost.ecosystem_id)
            .all()
        ):
            if not provider:
                continue
            c = float(cost_sum or 0.0)
            if c <= 0:
                continue
            costs_by_provider[provider] = costs_by_provider.get(provider, 0.0) + c
            known_total += c

            if scope == "platform" and eco_id:
                eco_key = self._get_ecosystem_name(eco_id)
                costs_by_ecosystem[eco_key] = costs_by_ecosystem.get(eco_key, 0.0) + c

        # -----------------------------
        # Agent-level cost breakdown (LLM costs)
        # -----------------------------
        costs_by_agent: Dict[str, float] = {}

        agent_cost_base = (
            self.db.query(
                Conversation.agent_id.label("agent_id"),
                Agent.name.label("agent_name"),
                Agent.slug.label("agent_slug"),
                func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).label("agent_cost"),
            )
            .select_from(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .join(Agent, Conversation.agent_id == Agent.id)
            .outerjoin(
                ProviderModel,
                and_(
                    ProviderModel.provider == Message.provider_used,
                    ProviderModel.model_name == Message.model_used,
                    ProviderModel.is_available == True,  # noqa: E712
                ),
            )
            .filter(
                Message.created_at >= start,
                Message.tokens_used.isnot(None),
                Message.tokens_used > 0,
                Conversation.agent_id.isnot(None),
            )
        )

        if scope == "ecosystem":
            agent_cost_base = agent_cost_base.filter(Conversation.ecosystem_id == ecosystem_id)

        agent_cost_rows = (
            agent_cost_base
            .group_by(Conversation.agent_id, Agent.name, Agent.slug)
            .all()
        )

        for r in agent_cost_rows:
            agent_cost = float(r.agent_cost or 0.0)
            if agent_cost > 0:
                # Use agent slug as key (more stable than name)
                agent_key = r.agent_slug or f"agent_{r.agent_id}"
                costs_by_agent[agent_key] = agent_cost

        return {
            # Back-compat fields
            "total_cost": float(known_total),
            "cost_by_provider": costs_by_provider,
            "cost_by_ecosystem": costs_by_ecosystem if scope == "platform" else {},
            "cost_by_agent": costs_by_agent,
            # Gold standard additions
            "known_cost_usd": float(known_total),
            "unknown_cost_count": int(unknown_cost_count),
            "unknown_units_by_type": unknown_units_by_type,
            "time_range": time_range,
            "calculated_at": utcnow().isoformat(),
        }

    def get_expensive_conversations(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str = "7d",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """
        Return top conversations by **known** LLM cost in the given time window.
        Unknown pricing conversations are naturally undercounted (by design) and should be handled
        via the Unknown cost counters elsewhere.
        """
        window = parse_time_range(time_range)
        start = utcnow() - window

        total_tokens_expr = cast(Message.tokens_used, Float)
        input_tokens_expr, output_tokens_expr = _token_split_expr(total_tokens_expr)

        has_full_pricing_expr = and_(
            ProviderModel.input_price_per_1m_tokens.isnot(None),
            ProviderModel.output_price_per_1m_tokens.isnot(None),
        )

        cost_expr = (
            (input_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.input_price_per_1m_tokens, Float)
            + (output_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.output_price_per_1m_tokens, Float)
        )

        base = (
            self.db.query(
                Conversation.id.label("conversation_id"),
                Conversation.title.label("title"),
                Conversation.ecosystem_id.label("ecosystem_id"),
                func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).label("total_cost"),
                func.sum(case((Message.tokens_used.isnot(None), cast(Message.tokens_used, Float)), else_=literal(0.0))).label("total_tokens"),
                func.count(Message.id).label("message_count"),
                User.username.label("username"),
                Ecosystem.name.label("ecosystem_name"),
                Ecosystem.slug.label("ecosystem_slug"),
            )
            .select_from(Conversation)
            .join(Message, Message.conversation_id == Conversation.id)
            .outerjoin(User, Conversation.created_by_user_id == User.id)
            .join(Ecosystem, Conversation.ecosystem_id == Ecosystem.id)
            .outerjoin(
                ProviderModel,
                and_(
                    ProviderModel.provider == Message.provider_used,
                    ProviderModel.model_name == Message.model_used,
                    ProviderModel.is_available == True,  # noqa: E712
                ),
            )
            .filter(
                Message.created_at >= start,
                Message.tokens_used.isnot(None),
                Message.tokens_used > 0,
            )
            .group_by(
                Conversation.id,
                Conversation.title,
                Conversation.ecosystem_id,
                User.username,
                Ecosystem.name,
                Ecosystem.slug,
            )
            .order_by(func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).desc())
        )

        if scope == "ecosystem" and ecosystem_id is not None:
            base = base.filter(Conversation.ecosystem_id == ecosystem_id)

        # Apply limit after all filters (SQLAlchemy forbids adding filters after limit/offset)
        base = base.limit(limit)

        rows = base.all()
        results: list[dict[str, Any]] = []
        for r in rows:
            total_cost = float(r.total_cost or 0.0)
            # Skip zero-cost rows to avoid noisy "top" lists when pricing isn't present
            if total_cost <= 0:
                continue
            entry = {
                "conversation_id": int(r.conversation_id),
                "title": r.title or f"Conversation #{int(r.conversation_id)}",
                "username": r.username or "System",
                "total_tokens": int(float(r.total_tokens or 0.0)),
                "message_count": int(r.message_count or 0),
                "total_cost": total_cost,
                "data_point": time_range,
            }
            if scope == "platform":
                entry.update(
                    {
                        "ecosystem_id": int(r.ecosystem_id or 0),
                        "ecosystem_name": r.ecosystem_name,
                        "ecosystem_slug": r.ecosystem_slug,
                    }
                )
            results.append(entry)

        return results

    def get_extended_token_metrics(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str = "7d",
    ) -> Dict[str, Any]:
        """
        Return extended token metrics (2026-02) that capture hidden costs:
        - reasoning_tokens: Chain-of-thought tokens (o1, o3, DeepSeek R1)
        - cache_read_tokens: Tokens served from cache (cost savings)
        - cache_creation_tokens: Tokens written to cache (higher initial cost)
        - audio_tokens: Audio processing tokens
        - retry_tokens: Tokens consumed by failed attempts
        - context_tokens: Total context size including history

        These metrics help identify:
        - Wasted spend (retry_tokens)
        - Cache efficiency (cache_read vs cache_creation ratio)
        - Context bloat (context_tokens growth over time)
        - Hidden reasoning costs (reasoning_tokens)
        """
        if scope not in ("platform", "ecosystem"):
            raise ValueError("scope must be 'platform' or 'ecosystem'")

        window = parse_time_range(time_range)
        start = utcnow() - window

        base_query = (
            self.db.query(
                func.sum(case((Message.reasoning_tokens.isnot(None), Message.reasoning_tokens), else_=0)).label("reasoning_tokens"),
                func.sum(case((Message.cache_read_tokens.isnot(None), Message.cache_read_tokens), else_=0)).label("cache_read_tokens"),
                func.sum(case((Message.cache_creation_tokens.isnot(None), Message.cache_creation_tokens), else_=0)).label("cache_creation_tokens"),
                func.sum(case((Message.audio_tokens.isnot(None), Message.audio_tokens), else_=0)).label("audio_tokens"),
                func.sum(case((Message.retry_tokens.isnot(None), Message.retry_tokens), else_=0)).label("retry_tokens"),
                func.sum(case((Message.context_tokens.isnot(None), Message.context_tokens), else_=0)).label("context_tokens_total"),
                func.avg(case((Message.context_tokens.isnot(None), Message.context_tokens), else_=None)).label("context_tokens_avg"),
                func.max(case((Message.context_tokens.isnot(None), Message.context_tokens), else_=0)).label("context_tokens_max"),
                func.sum(case((Message.input_tokens.isnot(None), Message.input_tokens), else_=0)).label("input_tokens"),
                func.sum(case((Message.output_tokens.isnot(None), Message.output_tokens), else_=0)).label("output_tokens"),
                func.count(Message.id).label("message_count"),
            )
            .select_from(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .filter(
                Message.created_at >= start,
                Message.role == "assistant",  # Only assistant messages have these metrics
            )
        )

        if scope == "ecosystem" and ecosystem_id is not None:
            base_query = base_query.filter(Conversation.ecosystem_id == ecosystem_id)

        row = base_query.one()

        # Calculate derived metrics
        input_tokens = int(row.input_tokens or 0)
        output_tokens = int(row.output_tokens or 0)
        total_standard_tokens = input_tokens + output_tokens
        retry_tokens = int(row.retry_tokens or 0)
        cache_read = int(row.cache_read_tokens or 0)
        cache_creation = int(row.cache_creation_tokens or 0)
        cache_total = cache_read + cache_creation

        # Cache hit ratio: how often are we hitting cache vs creating
        cache_hit_ratio = 0.0
        if cache_total > 0:
            cache_hit_ratio = cache_read / cache_total

        # Retry waste ratio: what % of tokens were wasted on retries
        retry_waste_ratio = 0.0
        if total_standard_tokens > 0:
            retry_waste_ratio = retry_tokens / total_standard_tokens

        return {
            # Raw counts
            "reasoning_tokens": int(row.reasoning_tokens or 0),
            "cache_read_tokens": cache_read,
            "cache_creation_tokens": cache_creation,
            "audio_tokens": int(row.audio_tokens or 0),
            "retry_tokens": retry_tokens,
            "context_tokens_total": int(row.context_tokens_total or 0),
            "context_tokens_avg": float(row.context_tokens_avg or 0),
            "context_tokens_max": int(row.context_tokens_max or 0),
            # Standard tokens for reference
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "message_count": int(row.message_count or 0),
            # Derived metrics
            "cache_hit_ratio": round(cache_hit_ratio, 4),
            "retry_waste_ratio": round(retry_waste_ratio, 4),
            # Metadata
            "time_range": time_range,
            "calculated_at": utcnow().isoformat(),
        }


