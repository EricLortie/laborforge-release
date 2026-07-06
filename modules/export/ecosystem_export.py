"""
Ecosystem Export Service

Comprehensive ecosystem data export with multiple profiles and options.
Supports full archives, data-only exports, and insights exports.

Usage:
    # CLI
    python -m modules.export.ecosystem_export --ecosystem-id 1 --profile data
    python -m modules.export.ecosystem_export --all --profile insights

    # Python
    from modules.export import export_ecosystem, ExportProfile
    result = export_ecosystem(db, ecosystem_id=1, profile=ExportProfile.DATA)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import func, text
from sqlalchemy.orm import Session

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

logger = logging.getLogger(__name__)


class ExportProfile(str, Enum):
    """Export profile determines what data is included."""
    FULL = "full"              # Everything including files
    DATA = "data"              # Runtime data without seed data
    INSIGHTS = "insights"      # Analysis-focused (conversations, memories, analytics)
    CONFIGURATION = "config"   # Settings and configuration only


@dataclass
class ExportOptions:
    """Options for customizing exports."""
    include_files: bool = False          # Include binary files from storage
    include_secrets: bool = False         # Include secrets (encrypted)
    include_logs: bool = True             # Include log entries
    include_analytics: bool = True        # Include analytics data
    include_version_history: bool = True  # Include EntityVersion history
    redact_pii: bool = False              # Redact personally identifiable info
    max_conversations: Optional[int] = None  # Limit conversations (None = all)
    max_messages_per_conversation: Optional[int] = None  # Limit messages
    compress: bool = True                 # Compress output


@dataclass
class ExportStatistics:
    """Statistics about the export."""
    ecosystems: int = 0
    agents: int = 0
    users: int = 0
    conversations: int = 0
    messages: int = 0
    memories: int = 0
    social_posts: int = 0
    files: int = 0
    workflows: int = 0
    workflow_executions: int = 0
    tasks: int = 0
    analytics_records: int = 0
    log_entries: int = 0
    total_size_bytes: int = 0


@dataclass
class ExportResult:
    """Result of an export operation."""
    success: bool
    export_path: Optional[str] = None
    manifest_path: Optional[str] = None
    statistics: ExportStatistics = field(default_factory=ExportStatistics)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0


class EcosystemExporter:
    """
    Comprehensive ecosystem data exporter.

    Exports ecosystem data in a structured JSON format suitable for:
    - Pre-reset data preservation
    - Analysis and insights
    - Environment migration
    - Backup and recovery
    """

    VERSION = "1.0"
    FORMAT = "laborforge-ecosystem-export"

    def __init__(
        self,
        db: Session,
        output_dir: str = "logs/exports",
        profile: ExportProfile = ExportProfile.DATA,
        options: Optional[ExportOptions] = None,
    ):
        self.db = db
        self.output_dir = Path(output_dir)
        self.profile = profile
        self.options = options or ExportOptions()
        self.stats = ExportStatistics()
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.checksums: Dict[str, str] = {}

    def export_ecosystem(self, ecosystem_id: int) -> ExportResult:
        """Export a single ecosystem."""
        from modules.models import Ecosystem

        start_time = datetime.now(timezone.utc)

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            return ExportResult(
                success=False,
                errors=[f"Ecosystem {ecosystem_id} not found"]
            )

        try:
            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            export_name = f"export_{ecosystem.slug}_{timestamp}"
            export_path = self.output_dir / export_name
            export_path.mkdir(parents=True, exist_ok=True)

            logger.info(f"Exporting ecosystem {ecosystem.slug} (ID: {ecosystem_id}) to {export_path}")

            # Export all data
            data = self._export_ecosystem_data(ecosystem)

            # Write files
            self._write_export_files(export_path, data)

            # Write manifest
            manifest = self._create_manifest(ecosystem, export_path)
            manifest_path = export_path / "manifest.json"
            self._write_json(manifest_path, manifest)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(f"Export complete: {self.stats.conversations} conversations, "
                       f"{self.stats.messages} messages, {self.stats.memories} memories")

            return ExportResult(
                success=True,
                export_path=str(export_path),
                manifest_path=str(manifest_path),
                statistics=self.stats,
                errors=self.errors,
                warnings=self.warnings,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Export failed: {e}", exc_info=True)
            return ExportResult(
                success=False,
                errors=[str(e)] + self.errors,
                warnings=self.warnings,
            )

    def _export_ecosystem_data(self, ecosystem) -> Dict[str, Any]:
        """Export all ecosystem data based on profile."""
        data = {
            "ecosystem": self._export_core_ecosystem(ecosystem),
            "agents": self._export_agents(ecosystem.id),
            "users": self._export_users(ecosystem.id),
        }

        # Conversations and messages
        if self.profile in [ExportProfile.FULL, ExportProfile.DATA, ExportProfile.INSIGHTS]:
            data["conversations"] = self._export_conversations(ecosystem.id)
            data["memories"] = self._export_memories(ecosystem.id)
            data["social"] = self._export_social(ecosystem.id)

        # Analytics
        if self.options.include_analytics and self.profile != ExportProfile.CONFIGURATION:
            data["analytics"] = self._export_analytics(ecosystem.id)

        # RLHF Feedback (for model training)
        if self.profile in [ExportProfile.FULL, ExportProfile.DATA, ExportProfile.INSIGHTS]:
            data["rlhf_feedback"] = self._export_rlhf_feedback(ecosystem.id)

        # Workflows
        if self.profile in [ExportProfile.FULL, ExportProfile.DATA]:
            data["workflows"] = self._export_workflows(ecosystem.id)
            data["tasks"] = self._export_tasks(ecosystem.id)

        # Configuration
        if self.profile in [ExportProfile.FULL, ExportProfile.CONFIGURATION]:
            data["configuration"] = self._export_configuration(ecosystem.id)

        # Content
        if self.profile in [ExportProfile.FULL, ExportProfile.DATA]:
            data["content"] = self._export_content(ecosystem.id)

        # Extended data for full exports
        if self.profile == ExportProfile.FULL:
            data["agent_events"] = self._export_agent_events(ecosystem.id)
            data["jobs"] = self._export_jobs(ecosystem.id)
            data["mcp"] = self._export_mcp(ecosystem.id)
            data["integrity_reports"] = self._export_integrity_reports(ecosystem.id)

        # Logs
        if self.options.include_logs and self.profile == ExportProfile.FULL:
            data["logs"] = self._export_logs(ecosystem.id)

        return data

    def _export_core_ecosystem(self, ecosystem) -> Dict[str, Any]:
        """Export core ecosystem data."""
        self.stats.ecosystems = 1

        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "cover_photo_url": ecosystem.cover_photo_url,
            "website_url": ecosystem.website_url,
            "contact_email": self._maybe_redact(ecosystem.contact_email, "email"),
            "settings": ecosystem.settings,
            "access_level": ecosystem.access_level,
            "access_config": ecosystem.access_config,
            "interaction_policy": ecosystem.interaction_policy,
            "rate_limits": ecosystem.rate_limits,
            "default_tools": ecosystem.default_tools,
            "system_agent_default_tools": ecosystem.system_agent_default_tools,
            "is_active": ecosystem.is_active,
            "is_platform": ecosystem.is_platform,
            "listed": ecosystem.listed,
            "featured": ecosystem.featured,
            "verified": ecosystem.verified,
            "indexable": ecosystem.indexable,
            "tags": ecosystem.tags,
            "categories": ecosystem.categories,
            "fork_policy": ecosystem.fork_policy,
            "attribution_required": ecosystem.attribution_required,
            "commercial_use_allowed": ecosystem.commercial_use_allowed,
            "forked_from_id": ecosystem.forked_from_id,
            "view_count": ecosystem.view_count,
            "interaction_count": ecosystem.interaction_count,
            "fork_count": ecosystem.fork_count,
            "a2a_enabled": ecosystem.a2a_enabled,
            "a2a_public_discovery": ecosystem.a2a_public_discovery,
            "created_at": self._serialize_datetime(ecosystem.created_at),
            "updated_at": self._serialize_datetime(ecosystem.updated_at),
            # Version history for ecosystem
            "version_history": (
                self._export_entity_versions("ecosystem", ecosystem.id)
                if self.options.include_version_history
                else []
            ),
        }

    def _export_agents(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export all agents in the ecosystem."""
        from modules.models import Agent, AgentMemory, AgentAvatar

        agents = self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
        self.stats.agents = len(agents)

        result = []
        for agent in agents:
            agent_data = {
                "id": agent.id,
                "name": agent.name,
                "slug": agent.slug,
                "email": self._maybe_redact(agent.email, "email") if agent.email else None,
                "persona": agent.persona,
                "instructions": agent.instructions,
                "model": agent.model,
                "provider": agent.provider,
                "tools": agent.tools,
                "capabilities": agent.capabilities,
                "confidence": agent.confidence,
                "memory_scope": agent.memory_scope,
                "enabled": agent.enabled,
                "is_platform_agent": agent.is_platform_agent,
                "response_format": agent.response_format,
                "avatar_config": agent.avatar_config,
                "avatar_enabled": agent.avatar_enabled,
                "settings": agent.settings,
                "listed": agent.listed,
                "featured": agent.featured,
                "access_level": agent.access_level,
                "access_config": agent.access_config,
                "created_at": self._serialize_datetime(agent.created_at),
                "updated_at": self._serialize_datetime(agent.updated_at),
            }

            # Include memories for this agent
            memories = self.db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == agent.id,
            ).all()

            agent_data["memories"] = [
                {
                    "id": m.id,
                    "memory_id": m.memory_id,
                    "memory_category": m.memory_category,
                    "content": m.content,
                    "structured_data": m.structured_data,
                    "importance_score": m.importance_score,
                    "accessed_count": m.accessed_count,
                    "source_conversation_id": m.source_conversation_id,
                    "created_at": self._serialize_datetime(m.created_at),
                    "updated_at": self._serialize_datetime(m.updated_at),
                }
                for m in memories
            ]
            self.stats.memories += len(memories)

            # Include version history if enabled
            if self.options.include_version_history:
                agent_data["version_history"] = self._export_entity_versions(
                    "agent", agent.id
                )

            result.append(agent_data)

        return result

    def _export_entity_versions(
        self, entity_type: str, entity_id: int
    ) -> List[Dict[str, Any]]:
        """Export version history for an entity."""
        from modules.models import EntityVersion

        versions = (
            self.db.query(EntityVersion)
            .filter(
                EntityVersion.entity_type == entity_type,
                EntityVersion.entity_id == entity_id,
            )
            .order_by(EntityVersion.version_number.desc())
            .limit(50)  # Limit to last 50 versions
            .all()
        )

        return [
            {
                "id": v.id,
                "version_number": v.version_number,
                "version_label": v.version_label,
                "change_summary": v.change_summary,
                "config_hash": v.config_hash,
                "is_active": v.is_active,
                "workspace": v.workspace,
                "created_at": self._serialize_datetime(v.created_at),
                "created_by_user_id": v.created_by_user_id,
                "forked_from_version_id": v.forked_from_version_id,
                # Note: config_snapshot excluded to reduce export size
                # Use version_service.get_version() to retrieve full snapshot
            }
            for v in versions
        ]

    def _export_users(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export user memberships."""
        from modules.models import UserEcosystemMembership, User

        memberships = (
            self.db.query(UserEcosystemMembership)
            .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
            .all()
        )
        self.stats.users = len(memberships)

        result = []
        for m in memberships:
            user = self.db.query(User).filter(User.id == m.user_id).first()
            if user:
                result.append({
                    "user_id": user.id,
                    "username": user.username,
                    "email": self._maybe_redact(user.email, "email"),
                    "display_name": getattr(user, "display_name", None),
                    "is_superuser": user.is_superuser,
                    "role": m.role,
                    "created_at": self._serialize_datetime(m.created_at),
                    "updated_at": self._serialize_datetime(m.updated_at),
                })

        return result

    def _export_conversations(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export conversations and messages."""
        from modules.models import Conversation, Message, Summary

        query = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id
        ).order_by(Conversation.created_at.desc())

        if self.options.max_conversations:
            query = query.limit(self.options.max_conversations)

        conversations = query.all()
        self.stats.conversations = len(conversations)

        result = []
        for conv in conversations:
            # Get messages
            msg_query = self.db.query(Message).filter(
                Message.conversation_id == conv.id
            ).order_by(Message.created_at.asc())

            if self.options.max_messages_per_conversation:
                msg_query = msg_query.limit(self.options.max_messages_per_conversation)

            messages = msg_query.all()
            self.stats.messages += len(messages)

            # Get summaries for this conversation
            summaries = self.db.query(Summary).filter(
                Summary.subject_type == "conversation",
                Summary.subject_id == conv.id,
            ).all()

            conv_data = {
                "id": conv.id,
                "title": conv.title,
                "conversation_type": conv.conversation_type,
                "status": conv.status,
                "agent_id": conv.agent_id,
                "created_by_user_id": conv.created_by_user_id,
                "message_count": conv.message_count,
                "total_tokens": conv.total_tokens,
                "orchestration_mode": conv.orchestration_mode,
                "participants": conv.participants,
                "conversation_metadata": conv.conversation_metadata,
                "last_activity_at": self._serialize_datetime(conv.last_activity_at),
                "created_at": self._serialize_datetime(conv.created_at),
                "updated_at": self._serialize_datetime(conv.updated_at),
                "messages": [
                    {
                        "id": msg.id,
                        "role": msg.role,
                        "sender": msg.sender,
                        "content": msg.content,
                        "content_type": msg.content_type,
                        "tokens_used": msg.tokens_used,
                        "model_used": msg.model_used,
                        "provider_used": msg.provider_used,
                        "tool_calls": msg.tool_calls,
                        "tools_used": msg.tools_used,
                        "reasoning": msg.reasoning,
                        "confidence": msg.confidence,
                        "message_metadata": msg.message_metadata,
                        "created_at": self._serialize_datetime(msg.created_at),
                    }
                    for msg in messages
                ],
                "summaries": [
                    {
                        "id": s.id,
                        "subject_type": s.subject_type,
                        "title": s.title,
                        "summary": s.summary,
                        "key_points": s.key_points,
                        "created_at": self._serialize_datetime(s.created_at),
                    }
                    for s in summaries
                ],
            }
            result.append(conv_data)

        return result

    def _export_memories(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export memory extraction tracking."""
        from modules.models import MemoryExtractionTracking

        tracking = self.db.query(MemoryExtractionTracking).filter(
            MemoryExtractionTracking.ecosystem_id == ecosystem_id
        ).all()

        return {
            "extraction_tracking": [
                {
                    "id": t.id,
                    "conversation_id": t.conversation_id,
                    "user_id": t.user_id,
                    "extraction_status": t.extraction_status,
                    "messages_since_extraction": t.messages_since_extraction,
                    "last_extracted_message_id": t.last_extracted_message_id,
                    "last_extraction_at": self._serialize_datetime(t.last_extraction_at),
                    "error_count": t.error_count,
                }
                for t in tracking
            ]
        }

    def _export_social(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export social posts and interactions."""
        from modules.models import SocialPost, SocialReaction, AgentRelationship

        posts = self.db.query(SocialPost).filter(
            SocialPost.ecosystem_id == ecosystem_id
        ).order_by(SocialPost.created_at.desc()).all()
        self.stats.social_posts = len(posts)

        relationships = self.db.query(AgentRelationship).filter(
            AgentRelationship.source_ecosystem_id == ecosystem_id
        ).all()

        return {
            "posts": [
                {
                    "id": p.id,
                    "author_agent_id": p.author_agent_id,
                    "author_user_id": p.author_user_id,
                    "post_type": p.post_type,
                    "title": p.title,
                    "content": p.content,
                    "tags": p.tags,
                    "visibility": p.visibility,
                    "parent_post_id": p.parent_post_id,
                    "thread_depth": p.thread_depth,
                    "reaction_counts": p.reaction_counts,
                    "comment_count": p.comment_count,
                    "related_ecosystem_id": p.related_ecosystem_id,
                    "location_context": p.location_context,
                    "created_at": self._serialize_datetime(p.created_at),
                    "edited_at": self._serialize_datetime(p.edited_at),
                    "reactions": [
                        {
                            "id": r.id,
                            "reactor_agent_id": getattr(r, 'reactor_agent_id', None),
                            "reactor_user_id": getattr(r, 'reactor_user_id', None),
                            "reaction_type": r.reaction_type,
                            "created_at": self._serialize_datetime(r.created_at),
                        }
                        for r in self.db.query(SocialReaction).filter(
                            SocialReaction.post_id == p.id
                        ).all()
                    ],
                }
                for p in posts
            ],
            "relationships": [
                {
                    "id": r.id,
                    "source_agent_id": r.source_agent_id,
                    "target_agent_id": r.target_agent_id,
                    "relationship_type": r.relationship_type,
                    "strength": getattr(r, 'strength', None),
                    "metadata": getattr(r, 'metadata', None),
                    "created_at": self._serialize_datetime(r.created_at),
                }
                for r in relationships
            ],
        }

    def _export_workflows(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export workflows and executions."""
        from modules.models import LangGraphWorkflow, WorkflowExecution

        workflows = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        ).all()
        self.stats.workflows = len(workflows)

        executions = self.db.query(WorkflowExecution).filter(
            WorkflowExecution.ecosystem_id == ecosystem_id
        ).order_by(WorkflowExecution.started_at.desc()).limit(1000).all()
        self.stats.workflow_executions = len(executions)

        workflow_list = []
        for w in workflows:
            workflow_data = {
                "id": w.id,
                "name": w.name,
                "slug": w.slug,
                "description": w.description,
                "is_active": w.is_active,
                "is_public": w.is_public,
                "reactflow_definition": w.reactflow_definition,
                "input_schema": w.input_schema,
                "output_schema": w.output_schema,
                "created_at": self._serialize_datetime(w.created_at),
            }
            # Include version history if enabled
            if self.options.include_version_history:
                workflow_data["version_history"] = self._export_entity_versions(
                    "workflow", w.id
                )
            workflow_list.append(workflow_data)

        return {
            "definitions": workflow_list,
            "executions": [
                {
                    "id": e.id,
                    "workflow_id": e.workflow_id,
                    "status": e.status,
                    "trigger_type": e.trigger_type,
                    "input_state": e.input_state,
                    "output_state": e.output_state,
                    "error_message": e.error_message,
                    "started_at": self._serialize_datetime(e.started_at),
                    "completed_at": self._serialize_datetime(e.completed_at),
                    "duration_ms": e.duration_ms,
                }
                for e in executions
            ],
        }

    def _export_tasks(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export tasks."""
        from modules.models import Task

        tasks = self.db.query(Task).filter(
            Task.ecosystem_id == ecosystem_id
        ).order_by(Task.created_at.desc()).limit(5000).all()
        self.stats.tasks = len(tasks)

        return [
            {
                "id": t.id,
                "task_id": t.task_id,
                "task_type": t.task_type,
                "task_category": t.task_category,
                "action_type": t.action_type,
                "status": t.status,
                "priority": t.priority,
                "description": t.description,
                "input_data": t.input_data,
                "result": t.result,
                "function_name": t.function_name,
                "function_params": t.function_params,
                "target_agent_id": t.target_agent_id,
                "scheduled_for": self._serialize_datetime(t.scheduled_for),
                "last_run": self._serialize_datetime(t.last_run),
                "next_run": self._serialize_datetime(t.next_run),
                "error": t.error,
                "retry_count": t.retry_count,
                "created_at": self._serialize_datetime(getattr(t, 'created_at', None)),
            }
            for t in tasks
        ]

    def _export_analytics(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export analytics data."""
        from modules.models import (
            EcosystemAnalytics, DashboardSnapshot, UnifiedCostRecord, MCPToolCallLog
        )

        analytics = self.db.query(EcosystemAnalytics).filter(
            EcosystemAnalytics.ecosystem_id == ecosystem_id
        ).order_by(EcosystemAnalytics.date.desc()).limit(365).all()

        snapshots = self.db.query(DashboardSnapshot).filter(
            DashboardSnapshot.ecosystem_id == ecosystem_id
        ).order_by(DashboardSnapshot.created_at.desc()).limit(100).all()

        costs = self.db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.ecosystem_id == ecosystem_id
        ).order_by(UnifiedCostRecord.created_at.desc()).limit(10000).all()

        tool_calls = self.db.query(MCPToolCallLog).filter(
            MCPToolCallLog.ecosystem_id == ecosystem_id
        ).order_by(MCPToolCallLog.timestamp.desc()).limit(10000).all()

        self.stats.analytics_records = len(analytics) + len(snapshots) + len(costs)

        return {
            "daily_metrics": [
                {
                    "date": str(a.date) if hasattr(a, 'date') else None,
                    "period_type": getattr(a, 'period_type', None),
                    "conversations_count": getattr(a, 'conversations_count', 0),
                    "messages_count": getattr(a, 'messages_count', 0),
                    "active_users": getattr(a, 'active_users', 0),
                    "active_agents": getattr(a, 'active_agents', 0),
                    "total_tokens": getattr(a, 'total_tokens', 0),
                    "total_cost": float(a.total_cost) if getattr(a, 'total_cost', None) else 0,
                }
                for a in analytics
            ],
            "dashboard_snapshots": [
                {
                    "id": s.id,
                    "scope": s.scope,
                    "snapshot_at": self._serialize_datetime(s.snapshot_at),
                    "generation_time_ms": s.generation_time_ms,
                    "dashboard_data": s.dashboard_data,
                    "created_at": self._serialize_datetime(s.created_at),
                }
                for s in snapshots
            ],
            "cost_records": [
                {
                    "id": c.id,
                    "modality": c.modality,
                    "model": c.model_name,
                    "provider": c.provider,
                    "input_tokens": c.input_tokens,
                    "output_tokens": c.output_tokens,
                    "total_cost": float(c.cost_usd) if c.cost_usd else 0,
                    "conversation_id": c.conversation_id,
                    "agent_id": c.agent_id,
                    "created_at": self._serialize_datetime(c.created_at),
                }
                for c in costs
            ],
            "tool_calls": [
                {
                    "id": t.id,
                    "tool_name": t.tool_name,
                    "mcp_instance_id": t.mcp_instance_id,
                    "success": t.success,
                    "duration_ms": t.duration_ms,
                    "agent_id": t.agent_id,
                    "conversation_id": t.conversation_id,
                    "error_message": t.error_message,
                    "timestamp": self._serialize_datetime(t.timestamp),
                }
                for t in tool_calls
            ],
        }

    def _export_rlhf_feedback(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export RLHF feedback data for model training."""
        from modules.models import Reaction, Message, Conversation

        # Get all RLHF reactions (feedback on messages)
        rlhf_types = {"helpful", "not_helpful", "accurate", "inaccurate"}
        reactions = self.db.query(Reaction).filter(
            Reaction.subject_ecosystem_id == ecosystem_id,
            Reaction.subject_type == "message",
            Reaction.reaction_type.in_(rlhf_types),
        ).order_by(Reaction.created_at.desc()).all()

        training_examples = []
        analytics = {
            "total_feedback": len(reactions),
            "positive_count": 0,
            "negative_count": 0,
            "issue_distribution": {},
            "model_performance": {},
        }

        for reaction in reactions:
            # Count positive/negative
            is_positive = reaction.reaction_type in {"helpful", "accurate"}
            if is_positive:
                analytics["positive_count"] += 1
            else:
                analytics["negative_count"] += 1

            # Get the message
            message = self.db.query(Message).filter(
                Message.id == reaction.subject_id
            ).first()
            if not message:
                continue

            # Get the preceding user message as prompt
            prompt_message = self.db.query(Message).filter(
                Message.conversation_id == message.conversation_id,
                Message.created_at < message.created_at,
                Message.role == "user",
            ).order_by(Message.created_at.desc()).first()

            prompt = prompt_message.content if prompt_message else ""

            # Extract issue categories from metadata
            issue_categories = []
            feedback_text = None
            if reaction.feedback_metadata:
                issue_categories = reaction.feedback_metadata.get("issue_categories", [])
                feedback_text = reaction.feedback_metadata.get("feedback_text")
                for cat in issue_categories:
                    analytics["issue_distribution"][cat] = (
                        analytics["issue_distribution"].get(cat, 0) + 1
                    )
                # Track model performance
                model = reaction.feedback_metadata.get("model_used", "unknown")
                if model not in analytics["model_performance"]:
                    analytics["model_performance"][model] = {"positive": 0, "negative": 0}
                if is_positive:
                    analytics["model_performance"][model]["positive"] += 1
                else:
                    analytics["model_performance"][model]["negative"] += 1

            training_examples.append({
                "message_id": message.id,
                "conversation_id": message.conversation_id,
                "prompt": prompt,
                "response": message.content,
                "feedback_type": reaction.reaction_type,
                "is_positive": is_positive,
                "issue_categories": issue_categories,
                "feedback_text": feedback_text,
                "model_used": message.model_used,
                "provider_used": message.provider_used,
                "reactor_type": reaction.reactor_type,
                "reactor_id": reaction.reactor_id,
                "created_at": self._serialize_datetime(reaction.created_at),
            })

        return {
            "training_examples": training_examples,
            "analytics": analytics,
        }

    def _export_configuration(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export configuration and provider settings."""
        from modules.models import (
            EmailProvider, FileStorageProvider, MCPServerInstance,
            SystemPromptTemplate, EcosystemSecret, EcosystemAPIKey
        )

        email_providers = self.db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id
        ).all()

        storage_providers = self.db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ecosystem_id
        ).all()

        mcp_instances = self.db.query(MCPServerInstance).filter(
            MCPServerInstance.ecosystem_id == ecosystem_id
        ).all()

        prompt_templates = self.db.query(SystemPromptTemplate).filter(
            SystemPromptTemplate.ecosystem_id == ecosystem_id
        ).all()

        config = {
            "email_providers": [
                {
                    "id": p.id,
                    "provider_name": p.provider_name,
                    "is_default": p.is_default,
                    "is_active": p.is_active,
                    "daily_limit": p.daily_limit,
                    "supports_inbound": p.supports_inbound,
                    # Exclude sensitive config
                }
                for p in email_providers
            ],
            "storage_providers": [
                {
                    "id": p.id,
                    "provider_name": p.provider_name,
                    "is_default": p.is_default,
                    "is_active": p.is_active,
                    "is_public": p.is_public,
                }
                for p in storage_providers
            ],
            "mcp_instances": [
                {
                    "id": m.id,
                    "instance_name": m.instance_name,
                    "definition_id": m.definition_id,
                    "status": m.status,
                    "enabled": m.enabled,
                    "last_health_check": self._serialize_datetime(m.last_health_check),
                }
                for m in mcp_instances
            ],
            "prompt_templates": [
                {
                    "id": t.id,
                    "template_key": t.template_key,
                    "template_type": t.template_type,
                    "name": t.name,
                    "description": t.description,
                    "content": t.content,
                    "variables": t.variables,
                    "is_system_template": t.is_system_template,
                }
                for t in prompt_templates
            ],
        }

        # Include secrets if requested
        if self.options.include_secrets:
            secrets = self.db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == ecosystem_id
            ).all()
            api_keys = self.db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id
            ).all()

            config["secrets"] = [
                {
                    "id": s.id,
                    "key": s.key,
                    "encrypted_value": s.encrypted_value,  # Still encrypted
                    "provider": s.provider,
                }
                for s in secrets
            ]
            config["api_keys"] = [
                {
                    "id": k.id,
                    "provider": k.provider,
                    "key_prefix": k.api_key[:8] + "..." if k.api_key else None,
                    "is_active": k.is_active,
                }
                for k in api_keys
            ]

        return config

    def _export_content(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export content and documents."""
        from modules.models import Content, ContentCategory, FileRecord

        content = self.db.query(Content).filter(
            Content.ecosystem_id == ecosystem_id
        ).all()

        categories = self.db.query(ContentCategory).filter(
            ContentCategory.ecosystem_id == ecosystem_id
        ).all()

        files = self.db.query(FileRecord).filter(
            FileRecord.ecosystem_id == ecosystem_id
        ).all()
        self.stats.files = len(files)

        return {
            "documents": [
                {
                    "id": c.id,
                    "filename": c.filename,
                    "path": c.path,
                    "slug": c.slug,
                    "category": c.category,
                    "category_id": c.category_id,
                    "agent_id": c.agent_id,
                    "created_by_user_id": c.created_by_user_id,
                    "created_by_agent_id": c.created_by_agent_id,
                    "vector_processing_status": c.vector_processing_status,
                    "uploaded_at": self._serialize_datetime(c.uploaded_at),
                }
                for c in content
            ],
            "categories": [
                {
                    "id": cat.id,
                    "name": cat.name,
                    "slug": cat.slug,
                    "description": cat.description,
                }
                for cat in categories
            ],
            "files": [
                {
                    "id": f.id,
                    "original_filename": f.original_filename,
                    "canonical_key": f.canonical_key,
                    "content_type": f.content_type,
                    "size_bytes": f.size_bytes,
                    "sha256_hash": f.sha256_hash,
                    "storage_provider_id": f.storage_provider_id,
                    "agent_id": f.agent_id,
                    "user_id": f.user_id,
                    "lf_kind": f.lf_kind,
                    "processing_status": f.processing_status,
                }
                for f in files
            ],
        }

    def _export_logs(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export log entries."""
        from modules.models import LogEntry

        logs = self.db.query(LogEntry).filter(
            LogEntry.ecosystem_id == ecosystem_id
        ).order_by(LogEntry.timestamp.desc()).limit(50000).all()
        self.stats.log_entries = len(logs)

        return [
            {
                "id": log.id,
                "log_id": log.log_id,
                "level": log.level,
                "message": log.message,
                "logger": log.logger,
                "category": log.category,
                "severity": log.severity,
                "trace_id": log.trace_id,
                "span_id": log.span_id,
                "timestamp": self._serialize_datetime(log.timestamp),
            }
            for log in logs
        ]

    def _export_agent_events(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export agent events (timeline/activity)."""
        from modules.models import AgentEvent

        try:
            events = self.db.query(AgentEvent).filter(
                AgentEvent.ecosystem_id == ecosystem_id
            ).order_by(AgentEvent.timestamp.desc()).limit(10000).all()

            return [
                {
                    "id": e.id,
                    "event_id": e.event_id,
                    "agent_id": e.agent_id,
                    "category": e.category,
                    "event_type": e.event_type,
                    "title": e.title,
                    "summary": e.summary,
                    "event_metadata": e.event_metadata,
                    "source_type": e.source_type,
                    "source_id": e.source_id,
                    "timestamp": self._serialize_datetime(e.timestamp),
                }
                for e in events
            ]
        except Exception as e:
            self.warnings.append(f"Could not export agent_events: {e}")
            return []

    def _export_jobs(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export job templates, releases, installs, and assignments."""
        from modules.models import JobTemplate, JobRelease, JobInstall, AgentJobAssignment

        try:
            installs = self.db.query(JobInstall).filter(
                JobInstall.ecosystem_id == ecosystem_id
            ).all()

            # Get related templates and releases
            release_ids = {i.release_id for i in installs if i.release_id}
            releases = self.db.query(JobRelease).filter(
                JobRelease.id.in_(release_ids)
            ).all() if release_ids else []

            template_ids = {r.template_id for r in releases if r.template_id}
            templates = self.db.query(JobTemplate).filter(
                JobTemplate.id.in_(template_ids)
            ).all() if template_ids else []

            # Get assignments
            install_ids = {i.id for i in installs}
            assignments = self.db.query(AgentJobAssignment).filter(
                AgentJobAssignment.job_install_id.in_(install_ids)
            ).all() if install_ids else []

            return {
                "templates": [
                    {
                        "id": t.id,
                        "slug": t.slug,
                        "display_name": t.display_name,
                        "description": t.description,
                        "category": t.category,
                        "owner_ecosystem_id": t.owner_ecosystem_id,
                        "created_at": self._serialize_datetime(t.created_at),
                    }
                    for t in templates
                ],
                "releases": [
                    {
                        "id": r.id,
                        "template_id": r.template_id,
                        "version": r.version,
                        "manifest_json": r.manifest_json,
                        "created_at": self._serialize_datetime(r.created_at),
                    }
                    for r in releases
                ],
                "installs": [
                    {
                        "id": i.id,
                        "release_id": i.release_id,
                        "status": i.status,
                        "install_config_overrides": i.install_config_overrides,
                        "created_at": self._serialize_datetime(i.created_at),
                    }
                    for i in installs
                ],
                "assignments": [
                    {
                        "id": a.id,
                        "job_install_id": a.job_install_id,
                        "agent_id": a.agent_id,
                        "stack_order": a.stack_order,
                        "assignment_overrides": a.assignment_overrides,
                        "created_at": self._serialize_datetime(a.created_at),
                    }
                    for a in assignments
                ],
            }
        except Exception as e:
            self.warnings.append(f"Could not export jobs: {e}")
            return {"templates": [], "releases": [], "installs": [], "assignments": []}

    def _export_mcp(self, ecosystem_id: int) -> Dict[str, Any]:
        """Export MCP server definitions, instances, and discovered tools."""
        from modules.models import MCPServerDefinition, MCPServerInstance, MCPDiscoveredTool

        try:
            instances = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.ecosystem_id == ecosystem_id
            ).all()

            # Get related definitions
            def_ids = {i.definition_id for i in instances if i.definition_id}
            definitions = self.db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id.in_(def_ids)
            ).all() if def_ids else []

            # Get discovered tools for these instances
            instance_ids = {i.id for i in instances}
            tools = self.db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id.in_(instance_ids)
            ).all() if instance_ids else []

            return {
                "definitions": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "display_name": d.display_name,
                        "description": d.description,
                        "transport_type": d.transport_type,
                        "scope": d.scope,
                        "is_official": d.is_official,
                        "is_internal": d.is_internal,
                        "auth_type": d.auth_type,
                    }
                    for d in definitions
                ],
                "instances": [
                    {
                        "id": i.id,
                        "instance_name": i.instance_name,
                        "definition_id": i.definition_id,
                        "status": i.status,
                        "enabled": i.enabled,
                        "container_name": i.container_name,
                        "oauth_status": i.oauth_status,
                        "last_health_check": self._serialize_datetime(i.last_health_check),
                    }
                    for i in instances
                ],
                "discovered_tools": [
                    {
                        "id": t.id,
                        "server_instance_id": t.server_instance_id,
                        "tool_name": t.tool_name,
                        "description": t.description,
                        "input_schema": t.input_schema,
                        "enabled": t.enabled,
                    }
                    for t in tools
                ],
            }
        except Exception as e:
            self.warnings.append(f"Could not export MCP: {e}")
            return {"definitions": [], "instances": [], "discovered_tools": []}

    def _export_integrity_reports(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Export system integrity reports."""
        from modules.models import SystemIntegrityReport

        try:
            reports = self.db.query(SystemIntegrityReport).filter(
                SystemIntegrityReport.ecosystem_id == ecosystem_id
            ).order_by(SystemIntegrityReport.created_at.desc()).limit(100).all()

            return [
                {
                    "id": r.id,
                    "scope": r.scope,
                    "mode": r.mode,
                    "status": r.status,
                    "summary": r.summary,
                    "checks": r.checks,
                    "report_metadata": r.report_metadata,
                    "created_at": self._serialize_datetime(r.created_at),
                }
                for r in reports
            ]
        except Exception as e:
            self.warnings.append(f"Could not export integrity_reports: {e}")
            return []

    def _write_export_files(self, export_path: Path, data: Dict[str, Any]) -> None:
        """Write export data to files."""
        # Write main files
        for key, value in data.items():
            if key == "conversations":
                # Write conversations to separate directory
                conv_dir = export_path / "conversations"
                conv_dir.mkdir(exist_ok=True)

                index = []
                for conv in value:
                    conv_file = conv_dir / f"{conv['id']}.json"
                    self._write_json(conv_file, conv)
                    index.append({
                        "id": conv["id"],
                        "title": conv.get("title"),
                        "message_count": len(conv.get("messages", [])),
                        "created_at": conv.get("created_at"),
                    })

                self._write_json(conv_dir / "index.json", index)
            else:
                file_path = export_path / f"{key}.json"
                self._write_json(file_path, value)

    def _write_json(self, path: Path, data: Any) -> None:
        """Write JSON data with checksum."""
        content = json.dumps(data, indent=2, ensure_ascii=False, default=str)
        path.write_text(content, encoding="utf-8")

        # Calculate checksum
        checksum = hashlib.sha256(content.encode()).hexdigest()
        self.checksums[str(path.name)] = f"sha256:{checksum}"
        self.stats.total_size_bytes += len(content.encode())

    def _create_manifest(self, ecosystem, export_path: Path) -> Dict[str, Any]:
        """Create export manifest."""
        return {
            "version": self.VERSION,
            "format": self.FORMAT,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "ecosystem": {
                "id": ecosystem.id,
                "slug": ecosystem.slug,
                "name": ecosystem.name,
            },
            "profile": self.profile.value,
            "options": {
                "include_files": self.options.include_files,
                "include_secrets": self.options.include_secrets,
                "include_logs": self.options.include_logs,
                "include_analytics": self.options.include_analytics,
                "redact_pii": self.options.redact_pii,
            },
            "statistics": {
                "ecosystems": self.stats.ecosystems,
                "agents": self.stats.agents,
                "users": self.stats.users,
                "conversations": self.stats.conversations,
                "messages": self.stats.messages,
                "memories": self.stats.memories,
                "social_posts": self.stats.social_posts,
                "files": self.stats.files,
                "workflows": self.stats.workflows,
                "workflow_executions": self.stats.workflow_executions,
                "tasks": self.stats.tasks,
                "analytics_records": self.stats.analytics_records,
                "log_entries": self.stats.log_entries,
                "total_size_bytes": self.stats.total_size_bytes,
            },
            "checksums": self.checksums,
            "errors": self.errors if self.errors else None,
            "warnings": self.warnings if self.warnings else None,
        }

    def _serialize_datetime(self, dt) -> Optional[str]:
        """Serialize datetime to ISO format."""
        if dt is None:
            return None
        return dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)

    def _maybe_redact(self, value: Optional[str], field_type: str) -> Optional[str]:
        """Optionally redact PII."""
        if not value or not self.options.redact_pii:
            return value

        if field_type == "email":
            parts = value.split("@")
            if len(parts) == 2:
                return f"{parts[0][:2]}***@{parts[1]}"

        return value


def export_ecosystem(
    db: Session,
    ecosystem_id: int,
    profile: ExportProfile = ExportProfile.DATA,
    options: Optional[ExportOptions] = None,
    output_dir: str = "logs/exports",
) -> ExportResult:
    """Convenience function to export a single ecosystem."""
    exporter = EcosystemExporter(db, output_dir, profile, options)
    return exporter.export_ecosystem(ecosystem_id)


class AgentExporter:
    """
    Portable agent exporter producing import-compatible YAML packages.

    Creates exports that match the `/imports/packages/` structure:
    - YAML agent definitions (same format as seeding)
    - Optional memories as separate YAML
    - Optional skills as separate YAML
    - Version history from the versioning system
    - Manifest with checksums and metadata

    Export can be directly copied to imports/ for re-seeding.
    """

    VERSION = "1.0"
    FORMAT = "laborforge-agent-package"

    def __init__(
        self,
        db: Session,
        output_dir: str = "logs/exports/agents",
        include_memories: bool = True,
        include_skills: bool = True,
        include_version_history: bool = True,  # Default true - uses versioning system
        include_conversations: bool = False,
        max_conversations: int = 50,
        redact_pii: bool = False,
        export_format: str = "yaml",  # "yaml" for import-compatible, "json" for API
    ):
        self.db = db
        self.output_dir = Path(output_dir)
        self.include_memories = include_memories
        self.include_skills = include_skills
        self.include_version_history = include_version_history
        self.include_conversations = include_conversations
        self.max_conversations = max_conversations
        self.redact_pii = redact_pii
        self.export_format = export_format
        self.checksums: Dict[str, str] = {}
        self.warnings: List[str] = []

    def export_agent(self, agent_id: int) -> ExportResult:
        """Export a single agent as a portable package.

        Creates a package structure matching /imports/packages/:
        ```
        agent_{slug}_{timestamp}/
        ├── manifest.yaml           # Package metadata
        ├── agent.yaml              # Agent definition (import-compatible)
        ├── memories.yaml           # Agent memories (optional)
        ├── skills.yaml             # Assigned skills (optional)
        ├── version_history.yaml    # From versioning system (optional)
        └── conversations/          # Sample conversations (optional)
        ```
        """
        from modules.models import Agent

        start_time = datetime.now(timezone.utc)

        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return ExportResult(
                success=False,
                errors=[f"Agent {agent_id} not found"]
            )

        try:
            # Create export directory
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            export_name = f"agent_{agent.slug}_{timestamp}"
            export_path = self.output_dir / export_name
            export_path.mkdir(parents=True, exist_ok=True)

            logger.info(f"Exporting agent {agent.slug} (ID: {agent_id}) to {export_path}")

            # Build export data
            data = self._build_agent_export(agent)

            # Write files in YAML format (import-compatible)
            self._write_export_files(export_path, data)

            # Write manifest
            manifest = self._create_manifest(agent, data, export_path)
            manifest_path = export_path / "manifest.yaml"
            self._write_yaml(manifest_path, manifest)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            stats = ExportStatistics(
                agents=1,
                memories=len(data.get("memories", [])),
                conversations=len(data.get("conversations", [])),
                messages=sum(
                    len(c.get("messages", []))
                    for c in data.get("conversations", [])
                ),
            )

            logger.info(f"Agent export complete: {stats.memories} memories, "
                       f"{stats.conversations} conversations")

            return ExportResult(
                success=True,
                export_path=str(export_path),
                manifest_path=str(manifest_path),
                statistics=stats,
                warnings=self.warnings,
                duration_seconds=duration,
            )

        except Exception as e:
            logger.error(f"Agent export failed: {e}", exc_info=True)
            return ExportResult(
                success=False,
                errors=[str(e)],
                warnings=self.warnings,
            )

    def _build_agent_export(self, agent) -> Dict[str, Any]:
        """Build complete agent export data in import-compatible format."""
        from modules.models import (
            Agent, AgentMemory, Skill, AgentSkillAssignment,
            Conversation, Message, EntityVersion, Ecosystem,
            MCPServerInstance, MCPServerDefinition,
        )

        # Get ecosystem info for context
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == agent.ecosystem_id
        ).first()

        # Build agent definition matching imports/packages/.../agents/{slug}.yaml format
        agent_yaml = self._serialize_agent_yaml(agent, ecosystem)

        data: Dict[str, Any] = {
            "agent": agent_yaml,
            "ecosystem_context": {
                "slug": ecosystem.slug if ecosystem else None,
                "name": ecosystem.name if ecosystem else None,
            },
        }

        # Include memories
        if self.include_memories:
            memories = self.db.query(AgentMemory).filter(
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == agent.id,
            ).all()
            data["memories"] = [self._serialize_memory(m) for m in memories]

        # Include skills
        if self.include_skills:
            assignments = self.db.query(AgentSkillAssignment).filter(
                AgentSkillAssignment.agent_id == agent.id
            ).all()
            skill_ids = [a.skill_id for a in assignments]
            skills = self.db.query(Skill).filter(Skill.id.in_(skill_ids)).all() if skill_ids else []
            data["skills"] = [self._serialize_skill_yaml(s) for s in skills]
            data["skill_assignments"] = [
                {
                    "skill_slug": self._get_skill_slug(a.skill_id),
                    "enabled": a.enabled,
                    "config_overrides": a.config_overrides,
                }
                for a in assignments
            ]

        # Include MCP server requirements
        if agent.tools:
            mcp_requirements = self._extract_mcp_requirements(agent)
            data["mcp_requirements"] = mcp_requirements

        # Include version history from versioning system
        if self.include_version_history:
            data["version_history"] = self._get_version_history(agent)

        # Include conversations (limited) - kept as JSON for data preservation
        if self.include_conversations:
            data["conversations"] = self._export_agent_conversations(agent)

        return data

    def _serialize_agent_yaml(self, agent, ecosystem) -> Dict[str, Any]:
        """Serialize agent in format matching imports/packages/.../agents/{slug}.yaml.

        Delegates to `AgentSnapshot.to_export_dict`. The snapshot reads from
        `version_service.SNAPSHOT_FIELDS["agent"]` (the canonical raw layer)
        and produces an output byte-compatible with the legacy hand-rolled
        serialization that previously lived here — pinned by source-contract
        tests in `tests/unit/snapshots/test_agent_snapshot.py`.

        The `ecosystem` parameter is kept for backwards compatibility on the
        callsite at `_build_agent_export` but is no longer read here — the
        snapshot's own `ecosystem` field carries the slug needed for the
        `ecosystem_name` key.
        """
        from modules.snapshots import AgentSnapshot

        snap = AgentSnapshot.build_minimal(self.db, agent)
        return snap.to_export_dict(redact_pii=self.redact_pii)

    def _serialize_skill_yaml(self, skill) -> Dict[str, Any]:
        """Serialize skill in import-compatible format."""
        skill_yaml = {
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
        }

        if skill.prompt_template:
            skill_yaml["prompt_template"] = skill.prompt_template
        if skill.input_schema:
            skill_yaml["input_schema"] = skill.input_schema
        if skill.required_tools:
            skill_yaml["required_tools"] = skill.required_tools
        if skill.category:
            skill_yaml["category"] = skill.category
        if skill.tags:
            skill_yaml["tags"] = skill.tags

        # External skill source info (for re-import from registry)
        source_registry = getattr(skill, "source_registry", None)
        if source_registry:
            skill_yaml["source"] = {
                "registry": source_registry,
                "slug": getattr(skill, "source_slug", skill.slug),
                "version": getattr(skill, "source_version", None),
            }

        return skill_yaml

    def _get_skill_slug(self, skill_id: int) -> str:
        """Get skill slug by ID."""
        from modules.models import Skill
        skill = self.db.query(Skill).filter(Skill.id == skill_id).first()
        return skill.slug if skill else f"skill_{skill_id}"

    def _get_version_history(self, agent) -> List[Dict[str, Any]]:
        """Get version history from the versioning system."""
        from modules.models import EntityVersion, Deployment

        versions = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == "agent",
            EntityVersion.entity_id == agent.id,
        ).order_by(EntityVersion.version_number.desc()).limit(20).all()

        history = []
        for v in versions:
            # Get deployments for this version
            deployments = self.db.query(Deployment).filter(
                Deployment.version_id == v.id
            ).all()

            version_data = {
                "version_number": v.version_number,
                "version_label": v.version_label,
                "change_summary": v.change_summary,
                "config_hash": v.config_hash,
                "is_active": v.is_active,
                "workspace": v.workspace,
                "created_at": self._serialize_datetime(v.created_at),
                "created_by_user_id": v.created_by_user_id,
            }

            # Include config snapshot for active/deployed versions
            if v.is_active and v.config_snapshot:
                version_data["config_snapshot"] = v.config_snapshot

            if deployments:
                version_data["deployments"] = [
                    {
                        "workspace": d.workspace,
                        "status": d.status,
                        "deployed_at": self._serialize_datetime(d.deployed_at),
                    }
                    for d in deployments
                ]

            history.append(version_data)

        return history

    def _export_agent_conversations(self, agent) -> List[Dict[str, Any]]:
        """Export agent conversations (kept as structured data, not YAML)."""
        from modules.models import Conversation, Message

        conversations = self.db.query(Conversation).filter(
            Conversation.agent_id == agent.id
        ).order_by(Conversation.created_at.desc()).limit(self.max_conversations).all()

        result = []
        for conv in conversations:
            messages = self.db.query(Message).filter(
                Message.conversation_id == conv.id
            ).order_by(Message.created_at.asc()).all()

            result.append({
                "id": conv.id,
                "title": conv.title,
                "status": conv.status,
                "message_count": conv.message_count,
                "created_at": self._serialize_datetime(conv.created_at),
                "messages": [
                    {
                        "role": m.role,
                        "content": m.content,
                        "model_used": m.model_used,
                        "tokens_used": m.tokens_used,
                        "created_at": self._serialize_datetime(m.created_at),
                    }
                    for m in messages
                ],
            })

        return result

    def _serialize_memory(self, memory) -> Dict[str, Any]:
        """Serialize memory for export (YAML-compatible)."""
        return {
            "memory_id": memory.memory_id,
            "category": memory.memory_category,
            "content": memory.content,
            "structured_data": memory.structured_data,
            "importance_score": memory.importance_score,
            "accessed_count": memory.accessed_count,
            "created_at": self._serialize_datetime(memory.created_at),
        }

    def _extract_mcp_requirements(self, agent) -> List[Dict[str, Any]]:
        """Extract MCP server requirements from agent tools."""
        from modules.models import MCPServerDefinition, MCPDiscoveredTool

        requirements = []
        if not agent.tools:
            return requirements

        # Find MCP tools in agent's tool list
        for tool_name in agent.tools:
            # Check if this is an MCP tool
            discovered = self.db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.tool_name == tool_name
            ).first()

            if discovered and discovered.server_instance_id:
                from modules.models import MCPServerInstance
                instance = self.db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == discovered.server_instance_id
                ).first()

                if instance and instance.definition_id:
                    definition = self.db.query(MCPServerDefinition).filter(
                        MCPServerDefinition.id == instance.definition_id
                    ).first()

                    if definition:
                        # Check if already added
                        existing = [r for r in requirements if r["name"] == definition.name]
                        if not existing:
                            requirements.append({
                                "name": definition.name,
                                "display_name": definition.display_name,
                                "transport_type": definition.transport_type,
                                "scope": definition.scope,
                                "is_official": definition.is_official,
                                "tools_used": [tool_name],
                            })
                        else:
                            existing[0]["tools_used"].append(tool_name)

        return requirements

    def _write_export_files(self, export_path: Path, data: Dict[str, Any]) -> None:
        """Write export data to YAML files (import-compatible)."""
        # Write main agent file (YAML - can be copied to imports/)
        self._write_yaml(export_path / "agent.yaml", data["agent"])

        # Write ecosystem context
        self._write_yaml(export_path / "ecosystem_context.yaml", data.get("ecosystem_context", {}))

        # Write optional files
        if "memories" in data and data["memories"]:
            self._write_yaml(export_path / "memories.yaml", {
                "agent_slug": data["agent"]["slug"],
                "memories": data["memories"],
            })

        if "skills" in data and data["skills"]:
            self._write_yaml(export_path / "skills.yaml", data["skills"])
            if "skill_assignments" in data:
                self._write_yaml(export_path / "skill_assignments.yaml", data["skill_assignments"])

        if "mcp_requirements" in data and data["mcp_requirements"]:
            self._write_yaml(export_path / "mcp_requirements.yaml", data["mcp_requirements"])

        if "version_history" in data and data["version_history"]:
            self._write_yaml(export_path / "version_history.yaml", {
                "entity_type": "agent",
                "entity_slug": data["agent"]["slug"],
                "versions": data["version_history"],
            })

        # Conversations kept as JSON (large data, not for re-import)
        if "conversations" in data and data["conversations"]:
            conv_dir = export_path / "conversations"
            conv_dir.mkdir(exist_ok=True)
            for conv in data["conversations"]:
                self._write_json(conv_dir / f"{conv['id']}.json", conv)

    def _write_yaml(self, path: Path, data: Any) -> None:
        """Write YAML with checksum tracking."""
        if not YAML_AVAILABLE:
            # Fallback to JSON if YAML not available
            self._write_json(path.with_suffix(".json"), data)
            self.warnings.append(f"YAML not available, wrote {path.stem}.json instead")
            return

        content = yaml.dump(
            data,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=120,
        )
        path.write_text(content, encoding="utf-8")
        checksum = hashlib.sha256(content.encode()).hexdigest()
        self.checksums[str(path.name)] = f"sha256:{checksum}"

    def _write_json(self, path: Path, data: Any) -> None:
        """Write JSON with checksum tracking."""
        content = json.dumps(data, indent=2, ensure_ascii=False, default=str)
        path.write_text(content, encoding="utf-8")
        checksum = hashlib.sha256(content.encode()).hexdigest()
        self.checksums[str(path.name)] = f"sha256:{checksum}"

    def _create_manifest(self, agent, data: Dict[str, Any], export_path: Path) -> Dict[str, Any]:
        """Create export manifest (YAML format, matches package system)."""
        # Get current version from versioning system
        current_version = None
        if data.get("version_history"):
            current_version = data["version_history"][0] if data["version_history"] else None

        return {
            # Package metadata
            "package": {
                "format": self.FORMAT,
                "format_version": self.VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "source_instance": "laborforge",  # Could be configurable
            },
            # Agent summary
            "agent": {
                "slug": agent.slug,
                "name": agent.name,
                "ecosystem": data.get("ecosystem_context", {}).get("slug"),
                "model": agent.model,
                "provider": agent.provider,
                "enabled": agent.enabled,
                "is_platform_agent": agent.is_platform_agent,
            },
            # Version info from versioning system
            "version": {
                "current_version": current_version.get("version_number") if current_version else 1,
                "config_hash": current_version.get("config_hash") if current_version else None,
                "versions_included": len(data.get("version_history", [])),
            },
            # Contents summary
            "contents": {
                "agent_yaml": True,
                "memories": {
                    "included": bool(data.get("memories")),
                    "count": len(data.get("memories", [])),
                },
                "skills": {
                    "included": bool(data.get("skills")),
                    "count": len(data.get("skills", [])),
                },
                "mcp_requirements": {
                    "included": bool(data.get("mcp_requirements")),
                    "servers": [r["name"] for r in data.get("mcp_requirements", [])],
                },
                "version_history": {
                    "included": bool(data.get("version_history")),
                    "count": len(data.get("version_history", [])),
                },
                "conversations": {
                    "included": bool(data.get("conversations")),
                    "count": len(data.get("conversations", [])),
                },
            },
            # Import instructions
            "import_instructions": {
                "copy_to": f"imports/packages/platform/ecosystems/<ecosystem>/agents/{agent.slug}.yaml",
                "files": {
                    "agent.yaml": "Copy to agents/ directory",
                    "skills.yaml": "Skills will be auto-imported if not present",
                    "memories.yaml": "Use memory import tool or API",
                },
            },
            # File checksums for integrity
            "checksums": self.checksums,
            # Any warnings
            "warnings": self.warnings if self.warnings else None,
        }

    def _serialize_datetime(self, dt) -> Optional[str]:
        """Serialize datetime to ISO format."""
        if dt is None:
            return None
        return dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)

    def _maybe_redact(self, value: Optional[str], field_type: str) -> Optional[str]:
        """Optionally redact PII."""
        if not value or not self.redact_pii:
            return value
        if field_type == "email":
            parts = value.split("@")
            if len(parts) == 2:
                return f"{parts[0][:2]}***@{parts[1]}"
        return value


