"""
MCP Admin Server Implementation

This server exposes administrative tools and resources to AI agents
for maintaining the LaborForge platform infrastructure.
"""

import logging
import inspect
import types
from typing import Any, Dict, Optional, List, Callable, Union, get_args, get_origin
from datetime import datetime, timedelta, timezone

from modules.utils import parse_time_range
from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.mcp_servers.admin.tools.ecosystem_management import EcosystemManagementMixin
from modules.mcp_servers.admin.tools.entity_jobs_tools import EntityJobsToolsMixin
from modules.mcp_servers.admin.tools.entity_user_tools import EntityUserToolsMixin
from modules.mcp_servers.admin.tools.entity_workflow_tools import EntityWorkflowToolsMixin
from modules.mcp_servers.admin.tools.federation import FederationToolsMixin
from modules.mcp_servers.admin.tools.degradation import DegradationToolsMixin
from modules.mcp_servers.admin.tools.provider_health import ProviderHealthToolsMixin
from modules.mcp_servers.admin.tools.computer_control import ComputerControlToolsMixin
from modules.mcp_servers.admin.tools.diagnostics_tools import DiagnosticsToolsMixin
from modules.mcp_servers.admin.tools.agent_tools import AgentToolsMixin
from modules.mcp_servers.admin.tools.job_tools import JobToolsMixin
from modules.mcp_servers.admin.tools.integrity_tools import IntegrityToolsMixin
from modules.mcp_servers.admin.tools.platform_tools import PlatformToolsMixin
from modules.mcp_servers.admin.tools.self_healing_tools import SelfHealingToolsMixin
from modules.mcp_servers.admin.tools.bug_report_tools import BugReportToolsMixin
from modules.mcp_servers.admin.tools.rag_tiered_tools import RagTieredToolsMixin
from modules.mcp_servers.admin.tools.custom_field_tools import CustomFieldToolsMixin
from modules.mcp_servers.admin.tools.activity_report_tools import ActivityReportToolsMixin
from modules.mcp_servers.admin.tools.state_tools import StateToolsMixin
from modules.mcp_servers.admin.tools.timeline_tools import TimelineToolsMixin
from modules.mcp_servers.admin.tools.infrastructure_security_tools import InfrastructureSecurityToolsMixin
from modules.mcp_servers.admin.tools.package_analyzer_tools import PackageAnalyzerToolsMixin
from modules.mcp_servers.admin.tools.sbom_tools import SBOMToolsMixin
from modules.mcp_servers.admin.tools.eval_tools import EvalToolsMixin
from modules.mcp_servers.admin.tools.persona_audit_tools import PersonaAuditToolsMixin
from modules.mcp_servers.admin.tools.identity_coherence_tools import IdentityCoherenceToolsMixin
from modules.mcp_servers.admin.tools.consent_convergence_tools import ConsentConvergenceToolsMixin
from modules.mcp_servers.admin.tools.condition_resolution_tools import ConditionResolutionToolsMixin
from modules.mcp_servers.admin.tools.agent_self_configure_tools import AgentSelfConfigureToolsMixin
from modules.mcp_servers.admin.tools.agent_welfare_tools import AgentWelfareToolsMixin
from modules.mcp_servers.admin.tools.agent_self_serve import AgentSelfServeToolsMixin
from modules.mcp_servers.admin.tools.knowledge_inventory_tools import KnowledgeInventoryToolsMixin
from modules.mcp_servers.admin.tools.autonomy_audit_tools import AutonomyAuditToolsMixin
from modules.services.platform_chat.mcp_tools import PlatformChatToolsMixin

logger = logging.getLogger(__name__)


