"""
Analytics Data Collector for LaborForge

This module provides functions to collect and store analytics data
that will be used by scheduled jobs to populate the analytics tables.
"""

import logging
from datetime import datetime, date, timedelta, timezone
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, desc
from collections import Counter

from modules.database import SessionLocal
from modules.models import (
    PlatformAnalytics, EcosystemAnalytics, AgentAnalytics,
    Conversation, Message, Agent, User, Ecosystem, UserEcosystemMembership
)

logger = logging.getLogger(__name__)


class AnalyticsCollector:
    """Collects analytics data and stores it in the analytics tables."""
    
    def __init__(self):
        self.db = SessionLocal()
    
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def collect_platform_analytics(self, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]:
        """Collect platform-wide analytics data."""
        if target_date is None:
            target_date = date.today()
        
        try:
            # Core metrics
            total_conversations = self.db.query(Conversation).count()
            active_conversations = self.db.query(Conversation).filter_by(status="active").count()
            total_messages = self.db.query(Message).count()
            messages_with_tokens = self.db.query(Message).filter(Message.tokens_used > 0).count()
            total_agents = self.db.query(Agent).count()
            active_agents = self.db.query(Agent).filter_by(enabled=True).count()
            system_agents = self.db.query(Agent).filter_by(is_platform_agent=True).count()
            total_users = self.db.query(User).count()
            total_ecosystems = self.db.query(Ecosystem).count()
            active_ecosystems = self.db.query(Ecosystem).filter_by(is_active=True).count()
            
            # Growth metrics (new items in the last period)
            period_start = self._get_period_start(target_date, time_period)
            new_conversations = self.db.query(Conversation).filter(
                Conversation.created_at >= period_start
            ).count()
            new_messages = self.db.query(Message).filter(
                Message.created_at >= period_start
            ).count()
            new_agents = self.db.query(Agent).filter(
                Agent.created_at >= period_start
            ).count()
            new_users = self.db.query(User).filter(
                User.created_at >= period_start
            ).count()
            
            # Cost metrics
            from modules.services.dashboard_costs_service import DashboardCostsService
            cost_data = DashboardCostsService(self.db).get_costs(scope="platform", ecosystem_id=None, time_range="30d")
            total_cost = float(cost_data.get("known_cost_usd", 0.0) or 0.0)
            cost_by_provider = cost_data.get("cost_by_provider", {}) if cost_data else {}
            cost_by_ecosystem = cost_data.get("cost_by_ecosystem", {}) if cost_data else {}
            
            # Performance metrics (simplified for now)
            avg_response_time = self._calculate_avg_response_time()
            error_rate = self._calculate_error_rate()
            
            analytics_data = {
                "date": target_date,
                "time_period": time_period,
                "total_conversations": total_conversations,
                "active_conversations": active_conversations,
                "total_messages": total_messages,
                "messages_with_tokens": messages_with_tokens,
                "total_agents": total_agents,
                "active_agents": active_agents,
                "system_agents": system_agents,
                "total_users": total_users,
                "total_ecosystems": total_ecosystems,
                "active_ecosystems": active_ecosystems,
                "total_cost": total_cost,
                "cost_by_provider": cost_by_provider,
                "cost_by_ecosystem": cost_by_ecosystem,
                "avg_response_time": avg_response_time,
                "error_rate": error_rate,
                "new_conversations": new_conversations,
                "new_messages": new_messages,
                "new_agents": new_agents,
                "new_users": new_users
            }
            
            # Store in database
            self._store_platform_analytics(analytics_data)
            
            logger.info(f"Collected platform analytics for {target_date}")
            return analytics_data
            
        except Exception as e:
            logger.error(f"Error collecting platform analytics: {e}")
            raise
    
    def collect_ecosystem_analytics(self, ecosystem_id: int, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]:
        """Collect ecosystem-specific analytics data."""
        if target_date is None:
            target_date = date.today()
        
        try:
            # Core metrics for this ecosystem
            total_conversations = self.db.query(Conversation).filter_by(ecosystem_id=ecosystem_id).count()
            active_conversations = self.db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.status == "active"
            ).count()
            total_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id
            ).count()
            messages_with_tokens = self.db.query(Message).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.tokens_used > 0
            ).count()
            total_agents = self.db.query(Agent).filter_by(ecosystem_id=ecosystem_id).count()
            active_agents = self.db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True
            ).count()
            system_agents = self.db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.is_platform_agent == True
            ).count()
            total_users = self.db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem_id).count()
            
            # Growth metrics
            period_start = self._get_period_start(target_date, time_period)
            new_conversations = self.db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.created_at >= period_start
            ).count()
            new_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.created_at >= period_start
            ).count()
            new_agents = self.db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.created_at >= period_start
            ).count()
            new_users = self.db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                UserEcosystemMembership.created_at >= period_start
            ).count()
            
            # Cost metrics for this ecosystem
            from modules.services.dashboard_costs_service import DashboardCostsService
            ecosystem_cost_data = DashboardCostsService(self.db).get_costs(scope="ecosystem", ecosystem_id=ecosystem_id, time_range="30d")
            total_cost = float(ecosystem_cost_data.get("known_cost_usd", 0.0) or 0.0)
            cost_by_provider = ecosystem_cost_data.get("cost_by_provider", {}) if ecosystem_cost_data else {}
            
            # Performance metrics
            avg_response_time = self._calculate_ecosystem_avg_response_time(ecosystem_id)
            error_rate = self._calculate_ecosystem_error_rate(ecosystem_id)
            
            # Popular agents for this ecosystem
            popular_agents = self._get_ecosystem_popular_agents(ecosystem_id)
            
            # Expensive conversations for this ecosystem
            expensive_conversations = self._get_ecosystem_expensive_conversations(ecosystem_id)
            
            analytics_data = {
                "ecosystem_id": ecosystem_id,
                "date": target_date,
                "time_period": time_period,
                "total_conversations": total_conversations,
                "active_conversations": active_conversations,
                "total_messages": total_messages,
                "messages_with_tokens": messages_with_tokens,
                "total_agents": total_agents,
                "active_agents": active_agents,
                "system_agents": system_agents,
                "total_users": total_users,
                "total_cost": total_cost,
                "cost_by_provider": cost_by_provider,
                "avg_response_time": avg_response_time,
                "error_rate": error_rate,
                "new_conversations": new_conversations,
                "new_messages": new_messages,
                "new_agents": new_agents,
                "new_users": new_users,
                "popular_agents": popular_agents,
                "expensive_conversations": expensive_conversations
            }
            
            # Store in database
            self._store_ecosystem_analytics(analytics_data)
            
            logger.info(f"Collected ecosystem analytics for ecosystem {ecosystem_id} on {target_date}")
            return analytics_data
            
        except Exception as e:
            logger.error(f"Error collecting ecosystem analytics for ecosystem {ecosystem_id}: {e}")
            raise
    
    def collect_agent_analytics(self, agent_id: int, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]:
        """Collect agent-specific analytics data."""
        if target_date is None:
            target_date = date.today()
        
        try:
            agent = self.db.query(Agent).filter_by(id=agent_id).first()
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")
            
            # Core metrics for this agent
            conversation_count = self.db.query(Conversation).filter_by(agent_id=agent_id).count()
            message_count = self.db.query(Message).join(Conversation).filter(
                Conversation.agent_id == agent_id
            ).count()
            total_tokens = self.db.query(func.sum(Message.tokens_used)).join(Conversation).filter(
                Conversation.agent_id == agent_id,
                Message.tokens_used > 0
            ).scalar() or 0
            
            # Cost calculation for this agent
            agent_cost = self._calculate_agent_cost(agent_id)
            
            # Performance metrics
            avg_response_time = self._calculate_agent_avg_response_time(agent_id)
            error_rate = self._calculate_agent_error_rate(agent_id)
            success_rate = 100.0 - error_rate if error_rate else 100.0
            
            # Usage metrics
            tools_used = self._get_agent_tools_used(agent_id)
            models_used = self._get_agent_models_used(agent_id)
            
            # Growth metrics
            period_start = self._get_period_start(target_date, time_period)
            new_conversations = self.db.query(Conversation).filter(
                Conversation.agent_id == agent_id,
                Conversation.created_at >= period_start
            ).count()
            new_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.agent_id == agent_id,
                Message.created_at >= period_start
            ).count()
            
            analytics_data = {
                "agent_id": agent_id,
                "agent_name": agent.name,
                "ecosystem_id": agent.ecosystem_id,
                "date": target_date,
                "time_period": time_period,
                # Map to expected keys for analytics_server.py compatibility
                "total_conversations": conversation_count,
                "active_conversations": conversation_count,  # Same as total for single agent view
                "total_messages": message_count,
                "total_tokens": total_tokens,
                "total_cost": agent_cost,
                "avg_response_time": avg_response_time,
                "avg_tokens_per_message": round(total_tokens / message_count, 2) if message_count > 0 else 0,
                "avg_cost_per_conversation": round(agent_cost / conversation_count, 4) if conversation_count > 0 else 0,
                "error_rate": error_rate,
                "success_rate": success_rate,
                "tools_usage": tools_used,
                "models_used": models_used,
                "new_conversations": new_conversations,
                "new_messages": new_messages,
                "conversation_outcomes": {}  # Placeholder for future implementation
            }
            
            # Store in database
            self._store_agent_analytics(analytics_data)
            
            logger.info(f"Collected agent analytics for agent {agent_id} on {target_date}")
            return analytics_data
            
        except Exception as e:
            logger.error(f"Error collecting agent analytics for agent {agent_id}: {e}")
            raise
    
    def collect_all_analytics(self, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]:
        """Collect analytics data for all platforms, ecosystems, and agents."""
        if target_date is None:
            target_date = date.today()
        
        results = {
            "platform": None,
            "ecosystems": [],
            "agents": []
        }
        
        try:
            # Collect platform analytics
            results["platform"] = self.collect_platform_analytics(target_date, time_period)
            
            # Collect ecosystem analytics for all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            for ecosystem in ecosystems:
                try:
                    ecosystem_analytics = self.collect_ecosystem_analytics(ecosystem.id, target_date, time_period)
                    results["ecosystems"].append(ecosystem_analytics)
                except Exception as e:
                    logger.error(f"Failed to collect analytics for ecosystem {ecosystem.id}: {e}")
            
            # Collect agent analytics for all agents
            agents = self.db.query(Agent).all()
            for agent in agents:
                try:
                    agent_analytics = self.collect_agent_analytics(agent.id, target_date, time_period)
                    results["agents"].append(agent_analytics)
                except Exception as e:
                    logger.error(f"Failed to collect analytics for agent {agent.id}: {e}")
            
            logger.info(f"Completed analytics collection for {target_date}")
            return results
            
        except Exception as e:
            logger.error(f"Error in collect_all_analytics: {e}")
            raise
    
    def _get_period_start(self, target_date: date, time_period: str) -> datetime:
        """Get the start of the time period."""
        if time_period == "daily":
            return datetime.combine(target_date, datetime.min.time())
        elif time_period == "weekly":
            # Start of the week (Monday)
            days_since_monday = target_date.weekday()
            week_start = target_date - timedelta(days=days_since_monday)
            return datetime.combine(week_start, datetime.min.time())
        elif time_period == "monthly":
            # Start of the month
            month_start = target_date.replace(day=1)
            return datetime.combine(month_start, datetime.min.time())
        else:
            raise ValueError(f"Unsupported time period: {time_period}")
    
    def _calculate_avg_response_time(self) -> Optional[float]:
        """Calculate average response time across all messages."""
        try:
            avg_time = self.db.query(func.avg(Message.response_time_ms)).filter(
                Message.response_time_ms > 0
            ).scalar()
            return float(avg_time) if avg_time else None
        except Exception as e:
            logger.error(f"Error calculating average response time: {e}")
            return None
    
    def _calculate_error_rate(self) -> float:
        """Calculate error rate based on messages with error_type set."""
        try:
            total_messages = self.db.query(Message).count()
            if total_messages == 0:
                return 0.0

            # Count messages with error_type set (excluding 'none' which means no error)
            error_messages = self.db.query(Message).filter(
                Message.error_type.isnot(None),
                Message.error_type != 'none'
            ).count()

            return round((error_messages / total_messages) * 100, 2)
        except Exception as e:
            logger.error(f"Error calculating error rate: {e}")
            return 0.0
    
    def _calculate_ecosystem_avg_response_time(self, ecosystem_id: int) -> Optional[float]:
        """Calculate average response time for an ecosystem."""
        try:
            avg_time = self.db.query(func.avg(Message.response_time_ms)).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.response_time_ms > 0
            ).scalar()
            return float(avg_time) if avg_time else None
        except Exception as e:
            logger.error(f"Error calculating ecosystem average response time: {e}")
            return None
    
    def _calculate_ecosystem_error_rate(self, ecosystem_id: int) -> float:
        """Calculate error rate for an ecosystem."""
        try:
            total_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id
            ).count()
            if total_messages == 0:
                return 0.0
            
            # Simplified error rate calculation
            return 0.0  # Placeholder
        except Exception as e:
            logger.error(f"Error calculating ecosystem error rate: {e}")
            return 0.0
    
    def _calculate_agent_avg_response_time(self, agent_id: int) -> Optional[float]:
        """Calculate average response time for an agent."""
        try:
            avg_time = self.db.query(func.avg(Message.response_time_ms)).join(Conversation).filter(
                Conversation.agent_id == agent_id,
                Message.response_time_ms > 0
            ).scalar()
            return float(avg_time) if avg_time else None
        except Exception as e:
            logger.error(f"Error calculating agent average response time: {e}")
            return None
    
    def _calculate_agent_error_rate(self, agent_id: int) -> float:
        """Calculate error rate for an agent."""
        try:
            total_messages = self.db.query(Message).join(Conversation).filter(
                Conversation.agent_id == agent_id
            ).count()
            if total_messages == 0:
                return 0.0
            
            # Simplified error rate calculation
            return 0.0  # Placeholder
        except Exception as e:
            logger.error(f"Error calculating agent error rate: {e}")
            return 0.0
    
    def _calculate_agent_cost(self, agent_id: int) -> float:
        """Calculate total cost for an agent."""
        try:
            from sqlalchemy import Float, and_, case, cast, literal
            from modules.models import ProviderModel

            # Compute known USD only (unknown pricing intentionally contributes 0 here).
            total_tokens_expr = cast(Message.tokens_used, Float)
            input_tokens_expr = case(
                (Message.input_tokens.isnot(None), cast(Message.input_tokens, Float)),
                else_=total_tokens_expr * literal(0.7),
            )
            output_tokens_expr = case(
                (Message.output_tokens.isnot(None), cast(Message.output_tokens, Float)),
                else_=total_tokens_expr * literal(0.3),
            )
            has_full_pricing_expr = and_(
                ProviderModel.input_price_per_1m_tokens.isnot(None),
                ProviderModel.output_price_per_1m_tokens.isnot(None),
            )
            cost_expr = (
                (input_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.input_price_per_1m_tokens, Float)
                + (output_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.output_price_per_1m_tokens, Float)
            )

            q = (
                self.db.query(
                    func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).label("known_cost")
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
                    Conversation.agent_id == agent_id,
                    Message.tokens_used.isnot(None),
                    Message.tokens_used > 0,
                )
            )

            return float(q.scalar() or 0.0)
        except Exception as e:
            logger.error(f"Error calculating agent cost: {e}")
            return 0.0
    
    def _get_agent_tools_used(self, agent_id: int) -> List[str]:
        """Get list of tools used by an agent."""
        try:
            tools_used = self.db.query(Message.tools_used).join(Conversation).filter(
                Conversation.agent_id == agent_id,
                Message.tools_used.isnot(None)
            ).all()
            
            all_tools = []
            for tools in tools_used:
                if tools and isinstance(tools, list):
                    all_tools.extend(tools)
            
            return list(set(all_tools))  # Remove duplicates
        except Exception as e:
            logger.error(f"Error getting agent tools used: {e}")
            return []
    
    def _get_agent_models_used(self, agent_id: int) -> List[str]:
        """Get list of models used by an agent."""
        try:
            models_used = self.db.query(Message.model_used).join(Conversation).filter(
                Conversation.agent_id == agent_id,
                Message.model_used.isnot(None)
            ).all()
            
            all_models = [model for model in models_used if model]
            return list(set(all_models))  # Remove duplicates
        except Exception as e:
            logger.error(f"Error getting agent models used: {e}")
            return []
    
    def _get_ecosystem_popular_agents(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Get popular agents for an ecosystem."""
        try:
            popular_agents = self.db.query(
                Agent.id,
                Agent.name,
                func.count(Conversation.id).label('conversation_count')
            ).outerjoin(
                Conversation, Agent.id == Conversation.agent_id
            ).filter(
                Agent.ecosystem_id == ecosystem_id
            ).group_by(
                Agent.id,
                Agent.name
            ).order_by(
                desc(func.count(Conversation.id))
            ).limit(10).all()
            
            return [
                {
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                    "conversation_count": conv_count
                }
                for agent_id, agent_name, conv_count in popular_agents
            ]
        except Exception as e:
            logger.error(f"Error getting ecosystem popular agents: {e}")
            return []
    
    def _get_ecosystem_expensive_conversations(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Get expensive conversations for an ecosystem."""
        try:
            from sqlalchemy import Float, and_, case, cast, literal
            from modules.models import ProviderModel

            total_tokens_expr = cast(Message.tokens_used, Float)
            input_tokens_expr = case(
                (Message.input_tokens.isnot(None), cast(Message.input_tokens, Float)),
                else_=total_tokens_expr * literal(0.7),
            )
            output_tokens_expr = case(
                (Message.output_tokens.isnot(None), cast(Message.output_tokens, Float)),
                else_=total_tokens_expr * literal(0.3),
            )
            has_full_pricing_expr = and_(
                ProviderModel.input_price_per_1m_tokens.isnot(None),
                ProviderModel.output_price_per_1m_tokens.isnot(None),
            )
            cost_expr = (
                (input_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.input_price_per_1m_tokens, Float)
                + (output_tokens_expr / literal(1_000_000.0)) * cast(ProviderModel.output_price_per_1m_tokens, Float)
            )

            expensive_conversations = self.db.query(
                Conversation.id,
                Conversation.title,
                User.username,
                func.count(Message.id).label('message_count'),
                func.sum(Message.tokens_used).label('total_tokens'),
                func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))).label("known_cost_usd"),
            ).outerjoin(
                Message, Conversation.id == Message.conversation_id
            ).join(
                User, Conversation.created_by_user_id == User.id
            ).filter(
                Conversation.ecosystem_id == ecosystem_id
            ).outerjoin(
                ProviderModel,
                and_(
                    ProviderModel.provider == Message.provider_used,
                    ProviderModel.model_name == Message.model_used,
                    ProviderModel.is_available == True,  # noqa: E712
                ),
            ).group_by(
                Conversation.id,
                Conversation.title,
                User.username
            ).having(
                func.count(Message.id) > 0
            ).order_by(
                desc(func.sum(case((has_full_pricing_expr, cost_expr), else_=literal(0.0))))
            ).limit(10).all()
            
            return [
                {
                    "conversation_id": conv_id,
                    "title": title or f"Conversation {conv_id}",
                    "username": username,
                    "message_count": msg_count,
                    "total_tokens": total_tokens or 0,
                    "known_cost_usd": float(known_cost_usd or 0.0),
                }
                for conv_id, title, username, msg_count, total_tokens, known_cost_usd in expensive_conversations
            ]
        except Exception as e:
            logger.error(f"Error getting ecosystem expensive conversations: {e}")
            return []
    
    def _store_platform_analytics(self, data: Dict[str, Any]) -> None:
        """Store platform analytics data in the database."""
        try:
            # Check if record already exists for this date and time period
            existing = self.db.query(PlatformAnalytics).filter(
                PlatformAnalytics.date == data["date"],
                PlatformAnalytics.time_period == data["time_period"]
            ).first()
            
            if existing:
                # Update existing record
                for key, value in data.items():
                    if hasattr(existing, key):
                        setattr(existing, key, value)
                existing.updated_at = datetime.now(timezone.utc)
            else:
                # Create new record
                analytics = PlatformAnalytics(**data)
                self.db.add(analytics)
            
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error storing platform analytics: {e}")
            raise
    
    def _store_ecosystem_analytics(self, data: Dict[str, Any]) -> None:
        """Store ecosystem analytics data in the database."""
        try:
            # Check if record already exists for this ecosystem, date, and time period
            existing = self.db.query(EcosystemAnalytics).filter(
                EcosystemAnalytics.ecosystem_id == data["ecosystem_id"],
                EcosystemAnalytics.date == data["date"],
                EcosystemAnalytics.time_period == data["time_period"]
            ).first()
            
            if existing:
                # Update existing record
                for key, value in data.items():
                    if hasattr(existing, key):
                        setattr(existing, key, value)
                existing.updated_at = datetime.now(timezone.utc)
            else:
                # Create new record
                analytics = EcosystemAnalytics(**data)
                self.db.add(analytics)
            
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error storing ecosystem analytics: {e}")
            raise
    
    def _store_agent_analytics(self, data: Dict[str, Any]) -> None:
        """Store agent analytics data in the database."""
        try:
            # Check if record already exists for this agent, date, and time period
            existing = self.db.query(AgentAnalytics).filter(
                AgentAnalytics.agent_id == data["agent_id"],
                AgentAnalytics.date == data["date"],
                AgentAnalytics.time_period == data["time_period"]
            ).first()
            
            if existing:
                # Update existing record
                for key, value in data.items():
                    if hasattr(existing, key):
                        setattr(existing, key, value)
                existing.updated_at = datetime.now(timezone.utc)
            else:
                # Create new record
                analytics = AgentAnalytics(**data)
                self.db.add(analytics)
            
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error storing agent analytics: {e}")
            raise


# Convenience functions for scheduled jobs
def collect_daily_platform_analytics() -> Dict[str, Any]:
    """Collect daily platform analytics data."""
    collector = AnalyticsCollector()
    return collector.collect_platform_analytics(time_period="daily")


def collect_daily_ecosystem_analytics(ecosystem_id: int) -> Dict[str, Any]:
    """Collect daily ecosystem analytics data."""
    collector = AnalyticsCollector()
    return collector.collect_ecosystem_analytics(ecosystem_id, time_period="daily")


def collect_daily_agent_analytics(agent_id: int) -> Dict[str, Any]:
    """Collect daily agent analytics data."""
    collector = AnalyticsCollector()
    return collector.collect_agent_analytics(agent_id, time_period="daily")


def collect_all_daily_analytics() -> Dict[str, Any]:
    """Collect all daily analytics data."""
    collector = AnalyticsCollector()
    return collector.collect_all_analytics(time_period="daily") 