def export_agent(
    db: Session,
    agent_id: int,
    output_dir: str = "logs/exports/agents",
    include_memories: bool = True,
    include_skills: bool = True,
    include_version_history: bool = True,  # Default true - leverages versioning system
    include_conversations: bool = False,
    max_conversations: int = 50,
    redact_pii: bool = False,
    export_format: str = "yaml",  # "yaml" for import-compatible
) -> ExportResult:
    """Export a single agent as a portable YAML package.

    Creates an import-compatible package that can be:
    - Copied directly to imports/packages/.../agents/ for re-seeding
    - Used for backup and version control
    - Shared between LaborForge instances

    The export includes version history from the versioning system,
    allowing rollback and deployment tracking to persist.
    """
    exporter = AgentExporter(
        db,
        output_dir=output_dir,
        include_memories=include_memories,
        include_skills=include_skills,
        include_version_history=include_version_history,
        include_conversations=include_conversations,
        max_conversations=max_conversations,
        redact_pii=redact_pii,
        export_format=export_format,
    )
    return exporter.export_agent(agent_id)


def export_agents_by_slug(
    db: Session,
    slugs: List[str],
    ecosystem_id: Optional[int] = None,
    output_dir: str = "logs/exports/agents",
    **kwargs,
) -> Dict[str, Any]:
    """Export multiple agents by slug."""
    from modules.models import Agent

    query = db.query(Agent).filter(Agent.slug.in_(slugs))
    if ecosystem_id:
        query = query.filter(Agent.ecosystem_id == ecosystem_id)

    agents = query.all()
    results = []

    for agent in agents:
        result = export_agent(db, agent.id, output_dir=output_dir, **kwargs)
        results.append({
            "agent_id": agent.id,
            "agent_slug": agent.slug,
            "success": result.success,
            "export_path": result.export_path,
            "errors": result.errors,
        })

    return {
        "success": all(r["success"] for r in results),
        "agents_exported": len([r for r in results if r["success"]]),
        "results": results,
    }


