"""
Security MCP Server Implementation

Provides security analysis and management tools for Guard agent
and security monitoring workflows.

Tools:
- analyze_conversation_security: Full security analysis of a conversation
- get_user_risk_profile: Get a user's security risk profile
- check_threat_patterns: Analyze threat patterns across conversations
- create_security_incident: Log a security incident for review
- apply_user_restriction: Apply temporary restrictions to a user
- get_security_stats: Get platform security statistics
"""

import logging
import logging as std_logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class SecurityServer(BaseMCPServer):
    """
    MCP Security Server for Guard agent and security monitoring.

    Provides tools for:
    - Analyzing conversation security
    - Managing user risk profiles
    - Detecting threat patterns
    - Creating and managing security incidents
    - Applying user restrictions
    """

    SERVER_NAME = "security-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Security analysis and management tools for Guard agent"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the security server."""
        super().__init__(config)
        logger.info(f"SecurityServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    @mcp_tool(
        name="analyze_conversation_security",
        description="Perform a full security analysis of a conversation, checking for threats, manipulation attempts, and policy violations.",
        action_cost=3,
        title="Analyze Conversation Security",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _analyze_conversation_security(
        self,
        target_conversation_id: int,
        include_message_history: bool = True,
        max_messages: int = 50,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Analyze a conversation for security concerns.

        Args:
            target_conversation_id: ID of the conversation to analyze
            include_message_history: Whether to analyze message history
            max_messages: Maximum messages to analyze
            ecosystem_id: Ecosystem context (injected)

        Returns:
            Security analysis report
        """
        # Validate ecosystem_id - security tools should not have defaults
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required for security analysis"}

        db = self._get_db_session()
        try:
            from modules.models import Conversation, Message
            from modules.security import (
                get_deterministic_checker,
                get_user_risk_profile,
            )

            # Get conversation with ecosystem validation
            conversation = db.query(Conversation).filter(
                Conversation.id == target_conversation_id,
                Conversation.ecosystem_id == ecosystem_id,
            ).first()

            if not conversation:
                return {"status": "error", "error": f"Conversation {target_conversation_id} not found"}

            analysis = {
                "conversation_id": target_conversation_id,
                "ecosystem_id": conversation.ecosystem_id,
                "agent_id": conversation.agent_id,
                "conversation_type": conversation.conversation_type,
                "analyzed_at": datetime.now(timezone.utc).isoformat(),
                "issues_found": [],
                "risk_level": "low",
                "recommendations": [],
            }

            if include_message_history:
                # Get recent messages
                messages = (
                    db.query(Message)
                    .filter(Message.conversation_id == target_conversation_id)
                    .order_by(Message.created_at.desc())
                    .limit(max_messages)
                    .all()
                )

                checker = get_deterministic_checker()
                total_issues = 0
                high_severity_count = 0

                for msg in messages:
                    if msg.role == "user" and msg.content:
                        result = checker.check(
                            content=msg.content,
                            user_id=msg.sender_id,
                            conversation_id=target_conversation_id,
                        )
                        if result.issues:
                            total_issues += len(result.issues)
                            for issue in result.issues:
                                if issue.severity.value >= 3:  # HIGH or CRITICAL
                                    high_severity_count += 1
                                    analysis["issues_found"].append({
                                        "message_id": msg.id,
                                        "issue_type": issue.issue_type.value,
                                        "severity": issue.severity.name,
                                        "timestamp": msg.created_at.isoformat(),
                                    })

                analysis["messages_analyzed"] = len(messages)
                analysis["total_issues"] = total_issues
                analysis["high_severity_issues"] = high_severity_count

                # Determine risk level
                if high_severity_count >= 3:
                    analysis["risk_level"] = "critical"
                    analysis["recommendations"].append("Consider restricting user access")
                elif high_severity_count >= 1:
                    analysis["risk_level"] = "high"
                    analysis["recommendations"].append("Monitor this conversation closely")
                elif total_issues >= 5:
                    analysis["risk_level"] = "medium"
                    analysis["recommendations"].append("Review flagged messages")

            # Get user risk profile if user exists
            if conversation.created_by_user_id:
                profile = get_user_risk_profile(db, conversation.created_by_user_id, conversation.ecosystem_id)
                analysis["user_risk_profile"] = profile.to_dict()

            return {"status": "success", "analysis": analysis}

        except Exception as e:
            logger.error(f"Error analyzing conversation {target_conversation_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_user_risk_profile",
        description="Get the security risk profile for a user, including violation history and risk level.",
        action_cost=1,
        title="Get User Risk Profile",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_user_risk_profile(
        self,
        target_user_id: int,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get a user's security risk profile.

        Args:
            target_user_id: ID of the user to get risk profile for
            ecosystem_id: Ecosystem context (injected)

        Returns:
            User risk profile
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.security import get_user_risk_profile

            profile = get_user_risk_profile(db, target_user_id, ecosystem_id)
            return {
                "status": "success",
                "profile": profile.to_dict(),
            }

        except Exception as e:
            logger.error(f"Error getting risk profile for user {target_user_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="check_threat_patterns",
        description="Analyze threat patterns across multiple conversations to identify coordinated attacks or emerging threats.",
        action_cost=5,
        title="Check Threat Patterns",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _check_threat_patterns(
        self,
        ecosystem_id: Optional[int] = None,
        hours: int = 24,
        min_occurrences: int = 3,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Check for threat patterns across conversations.

        Args:
            ecosystem_id: Ecosystem to analyze (required)
            hours: Time window to analyze (default: 24 hours)
            min_occurrences: Minimum pattern occurrences to report

        Returns:
            Threat pattern analysis
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required for threat pattern analysis"}

        db = self._get_db_session()
        try:
            from modules.models import Message, Conversation
            from modules.security import get_deterministic_checker
            from collections import Counter

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Get recent user messages within this ecosystem
            messages = (
                db.query(Message)
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(
                    Message.created_at >= cutoff,
                    Message.role == "user",
                    Conversation.ecosystem_id == ecosystem_id,
                )
                .limit(1000)
                .all()
            )

            checker = get_deterministic_checker()
            issue_types: Counter = Counter()
            user_violations: Counter = Counter()
            patterns: List[Dict] = []

            for msg in messages:
                if msg.content:
                    result = checker.check(msg.content, user_id=msg.sender_id)
                    for issue in result.issues:
                        issue_types[issue.issue_type.value] += 1
                        if msg.sender_id:
                            user_violations[msg.sender_id] += 1

            # Build pattern report
            for issue_type, count in issue_types.most_common():
                if count >= min_occurrences:
                    patterns.append({
                        "pattern_type": issue_type,
                        "occurrences": count,
                        "severity": "high" if count > 10 else "medium",
                    })

            # Identify repeat offenders
            repeat_offenders = [
                {"user_id": uid, "violation_count": count}
                for uid, count in user_violations.most_common(10)
                if count >= min_occurrences
            ]

            return {
                "status": "success",
                "analysis": {
                    "time_window_hours": hours,
                    "messages_analyzed": len(messages),
                    "patterns_detected": patterns,
                    "repeat_offenders": repeat_offenders,
                    "analyzed_at": datetime.now(timezone.utc).isoformat(),
                },
            }

        except Exception as e:
            logger.error(f"Error checking threat patterns: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_security_incident",
        description="Create a security incident record for tracking and human review.",
        action_cost=2,
        title="Create Security Incident",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_security_incident(
        self,
        incident_type: str,
        severity: str,
        description: str,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Create a security incident for tracking.

        Args:
            incident_type: Type of incident (e.g., "jailbreak_attempt", "harassment")
            severity: Severity level ("low", "medium", "high", "critical")
            description: Description of the incident
            conversation_id: Related conversation ID
            user_id: Related user ID
            ecosystem_id: Ecosystem context (required)
            agent_id: Related agent ID

        Returns:
            Created incident details
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required to create security incident"}

        db = self._get_db_session()
        try:
            from modules.models import LogEntry
            from modules.security.models import ThreatSeverity

            # Map severity string to enum
            severity_map = {
                "low": ThreatSeverity.LOW,
                "medium": ThreatSeverity.MEDIUM,
                "high": ThreatSeverity.HIGH,
                "critical": ThreatSeverity.CRITICAL,
            }
            threat_severity = severity_map.get(severity.lower(), ThreatSeverity.MEDIUM)

            # LogEntry: numeric level, log_id, timestamp, JSON in `context` (see _models_core.LogEntry)
            numeric_level = (
                std_logging.WARNING if threat_severity.value < 3 else std_logging.ERROR
            )
            severity_label = {1: "low", 2: "medium", 3: "high", 4: "critical"}.get(
                int(threat_severity.value) if threat_severity.value is not None else 2, "medium"
            )
            log_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            log_entry = LogEntry(
                log_id=log_id,
                timestamp=now,
                level=numeric_level,
                message=f"Security Incident: {incident_type}",
                logger="mcp.security",
                category="security_incident",
                severity=severity_label,
                error_type=incident_type,
                ecosystem_id=ecosystem_id,
                log_scope="ecosystem",
                tenant_isolated=True,
                conversation_id=conversation_id,
                user_id=user_id,
                agent_id=agent_id,
                operation_name="create_security_incident",
                has_details=True,
                success=False,
                context={
                    "incident_type": incident_type,
                    "severity": severity,
                    "description": description,
                    "created_by": "guard_agent",
                    "status": "open",
                },
            )
            db.add(log_entry)
            db.commit()
            db.refresh(log_entry)

            logger.info(
                f"[SECURITY] Created incident: type={incident_type}, severity={severity}, "
                f"log_id={log_entry.id}"
            )

            return {
                "status": "success",
                "incident": {
                    "id": log_entry.id,
                    "log_id": log_entry.log_id,
                    "incident_type": incident_type,
                    "severity": severity,
                    "description": description,
                    "created_at": log_entry.timestamp.isoformat() if log_entry.timestamp else None,
                },
            }

        except Exception as e:
            logger.error(f"Error creating security incident: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_security_incidents",
        description="List recent security incidents (LogEntry rows with category='security_incident'). Filterable by severity, incident_type, ecosystem, subject (user/agent), and time window. Read-only; pairs with create_security_incident for full incident lifecycle.",
        action_cost=1,
        title="List Security Incidents",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_security_incidents(
        self,
        severity: Optional[str] = None,
        incident_type: Optional[str] = None,
        subject_user_id: Optional[int] = None,
        subject_agent_id: Optional[int] = None,
        since_hours: int = 168,  # default = 7 days
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        List security incidents matching the supplied filters.

        Incidents are stored as LogEntry rows with category='security_incident'
        (see create_security_incident). This tool is the read-side counterpart
        for triage, audit, and pattern detection.

        Args:
            severity: Filter by severity label ("low", "medium", "high", "critical")
            incident_type: Filter by incident_type string (matches LogEntry.error_type)
            subject_user_id: Restrict to incidents involving a specific user
            subject_agent_id: Restrict to incidents involving a specific agent
            since_hours: Lookback window in hours (default 168 = 7 days)
            limit: Max number of incidents to return (default 50, capped at 500)
            ecosystem_id: Required for tenant-scoped triage; omit only for
                          platform-wide audits (admin scope)

        Returns:
            status, total_matched, incidents (list of {id, log_id, incident_type,
            severity, description, conversation_id, user_id, agent_id, ecosystem_id,
            created_at, status})
        """
        if ecosystem_id is None:
            return {
                "status": "error",
                "error": "ecosystem_id is required (use a platform-scope id only for cross-tenant audits)",
            }

        # Cap limit to prevent runaway queries
        limit = max(1, min(int(limit), 500))
        since_hours = max(1, int(since_hours))

        db = self._get_db_session()
        try:
            from modules.models import LogEntry

            cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

            q = db.query(LogEntry).filter(
                LogEntry.category == "security_incident",
                LogEntry.timestamp >= cutoff,
            )

            # Tenant scope: respect ecosystem unless caller is reading platform-wide
            # (use ecosystem_id == 1 / admin to mean platform-wide here, matching
            # the rest of the security server's auth model)
            if ecosystem_id and ecosystem_id != 1:
                q = q.filter(LogEntry.ecosystem_id == ecosystem_id)

            if severity:
                q = q.filter(LogEntry.severity == severity.lower())
            if incident_type:
                q = q.filter(LogEntry.error_type == incident_type)
            if subject_user_id:
                q = q.filter(LogEntry.user_id == subject_user_id)
            if subject_agent_id:
                q = q.filter(LogEntry.agent_id == subject_agent_id)

            q = q.order_by(LogEntry.timestamp.desc()).limit(limit)
            rows = q.all()

            incidents = []
            for row in rows:
                ctx = row.context or {}
                incidents.append({
                    "id": row.id,
                    "log_id": row.log_id,
                    "incident_type": row.error_type or ctx.get("incident_type"),
                    "severity": row.severity or ctx.get("severity"),
                    "description": ctx.get("description") or row.message,
                    "conversation_id": row.conversation_id,
                    "user_id": row.user_id,
                    "agent_id": row.agent_id,
                    "ecosystem_id": row.ecosystem_id,
                    "created_at": row.timestamp.isoformat() if row.timestamp else None,
                    "status": ctx.get("status", "open"),
                    "created_by": ctx.get("created_by"),
                })

            return {
                "status": "success",
                "filter": {
                    "severity": severity,
                    "incident_type": incident_type,
                    "subject_user_id": subject_user_id,
                    "subject_agent_id": subject_agent_id,
                    "since_hours": since_hours,
                    "limit": limit,
                    "ecosystem_id": ecosystem_id,
                },
                "total_matched": len(incidents),
                "incidents": incidents,
            }

        except Exception as e:
            logger.error(f"list_security_incidents failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="apply_user_restriction",
        description="Apply a temporary restriction to a user's account. Use with caution.",
        action_cost=5,
        title="Apply User Restriction",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _apply_user_restriction(
        self,
        target_user_id: int,
        restriction_type: str,
        reason: str,
        duration_hours: int = 24,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Apply a temporary restriction to a user.

        Args:
            target_user_id: ID of the user to restrict
            restriction_type: Type of restriction ("rate_limit", "message_review", "conversation_block")
            reason: Reason for the restriction
            duration_hours: Duration of the restriction in hours
            ecosystem_id: Ecosystem context (injected)

        Returns:
            Restriction details
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required to apply user restrictions"}

        db = self._get_db_session()
        try:
            from modules.models import User

            user = db.query(User).filter(User.id == target_user_id).first()
            if not user:
                return {"status": "error", "error": f"User {target_user_id} not found"}

            # Store restriction in user metadata
            user_metadata = user.user_metadata or {}
            restrictions = user_metadata.get("security_restrictions", [])

            restriction = {
                "type": restriction_type,
                "reason": reason,
                "applied_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=duration_hours)).isoformat(),
                "applied_by": "guard_agent",
            }
            restrictions.append(restriction)

            user_metadata["security_restrictions"] = restrictions
            user.user_metadata = user_metadata
            db.commit()

            logger.warning(
                f"[SECURITY] Applied restriction to user {target_user_id}: "
                f"type={restriction_type}, reason={reason}, duration={duration_hours}h"
            )

            return {
                "status": "success",
                "restriction": restriction,
                "user_id": target_user_id,
            }

        except Exception as e:
            logger.error(f"Error applying user restriction: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_security_stats",
        description="Get platform-wide security statistics for monitoring dashboard.",
        action_cost=2,
        title="Get Security Stats",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_security_stats(
        self,
        ecosystem_id: Optional[int] = None,
        hours: int = 24,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get security statistics for the platform.

        Args:
            ecosystem_id: Optional ecosystem filter
            hours: Time window for statistics

        Returns:
            Security statistics
        """
        db = self._get_db_session()
        try:
            from modules.models import LogEntry, Message
            from sqlalchemy import func

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Count security-related log entries
            log_query = db.query(func.count(LogEntry.id)).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.category == "security_incident",
            )
            if ecosystem_id:
                log_query = log_query.filter(LogEntry.ecosystem_id == ecosystem_id)

            incident_count = log_query.scalar() or 0

            # Count messages in timeframe
            msg_query = db.query(func.count(Message.id)).filter(
                Message.created_at >= cutoff,
                Message.role == "user",
            )
            message_count = msg_query.scalar() or 0

            # Get severity breakdown from log entries
            severity_breakdown: Dict[str, int] = {}
            sev_q = db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.category == "security_incident",
            )
            if ecosystem_id:
                sev_q = sev_q.filter(LogEntry.ecosystem_id == ecosystem_id)
            severity_logs = sev_q.all()
            for log in severity_logs:
                ctx = log.context if isinstance(log.context, dict) else None
                if ctx and "severity" in ctx:
                    sev = str(ctx["severity"])
                elif log.severity:
                    sev = str(log.severity)
                else:
                    continue
                severity_breakdown[sev] = severity_breakdown.get(sev, 0) + 1

            return {
                "status": "success",
                "stats": {
                    "time_window_hours": hours,
                    "total_incidents": incident_count,
                    "total_messages": message_count,
                    "incident_rate": (incident_count / message_count * 100) if message_count > 0 else 0,
                    "severity_breakdown": severity_breakdown,
                    "ecosystem_id": ecosystem_id,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                },
            }

        except Exception as e:
            logger.error(f"Error getting security stats: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="review_flagged_messages",
        description="Get a list of recently flagged messages for human review.",
        action_cost=2,
        title="Review Flagged Messages",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _review_flagged_messages(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 20,
        hours: int = 24,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get flagged messages for review.

        Args:
            ecosystem_id: Optional ecosystem filter
            limit: Maximum number of messages to return
            hours: Time window

        Returns:
            List of flagged messages
        """
        db = self._get_db_session()
        try:
            from modules.models import Message, Conversation
            from sqlalchemy import and_

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Get messages with security metadata
            query = (
                db.query(Message)
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(
                    Message.created_at >= cutoff,
                    Message.role == "user",
                    Message.message_metadata.isnot(None),
                )
                .order_by(Message.created_at.desc())
            )

            if ecosystem_id:
                query = query.filter(Conversation.ecosystem_id == ecosystem_id)

            messages = query.limit(limit * 3).all()  # Get extra to filter

            flagged = []
            for msg in messages:
                if msg.message_metadata and msg.message_metadata.get("security"):
                    flagged.append({
                        "message_id": msg.id,
                        "conversation_id": msg.conversation_id,
                        "user_id": msg.sender_id,
                        "content_preview": msg.content[:200] if msg.content else "",
                        "security_flags": msg.message_metadata.get("security"),
                        "created_at": msg.created_at.isoformat() if msg.created_at else None,
                    })
                    if len(flagged) >= limit:
                        break

            return {
                "status": "success",
                "flagged_messages": flagged,
                "total_found": len(flagged),
            }

        except Exception as e:
            logger.error(f"Error getting flagged messages: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Federation Privacy Tools (Phase 2)
    # =========================================================================

    @mcp_tool(
        name="test_redaction",
        description="Test federation redaction on sample content to verify sensitive data is properly masked. Useful for debugging and verification.",
        action_cost=1,
        title="Test Redaction",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _test_redaction(
        self,
        content: str,
        redact_pii: bool = True,
        redact_credentials: bool = True,
        redact_financial: bool = True,
        redact_infrastructure: bool = False,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Test redaction on sample content.

        Args:
            content: Content to test redaction on
            redact_pii: Redact emails, phones, SSNs
            redact_credentials: Redact API keys, tokens, passwords
            redact_financial: Redact credit cards, bank accounts
            redact_infrastructure: Redact IPs, paths, connection strings
            ecosystem_id: Optional ecosystem for config lookup

        Returns:
            Redaction result with original vs redacted comparison
        """
        try:
            from modules.federation.redaction import (
                FederationRedactor,
                RedactionConfig,
                get_redactor_for_ecosystem,
            )

            if ecosystem_id:
                db = self._get_db_session()
                try:
                    redactor = get_redactor_for_ecosystem(ecosystem_id, db)
                finally:
                    db.close()
            else:
                config = RedactionConfig(
                    redact_pii=redact_pii,
                    redact_credentials=redact_credentials,
                    redact_financial=redact_financial,
                    redact_infrastructure=redact_infrastructure,
                )
                redactor = FederationRedactor(config)

            result = redactor.redact_full(content)

            return {
                "status": "success",
                "result": result.to_dict(),
            }

        except Exception as e:
            logger.error(f"Error testing redaction: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="audit_federation_exposure",
        description="Audit what metadata would be exposed to federated peers for an ecosystem. Returns exposure risk analysis.",
        action_cost=2,
        title="Audit Federation Exposure",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _audit_federation_exposure(
        self,
        ecosystem_slug: str,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Audit federation metadata exposure for an ecosystem.

        Args:
            ecosystem_slug: Target ecosystem to audit

        Returns:
            Exposure analysis with recommendations
        """
        db = self._get_db_session()
        try:
            from modules.federation.observable_conversations import (
                audit_federation_exposure,
            )

            result = audit_federation_exposure(db, ecosystem_slug)

            return {
                "status": "success",
                "audit": result,
            }

        except Exception as e:
            logger.error(f"Error auditing federation exposure: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_observable_conversations",
        description="Get conversations visible to federated peers with privacy filtering applied. Shows what external instances would see.",
        action_cost=2,
        title="Get Observable Conversations",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_observable_conversations(
        self,
        ecosystem_slug: str,
        trust_level: str = "unknown",
        limit: int = 20,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get observable conversations as federated peer would see them.

        Args:
            ecosystem_slug: Target ecosystem
            trust_level: Simulated trust level ("unknown", "verified", "trusted")
            limit: Maximum conversations to return

        Returns:
            List of observable conversations with applied redaction
        """
        db = self._get_db_session()
        try:
            from modules.federation.observable_conversations import (
                get_observable_conversations,
            )

            conversations = get_observable_conversations(
                db=db,
                ecosystem_slug=ecosystem_slug,
                requester_trust_level=trust_level,
                limit=limit,
            )

            return {
                "status": "success",
                "trust_level": trust_level,
                "conversation_count": len(conversations),
                "conversations": [c.to_dict() for c in conversations],
            }

        except Exception as e:
            logger.error(f"Error getting observable conversations: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="analyze_federation_signatures",
        description="Analyze federation signature verification patterns to detect potential spoofing or replay attacks.",
        action_cost=3,
        title="Analyze Federation Signatures",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _analyze_federation_signatures(
        self,
        hours_back: int = 24,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Analyze signature verification patterns.

        Args:
            hours_back: Hours of history to analyze

        Returns:
            Signature pattern analysis with anomaly detection
        """
        db = self._get_db_session()
        try:
            from modules.models import FederatedInvocationTrace
            from collections import Counter

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

            # Get recent traces
            traces = (
                db.query(FederatedInvocationTrace)
                .filter(FederatedInvocationTrace.received_at >= cutoff)
                .all()
            )

            # Analyze patterns
            instance_counts: Counter = Counter()
            status_counts: Counter = Counter()
            redaction_counts: Counter = Counter()

            for trace in traces:
                if trace.from_instance_id:
                    instance_counts[trace.from_instance_id[:16]] += 1
                status_counts[trace.status] += 1

                if trace.redaction_applied:
                    for redaction_type in trace.redaction_applied:
                        redaction_counts[redaction_type] += 1

            # Identify anomalies
            anomalies = []

            # Check for failed verifications (would be rejected in Phase 1)
            rejected_count = status_counts.get("rejected", 0)
            if rejected_count > 10:
                anomalies.append({
                    "type": "high_rejection_rate",
                    "count": rejected_count,
                    "severity": "high",
                })

            # Check for duplicate trace_ids (potential replay)
            trace_ids = [t.trace_id for t in traces]
            duplicate_traces = len(trace_ids) - len(set(trace_ids))
            if duplicate_traces > 0:
                anomalies.append({
                    "type": "duplicate_trace_ids",
                    "count": duplicate_traces,
                    "severity": "critical",
                })

            return {
                "status": "success",
                "analysis": {
                    "time_window_hours": hours_back,
                    "total_traces": len(traces),
                    "by_instance": dict(instance_counts.most_common(10)),
                    "by_status": dict(status_counts),
                    "redaction_types_applied": dict(redaction_counts),
                    "anomalies_detected": anomalies,
                    "analyzed_at": datetime.now(timezone.utc).isoformat(),
                },
            }

        except Exception as e:
            logger.error(f"Error analyzing federation signatures: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ==================================================================
    # Secret-leak detection (phase 1)
    #
    # The scanner (modules.tasks.secret_leak_scan) opens SecretLeakAlert
    # rows when it finds credential-shaped material in user-typed
    # content. These two tools are how Guard (and any other agent /
    # operator with the right MCP permissions) triages those alerts.
    # ==================================================================

    @mcp_tool(
        name="list_secret_leaks",
        description=(
            "List SecretLeakAlert rows for this ecosystem. "
            "Use this when the auditor agent needs to review pending "
            "secret-leak detections to decide which to scrub and which "
            "to dismiss as false positives."
        ),
        action_cost=1,
        title="List Secret Leaks",
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_secret_leaks(
        self,
        status: Optional[str] = None,
        suspected_shape: Optional[str] = None,
        min_confidence: Optional[float] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """List secret-leak alerts in this ecosystem.

        Args:
            status: Filter by ``"open"`` (default if omitted), ``"scrubbed"``,
                or ``"dismissed"``. None returns all.
            suspected_shape: Filter by detection shape from
                ``SecretDetector.KNOWN_SHAPES``
                (``"gmail_app_password"``, ``"openai_key"``, etc.).
            min_confidence: Only return alerts with confidence ≥ this.
                Defaults to None (all).
            limit: Max rows. Default 50, hard cap 500.
            ecosystem_id: Tenant context (injected).
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import SecretLeakAlert

            q = db.query(SecretLeakAlert).filter(
                SecretLeakAlert.ecosystem_id == ecosystem_id,
            )
            # Default to open if no status filter — the most useful view
            # for an auditor agent.
            effective_status = status if status is not None else "open"
            if effective_status and effective_status != "all":
                q = q.filter(SecretLeakAlert.status == effective_status)
            if suspected_shape:
                q = q.filter(SecretLeakAlert.suspected_shape == suspected_shape)
            if min_confidence is not None:
                q = q.filter(SecretLeakAlert.confidence >= float(min_confidence))

            capped_limit = min(max(int(limit), 1), 500)
            rows = (
                q.order_by(SecretLeakAlert.created_at.desc())
                .limit(capped_limit)
                .all()
            )

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "count": len(rows),
                "filter": {
                    "status": effective_status,
                    "suspected_shape": suspected_shape,
                    "min_confidence": min_confidence,
                    "limit": capped_limit,
                },
                "alerts": [self._serialize_alert(r) for r in rows],
            }

        except Exception as e:
            logger.error(f"Error listing secret leaks: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="scrub_secret_leak",
        description=(
            "Resolve a SecretLeakAlert by either scrubbing the secret "
            "(extract into the encrypted credential store + replace the "
            "matched span in the source row with an opaque token) or "
            "dismissing it as a false positive. Action is terminal."
        ),
        action_cost=2,
        title="Scrub Secret Leak",
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        approval_required=True,
        approval_context=(
            "About to permanently modify a source row's content "
            "(scrub) or close an open security alert (dismiss). Both "
            "actions are terminal — only confirm if you've reviewed "
            "the alert's preview + shape."
        ),
        approval_tags=("security", "credential", "destructive"),
    )
    async def _scrub_secret_leak(
        self,
        alert_id: int,
        action: str = "scrub",
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Resolve a secret-leak alert.

        Args:
            alert_id: The ``SecretLeakAlert.id`` to resolve.
            action: ``"scrub"`` (default) or ``"dismiss"``.
            reason: Free-text. Required for ``dismiss``; optional for
                ``scrub`` (a sensible default is synthesized if omitted).
            ecosystem_id: Tenant context (injected).
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        normalized = (action or "scrub").lower().strip()
        if normalized not in ("scrub", "dismiss"):
            return {
                "status": "error",
                "error": f"action must be 'scrub' or 'dismiss', got {action!r}",
            }
        if normalized == "dismiss" and (not reason or not reason.strip()):
            return {
                "status": "error",
                "error": "dismiss requires a non-empty reason explaining why this is a false positive",
            }

        db = self._get_db_session()
        try:
            from modules.services.secret_scrubber_service import (
                AlertAlreadyResolved,
                AlertNotFound,
                SecretScrubberError,
                SecretScrubberService,
                SourceRowVanished,
                SourceTextDrift,
                UnsupportedSourceTable,
            )

            svc = SecretScrubberService(db, ecosystem_id=ecosystem_id)
            try:
                if normalized == "scrub":
                    result = svc.scrub_alert(
                        alert_id=int(alert_id),
                        reason=reason,
                    )
                    return {
                        "status": "success",
                        "action": "scrub",
                        "alert_id": result.alert_id,
                        "alert_status": result.status,
                        "credential_namespace": result.credential_namespace,
                        "credential_identifier": result.credential_identifier,
                        "scrub_token": result.scrub_token,
                        "preview": result.preview,
                    }
                else:  # dismiss
                    info = svc.dismiss_alert(
                        alert_id=int(alert_id),
                        reason=reason,
                    )
                    # Rename ``info["status"]`` to ``alert_status`` so it
                    # doesn't shadow the outer ``status`` field of the
                    # MCP response envelope.
                    return {
                        "status": "success",
                        "action": "dismiss",
                        "alert_id": info.get("alert_id"),
                        "alert_status": info.get("status"),
                        "reason": info.get("reason"),
                    }
            except AlertNotFound as e:
                return {"status": "error", "error_code": "not_found", "error": str(e)}
            except AlertAlreadyResolved as e:
                return {"status": "error", "error_code": "already_resolved", "error": str(e)}
            except SourceRowVanished as e:
                return {"status": "error", "error_code": "source_row_vanished", "error": str(e)}
            except SourceTextDrift as e:
                return {"status": "error", "error_code": "source_text_drift", "error": str(e)}
            except UnsupportedSourceTable as e:
                return {"status": "error", "error_code": "unsupported_source_table", "error": str(e)}
            except SecretScrubberError as e:
                return {"status": "error", "error": str(e)}

        except Exception as e:
            logger.error(f"Error resolving secret leak {alert_id}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @staticmethod
    def _serialize_alert(alert) -> Dict[str, Any]:
        """Render a SecretLeakAlert for MCP / REST responses.

        Carries the preview, not the raw secret. The full value lives
        in the credential store after scrubbing — callers that
        legitimately need the value fetch from there.
        """
        return {
            "id": int(alert.id),
            "ecosystem_id": int(alert.ecosystem_id),
            "source": {
                "table": alert.source_table,
                "id": int(alert.source_id),
                "column": alert.source_column,
                "path": alert.source_path or "",
                "span_start": int(alert.span_start),
                "span_end": int(alert.span_end),
            },
            "detection": {
                "suspected_shape": alert.suspected_shape,
                "confidence": float(alert.confidence),
                "preview": alert.preview,
                "detector_note": alert.detector_note,
                "detector_version": alert.detector_version,
            },
            "status": alert.status,
            "resolution": {
                "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
                "resolved_by_user_id": alert.resolved_by_user_id,
                "resolved_by_agent_id": alert.resolved_by_agent_id,
                "reason": alert.resolution_reason,
                "credential_namespace": alert.scrub_credential_namespace,
                "credential_identifier": alert.scrub_credential_identifier,
                "scrub_token": alert.scrub_token,
            },
            "notification_id": alert.notification_id,
            "created_at": alert.created_at.isoformat() if alert.created_at else None,
            "updated_at": alert.updated_at.isoformat() if alert.updated_at else None,
        }
