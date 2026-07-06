"""
YAML Schema Definitions for LaborForge Import System

Defines the structure and validation rules for YAML-based configuration files.
"""

from typing import Dict, Any, List
from dataclasses import dataclass
from enum import Enum

class ValidationLevel(Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

@dataclass
class ValidationResult:
    is_valid: bool
    errors: List[str]
    warnings: List[str]
    info: List[str]

class SchemaDefinitions:
    """Schema definitions for all YAML configuration types."""
    
    @staticmethod
    def get_ecosystem_schema() -> Dict[str, Any]:
        """Get ecosystem YAML schema."""
        return {
            "required_fields": [
                "name",
                "slug", 
                "description",
                "ecosystem_prompt",
                "is_active",
                "primary_agent_name"
            ],
            "optional_fields": [
                "logo_url",
                "website_url", 
                "contact_email",
                "settings",
                "default_embedding_model",
                "default_chunk_size",
                "default_chunk_overlap",
                "default_vector_collection",
                "visibility",
                "visibility_config",
                "interaction_config",
                "discoverable",
                "indexable",
                "verified",
                "featured",
                "fork_enabled",
                "attribution_required",
                "commercial_use_allowed",
                "tags",
                "categories"
            ],
            "validation_rules": {
                "slug": "^[a-z0-9-]+$",  # lowercase, hyphens, numbers only
                "is_active": "boolean",
                "settings": "json_object",
                "default_chunk_size": "positive_integer",
                "default_chunk_overlap": "positive_integer",
                "visibility": "ecosystem_visibility",
                "visibility_config": "json_object",
                "interaction_config": "json_object",
                "tags": "list_of_strings",
                "categories": "list_of_strings"
            },
            "field_types": {
                "name": "string",
                "slug": "string", 
                "description": "string",
                "system_prompt": "string",
                "ecosystem_prompt": "string",
                "logo_url": "string",
                "website_url": "string",
                "contact_email": "string",
                "settings": "object",
                "is_active": "boolean",
                "primary_agent_name": "string",
                "default_embedding_model": "string",
                "default_chunk_size": "integer",
                "default_chunk_overlap": "integer",
                "default_vector_collection": "string",
                "visibility": "string",
                "visibility_config": "object",
                "interaction_config": "object",
                "discoverable": "boolean",
                "indexable": "boolean",
                "verified": "boolean",
                "featured": "boolean",
                "fork_enabled": "boolean",
                "attribution_required": "boolean",
                "commercial_use_allowed": "boolean",
                "tags": "list",
                "categories": "list"
            }
        }
    
    @staticmethod
    def get_agent_schema() -> Dict[str, Any]:
        """Get agent YAML schema."""
        return {
            "required_fields": [
                "name",
                "persona",
                "instructions", 
                "capabilities",
                "enabled"
            ],
            "optional_fields": [
                "slug",
                "model",
                "provider",
                "tools",
                "confidence",
                "memory_scope",
                "is_platform_agent",
                "response_format",
                "tool_prompt_template",
                "tool_usage_analytics",
                "visibility",
                "visibility_config",
                "interaction_config",
                "chat_enabled",
                "chat_rate_limit",
                "fork_enabled",
                "embed_enabled",
                "public_description",
                "tags"
            ],
            "validation_rules": {
                "confidence": "float_0_to_1",
                "enabled": "boolean",
                "is_platform_agent": "boolean",
                "capabilities": "list_of_strings",
                "tools": "list_of_strings",
                "memory_scope": "valid_memory_scope",
                "visibility": "agent_visibility",
                "visibility_config": "json_object",
                "interaction_config": "json_object",
                "chat_rate_limit": "json_object",
                "tags": "list_of_strings"
            },
            "field_types": {
                "name": "string",
                "slug": "string",
                "persona": "string",
                "instructions": "string",
                "model": "string",
                "provider": "string",
                "capabilities": "list",
                "tools": "list",
                "confidence": "float",
                "memory_scope": "string",
                "enabled": "boolean",
                "is_platform_agent": "boolean",
                "response_format": "string",
                "tool_prompt_template": "string",
                "tool_usage_analytics": "object",
                "visibility": "string",
                "visibility_config": "object",
                "interaction_config": "object",
                "chat_enabled": "boolean",
                "chat_rate_limit": "object",
                "fork_enabled": "boolean",
                "embed_enabled": "boolean",
                "public_description": "string",
                "tags": "list"
            },
            "valid_memory_scopes": ["all", "session", "conversation", "none"],
            "valid_providers": ["openai", "anthropic", "gemini", "huggingface", "openrouter", "ollama", "mistral"]
        }
    
    @staticmethod
    def get_user_schema() -> Dict[str, Any]:
        """Get user YAML schema."""
        return {
            "required_fields": [
                "email",
                "username",
                "role"
            ],
            "optional_fields": [
                "first_name",
                "last_name",
                "hashed_password",
                "is_active",
                "is_superuser",
                "bio",
                "timezone",
                "location",
                "website_url",
                "social_links",
                "avatar_url",
                "privacy_settings",
                "ap_federation_enabled",
                "ap_discoverable",
                "ap_indexable",
                "is_verified",
                "membership_role_slug",
                "org_role_assignments",
                "team_memberships",
            ],
            "validation_rules": {
                "email": "valid_email",
                "role": "valid_role",
                "is_active": "boolean",
                "is_superuser": "boolean",
                "social_links": "json_object",
                "privacy_settings": "json_object",
                "ap_federation_enabled": "boolean",
                "ap_discoverable": "boolean",
                "ap_indexable": "boolean",
                "is_verified": "boolean",
            },
            "field_types": {
                "email": "string",
                "username": "string",
                "first_name": "string",
                "last_name": "string",
                "hashed_password": "string",
                "is_active": "boolean",
                "is_superuser": "boolean",
                "role": "string",
                "bio": "string",
                "timezone": "string",
                "location": "string",
                "website_url": "string",
                "social_links": "object",
                "avatar_url": "string",
                "privacy_settings": "object",
                "ap_federation_enabled": "boolean",
                "ap_discoverable": "boolean",
                "ap_indexable": "boolean",
                "is_verified": "boolean",
                "membership_role_slug": "string",
                "org_role_assignments": "list",
                "team_memberships": "list",
            },
            "valid_roles": ["owner", "admin", "member", "viewer"]
        }
    
    @staticmethod
    def get_tool_config_schema() -> Dict[str, Any]:
        """Get tool configuration YAML schema."""
        return {
            "required_fields": [
                "tool_name",
                "is_enabled"
            ],
            "optional_fields": [
                "api_key",
                "api_keys",
                "config_data",
                "usage_limits",
                "when_to_use_prompt",
                "how_to_use_prompt",
                "system_prompt_addition"
            ],
            "validation_rules": {
                "is_enabled": "boolean",
                "config_data": "json_object",
                "usage_limits": "json_object"
            },
            "field_types": {
                "tool_name": "string",
                "is_enabled": "boolean",
                "api_key": "string",
                "api_keys": "object",
                "config_data": "object",
                "usage_limits": "object",
                "when_to_use_prompt": "string",
                "how_to_use_prompt": "string",
                "system_prompt_addition": "string"
            }
        }
    
    @staticmethod
    def get_system_tool_schema() -> Dict[str, Any]:
        """Get system tool YAML schema."""
        return {
            "required_fields": [
                "tool_name",
                "display_name",
                "description"
            ],
            "optional_fields": [
                "requires_api_key",
                "api_key_name",
                "default_when_to_use_prompt",
                "default_how_to_use_prompt",
                "default_system_prompt_addition",
                "config_data",
                "usage_limits"
            ],
            "validation_rules": {
                "requires_api_key": "boolean",
                "config_data": "json_object",
                "usage_limits": "json_object"
            },
            "field_types": {
                "tool_name": "string",
                "display_name": "string",
                "description": "string",
                "requires_api_key": "boolean",
                "api_key_name": "string",
                "default_when_to_use_prompt": "string",
                "default_how_to_use_prompt": "string",
                "default_system_prompt_addition": "string",
                "config_data": "object",
                "usage_limits": "object"
            }
        }

    @staticmethod
    def get_job_schema() -> Dict[str, Any]:
        """Get Jobs App Store job YAML schema (JobTemplate + initial release seed)."""
        return {
            "required_fields": [
                "slug",
                "display_name",
                "visibility",
                "assignability",
                "version",
            ],
            "optional_fields": [
                "description",
                "category",
                "owner_scope",  # "system" | "ecosystem"
                "mcp_requirements",
                "tool_policy",
                # Job scheduled work definitions (template-level defaults; stored in release manifest)
                "scheduled_tasks",
                "is_published",
                "seed_installs",      # list of ecosystem slugs
                "seed_assignments",   # list of {ecosystem_slug, agent_slug, stack_order, assignment_overrides}
                "install_config_overrides",
            ],
            "validation_rules": {
                "slug": "^[a-z0-9-]+$",
                "mcp_requirements": "json_object",
                "tool_policy": "json_object",
                "scheduled_tasks": "list_of_objects",
                "is_published": "boolean",
                "seed_installs": "list_of_strings",
                "install_config_overrides": "json_object",
            },
            "field_types": {
                "slug": "string",
                "display_name": "string",
                "description": "string",
                "category": "string",
                "visibility": "string",
                "assignability": "string",
                "owner_scope": "string",
                "version": "string",
                "mcp_requirements": "object",
                "tool_policy": "object",
                "scheduled_tasks": "list",
                "is_published": "boolean",
                "seed_installs": "list",
                "seed_assignments": "list",
                "install_config_overrides": "object",
            },
        }
    
    @staticmethod
    def get_all_schemas() -> Dict[str, Dict[str, Any]]:
        """Get all schema definitions."""
        return {
            "ecosystem": SchemaDefinitions.get_ecosystem_schema(),
            "agent": SchemaDefinitions.get_agent_schema(),
            "user": SchemaDefinitions.get_user_schema(),
            "tool_config": SchemaDefinitions.get_tool_config_schema(),
            "system_tool": SchemaDefinitions.get_system_tool_schema(),
            "job": SchemaDefinitions.get_job_schema(),
        } 