def export_all_ecosystems(
    db: Session,
    profile: ExportProfile = ExportProfile.DATA,
    options: Optional[ExportOptions] = None,
    output_dir: str = "logs/exports",
    ecosystem_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Export multiple ecosystems."""
    from modules.models import Ecosystem

    if ecosystem_ids:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()
    else:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

    results = []
    total_stats = ExportStatistics()

    for eco in ecosystems:
        logger.info(f"Exporting ecosystem: {eco.name} (ID: {eco.id})")
        result = export_ecosystem(db, eco.id, profile, options, output_dir)
        results.append({
            "ecosystem_id": eco.id,
            "ecosystem_slug": eco.slug,
            "success": result.success,
            "export_path": result.export_path,
            "statistics": {
                "conversations": result.statistics.conversations,
                "messages": result.statistics.messages,
                "memories": result.statistics.memories,
            },
            "errors": result.errors,
        })

        # Aggregate stats
        total_stats.ecosystems += 1
        total_stats.agents += result.statistics.agents
        total_stats.conversations += result.statistics.conversations
        total_stats.messages += result.statistics.messages
        total_stats.memories += result.statistics.memories
        total_stats.total_size_bytes += result.statistics.total_size_bytes

    return {
        "success": all(r["success"] for r in results),
        "ecosystems_exported": len(results),
        "results": results,
        "total_statistics": {
            "ecosystems": total_stats.ecosystems,
            "agents": total_stats.agents,
            "conversations": total_stats.conversations,
            "messages": total_stats.messages,
            "memories": total_stats.memories,
            "total_size_bytes": total_stats.total_size_bytes,
        },
    }


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Export ecosystem or agent data for archival or analysis"
    )

    # Create subparsers for ecosystem vs agent export
    subparsers = parser.add_subparsers(dest="command", help="Export type")

    # Ecosystem export (default behavior)
    eco_parser = subparsers.add_parser("ecosystem", help="Export ecosystem data")
    eco_parser.add_argument(
        "--ecosystem-id", "-e",
        type=int,
        help="Ecosystem ID to export"
    )
    eco_parser.add_argument(
        "--all", "-a",
        action="store_true",
        help="Export all active ecosystems"
    )
    eco_parser.add_argument(
        "--profile", "-p",
        type=str,
        choices=["full", "data", "insights", "config"],
        default="data",
        help="Export profile (default: data)"
    )
    eco_parser.add_argument(
        "--output", "-o",
        type=str,
        default="logs/exports",
        help="Output directory (default: logs/exports)"
    )
    eco_parser.add_argument(
        "--include-secrets",
        action="store_true",
        help="Include encrypted secrets in export"
    )
    eco_parser.add_argument(
        "--include-logs",
        action="store_true",
        help="Include log entries in export"
    )
    eco_parser.add_argument(
        "--redact-pii",
        action="store_true",
        help="Redact personally identifiable information"
    )

    # Agent export
    agent_parser = subparsers.add_parser("agent", help="Export portable agent package")
    agent_parser.add_argument(
        "--agent-id", "-a",
        type=int,
        help="Agent ID to export"
    )
    agent_parser.add_argument(
        "--slug", "-s",
        type=str,
        help="Agent slug to export"
    )
    agent_parser.add_argument(
        "--ecosystem-id", "-e",
        type=int,
        help="Ecosystem ID (required with --slug)"
    )
    agent_parser.add_argument(
        "--output", "-o",
        type=str,
        default="logs/exports/agents",
        help="Output directory (default: logs/exports/agents)"
    )
    agent_parser.add_argument(
        "--include-memories",
        action="store_true",
        default=True,
        help="Include agent memories (default: True)"
    )
    agent_parser.add_argument(
        "--no-memories",
        action="store_true",
        help="Exclude agent memories"
    )
    agent_parser.add_argument(
        "--include-skills",
        action="store_true",
        default=True,
        help="Include assigned skills (default: True)"
    )
    agent_parser.add_argument(
        "--no-skills",
        action="store_true",
        help="Exclude skills"
    )
    agent_parser.add_argument(
        "--include-conversations",
        action="store_true",
        help="Include recent conversations"
    )
    agent_parser.add_argument(
        "--max-conversations",
        type=int,
        default=50,
        help="Max conversations to include (default: 50)"
    )
    agent_parser.add_argument(
        "--include-versions",
        action="store_true",
        help="Include version history"
    )
    agent_parser.add_argument(
        "--redact-pii",
        action="store_true",
        help="Redact personally identifiable information"
    )

    # For backward compatibility, also support old-style arguments
    parser.add_argument(
        "--ecosystem-id", "-e",
        type=int,
        help="Ecosystem ID to export (legacy mode)"
    )
    parser.add_argument(
        "--all", "-a",
        action="store_true",
        help="Export all active ecosystems (legacy mode)"
    )
    parser.add_argument(
        "--profile", "-p",
        type=str,
        choices=["full", "data", "insights", "config"],
        default="data",
        help="Export profile (legacy mode)"
    )
    parser.add_argument(
        "--output", "-o",
        type=str,
        default="logs/exports",
        help="Output directory (legacy mode)"
    )
    parser.add_argument(
        "--include-secrets",
        action="store_true",
        help="Include encrypted secrets (legacy mode)"
    )
    parser.add_argument(
        "--include-logs",
        action="store_true",
        help="Include log entries (legacy mode)"
    )
    parser.add_argument(
        "--redact-pii",
        action="store_true",
        help="Redact PII (legacy mode)"
    )

    args = parser.parse_args()

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )

    # Create database session
    from modules.database import SessionLocal
    db = SessionLocal()

    try:
        # Handle agent export
        if args.command == "agent":
            _handle_agent_export(db, args)
        # Handle ecosystem export (including legacy mode)
        elif args.command == "ecosystem" or args.ecosystem_id or args.all:
            _handle_ecosystem_export(db, args)
        else:
            parser.print_help()
            sys.exit(1)

    finally:
        db.close()


def _handle_agent_export(db: Session, args) -> None:
    """Handle agent export command."""
    from modules.models import Agent

    # Resolve agent
    agent_id = args.agent_id
    if not agent_id and args.slug:
        query = db.query(Agent).filter(Agent.slug == args.slug)
        if args.ecosystem_id:
            query = query.filter(Agent.ecosystem_id == args.ecosystem_id)
        agent = query.first()
        if not agent:
            print(f"\nAgent '{args.slug}' not found")
            sys.exit(1)
        agent_id = agent.id

    if not agent_id:
        print("\nEither --agent-id or --slug is required")
        sys.exit(1)

    logger.info(f"Exporting agent {agent_id}...")

    result = export_agent(
        db,
        agent_id=agent_id,
        output_dir=args.output,
        include_memories=not args.no_memories,
        include_skills=not args.no_skills,
        include_version_history=args.include_versions,
        include_conversations=args.include_conversations,
        max_conversations=args.max_conversations,
        redact_pii=args.redact_pii,
    )

    if result.success:
        print(f"\n{'='*60}")
        print("AGENT EXPORT COMPLETE")
        print(f"{'='*60}")
        print(f"Export path: {result.export_path}")
        print(f"Memories: {result.statistics.memories}")
        if result.statistics.conversations:
            print(f"Conversations: {result.statistics.conversations}")
            print(f"Messages: {result.statistics.messages}")
        print(f"Duration: {result.duration_seconds:.2f}s")
        if result.warnings:
            print("\nWarnings:")
            for w in result.warnings:
                print(f"  - {w}")
    else:
        print(f"\nEXPORT FAILED")
        for error in result.errors:
            print(f"  Error: {error}")
        sys.exit(1)


def _handle_ecosystem_export(db: Session, args) -> None:
    """Handle ecosystem export command."""
    if not args.ecosystem_id and not args.all:
        print("\nEither --ecosystem-id or --all is required")
        sys.exit(1)

    profile = ExportProfile(args.profile)
    options = ExportOptions(
        include_secrets=getattr(args, 'include_secrets', False),
        include_logs=getattr(args, 'include_logs', False) or args.profile == "full",
        redact_pii=getattr(args, 'redact_pii', False),
    )

    if args.all:
        logger.info("Exporting all active ecosystems...")
        result = export_all_ecosystems(db, profile, options, args.output)

        print(f"\n{'='*60}")
        print("EXPORT COMPLETE")
        print(f"{'='*60}")
        print(f"Ecosystems exported: {result['ecosystems_exported']}")
        print(f"Total conversations: {result['total_statistics']['conversations']}")
        print(f"Total messages: {result['total_statistics']['messages']}")
        print(f"Total memories: {result['total_statistics']['memories']}")
        print(f"Total size: {result['total_statistics']['total_size_bytes'] / 1024 / 1024:.2f} MB")

        for r in result["results"]:
            status = "OK" if r["success"] else "FAILED"
            print(f"  - {r['ecosystem_slug']}: {status} -> {r['export_path']}")

    else:
        logger.info(f"Exporting ecosystem {args.ecosystem_id}...")
        result = export_ecosystem(db, args.ecosystem_id, profile, options, args.output)

        if result.success:
            print(f"\n{'='*60}")
            print("EXPORT COMPLETE")
            print(f"{'='*60}")
            print(f"Export path: {result.export_path}")
            print(f"Agents: {result.statistics.agents}")
            print(f"Conversations: {result.statistics.conversations}")
            print(f"Messages: {result.statistics.messages}")
            print(f"Memories: {result.statistics.memories}")
            print(f"Social posts: {result.statistics.social_posts}")
            print(f"Files: {result.statistics.files}")
            print(f"Total size: {result.statistics.total_size_bytes / 1024 / 1024:.2f} MB")
            print(f"Duration: {result.duration_seconds:.2f}s")
        else:
            print(f"\nEXPORT FAILED")
            for error in result.errors:
                print(f"  Error: {error}")
            sys.exit(1)


if __name__ == "__main__":
    main()
