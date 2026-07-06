"""
Entity Management Service Layer

Unified service layer for agent/ecosystem CRUD operations that unifies
seeding, API, and MCP code paths. Enables incremental updates without
full database resets and exposes entity management through MCP tools.

Usage:
    from modules.services.entity_management import AgentService, EcosystemService, EntityResult

    # Agent operations
    agent_service = AgentService(db, ecosystem_id=123, user_id=1)
    result = agent_service.create(name="My Agent", persona="A helpful assistant")
    result = agent_service.update(agent_id=456, persona="Updated persona")
    result = agent_service.upsert_by_slug("my-agent", name="My Agent", update_mode="seed")

    # Ecosystem operations
    ecosystem_service = EcosystemService(db, user_id=1)
    result = ecosystem_service.create(name="My Ecosystem", slug="my-ecosystem")
    result = ecosystem_service.update(ecosystem_id=789, settings_patch={"feature_flags": {}})

    # Bulk operations
    from modules.services.entity_management import BulkOperationsService
    bulk_service = BulkOperationsService(db, user_id=1)
    result = bulk_service.bulk_update_agents({"model": "gpt-4"}, filter_ecosystem_id=1)

    # Template resolution
    from modules.services.entity_management import AgentTemplateResolver
    resolver = AgentTemplateResolver()
    resolved = resolver.resolve({"extends": "base_assistant", "name": "My Agent"})

    # Agent composition
    from modules.services.entity_management import AgentCompositionService
    comp_service = AgentCompositionService(db, ecosystem_id=1)
    result = comp_service.compose_agent("Full Agent", sources=[{"source": "agent1"}])
"""

from modules.services.entity_management.types import (
    CallerContext,
    build_caller_context,
    EntityResult,
    UpdateMode,
    MergeMode,
)
from modules.services.entity_management.settings_merge import (
    deep_merge_dicts,
    SETTINGS_TO_SYNC,
    TOP_LEVEL_TO_SETTINGS,
)
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.agent_service import AgentService
from modules.services.entity_management.ecosystem_service import EcosystemService
from modules.services.entity_management.job_service import JobService
from modules.services.entity_management.workflow_service import WorkflowService
from modules.services.entity_management.system_prompt_template_service import (
    SystemPromptTemplateService,
)
from modules.services.entity_management.operating_mode_service import (
    OperatingModeService,
)
from modules.services.entity_management.plugin_service import PluginService
from modules.services.entity_management.mcp_instance_service import (
    MCPInstanceService,
)
from modules.services.entity_management.social_room_service import SocialRoomService
from modules.services.entity_management.content_service import ContentService
from modules.services.entity_management.content_category_service import (
    ContentCategoryService,
)
from modules.services.entity_management.user_service import UserService
from modules.services.entity_management.bulk_operations import BulkOperationsService
from modules.services.entity_management.template_resolver import (
    AgentTemplateResolver,
    resolve_agent_template,
    TemplateResolutionError,
)
from modules.services.entity_management.composition_service import (
    AgentCompositionService,
    compose_agent_from_yaml,
    CompositionError,
)

__all__ = [
    # Result types
    "CallerContext",
    "build_caller_context",
    "EntityResult",
    "UpdateMode",
    "MergeMode",
    # Settings utilities
    "deep_merge_dicts",
    "SETTINGS_TO_SYNC",
    "TOP_LEVEL_TO_SETTINGS",
    # Core Services
    "BaseEntityService",
    "AgentService",
    "EcosystemService",
    "JobService",
    "WorkflowService",
    "SystemPromptTemplateService",
    "OperatingModeService",
    "PluginService",
    "MCPInstanceService",
    "SocialRoomService",
    "ContentService",
    "ContentCategoryService",
    "UserService",
    # Bulk Operations
    "BulkOperationsService",
    # Template Resolution
    "AgentTemplateResolver",
    "resolve_agent_template",
    "TemplateResolutionError",
    # Composition
    "AgentCompositionService",
    "compose_agent_from_yaml",
    "CompositionError",
]
