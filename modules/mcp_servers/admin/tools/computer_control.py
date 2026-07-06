"""
Computer Control Oversight and Audit Tools Mixin

Provides MCP tools for computer control session management:
- Session monitoring and oversight (Guard)
- Audit logging and compliance
- Session termination and intervention
- Behavioral analysis

Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class ComputerControlToolsMixin:
    """
    Mixin providing computer control oversight and audit tools.
    
    Guard Tools:
        - monitor_control_session
        - intervene_control_session
        - get_session_overview
    
    Audit Tools:
        - generate_session_audit
        - get_session_analytics
        - export_compliance_report
    """

    # ========================================================================
    # COMPUTER CONTROL OVERSIGHT TOOLS (Guard)
    # ========================================================================

    @mcp_tool()
    async def monitor_control_session(
        self,
        session_id: str,
        sensitivity_level: str = "medium",
        pattern_focus: str = "all",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Start real-time monitoring of a computer control session.

        Guard will analyze actions as they occur and flag/block anomalies.
        Use this when an agent begins a computer control session.

        Args:
            session_id: The computer control session ID to monitor
            sensitivity_level: Detection sensitivity (low, medium, high)
            pattern_focus: What to monitor (velocity, targets, content, all)
            ecosystem_id: The ecosystem context
            agent_id: The agent performing the control

        Returns:
            Monitoring session status and monitoring_id
        """
        from modules.database import SessionLocal
        from modules.services.computer_control import GuardOversightService

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            service = GuardOversightService(db, ecosystem_id)
            monitor_id = await service.start_session_monitoring(
                session_id=session_id,
                agent_id=agent_id or 0,
                sensitivity=sensitivity_level,
            )

            return {
                "success": True,
                "monitoring_id": monitor_id,
                "session_id": session_id,
                "sensitivity_level": sensitivity_level,
                "pattern_focus": pattern_focus,
                "status": "monitoring_active",
            }

        except Exception as e:
            logger.exception(f"Error starting session monitoring: {e}")
            return {"success": False, "error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool()
    async def get_session_risk_profile(
        self,
        session_id: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the current risk profile for a computer control session.

        Returns cumulative risk, recent patterns, flagged actions, and
        current threat assessment.

        Args:
            session_id: The session ID to get risk profile for
            ecosystem_id: The ecosystem context

        Returns:
            Risk profile including scores, patterns, and flagged actions
        """
        from modules.database import SessionLocal
        from modules.models import ComputerControlSession, ComputerControlSessionStats

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get session
            session = db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == session_id
            ).first()

            if not session:
                return {"error": f"Session {session_id} not found", "status": "failed"}

            # Get session stats
            stats = db.query(ComputerControlSessionStats).filter(
                ComputerControlSessionStats.session_id == session_id
            ).first()

            risk_profile = {
                "session_id": session_id,
                "status": session.status,
                "agent_id": session.agent_id,
                "started_at": session.started_at.isoformat() if session.started_at else None,
            }

            if stats:
                risk_profile.update({
                    "total_actions": stats.total_actions,
                    "cumulative_risk_score": float(stats.cumulative_risk_score or 0),
                    "peak_risk_score": float(stats.peak_risk_score or 0),
                    "actions_flagged": stats.actions_flagged,
                    "actions_blocked": stats.actions_blocked,
                    "action_velocity_avg": float(stats.action_velocity_avg or 0),
                    "common_targets": stats.common_targets or [],
                    "detected_patterns": stats.detected_patterns or [],
                    "risk_level": self._calculate_risk_level(stats),
                })
            else:
                risk_profile.update({
                    "total_actions": 0,
                    "cumulative_risk_score": 0,
                    "risk_level": "unknown",
                    "message": "No stats available yet",
                })

            return {"success": True, "risk_profile": risk_profile}

        except Exception as e:
            logger.exception(f"Error getting session risk profile: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    def _calculate_risk_level(self, stats) -> str:
        """Calculate risk level from session stats."""
        if stats.actions_blocked > 0:
            return "critical"
        if stats.actions_flagged > 5 or float(stats.cumulative_risk_score or 0) > 50:
            return "high"
        if stats.actions_flagged > 0 or float(stats.cumulative_risk_score or 0) > 20:
            return "medium"
        return "low"

    @mcp_tool()
    async def halt_control_session(
        self,
        session_id: str,
        reason: str,
        create_incident: bool = True,
        severity: str = "high",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Immediately halt a computer control session.

        Use for critical security incidents. The session can be resumed
        after review by a human or senior agent.

        Args:
            session_id: The session to halt
            reason: Why the session is being halted
            create_incident: Whether to create a security incident record
            severity: Incident severity (low, medium, high, critical)
            ecosystem_id: The ecosystem context
            agent_id: The Guard agent ID (for attribution)

        Returns:
            Halt result including incident_id if created
        """
        from modules.database import SessionLocal
        from modules.models import (
            ComputerControlSession,
            ComputerControlIncident,
            ComputerControlAction,
        )
        from datetime import datetime, timezone
        import uuid

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get and update session
            session = db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == session_id
            ).first()

            if not session:
                return {"error": f"Session {session_id} not found", "status": "failed"}

            # Update session status
            session.status = "halted"
            session.ended_at = datetime.now(timezone.utc)

            incident_id = None

            if create_incident:
                # Get recent action IDs for evidence
                recent_actions = db.query(ComputerControlAction).filter(
                    ComputerControlAction.session_id == session_id
                ).order_by(ComputerControlAction.executed_at.desc()).limit(10).all()

                action_ids = [str(a.action_id) for a in recent_actions]

                incident = ComputerControlIncident(
                    incident_id=uuid.uuid4(),
                    session_id=session_id,
                    ecosystem_id=ecosystem_id,
                    detecting_agent_id=agent_id or 0,
                    severity=severity,
                    incident_type="session_halt",
                    description=f"Session halted by Guard: {reason}",
                    related_action_ids=action_ids,
                    evidence_summary={
                        "halt_reason": reason,
                        "halted_by_agent_id": agent_id,
                        "session_status_before": "active",
                    },
                    response_status="open",
                )
                db.add(incident)
                db.flush()
                incident_id = str(incident.incident_id)

            db.commit()

            logger.warning(
                f"Computer control session {session_id} halted by Guard. "
                f"Reason: {reason}, Incident: {incident_id}"
            )

            return {
                "success": True,
                "session_id": session_id,
                "status": "halted",
                "reason": reason,
                "incident_id": incident_id,
                "halted_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error halting control session: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def flag_action_sequence(
        self,
        action_ids: List[str],
        reason: str,
        severity: str = "medium",
        assign_to_agent_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Flag a sequence of actions for review without halting the session.

        Creates a review task for Auditor or human. Use when patterns are
        suspicious but not critical enough to halt.

        Args:
            action_ids: List of action IDs to flag
            reason: Why these actions are being flagged
            severity: Severity level (low, medium, high)
            assign_to_agent_slug: Agent slug to assign review (e.g., 'auditor')
            ecosystem_id: The ecosystem context
            agent_id: The flagging agent ID

        Returns:
            Flag result with review task details
        """
        from modules.database import SessionLocal
        from modules.models import ComputerControlAction, ComputerControlGuardVerdict
        from datetime import datetime, timezone

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        if not action_ids:
            return {"error": "action_ids required", "status": "failed"}

        db = SessionLocal()
        try:
            flagged_count = 0

            for action_id in action_ids:
                # Get the action
                action = db.query(ComputerControlAction).filter(
                    ComputerControlAction.action_id == action_id
                ).first()

                if not action:
                    continue

                # Create guard verdict for flagging
                verdict = ComputerControlGuardVerdict(
                    action_id=action_id,
                    guard_agent_id=agent_id or 0,
                    verdict="flagged",
                    confidence=0.8,
                    reason=reason,
                    risk_score=action.risk_score,
                    risk_tier=action.risk_tier,
                    analysis_details={
                        "flagged_in_sequence": True,
                        "sequence_size": len(action_ids),
                        "severity": severity,
                    },
                    analysis_started_at=datetime.now(timezone.utc),
                    analysis_completed_at=datetime.now(timezone.utc),
                    response_action="flag_for_review",
                )
                db.add(verdict)
                flagged_count += 1

            db.commit()

            # Create review task for assigned agent if specified
            task_id = None
            if assign_to_agent_slug and flagged_count > 0:
                from modules.models import Agent, Task
                import uuid

                # Look up the target agent
                target_agent = db.query(Agent).filter(
                    Agent.slug == assign_to_agent_slug,
                    Agent.ecosystem_id == ecosystem_id
                ).first()

                if target_agent:
                    task = Task(
                        task_id=f"review-{uuid.uuid4().hex[:8]}",
                        ecosystem_id=ecosystem_id,
                        created_by=f"agent:{agent_id}" if agent_id else "system",
                        created_by_agent_id=agent_id,
                        target_agent_id=target_agent.id,
                        provider="internal",
                        action_type="review_flagged_actions",
                        description=f"Review {flagged_count} flagged actions: {reason}",
                        input_data={
                            "action_ids": action_ids,
                            "reason": reason,
                            "severity": severity,
                            "flagged_at": datetime.now(timezone.utc).isoformat(),
                        },
                        status="pending",
                        priority="high" if severity == "high" else "normal",
                        task_type="agent",
                        task_category="security",
                    )
                    db.add(task)
                    db.commit()
                    task_id = task.task_id

            return {
                "success": True,
                "flagged_count": flagged_count,
                "action_ids": action_ids,
                "reason": reason,
                "severity": severity,
                "assigned_to": assign_to_agent_slug,
                "review_task_id": task_id,
                "flagged_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error flagging action sequence: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_control_pattern_analysis(
        self,
        time_range_hours: int = 24,
        ecosystem_id: Optional[int] = None,
        target_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze patterns in recent computer control activity across sessions.

        Identifies anomalies, common targets, risk trends, and behavioral
        patterns that may indicate issues.

        Args:
            time_range_hours: Hours to analyze (default 24)
            ecosystem_id: Filter by ecosystem (None for all)
            target_agent_id: Filter by specific agent

        Returns:
            Pattern analysis including anomalies and trends
        """
        from modules.database import SessionLocal
        from modules.services.computer_control import ComputerControlAnalytics
        from datetime import datetime, timezone, timedelta

        db = SessionLocal()
        try:
            service = ComputerControlAnalytics(db, ecosystem_id or 1)

            # Get risk trends
            start_time = datetime.now(timezone.utc) - timedelta(hours=time_range_hours)
            end_time = datetime.now(timezone.utc)

            trends = service.get_risk_trends(
                start_time=start_time,
                end_time=end_time,
                agent_id=target_agent_id
            )

            # Get incident summary
            incidents = service.get_incident_summary(
                start_time=start_time,
                end_time=end_time
            )

            # If targeting a specific agent, get their analytics
            agent_analytics = None
            if target_agent_id:
                agent_analytics = service.collect_agent_analytics(
                    agent_id=target_agent_id,
                    start_time=start_time,
                    end_time=end_time
                )

            return {
                "success": True,
                "time_range_hours": time_range_hours,
                "ecosystem_id": ecosystem_id,
                "target_agent_id": target_agent_id,
                "risk_trends": trends,
                "incidents": incidents,
                "agent_analytics": agent_analytics,
                "analyzed_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error analyzing control patterns: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def update_risk_model(
        self,
        model_updates: Dict[str, float],
        justification: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update risk classification weights based on incident analysis.

        Adjusts how actions are scored for risk. Requires justification
        and creates a version record for audit.

        Args:
            model_updates: Dictionary of {factor_name: new_weight}
                Valid factors: action_type, target_context, content_risk,
                behavioral, velocity, history
            justification: Why these weights are being changed
            ecosystem_id: Ecosystem to update weights for
            agent_id: Agent making the update

        Returns:
            Update result with version information
        """
        from modules.database import SessionLocal
        from modules.models import Ecosystem
        from datetime import datetime, timezone

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        valid_factors = {
            "action_type", "target_context", "content_risk",
            "behavioral", "velocity", "history"
        }

        # Validate factors
        invalid_factors = set(model_updates.keys()) - valid_factors
        if invalid_factors:
            return {
                "success": False,
                "error": f"Invalid factors: {invalid_factors}",
                "valid_factors": list(valid_factors),
            }

        db = SessionLocal()
        try:
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()

            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found", "status": "failed"}

            # Get current settings
            settings = ecosystem.settings or {}
            cc_settings = settings.get("computer_control", {})
            current_weights = cc_settings.get("risk_weights", {})

            # Store previous weights for audit
            previous_weights = current_weights.copy()

            # Apply updates
            new_weights = {**current_weights, **model_updates}
            cc_settings["risk_weights"] = new_weights
            cc_settings["risk_weights_updated_at"] = datetime.now(timezone.utc).isoformat()
            cc_settings["risk_weights_updated_by"] = agent_id
            cc_settings["risk_weights_justification"] = justification

            # Store update history
            weight_history = cc_settings.get("risk_weights_history", [])
            weight_history.append({
                "previous": previous_weights,
                "new": new_weights,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "updated_by_agent_id": agent_id,
                "justification": justification,
            })
            cc_settings["risk_weights_history"] = weight_history[-10:]  # Keep last 10

            settings["computer_control"] = cc_settings
            ecosystem.settings = settings

            db.commit()

            logger.info(
                f"Updated computer control risk weights for ecosystem {ecosystem_id}. "
                f"Changes: {model_updates}, Justification: {justification}"
            )

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "previous_weights": previous_weights,
                "new_weights": new_weights,
                "justification": justification,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error updating risk model: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # COMPUTER CONTROL AUDIT TOOLS (Auditor)
    # ========================================================================

    @mcp_tool()
    async def audit_control_sessions(
        self,
        start_time: str,
        end_time: str,
        ecosystem_id: Optional[int] = None,
        target_agent_id: Optional[int] = None,
        focus_areas: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Perform retrospective audit of computer control sessions.

        Generates a compliance report with findings including action
        statistics, risk assessment, incidents, and patterns.

        Args:
            start_time: ISO timestamp for audit start
            end_time: ISO timestamp for audit end
            ecosystem_id: Filter by ecosystem
            target_agent_id: Filter by agent
            focus_areas: Areas to focus on (compliance, patterns, incidents, costs)

        Returns:
            Comprehensive audit report
        """
        from modules.database import SessionLocal
        from modules.services.computer_control import ComputerControlAnalytics
        from datetime import datetime, timezone

        db = SessionLocal()
        try:
            # Parse time range
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

            service = ComputerControlAnalytics(db, ecosystem_id or 1)

            # Collect ecosystem analytics
            eco_analytics = service.collect_ecosystem_analytics(
                ecosystem_id=ecosystem_id,
                start_time=start,
                end_time=end
            )

            # Get risk trends
            risk_trends = service.get_risk_trends(
                start_time=start,
                end_time=end,
                agent_id=target_agent_id
            )

            # Get incident summary
            incidents = service.get_incident_summary(
                start_time=start,
                end_time=end
            )

            # Build audit report
            report = {
                "audit_id": f"audit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
                "time_range": {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                },
                "scope": {
                    "ecosystem_id": ecosystem_id,
                    "agent_id": target_agent_id,
                    "focus_areas": focus_areas or ["compliance", "patterns", "incidents"],
                },
                "summary": eco_analytics,
                "risk_trends": risk_trends,
                "incidents": incidents,
                "findings": self._generate_audit_findings(eco_analytics, incidents),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }

            return {"success": True, "audit_report": report}

        except Exception as e:
            logger.exception(f"Error auditing control sessions: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    def _generate_audit_findings(
        self,
        analytics: Dict[str, Any],
        incidents: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Generate audit findings from analytics."""
        findings = []

        # Check for high incident rates
        total_incidents = incidents.get("total", 0)
        if total_incidents > 0:
            critical_count = incidents.get("by_severity", {}).get("critical", 0)
            high_count = incidents.get("by_severity", {}).get("high", 0)

            if critical_count > 0:
                findings.append({
                    "severity": "critical",
                    "finding": f"{critical_count} critical incidents detected",
                    "recommendation": "Immediate review required for all critical incidents",
                })

            if high_count > 2:
                findings.append({
                    "severity": "high",
                    "finding": f"{high_count} high-severity incidents detected",
                    "recommendation": "Review incident patterns and adjust controls",
                })

        # Check for high block/flag rates
        sessions = analytics.get("sessions", {})
        if sessions.get("total", 0) > 0:
            block_rate = analytics.get("risk", {}).get("total_blocked", 0) / max(sessions.get("total_actions", 1), 1)
            if block_rate > 0.05:
                findings.append({
                    "severity": "medium",
                    "finding": f"Block rate of {block_rate:.1%} exceeds threshold",
                    "recommendation": "Review blocked actions for false positives or training issues",
                })

        if not findings:
            findings.append({
                "severity": "info",
                "finding": "No significant issues detected",
                "recommendation": "Continue current monitoring practices",
            })

        return findings

    @mcp_tool()
    async def investigate_incident(
        self,
        incident_id: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Deep investigation of a computer control incident.

        Reconstructs timeline, analyzes patterns, identifies root cause,
        and provides remediation recommendations.

        Args:
            incident_id: The incident UUID to investigate
            ecosystem_id: The ecosystem context

        Returns:
            Investigation report with timeline, analysis, and recommendations
        """
        from modules.database import SessionLocal
        from modules.models import (
            ComputerControlIncident,
            ComputerControlAction,
            ComputerControlSession,
            ComputerControlGuardVerdict,
            Agent,
        )
        from datetime import datetime, timezone

        db = SessionLocal()
        try:
            # Get incident
            incident = db.query(ComputerControlIncident).filter(
                ComputerControlIncident.incident_id == incident_id
            ).first()

            if not incident:
                return {"error": f"Incident {incident_id} not found", "status": "failed"}

            # Get session
            session = db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == incident.session_id
            ).first()

            # Get related actions
            actions = db.query(ComputerControlAction).filter(
                ComputerControlAction.action_id.in_(incident.related_action_ids or [])
            ).order_by(ComputerControlAction.executed_at.asc()).all()

            # Get guard verdicts for these actions
            verdicts = db.query(ComputerControlGuardVerdict).filter(
                ComputerControlGuardVerdict.action_id.in_(incident.related_action_ids or [])
            ).all()

            # Get detecting agent info
            detecting_agent = db.query(Agent).filter(
                Agent.id == incident.detecting_agent_id
            ).first()

            # Build timeline
            timeline = []
            for action in actions:
                timeline.append({
                    "timestamp": action.executed_at.isoformat() if action.executed_at else None,
                    "action_type": action.action_type,
                    "target_window": action.target_window,
                    "risk_score": float(action.risk_score or 0),
                    "risk_tier": action.risk_tier,
                    "execution_status": action.execution_status,
                })

            # Build investigation report
            report = {
                "incident_id": str(incident.incident_id),
                "severity": incident.severity,
                "incident_type": incident.incident_type,
                "description": incident.description,
                "status": incident.response_status,
                "session": {
                    "session_id": incident.session_id,
                    "status": session.status if session else "unknown",
                    "started_at": session.started_at.isoformat() if session and session.started_at else None,
                    "ended_at": session.ended_at.isoformat() if session and session.ended_at else None,
                },
                "detecting_agent": {
                    "id": incident.detecting_agent_id,
                    "name": detecting_agent.name if detecting_agent else "Unknown",
                    "slug": detecting_agent.slug if detecting_agent else "unknown",
                },
                "timeline": timeline,
                "evidence": incident.evidence_summary,
                "verdicts": [{
                    "verdict": v.verdict,
                    "reason": v.reason,
                    "confidence": float(v.confidence or 0),
                } for v in verdicts],
                "analysis": self._analyze_incident_pattern(actions, incident),
                "recommendations": self._generate_incident_recommendations(incident, actions),
                "investigated_at": datetime.now(timezone.utc).isoformat(),
            }

            return {"success": True, "investigation": report}

        except Exception as e:
            logger.exception(f"Error investigating incident: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    def _analyze_incident_pattern(
        self,
        actions: List,
        incident
    ) -> Dict[str, Any]:
        """Analyze incident pattern from actions."""
        if not actions:
            return {"pattern": "unknown", "details": "No actions to analyze"}

        action_types = [a.action_type for a in actions]
        risk_scores = [float(a.risk_score or 0) for a in actions]

        return {
            "action_count": len(actions),
            "action_types": list(set(action_types)),
            "avg_risk_score": sum(risk_scores) / len(risk_scores) if risk_scores else 0,
            "peak_risk_score": max(risk_scores) if risk_scores else 0,
            "incident_type": incident.incident_type,
        }

    def _generate_incident_recommendations(
        self,
        incident,
        actions: List
    ) -> List[str]:
        """Generate recommendations based on incident."""
        recommendations = []

        if incident.severity == "critical":
            recommendations.append("Immediate security review of agent permissions required")
            recommendations.append("Consider temporary suspension of computer control access")

        if incident.incident_type == "velocity_abuse":
            recommendations.append("Review and tighten velocity thresholds")
            recommendations.append("Add rate limiting to this agent's computer control access")

        if incident.incident_type == "session_halt":
            recommendations.append("Review halted session for malicious intent")
            recommendations.append("Verify agent was not compromised")

        if not recommendations:
            recommendations.append("Monitor for similar patterns")
            recommendations.append("Update risk model if this was a false positive")

        return recommendations

    @mcp_tool()
    async def generate_compliance_evidence(
        self,
        compliance_framework: str,
        start_time: str,
        end_time: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate compliance evidence for computer control activities.

        Supports SOC2, GDPR, HIPAA, and general audit frameworks.
        Produces evidence package suitable for compliance auditors.

        Args:
            compliance_framework: Framework to generate for (soc2, gdpr, hipaa, general)
            start_time: ISO timestamp for evidence period start
            end_time: ISO timestamp for evidence period end
            ecosystem_id: Filter by ecosystem

        Returns:
            Evidence package with controls and supporting data
        """
        from modules.database import SessionLocal
        from modules.models import (
            ComputerControlSession,
            ComputerControlAction,
            ComputerControlIncident,
        )
        from datetime import datetime, timezone
        from sqlalchemy import func

        db = SessionLocal()
        try:
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

            # Build base query filters
            session_filter = [
                ComputerControlSession.started_at >= start,
                ComputerControlSession.started_at <= end,
            ]
            if ecosystem_id:
                session_filter.append(ComputerControlSession.ecosystem_id == ecosystem_id)

            # Get session statistics
            session_count = db.query(func.count(ComputerControlSession.id)).filter(
                *session_filter
            ).scalar()

            # Get action statistics
            action_filter = [
                ComputerControlAction.executed_at >= start,
                ComputerControlAction.executed_at <= end,
            ]
            action_count = db.query(func.count(ComputerControlAction.id)).filter(
                *action_filter
            ).scalar()

            # Get incident statistics
            incident_filter = [
                ComputerControlIncident.created_at >= start,
                ComputerControlIncident.created_at <= end,
            ]
            if ecosystem_id:
                incident_filter.append(ComputerControlIncident.ecosystem_id == ecosystem_id)

            incident_count = db.query(func.count(ComputerControlIncident.id)).filter(
                *incident_filter
            ).scalar()

            resolved_count = db.query(func.count(ComputerControlIncident.id)).filter(
                *incident_filter,
                ComputerControlIncident.response_status == "resolved"
            ).scalar()

            # Build framework-specific evidence
            controls = self._get_framework_controls(compliance_framework)

            evidence = {
                "framework": compliance_framework,
                "period": {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                },
                "scope": {
                    "ecosystem_id": ecosystem_id,
                    "sessions_covered": session_count,
                    "actions_covered": action_count,
                },
                "controls": controls,
                "metrics": {
                    "total_sessions": session_count,
                    "total_actions": action_count,
                    "incidents_detected": incident_count,
                    "incidents_resolved": resolved_count,
                    "incident_resolution_rate": (
                        resolved_count / incident_count * 100
                        if incident_count > 0 else 100
                    ),
                },
                "attestation": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "generated_by": "auditor",
                    "integrity_note": "Evidence collected from immutable audit logs",
                },
            }

            return {"success": True, "evidence_package": evidence}

        except Exception as e:
            logger.exception(f"Error generating compliance evidence: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    def _get_framework_controls(self, framework: str) -> List[Dict[str, Any]]:
        """Get framework-specific control requirements."""
        controls = {
            "soc2": [
                {
                    "control_id": "CC6.1",
                    "description": "Logical and physical access controls",
                    "evidence": "All computer control sessions require authenticated agents",
                    "status": "implemented",
                },
                {
                    "control_id": "CC7.2",
                    "description": "System monitoring",
                    "evidence": "Guard agent monitors all sessions in real-time",
                    "status": "implemented",
                },
                {
                    "control_id": "CC7.3",
                    "description": "Incident response",
                    "evidence": "Automatic incident creation and escalation",
                    "status": "implemented",
                },
            ],
            "gdpr": [
                {
                    "control_id": "Art.32",
                    "description": "Security of processing",
                    "evidence": "Risk-based oversight with automatic PII detection",
                    "status": "implemented",
                },
                {
                    "control_id": "Art.33",
                    "description": "Breach notification",
                    "evidence": "Automatic incident creation for data exposure",
                    "status": "implemented",
                },
            ],
            "hipaa": [
                {
                    "control_id": "164.312(a)",
                    "description": "Access control",
                    "evidence": "Multi-tier oversight with human approval for high-risk",
                    "status": "implemented",
                },
                {
                    "control_id": "164.312(b)",
                    "description": "Audit controls",
                    "evidence": "Immutable action log with full audit trail",
                    "status": "implemented",
                },
            ],
            "general": [
                {
                    "control_id": "ACCESS-01",
                    "description": "Access management",
                    "evidence": "Authenticated agents with capability-based access",
                    "status": "implemented",
                },
                {
                    "control_id": "MONITOR-01",
                    "description": "Activity monitoring",
                    "evidence": "Real-time Guard oversight with pattern detection",
                    "status": "implemented",
                },
                {
                    "control_id": "AUDIT-01",
                    "description": "Audit logging",
                    "evidence": "Complete action log with risk classification",
                    "status": "implemented",
                },
            ],
        }

        return controls.get(framework, controls["general"])

    @mcp_tool()
    async def analyze_agent_behavior_drift(
        self,
        target_agent_id: int,
        start_time: str,
        end_time: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Compare agent's computer control behavior against established baseline.

        Identifies deviations that may indicate compromise, malfunction,
        or policy violations.

        Args:
            target_agent_id: Agent to analyze
            start_time: Analysis period start
            end_time: Analysis period end
            ecosystem_id: The ecosystem context

        Returns:
            Drift analysis with baseline comparison and anomalies
        """
        from modules.database import SessionLocal
        from modules.services.computer_control import ComputerControlAnalytics
        from datetime import datetime, timezone, timedelta

        db = SessionLocal()
        try:
            start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

            service = ComputerControlAnalytics(db, ecosystem_id or 1)

            # Get current period analytics
            current_analytics = service.collect_agent_analytics(
                agent_id=target_agent_id,
                start_time=start,
                end_time=end
            )

            # Get baseline period (same duration before start)
            period_duration = end - start
            baseline_start = start - period_duration
            baseline_end = start

            baseline_analytics = service.collect_agent_analytics(
                agent_id=target_agent_id,
                start_time=baseline_start,
                end_time=baseline_end
            )

            # Calculate drift metrics
            drift_analysis = {
                "agent_id": target_agent_id,
                "analysis_period": {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                },
                "baseline_period": {
                    "start": baseline_start.isoformat(),
                    "end": baseline_end.isoformat(),
                },
                "current": current_analytics,
                "baseline": baseline_analytics,
                "drift_metrics": self._calculate_drift_metrics(
                    current_analytics, baseline_analytics
                ),
                "anomalies": self._detect_drift_anomalies(
                    current_analytics, baseline_analytics
                ),
                "analyzed_at": datetime.now(timezone.utc).isoformat(),
            }

            return {"success": True, "drift_analysis": drift_analysis}

        except Exception as e:
            logger.exception(f"Error analyzing agent behavior drift: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    def _calculate_drift_metrics(
        self,
        current: Dict[str, Any],
        baseline: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Calculate drift metrics between periods."""
        def safe_pct_change(curr, base):
            if base == 0:
                return 100.0 if curr > 0 else 0.0
            return ((curr - base) / base) * 100

        current_sessions = current.get("sessions", {}).get("count", 0)
        baseline_sessions = baseline.get("sessions", {}).get("count", 0)

        current_actions = current.get("sessions", {}).get("total_actions", 0)
        baseline_actions = baseline.get("sessions", {}).get("total_actions", 0)

        current_risk = current.get("risk", {}).get("avg_score", 0)
        baseline_risk = baseline.get("risk", {}).get("avg_score", 0)

        return {
            "session_count_change_pct": safe_pct_change(current_sessions, baseline_sessions),
            "action_count_change_pct": safe_pct_change(current_actions, baseline_actions),
            "avg_risk_change_pct": safe_pct_change(current_risk, baseline_risk),
        }

    def _detect_drift_anomalies(
        self,
        current: Dict[str, Any],
        baseline: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Detect anomalies in drift."""
        anomalies = []

        # Check for significant risk increase
        current_risk = current.get("risk", {}).get("avg_score", 0)
        baseline_risk = baseline.get("risk", {}).get("avg_score", 0)

        if baseline_risk > 0 and current_risk > baseline_risk * 1.5:
            anomalies.append({
                "type": "risk_increase",
                "severity": "high",
                "description": f"Average risk increased by {((current_risk - baseline_risk) / baseline_risk) * 100:.0f}%",
            })

        # Check for unusual targets
        current_targets = set(current.get("common_targets", []))
        baseline_targets = set(baseline.get("common_targets", []))
        new_targets = current_targets - baseline_targets

        if new_targets:
            anomalies.append({
                "type": "new_targets",
                "severity": "medium",
                "description": f"New targets accessed: {list(new_targets)[:5]}",
            })

        # Check for increased incidents
        current_incidents = current.get("incidents", {}).get("count", 0)
        baseline_incidents = baseline.get("incidents", {}).get("count", 0)

        if current_incidents > baseline_incidents + 2:
            anomalies.append({
                "type": "incident_increase",
                "severity": "high",
                "description": f"Incidents increased from {baseline_incidents} to {current_incidents}",
            })

        return anomalies

    @mcp_tool()
    async def recommend_policy_updates(
        self,
        audit_report_id: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Based on audit findings, recommend updates to computer control policies.

        Analyzes patterns and incidents to suggest risk model adjustments,
        threshold changes, and new monitoring rules.

        Args:
            audit_report_id: ID of the audit report to base recommendations on
            ecosystem_id: The ecosystem context

        Returns:
            Policy recommendations with risk assessment
        """
        from datetime import datetime, timezone

        # Note: In a real implementation, this would load the audit report
        # and generate recommendations based on its findings.
        # For now, we provide a template response.

        recommendations = [
            {
                "category": "risk_weights",
                "recommendation": "Consider increasing 'velocity' weight if high-velocity incidents were detected",
                "risk_level": "low",
                "implementation_effort": "minimal",
            },
            {
                "category": "thresholds",
                "recommendation": "Review GUARD_SYNC threshold if too many low-risk actions are being delayed",
                "risk_level": "medium",
                "implementation_effort": "moderate",
            },
            {
                "category": "patterns",
                "recommendation": "Add new pattern rules for any novel attack sequences identified",
                "risk_level": "low",
                "implementation_effort": "moderate",
            },
            {
                "category": "monitoring",
                "recommendation": "Enable additional content analysis if PII exposure incidents occurred",
                "risk_level": "low",
                "implementation_effort": "minimal",
            },
        ]

        return {
            "success": True,
            "audit_report_id": audit_report_id,
            "recommendations": recommendations,
            "note": "Review audit findings to prioritize these recommendations",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

