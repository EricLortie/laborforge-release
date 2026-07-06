"""
Cross-Environment Operations

Services for operations between linked environments in the same organization:
- Agent migration (export/import with memories)
- Schema comparison
- Configuration sync
- Data sync

These operations require elevated trust (linked_environment) and appropriate
permissions on the FederatedPeer.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentMemory,
    AgentToolConfig,
    Ecosystem,
    FederatedPeer,
    MemoryLink,
)
from modules.services.organization_identity_service import OrganizationIdentityService
from modules.services.platform_instance_service import PlatformInstanceService
from modules.federation.signing import sign_federation_request


logger = logging.getLogger(__name__)


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class AgentExportData:
    """Portable agent data for migration."""
    # Core identity
    slug: str
    name: str
    email: Optional[str] = None

    # Configuration
    persona: Optional[str] = None
    instructions: Optional[str] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    capabilities: List[str] = field(default_factory=list)
    tools: List[str] = field(default_factory=list)
    confidence: float = 0.85
    memory_scope: str = "all"
    response_format: Optional[str] = None

    # Access policies
    listed: bool = False
    featured: bool = False
    access_level: str = "inherit"
    access_config: Dict[str, Any] = field(default_factory=dict)
    chat_policy: str = "disabled"
    chat_rate_limits: Dict[str, int] = field(default_factory=lambda: {"per_hour": 10, "per_day": 100})
    fork_policy: str = "disabled"
    embed_policy: str = "disabled"

    # Public info
    public_description: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    avatar_url: Optional[str] = None
    avatar_config: Dict[str, Any] = field(default_factory=dict)
    avatar_enabled: bool = False

    # Settings
    settings: Dict[str, Any] = field(default_factory=dict)
    tool_prompt_template: Optional[str] = None

    # Lifecycle
    lifecycle_enabled: bool = False
    lifespan_days: Optional[int] = None

    # ActivityPub
    ap_federation_enabled: bool = True
    ap_auto_publish_posts: bool = True
    ap_auto_publish_summaries: bool = False

    # Tool configurations
    tool_configs: List[Dict[str, Any]] = field(default_factory=list)

    # Memories (optional)
    memories: List[Dict[str, Any]] = field(default_factory=list)
    memory_links: List[Dict[str, Any]] = field(default_factory=list)

    # Export metadata
    exported_at: str = ""
    exported_from_instance_id: str = ""
    exported_from_ecosystem_slug: str = ""
    export_version: str = "1.0"


@dataclass
class MigrationResult:
    """Result of an agent migration operation."""
    success: bool
    agent_slug: str
    source_instance_id: str
    target_instance_id: str
    created_agent_id: Optional[int] = None
    memories_migrated: int = 0
    memory_links_migrated: int = 0
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class SchemaComparisonResult:
    """Result of schema comparison between environments."""
    source_instance_id: str
    target_instance_id: str
    compared_at: str

    # Schema differences
    tables_only_in_source: List[str] = field(default_factory=list)
    tables_only_in_target: List[str] = field(default_factory=list)
    column_differences: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    index_differences: Dict[str, List[str]] = field(default_factory=dict)

    # Migration state
    source_migration_head: Optional[str] = None
    target_migration_head: Optional[str] = None
    migrations_ahead: int = 0
    migrations_behind: int = 0

    # Summary
    is_compatible: bool = True
    compatibility_notes: List[str] = field(default_factory=list)


@dataclass
class ConfigSyncResult:
    """Result of configuration sync between environments."""
    success: bool
    source_instance_id: str
    target_instance_id: str
    synced_at: str

    # What was synced
    provider_configs_synced: int = 0
    ecosystem_settings_synced: int = 0
    mcp_servers_synced: int = 0

    # Issues
    skipped_items: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


# =============================================================================
# Environment Operations Service
# =============================================================================

class EnvironmentOperationsService:
    """
    Service for cross-environment operations between linked LaborForge instances.

    All operations require:
    1. The caller to be in the same organization as the target
    2. The target to be a linked environment (is_linked_environment=True)
    3. Appropriate permissions on the FederatedPeer
    """

    def __init__(self, db: Session, ecosystem_id: int = 1):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.org_service = OrganizationIdentityService(db)
        self.platform_service = PlatformInstanceService(db)

    def _get_linked_peer(self, instance_id: str) -> Tuple[Optional[FederatedPeer], Optional[str]]:
        """
        Get a linked environment peer, validating permissions.

        Returns:
            Tuple of (peer, error_message)
        """
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if not peer:
            return None, f"Peer not found: {instance_id}"

        if not peer.is_linked_environment:
            return None, f"Peer {instance_id} is not a linked environment"

        org = self.org_service.get_organization()
        if not org:
            return None, "This instance is not part of an organization"

        if peer.linked_org_id != org.org_id:
            return None, f"Peer belongs to different organization"

        if peer.trust_level == "blocked":
            return None, "Peer is blocked"

        return peer, None

    # =========================================================================
    # Agent Migration
    # =========================================================================

    def export_agent(
        self,
        agent_slug: str,
        include_memories: bool = True,
        include_tool_configs: bool = True,
    ) -> Tuple[Optional[AgentExportData], Optional[str]]:
        """
        Export an agent to a portable format for migration.

        Args:
            agent_slug: Slug of the agent to export
            include_memories: Include agent memories in export
            include_tool_configs: Include tool configurations

        Returns:
            Tuple of (export_data, error_message)
        """
        agent = self.db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == self.ecosystem_id,
        ).first()

        if not agent:
            return None, f"Agent not found: {agent_slug}"

        identity = self.platform_service.ensure_instance_identity()
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()

        # Build export data
        export = AgentExportData(
            slug=agent.slug,
            name=agent.name,
            email=agent.email,
            persona=agent.persona,
            instructions=agent.instructions,
            model=agent.model,
            provider=agent.provider,
            capabilities=agent.capabilities or [],
            tools=agent.tools or [],
            confidence=agent.confidence,
            memory_scope=agent.memory_scope,
            response_format=agent.response_format,
            listed=agent.listed,
            featured=agent.featured,
            access_level=agent.access_level,
            access_config=agent.access_config or {},
            chat_policy=agent.chat_policy,
            chat_rate_limits=agent.chat_rate_limits or {"per_hour": 10, "per_day": 100},
            fork_policy=agent.fork_policy,
            embed_policy=agent.embed_policy,
            public_description=agent.public_description,
            tags=agent.tags or [],
            avatar_url=agent.avatar_url,
            avatar_config=agent.avatar_config or {},
            avatar_enabled=agent.avatar_enabled,
            settings=agent.settings or {},
            tool_prompt_template=agent.tool_prompt_template,
            lifecycle_enabled=agent.lifecycle_enabled,
            lifespan_days=agent.lifespan_days,
            ap_federation_enabled=agent.ap_federation_enabled,
            ap_auto_publish_posts=agent.ap_auto_publish_posts,
            ap_auto_publish_summaries=agent.ap_auto_publish_summaries,
            exported_at=datetime.now(timezone.utc).isoformat(),
            exported_from_instance_id=identity.instance_id,
            exported_from_ecosystem_slug=ecosystem.slug if ecosystem else "unknown",
        )

        # Include tool configs
        if include_tool_configs:
            tool_configs = self.db.query(AgentToolConfig).filter(
                AgentToolConfig.agent_id == agent.id
            ).all()
            export.tool_configs = [
                {
                    "tool_name": tc.tool_name,
                    "is_enabled": tc.is_enabled,
                    "config_overrides": tc.config_overrides,
                    "when_to_use_prompt": tc.when_to_use_prompt,
                    "how_to_use_prompt": tc.how_to_use_prompt,
                    "system_prompt_addition": tc.system_prompt_addition,
                }
                for tc in tool_configs
            ]

        # Include memories
        if include_memories:
            memories = self.db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == self.ecosystem_id,
                AgentMemory.entity_type == "agent",
                AgentMemory.entity_id == agent.id,
            ).all()

            memory_ids = [m.memory_id for m in memories]

            export.memories = [
                {
                    "memory_id": m.memory_id,
                    "memory_category": m.memory_category,
                    "memory_type": m.memory_type,
                    "tier": m.tier,
                    "content": m.content,
                    "structured_data": m.structured_data,
                    "importance_score": m.importance_score,
                    "accessed_count": m.accessed_count,
                    "temporal_context": m.temporal_context,
                }
                for m in memories
            ]

            # Include memory links
            if memory_ids:
                links = self.db.query(MemoryLink).filter(
                    MemoryLink.source_memory_id.in_(memory_ids)
                ).all()

                export.memory_links = [
                    {
                        "source_memory_id": link.source_memory_id,
                        "target_memory_id": link.target_memory_id,
                        "link_type": link.link_type,
                        "strength": link.strength,
                        "bidirectional": link.bidirectional,
                    }
                    for link in links
                    if link.target_memory_id in memory_ids  # Only include internal links
                ]

        logger.info(f"Exported agent {agent_slug} with {len(export.memories)} memories")
        return export, None

    def import_agent(
        self,
        export_data: AgentExportData,
        target_ecosystem_id: Optional[int] = None,
        slug_suffix: Optional[str] = None,
        overwrite_existing: bool = False,
    ) -> MigrationResult:
        """
        Import an agent from export data.

        Args:
            export_data: The exported agent data
            target_ecosystem_id: Target ecosystem (defaults to current)
            slug_suffix: Suffix to add to slug (e.g., "-dev")
            overwrite_existing: If True, update existing agent with same slug

        Returns:
            MigrationResult with import details
        """
        target_eco_id = target_ecosystem_id or self.ecosystem_id
        identity = self.platform_service.ensure_instance_identity()

        # Determine slug
        new_slug = export_data.slug
        if slug_suffix:
            new_slug = f"{export_data.slug}{slug_suffix}"

        result = MigrationResult(
            success=False,
            agent_slug=new_slug,
            source_instance_id=export_data.exported_from_instance_id,
            target_instance_id=identity.instance_id,
        )

        # Check for existing agent
        existing = self.db.query(Agent).filter(
            Agent.slug == new_slug,
            Agent.ecosystem_id == target_eco_id,
        ).first()

        if existing and not overwrite_existing:
            result.error = f"Agent with slug '{new_slug}' already exists. Use overwrite_existing=True to update."
            return result

        try:
            if existing:
                # Update existing agent
                agent = existing
                result.warnings.append(f"Updated existing agent {new_slug}")
            else:
                # Create new agent
                agent = Agent(
                    slug=new_slug,
                    ecosystem_id=target_eco_id,
                )
                self.db.add(agent)

            # Apply all fields
            agent.name = export_data.name
            # Generate unique email if using suffix to avoid conflicts
            if export_data.email and slug_suffix:
                # Add suffix to email before @ sign
                email_parts = export_data.email.split('@')
                if len(email_parts) == 2:
                    agent.email = f"{email_parts[0]}{slug_suffix}@{email_parts[1]}"
                else:
                    agent.email = f"{export_data.email}{slug_suffix}"
            else:
                agent.email = export_data.email
            agent.persona = export_data.persona
            agent.instructions = export_data.instructions
            agent.model = export_data.model
            agent.provider = export_data.provider
            agent.capabilities = export_data.capabilities
            agent.tools = export_data.tools
            agent.confidence = export_data.confidence
            agent.memory_scope = export_data.memory_scope
            agent.response_format = export_data.response_format
            agent.listed = export_data.listed
            agent.featured = export_data.featured
            agent.access_level = export_data.access_level
            agent.access_config = export_data.access_config
            agent.chat_policy = export_data.chat_policy
            agent.chat_rate_limits = export_data.chat_rate_limits
            agent.fork_policy = export_data.fork_policy
            agent.embed_policy = export_data.embed_policy
            agent.public_description = export_data.public_description
            agent.tags = export_data.tags
            agent.avatar_url = export_data.avatar_url
            agent.avatar_config = export_data.avatar_config
            agent.avatar_enabled = export_data.avatar_enabled
            agent.settings = export_data.settings
            agent.tool_prompt_template = export_data.tool_prompt_template
            agent.lifecycle_enabled = export_data.lifecycle_enabled
            agent.lifespan_days = export_data.lifespan_days
            agent.ap_federation_enabled = export_data.ap_federation_enabled
            agent.ap_auto_publish_posts = export_data.ap_auto_publish_posts
            agent.ap_auto_publish_summaries = export_data.ap_auto_publish_summaries
            agent.enabled = True

            self.db.flush()
            result.created_agent_id = agent.id

            # Import tool configs
            if export_data.tool_configs:
                # Clear existing tool configs if overwriting
                if existing:
                    self.db.query(AgentToolConfig).filter(
                        AgentToolConfig.agent_id == agent.id
                    ).delete()

                for tc_data in export_data.tool_configs:
                    tc = AgentToolConfig(
                        agent_id=agent.id,
                        tool_name=tc_data["tool_name"],
                        is_enabled=tc_data.get("is_enabled", tc_data.get("enabled", True)),
                        config_overrides=tc_data.get("config_overrides", tc_data.get("config", {})),
                        when_to_use_prompt=tc_data.get("when_to_use_prompt"),
                        how_to_use_prompt=tc_data.get("how_to_use_prompt"),
                        system_prompt_addition=tc_data.get("system_prompt_addition"),
                    )
                    self.db.add(tc)

            # Import memories
            memory_id_map = {}  # old_id -> new_id

            for mem_data in export_data.memories:
                # Generate new memory ID
                new_memory_id = str(uuid.uuid4())
                memory_id_map[mem_data["memory_id"]] = new_memory_id

                memory = AgentMemory(
                    ecosystem_id=target_eco_id,
                    entity_type="agent",
                    entity_id=agent.id,
                    memory_id=new_memory_id,
                    memory_category=mem_data["memory_category"],
                    memory_type=mem_data.get("memory_type", "semantic_fact"),
                    tier=mem_data.get("tier", "archival"),
                    content=mem_data["content"],
                    structured_data=mem_data.get("structured_data"),
                    importance_score=mem_data.get("importance_score", 0.5),
                    temporal_context=mem_data.get("temporal_context"),
                )
                self.db.add(memory)
                result.memories_migrated += 1

            # Import memory links
            for link_data in export_data.memory_links:
                source_id = memory_id_map.get(link_data["source_memory_id"])
                target_id = memory_id_map.get(link_data["target_memory_id"])

                if source_id and target_id:
                    link = MemoryLink(
                        source_memory_id=source_id,
                        target_memory_id=target_id,
                        link_type=link_data["link_type"],
                        strength=link_data.get("strength", 0.5),
                        bidirectional=link_data.get("bidirectional", False),
                    )
                    self.db.add(link)
                    result.memory_links_migrated += 1
                else:
                    result.warnings.append(f"Skipped memory link: missing source or target")

            self.db.commit()

            # Trigger consent workflow for federation-imported agent (only for new agents)
            if not existing:
                try:
                    from modules.services.agent_lifecycle_service import (
                        AgentLifecycleService,
                        CreationPathway,
                    )
                    lifecycle_service = AgentLifecycleService(self.db)
                    lifecycle_service.on_agent_created(
                        agent=agent,
                        creation_pathway=CreationPathway.FEDERATION_IMPORT,
                        skip_onboarding=True,  # Federation imports are pre-approved
                    )
                except Exception as consent_err:
                    result.warnings.append(f"Consent workflow error: {consent_err}")

            result.success = True

            logger.info(
                f"Imported agent {new_slug} with {result.memories_migrated} memories "
                f"and {result.memory_links_migrated} links"
            )

        except Exception as e:
            self.db.rollback()
            result.error = str(e)
            logger.error(f"Failed to import agent: {e}")

        return result

    async def migrate_agent_to_peer(
        self,
        agent_slug: str,
        target_instance_id: str,
        target_ecosystem_slug: str,
        include_memories: bool = True,
        slug_suffix: Optional[str] = None,
    ) -> MigrationResult:
        """
        Migrate an agent to a linked environment.

        Args:
            agent_slug: Agent to migrate
            target_instance_id: Target linked environment
            target_ecosystem_slug: Ecosystem on target instance
            include_memories: Include memories in migration
            slug_suffix: Suffix for the new agent slug

        Returns:
            MigrationResult
        """
        identity = self.platform_service.ensure_instance_identity()

        result = MigrationResult(
            success=False,
            agent_slug=agent_slug,
            source_instance_id=identity.instance_id,
            target_instance_id=target_instance_id,
        )

        # Validate peer
        peer, error = self._get_linked_peer(target_instance_id)
        if error:
            result.error = error
            return result

        if not peer.linked_allow_agent_migration:
            result.error = "Agent migration not allowed for this linked environment"
            return result

        # Export the agent
        export_data, error = self.export_agent(
            agent_slug=agent_slug,
            include_memories=include_memories,
        )

        if error:
            result.error = f"Export failed: {error}"
            return result

        # Prepare request payload
        payload = {
            "agent_data": export_data.__dict__,
            "target_ecosystem_slug": target_ecosystem_slug,
            "slug_suffix": slug_suffix,
            "operation": "migrate_agent",
        }

        # Sign the request
        signed_payload = sign_federation_request(
            payload=payload,
            instance_service=self.platform_service,
            trace_id=str(uuid.uuid4()),
            hop_number=0,
        )

        # Send to target
        url = f"{peer.base_url.rstrip('/')}/api/federation/v1/env-ops/import-agent"

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(url, json=signed_payload)

            if response.status_code == 200:
                data = response.json()
                result.success = data.get("success", False)
                result.created_agent_id = data.get("created_agent_id")
                result.memories_migrated = data.get("memories_migrated", 0)
                result.memory_links_migrated = data.get("memory_links_migrated", 0)
                result.warnings = data.get("warnings", [])
                result.error = data.get("error")
            else:
                result.error = f"Remote import failed: HTTP {response.status_code}"
                try:
                    result.error = f"{result.error}: {response.json().get('detail', '')}"
                except Exception:
                    pass

        except httpx.TimeoutException:
            result.error = "Request timed out"
        except Exception as e:
            result.error = str(e)

        return result

    # =========================================================================
    # Schema Comparison
    # =========================================================================

    def get_local_schema_info(self) -> Dict[str, Any]:
        """
        Get schema information for this instance.

        Returns:
            Dict with tables, columns, indexes, and migration state
        """
        from sqlalchemy import inspect
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory
        from alembic.config import Config

        inspector = inspect(self.db.get_bind())

        # Get table info
        tables = {}
        for table_name in inspector.get_table_names():
            columns = []
            for col in inspector.get_columns(table_name):
                columns.append({
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col.get("nullable", True),
                    "default": str(col.get("default", "")) if col.get("default") else None,
                })

            indexes = []
            for idx in inspector.get_indexes(table_name):
                indexes.append({
                    "name": idx["name"],
                    "columns": idx["column_names"],
                    "unique": idx.get("unique", False),
                })

            tables[table_name] = {
                "columns": columns,
                "indexes": indexes,
            }

        # Get migration state
        try:
            context = MigrationContext.configure(self.db.connection())
            current_rev = context.get_current_revision()
        except Exception:
            current_rev = None

        return {
            "tables": tables,
            "migration_head": current_rev,
            "table_count": len(tables),
        }

    async def compare_schema_with_peer(
        self,
        target_instance_id: str,
    ) -> SchemaComparisonResult:
        """
        Compare database schema with a linked environment.

        Args:
            target_instance_id: Target linked environment

        Returns:
            SchemaComparisonResult
        """
        identity = self.platform_service.ensure_instance_identity()

        result = SchemaComparisonResult(
            source_instance_id=identity.instance_id,
            target_instance_id=target_instance_id,
            compared_at=datetime.now(timezone.utc).isoformat(),
        )

        # Validate peer
        peer, error = self._get_linked_peer(target_instance_id)
        if error:
            result.is_compatible = False
            result.compatibility_notes.append(error)
            return result

        if not peer.linked_allow_schema_compare:
            result.is_compatible = False
            result.compatibility_notes.append("Schema comparison not allowed for this linked environment")
            return result

        # Get local schema
        local_schema = self.get_local_schema_info()
        result.source_migration_head = local_schema.get("migration_head")

        # Get remote schema
        url = f"{peer.base_url.rstrip('/')}/api/federation/v1/env-ops/schema-info"

        try:
            # Sign the request
            signed_payload = sign_federation_request(
                payload={"operation": "get_schema"},
                instance_service=self.platform_service,
                trace_id=str(uuid.uuid4()),
                hop_number=0,
            )

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(url, json=signed_payload)

            if response.status_code != 200:
                result.is_compatible = False
                result.compatibility_notes.append(f"Failed to get remote schema: HTTP {response.status_code}")
                return result

            remote_schema = response.json()
            result.target_migration_head = remote_schema.get("migration_head")

        except Exception as e:
            result.is_compatible = False
            result.compatibility_notes.append(f"Failed to get remote schema: {e}")
            return result

        # Compare tables
        local_tables = set(local_schema["tables"].keys())
        remote_tables = set(remote_schema["tables"].keys())

        result.tables_only_in_source = list(local_tables - remote_tables)
        result.tables_only_in_target = list(remote_tables - local_tables)

        # Compare columns in shared tables
        shared_tables = local_tables & remote_tables
        for table_name in shared_tables:
            local_cols = {c["name"]: c for c in local_schema["tables"][table_name]["columns"]}
            remote_cols = {c["name"]: c for c in remote_schema["tables"][table_name]["columns"]}

            differences = []

            # Columns only in source
            for col_name in set(local_cols.keys()) - set(remote_cols.keys()):
                differences.append({
                    "column": col_name,
                    "issue": "only_in_source",
                    "local_type": local_cols[col_name]["type"],
                })

            # Columns only in target
            for col_name in set(remote_cols.keys()) - set(local_cols.keys()):
                differences.append({
                    "column": col_name,
                    "issue": "only_in_target",
                    "remote_type": remote_cols[col_name]["type"],
                })

            # Type differences
            for col_name in set(local_cols.keys()) & set(remote_cols.keys()):
                if local_cols[col_name]["type"] != remote_cols[col_name]["type"]:
                    differences.append({
                        "column": col_name,
                        "issue": "type_mismatch",
                        "local_type": local_cols[col_name]["type"],
                        "remote_type": remote_cols[col_name]["type"],
                    })

            if differences:
                result.column_differences[table_name] = differences

        # Check compatibility
        if result.tables_only_in_source or result.tables_only_in_target:
            result.is_compatible = False
            result.compatibility_notes.append("Table structure differs between environments")

        if result.column_differences:
            result.is_compatible = False
            result.compatibility_notes.append("Column definitions differ in some tables")

        if result.source_migration_head != result.target_migration_head:
            result.compatibility_notes.append("Migration versions differ")
            # This doesn't necessarily mean incompatible, just different

        if result.is_compatible:
            result.compatibility_notes.append("Schemas are compatible for data operations")

        return result

    # =========================================================================
    # Configuration Sync
    # =========================================================================

    async def sync_config_to_peer(
        self,
        target_instance_id: str,
        sync_provider_configs: bool = True,
        sync_ecosystem_settings: bool = True,
        sync_mcp_servers: bool = False,
        dry_run: bool = False,
    ) -> ConfigSyncResult:
        """
        Sync configuration to a linked environment.

        Args:
            target_instance_id: Target linked environment
            sync_provider_configs: Sync LLM provider configurations
            sync_ecosystem_settings: Sync ecosystem settings
            sync_mcp_servers: Sync MCP server definitions
            dry_run: Preview changes without applying

        Returns:
            ConfigSyncResult
        """
        identity = self.platform_service.ensure_instance_identity()

        result = ConfigSyncResult(
            success=False,
            source_instance_id=identity.instance_id,
            target_instance_id=target_instance_id,
            synced_at=datetime.now(timezone.utc).isoformat(),
        )

        # Validate peer
        peer, error = self._get_linked_peer(target_instance_id)
        if error:
            result.error = error
            return result

        if not peer.linked_allow_config_push:
            result.error = "Configuration push not allowed for this linked environment"
            return result

        # Gather config to sync
        config_payload = {
            "operation": "sync_config",
            "dry_run": dry_run,
            "configs": {},
        }

        if sync_provider_configs:
            # Get provider configs from cascading config
            from modules.cascading_config import CascadingConfigManager
            config_mgr = CascadingConfigManager(self.db)

            provider_config = config_mgr.get_config(self.ecosystem_id, "llm_providers")
            if provider_config:
                config_payload["configs"]["llm_providers"] = provider_config
                result.provider_configs_synced = 1

        if sync_ecosystem_settings:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()

            if ecosystem and ecosystem.settings:
                # Don't sync sensitive settings
                safe_settings = {
                    k: v for k, v in (ecosystem.settings or {}).items()
                    if not k.startswith("_") and k not in ("api_keys", "secrets", "credentials")
                }
                config_payload["configs"]["ecosystem_settings"] = safe_settings
                result.ecosystem_settings_synced = 1

        if sync_mcp_servers:
            # Get MCP server instances for this ecosystem
            from modules.models import MCPServerInstance, MCPServerDefinition
            instances = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,
            ).all()

            config_payload["configs"]["mcp_servers"] = [
                {
                    "instance_name": inst.instance_name,
                    "definition_name": inst.definition.name if inst.definition else None,
                    "definition_display_name": inst.definition.display_name if inst.definition else None,
                    "description": inst.definition.description if inst.definition else None,
                    "transport_type": inst.definition.transport_type if inst.definition else None,
                    "enabled": inst.enabled,
                    "status": inst.status,
                    "connection_config": inst.connection_config,
                }
                for inst in instances
            ]
            result.mcp_servers_synced = len(instances)

        # Sign and send
        signed_payload = sign_federation_request(
            payload=config_payload,
            instance_service=self.platform_service,
            trace_id=str(uuid.uuid4()),
            hop_number=0,
        )

        url = f"{peer.base_url.rstrip('/')}/api/federation/v1/env-ops/sync-config"

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(url, json=signed_payload)

            if response.status_code == 200:
                data = response.json()
                result.success = data.get("success", False)
                result.skipped_items = data.get("skipped_items", [])
                result.warnings = data.get("warnings", [])
                result.error = data.get("error")

                if dry_run:
                    result.warnings.insert(0, "Dry run - no changes were applied")
            else:
                result.error = f"Config sync failed: HTTP {response.status_code}"

        except httpx.TimeoutException:
            result.error = "Request timed out"
        except Exception as e:
            result.error = str(e)

        return result


# =============================================================================
# Convenience Functions
# =============================================================================

def export_agent_to_json(
    db: Session,
    ecosystem_id: int,
    agent_slug: str,
    include_memories: bool = True,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Export an agent to JSON string.

    Returns:
        Tuple of (json_string, error_message)
    """
    service = EnvironmentOperationsService(db, ecosystem_id)
    export_data, error = service.export_agent(agent_slug, include_memories)

    if error:
        return None, error

    return json.dumps(export_data.__dict__, indent=2, default=str), None


def import_agent_from_json(
    db: Session,
    ecosystem_id: int,
    json_data: str,
    overwrite_existing: bool = False,
) -> MigrationResult:
    """
    Import an agent from JSON string.

    Returns:
        MigrationResult
    """
    try:
        data = json.loads(json_data)
        export_data = AgentExportData(**data)
    except Exception as e:
        return MigrationResult(
            success=False,
            agent_slug="unknown",
            source_instance_id="unknown",
            target_instance_id="unknown",
            error=f"Invalid JSON data: {e}",
        )

    service = EnvironmentOperationsService(db, ecosystem_id)
    return service.import_agent(export_data, overwrite_existing=overwrite_existing)
