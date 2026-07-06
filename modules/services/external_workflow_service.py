"""
External Workflow Service

Service layer for discovering, importing, and syncing workflows from external registries.
Mirrors the ExternalSkillService pattern for consistency.
"""
import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import LangGraphWorkflow, WorkflowSource
from modules.registries.workflow_base import BaseWorkflowRegistry
from modules.registries.workflow_types import (
    ExternalWorkflowContent,
    ExternalWorkflowMetadata,
    WorkflowRegistryConfig,
    WorkflowRegistrySearchResult,
    WorkflowImportResult,
    WorkflowSyncResult,
    SyncPolicy,
)
from modules.registries.types import RegistryHealthResult
from modules.workflows.compiler import get_node_registry

logger = logging.getLogger(__name__)


# Registry adapter mapping
WORKFLOW_REGISTRY_ADAPTERS = {
    "langgraph-hub": "modules.registries.adapters.langgraph_hub.LangGraphHubAdapter",
    # Future: "custom": "modules.registries.adapters.custom_workflow_registry.CustomWorkflowRegistry",
}


class ExternalWorkflowService:
    """
    Service for managing external workflow registries.

    Provides methods to:
    - Search external registries for workflows
    - Preview workflows before importing
    - Import workflows to local database
    - Sync imported workflows with source
    """

    def __init__(self, db: Session, ecosystem_id: int, user_id: Optional[int] = None):
        """
        Initialize the external workflow service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem to import workflows into
            user_id: User performing the operation (for audit)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self._registry_cache: Dict[str, BaseWorkflowRegistry] = {}

    def _get_registry(self, registry_slug: str) -> BaseWorkflowRegistry:
        """
        Get or create a registry adapter instance.

        Args:
            registry_slug: Registry identifier

        Returns:
            BaseWorkflowRegistry instance

        Raises:
            ValueError: If registry is not found or not configured
        """
        if registry_slug in self._registry_cache:
            return self._registry_cache[registry_slug]

        # Get registry configuration from database or config
        config = self._get_registry_config(registry_slug)
        if not config:
            raise ValueError(f"Registry '{registry_slug}' not found")

        # Get adapter class
        adapter_type = config.adapter_type
        if adapter_type not in WORKFLOW_REGISTRY_ADAPTERS:
            raise ValueError(f"Unknown adapter type: {adapter_type}")

        # Import and instantiate adapter
        adapter_path = WORKFLOW_REGISTRY_ADAPTERS[adapter_type]
        module_path, class_name = adapter_path.rsplit(".", 1)

        import importlib
        module = importlib.import_module(module_path)
        adapter_class = getattr(module, class_name)

        adapter = adapter_class(config)
        self._registry_cache[registry_slug] = adapter

        return adapter

    def _get_registry_config(self, registry_slug: str) -> Optional[WorkflowRegistryConfig]:
        """
        Get registry configuration.

        For now, returns hardcoded configs. In production, this would
        come from database or YAML configuration.
        """
        # Hardcoded registries for now
        registries = {
            "langgraph-hub": WorkflowRegistryConfig(
                slug="langgraph-hub",
                name="LangGraph Hub",
                adapter_type="langgraph-hub",
                base_url="https://api.github.com",
                is_system=True,
            ),
        }

        return registries.get(registry_slug)

    def list_registries(self) -> List[Dict[str, Any]]:
        """
        List available workflow registries.

        Returns:
            List of registry info dicts
        """
        registries = [
            {
                "slug": "langgraph-hub",
                "name": "LangGraph Hub",
                "description": "Official LangGraph templates from LangChain",
                "adapter_type": "langgraph-hub",
                "is_system": True,
            },
        ]
        return registries

    async def search_registry(
        self,
        registry_slug: str,
        query: str = "",
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> WorkflowRegistrySearchResult:
        """
        Search for workflows in an external registry.

        Args:
            registry_slug: Registry to search
            query: Search query
            category: Category filter
            tags: Tag filters
            capabilities: Capability filters
            limit: Max results
            offset: Pagination offset

        Returns:
            WorkflowRegistrySearchResult
        """
        registry = self._get_registry(registry_slug)
        return await registry.search(
            query=query,
            category=category,
            tags=tags,
            capabilities=capabilities,
            limit=limit,
            offset=offset,
        )

    async def preview_workflow(
        self,
        registry_slug: str,
        workflow_slug: str,
    ) -> Optional[ExternalWorkflowContent]:
        """
        Get full workflow content for preview before import.

        Args:
            registry_slug: Registry identifier
            workflow_slug: Workflow identifier in the registry

        Returns:
            ExternalWorkflowContent or None if not found
        """
        registry = self._get_registry(registry_slug)
        content = await registry.get_workflow(workflow_slug)

        if content:
            # Add checksum
            content.checksum = registry.compute_checksum(content)

            # Validate node compatibility
            available_nodes = list(get_node_registry().keys())
            missing = registry.validate_node_compatibility(content, available_nodes)
            if missing:
                logger.warning(
                    f"Workflow {workflow_slug} uses unsupported nodes: {missing}"
                )

        return content

    async def import_workflow(
        self,
        registry_slug: str,
        workflow_slug: str,
        new_name: Optional[str] = None,
        new_slug: Optional[str] = None,
        sync_policy: str = "manual",
    ) -> WorkflowImportResult:
        """
        Import a workflow from an external registry.

        Args:
            registry_slug: Registry identifier
            workflow_slug: Workflow identifier in the registry
            new_name: Override name for imported workflow
            new_slug: Override slug for imported workflow
            sync_policy: How to sync with source ("manual", "daily", "on_access")

        Returns:
            WorkflowImportResult
        """
        try:
            # Fetch workflow content
            content = await self.preview_workflow(registry_slug, workflow_slug)
            if not content:
                return WorkflowImportResult(
                    success=False,
                    error=f"Workflow '{workflow_slug}' not found in registry '{registry_slug}'",
                    registry_slug=registry_slug,
                    source_slug=workflow_slug,
                )

            # Validate node compatibility
            available_nodes = list(get_node_registry().keys())
            missing_nodes = []
            for node_type in content.required_node_types:
                if node_type not in available_nodes:
                    missing_nodes.append(node_type)

            warnings = []
            if missing_nodes:
                warnings.append(f"Missing node types: {missing_nodes}")

            # Determine final name and slug
            final_name = new_name or content.name
            base_slug = new_slug or content.slug

            # Ensure unique slug in ecosystem
            slug = base_slug
            counter = 1
            while self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == self.ecosystem_id,
                LangGraphWorkflow.slug == slug
            ).first():
                slug = f"{base_slug}-{counter}"
                counter += 1

            # Create workflow
            workflow = LangGraphWorkflow(
                ecosystem_id=self.ecosystem_id,
                name=final_name,
                slug=slug,
                description=content.description,
                reactflow_definition=content.reactflow_definition,
                langgraph_definition=content.langgraph_definition,
                input_schema=content.input_schema,
                output_schema=content.output_schema,
                workflow_category=content.category or "imported",
                is_active=True,
                is_public=False,
                is_system=False,
                tags=content.tags + ["imported", registry_slug],
                required_capabilities=content.required_capabilities,
                supported_providers=content.supported_providers,
                can_be_called_as_subworkflow=content.can_be_called_as_subworkflow,
                timeout_seconds=content.timeout_seconds,
                max_retries=content.max_retries,
                complexity_rating=content.complexity_rating,
                estimated_cost_per_run=content.estimated_cost_per_run,
                preview_image_url=content.preview_image_url,
                created_by_user_id=self.user_id,
            )

            self.db.add(workflow)
            self.db.flush()  # Get the ID

            # Create source tracking record
            source = WorkflowSource(
                workflow_id=workflow.id,
                registry_slug=registry_slug,
                source_slug=workflow_slug,
                source_version=content.version,
                source_checksum=content.checksum,
                sync_policy=sync_policy,
                last_synced_at=datetime.now(timezone.utc),
            )
            self.db.add(source)

            self.db.commit()
            self.db.refresh(workflow)

            logger.info(
                f"Imported workflow '{workflow_slug}' from {registry_slug} as '{slug}'",
                extra={
                    "workflow_id": workflow.id,
                    "registry_slug": registry_slug,
                    "source_slug": workflow_slug,
                    "ecosystem_id": self.ecosystem_id,
                }
            )

            return WorkflowImportResult(
                success=True,
                workflow_id=workflow.id,
                workflow_slug=workflow.slug,
                registry_slug=registry_slug,
                source_slug=workflow_slug,
                source_version=content.version,
                source_checksum=content.checksum,
                warnings=warnings,
                missing_node_types=missing_nodes,
            )

        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to import workflow: {e}", exc_info=True)
            return WorkflowImportResult(
                success=False,
                error=str(e),
                registry_slug=registry_slug,
                source_slug=workflow_slug,
            )

    async def sync_workflow(self, workflow_id: int) -> WorkflowSyncResult:
        """
        Sync an imported workflow with its source registry.

        Args:
            workflow_id: ID of the imported workflow

        Returns:
            WorkflowSyncResult
        """
        try:
            # Get workflow and source info
            workflow = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id,
                LangGraphWorkflow.ecosystem_id == self.ecosystem_id,
            ).first()

            if not workflow:
                return WorkflowSyncResult(
                    success=False,
                    workflow_id=workflow_id,
                    error="Workflow not found",
                )

            source = self.db.query(WorkflowSource).filter(
                WorkflowSource.workflow_id == workflow_id
            ).first()

            if not source:
                return WorkflowSyncResult(
                    success=False,
                    workflow_id=workflow_id,
                    error="Workflow was not imported from external registry",
                )

            # Fetch current content from registry
            content = await self.preview_workflow(source.registry_slug, source.source_slug)
            if not content:
                return WorkflowSyncResult(
                    success=False,
                    workflow_id=workflow_id,
                    error=f"Source workflow no longer available in {source.registry_slug}",
                )

            # Check if there are changes
            new_checksum = content.checksum
            if new_checksum == source.source_checksum:
                # No changes
                source.last_synced_at = datetime.now(timezone.utc)
                self.db.commit()

                return WorkflowSyncResult(
                    success=True,
                    workflow_id=workflow_id,
                    was_updated=False,
                    previous_checksum=source.source_checksum,
                    new_checksum=new_checksum,
                )

            # There are changes - update workflow
            changed_fields = []

            if workflow.reactflow_definition != content.reactflow_definition:
                workflow.reactflow_definition = content.reactflow_definition
                changed_fields.append("reactflow_definition")

            if workflow.langgraph_definition != content.langgraph_definition:
                workflow.langgraph_definition = content.langgraph_definition
                changed_fields.append("langgraph_definition")

            if workflow.input_schema != content.input_schema:
                workflow.input_schema = content.input_schema
                changed_fields.append("input_schema")

            if workflow.output_schema != content.output_schema:
                workflow.output_schema = content.output_schema
                changed_fields.append("output_schema")

            if workflow.required_capabilities != content.required_capabilities:
                workflow.required_capabilities = content.required_capabilities
                changed_fields.append("required_capabilities")

            # Update source tracking
            previous_version = source.source_version
            previous_checksum = source.source_checksum

            source.source_version = content.version
            source.source_checksum = new_checksum
            source.last_synced_at = datetime.now(timezone.utc)

            self.db.commit()

            logger.info(
                f"Synced workflow {workflow_id}: {len(changed_fields)} fields updated",
                extra={
                    "workflow_id": workflow_id,
                    "changed_fields": changed_fields,
                    "previous_version": previous_version,
                    "new_version": content.version,
                }
            )

            return WorkflowSyncResult(
                success=True,
                workflow_id=workflow_id,
                was_updated=True,
                previous_version=previous_version,
                new_version=content.version,
                previous_checksum=previous_checksum,
                new_checksum=new_checksum,
                changed_fields=changed_fields,
            )

        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to sync workflow: {e}", exc_info=True)
            return WorkflowSyncResult(
                success=False,
                workflow_id=workflow_id,
                error=str(e),
            )

    async def check_registry_health(self, registry_slug: str) -> RegistryHealthResult:
        """
        Check the health of a registry connection.

        Args:
            registry_slug: Registry to check

        Returns:
            RegistryHealthResult
        """
        registry = self._get_registry(registry_slug)
        return await registry.health_check()

    async def list_categories(self, registry_slug: str) -> List[str]:
        """
        List available categories in a registry.

        Args:
            registry_slug: Registry to query

        Returns:
            List of category names
        """
        registry = self._get_registry(registry_slug)
        return await registry.list_categories()

    async def close(self):
        """Close all registry connections."""
        for registry in self._registry_cache.values():
            if hasattr(registry, 'close'):
                await registry.close()
        self._registry_cache.clear()
