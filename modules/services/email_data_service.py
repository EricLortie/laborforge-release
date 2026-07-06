"""
Email Data Service

Provides analytics and statistics for email system including
email providers, sent/received messages, and delivery status.

This service consolidates all email-related queries and metrics without
modifying email behavior or sending operations.

Note: Email analytics currently rely on logs and conversation data.
Future enhancement: dedicated EmailAnalytics table for detailed tracking.
"""

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, or_, and_
from datetime import datetime, timedelta, timezone

from modules.models import (
    EmailProvider,
    Conversation,
    Message,
    Agent,
    LogEntry
)
from modules.cascading_config import CascadingConfigManager
from modules.log_handlers_utils import get_logger

logger = get_logger("email_data_service")


class EmailDataService:
    """
    Analytics service for email system.
    
    Provides structured data for dashboards and reports without
    interfering with email sending or receiving operations.
    
    Usage:
        # Platform-level (all ecosystems)
        service = EmailDataService(db)
        stats = service.get_all_stats()
        
        # Ecosystem-level
        service = EmailDataService(db, ecosystem_id=5)
        stats = service.get_all_stats()
    """
    
    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize service.
        
        Args:
            db: Database session (system database)
            ecosystem_id: Optional ecosystem ID for scoped queries
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(self.db)
    
    def _filter_by_ecosystem(self, query, model):
        """Apply ecosystem filter to query if ecosystem_id is set."""
        if self.ecosystem_id:
            return query.filter(model.ecosystem_id == self.ecosystem_id)
        return query
    
    def _filter_by_time_range(self, query, model, time_range: str = "7d", field_name: str = "created_at"):
        """Apply time range filter to query."""
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }
        
        if time_range not in time_map:
            time_range = "7d"
        
        cutoff = datetime.now(timezone.utc) - time_map[time_range]
        field = getattr(model, field_name)
        return query.filter(field >= cutoff)
    
    def get_provider_overview(self) -> Dict[str, Any]:
        """
        Get high-level email provider statistics.
        
        Returns:
            Dictionary with provider counts and types
        """
        # Get email providers
        provider_query = self.db.query(EmailProvider)
        provider_query = self._filter_by_ecosystem(provider_query, EmailProvider)
        
        total_providers = provider_query.count()
        active_providers = provider_query.filter(EmailProvider.is_active == True).count()
        
        # Count by provider type (using provider_name as type identifier)
        provider_types = {}
        for provider in provider_query.all():
            provider_type = provider.provider_name  # e.g., 'smtp', 'sendgrid', 'aws_ses'
            provider_types[provider_type] = provider_types.get(provider_type, 0) + 1
        
        # Count inbound vs outbound capabilities
        inbound_capable = 0
        outbound_capable = 0
        
        for provider in provider_query.all():
            # Check provider capabilities from config
            if provider.inbound_config:
                inbound_capable += 1
            if provider.is_active:  # All active providers are assumed to support outbound
                outbound_capable += 1
        
        return {
            "total_providers": total_providers,
            "active_providers": active_providers,
            "inactive_providers": total_providers - active_providers,
            "provider_types": provider_types,
            "inbound_capable": inbound_capable,
            "outbound_capable": outbound_capable
        }
    
    def get_agent_email_mapping(self) -> Dict[str, Any]:
        """
        Get agents with email addresses configured.
        
        Returns:
            Dictionary with email-enabled agent counts
        """
        # Get agents with email addresses
        agent_query = self.db.query(Agent).filter(Agent.email.isnot(None))
        agent_query = self._filter_by_ecosystem(agent_query, Agent)
        
        total_agents_with_email = agent_query.count()
        active_agents_with_email = agent_query.filter(Agent.enabled == True).count()
        
        # Calculate email integration rate safely
        total_agents_count = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id
        ).count() if self.ecosystem_id else 0
        
        email_integration_rate = 0
        if total_agents_count > 0:
            email_integration_rate = round(
                (total_agents_with_email / total_agents_count * 100),
                2
            )
        
        return {
            "total_agents_with_email": total_agents_with_email,
            "active_agents_with_email": active_agents_with_email,
            "email_integration_rate": email_integration_rate
        }
    
    def get_email_conversation_stats(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get email-related conversation statistics.
        
        Email conversations are identified by:
        - Conversations where agent has an email address
        - Conversations marked with email metadata
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with email conversation counts
        """
        # Get conversations involving agents with email addresses
        email_conv_query = self.db.query(Conversation).join(
            Agent,
            Conversation.agent_id == Agent.id
        ).filter(Agent.email.isnot(None))
        
        email_conv_query = self._filter_by_ecosystem(email_conv_query, Conversation)
        email_conv_query = self._filter_by_time_range(email_conv_query, Conversation, time_range)
        
        total_email_conversations = email_conv_query.count()
        
        # Count active vs completed
        active_email_conversations = email_conv_query.filter(
            Conversation.status == "active"
        ).count()
        
        # Get email message counts (messages in email conversations)
        email_message_count = self.db.query(func.count(Message.id)).join(
            Conversation,
            Message.conversation_id == Conversation.id
        ).join(
            Agent,
            Conversation.agent_id == Agent.id
        ).filter(Agent.email.isnot(None))
        
        if self.ecosystem_id:
            email_message_count = email_message_count.filter(
                Conversation.ecosystem_id == self.ecosystem_id
            )
        
        # Filter by time range on messages
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }
        cutoff = datetime.now(timezone.utc) - time_map.get(time_range, timedelta(days=7))
        email_message_count = email_message_count.filter(Message.created_at >= cutoff)
        
        email_message_count_result = email_message_count.scalar() or 0
        
        return {
            "total_email_conversations": total_email_conversations,
            "active_email_conversations": active_email_conversations,
            "total_email_messages": email_message_count_result,
            "avg_messages_per_conversation": round(
                email_message_count_result / total_email_conversations if total_email_conversations > 0 else 0,
                2
            ),
            "time_range": time_range
        }
    
    def get_email_activity_from_logs(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get email activity from log entries.
        
        This provides approximate email send/receive counts by analyzing logs.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with estimated email activity
        """
        # Query log entries related to email
        log_query = self.db.query(LogEntry).filter(
            or_(
                LogEntry.logger.like("%email%"),
                LogEntry.message.like("%email%"),
                LogEntry.category == "email"
            )
        )
        
        log_query = self._filter_by_ecosystem(log_query, LogEntry)
        log_query = self._filter_by_time_range(log_query, LogEntry, time_range, "timestamp")
        
        # Count email-related log entries
        total_email_logs = log_query.count()
        
        # Count by severity (errors, warnings)
        email_errors = log_query.filter(LogEntry.level >= 40).count()  # ERROR (40) and CRITICAL (50)
        email_warnings = log_query.filter(LogEntry.level == 30).count()  # WARNING (30)
        
        # Try to estimate sent/received from log messages
        sent_estimate = self.db.query(func.count(LogEntry.id)).filter(
            or_(
                LogEntry.message.like("%sent email%"),
                LogEntry.message.like("%email sent%"),
                LogEntry.message.like("%sending email%")
            )
        )
        sent_estimate = self._filter_by_ecosystem(sent_estimate, LogEntry)
        sent_estimate = self._filter_by_time_range(sent_estimate, LogEntry, time_range, "timestamp")
        sent_estimate_result = sent_estimate.scalar() or 0
        
        received_estimate = self.db.query(func.count(LogEntry.id)).filter(
            or_(
                LogEntry.message.like("%received email%"),
                LogEntry.message.like("%email received%"),
                LogEntry.message.like("%processing inbound%")
            )
        )
        received_estimate = self._filter_by_ecosystem(received_estimate, LogEntry)
        received_estimate = self._filter_by_time_range(received_estimate, LogEntry, time_range, "timestamp")
        received_estimate_result = received_estimate.scalar() or 0
        
        return {
            "total_email_logs": total_email_logs,
            "email_errors": email_errors,
            "email_warnings": email_warnings,
            "estimated_emails_sent": sent_estimate_result,
            "estimated_emails_received": received_estimate_result,
            "error_rate": round((email_errors / total_email_logs * 100) if total_email_logs > 0 else 0, 2),
            "time_range": time_range,
            "note": "Estimates based on log analysis. Consider implementing EmailAnalytics table for accurate tracking."
        }
    
    def get_provider_details(self) -> List[Dict[str, Any]]:
        """
        Get detailed information about email providers.
        
        Returns:
            List of provider details
        """
        provider_query = self.db.query(EmailProvider)
        provider_query = self._filter_by_ecosystem(provider_query, EmailProvider)
        
        results = []
        for provider in provider_query.all():
            results.append({
                "provider_id": provider.id,
                "provider_name": provider.provider_name,
                "is_active": provider.is_active,
                "is_default": provider.is_default,
                "supports_inbound": provider.inbound_config is not None,
                "smtp_configured": bool(provider.provider_config.get('smtp_host')) if provider.provider_config else False,
                "created_at": provider.created_at.isoformat() if provider.created_at else None
            })
        
        return results
    
    def get_email_agents(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get agents with most email activity.
        
        Args:
            limit: Maximum number of agents to return
        
        Returns:
            List of agent details with email stats
        """
        # Get agents with email addresses and conversation counts
        agent_stats = self.db.query(
            Agent.id,
            Agent.name,
            Agent.email,
            func.count(Conversation.id).label("conversation_count")
        ).outerjoin(
            Conversation,
            Conversation.agent_id == Agent.id
        ).filter(
            Agent.email.isnot(None)
        )
        
        if self.ecosystem_id:
            agent_stats = agent_stats.filter(Agent.ecosystem_id == self.ecosystem_id)
        
        agent_stats = agent_stats.group_by(
            Agent.id,
            Agent.name,
            Agent.email
        ).order_by(desc("conversation_count")).limit(limit)
        
        results = []
        for row in agent_stats.all():
            results.append({
                "agent_id": row.id,
                "agent_name": row.name,
                "agent_email": row.email,
                "conversation_count": row.conversation_count
            })
        
        return results
    
    def get_email_configuration_status(self) -> Dict[str, Any]:
        """
        Get email configuration status for the ecosystem.
        
        Returns:
            Dictionary with configuration completeness
        """
        if not self.ecosystem_id:
            return {}
        
        try:
            # Check if email provider is configured
            providers = self.get_provider_details()
            has_provider = len(providers) > 0
            has_active_provider = any(p["is_active"] for p in providers)
            has_inbound = any(p["supports_inbound"] for p in providers)
            
            # Check if agents have email addresses
            agents_with_email = self.get_agent_email_mapping()
            has_email_agents = agents_with_email["total_agents_with_email"] > 0
            
            # Overall readiness
            is_ready = has_active_provider and has_email_agents
            
            return {
                "has_provider_configured": has_provider,
                "has_active_provider": has_active_provider,
                "has_inbound_configured": has_inbound,
                "has_agents_with_email": has_email_agents,
                "email_integration_ready": is_ready,
                "provider_count": len(providers),
                "agent_email_count": agents_with_email["total_agents_with_email"]
            }
        except Exception as e:
            logger.warning(f"Error getting email configuration status: {e}")
            return {"error": str(e)}
    
    def get_all_stats(
        self,
        time_range: str = "7d",
        include_providers: bool = True,
        include_agents: bool = True,
        include_configuration: bool = True,
        agent_limit: int = 10
    ) -> Dict[str, Any]:
        """
        Get comprehensive email statistics (all data in one call).
        
        This is the primary method for getting all email data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
            include_providers: Include provider details
            include_agents: Include email agent details
            include_configuration: Include configuration status
            agent_limit: Max agents to return
        
        Returns:
            Comprehensive dictionary with all email statistics
        """
        stats = {
            "provider_overview": self.get_provider_overview(),
            "agent_mapping": self.get_agent_email_mapping(),
            "conversation_stats": self.get_email_conversation_stats(time_range),
            "activity_from_logs": self.get_email_activity_from_logs(time_range),
            "ecosystem_id": self.ecosystem_id,
            "time_range": time_range,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        if include_providers:
            stats["providers"] = self.get_provider_details()
        
        if include_agents:
            stats["email_agents"] = self.get_email_agents(agent_limit)
        
        if include_configuration:
            stats["configuration_status"] = self.get_email_configuration_status()
        
        return stats