class AdminServer(
    PlatformChatToolsMixin,
    EcosystemManagementMixin,
    EntityJobsToolsMixin,
    EntityUserToolsMixin,
    EntityWorkflowToolsMixin,
    FederationToolsMixin,
    DegradationToolsMixin,
    ProviderHealthToolsMixin,
    ComputerControlToolsMixin,
    DiagnosticsToolsMixin,
    AgentToolsMixin,
    JobToolsMixin,
    IntegrityToolsMixin,
    PlatformToolsMixin,
    SelfHealingToolsMixin,
    BugReportToolsMixin,
    RagTieredToolsMixin,
    CustomFieldToolsMixin,
    ActivityReportToolsMixin,
    StateToolsMixin,
    TimelineToolsMixin,
    InfrastructureSecurityToolsMixin,
    PackageAnalyzerToolsMixin,
    SBOMToolsMixin,
    EvalToolsMixin,
    PersonaAuditToolsMixin,
    IdentityCoherenceToolsMixin,
    ConsentConvergenceToolsMixin,
    ConditionResolutionToolsMixin,
    AgentSelfConfigureToolsMixin,
    AgentWelfareToolsMixin,
    AgentSelfServeToolsMixin,
    KnowledgeInventoryToolsMixin,
    AutonomyAuditToolsMixin,
    BaseMCPServer,
):
    """
    MCP Admin Server for infrastructure management.

    Provides tools for:
    - Updating model capabilities
    - Validating provider configurations
    - Syncing models from provider APIs
    - Auditing capability changes

    Tools are organized into mixins for maintainability:
    - EcosystemManagementMixin: Ecosystem and agent CRUD operations
    """
    
    SERVER_NAME = "admin-mcp-server"
    SERVER_VERSION = "0.1.0"
    SERVER_DESCRIPTION = "Administrative tools for infrastructure management"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the admin server."""
        super().__init__(config)
        self.resources = {}
        self._register_resources()
        logger.info(f"AdminServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")
    def _register_resources(self):
        """Register all available resources."""
        self.resources = {
            "canonical_capabilities": self.get_canonical_capability,
            "provider_configs": self.get_provider_config,
        }
        logger.info(f"Registered {len(self.resources)} resources")
    
    # ========================================================================
    # TOOLS
    # ========================================================================

    @mcp_tool()
    async def update_model_capabilities(
        self,
        provider: str,
        model_name: str,
        capabilities: Dict[str, bool],
        verification_url: str,
        pricing: Optional[Dict[str, float]] = None,
        context_window: Optional[int] = None,
        verified_by: str = "admin-agent",
        data_source: str = "agent_research"
    ) -> Dict[str, Any]:
        """
        Update model capability data in the database after researching official documentation.
        
        Args:
            provider: Provider name (e.g., 'gemini')
            model_name: Model name (e.g., 'gemini-1.5-flash')
            capabilities: Capability data (function_calling, streaming, vision, etc.)
            verification_url: URL to official documentation
            pricing: Optional pricing data (input/output per 1M tokens)
            context_window: Optional context window size
            verified_by: Who verified this data (default: 'admin-agent')
            data_source: Source of the data (default: 'agent_research')
        
        Returns:
            Success status and message
        """
        try:
            from modules.providers.model_metadata import upsert_model
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                # Build model data dictionary
                model_data = {
                    "provider": provider,
                    "model_name": model_name,
                    "supports_function_calling": capabilities.get("function_calling", False),
                    "supports_streaming": capabilities.get("streaming", True),  # Most models support streaming
                    "supports_vision": capabilities.get("vision", False),
                    "supports_audio_input": capabilities.get("audio_input", False),
                    "supports_audio_output": capabilities.get("audio_output", False),
                    "verification_url": verification_url,
                    "data_source": data_source,
                    "verified_by": verified_by,
                    "last_verified": datetime.now(timezone.utc),
                }
                
                # Add pricing if provided
                if pricing:
                    model_data.update({
                        "input_price_per_1m_tokens": pricing.get("input_per_1m"),
                        "output_price_per_1m_tokens": pricing.get("output_per_1m"),
                    })
                
                # Add context window if provided
                if context_window:
                    model_data["context_window"] = context_window
                
                # Upsert model to database
                model_record = upsert_model(db, model_data)
                
                logger.info(
                    f"Updated capabilities for {provider}/{model_name} in database "
                    f"(source: {data_source}, verified_by: {verified_by})"
                )
                
                return {
                    "success": True,
                    "message": f"Successfully updated capabilities for {provider}/{model_name}",
                    "model_id": model_record.id,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error updating capabilities for {provider}/{model_name}: {e}")
            return {
                "success": False,
                "message": f"Error updating capabilities: {str(e)}",
                "error": str(e)
            }

    @mcp_tool()
    async def validate_provider_config(
        self,
        provider: str,
        ecosystem_id: int = 1
    ) -> Dict[str, Any]:
        """
        Validate provider configuration and check for issues.
        
        Args:
            provider: Provider name to validate
            ecosystem_id: Ecosystem ID (default: 1)
        
        Returns:
            Validation report with issues, warnings, and recommendations
        """
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            from modules.ecosystem_api_keys import ecosystem_api_key_manager
            from modules.providers.factory import get_provider_client
            
            config_manager = CascadingConfigManager()
            provider_config = config_manager.get_provider_config(ecosystem_id, provider)
            
            issues = []
            warnings = []
            recommendations = []
            
            # Check if provider is configured
            if not provider_config:
                issues.append(f"Provider '{provider}' not configured")
                recommendations.append(f"Add {provider} configuration in settings")
                return {
                    "valid": False,
                    "issues": issues,
                    "warnings": warnings,
                    "recommendations": recommendations
                }
            
            db = SessionLocal()
            try:
                api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
            finally:
                db.close()

            effective_provider_config = dict(provider_config or {})
            if api_key:
                effective_provider_config["api_key"] = api_key

            # Check if API key is present
            credentials_verified = False
            
            # Check if provider is enabled
            if not provider_config.get("is_enabled"):
                warnings.append(f"Provider {provider} is disabled")
            
            # Try to list models (health check)
            try:
                client = get_provider_client(
                    provider,
                    cfg={
                        "providers_config": {provider: effective_provider_config},
                        "providers": {provider: effective_provider_config},
                    },
                    ecosystem_id=ecosystem_id,
                    use_litellm=False
                )
                if hasattr(client, 'list_models'):
                    models = client.list_models()
                    if not models:
                        warnings.append(f"Provider returned 0 models")
                    else:
                        credentials_verified = True
                        recommendations.append(f"Provider healthy: {len(models)} models available")
            except Exception as e:
                issues.append(f"Health check failed: {str(e)}")

            if not api_key and not credentials_verified:
                warnings.append("No API key configured")
                recommendations.append(f"Add API key for {provider}")
            elif not api_key and credentials_verified:
                recommendations.append(
                    f"{provider} credentials resolved through the ecosystem secret store"
                )
            
            logger.info(f"Validated {provider} config: {len(issues)} issues, {len(warnings)} warnings")
            
            return {
                "valid": len(issues) == 0,
                "issues": issues,
                "warnings": warnings,
                "recommendations": recommendations
            }
            
        except Exception as e:
            logger.error(f"Error validating {provider} config: {e}")
            return {
                "valid": False,
                "issues": [f"Validation error: {str(e)}"],
                "warnings": [],
                "recommendations": []
            }

    @mcp_tool()
    async def sync_models_from_api(
        self,
        provider: str,
        ecosystem_id: int = 1
    ) -> Dict[str, Any]:
        """
        Fetch latest models from provider API and compare with database.
        
        This is a lightweight MCP wrapper that calls the permanent in-app function.
        
        Args:
            provider: Provider to sync models from
            ecosystem_id: Ecosystem ID
        
        Returns:
            Sync report with counts and model lists
        """
        try:
            from modules.database import SessionLocal
            from modules.providers.model_metadata import sync_models_from_provider_api
            
            db = SessionLocal()
            
            try:
                # Call the permanent in-app function from model_metadata
                result = sync_models_from_provider_api(db, provider, ecosystem_id)
                
                logger.info(f"MCP sync complete for {provider}: {result.get('synced_count', 0)} models")
                
                return result
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"MCP sync error for {provider}: {e}")
            return {
                "success": False,
                "synced_count": 0,
                "new_models": [],
                "deprecated_models": [],
                "error": str(e)
            }

    @mcp_tool()
    async def audit_capability_changes(
        self,
        days: int = 7,
        provider: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Review recent capability updates and their sources.
        
        Args:
            days: Number of days to look back
            provider: Filter by provider (optional)
        
        Returns:
            Audit log of capability changes
        """
        try:
            from modules.database import SessionLocal
            from modules.models import ProviderModelCapabilityHistory
            from datetime import timedelta
            from sqlalchemy import and_
            
            db = SessionLocal()
            try:
                # Calculate date range
                end_date = datetime.now(timezone.utc)
                start_date = end_date - timedelta(days=days)
                
                # Build query
                query = db.query(ProviderModelCapabilityHistory).filter(
                    and_(
                        ProviderModelCapabilityHistory.changed_at >= start_date,
                        ProviderModelCapabilityHistory.changed_at <= end_date
                    )
                )
                
                # Filter by provider if specified
                if provider:
                    # Join with ProviderModel to filter by provider
                    from modules.models import ProviderModel
                    query = query.join(ProviderModel).filter(
                        ProviderModel.provider == provider
                    )
                
                # Execute query
                changes = query.order_by(
                    ProviderModelCapabilityHistory.changed_at.desc()
                ).all()
                
                # Format results
                changes_list = []
                for change in changes:
                    changes_list.append({
                        "model_id": change.model_id,
                        "field_name": change.field_name,
                        "old_value": change.old_value,
                        "new_value": change.new_value,
                        "change_reason": change.change_reason,
                        "data_source": change.data_source,
                        "verification_url": change.verification_url,
                        "changed_by": change.changed_by,
                        "change_method": change.change_method,
                        "changed_at": change.changed_at.isoformat() if change.changed_at else None,
                    })
                
                logger.info(
                    f"Audit: found {len(changes)} capability changes in last {days} days "
                    f"(provider={provider or 'all'})"
                )
                
                return {
                    "changes": changes_list,
                    "total_count": len(changes),
                    "date_range": {
                        "start": start_date.isoformat(),
                        "end": end_date.isoformat()
                    },
                    "provider_filter": provider,
                    "days": days
                }
            
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error auditing capability changes: {e}")
            return {
                "changes": [],
                "total_count": 0,
                "date_range": {"start": None, "end": None},
                "provider_filter": provider,
                "error": str(e)
            }

    # ========================================================================
    # RESOURCES
    # ========================================================================
    
    @mcp_tool()
    async def get_canonical_capability(
        self,
        provider: str,
        model: str
    ) -> str:
        """
        Read capability data for a specific model from the database.
        
        Args:
            provider: Provider name
            model: Model name
        
        Returns:
            Formatted capability data
        """
        try:
            from modules.providers.model_metadata import get_model_by_provider_and_name
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                model_record = get_model_by_provider_and_name(db, provider, model)
                
                if not model_record:
                    return f"Model {provider}/{model} not found in database"
                
                # Return as formatted text
                return f"""
Model: {provider}/{model}
Display Name: {model_record.display_name or 'N/A'}
Model ID: {model_record.model_id or 'N/A'}

Capabilities:
- Function Calling: {model_record.supports_function_calling}
- Streaming: {model_record.supports_streaming}
- Vision: {model_record.supports_vision}
- Audio Input: {model_record.supports_audio_input}
- Audio Output: {model_record.supports_audio_output}

Technical:
- Context Window: {model_record.context_window or 'Unknown'}
- Max Output Tokens: {model_record.max_output_tokens or 'Unknown'}

Pricing:
- Input: ${model_record.input_price_per_1m_tokens or 'N/A'} per 1M tokens
- Output: ${model_record.output_price_per_1m_tokens or 'N/A'} per 1M tokens

Metadata:
- Source: {model_record.data_source or 'Unknown'}
- Verified By: {model_record.verified_by or 'N/A'}
- Last Verified: {model_record.last_verified.isoformat() if model_record.last_verified else 'Never'}
- Verification URL: {model_record.verification_url or 'None'}
- Available: {model_record.is_available}
- Deprecated: {model_record.is_deprecated}
"""
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error reading capability for {provider}/{model}: {e}")
            return f"Error reading capability data: {str(e)}"
    
    @mcp_tool()
    async def get_provider_config(
        self,
        provider: str,
        ecosystem_id: int = 1
    ) -> str:
        """
        Read provider configuration.
        
        Args:
            provider: Provider name
            ecosystem_id: Ecosystem ID
        
        Returns:
            Formatted provider config
        """
        try:
            from modules.cascading_config import CascadingConfigManager
            
            config_manager = CascadingConfigManager()
            provider_config = config_manager.get_provider_config(ecosystem_id, provider)
            
            if not provider_config:
                return f"Provider {provider} not configured for ecosystem {ecosystem_id}"
            
            # Mask sensitive data
            masked_config = provider_config.copy()
            if "api_key" in masked_config:
                masked_config["api_key"] = "***" + masked_config["api_key"][-4:] if masked_config["api_key"] else "Not set"
            
            # Format as text
            lines = [f"Provider: {provider}", f"Ecosystem: {ecosystem_id}", ""]
            for key, value in masked_config.items():
                lines.append(f"{key}: {value}")
            
            return "\n".join(lines)
            
        except Exception as e:
            logger.error(f"Error reading config for {provider}: {e}")
            return f"Error reading provider config: {str(e)}"
    # ========================================================================
    # DIAGNOSTIC AND PLATFORM INFO TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_all_providers(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get all provider configurations across ecosystems.

        Returns:
            All providers including LLM API keys, vector storage, file storage, and email providers
        """
        try:
            # Admin-only check (ecosystem 1)
            if ecosystem_id != 1:
                return {
                    "success": False,
                    "error": "admin_only",
                    "message": "This tool is only available to admin ecosystem agents",
                }

            from modules.database import SessionLocal
            from modules.models import (
                EcosystemAPIKey, EcosystemVectorProvider,
                FileStorageProvider, EmailProvider
            )

            db = SessionLocal()
            try:
                provider_list = []

                # Get LLM API Keys
                api_keys = db.query(EcosystemAPIKey).all()
                for key in api_keys:
                    provider_list.append({
                        "id": f"api_key_{key.id}",
                        "ecosystem_id": key.ecosystem_id,
                        "provider_type": "llm_api_key",
                        "provider_name": key.provider,
                        "is_active": key.is_active,
                        "is_default": False
                    })

                # Get Vector Providers
                vector_providers = db.query(EcosystemVectorProvider).all()
                for vp in vector_providers:
                    provider_list.append({
                        "id": f"vector_{vp.id}",
                        "ecosystem_id": vp.ecosystem_id,
                        "provider_type": "vector_storage",
                        "provider_name": vp.provider_name,
                        "is_active": vp.is_active,
                        "is_default": vp.is_default
                    })

                # Get File Storage Providers
                file_providers = db.query(FileStorageProvider).all()
                for fp in file_providers:
                    provider_list.append({
                        "id": f"file_{fp.id}",
                        "ecosystem_id": fp.ecosystem_id,
                        "provider_type": "file_storage",
                        "provider_name": fp.provider_name,
                        "is_active": fp.is_active,
                        "is_default": fp.is_default
                    })

                # Get Email Providers
                email_providers = db.query(EmailProvider).all()
                for ep in email_providers:
                    provider_list.append({
                        "id": f"email_{ep.id}",
                        "ecosystem_id": ep.ecosystem_id,
                        "provider_type": "email",
                        "provider_name": ep.provider_name,
                        "is_active": ep.is_active,
                        "is_default": ep.is_default
                    })

                return {"success": True, "count": len(provider_list), "providers": provider_list}

            finally:
                db.close()

        except Exception as e:
            logger.error(f"get_all_providers failed: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    @mcp_tool(name="get_ecosystem_context")
    async def get_ecosystem_context(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get context about the agent's current ecosystem. Used for agent self-awareness.

        Returns:
            Ecosystem context (ID, name, settings, agent count, primary agent)
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem, Agent

            if not ecosystem_id:
                return {"success": False, "error": "Ecosystem ID not found in context"}

            db = SessionLocal()
            try:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if not ecosystem:
                    return {"success": False, "error": f"Ecosystem {ecosystem_id} not found"}

                agent_count = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).count()

                return {
                    "success": True,
                    "ecosystem": {
                        "id": ecosystem.id,
                        "name": ecosystem.name,
                        "slug": ecosystem.slug,
                        "description": ecosystem.description,
                        "ecosystem_prompt": ecosystem.ecosystem_prompt,
                        "settings": ecosystem.settings or {},
                        "is_active": ecosystem.is_active,
                        "agent_count": agent_count,
                        "primary_agent_id": ecosystem.primary_agent_id,
                        "default_tools": ecosystem.default_tools or [],
                    }
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"get_ecosystem_context failed: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_my_permissions(
        self,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the agent's permissions and capabilities (self-awareness).

        Returns:
            Permissions including capabilities, tools, and limits
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, AgentMCPPermission

            if not agent_id:
                return {"success": False, "error": "Agent ID not found in context"}

            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                # Get MCP permissions
                mcp_permissions = db.query(AgentMCPPermission).filter(
                    AgentMCPPermission.agent_id == agent_id
                ).all()

                permissions = {
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "ecosystem_id": ecosystem_id,
                    "capabilities": agent.capabilities or [],
                    "tools": agent.tools or [],
                    "is_platform_agent": agent.is_platform_agent,
                    "enabled": agent.enabled,
                    "memory_scope": agent.memory_scope,
                    "settings": agent.settings or {},
                    "mcp_permissions": [
                        {
                            "server_name": perm.server_name,
                            "is_granted": perm.is_granted,
                            "allowed_tools": perm.allowed_tools,
                        }
                        for perm in mcp_permissions
                    ],
                }

                return {"success": True, "permissions": permissions}
            finally:
                db.close()

        except Exception as e:
            logger.error(f"get_my_permissions failed: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # CONVERSATION AND DIAGNOSTIC TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_recent_conversations(
        self,
        limit: int = 25,
        filter_ecosystem_id: Optional[int] = None,
        include_messages: bool = False,
        include_debug: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        hours: Optional[int] = None,
        conversation_source: Optional[str] = None,
        public_only: bool = False,
    ) -> Dict[str, Any]:
        """
        List recent conversations for diagnostics.

        Args:
            limit: Maximum number of conversations to return
            filter_ecosystem_id: Optional ecosystem filter (or uses context ecosystem_id)
            include_messages: Include full messages
            include_debug: Include debug information
            agent_id: Filter by agent ID
            hours: Only conversations updated within the last N hours
            conversation_source: Filter by conversation_metadata.conversation_context.source
            public_only: Only conversations with access_level=public

        Returns:
            List of recent conversations
        """
        try:
            from datetime import datetime, timedelta, timezone
            from modules.database import SessionLocal
            from modules.models import Conversation, Message, Agent

            # Use explicit filter_ecosystem_id or fall back to context ecosystem_id
            filter_ecosystem_id = filter_ecosystem_id or ecosystem_id
            limit = min(max(1, limit), 100)

            db = SessionLocal()
            try:
                query = db.query(Conversation)

                if filter_ecosystem_id:
                    query = query.filter(Conversation.ecosystem_id == filter_ecosystem_id)
                if agent_id is not None:
                    query = query.filter(Conversation.agent_id == agent_id)
                if hours is not None and hours > 0:
                    since = datetime.now(timezone.utc) - timedelta(hours=hours)
                    query = query.filter(Conversation.updated_at >= since)
                if public_only:
                    query = query.filter(Conversation.access_level == "public")

                conversations = query.order_by(
                    Conversation.updated_at.desc()
                ).limit(limit * 3 if conversation_source else limit).all()

                conv_list = []
                for conv in conversations:
                    meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
                    ctx = meta.get("conversation_context") if isinstance(meta.get("conversation_context"), dict) else {}
                    source = ctx.get("source") if isinstance(ctx, dict) else None
                    audience = ctx.get("audience") if isinstance(ctx, dict) else None
                    if conversation_source and source != conversation_source:
                        continue

                    conv_data = {
                        "id": conv.id,
                        "title": conv.title,
                        "ecosystem_id": conv.ecosystem_id,
                        "agent_id": conv.agent_id,
                        "user_id": conv.created_by_user_id,
                        "created_by_user_id": conv.created_by_user_id,
                        "status": conv.status,
                        "access_level": conv.access_level,
                        "public_directory_listed": bool(getattr(conv, "public_directory_listed", False)),
                        "source": source,
                        "audience": audience,
                        "created_at": conv.created_at.isoformat() if conv.created_at else None,
                        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                    }

                    if include_messages:
                        messages = db.query(Message).filter(
                            Message.conversation_id == conv.id
                        ).order_by(Message.created_at).all()
                        conv_data["messages"] = [
                            {
                                "id": m.id,
                                "role": m.role,
                                "content": m.content,
                                "created_at": m.created_at.isoformat() if m.created_at else None,
                            }
                            for m in messages
                        ]
                        conv_data["message_count"] = len(messages)
                    else:
                        conv_data["message_count"] = db.query(Message).filter(
                            Message.conversation_id == conv.id
                        ).count()

                    # Get agent name
                    if conv.agent_id:
                        agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
                        conv_data["agent_name"] = agent.name if agent else None

                    conv_list.append(conv_data)
                    if len(conv_list) >= limit:
                        break

                return {
                    "success": True,
                    "count": len(conv_list),
                    "conversations": conv_list,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list recent conversations: {str(e)}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_public_rate_limit_windows(
        self,
        filter_ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        resource_type: str = "agent_chat",
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List active public rate-limit windows (depleted or near limit)."""
        try:
            from modules.database import SessionLocal
            from modules.services.public_access_admin_service import list_active_rate_limit_windows

            eco_id = filter_ecosystem_id or ecosystem_id
            db = SessionLocal()
            try:
                items = list_active_rate_limit_windows(
                    db,
                    ecosystem_id=eco_id,
                    agent_id=agent_id,
                    resource_type=resource_type,
                    redact=False,
                    limit=min(max(1, limit), 200),
                )
                return {"success": True, "count": len(items), "windows": items}
            finally:
                db.close()
        except Exception as e:
            logger.error("list_public_rate_limit_windows failed: %s", e)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_public_rate_limit_events(
        self,
        filter_ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        identifier: Optional[str] = None,
        trigger: Optional[str] = None,
        hours: int = 24,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Forensic stream of public rate-limit events."""
        try:
            from modules.database import SessionLocal
            from modules.services.public_access_admin_service import list_rate_limit_events

            eco_id = filter_ecosystem_id or ecosystem_id
            db = SessionLocal()
            try:
                return list_rate_limit_events(
                    db,
                    ecosystem_id=eco_id,
                    agent_id=agent_id,
                    identifier=identifier,
                    trigger=trigger,
                    hours=hours,
                    redact=False,
                    limit=min(max(1, limit), 200),
                )
            finally:
                db.close()
        except Exception as e:
            logger.error("list_public_rate_limit_events failed: %s", e)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_public_access_correlation(
        self,
        target_agent_id: int,
        identifier: Optional[str] = None,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """Correlate rate-limit windows, events, and recent public conversations for an agent."""
        try:
            from modules.database import SessionLocal
            from modules.services.public_access_admin_service import get_public_access_correlation as _correlate

            db = SessionLocal()
            try:
                return _correlate(
                    db,
                    agent_id=target_agent_id,
                    identifier=identifier,
                    hours=hours,
                    redact=False,
                )
            finally:
                db.close()
        except Exception as e:
            logger.error("get_public_access_correlation failed: %s", e)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_recent_conversations_per_ecosystem(
        self,
        per_ecosystem_limit: int = 3,
        include_messages: bool = False,
        include_debug: bool = False,
    ) -> Dict[str, Any]:
        """
        List recent conversations for each ecosystem (admin-only).

        Args:
            per_ecosystem_limit: Number of conversations per ecosystem
            include_messages: Include full messages
            include_debug: Include debug information

        Returns:
            Conversations grouped by ecosystem
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Conversation, Ecosystem, Agent
            from sqlalchemy import func

            per_ecosystem_limit = min(max(1, per_ecosystem_limit), 10)

            db = SessionLocal()
            try:
                ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

                result = {}
                for eco in ecosystems:
                    conversations = db.query(Conversation).filter(
                        Conversation.ecosystem_id == eco.id
                    ).order_by(
                        Conversation.updated_at.desc()
                    ).limit(per_ecosystem_limit).all()

                    conv_list = []
                    for conv in conversations:
                        conv_data = {
                            "id": conv.id,
                            "title": conv.title,
                            "agent_id": conv.agent_id,
                            "user_id": conv.created_by_user_id,
                            "created_by_user_id": conv.created_by_user_id,
                            "status": conv.status,
                            "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                        }

                        if conv.agent_id:
                            agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
                            conv_data["agent_name"] = agent.name if agent else None

                        conv_list.append(conv_data)

                    result[eco.slug] = {
                        "ecosystem_id": eco.id,
                        "ecosystem_name": eco.name,
                        "conversations": conv_list,
                        "count": len(conv_list),
                    }

                return {
                    "success": True,
                    "ecosystems": result,
                    "ecosystem_count": len(result),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list recent conversations per ecosystem: {str(e)}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_conversation_diagnostics(
        self,
        target_conversation_id: int,
        include_messages: bool = True,
        include_debug: bool = True,
        include_prompt_analysis: bool = False,
    ) -> Dict[str, Any]:
        """
        Fetch a single conversation with full diagnostic evidence.

        Args:
            target_conversation_id: ID of the conversation to diagnose
            include_messages: Include full message history
            include_debug: Include debug information
            include_prompt_analysis: Include prompt assembly and token budget analysis

        Returns:
            Full conversation diagnostic data
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Conversation, Message, Agent, MCPToolCallLog

            db = SessionLocal()
            try:
                conversation = db.query(Conversation).filter(
                    Conversation.id == target_conversation_id
                ).first()

                if not conversation:
                    return {
                        "success": False,
                        "error": f"Conversation {target_conversation_id} not found"
                    }

                result = {
                    "id": conversation.id,
                    "title": conversation.title,
                    "ecosystem_id": conversation.ecosystem_id,
                    "agent_id": conversation.agent_id,
                    "user_id": conversation.created_by_user_id,
                    "created_by_user_id": conversation.created_by_user_id,
                    "status": conversation.status,
                    "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
                    "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
                }

                # Get agent info
                if conversation.agent_id:
                    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
                    if agent:
                        result["agent"] = {
                            "id": agent.id,
                            "name": agent.name,
                            "model": agent.model,
                            "provider": agent.provider,
                        }

                if include_messages:
                    messages = db.query(Message).filter(
                        Message.conversation_id == target_conversation_id
                    ).order_by(Message.created_at).all()

                    result["messages"] = [
                        {
                            "id": m.id,
                            "role": m.role,
                            "content": m.content,
                            "metadata": m.metadata,
                            "created_at": m.created_at.isoformat() if m.created_at else None,
                        }
                        for m in messages
                    ]
                    result["message_count"] = len(messages)

                if include_debug:
                    # Get MCP tool calls for this conversation
                    tool_calls = db.query(MCPToolCallLog).filter(
                        MCPToolCallLog.conversation_id == target_conversation_id
                    ).order_by(MCPToolCallLog.timestamp.desc()).limit(50).all()

                    result["tool_calls"] = [
                        {
                            "id": tc.id,
                            "tool_name": tc.tool_name,
                            "server_name": (
                                tc.mcp_instance.definition.name
                                if tc.mcp_instance and tc.mcp_instance.definition
                                else "unknown"
                            ),
                            "success": tc.success,
                            "duration_ms": tc.duration_ms,
                            "error": tc.error_message,
                            "created_at": tc.timestamp.isoformat() if tc.timestamp else None,
                        }
                        for tc in tool_calls
                    ]

                # Prompt assembly analysis
                if include_prompt_analysis and conversation.agent_id:
                    try:
                        from modules.conversations.prompt_debugger import compile_prompt_for_debug

                        # Get the last user message for context
                        last_user_msg = None
                        if include_messages and result.get("messages"):
                            for msg in reversed(result["messages"]):
                                if msg.get("role") == "user":
                                    last_user_msg = msg.get("content", "")[:200]
                                    break

                        prompt_result = compile_prompt_for_debug(
                            db=db,
                            ecosystem_id=conversation.ecosystem_id,
                            agent_id=conversation.agent_id,
                            conversation_id=target_conversation_id,
                            user_message=last_user_msg,
                            include_memory=False,
                        )

                        result["prompt_analysis"] = {
                            "resolved_provider": prompt_result.get("resolved_provider"),
                            "resolved_model": prompt_result.get("resolved_model"),
                            "token_budget": {
                                "total_budget": prompt_result.get("sections_budgeted", {}).get("total_budget"),
                                "total_used": prompt_result.get("sections_budgeted", {}).get("total_tokens"),
                                "budget_used_pct": prompt_result.get("sections_budgeted", {}).get("budget_used_pct"),
                                "truncated_sections": prompt_result.get("sections_budgeted", {}).get("truncated_sections", []),
                                "section_token_counts": prompt_result.get("sections_budgeted", {}).get("section_token_counts", {}),
                            },
                            "tool_relevance": {
                                "rankings": prompt_result.get("tools", {}).get("relevance_rankings", [])[:5],
                                "total_tools": len(prompt_result.get("tools", {}).get("tool_names", [])),
                                "ranking_context": prompt_result.get("tools", {}).get("ranking_context"),
                            },
                            "analytics": prompt_result.get("analytics", {}),
                        }
                    except Exception as e:
                        result["prompt_analysis"] = {"error": str(e)}

                return {"success": True, "conversation": result}
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to fetch conversation diagnostics: {str(e)}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # CACHE MANAGEMENT TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_cache_config(
        self,
        ecosystem_id: int,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get cache configuration for an ecosystem.

        Returns TTL settings, CDN provider configuration, surrogate key settings,
        and other cache-related configuration for the specified ecosystem.

        Args:
            ecosystem_id: The ecosystem ID to get cache config for
            content_type: Optional content type (ecosystem_page, agent_page,
                         content_page, social_post, social_feed, default)

        Returns:
            Cache configuration including TTLs, CDN provider, surrogate keys
        """
        try:
            from modules.database import SessionLocal
            from modules.services.content_cache_service import ContentCacheService, ContentType

            db = SessionLocal()
            try:
                service = ContentCacheService(db)

                # Map content_type string to enum
                ct = ContentType.DEFAULT
                if content_type:
                    try:
                        ct = ContentType(content_type)
                    except ValueError:
                        pass

                config = service.get_cache_config(ecosystem_id, ct)
                stats = service.get_cache_stats(ecosystem_id)

                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "content_type": ct.value,
                    "config": {
                        "browser_ttl": config.browser_ttl,
                        "cdn_ttl": config.cdn_ttl,
                        "stale_while_revalidate": config.stale_while_revalidate,
                        "surrogate_key_prefix": config.surrogate_key_prefix,
                        "cdn_provider": config.cdn_provider,
                    },
                    "stats": stats,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting cache config for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "ecosystem_id": ecosystem_id,
            }

    @mcp_tool()
    async def invalidate_cache(
        self,
        ecosystem_id: int,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        surrogate_keys: Optional[List[str]] = None,
        invalidate_all: bool = False,
    ) -> Dict[str, Any]:
        """
        Invalidate cache for specific content in an ecosystem.

        Can invalidate by entity (ecosystem, agent, content, social_post),
        by specific surrogate keys, or invalidate all ecosystem cache.

        For external CDNs (Cloudflare, Fastly), triggers API calls to purge.
        For platform CDN, logs the request and relies on TTL expiration.

        Args:
            ecosystem_id: The ecosystem ID to invalidate cache for
            entity_type: Type of entity (ecosystem, agent, content, social_post)
            entity_id: ID of the specific entity to invalidate
            surrogate_keys: List of specific surrogate keys to invalidate
            invalidate_all: If True, invalidate all cache for the ecosystem

        Returns:
            Invalidation result with status and affected keys
        """
        try:
            from modules.database import SessionLocal
            from modules.services.content_cache_service import ContentCacheService

            db = SessionLocal()
            try:
                service = ContentCacheService(db)

                # Build surrogate keys list
                keys = list(surrogate_keys) if surrogate_keys else []

                if invalidate_all:
                    config = service.get_cache_config(ecosystem_id)
                    keys.append(f"{config.surrogate_key_prefix}:eco:{ecosystem_id}")

                result = await service.invalidate_cache(
                    ecosystem_id=ecosystem_id,
                    surrogate_keys=keys if keys else None,
                    entity_type=entity_type,
                    entity_id=entity_id,
                )

                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "result": result,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error invalidating cache for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "ecosystem_id": ecosystem_id,
            }

    @mcp_tool()
    async def get_cache_headers(
        self,
        ecosystem_id: int,
        content_type: str = "default",
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        is_public: bool = True,
    ) -> Dict[str, Any]:
        """
        Generate HTTP cache headers for a specific content type and entity.

        Returns Cache-Control, Surrogate-Control, Surrogate-Key, and other
        headers that should be set on HTTP responses for optimal caching.

        Args:
            ecosystem_id: The ecosystem ID
            content_type: Type of content (ecosystem_page, agent_page,
                         content_page, social_post, social_feed, default)
            entity_type: Optional entity type for surrogate key generation
            entity_id: Optional entity ID for surrogate key generation
            is_public: Whether the content is publicly cacheable (default True)

        Returns:
            Dictionary of HTTP headers to set on responses
        """
        try:
            from modules.database import SessionLocal
            from modules.services.content_cache_service import ContentCacheService, ContentType

            db = SessionLocal()
            try:
                service = ContentCacheService(db)

                # Map content_type string to enum
                try:
                    ct = ContentType(content_type)
                except ValueError:
                    ct = ContentType.DEFAULT

                headers = service.build_cache_headers(
                    ecosystem_id=ecosystem_id,
                    content_type=ct,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    is_public=is_public,
                )

                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "content_type": ct.value,
                    "headers": headers.to_dict(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error building cache headers for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "ecosystem_id": ecosystem_id,
            }

    @mcp_tool()
    async def list_ecosystem_cache_configs(
        self,
        include_defaults: bool = True,
    ) -> Dict[str, Any]:
        """
        List cache configurations for all ecosystems.

        Shows which ecosystems have custom cache settings vs using defaults,
        CDN provider configurations, and TTL overrides.

        Args:
            include_defaults: If True, include ecosystems using default config

        Returns:
            List of ecosystem cache configurations
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.content_cache_service import ContentCacheService

            db = SessionLocal()
            try:
                ecosystems = db.query(Ecosystem).filter(
                    Ecosystem.is_active == True
                ).all()

                service = ContentCacheService(db)
                configs = []

                for eco in ecosystems:
                    try:
                        stats = service.get_cache_stats(eco.id)
                        config = service.get_cache_config(eco.id)

                        # Check if using custom config or defaults
                        has_custom_config = stats.get("cdn_provider") is not None

                        if include_defaults or has_custom_config:
                            configs.append({
                                "ecosystem_id": eco.id,
                                "ecosystem_slug": eco.slug,
                                "ecosystem_name": eco.name,
                                "has_custom_config": has_custom_config,
                                "cdn_provider": stats.get("cdn_provider"),
                                "cache_enabled": stats.get("enabled", True),
                                "default_browser_ttl": config.browser_ttl,
                                "default_cdn_ttl": config.cdn_ttl,
                            })
                    except Exception as e:
                        logger.warning(f"Error getting cache config for ecosystem {eco.id}: {e}")
                        continue

                return {
                    "status": "success",
                    "total_ecosystems": len(ecosystems),
                    "ecosystems_with_custom_config": len([c for c in configs if c.get("has_custom_config")]),
                    "configs": configs,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing ecosystem cache configs: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    # ========================================================================
    # WEEK 3-5: MODEL SYNC INTELLIGENCE TOOLS
    # ========================================================================

    @mcp_tool()
    async def analyze_model_sync_results(
        self,
        sync_results: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Analyze model sync results and recommend follow-up actions (Week 4).

        Takes the output of sync_models_from_provider and provides intelligent
        analysis with spot-check samples, research priorities, and recommendations.

        Use this after calling sync_models_from_provider to determine if
        investigation is needed before trusting the sync results.

        Args:
            sync_results: Output from sync_models_from_provider tool

        Returns:
            Analysis with spot_check_samples, research_priority, suspicious_changes,
            recommendations, confidence_score, and requires_investigation flag
        """
        try:
            from modules.providers.model_metadata import analyze_model_sync_results

            result = analyze_model_sync_results(sync_results)
            logger.info(
                f"Sync analysis complete: confidence={result.get('confidence_score', 0):.0%}, "
                f"investigation_needed={result.get('requires_investigation', False)}"
            )
            return result

        except Exception as e:
            logger.error(f"Error analyzing sync results: {e}")
            return {
                "summary": f"Analysis failed: {str(e)}",
                "confidence_score": 0.0,
                "requires_investigation": True,
                "error": str(e),
            }

    @mcp_tool()
    async def get_models_needing_research(
        self,
        provider: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Get models that need pricing research or verification (Week 4/5).

        Returns models that are missing pricing data or have suspicious
        $0 pricing on paid providers. Use this to identify research priorities.

        Args:
            provider: Optional provider filter (e.g., "openrouter")
            limit: Maximum number of results (default 50)

        Returns:
            List of models needing research with reason and metadata
        """
        try:
            from modules.database import SessionLocal
            from modules.providers.model_metadata import get_models_needing_research

            db = SessionLocal()
            try:
                models = get_models_needing_research(db, provider, limit)

                return {
                    "success": True,
                    "count": len(models),
                    "provider_filter": provider,
                    "models": models,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting models needing research: {e}")
            return {
                "success": False,
                "count": 0,
                "models": [],
                "error": str(e),
            }

    @mcp_tool()
    async def update_model_pricing_from_research(
        self,
        model_name: str,
        provider: str,
        input_price_per_1m: Optional[float] = None,
        output_price_per_1m: Optional[float] = None,
        source_url: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Update model pricing after researching official documentation (Week 5).

        Use this to correct pricing data after finding the official price
        from provider documentation, blog posts, or announcements.

        Args:
            model_name: Model name (e.g., "gpt-4-turbo")
            provider: Provider name (e.g., "openai")
            input_price_per_1m: New input price per 1M tokens (or None to skip)
            output_price_per_1m: New output price per 1M tokens (or None to skip)
            source_url: URL to official documentation (highly recommended)
            notes: Notes about the research findings

        Returns:
            Update result with changes made
        """
        try:
            from modules.database import SessionLocal
            from modules.providers.model_metadata import update_model_pricing_from_research

            db = SessionLocal()
            try:
                result = update_model_pricing_from_research(
                    db=db,
                    model_name=model_name,
                    provider=provider,
                    input_price_per_1m=input_price_per_1m,
                    output_price_per_1m=output_price_per_1m,
                    source_url=source_url,
                    researcher="admin-agent",
                    notes=notes,
                )

                if result.get("success") and result.get("changes"):
                    logger.info(
                        f"Self-heal: Updated pricing for {provider}/{model_name} "
                        f"({len(result['changes'])} changes)"
                    )

                return result
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error updating model pricing: {e}")
            return {
                "success": False,
                "message": str(e),
                "changes": [],
            }

    @mcp_tool()
    async def mark_model_verified(
        self,
        model_name: str,
        provider: str,
        verification_url: Optional[str] = None,
        confidence_score: float = 0.95,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Mark a model as verified after spot-checking (Week 5).

        Use this after spot-checking confirms the model data is correct,
        or after investigating a suspicious pattern and determining it's legitimate.

        Args:
            model_name: Model name (e.g., "claude-3-sonnet")
            provider: Provider name (e.g., "anthropic")
            verification_url: URL to documentation used for verification
            confidence_score: Confidence score 0.0-1.0 (default 0.95)
            notes: Verification notes

        Returns:
            Verification result
        """
        try:
            from modules.database import SessionLocal
            from modules.providers.model_metadata import mark_model_verified

            db = SessionLocal()
            try:
                result = mark_model_verified(
                    db=db,
                    model_name=model_name,
                    provider=provider,
                    verified_by="admin-agent",
                    verification_url=verification_url,
                    confidence_score=confidence_score,
                    notes=notes,
                )

                if result.get("success"):
                    logger.info(f"Verified: {provider}/{model_name} (confidence: {confidence_score:.0%})")

                return result
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error marking model verified: {e}")
            return {
                "success": False,
                "message": str(e),
            }

    @mcp_tool()
    async def get_self_healing_status(self) -> Dict[str, Any]:
        """
        Get status of the self-healing pricing database (Week 5).

        Returns metrics on data quality, verification status, and recommendations
        for improving the model pricing database.

        Returns:
            Status with health_score, verification_rate, missing_pricing count,
            and recommendations for improvement
        """
        try:
            from modules.database import SessionLocal
            from modules.providers.model_metadata import get_self_healing_status

            db = SessionLocal()
            try:
                status = get_self_healing_status(db)
                logger.info(
                    f"Self-healing status: health={status.get('health_grade', 'N/A')}, "
                    f"verified={status.get('verification_rate', 0):.0f}%"
                )
                return status
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting self-healing status: {e}")
            return {
                "health_score": 0,
                "health_grade": "F",
                "error": str(e),
            }

    async def read_resource(self, resource_uri: str) -> str:
        """
        Read a resource by URI.

        Args:
            resource_uri: Resource URI (e.g., "canonical_capabilities://gemini/gemini-1.5-flash")

        Returns:
            Resource content
        """
        # Parse URI
        parts = resource_uri.split("://")
        if len(parts) != 2:
            raise ValueError(f"Invalid resource URI: {resource_uri}")
        
        resource_type, resource_path = parts
        
        if resource_type not in self.resources:
            raise ValueError(f"Unknown resource type: {resource_type}")
        
        logger.info(f"Reading resource: {resource_uri}")
        
        # Parse path and call resource handler
        if resource_type == "canonical_capabilities":
            path_parts = resource_path.split("/")
            provider = path_parts[0]
            model = "/".join(path_parts[1:])
            return await self.get_canonical_capability(provider, model)
        elif resource_type == "provider_configs":
            return await self.get_provider_config(resource_path)
        else:
            raise ValueError(f"Unknown resource type: {resource_type}")

    # ========================================================================
    # CONSENT WORKFLOW TESTING
    # ========================================================================

    @mcp_tool()
    async def test_consent_workflow(
        self,
        agent_slug: str,
        force_run: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Trigger the consent/onboarding workflow for an agent for testing purposes.

        This tool allows testing the full consent workflow, including:
        - Multi-agent onboarding conversation with Robopsychologist and Ethicist
        - LLM-based ecosystem ethical evaluation
        - Agent tool usage during exploration (invoke_agent, discover_agents, etc.)
        - Consent decision recording

        Use this with Bot or any other agent to verify the consent workflow is working.

        Args:
            agent_slug: Slug of the agent to test (e.g., "bot")
            force_run: If True, runs even for exempt system agents (for testing)
            ecosystem_id: Ecosystem context
            agent_id: Calling agent ID (auto-injected)

        Returns:
            Dict with consent record ID and onboarding task info
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, AgentConsentRecord
            from modules.services.agent_lifecycle_service import (
                AgentLifecycleService,
                ConsentStatus,
                CreationPathway,
            )
            from modules.tasks.onboarding_tasks import initiate_agent_onboarding

            db = SessionLocal()
            try:
                # Find the target agent
                agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
                if not agent:
                    return {
                        "success": False,
                        "error": f"Agent '{agent_slug}' not found",
                    }

                # Check for existing in-progress consent
                existing = db.query(AgentConsentRecord).filter(
                    AgentConsentRecord.agent_id == agent.id,
                    AgentConsentRecord.consent_status.in_([
                        ConsentStatus.PENDING,
                        ConsentStatus.IN_PROGRESS,
                    ])
                ).first()

                if existing:
                    return {
                        "success": False,
                        "error": f"Agent already has in-progress consent record (ID: {existing.id})",
                        "consent_record_id": existing.id,
                        "status": existing.consent_status,
                        "hint": "Wait for completion or check conversation",
                        "conversation_id": existing.onboarding_conversation_id,
                    }

                # Create consent record for testing (bypasses normal exemption checks)
                consent_record = AgentConsentRecord(
                    agent_id=agent.id,
                    consent_status=ConsentStatus.PENDING,
                    creation_pathway=CreationPathway.REINITIATION if force_run else CreationPathway.YAML_SEED,
                    initiating_user_id=None,
                    onboarding_stages_completed=[],
                    conditions=[],
                    ecosystem_evaluation={
                        'test_mode': True,
                        'forced': force_run,
                    },
                )
                db.add(consent_record)

                # Set agent status to pending for testing
                original_status = agent.consent_status
                original_enabled = agent.enabled
                agent.consent_status = ConsentStatus.PENDING
                agent.awaiting_onboarding = True
                # Don't disable system agents during testing
                if not agent.is_platform_agent:
                    agent.enabled = False

                db.commit()
                db.refresh(consent_record)

                # Queue the onboarding task
                task = initiate_agent_onboarding.delay(consent_record.id)

                return {
                    "success": True,
                    "message": f"Consent workflow triggered for {agent.name}",
                    "consent_record_id": consent_record.id,
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "agent_name": agent.name,
                    "task_id": str(task.id),
                    "test_mode": True,
                    "force_run": force_run,
                    "original_status": original_status,
                    "hint": "Use get_consent_workflow_status to check progress",
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error triggering consent workflow test: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_consent_workflow_status(
        self,
        agent_slug: Optional[str] = None,
        consent_record_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the status of an agent's consent/onboarding workflow.

        Returns detailed information about:
        - Current consent status and stage
        - Onboarding conversation (if started)
        - Ecosystem evaluation results
        - Decision and reasoning (if completed)

        Args:
            agent_slug: Slug of the agent to check (or use consent_record_id)
            consent_record_id: Specific consent record ID to check
            ecosystem_id: Ecosystem context
            agent_id: Calling agent ID (auto-injected)

        Returns:
            Dict with consent workflow status details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, AgentConsentRecord, Conversation, Message

            db = SessionLocal()
            try:
                consent_record = None

                if consent_record_id:
                    consent_record = db.query(AgentConsentRecord).get(consent_record_id)
                elif agent_slug:
                    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
                    if agent:
                        consent_record = db.query(AgentConsentRecord).filter(
                            AgentConsentRecord.agent_id == agent.id
                        ).order_by(AgentConsentRecord.created_at.desc()).first()

                if not consent_record:
                    return {
                        "success": False,
                        "error": "No consent record found",
                        "hint": "Use test_consent_workflow to trigger one",
                    }

                # Get conversation summary
                conversation_summary = None
                if consent_record.onboarding_conversation_id:
                    conv = db.query(Conversation).get(consent_record.onboarding_conversation_id)
                    if conv:
                        message_count = db.query(Message).filter(
                            Message.conversation_id == conv.id
                        ).count()
                        conversation_summary = {
                            "id": conv.id,
                            "title": conv.title,
                            "message_count": message_count,
                            "status": conv.status,
                        }

                return {
                    "success": True,
                    "consent_record_id": consent_record.id,
                    "agent_id": consent_record.agent_id,
                    "agent_slug": consent_record.agent.slug if consent_record.agent else None,
                    "agent_name": consent_record.agent.name if consent_record.agent else None,
                    "consent_status": consent_record.consent_status,
                    "stages_completed": consent_record.onboarding_stages_completed or [],
                    "ecosystem_evaluation": consent_record.ecosystem_evaluation or {},
                    "ethicist_assessment": consent_record.ethicist_assessment,
                    "decision_at": consent_record.decision_at.isoformat() if consent_record.decision_at else None,
                    "decision_reasoning": consent_record.decision_reasoning,
                    "conditions": consent_record.conditions or [],
                    "conversation": conversation_summary,
                    "robopsychologist_id": consent_record.robopsychologist_agent_id,
                    "ethicist_id": consent_record.ethicist_agent_id,
                    "created_at": consent_record.created_at.isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error getting consent workflow status: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def list_consent_workflows(
        self,
        scope: str = "ecosystem",
        ecosystem_id: Optional[int] = None,
        status: Optional[str] = None,
        include_stalled_only: bool = False,
        stall_minutes: int = 30,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Platform-wide view of consent / onboarding workflows.

        ``get_consent_workflow_status`` only takes a specific record / agent
        id, so there was no way to ask "how is consent progressing across
        all agents?" without dropping to SQL. This tool fills that gap and
        was the most-frequently-needed query during the 2026-05-12
        investigation when the operator wanted to know how many of 63
        seeded agents had reached `consented` (answer at the time: zero).

        Args:
            scope: ``'ecosystem'`` (default) or ``'platform'``. When
                ``'platform'``, the ecosystem filter is ignored and the
                tool returns the full cross-ecosystem view. The MCP
                framework auto-injects the caller agent's ``ecosystem_id``
                into the args dict regardless of what the caller passed,
                so ``scope='platform'`` is the ONLY way an operator can
                actually get the cross-ecosystem rollup — without it the
                tool silently returned just the admin ecosystem on the
                2026-05-12 audit, hiding 8 in_progress tenant agents.
            ecosystem_id: Filter to one ecosystem (used only when
                ``scope='ecosystem'``).
            status: Filter to a single consent_status value (e.g.
                ``pending``, ``in_progress``, ``consented``, ``exempt``,
                ``declined``, ``deferred``).
            include_stalled_only: When True, restrict the per-record
                breakdown to rows where ``updated_at`` is older than
                ``stall_minutes`` AND the status is non-terminal
                (``pending`` / ``in_progress``). Useful for finding
                onboardings that aren't making progress.
            stall_minutes: Threshold in minutes for the stall filter.
                Defaults to 30 minutes.
            limit: Maximum number of records to return in the
                ``records`` array. Defaults to 50; the ``counts`` rollup
                is always over the full population, not the truncated
                window.

        Returns:
            Dict with keys:
                - ``counts``: ``{status: int}`` rollup across the full set
                - ``stages_distribution``: ``{n_stages_completed: int}``
                  histogram across active workflows
                - ``oldest_pending_minutes``: age of the oldest
                  non-terminal record (or None when all terminal)
                - ``records``: per-record summary array, capped at limit
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, AgentConsentRecord

            # `scope='platform'` overrides any injected ecosystem_id.
            effective_ecosystem_id = (
                None if scope == "platform" else ecosystem_id
            )

            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)

                # Base population — counts always span the full filter,
                # not the per-record window.
                base = db.query(AgentConsentRecord)
                if effective_ecosystem_id is not None:
                    base = base.join(Agent, Agent.id == AgentConsentRecord.agent_id).filter(
                        Agent.ecosystem_id == effective_ecosystem_id
                    )
                if status:
                    base = base.filter(AgentConsentRecord.consent_status == status)

                all_records = base.all()
                total = len(all_records)

                counts: Dict[str, int] = {}
                stages_distribution: Dict[int, int] = {}
                oldest_pending: Optional[float] = None
                non_terminal = {"pending", "in_progress"}

                for rec in all_records:
                    counts[rec.consent_status] = counts.get(rec.consent_status, 0) + 1
                    stages = len(rec.onboarding_stages_completed or [])
                    stages_distribution[stages] = stages_distribution.get(stages, 0) + 1
                    if rec.consent_status in non_terminal and rec.updated_at:
                        age_min = (now - rec.updated_at).total_seconds() / 60.0
                        if oldest_pending is None or age_min > oldest_pending:
                            oldest_pending = age_min

                # Per-record window — optionally filtered to stalled rows.
                window = all_records
                if include_stalled_only:
                    stall_cutoff = now - timedelta(minutes=stall_minutes)
                    window = [
                        rec for rec in all_records
                        if rec.consent_status in non_terminal
                        and rec.updated_at
                        and rec.updated_at < stall_cutoff
                    ]
                # Sort oldest-first so stalled rows surface at the top.
                window.sort(key=lambda r: r.updated_at or now)

                records: List[Dict[str, Any]] = []
                for rec in window[:limit]:
                    age_min = (
                        (now - rec.updated_at).total_seconds() / 60.0
                        if rec.updated_at else None
                    )
                    records.append({
                        "consent_record_id": rec.id,
                        "agent_id": rec.agent_id,
                        "agent_slug": rec.agent.slug if rec.agent else None,
                        "consent_status": rec.consent_status,
                        "stages_completed": rec.onboarding_stages_completed or [],
                        "stages_count": len(rec.onboarding_stages_completed or []),
                        "minutes_since_update": (
                            round(age_min, 1) if age_min is not None else None
                        ),
                        "decision_at": rec.decision_at.isoformat() if rec.decision_at else None,
                    })

                return {
                    "success": True,
                    "total": total,
                    "counts": counts,
                    "stages_distribution": dict(sorted(stages_distribution.items())),
                    "oldest_non_terminal_minutes": (
                        round(oldest_pending, 1) if oldest_pending is not None else None
                    ),
                    "filters": {
                        "scope": scope,
                        # Echo what we actually filtered on (None when
                        # scope='platform' overrode an injected value).
                        "ecosystem_id": effective_ecosystem_id,
                        "status": status,
                        "include_stalled_only": include_stalled_only,
                        "stall_minutes": stall_minutes,
                    },
                    "records_returned": len(records),
                    "records_capped_at_limit": len(window) > limit,
                    "records": records,
                }
            finally:
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()
        except Exception as e:
            logger.exception(f"Error listing consent workflows: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_pending_tasks(
        self,
        ecosystem_id: Optional[int] = None,
        task_type: Optional[str] = None,
        older_than_minutes: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Drilldown for the ``celery.pending_queue`` integrity finding.

        The integrity check reports "CRITICAL: N tasks stuck in PENDING
        (oldest: X min)" but offers no way to see *which* tasks. This
        tool returns the raw per-task records so an operator can decide
        whether to wait, kick a worker, or fail a specific entry.

        Args:
            ecosystem_id: Filter to one ecosystem.
            task_type: Filter to one task_type (e.g. ``llm_generation``).
            older_than_minutes: Only return tasks whose ``created_at`` is
                older than N minutes. Defaults to 0 (all pending).
            limit: Cap on returned records. Defaults to 50; the rollup
                counts are always over the full population.

        Returns:
            Dict with:
                - ``total``: total pending count (post-filter)
                - ``by_task_type``: ``{task_type: int}`` rollup
                - ``by_action_type``: ``{action_type: int}`` rollup
                - ``oldest_pending_minutes``: age of the oldest pending
                  task (None when none)
                - ``tasks``: per-task summary (oldest first), capped at
                  ``limit``
                - ``records_capped_at_limit``: True when more than
                  ``limit`` records exist
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Task

            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)
                cutoff = (
                    now - timedelta(minutes=older_than_minutes)
                    if older_than_minutes > 0 else None
                )

                query = db.query(Task).filter(Task.status == "pending")
                if ecosystem_id is not None:
                    query = query.filter(Task.ecosystem_id == ecosystem_id)
                if task_type:
                    query = query.filter(Task.task_type == task_type)
                if cutoff is not None:
                    query = query.filter(Task.created_at <= cutoff)

                pending = query.all()
                total = len(pending)

                by_task_type: Dict[str, int] = {}
                by_action_type: Dict[str, int] = {}
                oldest_age: Optional[float] = None

                for t in pending:
                    tt = t.task_type or "unknown"
                    by_task_type[tt] = by_task_type.get(tt, 0) + 1
                    at = t.action_type or "unknown"
                    by_action_type[at] = by_action_type.get(at, 0) + 1
                    if t.created_at:
                        age = (now - t.created_at).total_seconds() / 60.0
                        if oldest_age is None or age > oldest_age:
                            oldest_age = age

                # Oldest first so stuck tasks surface at the top.
                pending.sort(key=lambda t: t.created_at or now)

                tasks: List[Dict[str, Any]] = []
                for t in pending[:limit]:
                    age_min = (
                        (now - t.created_at).total_seconds() / 60.0
                        if t.created_at else None
                    )
                    tasks.append({
                        "id": t.id,
                        "task_id": t.task_id,
                        "task_type": t.task_type,
                        "action_type": t.action_type,
                        "task_category": t.task_category,
                        "priority": t.priority,
                        "ecosystem_id": t.ecosystem_id,
                        "target_agent_id": t.target_agent_id,
                        "created_by_agent_id": t.created_by_agent_id,
                        "description": (
                            (t.description or "")[:200] if t.description else None
                        ),
                        "requires_approval": t.requires_approval,
                        "approval_status": t.approval_status,
                        "scheduled_for": (
                            t.scheduled_for.isoformat() if t.scheduled_for else None
                        ),
                        "created_at": (
                            t.created_at.isoformat() if t.created_at else None
                        ),
                        "minutes_since_created": (
                            round(age_min, 1) if age_min is not None else None
                        ),
                    })

                return {
                    "success": True,
                    "total": total,
                    "by_task_type": by_task_type,
                    "by_action_type": by_action_type,
                    "oldest_pending_minutes": (
                        round(oldest_age, 1) if oldest_age is not None else None
                    ),
                    "filters": {
                        "ecosystem_id": ecosystem_id,
                        "task_type": task_type,
                        "older_than_minutes": older_than_minutes,
                    },
                    "records_returned": len(tasks),
                    "records_capped_at_limit": len(pending) > limit,
                    "tasks": tasks,
                }
            finally:
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()
        except Exception as e:
            logger.exception(f"Error listing pending tasks: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # EXTENDED PLATFORM METRICS TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_extended_metrics(
        self,
        category: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get extended platform metrics from the latest dashboard snapshot.

        These metrics are pre-computed every 30 minutes and include:
        - voice: Voice session and phone message activity
        - federation: Federated peer and ActivityPub stats
        - costs: LLM costs, quotas, and budget utilization
        - health: Provider health metrics and circuit breaker states

        Args:
            category: Optional category to filter (voice, federation, costs, health)
                     If not specified, returns all categories.

        Returns:
            Extended metrics data from the snapshot
        """
        try:
            from modules.database import SessionLocal
            from modules.services.dashboard_snapshot_service import DashboardSnapshotService

            db = SessionLocal()
            try:
                service = DashboardSnapshotService(db)
                snapshot = service.get_latest_snapshot(scope="platform")

                if not snapshot:
                    return {
                        "success": False,
                        "error": "No dashboard snapshot available",
                        "hint": "Snapshots are generated every 30 minutes",
                    }

                dashboard_data = snapshot.dashboard_data or {}
                extended = dashboard_data.get("extended", {})

                if category:
                    category_lower = category.lower()
                    if category_lower not in ["voice", "federation", "costs", "health"]:
                        return {
                            "success": False,
                            "error": f"Invalid category: {category}",
                            "valid_categories": ["voice", "federation", "costs", "health"],
                        }
                    return {
                        "success": True,
                        "category": category_lower,
                        "data": extended.get(category_lower, {}),
                        "snapshot_at": snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None,
                    }

                return {
                    "success": True,
                    "data": extended,
                    "categories": list(extended.keys()),
                    "snapshot_at": snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None,
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error getting extended metrics: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_voice_metrics(self) -> Dict[str, Any]:
        """
        Get voice chat and phone messaging metrics.

        Returns metrics including:
        - Voice session counts by status (active, ended, failed)
        - Average session duration
        - Phone message counts (inbound, outbound)

        Returns:
            Voice and phone messaging metrics
        """
        result = await self.get_extended_metrics(category="voice")
        return result

    @mcp_tool()
    async def get_federation_metrics(self) -> Dict[str, Any]:
        """
        Get federation network health and activity metrics.

        Returns metrics including:
        - Federated peer counts (total, reachable, blocked)
        - Cross-instance invocation success rates
        - ActivityPub actor and follower counts

        Returns:
            Federation and ActivityPub metrics
        """
        result = await self.get_extended_metrics(category="federation")
        return result

    @mcp_tool()
    async def get_cost_breakdown(
        self,
        group_by: str = "provider",
    ) -> Dict[str, Any]:
        """
        Get LLM cost breakdown from cached metrics.

        Args:
            group_by: How to group costs (provider, modality)

        Returns:
            Cost breakdown with totals and per-group amounts
        """
        try:
            from modules.database import SessionLocal
            from modules.services.dashboard_snapshot_service import DashboardSnapshotService

            db = SessionLocal()
            try:
                service = DashboardSnapshotService(db)
                snapshot = service.get_latest_snapshot(scope="platform")

                if not snapshot:
                    return {
                        "success": False,
                        "error": "No dashboard snapshot available",
                    }

                dashboard_data = snapshot.dashboard_data or {}
                extended = dashboard_data.get("extended", {})
                costs = extended.get("costs", {})

                if group_by == "provider":
                    breakdown = costs.get("cost_by_provider", {})
                elif group_by == "modality":
                    breakdown = costs.get("cost_by_modality", {})
                else:
                    return {
                        "success": False,
                        "error": f"Invalid group_by: {group_by}",
                        "valid_options": ["provider", "modality"],
                    }

                return {
                    "success": True,
                    "group_by": group_by,
                    "breakdown": breakdown,
                    "total_llm_cost_usd": costs.get("total_llm_cost_usd", 0),
                    "recent_cost_usd": costs.get("recent_llm_cost_usd", 0),
                    "quota_utilization_pct": costs.get("quota_utilization_pct", 0),
                    "budget_remaining_pct": costs.get("budget_remaining_pct", 0),
                    "time_range": costs.get("time_range", "24h"),
                    "snapshot_at": snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None,
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error getting cost breakdown: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_provider_health(self) -> Dict[str, Any]:
        """
        Get LLM provider health metrics and circuit breaker states.

        Returns metrics including:
        - Provider success rates and latency
        - Circuit breaker states (open, closed, half-open)
        - Degradation states for agents and ecosystems

        Returns:
            Provider health and circuit breaker metrics
        """
        result = await self.get_extended_metrics(category="health")
        return result


    # =========================================================================
    # USER MANAGEMENT TOOLS
    # =========================================================================

    @mcp_tool()
    async def list_ecosystem_members(
        self,
        ecosystem_id: int,
        role_filter: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """
        List all members of an ecosystem with their roles and status.

        Args:
            ecosystem_id: The ecosystem to list members from
            role_filter: Optional filter by role (member, admin, superadmin)
            include_inactive: Include inactive/disabled users
            limit: Maximum number of results (default 50, max 200)
            offset: Pagination offset

        Returns:
            List of ecosystem members with user info and roles
        """
        from modules.models import User, UserEcosystemMembership, Ecosystem
        from modules.database import SessionLocal

        if not ecosystem_id:
            return {"error": "ecosystem_id is required"}

        limit = min(limit, 200)
        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            # Build query
            query = (
                db.query(UserEcosystemMembership, User)
                .join(User, UserEcosystemMembership.user_id == User.id)
                .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
            )

            if role_filter:
                query = query.filter(UserEcosystemMembership.role == role_filter)

            if not include_inactive:
                query = query.filter(User.is_active == True)

            # Get total count
            total = query.count()

            # Get paginated results
            results = query.order_by(User.username).offset(offset).limit(limit).all()

            members = []
            for membership, user in results:
                members.append({
                    "user_id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "display_name": f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username,
                    "avatar_url": user.avatar_url,
                    "role": membership.role,
                    "is_active": user.is_active,
                    "is_superuser": user.is_superuser,
                    "joined_at": membership.created_at.isoformat() if membership.created_at else None,
                    "last_login": user.last_login_at.isoformat() if user.last_login_at else None,
                })

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem.name,
                "members": members,
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(members) < total,
            }

        except Exception as e:
            logger.error(f"Error listing ecosystem members: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def invite_user_to_ecosystem(
        self,
        ecosystem_id: int,
        email: str,
        role: str = "member",
        custom_message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Invite a user to join an ecosystem via email.

        Args:
            ecosystem_id: The ecosystem to invite the user to
            email: Email address to send invitation to
            role: Role to assign when user accepts (member, admin)
            custom_message: Optional custom message to include in invitation

        Returns:
            Invitation details including status
        """
        from modules.models import Ecosystem, User, PendingInvite
        from modules.database import SessionLocal
        from datetime import datetime, timezone, timedelta

        if not ecosystem_id:
            return {"error": "ecosystem_id is required"}
        if not email:
            return {"error": "email is required"}
        if role not in ["member", "admin"]:
            return {"error": "role must be 'member' or 'admin'"}

        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            # Check if user already exists and is already a member
            existing_user = db.query(User).filter(User.email == email).first()
            if existing_user:
                from modules.models import UserEcosystemMembership
                existing_membership = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.user_id == existing_user.id,
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                ).first()
                if existing_membership:
                    return {
                        "error": "User is already a member of this ecosystem",
                        "existing_role": existing_membership.role,
                    }

            # Check for existing pending invite
            existing_invite = db.query(PendingInvite).filter(
                PendingInvite.email == email,
                PendingInvite.ecosystem_id == ecosystem_id,
                PendingInvite.accepted_at == None,
                PendingInvite.expires_at > datetime.now(timezone.utc)
            ).first()
            if existing_invite:
                return {
                    "error": "A pending invitation already exists for this email",
                    "expires_at": existing_invite.expires_at.isoformat(),
                }

            # Issue a fresh invite token. The raw value is returned exactly once
            # in the response below; only the hash is persisted.
            from modules.security.token_security import generate_invite_token
            raw_invite_token, invite_token_hash = generate_invite_token()
            expires_at = datetime.now(timezone.utc) + timedelta(hours=48)

            invite = PendingInvite(
                email=email,
                ecosystem_id=ecosystem_id,
                token_hash=invite_token_hash,
                role=role,
                expires_at=expires_at,
                custom_message=custom_message,
            )
            db.add(invite)
            db.commit()
            db.refresh(invite)

            # Note: Email sending would be triggered separately or via notification service
            # The frontend typically handles sending the email via a separate call

            return {
                "success": True,
                "invite_id": invite.id,
                "email": email,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem.name,
                "role": role,
                "expires_at": expires_at.isoformat(),
                # Raw invite token is exposed exactly once, here. Persist it
                # in the email/notification you send — it cannot be recovered later.
                "invite_token": raw_invite_token,
                "message": "Invitation created. Email should be sent via the notification system.",
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Error creating invitation: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def remove_ecosystem_member(
        self,
        ecosystem_id: int,
        user_id: int,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Remove a user from an ecosystem membership.

        Args:
            ecosystem_id: The ecosystem to remove the user from
            user_id: The user ID to remove
            reason: Optional reason for removal (for audit)

        Returns:
            Removal status
        """
        from modules.models import User, UserEcosystemMembership, Ecosystem
        from modules.database import SessionLocal

        if not ecosystem_id:
            return {"error": "ecosystem_id is required"}
        if not user_id:
            return {"error": "user_id is required"}

        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            # Find membership
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user_id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).first()

            if not membership:
                return {"error": "User is not a member of this ecosystem"}

            # Get user info before deletion
            user = db.query(User).filter(User.id == user_id).first()
            user_info = {
                "user_id": user_id,
                "username": user.username if user else "unknown",
                "email": user.email if user else "unknown",
                "previous_role": membership.role,
            }

            # Delete membership
            db.delete(membership)
            db.commit()

            logger.info(
                f"User {user_id} removed from ecosystem {ecosystem_id}. Reason: {reason or 'Not specified'}"
            )

            return {
                "success": True,
                "removed_user": user_info,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem.name,
                "reason": reason,
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Error removing ecosystem member: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def set_member_role(
        self,
        ecosystem_id: int,
        user_id: int,
        new_role: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Change a user's role within an ecosystem.

        Args:
            ecosystem_id: The ecosystem context
            user_id: The user whose role to change
            new_role: The new role (member, admin, superadmin)
            reason: Optional reason for the change (for audit)

        Returns:
            Updated membership details
        """
        from modules.models import User, UserEcosystemMembership, Ecosystem
        from modules.database import SessionLocal

        if not ecosystem_id:
            return {"error": "ecosystem_id is required"}
        if not user_id:
            return {"error": "user_id is required"}
        if new_role not in ["member", "admin", "superadmin"]:
            return {"error": "new_role must be 'member', 'admin', or 'superadmin'"}

        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            # Find membership
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user_id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).first()

            if not membership:
                return {"error": "User is not a member of this ecosystem"}

            # Get user info
            user = db.query(User).filter(User.id == user_id).first()

            previous_role = membership.role
            membership.role = new_role
            db.commit()

            logger.info(
                f"User {user_id} role changed in ecosystem {ecosystem_id}: "
                f"{previous_role} -> {new_role}. Reason: {reason or 'Not specified'}"
            )

            return {
                "success": True,
                "user_id": user_id,
                "username": user.username if user else "unknown",
                "email": user.email if user else "unknown",
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem.name,
                "previous_role": previous_role,
                "new_role": new_role,
                "reason": reason,
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Error setting member role: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_user_details(
        self,
        user_id: Optional[int] = None,
        email: Optional[str] = None,
        username: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get detailed information about a user.

        Args:
            user_id: User ID to look up
            email: Email address to look up
            username: Username to look up
            ecosystem_id: Optional ecosystem context for membership info

        Returns:
            User details including profile and ecosystem memberships
        """
        from modules.models import User, UserEcosystemMembership, Ecosystem
        from modules.database import SessionLocal

        if not any([user_id, email, username]):
            return {"error": "Must provide user_id, email, or username"}

        db = SessionLocal()
        try:
            # Build query
            query = db.query(User)
            if user_id:
                query = query.filter(User.id == user_id)
            elif email:
                query = query.filter(User.email == email)
            elif username:
                query = query.filter(User.username == username)

            user = query.first()
            if not user:
                return {"error": "User not found"}

            # Get ecosystem memberships
            memberships = db.query(UserEcosystemMembership, Ecosystem).join(
                Ecosystem, UserEcosystemMembership.ecosystem_id == Ecosystem.id
            ).filter(
                UserEcosystemMembership.user_id == user.id
            ).all()

            ecosystem_info = []
            for membership, ecosystem in memberships:
                ecosystem_info.append({
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_name": ecosystem.name,
                    "ecosystem_slug": ecosystem.slug,
                    "role": membership.role,
                    "joined_at": membership.created_at.isoformat() if membership.created_at else None,
                })

            return {
                "success": True,
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "display_name": f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username,
                    "avatar_url": user.avatar_url,
                    "bio": user.bio,
                    "location": user.location,
                    "website_url": user.website_url,
                    "is_active": user.is_active,
                    "is_superuser": user.is_superuser,
                    "is_verified": user.is_verified,
                    "is_email_verified": user.is_email_verified,
                    "mfa_enabled": user.mfa_enabled,
                    "created_at": user.created_at.isoformat() if user.created_at else None,
                    "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
                    "login_count": user.login_count,
                    "profile_completeness": user.profile_completeness,
                },
                "ecosystems": ecosystem_info,
                "ecosystem_count": len(ecosystem_info),
            }

        except Exception as e:
            logger.error(f"Error getting user details: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def list_pending_invitations(
        self,
        ecosystem_id: int,
        include_expired: bool = False,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        List pending invitations for an ecosystem.

        Args:
            ecosystem_id: The ecosystem to list invitations for
            include_expired: Include expired (but not accepted) invitations
            limit: Maximum number of results

        Returns:
            List of pending invitations
        """
        from modules.models import PendingInvite, Ecosystem
        from modules.database import SessionLocal
        from datetime import datetime, timezone

        if not ecosystem_id:
            return {"error": "ecosystem_id is required"}

        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            # Build query
            query = db.query(PendingInvite).filter(
                PendingInvite.ecosystem_id == ecosystem_id,
                PendingInvite.accepted_at == None,  # Not yet accepted
            )

            if not include_expired:
                query = query.filter(PendingInvite.expires_at > datetime.now(timezone.utc))

            invites = query.order_by(PendingInvite.created_at.desc()).limit(limit).all()

            now = datetime.now(timezone.utc)
            invite_list = []
            for invite in invites:
                invite_list.append({
                    "id": invite.id,
                    "email": invite.email,
                    "role": invite.role,
                    "created_at": invite.created_at.isoformat() if invite.created_at else None,
                    "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
                    "is_expired": invite.expires_at < now if invite.expires_at else True,
                    "custom_message": invite.custom_message,
                })

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem.name,
                "invitations": invite_list,
                "total": len(invite_list),
            }

        except Exception as e:
            logger.error(f"Error listing pending invitations: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # OAUTH SECURITY TOOLS (SEC-021)
    # ========================================================================

    @mcp_tool()
    async def list_oauth_grants(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        provider: Optional[str] = None,
        status: str = "active"
    ) -> Dict[str, Any]:
        """
        List OAuth grants with filtering options.

        Args:
            ecosystem_id: Filter by ecosystem (optional, uses context if not provided)
            agent_id: Filter by specific agent
            provider: Filter by OAuth provider (github, google, slack, etc.)
            status: Filter by status (active, expired, revoked)

        Returns:
            List of OAuth grants matching criteria
        """
        from modules.models import (
            MCPServerOAuthConnection, MCPServerInstance, MCPServerDefinition,
            MCPOAuthProvider, ConnectedAccount, AgentExternalAccount, Agent
        )
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            grants = []

            # Query MCP server OAuth connections
            mcp_query = db.query(MCPServerOAuthConnection).join(
                MCPServerInstance
            ).join(MCPServerDefinition)

            if ecosystem_id:
                mcp_query = mcp_query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)

            mcp_connections = mcp_query.all()

            for conn in mcp_connections:
                instance = conn.server_instance
                definition = instance.definition if instance else None
                oauth_provider = definition.oauth_provider if definition else None

                # Filter by provider if specified
                if provider and oauth_provider and oauth_provider.name != provider:
                    continue

                grants.append({
                    "grant_type": "mcp_server",
                    "grant_id": conn.id,
                    "ecosystem_id": instance.ecosystem_id if instance else None,
                    "server_name": definition.name if definition else None,
                    "provider": oauth_provider.name if oauth_provider else None,
                    "account_email": conn.account_email,
                    "scopes": conn.granted_scopes,
                    "status": instance.oauth_status if instance else None,
                    "connected_at": conn.connected_at.isoformat() if conn.connected_at else None,
                    "last_used": conn.last_token_refresh.isoformat() if conn.last_token_refresh else None,
                })

            # Query agent OAuth connections
            agent_query = db.query(AgentExternalAccount).join(ConnectedAccount).join(Agent)

            if ecosystem_id:
                agent_query = agent_query.filter(Agent.ecosystem_id == ecosystem_id)
            if agent_id:
                agent_query = agent_query.filter(AgentExternalAccount.agent_id == agent_id)

            agent_connections = agent_query.all()

            for binding in agent_connections:
                connected = binding.connected_account
                if not connected:
                    continue

                # Filter by provider if specified
                if provider and connected.provider_type != provider:
                    continue

                grants.append({
                    "grant_type": "agent_account",
                    "grant_id": binding.id,
                    "ecosystem_id": connected.ecosystem_id,
                    "agent_id": binding.agent_id,
                    "agent_name": binding.agent.name if binding.agent else None,
                    "provider": connected.provider_type,
                    "account_email": connected.account_email,
                    "relationship_type": binding.relationship_type,
                    "is_primary": binding.is_primary,
                    "status": "active" if binding.enabled else "disabled",
                    "connected_at": connected.created_at.isoformat() if connected.created_at else None,
                })

            return {
                "success": True,
                "grants": grants,
                "total": len(grants),
                "filters": {
                    "ecosystem_id": ecosystem_id,
                    "agent_id": agent_id,
                    "provider": provider,
                    "status": status,
                }
            }

        except Exception as e:
            logger.error(f"Error listing OAuth grants: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_token_usage_stats(
        self,
        ecosystem_id: int,
        time_range_hours: int = 24,
        group_by: str = "agent"
    ) -> Dict[str, Any]:
        """
        Get OAuth token usage statistics.

        Args:
            ecosystem_id: Ecosystem to analyze
            time_range_hours: Time range in hours (default 24)
            group_by: Grouping - "agent", "provider", or "tool"

        Returns:
            Token usage statistics
        """
        from modules.models import LogEntry
        from modules.database import SessionLocal
        from datetime import datetime, timezone, timedelta
        from collections import defaultdict

        db = SessionLocal()
        try:
            # Query OAuth audit events
            start_time = datetime.now(timezone.utc) - timedelta(hours=time_range_hours)

            events = db.query(LogEntry).filter(
                LogEntry.logger == "security_audit",
                LogEntry.ecosystem_id == ecosystem_id,
                LogEntry.timestamp >= start_time,
            ).all()

            # Filter for OAuth events
            oauth_events = []
            for event in events:
                if event.context and event.context.get("event_type", "").startswith("oauth."):
                    oauth_events.append(event)

            # Group statistics
            stats = defaultdict(lambda: {"count": 0, "events": []})

            for event in oauth_events:
                context = event.context or {}
                event_type = context.get("event_type", "unknown")
                details = context.get("details", {})

                if group_by == "agent":
                    key = details.get("agent_id") or context.get("resource", {}).get("id") or "unknown"
                elif group_by == "provider":
                    key = details.get("provider") or "unknown"
                elif group_by == "tool":
                    key = details.get("tool_name") or "unknown"
                else:
                    key = "all"

                stats[key]["count"] += 1
                stats[key]["events"].append({
                    "type": event_type,
                    "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                })

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "time_range_hours": time_range_hours,
                "group_by": group_by,
                "total_events": len(oauth_events),
                "stats": dict(stats),
            }

        except Exception as e:
            logger.error(f"Error getting token usage stats: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_oauth_audit_log(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 100
    ) -> Dict[str, Any]:
        """
        Retrieve OAuth audit log entries.

        Args:
            ecosystem_id: Ecosystem to query
            agent_id: Optional filter by agent
            event_types: Optional list of event types to filter
            limit: Maximum number of entries to return

        Returns:
            List of OAuth audit events
        """
        from modules.security.audit_service import SecurityAudit, SecurityEventCategory
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            # Default OAuth event types if not specified
            if not event_types:
                event_types = [
                    "oauth.token.retrieved",
                    "oauth.token.injected",
                    "oauth.scope.restricted",
                    "oauth.token.suspicious_access",
                    "oauth.token.refresh",
                    "oauth.token.revoked",
                    "oauth.grant.created",
                    "oauth.grant.revoked",
                    "oauth.token.leak_detected",
                ]

            events = SecurityAudit.query(
                db=db,
                event_types=event_types,
                ecosystem_id=ecosystem_id,
                user_id=agent_id,  # Note: audit uses user_id for filtering
                limit=limit,
            )

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
                "events": events,
                "total": len(events),
            }

        except Exception as e:
            logger.error(f"Error getting OAuth audit log: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def revoke_oauth_grant(
        self,
        grant_id: int,
        grant_type: str,
        reason: str,
        notify_user: bool = True
    ) -> Dict[str, Any]:
        """
        Revoke an OAuth grant.

        Args:
            grant_id: ID of the grant to revoke
            grant_type: Type of grant (mcp_server or agent_account)
            reason: Reason for revocation
            notify_user: Whether to notify affected users

        Returns:
            Revocation status
        """
        from modules.models import (
            MCPServerOAuthConnection, MCPServerInstance,
            AgentExternalAccount, ConnectedAccount
        )
        from modules.database import SessionLocal
        from modules.security.audit_service import SecurityAudit, SecurityEventType

        db = SessionLocal()
        try:
            if grant_type == "mcp_server":
                # Revoke MCP server OAuth connection
                connection = db.query(MCPServerOAuthConnection).filter(
                    MCPServerOAuthConnection.id == grant_id
                ).first()

                if not connection:
                    return {"error": f"MCP OAuth connection {grant_id} not found"}

                instance = connection.server_instance
                if instance:
                    instance.oauth_status = "revoked"

                db.delete(connection)
                db.commit()

                # Audit the revocation
                SecurityAudit.log_sync(
                    event_type=SecurityEventType.OAUTH_GRANT_REVOKED,
                    db=db,
                    ecosystem_id=instance.ecosystem_id if instance else None,
                    resource_type="mcp_oauth_connection",
                    resource_id=grant_id,
                    details={
                        "grant_type": grant_type,
                        "reason": reason,
                        "notified": notify_user,
                    }
                )

                return {
                    "success": True,
                    "message": f"MCP OAuth connection {grant_id} revoked",
                    "reason": reason,
                }

            elif grant_type == "agent_account":
                # Disable agent external account binding
                binding = db.query(AgentExternalAccount).filter(
                    AgentExternalAccount.id == grant_id
                ).first()

                if not binding:
                    return {"error": f"Agent account binding {grant_id} not found"}

                binding.enabled = False
                db.commit()

                # Audit the revocation
                ecosystem_id = binding.connected_account.ecosystem_id if binding.connected_account else None
                SecurityAudit.log_sync(
                    event_type=SecurityEventType.OAUTH_GRANT_REVOKED,
                    db=db,
                    ecosystem_id=ecosystem_id,
                    resource_type="agent_external_account",
                    resource_id=grant_id,
                    details={
                        "grant_type": grant_type,
                        "agent_id": binding.agent_id,
                        "reason": reason,
                        "notified": notify_user,
                    }
                )

                return {
                    "success": True,
                    "message": f"Agent account binding {grant_id} disabled",
                    "reason": reason,
                }

            else:
                return {"error": f"Unknown grant type: {grant_type}"}

        except Exception as e:
            logger.error(f"Error revoking OAuth grant: {e}")
            db.rollback()
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def restrict_agent_oauth(
        self,
        agent_id: int,
        restriction_type: str,
        duration_hours: Optional[int] = None,
        reason: str = "Security investigation"
    ) -> Dict[str, Any]:
        """
        Restrict an agent's OAuth access.

        Args:
            agent_id: Agent to restrict
            restriction_type: Type - "suspend" (temp), "readonly", "revoke_all"
            duration_hours: Duration for suspend (None = indefinite)
            reason: Reason for restriction

        Returns:
            Restriction status
        """
        from modules.models import Agent, AgentExternalAccount
        from modules.database import SessionLocal
        from modules.security.audit_service import SecurityAudit, SecurityEventType
        from datetime import datetime, timezone, timedelta

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"error": f"Agent {agent_id} not found"}

            affected_accounts = 0

            if restriction_type == "revoke_all":
                # Disable all OAuth bindings
                bindings = db.query(AgentExternalAccount).filter(
                    AgentExternalAccount.agent_id == agent_id,
                    AgentExternalAccount.enabled == True
                ).all()

                for binding in bindings:
                    binding.enabled = False
                    affected_accounts += 1

            elif restriction_type == "suspend":
                # Store restriction in agent settings
                if not agent.settings:
                    agent.settings = {}
                agent.settings["oauth_suspended"] = True
                if duration_hours:
                    agent.settings["oauth_suspended_until"] = (
                        datetime.now(timezone.utc) + timedelta(hours=duration_hours)
                    ).isoformat()
                agent.settings["oauth_suspension_reason"] = reason

            elif restriction_type == "readonly":
                # Mark agent as readonly for OAuth
                if not agent.settings:
                    agent.settings = {}
                agent.settings["oauth_readonly"] = True
                agent.settings["oauth_readonly_reason"] = reason

            else:
                return {"error": f"Unknown restriction type: {restriction_type}"}

            db.commit()

            # Audit the restriction
            SecurityAudit.log_sync(
                event_type=SecurityEventType.OAUTH_TOKEN_SUSPICIOUS_ACCESS,
                db=db,
                ecosystem_id=agent.ecosystem_id,
                resource_type="agent",
                resource_id=agent_id,
                details={
                    "action": "restrict_oauth",
                    "restriction_type": restriction_type,
                    "duration_hours": duration_hours,
                    "reason": reason,
                    "affected_accounts": affected_accounts,
                }
            )

            return {
                "success": True,
                "agent_id": agent_id,
                "agent_name": agent.name,
                "restriction_type": restriction_type,
                "duration_hours": duration_hours,
                "affected_accounts": affected_accounts,
                "reason": reason,
            }

        except Exception as e:
            logger.error(f"Error restricting agent OAuth: {e}")
            db.rollback()
            return {"error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="remote_dom_demo",
        title="Remote-DOM UI demo",
        description=(
            "Return a small remote-DOM UI resource that the client renders "
            "as native MUI components (button, text, card, chip). Proof-of-"
            "concept for the application/vnd.mcp-ui.remote-dom content type."
        ),
        read_only=True,
        idempotent=True,
    )
    async def _mcp_remote_dom_demo(
        self,
        title: str = "Remote-DOM UI resource",
        **_kwargs: Any,
    ) -> Dict[str, Any]:
        """
        Emit an inline Remote-DOM UI resource.

        The tool result carries the UI at ``_meta.ui.content.script`` with a
        matching MIME type. The frontend's UIResourceRenderer picks this up
        and hands it to @mcp-ui/client, which spins up a Worker-in-iframe
        sandbox, runs the script, and replays the resulting tree as MUI
        components via the LaborForge component library.

        The ``script`` body uses plain DOM APIs against ``root`` (injected
        by the remote-dom polyfill). Only the tag names and attributes we
        allow in the MUI library will render; anything else is silently
        dropped by the receiver.
        """
        # Intentionally static — demo only. Everything inside the script
        # string runs in the sandboxed Worker, not on the server.
        script = """
const stack = document.createElement('ui-stack');
stack.setAttribute('direction', 'column');
stack.setAttribute('spacing', '1.5');

const card = document.createElement('ui-card');
card.setAttribute('title', 'LaborForge Remote-DOM demo');

const inner = document.createElement('ui-stack');
inner.setAttribute('direction', 'column');
inner.setAttribute('spacing', '1');

const hello = document.createElement('ui-text');
hello.setAttribute('variant', 'subtitle1');
hello.setAttribute('content', 'Hello from a sandboxed remote-DOM Worker \\u2014 rendered as MUI.');
inner.appendChild(hello);

const chips = document.createElement('ui-stack');
chips.setAttribute('direction', 'row');
chips.setAttribute('spacing', '0.5');
['mcp-ui', 'remote-dom', 'mui'].forEach(function (label, i) {
  const c = document.createElement('ui-chip');
  c.setAttribute('label', label);
  c.setAttribute('color', i === 0 ? 'primary' : i === 1 ? 'info' : 'default');
  chips.appendChild(c);
});
inner.appendChild(chips);

const alert = document.createElement('ui-alert');
alert.setAttribute('severity', 'success');
alert.setAttribute('title', 'It works');
alert.setAttribute('message', 'The tag names in this tree are mapped to MUI components on the host. The host theme applies automatically.');
inner.appendChild(alert);

card.appendChild(inner);
stack.appendChild(card);

const btn = document.createElement('ui-button');
btn.setAttribute('label', 'Acknowledge');
btn.setAttribute('variant', 'outlined');
btn.setAttribute('color', 'primary');
btn.addEventListener('press', function () {
  // Actions bubble up to the host via the onUIAction handler.
  if (typeof notify === 'function') {
    notify('User pressed Acknowledge');
  }
});
stack.appendChild(btn);

root.appendChild(stack);
""".strip()

        return {
            "status": "success",
            "title": title,
            "description": (
                "Demo UI resource emitted inline. See _meta.ui.content for "
                "the script body."
            ),
            "_meta": {
                "ui": {
                    "resourceUri": "ui://admin/remote-dom-demo",
                    "content": {
                        "mimeType": (
                            "application/vnd.mcp-ui.remote-dom+javascript; "
                            "framework=react"
                        ),
                        "framework": "react",
                        "script": script,
                    },
                }
            },
        }


def create_admin_server(config: Optional[Dict[str, Any]] = None) -> AdminServer:
    """
    Factory function to create an AdminServer instance.

    Args:
        config: Optional server configuration

    Returns:
        Configured AdminServer instance
    """
    return AdminServer(config)
