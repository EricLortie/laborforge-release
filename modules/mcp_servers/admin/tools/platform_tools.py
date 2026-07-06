"""
Platform Management Tools Mixin

Provides MCP tools for platform health, tool discovery, package management,
and ecosystem notices.
Extracted from AdminServer for maintainability.
"""

import logging
import re
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class PlatformToolsMixin:
    """
    Mixin providing platform management tools.

    Tools:
        Tool Discovery:
        - search_available_tools: Search for tools by description
        - get_tool_embedding_stats: Get tool embedding statistics
        - refresh_tool_embeddings: Refresh embeddings for tools

        Package Management:
        - validate_package: Validate a YAML package
        - diff_package: Show what would change if package is installed
        - install_package: Install a YAML package

        Platform Health:
        - get_platform_health: Get quick health status
        - get_platform_capabilities: Get platform architecture overview
        - get_recent_logs: Retrieve recent log entries

        Notices:
        - create_ecosystem_notice: Create a notice banner
        - list_ecosystem_notices: List ecosystem notices
        - list_visible_notices: List visible notices
        - deactivate_notice: Deactivate a notice
    """

    # ========================================================================
    # TOOL DISCOVERY AND MANAGEMENT
    # ========================================================================

    @mcp_tool()
    async def search_available_tools(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        category: Optional[str] = None,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """
        Search for available tools by describing what you need.

        Use this to discover capabilities that may not be in your current tool set.
        Describe what you want to do in natural language.

        Examples:
        - "save information for later" -> memory tools
        - "search the internet" -> web search tools
        - "analyze uploaded documents" -> content/RAG tools
        - "send an email" -> email tools
        - "manage calendar" -> calendar tools

        Args:
            query: Natural language description of the functionality you need
            ecosystem_id: Ecosystem to search within (defaults to admin ecosystem)
            category: Optional category filter (memory, search, admin, content, etc.)
            limit: Maximum number of results (default 10)

        Returns:
            List of matching tools with names, descriptions, and relevance scores
        """
        try:
            from modules.database import SessionLocal
            from modules.models import MCPDiscoveredTool, MCPServerInstance
            from modules.services.tool_embedding_service import ToolEmbeddingService
            from sqlalchemy import or_

            db = SessionLocal()
            try:
                # Default to admin ecosystem (1) if not specified
                eco_id = ecosystem_id or 1

                service = ToolEmbeddingService(ecosystem_id=eco_id, db=db)
                results = await service.similarity_search(
                    query=query,
                    limit=limit,
                    threshold=0.3,  # Lower threshold for discovery
                    category=category,
                )

                if not results:
                    # Fallback lexical search keeps tool discovery deterministic even when
                    # embeddings are stale/unavailable. Scope to enabled tools only —
                    # MCPDiscoveredTool.enabled is flipped to False when a server stops
                    # advertising a tool, and we shouldn't be recommending rows the
                    # MCP server no longer backs.
                    lexical_query = (
                        db.query(MCPDiscoveredTool)
                        .join(MCPServerInstance, MCPServerInstance.id == MCPDiscoveredTool.server_instance_id)
                        # Platform-wide servers (ecosystem_id IS NULL) are
                        # visible to every ecosystem in the tool-access
                        # model; a plain equality filter excluded them all
                        # from the lexical fallback.
                        .filter(
                            or_(
                                MCPServerInstance.ecosystem_id == eco_id,
                                MCPServerInstance.ecosystem_id.is_(None),
                            )
                        )
                        .filter(MCPDiscoveredTool.enabled.is_(True))
                        .filter(
                            or_(
                                MCPDiscoveredTool.tool_name.ilike(f"%{query}%"),
                                MCPDiscoveredTool.description.ilike(f"%{query}%"),
                            )
                        )
                    )
                    if category:
                        lexical_query = lexical_query.filter(
                            or_(
                                MCPDiscoveredTool.tool_name.ilike(f"%{category}%"),
                                MCPDiscoveredTool.description.ilike(f"%{category}%"),
                            )
                        )

                    lexical_tools = lexical_query.order_by(MCPDiscoveredTool.tool_name.asc()).limit(limit).all()
                    if lexical_tools:
                        return {
                            "success": True,
                            "found": len(lexical_tools),
                            "query": query,
                            "message": (
                                f"Found {len(lexical_tools)} tools matching '{query}' "
                                "(lexical fallback)"
                            ),
                            "tools": [
                                {
                                    "name": tool.tool_name,
                                    "description": tool.description or "",
                                    "similarity": None,
                                    "server": (
                                        tool.server_instance.definition.name
                                        if tool.server_instance
                                        and hasattr(tool.server_instance, "definition")
                                        and tool.server_instance.definition
                                        else "unknown"
                                    ),
                                    "enabled": tool.enabled,
                                }
                                for tool in lexical_tools
                            ],
                        }

                    return {
                        "success": True,
                        "found": 0,
                        "query": query,
                        "message": f"No tools found matching '{query}'. Try a different description.",
                        "tools": [],
                    }

                tools = []
                for tool, similarity in results:
                    tools.append({
                        "name": tool.tool_name,
                        "description": tool.description or "",
                        "similarity": round(similarity, 3),
                        "server": (
                            tool.server_instance.definition.name
                            if tool.server_instance and hasattr(tool.server_instance, 'definition') and tool.server_instance.definition
                            else "unknown"
                        ),
                        "enabled": tool.enabled,
                    })

                return {
                    "success": True,
                    "found": len(tools),
                    "query": query,
                    "message": f"Found {len(tools)} tools matching '{query}'",
                    "tools": tools,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Tool search failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "query": query,
                "tools": [],
            }

    @mcp_tool()
    async def get_tool_embedding_stats(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get statistics about tool embeddings in the system.

        Shows how many tools have embeddings, which models were used,
        and embedding freshness.

        Args:
            ecosystem_id: Ecosystem to check (defaults to all)

        Returns:
            Embedding statistics
        """
        try:
            from modules.database import SessionLocal
            from modules.models import MCPDiscoveredTool, MCPServerInstance
            from sqlalchemy import func

            db = SessionLocal()
            try:
                # Base query
                query = db.query(MCPDiscoveredTool).join(MCPServerInstance)

                if ecosystem_id:
                    query = query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)

                total = query.count()
                with_embedding = query.filter(
                    MCPDiscoveredTool.description_embedding.isnot(None)
                ).count()
                without_embedding = total - with_embedding

                # Get embedding model distribution
                model_counts = db.query(
                    MCPDiscoveredTool.embedding_model,
                    func.count(MCPDiscoveredTool.id)
                ).join(MCPServerInstance).filter(
                    MCPDiscoveredTool.description_embedding.isnot(None)
                )
                if ecosystem_id:
                    model_counts = model_counts.filter(
                        MCPServerInstance.ecosystem_id == ecosystem_id
                    )
                model_counts = model_counts.group_by(
                    MCPDiscoveredTool.embedding_model
                ).all()

                # Get oldest/newest embedding timestamps
                oldest = db.query(func.min(MCPDiscoveredTool.embedded_at)).join(
                    MCPServerInstance
                ).filter(
                    MCPDiscoveredTool.embedded_at.isnot(None)
                )
                newest = db.query(func.max(MCPDiscoveredTool.embedded_at)).join(
                    MCPServerInstance
                ).filter(
                    MCPDiscoveredTool.embedded_at.isnot(None)
                )
                if ecosystem_id:
                    oldest = oldest.filter(MCPServerInstance.ecosystem_id == ecosystem_id)
                    newest = newest.filter(MCPServerInstance.ecosystem_id == ecosystem_id)
                oldest = oldest.scalar()
                newest = newest.scalar()

                return {
                    "success": True,
                    "ecosystem_id": ecosystem_id,
                    "total_tools": total,
                    "with_embedding": with_embedding,
                    "without_embedding": without_embedding,
                    "coverage_percent": round(with_embedding / total * 100, 1) if total > 0 else 0,
                    "embedding_models": {
                        model or "unknown": count for model, count in model_counts
                    },
                    "oldest_embedding": oldest.isoformat() if oldest else None,
                    "newest_embedding": newest.isoformat() if newest else None,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get tool embedding stats: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def refresh_tool_embeddings(
        self,
        target_ecosystem_id: int,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Refresh tool embeddings for an ecosystem.

        Generates embeddings for tools that don't have them, or
        refreshes all embeddings if force=True.

        Args:
            target_ecosystem_id: Ecosystem to refresh embeddings for
            force: If True, refresh all embeddings even if they exist

        Returns:
            Refresh results (counts of embedded/skipped tools)
        """
        try:
            from modules.database import SessionLocal
            from modules.services.tool_embedding_service import ToolEmbeddingService

            db = SessionLocal()
            try:
                service = ToolEmbeddingService(ecosystem_id=target_ecosystem_id, db=db)

                if force:
                    # Update all embeddings (stale or not)
                    result = await service.update_stale_embeddings(age_hours=0)
                else:
                    # Only embed tools without embeddings
                    result = await service.embed_all_tools()

                return {
                    "success": True,
                    "ecosystem_id": target_ecosystem_id,
                    "force_refresh": force,
                    **result,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to refresh tool embeddings: {e}")
            return {
                "success": False,
                "error": str(e),
                "ecosystem_id": target_ecosystem_id,
            }

    # ========================================================================
    # PACKAGE MANAGEMENT TOOLS
    # ========================================================================

    @mcp_tool()
    async def validate_package(
        self,
        path: str,
    ) -> Dict[str, Any]:
        """
        Validate a YAML package at the given path.

        Args:
            path: Path to package directory or YAML file

        Returns:
            Validation result with issues
        """
        try:
            from modules.database import SessionLocal
            from modules.services.package_manager_service import PackageManagerService

            db = SessionLocal()
            try:
                service = PackageManagerService(db)
                result = service.validate_package(path)

                return {
                    "success": result.valid,
                    "valid": result.valid,
                    "package_type": result.package_type,
                    "package_name": result.package_name,
                    "files_found": result.files_found,
                    "errors": [{"message": i.message, "path": i.path, "field": i.field}
                              for i in result.errors],
                    "warnings": [{"message": i.message, "path": i.path, "field": i.field}
                                for i in result.warnings],
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error validating package: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def diff_package(
        self,
        path: str,
    ) -> Dict[str, Any]:
        """
        Show what would change if a package is installed.

        Args:
            path: Path to package directory or YAML file

        Returns:
            Diff result showing creates/updates
        """
        try:
            from modules.database import SessionLocal
            from modules.services.package_manager_service import PackageManagerService

            db = SessionLocal()
            try:
                service = PackageManagerService(db)
                result = service.diff_package(path)

                return {
                    "success": True,
                    "package_path": result.package_path,
                    "total_creates": result.total_creates,
                    "total_updates": result.total_updates,
                    "total_no_change": result.total_no_change,
                    "ecosystems": [
                        {
                            "slug": e.slug,
                            "name": e.name,
                            "exists": e.exists,
                            "would_create": e.would_create,
                            "would_update": e.would_update,
                            "changed_fields": e.changed_fields,
                        }
                        for e in result.ecosystems
                    ],
                    "agents": [
                        {
                            "slug": a.slug,
                            "name": a.name,
                            "exists": a.exists,
                            "would_create": a.would_create,
                            "would_update": a.would_update,
                            "changed_fields": a.changed_fields,
                        }
                        for a in result.agents
                    ],
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error diffing package: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def install_package(
        self,
        path: str,
        mode: str = "upsert",
        dry_run: bool = False,
        ecosystem_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Install a YAML package.

        Args:
            path: Path to package directory or YAML file
            mode: Installation mode
                - "create_only": Only create new entities
                - "upsert": Create new or update existing
                - "update_only": Only update existing
            dry_run: If True, show what would happen without making changes
            ecosystem_slug: Default ecosystem for agents without ecosystem_name

        Returns:
            Installation result with counts and details
        """
        try:
            from modules.database import SessionLocal
            from modules.services.package_manager_service import (
                PackageManagerService,
                InstallMode,
            )

            db = SessionLocal()
            try:
                mode_map = {
                    "create_only": InstallMode.CREATE_ONLY,
                    "upsert": InstallMode.UPSERT,
                    "update_only": InstallMode.UPDATE_ONLY,
                }
                install_mode = mode_map.get(mode, InstallMode.UPSERT)

                service = PackageManagerService(db)
                result = service.install_package(
                    path=path,
                    mode=install_mode,
                    dry_run=dry_run,
                    ecosystem_slug=ecosystem_slug,
                )

                return {
                    "success": result.success,
                    "dry_run": result.dry_run,
                    "created": result.created,
                    "updated": result.updated,
                    "skipped": result.skipped,
                    "errors": result.errors,
                    "details": result.details,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error installing package: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_platform_health(self) -> Dict[str, Any]:
        """
        Get a quick health status of the LaborForge platform.

        Returns a simplified health assessment including:
        - Overall platform health status (healthy/degraded/critical)
        - Health score (0-100)
        - Error rates (ecosystem-scoped and global/bootstrap)
        - Active issues count
        - Key metrics summary

        NOTE: This tool checks BOTH ecosystem-scoped logs AND global/bootstrap logs.
        Global logs include startup errors, DNS failures, database issues, and other
        infrastructure problems that occur outside of ecosystem context.

        For detailed analysis, use get_log_analysis or get_platform_stats.

        Returns:
            Platform health summary
        """
        try:
            # Get health info from log analysis (ecosystem-scoped logs)
            log_analysis = await self.get_log_analysis(
                time_range="24h",
                include_performance=False,
                include_patterns=False,
                include_traces=False,
            )

            if "error" in log_analysis:
                return {
                    "status": "unknown",
                    "health_score": 0,
                    "error": log_analysis["error"],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            summary = log_analysis.get("summary", {})

            # Get degradation count AND global scope errors (startup/bootstrap/DNS failures)
            from modules.database import SessionLocal
            from modules.models import DegradationState, LogEntry
            from modules.services.degradation_causality import (
                degradation_active_samples_for_platform_health,
            )

            active_degradation_samples: List[Dict[str, Any]] = []
            db = SessionLocal()
            try:
                active_degradations = db.query(DegradationState).filter(
                    DegradationState.status.in_(["degraded", "disabled"])
                ).count()

                # Query for global scope errors (startup, migrations, DNS, database issues)
                # These are invisible to get_log_analysis which only checks ecosystem-scoped logs
                cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

                global_critical_count = db.query(LogEntry).filter(
                    LogEntry.log_scope == 'global',
                    LogEntry.level >= 50,  # CRITICAL
                    LogEntry.timestamp >= cutoff
                ).count()

                global_error_count = db.query(LogEntry).filter(
                    LogEntry.log_scope == 'global',
                    LogEntry.level >= 40,  # ERROR+
                    LogEntry.timestamp >= cutoff
                ).count()

                global_total_count = db.query(LogEntry).filter(
                    LogEntry.log_scope == 'global',
                    LogEntry.timestamp >= cutoff
                ).count()

                # Get recent global critical issues for context
                recent_global_critical = db.query(LogEntry).filter(
                    LogEntry.log_scope == 'global',
                    LogEntry.level >= 40,  # ERROR+
                    LogEntry.timestamp >= cutoff
                ).order_by(LogEntry.timestamp.desc()).limit(5).all()

                global_issues_summary = []
                for entry in recent_global_critical:
                    global_issues_summary.append({
                        "timestamp": entry.timestamp.isoformat() if entry.timestamp else None,
                        "level": "CRITICAL" if entry.level >= 50 else "ERROR",
                        "category": entry.category,
                        "message": (entry.message or "")[:200],  # Truncate long messages
                    })

                bad_states = (
                    db.query(DegradationState)
                    .filter(
                        DegradationState.status.in_(["degraded", "disabled", "maintenance"])
                    )
                    .order_by(DegradationState.updated_at.desc())
                    .limit(20)
                    .all()
                )
                active_degradation_samples = degradation_active_samples_for_platform_health(
                    db, bad_states, timeline_limit=3
                )

            finally:
                db.close()

            # Calculate combined health assessment
            ecosystem_health_score = summary.get("health_score", 100)
            ecosystem_critical = summary.get("critical_issues", 0)

            # Adjust health score based on global/bootstrap issues
            # Global critical issues are severe - each one deducts 10 points
            # Global errors deduct 2 points each (capped)
            global_penalty = min(50, (global_critical_count * 10) + (global_error_count * 2))
            combined_health_score = max(0, ecosystem_health_score - global_penalty)

            # Determine overall status
            total_critical = ecosystem_critical + global_critical_count
            if total_critical > 0 or combined_health_score < 50:
                combined_status = "critical"
            elif global_error_count > 5 or combined_health_score < 80:
                combined_status = "degraded"
            else:
                combined_status = summary.get("system_health", "healthy")

            # Flag if global issues need attention
            has_global_issues = global_critical_count > 0 or global_error_count > 3
            requires_attention = summary.get("requires_immediate_attention", False) or has_global_issues

            return {
                "status": combined_status,
                "health_score": round(combined_health_score, 1),
                "error_rate_24h": summary.get("error_rate", 0),
                "critical_issues": total_critical,
                "active_degradations": active_degradations,
                "active_degradation_samples": active_degradation_samples,
                "requires_attention": requires_attention,
                "total_logs_24h": summary.get("total_logs", 0),
                # New fields for global/bootstrap visibility
                "global_scope_health": {
                    "critical_count": global_critical_count,
                    "error_count": global_error_count,
                    "total_logs": global_total_count,
                    "recent_issues": global_issues_summary,
                    "note": "Global scope includes startup, migrations, DNS, database, and other infrastructure logs"
                },
                "ecosystem_scope_health": {
                    "health_score": ecosystem_health_score,
                    "critical_count": ecosystem_critical,
                    "status": summary.get("system_health", "unknown"),
                },
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "hint": "Use get_log_analysis for ecosystem-scoped details or check global_scope_health for infrastructure issues",
            }

        except Exception as e:
            logger.error(f"Error getting platform health: {e}", exc_info=True)
            return {
                "status": "error",
                "health_score": 0,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    @mcp_tool()
    async def get_platform_capabilities(self) -> Dict[str, Any]:
        """
        Get comprehensive platform capabilities and architecture overview.

        Returns information about:
        - Platform identity and components
        - MCP server ecosystem (definitions, instances, tools)
        - Multi-tenancy (ecosystems, agents)
        - LLM providers and models
        - Communication channels (email, SMS, voice)
        - Content modalities (text, image, audio, video)
        - Storage and background job infrastructure

        Returns:
            Complete platform capabilities and architecture overview
        """
        try:
            from modules.database import SessionLocal
            from modules.models import (
                ProviderModel, MCPServerDefinition, MCPDiscoveredTool,
                MCPServerInstance, EcosystemAPIKey, EmailProvider,
                PhoneProvider, FileStorageProvider, Ecosystem, Agent,
            )
            from sqlalchemy import func

            db = SessionLocal()
            try:
                # === Platform counts ===
                ecosystem_count = db.query(Ecosystem).count()
                agent_count = db.query(Agent).count()

                # === MCP system ===
                mcp_definitions = db.query(MCPServerDefinition).count()
                mcp_instances = db.query(MCPServerInstance).count()

                tool_count_by_server = db.query(
                    MCPServerInstance.instance_name,
                    func.count(MCPDiscoveredTool.id).label("tool_count")
                ).join(
                    MCPDiscoveredTool,
                    MCPServerInstance.id == MCPDiscoveredTool.server_instance_id
                ).group_by(MCPServerInstance.instance_name).all()

                total_tools = sum(s.tool_count for s in tool_count_by_server)

                # === LLM providers ===
                llm_providers = db.query(
                    ProviderModel.provider,
                    func.count(ProviderModel.id).label("model_count")
                ).group_by(ProviderModel.provider).all()

                # === Check configured provider types ===
                configured_types = []

                email_active = db.query(EmailProvider).filter(EmailProvider.is_active == True).count() > 0
                if email_active:
                    configured_types.append("email")

                phone_active = db.query(PhoneProvider).filter(PhoneProvider.is_active == True).count() > 0
                if phone_active:
                    configured_types.extend(["sms", "voice", "phone"])

                storage_active = db.query(FileStorageProvider).filter(FileStorageProvider.is_active == True).count() > 0
                if storage_active:
                    configured_types.append("storage")

                # Check for image capabilities
                has_image = any("dall" in str(p.provider).lower() for p in llm_providers)

                # === Build response ===
                return {
                    "platform": {
                        "name": "LaborForge",
                        "description": "Multi-tenant AI agent platform",
                        "ecosystems": ecosystem_count,
                        "agents": agent_count,
                    },
                    "mcp": {
                        "server_definitions": mcp_definitions,
                        "server_instances": mcp_instances,
                        "total_tools": total_tools,
                        "top_servers": [
                            {"name": s.instance_name, "tools": s.tool_count}
                            for s in sorted(tool_count_by_server, key=lambda x: -x.tool_count)[:8]
                        ],
                    },
                    "llm": {
                        "providers": [
                            {"provider": p.provider, "models": p.model_count}
                            for p in llm_providers
                        ],
                        "features": ["chat", "completion", "streaming", "tool_use", "vision"],
                    },
                    "communication": {
                        "channels": (
                            (["email"] if email_active else []) +
                            (["sms", "voice", "phone"] if phone_active else [])
                        ),
                        "configured": email_active or phone_active,
                    },
                    "content": {
                        "modalities": ["text", "markdown", "documents"] + (["images"] if has_image else []),
                        "features": ["rag", "vectorization", "summarization"],
                    },
                    "storage": {
                        "configured": storage_active,
                        "features": ["local", "cloud_compatible"] if storage_active else [],
                    },
                    "background_jobs": {
                        "scheduler": "Celery Beat",
                        "queues": ["high_priority", "default", "low_priority"],
                    },
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting platform capabilities: {e}", exc_info=True)
            return {"error": str(e), "timestamp": datetime.now(timezone.utc).isoformat()}

    @mcp_tool()
    async def get_recent_logs(
        self,
        level: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 20,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Retrieve recent log entries for review and analysis.

        Args:
            level: Filter by minimum severity level (debug, info, warning, error, critical)
            category: Filter by category (agent_discovery, tool_failure, etc.)
            limit: Maximum number of logs to return (default: 20, max: 100)
            agent_id: Filter to logs from a specific agent

        Returns:
            List of recent log entries with their details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            limit = min(max(1, limit), 100)

            # Map level to minimum level number
            level_map = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}
            min_level = level_map.get(level.lower(), 0) if level else 0

            db = SessionLocal()
            try:
                query = db.query(LogEntry)

                if ecosystem_id:
                    query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
                if min_level > 0:
                    query = query.filter(LogEntry.level >= min_level)  # level is numeric
                if category:
                    query = query.filter(LogEntry.category == category)
                if agent_id:
                    query = query.filter(LogEntry.agent_id == agent_id)

                logs = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()

                log_list = []
                level_names = {10: "debug", 20: "info", 30: "warning", 40: "error", 50: "critical"}
                for log in logs:
                    log_list.append({
                        "id": log.id,
                        "level": level_names.get(log.level, str(log.level)),  # Return readable level
                        "level_num": log.level,  # Numeric value
                        "message": log.message,
                        "category": log.category,
                        "error_type": log.error_type,
                        "context": log.context,
                        "tool_name": log.tool_name,
                        "is_retryable": log.is_retryable,
                        "ecosystem_id": log.ecosystem_id,
                        "agent_id": log.agent_id,
                        "conversation_id": log.conversation_id,
                        "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                    })

                return {
                    "success": True,
                    "count": len(log_list),
                    "logs": log_list,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting recent logs: {str(e)}")
            return {"success": False, "error": str(e), "logs": []}

    # ========================================================================
    # ECOSYSTEM NOTICE TOOLS
    # ========================================================================

    @mcp_tool()
    async def create_ecosystem_notice(
        self,
        title: str,
        message: str,
        severity: str = "info",
        priority: int = 0,
        is_dismissable: bool = True,
        action_url: Optional[str] = None,
        action_label: Optional[str] = None,
        expires_at: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a notice banner for your ecosystem.

        IMPORTANT: Notices are displayed as a simple banner - NOT for detailed reports.
        Keep messages SHORT and PLAIN TEXT.

        Args:
            title: Short title (5-10 words max)
            message: Brief plain-text message (1-2 sentences, max 200 chars)
            severity: Visual style (info, warning, error, critical)
            priority: 0-100, higher shows first
            is_dismissable: Can users hide it? (default: True)
            action_url: Optional link for details
            action_label: Button text
            expires_at: ISO datetime to auto-hide

        Returns:
            Confirmation with notice_id
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SitewideNotice

            if not ecosystem_id:
                return {
                    "success": False,
                    "error": "Ecosystem ID not found in context",
                    "message": "Cannot determine which ecosystem to create notice for"
                }

            # Validate severity
            valid_severities = ["info", "warning", "error", "critical"]
            if severity not in valid_severities:
                return {
                    "success": False,
                    "error": f"Invalid severity '{severity}'. Must be one of: {', '.join(valid_severities)}"
                }

            # Clean title and message
            clean_title = re.sub(r'[*_#`\[\]]', '', title).strip()
            clean_title = ' '.join(clean_title.split())[:100]

            clean_message = message
            clean_message = re.sub(r'^#+\s*', '', clean_message, flags=re.MULTILINE)
            clean_message = re.sub(r'\*\*([^*]+)\*\*', r'\1', clean_message)
            clean_message = re.sub(r'\*([^*]+)\*', r'\1', clean_message)
            clean_message = re.sub(r'^\s*[-*]\s*', '', clean_message, flags=re.MULTILINE)
            clean_message = ' '.join(clean_message.split())
            if len(clean_message) > 300:
                clean_message = clean_message[:297] + "..."

            db = SessionLocal()
            try:
                notice = SitewideNotice(
                    ecosystem_id=ecosystem_id,
                    title=clean_title,
                    message=clean_message,
                    severity=severity,
                    priority=min(max(priority, 0), 100),
                    is_dismissable=True,
                    is_active=True,
                    notice_type="announcement",
                    action_url=action_url,
                    action_label=action_label,
                )

                if expires_at:
                    notice.expires_at = self._parse_iso_datetime(expires_at)

                db.add(notice)
                db.commit()
                db.refresh(notice)

                logger.info(f"Agent {agent_id} created notice for ecosystem {ecosystem_id}: {clean_title}")
                return {
                    "success": True,
                    "notice_id": notice.id,
                    "title": notice.title,
                    "message": "Notice created successfully and is now visible to users"
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error creating notice: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def broadcast_to_ecosystem_agents(
        self,
        message: str,
        title: str = "Platform update",
        ecosystem_id: Optional[int] = None,
        platform_wide: bool = False,
        severity: str = "warning",
        durable: bool = False,
        durable_category: str = "platform",
        expires_in_hours: Optional[int] = 168,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Broadcast a message to ALL AGENTS in an ecosystem (or platform-wide).

        The standardized way to tell agents a capability was restored or a bug was
        fixed. It writes a SitewideNotice that is injected into every targeted
        agent's prompt via the protected `alerts` section on their next turn.

        IMPORTANT — this is the AGENT channel, distinct from create_ecosystem_notice:
        the alerts section only injects notices of severity >= warning, so an `info`
        notice reaches USER banners only, never agents. This tool therefore defaults
        severity to "warning"; passing "info" here is auto-bumped to "warning" (flagged
        in the result). For a user-only banner, use create_ecosystem_notice(severity="info").

        - platform_wide=True targets every ecosystem (notice.ecosystem_id = None).
        - durable=True ALSO writes an institutional memory, so the fact persists and
          every agent recalls it on relevant turns even after the banner expires.

        Args:
            message: Plain-text body (<= 300 chars; markdown is stripped).
            title: Short title.
            ecosystem_id: Target ecosystem (required unless platform_wide).
            platform_wide: Broadcast to every ecosystem.
            severity: warning | error | critical (info is auto-bumped to warning).
            durable: Also persist as institutional memory (recalled every turn).
            durable_category: Category for the institutional memory.
            expires_in_hours: Auto-hide the banner after N hours (default 168 = 7d;
                None = never expires).

        Returns:
            { success, notice_id, reaches_agents, severity, scope, durable_memory_id }
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SitewideNotice
            from datetime import datetime, timezone, timedelta

            target_eco = None if platform_wide else ecosystem_id
            if not platform_wide and not target_eco:
                return {"success": False, "error": "ecosystem_id is required (or pass platform_wide=True)"}

            # The alerts prompt section only injects notices with severity >= warning
            # (unified_prompt_builder._build_alert_context, min_severity="warning"), so
            # an info broadcast would never reach agents. Bump it and flag it.
            agent_severities = ["warning", "error", "critical"]
            bumped_from_info = severity not in agent_severities
            eff_severity = severity if severity in agent_severities else "warning"

            clean_title = " ".join(re.sub(r"[*_#`\[\]]", "", title).split())[:100]
            clean_message = " ".join(re.sub(r"[*_#`]", "", message).split())
            if len(clean_message) > 300:
                clean_message = clean_message[:297] + "..."

            db = SessionLocal()
            notice_id = None
            try:
                notice = SitewideNotice(
                    ecosystem_id=target_eco,
                    title=clean_title,
                    message=clean_message,
                    severity=eff_severity,
                    priority=50,
                    is_dismissable=True,
                    is_active=True,
                    notice_type="announcement",
                )
                if expires_in_hours:
                    notice.expires_at = datetime.now(timezone.utc) + timedelta(hours=int(expires_in_hours))
                db.add(notice)
                db.commit()
                db.refresh(notice)
                notice_id = notice.id
            finally:
                db.close()

            durable_memory_id = None
            if durable and target_eco:
                # Persist as institutional memory so every agent recalls it on
                # relevant turns (the banner is transient; this is durable). Admin
                # session for the cross-RLS ecosystem write, mirroring the memory
                # server's save_institutional_knowledge. During a provider outage
                # (e.g. no credits) the embedding is skipped; the row still persists
                # and surfaces via the always-on memory_stable section, and the
                # vector backfills when the provider recovers.
                try:
                    import uuid as _uuid
                    from modules.database import AdminSessionLocal
                    from modules.providers.memory import get_memory_provider

                    mdb = AdminSessionLocal()
                    try:
                        store = get_memory_provider(mdb, target_eco)
                        namespace = (target_eco, "ecosystem", target_eco, durable_category or "institutional")
                        durable_memory_id = str(_uuid.uuid4())
                        value = {
                            "text": clean_message,
                            "importance": 0.85,
                            "saved_at": datetime.now(timezone.utc).isoformat(),
                        }
                        put_kwargs = {"source_conversation_id": None, "is_institutional": True}
                        try:
                            if hasattr(store, "compute_embedding"):
                                emb = store.compute_embedding(clean_message)
                                if emb:
                                    put_kwargs["precomputed_embedding"] = emb
                        except Exception:
                            pass  # provider degraded -> persist without vector, backfill later
                        store.put(namespace, durable_memory_id, value, **put_kwargs)
                    finally:
                        mdb.close()
                except Exception as me:
                    logger.error(f"broadcast durable memory write failed: {me}", exc_info=True)
                    durable_memory_id = f"error: {str(me)[:120]}"

            return {
                "success": True,
                "notice_id": notice_id,
                "reaches_agents": True,
                "severity": eff_severity,
                "severity_bumped_from_info": bumped_from_info,
                "scope": "platform-wide (all ecosystems)" if platform_wide else f"ecosystem {target_eco}",
                "expires_in_hours": expires_in_hours,
                "durable_memory_id": durable_memory_id,
                "note": "Injected into every targeted agent's `alerts` prompt section on their next turn.",
            }
        except Exception as e:
            logger.error(f"Error broadcasting to agents: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_ecosystem_notices(
        self,
        include_inactive: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all notices for your ecosystem.

        Args:
            include_inactive: Include inactive/expired notices (default: False)

        Returns:
            List of notices with their details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SitewideNotice

            if not ecosystem_id:
                return {
                    "success": False,
                    "error": "Ecosystem ID not found in context",
                    "notices": []
                }

            db = SessionLocal()
            try:
                query = db.query(SitewideNotice).filter(
                    SitewideNotice.ecosystem_id == ecosystem_id
                )

                if not include_inactive:
                    query = query.filter(SitewideNotice.is_active == True)

                notices = query.order_by(
                    SitewideNotice.priority.desc(),
                    SitewideNotice.created_at.desc()
                ).all()

                notice_list = []
                for notice in notices:
                    notice_list.append({
                        "id": notice.id,
                        "title": notice.title,
                        "message": notice.message,
                        "severity": notice.severity,
                        "priority": notice.priority,
                        "is_active": notice.is_active,
                        "is_dismissable": notice.is_dismissable,
                        "action_url": notice.action_url,
                        "action_label": notice.action_label,
                        "expires_at": notice.expires_at.isoformat() if notice.expires_at else None,
                        "created_at": notice.created_at.isoformat() if notice.created_at else None,
                    })

                return {
                    "success": True,
                    "count": len(notice_list),
                    "notices": notice_list
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing notices: {str(e)}")
            return {"success": False, "error": str(e), "notices": []}

    @mcp_tool()
    async def list_visible_notices(
        self,
        include_inactive: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List notices visible in the current ecosystem context, including platform-wide notices.

        Args:
            include_inactive: Include inactive/expired notices (default: False)

        Returns:
            List of notices (platform + ecosystem)
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SitewideNotice
            from sqlalchemy import or_

            if not ecosystem_id:
                return {"success": False, "error": "missing_ecosystem_id", "notices": []}

            db = SessionLocal()
            try:
                query = db.query(SitewideNotice).filter(
                    or_(
                        SitewideNotice.ecosystem_id == ecosystem_id,
                        SitewideNotice.ecosystem_id.is_(None)
                    )
                )

                if not include_inactive:
                    query = query.filter(SitewideNotice.is_active == True)

                notices = query.order_by(
                    SitewideNotice.priority.desc(),
                    SitewideNotice.created_at.desc()
                ).all()

                notice_list = []
                for notice in notices:
                    notice_list.append({
                        "id": notice.id,
                        "title": notice.title,
                        "message": notice.message,
                        "severity": notice.severity,
                        "priority": notice.priority,
                        "is_active": notice.is_active,
                        "is_dismissable": notice.is_dismissable,
                        "ecosystem_id": notice.ecosystem_id,
                        "action_url": notice.action_url,
                        "action_label": notice.action_label,
                        "created_at": notice.created_at.isoformat() if notice.created_at else None,
                    })

                return {"success": True, "count": len(notice_list), "notices": notice_list}
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing visible notices: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e), "notices": []}

    @mcp_tool()
    async def deactivate_notice(
        self,
        notice_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Deactivate (hide) a notice from your ecosystem.

        Args:
            notice_id: ID of the notice to deactivate

        Returns:
            Confirmation of deactivation
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SitewideNotice

            if not ecosystem_id:
                return {
                    "success": False,
                    "error": "Ecosystem ID not found in context"
                }

            db = SessionLocal()
            try:
                notice = db.query(SitewideNotice).filter(
                    SitewideNotice.id == notice_id,
                    SitewideNotice.ecosystem_id == ecosystem_id
                ).first()

                if not notice:
                    return {
                        "success": False,
                        "error": f"Notice {notice_id} not found or not accessible"
                    }

                notice.is_active = False
                db.commit()

                logger.info(f"Deactivated notice {notice_id} for ecosystem {ecosystem_id}")
                return {
                    "success": True,
                    "notice_id": notice_id,
                    "message": "Notice deactivated successfully",
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error deactivating notice: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}
