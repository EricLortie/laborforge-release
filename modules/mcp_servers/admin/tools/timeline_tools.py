"""
Timeline Analysis Tools Mixin

Provides MCP tools for unified event backbone analysis:
- Event chain tracing (causal chains)
- Event search and filtering
- Pattern detection and anomaly analysis
- Timeline summaries

Part of the unified event backbone for platform observability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone, timedelta
from uuid import UUID

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class TimelineToolsMixin:
    """
    Mixin providing timeline analysis tools for the unified event backbone.

    Tools:
        - get_event_chain: Trace causal chains
        - search_events: Query timeline events
        - analyze_event_patterns: Detect patterns and anomalies
        - get_timeline_summary: Generate timeline summaries
        - get_degradation_events: Get recent degradation events
    """

    # ========================================================================
    # TIMELINE ANALYSIS TOOLS (Unified Event Backbone)
    # ========================================================================

    @mcp_tool()
    async def get_event_chain(
        self,
        event_id: str,
        direction: str = "causes",
        max_depth: int = 10,
    ) -> Dict[str, Any]:
        """
        Trace the causal chain leading to or from an event.

        Uses parent_event_id relationships to walk the chain. Every event
        links to its cause, enabling root cause analysis.

        Args:
            event_id: UUID of the starting event
            direction: "causes" (walk up to root), "effects" (walk down), or "both"
            max_depth: Maximum chain depth to traverse (default 10)

        Returns:
            Causal chain with root cause identification and narrative summary
        """
        try:
            from modules.database import SessionLocal
            from modules.models import AgentEvent, Agent, Ecosystem

            db = SessionLocal()
            try:
                # Find the starting event
                event = db.query(AgentEvent).filter(
                    AgentEvent.event_id == event_id
                ).first()

                if not event:
                    return {
                        "success": False,
                        "error": f"Event not found: {event_id}",
                    }

                chain = []
                root_cause = None

                if direction in ("causes", "both"):
                    # Walk up the parent chain
                    causes = [event]
                    current = event

                    while current.parent_event_id and len(causes) < max_depth:
                        parent = db.query(AgentEvent).filter(
                            AgentEvent.event_id == current.parent_event_id
                        ).first()

                        if parent:
                            causes.insert(0, parent)
                            current = parent
                        else:
                            break

                    root_cause = causes[0] if causes else event
                    chain = causes

                if direction == "effects":
                    # Walk down - find events with this as parent or in same root chain
                    effects = db.query(AgentEvent).filter(
                        AgentEvent.root_event_id == (event.root_event_id or event.event_id),
                        AgentEvent.depth > event.depth
                    ).order_by(AgentEvent.timestamp).limit(max_depth * 10).all()

                    chain = [event] + effects
                    root_cause = event

                if direction == "both":
                    # Already have causes in chain, add effects
                    effects = db.query(AgentEvent).filter(
                        AgentEvent.root_event_id == (event.root_event_id or event.event_id),
                        AgentEvent.depth > event.depth
                    ).order_by(AgentEvent.timestamp).limit(max_depth * 5).all()

                    chain = chain + effects

                # Format chain for output
                chain_output = []
                for i, evt in enumerate(chain):
                    # Get entity names
                    agent_name = None
                    ecosystem_name = None

                    if evt.agent_id:
                        agent = db.query(Agent).filter(Agent.id == evt.agent_id).first()
                        if agent:
                            agent_name = agent.name

                    if evt.ecosystem_id:
                        eco = db.query(Ecosystem).filter(Ecosystem.id == evt.ecosystem_id).first()
                        if eco:
                            ecosystem_name = eco.name

                    chain_output.append({
                        "position": i + 1,
                        "event_id": str(evt.event_id),
                        "category": evt.category,
                        "event_type": evt.event_type,
                        "title": evt.title,
                        "summary": evt.summary,
                        "severity": getattr(evt, "severity", "info"),
                        "status": evt.status,
                        "depth": evt.depth,
                        "agent_id": evt.agent_id,
                        "agent_name": agent_name,
                        "ecosystem_id": evt.ecosystem_id,
                        "ecosystem_name": ecosystem_name,
                        "timestamp": evt.timestamp.isoformat() if evt.timestamp else None,
                        "duration_ms": evt.duration_ms,
                        "is_root": evt.event_id == (root_cause.event_id if root_cause else None),
                        "is_target": evt.event_id == event_id,
                    })

                # Generate narrative summary
                narrative = self._generate_chain_narrative(chain_output, root_cause)

                return {
                    "success": True,
                    "chain": chain_output,
                    "chain_length": len(chain_output),
                    "root_cause": {
                        "event_id": str(root_cause.event_id) if root_cause else None,
                        "category": root_cause.category if root_cause else None,
                        "event_type": root_cause.event_type if root_cause else None,
                        "title": root_cause.title if root_cause else None,
                        "summary": root_cause.summary if root_cause else None,
                    } if root_cause else None,
                    "narrative": narrative,
                    "direction": direction,
                    "max_depth": max_depth,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get event chain: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    def _generate_chain_narrative(
        self,
        chain: List[Dict],
        root_cause: Any
    ) -> str:
        """Generate a human-readable narrative of the event chain."""
        if not chain:
            return "No events in chain."

        if len(chain) == 1:
            evt = chain[0]
            return f"Single event: [{evt['category']}] {evt['title']}"

        # Build narrative
        lines = ["Chain of events (oldest to newest):"]
        for evt in chain:
            marker = "ROOT" if evt.get("is_root") else ("TARGET" if evt.get("is_target") else str(evt["position"]))
            lines.append(
                f"{marker}. [{evt['category']}] {evt['event_type']}: {evt['title']}"
            )

        if root_cause and hasattr(root_cause, 'category'):
            lines.append(f"\nRoot Cause: [{root_cause.category}] {root_cause.title}")

        return "\n".join(lines)

    @mcp_tool()
    async def search_events(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        trace_id: Optional[str] = None,
        since_hours: int = 24,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Search platform events with flexible filters.

        Query the unified event timeline for analysis and debugging.

        Args:
            ecosystem_id: Filter by ecosystem
            agent_id: Filter by agent
            category: Filter by category (degradation, conversation, tool, etc.)
            event_type: Filter by specific event type
            severity: Filter by severity (info, warning, error, critical)
            trace_id: Filter by OpenTelemetry trace ID (correlate across request)
            since_hours: Look back this many hours (default 24)
            limit: Maximum events to return (default 50, max 200)

        Returns:
            Matching events with counts and filters applied
        """
        try:
            from modules.database import SessionLocal
            from modules.models import AgentEvent, Agent, Ecosystem
            from sqlalchemy import desc

            db = SessionLocal()
            try:
                since = datetime.now(timezone.utc) - timedelta(hours=since_hours)
                limit = min(limit, 200)  # Cap at 200

                query = db.query(AgentEvent).filter(
                    AgentEvent.timestamp >= since
                )

                # Check if calling agent is a system agent (broader access)
                is_platform_agent = False
                if agent_id:
                    calling_agent = db.query(Agent).filter(Agent.id == agent_id).first()
                    is_platform_agent = calling_agent.is_platform_agent if calling_agent else False

                if ecosystem_id:
                    query = query.filter(AgentEvent.ecosystem_id == ecosystem_id)

                # System agents can see all agents in the ecosystem
                # Non-system agents only see their own events (except degradation/lifecycle)
                if agent_id and not is_platform_agent and category not in ("degradation", "lifecycle"):
                    query = query.filter(AgentEvent.agent_id == agent_id)

                if category:
                    query = query.filter(AgentEvent.category == category)

                if event_type:
                    query = query.filter(AgentEvent.event_type == event_type)

                if severity:
                    query = query.filter(AgentEvent.severity == severity)

                if trace_id:
                    query = query.filter(AgentEvent.trace_id == trace_id)

                # Get total count before limit
                total_count = query.count()

                # Get events
                events = query.order_by(desc(AgentEvent.timestamp)).limit(limit).all()

                # Format output
                results = []
                for evt in events:
                    results.append({
                        "event_id": str(evt.event_id),
                        "category": evt.category,
                        "event_type": evt.event_type,
                        "title": evt.title,
                        "summary": evt.summary[:200] if evt.summary else None,
                        "severity": getattr(evt, "severity", "info"),
                        "status": evt.status,
                        "ecosystem_id": evt.ecosystem_id,
                        "agent_id": evt.agent_id,
                        "timestamp": evt.timestamp.isoformat() if evt.timestamp else None,
                        "duration_ms": evt.duration_ms,
                        "depth": evt.depth,
                        "has_parent": evt.parent_event_id is not None,
                        "trace_id": evt.trace_id,
                    })

                # Generate summary stats
                category_counts = {}
                type_counts = {}
                severity_counts = {}

                for evt in events:
                    category_counts[evt.category] = category_counts.get(evt.category, 0) + 1
                    type_counts[evt.event_type] = type_counts.get(evt.event_type, 0) + 1
                    sev = getattr(evt, "severity", "info")
                    severity_counts[sev] = severity_counts.get(sev, 0) + 1

                return {
                    "success": True,
                    "events": results,
                    "returned_count": len(results),
                    "total_count": total_count,
                    "filters": {
                        "ecosystem_id": ecosystem_id,
                        "agent_id": agent_id,
                        "category": category,
                        "event_type": event_type,
                        "severity": severity,
                        "trace_id": trace_id,
                        "since_hours": since_hours,
                    },
                    "summary": {
                        "by_category": category_counts,
                        "by_type": dict(sorted(type_counts.items(), key=lambda x: -x[1])[:10]),
                        "by_severity": severity_counts,
                    },
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to search events: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def analyze_event_patterns(
        self,
        ecosystem_id: Optional[int] = None,
        window_hours: int = 24,
        min_occurrence: int = 3,
    ) -> Dict[str, Any]:
        """
        Detect patterns and anomalies in event streams.

        Analyzes recent events to identify:
        - Recurring errors
        - Degradation cascades
        - Recovery loops
        - Anomalous sequences

        Args:
            ecosystem_id: Filter to specific ecosystem (None = platform-wide)
            window_hours: Analysis window in hours (default 24)
            min_occurrence: Minimum occurrences to count as pattern (default 3)

        Returns:
            Detected patterns with affected entities and recommendations
        """
        try:
            from modules.database import SessionLocal
            from modules.models import AgentEvent, Agent, Ecosystem
            from collections import defaultdict

            db = SessionLocal()
            try:
                since = datetime.now(timezone.utc) - timedelta(hours=window_hours)

                query = db.query(AgentEvent).filter(
                    AgentEvent.timestamp >= since
                )

                if ecosystem_id:
                    query = query.filter(AgentEvent.ecosystem_id == ecosystem_id)

                events = query.all()

                # Pattern analysis
                patterns = []

                # 1. Recurring errors by type
                error_counts = defaultdict(lambda: {"count": 0, "agents": set(), "ecosystems": set()})
                for evt in events:
                    if evt.status == "failed" or getattr(evt, "severity", "") in ("error", "critical"):
                        key = (evt.category, evt.event_type)
                        error_counts[key]["count"] += 1
                        if evt.agent_id:
                            error_counts[key]["agents"].add(evt.agent_id)
                        if evt.ecosystem_id:
                            error_counts[key]["ecosystems"].add(evt.ecosystem_id)

                for (cat, evt_type), data in error_counts.items():
                    if data["count"] >= min_occurrence:
                        patterns.append({
                            "pattern_type": "recurring_error",
                            "category": cat,
                            "event_type": evt_type,
                            "occurrence_count": data["count"],
                            "affected_agents": list(data["agents"]),
                            "affected_ecosystems": list(data["ecosystems"]),
                        })

                # 2. Degradation cascades (multiple degradation events in sequence)
                degradation_events = [e for e in events if e.category == "degradation"]
                if len(degradation_events) >= min_occurrence:
                    # Check if they share root event IDs (cascade)
                    root_chains = defaultdict(list)
                    for evt in degradation_events:
                        root_id = evt.root_event_id or evt.event_id
                        root_chains[str(root_id)].append(evt)

                    for root_id, chain_events in root_chains.items():
                        if len(chain_events) >= min_occurrence:
                            patterns.append({
                                "pattern_type": "degradation_cascade",
                                "root_event_id": root_id,
                                "occurrence_count": len(chain_events),
                                "affected_agents": list(set(e.agent_id for e in chain_events if e.agent_id)),
                                "affected_ecosystems": list(set(e.ecosystem_id for e in chain_events if e.ecosystem_id)),
                                "event_types": list(set(e.event_type for e in chain_events)),
                            })

                # 3. Recovery loops (entity repeatedly degraded/recovered)
                entity_transitions = defaultdict(list)
                for evt in events:
                    if evt.category in ("degradation", "lifecycle"):
                        key = (evt.ecosystem_id, evt.agent_id)
                        entity_transitions[key].append(evt.event_type)

                for (eco_id, agent_id), transitions in entity_transitions.items():
                    recovery_count = sum(1 for t in transitions if "recover" in t.lower())
                    degrade_count = sum(1 for t in transitions if "degrad" in t.lower() or "disable" in t.lower())

                    if recovery_count >= 2 and degrade_count >= 2:
                        patterns.append({
                            "pattern_type": "recovery_loop",
                            "ecosystem_id": eco_id,
                            "agent_id": agent_id,
                            "recovery_attempts": recovery_count,
                            "degradation_events": degrade_count,
                            "transitions": transitions[:20],  # Limit
                        })

                # 4. Tool failure spikes
                tool_failures = defaultdict(int)
                for evt in events:
                    if evt.category == "tool" and evt.status == "failed":
                        tool_name = (evt.event_metadata or {}).get("tool_name", evt.event_type)
                        tool_failures[tool_name] += 1

                for tool_name, count in tool_failures.items():
                    if count >= min_occurrence:
                        patterns.append({
                            "pattern_type": "tool_failure_spike",
                            "tool_name": tool_name,
                            "occurrence_count": count,
                        })

                # Generate recommendations
                recommendations = []
                for pattern in patterns:
                    if pattern["pattern_type"] == "recurring_error":
                        recommendations.append(
                            f"Recurring {pattern['event_type']} errors ({pattern['occurrence_count']}x) - "
                            f"investigate root cause using get_event_chain on one of the error events"
                        )
                    elif pattern["pattern_type"] == "degradation_cascade":
                        recommendations.append(
                            f"Degradation cascade detected ({pattern['occurrence_count']} events) - "
                            f"trace root event {pattern['root_event_id'][:8]}..."
                        )
                    elif pattern["pattern_type"] == "recovery_loop":
                        agent_info = f"agent {pattern['agent_id']}" if pattern['agent_id'] else f"ecosystem {pattern['ecosystem_id']}"
                        recommendations.append(
                            f"Recovery loop detected for {agent_info} - "
                            f"investigate why recovery isn't stable"
                        )
                    elif pattern["pattern_type"] == "tool_failure_spike":
                        recommendations.append(
                            f"Tool '{pattern['tool_name']}' failing frequently ({pattern['occurrence_count']}x) - "
                            f"check MCP server health"
                        )

                return {
                    "success": True,
                    "patterns": patterns,
                    "pattern_count": len(patterns),
                    "recommendations": recommendations,
                    "analysis_window_hours": window_hours,
                    "min_occurrence": min_occurrence,
                    "total_events_analyzed": len(events),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to analyze event patterns: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_timeline_summary(
        self,
        ecosystem_id: Optional[int] = None,
        window_hours: int = 24,
    ) -> Dict[str, Any]:
        """
        Generate a summary of timeline activity.

        Provides an overview of platform activity including:
        - Event counts by category
        - Error/warning rates
        - Top event types
        - Affected entities

        Args:
            ecosystem_id: Filter to specific ecosystem (None = platform-wide)
            window_hours: Summary window in hours (default 24)

        Returns:
            Timeline summary with key metrics and highlights
        """
        try:
            from modules.database import SessionLocal
            from modules.models import AgentEvent, Agent, Ecosystem
            from collections import defaultdict

            db = SessionLocal()
            try:
                since = datetime.now(timezone.utc) - timedelta(hours=window_hours)

                query = db.query(AgentEvent).filter(
                    AgentEvent.timestamp >= since
                )

                if ecosystem_id:
                    query = query.filter(AgentEvent.ecosystem_id == ecosystem_id)

                events = query.all()

                if not events:
                    return {
                        "success": True,
                        "summary": "No events in the specified window.",
                        "total_events": 0,
                        "window_hours": window_hours,
                    }

                # Calculate stats
                category_counts = defaultdict(int)
                severity_counts = defaultdict(int)
                type_counts = defaultdict(int)
                agent_activity = defaultdict(int)
                ecosystem_activity = defaultdict(int)
                hourly_distribution = defaultdict(int)
                failed_count = 0

                for evt in events:
                    category_counts[evt.category] += 1
                    severity_counts[getattr(evt, "severity", "info")] += 1
                    type_counts[evt.event_type] += 1

                    if evt.agent_id:
                        agent_activity[evt.agent_id] += 1
                    if evt.ecosystem_id:
                        ecosystem_activity[evt.ecosystem_id] += 1

                    if evt.timestamp:
                        hour = evt.timestamp.strftime("%Y-%m-%d %H:00")
                        hourly_distribution[hour] += 1

                    if evt.status == "failed":
                        failed_count += 1

                # Get entity names for top active
                top_agents = sorted(agent_activity.items(), key=lambda x: -x[1])[:5]
                top_ecosystems = sorted(ecosystem_activity.items(), key=lambda x: -x[1])[:5]

                top_agent_details = []
                for agent_id, count in top_agents:
                    agent = db.query(Agent).filter(Agent.id == agent_id).first()
                    top_agent_details.append({
                        "agent_id": agent_id,
                        "name": agent.name if agent else f"Agent {agent_id}",
                        "event_count": count,
                    })

                top_ecosystem_details = []
                for eco_id, count in top_ecosystems:
                    eco = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
                    top_ecosystem_details.append({
                        "ecosystem_id": eco_id,
                        "name": eco.name if eco else f"Ecosystem {eco_id}",
                        "event_count": count,
                    })

                # Calculate rates
                error_count = severity_counts.get("error", 0) + severity_counts.get("critical", 0)
                error_rate = error_count / len(events) if events else 0

                # Highlights
                highlights = []
                if error_rate > 0.1:
                    highlights.append(f"High error rate: {error_rate:.1%} of events are errors")
                if failed_count > 10:
                    highlights.append(f"{failed_count} failed operations in the last {window_hours} hours")
                if category_counts.get("degradation", 0) > 0:
                    highlights.append(f"{category_counts['degradation']} degradation events detected")

                return {
                    "success": True,
                    "total_events": len(events),
                    "window_hours": window_hours,
                    "by_category": dict(category_counts),
                    "by_severity": dict(severity_counts),
                    "top_event_types": dict(sorted(type_counts.items(), key=lambda x: -x[1])[:10]),
                    "top_active_agents": top_agent_details,
                    "top_active_ecosystems": top_ecosystem_details,
                    "error_rate": round(error_rate, 3),
                    "failed_count": failed_count,
                    "hourly_distribution": dict(sorted(hourly_distribution.items())[-12:]),
                    "highlights": highlights,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get timeline summary: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_degradation_events(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        since_hours: int = 24,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Get recent degradation and recovery events.

        Focuses specifically on degradation timeline events for
        monitoring system health transitions.

        Note: Degradation events are often ecosystem-level (agent_id=NULL).
        The agent_id filter is ignored for this tool to show all relevant
        degradation events for the ecosystem.

        Args:
            ecosystem_id: Filter by ecosystem
            agent_id: Ignored for degradation events (they're ecosystem-level)
            since_hours: Look back this many hours (default 24)
            limit: Maximum events to return (default 50)

        Returns:
            Degradation events with state transition details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import AgentEvent, DegradationEvent as DegradationEventModel
            from sqlalchemy import desc, or_

            db = SessionLocal()
            try:
                since = datetime.now(timezone.utc) - timedelta(hours=since_hours)

                # Query both sources - AgentEvent (aggregated) and DegradationEvent (source)
                # Prefer aggregated if available, fall back to source

                query = db.query(AgentEvent).filter(
                    AgentEvent.timestamp >= since,
                    AgentEvent.category == "degradation"
                )

                if ecosystem_id:
                    query = query.filter(AgentEvent.ecosystem_id == ecosystem_id)

                # NOTE: We intentionally do NOT filter by agent_id for degradation events
                # because most degradation events are ecosystem-level (agent_id=NULL)

                aggregated_events = query.order_by(desc(AgentEvent.timestamp)).limit(limit).all()

                # Also get raw degradation events for comparison
                raw_query = db.query(DegradationEventModel).filter(
                    DegradationEventModel.created_at >= since
                )

                if agent_id:
                    raw_query = raw_query.filter(
                        DegradationEventModel.scope == "agent",
                        DegradationEventModel.entity_id == agent_id
                    )

                raw_count = raw_query.count()

                # Format output
                results = []
                for evt in aggregated_events:
                    metadata = evt.event_metadata or {}
                    results.append({
                        "event_id": str(evt.event_id),
                        "event_type": evt.event_type,
                        "title": evt.title,
                        "summary": evt.summary,
                        "severity": getattr(evt, "severity", "warning"),
                        "ecosystem_id": evt.ecosystem_id,
                        "agent_id": evt.agent_id,
                        "timestamp": evt.timestamp.isoformat() if evt.timestamp else None,
                        "scope": metadata.get("scope"),
                        "previous_status": metadata.get("previous_status"),
                        "new_status": metadata.get("new_status"),
                        "triggered_by": metadata.get("triggered_by"),
                        "threshold_key": metadata.get("threshold_key"),
                        "threshold_value": metadata.get("threshold_value"),
                        "actual_value": metadata.get("actual_value"),
                    })

                # Summary
                status_transitions = {}
                for evt in results:
                    transition = f"{evt.get('previous_status', '?')} → {evt.get('new_status', '?')}"
                    status_transitions[transition] = status_transitions.get(transition, 0) + 1

                return {
                    "success": True,
                    "events": results,
                    "returned_count": len(results),
                    "raw_source_count": raw_count,
                    "status_transitions": status_transitions,
                    "filters": {
                        "ecosystem_id": ecosystem_id,
                        "agent_id": agent_id,
                        "since_hours": since_hours,
                    },
                    "note": "Events from unified timeline (category=degradation)"
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get degradation events: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(name="get_degradation_history")
    async def get_degradation_history(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        since_hours: int = 24,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Alias for get_degradation_events using the incident-review wording."""
        return await self.get_degradation_events(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            since_hours=since_hours,
            limit=limit,
        )
