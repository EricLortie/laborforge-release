"""
YAML Ecosystem Exporter.

Exports ecosystem data as a legacy-shaped YAML archive for inspection,
backup, and manual migration assistance. This output is not the canonical
package install format.

Export structure mirrors imports/ecosystems/{slug}/:
  - ecosystem.yaml    (ecosystem config)
  - agents.yaml       (agents list)
  - users.yaml        (user memberships)
  - jobs.yaml         (job templates and assignments)
  - social_rooms.yaml (social room definitions)
  - content_categories.yaml (content categories)

Usage:
    from modules.export.yaml_ecosystem_export import YAMLEcosystemExporter

    exporter = YAMLEcosystemExporter(db, ecosystem_id)
    result = exporter.export()
    print(f"Exported to: {result.export_path}")
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

import yaml
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class YAMLExportProfile(str, Enum):
    """Export profile determines what data is included."""
    SEED_ONLY = "seed_only"      # Only seed data (ecosystem, agents, users, jobs)
    FULL = "full"                # Seed data + runtime data (conversations, memories)
    DATA = "data"                # Runtime data only (for delta exports)


@dataclass
class YAMLExportOptions:
    """Options for customizing YAML exports."""
    include_runtime: bool = True           # Include runtime data (conversations, etc.)
    include_documents: bool = True         # Include document content files
    include_secrets: bool = False          # Include secrets (encrypted values)
    include_memories: bool = True          # Include agent memories
    include_social: bool = True            # Include social posts/reactions
    include_analytics: bool = False        # Include analytics data
    redact_pii: bool = False              # Redact personally identifiable info
    max_conversations: Optional[int] = None  # Limit conversations (None = all)
    runtime_format: str = "jsonl"          # Format for runtime data: "jsonl" or "json"


@dataclass
class YAMLExportStatistics:
    """Statistics about the export."""
    ecosystems: int = 0
    agents: int = 0
    users: int = 0
    jobs: int = 0
    social_rooms: int = 0
    content_categories: int = 0
    conversations: int = 0
    messages: int = 0
    memories: int = 0
    social_posts: int = 0
    documents: int = 0
    files: int = 0
    total_size_bytes: int = 0


@dataclass
class YAMLExportResult:
    """Result of an export operation."""
    success: bool
    export_path: Optional[str] = None
    manifest_path: Optional[str] = None
    statistics: YAMLExportStatistics = field(default_factory=YAMLExportStatistics)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0


class YAMLEcosystemExporter:
    """
    Exports ecosystem data as a legacy-shaped YAML archive.

    Use this for backup/review or manual migration support, not as a drop-in
    package contract for the package-only import pipeline.
    """

    VERSION = "2.0"
    FORMAT = "laborforge-ecosystem-yaml-export"

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        output_dir: str = "logs/exports",
        profile: YAMLExportProfile = YAMLExportProfile.FULL,
        options: Optional[YAMLExportOptions] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.output_dir = Path(output_dir)
        self.profile = profile
        self.options = options or YAMLExportOptions()
        self.stats = YAMLExportStatistics()
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.checksums: Dict[str, str] = {}

    def export(self) -> YAMLExportResult:
        """Export the ecosystem to YAML format."""
        from modules.models import Ecosystem

        start_time = datetime.now(timezone.utc)

        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == self.ecosystem_id
        ).first()

        if not ecosystem:
            return YAMLExportResult(
                success=False,
                errors=[f"Ecosystem {self.ecosystem_id} not found"]
            )

        try:
            # Create export directory structure
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            export_name = f"export_{ecosystem.slug}_{timestamp}"
            export_path = self.output_dir / export_name
            seed_dir = export_path / "seed"
            runtime_dir = export_path / "runtime"

            export_path.mkdir(parents=True, exist_ok=True)
            seed_dir.mkdir(exist_ok=True)

            logger.info(f"Exporting ecosystem {ecosystem.slug} (ID: {self.ecosystem_id}) to {export_path}")

            # Export seed data (always)
            self._export_ecosystem_yaml(ecosystem, seed_dir)
            self._export_agents_yaml(ecosystem.id, seed_dir)
            self._export_users_yaml(ecosystem.id, seed_dir)
            self._export_jobs_yaml(ecosystem.id, seed_dir)
            self._export_social_rooms_yaml(ecosystem.id, seed_dir)
            self._export_content_categories_yaml(ecosystem.id, seed_dir)

            # Export runtime data if requested
            if self.options.include_runtime and self.profile != YAMLExportProfile.SEED_ONLY:
                runtime_dir.mkdir(exist_ok=True)
                # Runtime export handled by runtime_data_export module
                self._write_runtime_placeholder(runtime_dir)

            # Write manifest
            manifest = self._create_manifest(ecosystem, export_path)
            manifest_path = export_path / "manifest.yaml"
            self._write_yaml(manifest_path, manifest)

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(
                f"Export complete: {self.stats.agents} agents, "
                f"{self.stats.users} users, {self.stats.jobs} jobs"
            )

            return YAMLExportResult(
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
            return YAMLExportResult(
                success=False,
                errors=[str(e)] + self.errors,
                warnings=self.warnings,
            )

    def _export_ecosystem_yaml(self, ecosystem, output_dir: Path) -> None:
        """Export ecosystem.yaml in legacy archive shape."""
        self.stats.ecosystems = 1

        # Build ecosystem data in import format
        data = {
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": self._normalize_multiline(ecosystem.description),
            "system_prompt": self._normalize_multiline(ecosystem.system_prompt),
            "ecosystem_prompt": self._normalize_multiline(ecosystem.ecosystem_prompt),
            "logo_url": ecosystem.logo_url or "",
            "cover_photo_url": ecosystem.cover_photo_url or "",
            "website_url": ecosystem.website_url or "",
            "contact_email": self._maybe_redact(ecosystem.contact_email, "email"),
            "is_active": ecosystem.is_active,
        }

        # Primary agent reference
        if ecosystem.primary_agent_id:
            from modules.models import Agent
            primary_agent = self.db.query(Agent).filter(
                Agent.id == ecosystem.primary_agent_id
            ).first()
            if primary_agent:
                data["primary_agent_name"] = primary_agent.name

        # Model config
        if ecosystem.settings and ecosystem.settings.get("model_config"):
            data["model_config"] = ecosystem.settings["model_config"]

        # Voice config
        if ecosystem.settings and ecosystem.settings.get("voice_config"):
            data["voice_config"] = ecosystem.settings["voice_config"]

        # Settings (cleaned for export)
        if ecosystem.settings:
            clean_settings = self._clean_settings_for_export(ecosystem.settings)
            if clean_settings:
                data["settings"] = clean_settings

        # Access policy
        access_policy = {}
        if ecosystem.listed is not None:
            access_policy["listed"] = ecosystem.listed
        if ecosystem.indexable is not None:
            access_policy["indexable"] = ecosystem.indexable
        if ecosystem.featured is not None:
            access_policy["featured"] = ecosystem.featured
        if ecosystem.is_platform is not None:
            access_policy["is_platform"] = ecosystem.is_platform
        if ecosystem.access_level:
            access_policy["access_level"] = ecosystem.access_level
        if ecosystem.access_config:
            access_policy["access_config"] = ecosystem.access_config
        if ecosystem.interaction_policy:
            access_policy["interaction_policy"] = ecosystem.interaction_policy
        if ecosystem.rate_limits:
            access_policy["rate_limits"] = ecosystem.rate_limits
        if ecosystem.fork_policy:
            access_policy["fork_policy"] = ecosystem.fork_policy

        if access_policy:
            data["access_policy"] = access_policy

        # Default tools
        if ecosystem.default_tools:
            data["default_tools"] = ecosystem.default_tools
        if ecosystem.system_agent_default_tools:
            data["system_agent_default_tools"] = ecosystem.system_agent_default_tools

        # Chunk settings (may be in settings dict or as attribute)
        chunk_settings = getattr(ecosystem, 'chunk_settings', None)
        if chunk_settings:
            data["chunk_settings"] = chunk_settings
        elif ecosystem.settings and ecosystem.settings.get("chunking_config"):
            data["chunk_settings"] = ecosystem.settings["chunking_config"]

        # Resource management (may be in settings dict or as attribute)
        resource_management = getattr(ecosystem, 'resource_management', None)
        if resource_management:
            data["resource_management"] = resource_management
        elif ecosystem.settings and ecosystem.settings.get("resource_management"):
            data["resource_management"] = ecosystem.settings["resource_management"]

        # Memory config
        if ecosystem.settings and ecosystem.settings.get("memory"):
            data["memory"] = ecosystem.settings["memory"]

        self._write_yaml(output_dir / "ecosystem.yaml", data)

    def _export_agents_yaml(self, ecosystem_id: int, output_dir: Path) -> None:
        """Export agents.yaml in legacy archive shape."""
        from modules.models import Agent, AgentMemory

        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id
        ).order_by(Agent.created_at.asc()).all()

        self.stats.agents = len(agents)

        agents_data = []
        for agent in agents:
            agent_data = {
                "name": agent.name,
                "slug": agent.slug,
            }

            # Optional email
            if agent.email:
                agent_data["email"] = self._maybe_redact(agent.email, "email")

            # Persona and instructions (multiline text)
            if agent.persona:
                agent_data["persona"] = self._normalize_multiline(agent.persona)
            if agent.instructions:
                agent_data["instructions"] = self._normalize_multiline(agent.instructions)

            # Model config
            if agent.model:
                agent_data["model"] = agent.model
            if agent.provider:
                agent_data["provider"] = agent.provider

            # Tools and capabilities
            if getattr(agent, 'tools', None):
                agent_data["tools"] = agent.tools
            if getattr(agent, 'capabilities', None):
                agent_data["capabilities"] = agent.capabilities

            # Numeric settings
            confidence = getattr(agent, 'confidence', None)
            if confidence is not None:
                agent_data["confidence"] = confidence

            # Memory scope
            if getattr(agent, 'memory_scope', None):
                agent_data["memory_scope"] = agent.memory_scope

            # Boolean flags (use getattr with default to handle missing columns)
            enabled = getattr(agent, 'enabled', None)
            if enabled is not None:
                agent_data["enabled"] = enabled
            is_platform_agent = getattr(agent, 'is_platform_agent', None)
            if is_platform_agent is not None:
                agent_data["is_platform_agent"] = is_platform_agent
            listed = getattr(agent, 'listed', None)
            if listed is not None:
                agent_data["listed"] = listed
            featured = getattr(agent, 'featured', None)
            if featured is not None:
                agent_data["featured"] = featured

            # Avatar config
            if getattr(agent, 'avatar_config', None):
                agent_data["avatar_config"] = agent.avatar_config
            avatar_enabled = getattr(agent, 'avatar_enabled', None)
            if avatar_enabled is not None:
                agent_data["avatar_enabled"] = avatar_enabled

            # Response format
            if getattr(agent, 'response_format', None):
                agent_data["response_format"] = agent.response_format

            # Access policy
            access_policy = {}
            if getattr(agent, 'access_level', None):
                access_policy["access_level"] = agent.access_level
            if getattr(agent, 'access_config', None):
                access_policy["access_config"] = agent.access_config
            if access_policy:
                agent_data["access_policy"] = access_policy

            # Settings
            if getattr(agent, 'settings', None):
                agent_data["settings"] = agent.settings

            # Lifecycle settings
            if getattr(agent, 'lifecycle_enabled', None):
                lifecycle = {"enabled": agent.lifecycle_enabled}
                if getattr(agent, 'lifespan_days', None):
                    lifecycle["lifespan_days"] = agent.lifespan_days
                if getattr(agent, 'lifecycle_status', None):
                    lifecycle["status"] = agent.lifecycle_status
                if getattr(agent, 'lifecycle_restrictions', None):
                    lifecycle["restrictions"] = agent.lifecycle_restrictions
                agent_data["lifecycle"] = lifecycle

            agents_data.append(agent_data)

        self._write_yaml(output_dir / "agents.yaml", agents_data)

    def _export_users_yaml(self, ecosystem_id: int, output_dir: Path) -> None:
        """Export users.yaml in legacy archive shape."""
        from modules.models import User, UserEcosystemMembership

        memberships = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).all()

        self.stats.users = len(memberships)

        users_data = []
        for membership in memberships:
            user = self.db.query(User).filter(User.id == membership.user_id).first()
            if not user:
                continue

            user_data = {
                "email": self._maybe_redact(user.email, "email"),
                "username": user.username,
            }

            if user.first_name:
                user_data["first_name"] = user.first_name
            if user.last_name:
                user_data["last_name"] = user.last_name

            # Password handling - never export actual passwords
            user_data["hashed_password"] = ""  # Blank for SSO accounts

            user_data["is_active"] = user.is_active
            user_data["is_superuser"] = user.is_superuser
            user_data["role"] = membership.role

            # Reference ecosystem by slug for import
            from modules.models import Ecosystem
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()
            if ecosystem:
                user_data["ecosystem_name"] = ecosystem.slug

            users_data.append(user_data)

        self._write_yaml(output_dir / "users.yaml", users_data)

    def _export_jobs_yaml(self, ecosystem_id: int, output_dir: Path) -> None:
        """Export jobs.yaml in legacy archive shape."""
        from modules.models import (
            JobTemplate, JobRelease, JobInstall, AgentJobAssignment, Agent, Ecosystem
        )

        # Get all job installs for this ecosystem
        installs = self.db.query(JobInstall).filter(
            JobInstall.ecosystem_id == ecosystem_id
        ).all()

        if not installs:
            self.stats.jobs = 0
            return

        # Collect unique templates
        release_ids = {i.release_id for i in installs if i.release_id}
        releases = {r.id: r for r in self.db.query(JobRelease).filter(
            JobRelease.id.in_(release_ids)
        ).all()} if release_ids else {}

        template_ids = {r.template_id for r in releases.values() if r.template_id}
        templates = {t.id: t for t in self.db.query(JobTemplate).filter(
            JobTemplate.id.in_(template_ids)
        ).all()} if template_ids else {}

        # Get assignments
        install_ids = {i.id for i in installs}
        assignments = self.db.query(AgentJobAssignment).filter(
            AgentJobAssignment.job_install_id.in_(install_ids)
        ).all() if install_ids else []

        # Build jobs data
        jobs_data = {"jobs": []}

        for template_id, template in templates.items():
            job_data = {
                "slug": template.slug,
                "display_name": template.display_name,
            }

            if getattr(template, 'description', None):
                job_data["description"] = template.description
            if getattr(template, 'category', None):
                job_data["category"] = template.category
            if getattr(template, 'owner_scope', None):
                job_data["owner_scope"] = template.owner_scope
            if getattr(template, 'visibility', None):
                job_data["visibility"] = template.visibility
            if getattr(template, 'assignability', None):
                job_data["assignability"] = template.assignability

            # Get latest release for this template
            template_releases = [r for r in releases.values() if r.template_id == template_id]
            if template_releases:
                latest_release = sorted(template_releases, key=lambda r: r.created_at, reverse=True)[0]
                job_data["version"] = latest_release.version

                if latest_release.manifest_json:
                    manifest = latest_release.manifest_json
                    if manifest.get("mcp_requirements"):
                        job_data["mcp_requirements"] = manifest["mcp_requirements"]
                    if manifest.get("tool_policy"):
                        job_data["tool_policy"] = manifest["tool_policy"]

            job_data["is_published"] = template.is_published

            # Seed installs - which ecosystems have this job installed
            job_installs = [i for i in installs if releases.get(i.release_id) and
                          releases[i.release_id].template_id == template_id]
            if job_installs:
                install_ecosystems = set()
                for install in job_installs:
                    eco = self.db.query(Ecosystem).filter(
                        Ecosystem.id == install.ecosystem_id
                    ).first()
                    if eco:
                        install_ecosystems.add(eco.slug)
                if install_ecosystems:
                    job_data["seed_installs"] = sorted(install_ecosystems)

            # Seed assignments
            job_install_ids = {i.id for i in job_installs}
            job_assignments = [a for a in assignments if a.job_install_id in job_install_ids]
            if job_assignments:
                seed_assignments = []
                for assignment in job_assignments:
                    agent = self.db.query(Agent).filter(
                        Agent.id == assignment.agent_id
                    ).first()
                    if agent:
                        agent_eco = self.db.query(Ecosystem).filter(
                            Ecosystem.id == agent.ecosystem_id
                        ).first()
                        if agent_eco:
                            seed_assignments.append({
                                "ecosystem_slug": agent_eco.slug,
                                "agent_slug": agent.slug,
                            })
                if seed_assignments:
                    job_data["seed_assignments"] = seed_assignments

            jobs_data["jobs"].append(job_data)

        self.stats.jobs = len(jobs_data["jobs"])

        if jobs_data["jobs"]:
            self._write_yaml(output_dir / "jobs.yaml", jobs_data)

    def _export_social_rooms_yaml(self, ecosystem_id: int, output_dir: Path) -> None:
        """Export social_rooms.yaml in legacy archive shape."""
        from modules.models import Conversation

        # Social rooms are stored as conversations with specific metadata
        rooms = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id,
            Conversation.conversation_type.in_(["mixed-group", "network-group", "supervised-group"]),
        ).all()

        rooms_data = []
        for room in rooms:
            metadata = room.conversation_metadata or {}

            # Only export rooms that look like social rooms (have room-like metadata)
            if not metadata.get("room_type") and not metadata.get("is_social_room"):
                continue

            room_data = {
                "slug": metadata.get("slug") or room.title.lower().replace(" ", "-") if room.title else f"room-{room.id}",
                "display_name": room.title or f"Room {room.id}",
            }

            if metadata.get("description"):
                room_data["description"] = metadata["description"]
            if metadata.get("tags"):
                room_data["tags"] = metadata["tags"]

            room_data["conversation_type"] = room.conversation_type
            room_data["is_public"] = metadata.get("is_public", True)

            rooms_data.append(room_data)

        self.stats.social_rooms = len(rooms_data)

        if rooms_data:
            self._write_yaml(output_dir / "social_rooms.yaml", rooms_data)

    def _export_content_categories_yaml(self, ecosystem_id: int, output_dir: Path) -> None:
        """Export content_categories.yaml in legacy archive shape."""
        from modules.models import ContentCategory

        categories = self.db.query(ContentCategory).filter(
            ContentCategory.ecosystem_id == ecosystem_id
        ).order_by(ContentCategory.display_order.asc()).all()

        categories_data = {"categories": []}
        for cat in categories:
            cat_data = {
                "slug": cat.slug,
                "name": cat.name,
            }

            if getattr(cat, 'description', None):
                cat_data["description"] = cat.description
            if getattr(cat, 'icon', None):
                cat_data["icon"] = cat.icon
            is_public = getattr(cat, 'is_public', None)
            if is_public is not None:
                cat_data["is_public"] = is_public
            is_system = getattr(cat, 'is_system', None)
            if is_system is not None:
                cat_data["is_system"] = is_system
            display_order = getattr(cat, 'display_order', None)
            if display_order is not None:
                cat_data["display_order"] = display_order
            if getattr(cat, 'color', None):
                cat_data["color"] = cat.color
            default_rag_enabled = getattr(cat, 'default_rag_enabled', None)
            if default_rag_enabled is not None:
                cat_data["default_rag_enabled"] = default_rag_enabled

            categories_data["categories"].append(cat_data)

        self.stats.content_categories = len(categories_data["categories"])

        if categories_data["categories"]:
            self._write_yaml(output_dir / "content_categories.yaml", categories_data)

    def _write_runtime_placeholder(self, runtime_dir: Path) -> None:
        """Write a placeholder indicating runtime data should be exported separately."""
        placeholder = {
            "note": "Runtime data is exported by runtime_data_export module",
            "expected_files": [
                "conversations.jsonl",
                "messages.jsonl",
                "memories.jsonl",
                "social_posts.jsonl",
                "social_reactions.jsonl",
                "workflow_executions.jsonl",
            ],
        }
        self._write_yaml(runtime_dir / "_placeholder.yaml", placeholder)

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
                "include_runtime": self.options.include_runtime,
                "include_documents": self.options.include_documents,
                "include_secrets": self.options.include_secrets,
                "include_memories": self.options.include_memories,
                "include_social": self.options.include_social,
                "redact_pii": self.options.redact_pii,
                "runtime_format": self.options.runtime_format,
            },
            "statistics": {
                "ecosystems": self.stats.ecosystems,
                "agents": self.stats.agents,
                "users": self.stats.users,
                "jobs": self.stats.jobs,
                "social_rooms": self.stats.social_rooms,
                "content_categories": self.stats.content_categories,
                "conversations": self.stats.conversations,
                "messages": self.stats.messages,
                "memories": self.stats.memories,
                "social_posts": self.stats.social_posts,
                "documents": self.stats.documents,
                "files": self.stats.files,
                "total_size_bytes": self.stats.total_size_bytes,
            },
            "files": [
                {"path": str(f.relative_to(export_path)), "checksum": self.checksums.get(str(f.name), "")}
                for f in export_path.rglob("*.yaml")
            ],
            "errors": self.errors if self.errors else None,
            "warnings": self.warnings if self.warnings else None,
        }

    def _write_yaml(self, path: Path, data: Any) -> None:
        """Write YAML data with checksum tracking."""
        # Custom YAML representer for multiline strings
        def str_representer(dumper, data):
            if '\n' in data:
                return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
            return dumper.represent_scalar('tag:yaml.org,2002:str', data)

        yaml.add_representer(str, str_representer)

        content = yaml.dump(
            data,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=120,
        )
        path.write_text(content, encoding="utf-8")

        # Track checksum
        checksum = hashlib.sha256(content.encode()).hexdigest()
        self.checksums[str(path.name)] = f"sha256:{checksum}"
        self.stats.total_size_bytes += len(content.encode())

    def _normalize_multiline(self, text: Optional[str]) -> Optional[str]:
        """Normalize multiline text for YAML export."""
        if not text:
            return text
        # Ensure consistent line endings
        return text.replace('\r\n', '\n').strip()

    def _clean_settings_for_export(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        """Clean settings dictionary for export, removing runtime-only data."""
        if not settings:
            return {}

        # Keys to exclude from export (runtime state, not configuration)
        exclude_keys = {
            "model_config",  # Exported separately
            "voice_config",  # Exported separately
            "memory",        # Exported separately at top level
        }

        cleaned = {}
        for key, value in settings.items():
            if key not in exclude_keys and value is not None:
                cleaned[key] = value

        return cleaned

    def _maybe_redact(self, value: Optional[str], field_type: str) -> Optional[str]:
        """Optionally redact PII."""
        if not value or not self.options.redact_pii:
            return value

        if field_type == "email":
            parts = value.split("@")
            if len(parts) == 2:
                return f"{parts[0][:2]}***@{parts[1]}"

        return value


def export_ecosystem_yaml(
    db: Session,
    ecosystem_id: int,
    output_dir: str = "logs/exports",
    profile: YAMLExportProfile = YAMLExportProfile.FULL,
    options: Optional[YAMLExportOptions] = None,
) -> YAMLExportResult:
    """Convenience function to export an ecosystem to YAML format."""
    exporter = YAMLEcosystemExporter(db, ecosystem_id, output_dir, profile, options)
    return exporter.export()
