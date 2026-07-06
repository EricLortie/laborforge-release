"""
Agent Package Service.

Handles export and import of agent packages, enabling:
- Granular agent distribution (without full ecosystem bundles)
- Agent versioning and package publishing
- External agent self-registration via packages
- Cross-instance agent sharing
"""

import json
import logging
import os
import hashlib
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, EntityVersion
from modules.import_package.models import AgentPackageManifest
from modules.import_package.reader import AgentPackageReader, PackageValidationError
from modules.agents.voice_profile import normalize_settings_voice_profile, normalize_voice_profile

logger = logging.getLogger(__name__)


class AgentPackageError(Exception):
    """Base exception for agent package operations."""
    pass


class AgentPackageExporter:
    """
    Exports agents to standalone package format.

    Creates AgentPackageManifest + agent.yaml that can be:
    - Stored in imports/packages/agents/
    - Published to agent registries
    - Distributed via A2A protocol
    - Versioned and tracked
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def export_agent(
        self,
        agent_id: int,
        output_dir: Optional[Path] = None,
        version: str = "1.0.0",
        include_documents: bool = False,
        include_skills: bool = False,
        author: Optional[str] = None,
        license: str = "MIT",
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Export an agent to package format.

        Args:
            agent_id: ID of agent to export
            output_dir: Optional directory to write files (if None, returns dicts only)
            version: Package version string
            include_documents: Include agent-specific documents
            include_skills: Include agent-specific skills
            author: Package author (defaults to ecosystem name)
            license: Package license

        Returns:
            Tuple of (manifest_dict, agent_config_dict)
        """
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise AgentPackageError(f"Agent {agent_id} not found")

        if include_documents:
            logger.warning(
                "Agent document bundling is not implemented for standalone agent packages; exporting without documents"
            )
            include_documents = False

        ecosystem = agent.ecosystem
        ecosystem_slug = ecosystem.slug if ecosystem else "admin"

        # Build manifest
        manifest = self._build_manifest(
            agent=agent,
            ecosystem_slug=ecosystem_slug,
            version=version,
            include_documents=include_documents,
            include_skills=include_skills,
            author=author or (ecosystem.name if ecosystem else "LaborForge"),
            license=license,
        )

        # Build agent config
        agent_config = self._build_agent_config(agent, ecosystem_slug)

        # Write to disk if output_dir specified
        if output_dir:
            self._write_package(output_dir, agent.slug, manifest, agent_config, agent=agent)

        return manifest, agent_config

    def export_agent_from_version(
        self,
        entity_version: EntityVersion,
        output_dir: Optional[Path] = None,
        author: Optional[str] = None,
        license: str = "MIT",
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Export an agent package from a specific version snapshot.

        Args:
            entity_version: EntityVersion record containing the snapshot
            output_dir: Optional directory to write files
            author: Package author
            license: Package license

        Returns:
            Tuple of (manifest_dict, agent_config_dict)
        """
        if entity_version.entity_type != "agent":
            raise AgentPackageError(f"Version is not for an agent: {entity_version.entity_type}")

        # Get the agent for ecosystem info
        agent = self.db.query(Agent).filter(Agent.id == entity_version.entity_id).first()
        ecosystem_slug = agent.ecosystem.slug if agent and agent.ecosystem else "admin"

        # Use the versioned config
        config_snapshot = entity_version.config_snapshot or {}

        # Build manifest from version
        version_str = f"{entity_version.version_number}.0.0"

        manifest = {
            "format_version": "1.0",
            "package_id": config_snapshot.get("slug", f"agent-{entity_version.entity_id}"),
            "package_type": "agent",
            "display_name": f"{config_snapshot.get('name', 'Agent')} (v{entity_version.version_number})",
            "description": config_snapshot.get("public_description") or config_snapshot.get("persona", ""),
            "version": version_str,
            "agent_slug": config_snapshot.get("slug", ""),
            "agent_name": config_snapshot.get("name", ""),
            "agent_email": None,
            "author": author or "LaborForge",
            "license": license,
            "created_at": entity_version.created_at.date().isoformat() if entity_version.created_at else date.today().isoformat(),
            "target_ecosystem": ecosystem_slug,
            "is_platform_agent": config_snapshot.get("is_platform_agent", False),
            "requires": ["platform"],
            "required_mcp_servers": self._infer_mcp_servers(config_snapshot.get("tools", [])),
            "capabilities": config_snapshot.get("capabilities", []),
            "components": {
                "capabilities": len(config_snapshot.get("capabilities", [])),
                "tools": len(config_snapshot.get("tools", [])),
            },
            "includes_documents": False,
            "includes_skills": False,
            "tags": ["agent", config_snapshot.get("slug", "")] + config_snapshot.get("tags", []),
            "source_version": entity_version.version_number,
            "source_version_hash": entity_version.config_hash,
        }

        # Build agent config from snapshot
        agent_config = self._build_agent_config_from_snapshot(config_snapshot, ecosystem_slug)

        if output_dir:
            self._write_package(output_dir, manifest["agent_slug"], manifest, agent_config)

        return manifest, agent_config

    def _build_manifest(
        self,
        agent: Agent,
        ecosystem_slug: str,
        version: str,
        include_documents: bool,
        include_skills: bool,
        author: str,
        license: str,
    ) -> Dict[str, Any]:
        """Build the manifest dictionary."""
        tools = agent.tools or []
        capabilities = agent.capabilities or []
        tags = agent.tags or []

        return {
            "format_version": "1.0",
            "package_id": agent.slug,
            "package_type": "agent",
            "display_name": f"{agent.name} Agent",
            "description": agent.public_description or agent.persona or f"{agent.name} agent",
            "version": version,
            "agent_slug": agent.slug,
            "agent_name": agent.name,
            "agent_email": None,  # Generated on install
            "author": author,
            "author_url": None,
            "license": license,
            "created_at": date.today().isoformat(),
            "target_ecosystem": ecosystem_slug,
            "is_platform_agent": agent.is_platform_agent,
            "requires": ["platform"],
            "required_capabilities": [],
            "required_mcp_servers": self._infer_mcp_servers(tools),
            "default_provider": None,  # Inherit from ecosystem
            "default_model": None,
            "compatible_providers": ["openrouter", "anthropic", "openai", "google"],
            "capabilities": capabilities,
            "components": {
                "capabilities": len(capabilities),
                "tools": len(tools),
            },
            "includes_documents": include_documents,
            "includes_skills": include_skills,
            "tags": ["agent", agent.slug] + tags,
            "homepage": None,
            "repository": None,
        }

    def _build_agent_config(self, agent: Agent, ecosystem_slug: str) -> Dict[str, Any]:
        """Build the agent YAML configuration."""
        settings = normalize_settings_voice_profile(agent.settings or {}) if agent.settings else {}
        voice_profile = settings.get("voice_profile") if isinstance(settings, dict) else None
        export_settings = dict(settings) if isinstance(settings, dict) else {}
        export_settings.pop("voice_profile", None)

        config = {
            "name": agent.name,
            "slug": agent.slug,
            "email": agent.email,
            "persona": agent.persona,
            "instructions": agent.instructions,
            "capabilities": agent.capabilities or [],
            "tools": agent.tools or [],
            "confidence": agent.confidence,
            "memory_scope": agent.memory_scope,
            "enabled": True,  # Default to enabled on install
            "is_platform_agent": agent.is_platform_agent,
            "provider": None,  # Inherit from ecosystem
            "model": None,
            "ecosystem_name": ecosystem_slug,
            "public_description": agent.public_description,
            "tags": agent.tags or [],
            "access_policy": {
                "listed": agent.listed if hasattr(agent, 'listed') else True,
                "featured": agent.featured if hasattr(agent, 'featured') else False,
                "access_level": agent.access_level if hasattr(agent, 'access_level') else "public",
                "chat_policy": agent.chat_policy if hasattr(agent, 'chat_policy') else "authenticated",
                "fork_policy": agent.fork_policy if hasattr(agent, 'fork_policy') else "disabled",
                "embed_policy": agent.embed_policy if hasattr(agent, 'embed_policy') else "disabled",
            },
            "avatar_enabled": agent.avatar_enabled,
        }

        if voice_profile:
            config["voice_profile"] = voice_profile
        if export_settings:
            config["settings"] = export_settings

        if agent.avatar_config:
            config["avatar_config"] = agent.avatar_config

        return config

    def _build_agent_config_from_snapshot(
        self,
        snapshot: Dict[str, Any],
        ecosystem_slug: str
    ) -> Dict[str, Any]:
        """Build agent config from a version snapshot."""
        settings = normalize_settings_voice_profile(snapshot.get("settings") or {}) if snapshot.get("settings") else {}
        voice_profile = settings.get("voice_profile") if isinstance(settings, dict) else None
        export_settings = dict(settings) if isinstance(settings, dict) else {}
        export_settings.pop("voice_profile", None)

        config = {
            "name": snapshot.get("name", ""),
            "slug": snapshot.get("slug", ""),
            "email": snapshot.get("email"),
            "persona": snapshot.get("persona", ""),
            "instructions": snapshot.get("instructions", ""),
            "capabilities": snapshot.get("capabilities", []),
            "tools": snapshot.get("tools", []),
            "confidence": snapshot.get("confidence", 0.8),
            "memory_scope": snapshot.get("memory_scope", "all"),
            "enabled": True,
            "is_platform_agent": snapshot.get("is_platform_agent", False),
            "provider": None,
            "model": None,
            "ecosystem_name": ecosystem_slug,
            "public_description": snapshot.get("public_description"),
            "tags": snapshot.get("tags", []),
            "access_policy": snapshot.get("access_policy", {
                "listed": True,
                "featured": False,
                "access_level": "public",
                "chat_policy": "authenticated",
                "fork_policy": "disabled",
                "embed_policy": "disabled",
            }),
            "avatar_enabled": snapshot.get("avatar_enabled", True),
            "avatar_config": snapshot.get("avatar_config"),
        }
        if voice_profile:
            config["voice_profile"] = voice_profile
        if export_settings:
            config["settings"] = export_settings
        return config

    def _infer_mcp_servers(self, tools: List[str]) -> List[str]:
        """Infer required MCP servers from tool names."""
        server_map = {
            "rag_search": "content",
            "get_document": "content",
            "read_document": "content",
            "save_agent_memory": "memory",
            "recall_agent_memory": "memory",
            "web_search": "search",
            "tavily_search": "search",
            "search_entities": "ontology",
            "create_entity": "ontology",
            "create_relationship": "ontology",
            "trigger_workflow": "workflow",
            "list_available_workflows": "workflow",
            "create_summary": "content",
            "discover_agents": "discovery",
            "create_agent_task": "collaboration",
            "notify_ecosystem": "communication",
        }

        servers = set()
        for tool in tools:
            for prefix, server in server_map.items():
                if tool.startswith(prefix) or prefix in tool:
                    servers.add(server)

        return sorted(list(servers))

    def _write_package(
        self,
        output_dir: Path,
        agent_slug: str,
        manifest: Dict[str, Any],
        agent_config: Dict[str, Any],
        agent: Optional[Agent] = None,
    ) -> Path:
        """Write package files to disk."""
        package_dir = Path(output_dir) / agent_slug
        package_dir.mkdir(parents=True, exist_ok=True)

        # Write manifest
        manifest_path = package_dir / "manifest.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, default=str)

        # Write agent config
        agent_path = package_dir / "agent.yaml"
        with open(agent_path, "w", encoding="utf-8") as f:
            yaml.dump(agent_config, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

        if manifest.get("includes_skills") and agent is not None:
            self._write_skill_package_files(package_dir, agent)

        logger.info(f"Exported agent package to {package_dir}")
        return package_dir

    def _write_skill_package_files(self, package_dir: Path, agent: Agent) -> None:
        """Write bundled assigned skills in the standalone agent package format."""
        from modules.models import AgentSkillAssignment, Skill

        skills_dir = package_dir / "skills"
        skills_dir.mkdir(parents=True, exist_ok=True)

        assignments = (
            self.db.query(AgentSkillAssignment)
            .filter(AgentSkillAssignment.agent_id == agent.id, AgentSkillAssignment.enabled == True)
            .all()
        )
        if not assignments:
            index_path = skills_dir / "index.json"
            with open(index_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "description": f"Bundled skills for agent {agent.slug}",
                        "default_visibility": "system",
                        "skills": [],
                    },
                    f,
                    indent=2,
                    default=str,
                )
            return

        skill_ids = [assignment.skill_id for assignment in assignments if assignment.skill_id]
        if not skill_ids:
            index_path = skills_dir / "index.json"
            with open(index_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "description": f"Bundled skills for agent {agent.slug}",
                        "default_visibility": "system",
                        "skills": [],
                    },
                    f,
                    indent=2,
                    default=str,
                )
            return

        skills = (
            self.db.query(Skill)
            .filter(Skill.id.in_(skill_ids))
            .all()
        )
        if not skills:
            return

        skills_by_id = {skill.id: skill for skill in skills}
        index_entries = []
        for assignment in assignments:
            skill = skills_by_id.get(assignment.skill_id)
            if skill is None:
                continue

            category = skill.category or "general"
            category_dir = skills_dir / category
            category_dir.mkdir(parents=True, exist_ok=True)

            skill_path = category_dir / f"{skill.slug}.yaml"
            skill_payload = {
                "slug": skill.slug,
                "name": skill.name,
                "description": skill.description,
                "category": category,
                "prompt_template": skill.prompt_template,
                "input_schema": skill.input_schema or {},
                "output_schema": skill.output_schema,
                "output_format": skill.output_format,
                "required_tools": skill.required_tools or [],
                "required_capabilities": skill.required_capabilities or [],
                "visibility": skill.visibility,
                "version": skill.version,
                "author": skill.author,
                "tags": skill.tags or [],
                "icon": skill.icon,
                "enabled": assignment.enabled,
            }
            if assignment.config_overrides:
                skill_payload["assignment_overrides"] = assignment.config_overrides

            with open(skill_path, "w", encoding="utf-8") as f:
                yaml.dump(skill_payload, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

            index_entries.append(
                {
                    "slug": skill.slug,
                    "name": skill.name,
                    "description": skill.description,
                    "category": category,
                    "visibility": skill.visibility,
                    "config_file": f"{category}/{skill.slug}.yaml",
                    "enabled": assignment.enabled,
                    "tags": skill.tags or [],
                }
            )

        if not index_entries:
            return

        index_payload = {
            "description": f"Bundled skills for agent {agent.slug}",
            "default_visibility": "system",
            "skills": index_entries,
        }
        index_path = skills_dir / "index.json"
        with open(index_path, "w", encoding="utf-8") as f:
            json.dump(index_payload, f, indent=2, default=str)


class AgentPackageInstaller:
    """
    Installs agent packages into ecosystems.

    Handles:
    - Package validation
    - Dependency checking
    - Agent creation in database
    - Version tracking
    - Conflict resolution
    - Consent workflow integration
    """

    def __init__(self, db: Session, user_id: Optional[int] = None, seeding_mode: bool = False):
        """
        Initialize installer.

        Args:
            db: Database session
            user_id: User performing the install
            seeding_mode: If True, use seed_with_consent (full records, no workflow).
                         If False, use on_agent_created (may start consent workflow).
        """
        self.db = db
        self.user_id = user_id
        self.seeding_mode = seeding_mode

    def install_from_path(
        self,
        package_path: Path,
        target_ecosystem_id: int,
        override_slug: Optional[str] = None,
        force: bool = False,
    ) -> Agent:
        """
        Install an agent package from filesystem path.

        Args:
            package_path: Path to agent package directory
            target_ecosystem_id: Ecosystem to install into
            override_slug: Optional slug override (for conflict resolution)
            force: If True, update existing agent instead of failing

        Returns:
            Created or updated Agent
        """
        reader = AgentPackageReader(package_path)
        errors = reader.validate()
        if errors:
            raise AgentPackageError(f"Invalid package: {errors}")

        return self._install_from_reader(
            reader=reader,
            target_ecosystem_id=target_ecosystem_id,
            override_slug=override_slug,
            force=force,
        )

    def install_from_dict(
        self,
        manifest: Dict[str, Any],
        agent_config: Dict[str, Any],
        target_ecosystem_id: int,
        override_slug: Optional[str] = None,
        force: bool = False,
    ) -> Agent:
        """
        Install an agent from manifest and config dictionaries.

        Useful for remote package installation without writing to disk.

        Args:
            manifest: Package manifest dict
            agent_config: Agent configuration dict
            target_ecosystem_id: Ecosystem to install into
            override_slug: Optional slug override
            force: If True, update existing agent

        Returns:
            Created or updated Agent
        """
        # Validate manifest
        try:
            AgentPackageManifest(**manifest)
        except Exception as e:
            raise AgentPackageError(f"Invalid manifest: {e}")

        return self._create_or_update_agent(
            manifest=manifest,
            agent_config=agent_config,
            target_ecosystem_id=target_ecosystem_id,
            override_slug=override_slug,
            force=force,
        )

    def install_from_url(
        self,
        package_url: str,
        target_ecosystem_id: int,
        override_slug: Optional[str] = None,
        force: bool = False,
    ) -> Agent:
        """
        Install an agent package from a remote URL.

        Args:
            package_url: URL to package manifest.json
            target_ecosystem_id: Ecosystem to install into
            override_slug: Optional slug override
            force: If True, update existing agent

        Returns:
            Created or updated Agent
        """
        import httpx

        # Fetch manifest
        try:
            response = httpx.get(package_url, follow_redirects=True, timeout=30.0)
            response.raise_for_status()
            manifest = response.json()
        except Exception as e:
            raise AgentPackageError(f"Failed to fetch manifest from {package_url}: {e}")

        # Fetch agent config
        base_url = package_url.rsplit("/", 1)[0]
        agent_url = f"{base_url}/agent.yaml"

        try:
            response = httpx.get(agent_url, follow_redirects=True, timeout=30.0)
            response.raise_for_status()
            agent_config = yaml.safe_load(response.text)
        except Exception as e:
            raise AgentPackageError(f"Failed to fetch agent config from {agent_url}: {e}")

        return self.install_from_dict(
            manifest=manifest,
            agent_config=agent_config,
            target_ecosystem_id=target_ecosystem_id,
            override_slug=override_slug,
            force=force,
        )

    def _install_from_reader(
        self,
        reader: AgentPackageReader,
        target_ecosystem_id: int,
        override_slug: Optional[str],
        force: bool,
    ) -> Agent:
        """Install from a package reader."""
        manifest = reader.manifest.model_dump()
        agent_config = reader.get_agent_config()

        return self._create_or_update_agent(
            manifest=manifest,
            agent_config=agent_config,
            target_ecosystem_id=target_ecosystem_id,
            override_slug=override_slug,
            force=force,
        )

    def _create_or_update_agent(
        self,
        manifest: Dict[str, Any],
        agent_config: Dict[str, Any],
        target_ecosystem_id: int,
        override_slug: Optional[str],
        force: bool,
    ) -> Agent:
        """Create or update agent in database."""
        # Get target ecosystem
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
        if not ecosystem:
            raise AgentPackageError(f"Ecosystem {target_ecosystem_id} not found")

        # Determine slug
        slug = override_slug or agent_config.get("slug") or manifest.get("agent_slug")
        if not slug:
            raise AgentPackageError("No agent slug specified")

        # Check for existing agent
        existing = self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == target_ecosystem_id,
        ).first()

        if existing and not force:
            raise AgentPackageError(
                f"Agent '{slug}' already exists in ecosystem. Use force=True to update."
            )

        # Build agent attributes
        agent_attrs = self._build_agent_attrs(
            agent_config=agent_config,
            manifest=manifest,
            ecosystem=ecosystem,
            slug=slug,
        )

        is_new_agent = existing is None

        if existing:
            # Update existing agent
            for key, value in agent_attrs.items():
                setattr(existing, key, value)
            agent = existing
            logger.info(f"Updated agent '{slug}' in ecosystem '{ecosystem.slug}'")
        else:
            # Create new agent
            agent = Agent(**agent_attrs)
            self.db.add(agent)
            logger.info(f"Created agent '{slug}' in ecosystem '{ecosystem.slug}'")

        # Permissive lifecycle mode for the seed-time commit so the 20+
        # shipped agent packages that reference now-invalid model ids
        # (the 2026-05-18 inclusionai/ling-2.6-flash audit) don't
        # hard-break `lf reset`. The integrity check still flags them
        # at scheduled-run time; runtime API writes remain strict.
        # See: modules/lifecycle/__init__.py, RESOURCE_GOVERNANCE_PLAN
        # Phase 6.1.
        from modules.lifecycle import permissive_lifecycle

        if self.seeding_mode:
            with permissive_lifecycle(self.db):
                self.db.commit()
        else:
            self.db.commit()
        self.db.refresh(agent)

        # Trigger consent workflow for new agents
        if is_new_agent:
            self._trigger_consent_workflow(agent, manifest)

        # Create version record
        self._create_version_record(agent, manifest)

        return agent

    def _trigger_consent_workflow(self, agent: Agent, manifest: Dict[str, Any]) -> None:
        """
        Trigger consent workflow for newly created agent.

        Uses seeding_mode to determine the appropriate approach:
        - seeding_mode=True: Create full consent record without workflow (seed_with_consent)
        - seeding_mode=False: Start consent workflow (on_agent_created)
        """
        try:
            from modules.services.agent_lifecycle_service import (
                AgentLifecycleService,
                CreationPathway,
            )

            lifecycle_service = AgentLifecycleService(self.db)
            pathway = CreationPathway.PACKAGE_SEED if self.seeding_mode else CreationPathway.PACKAGE_INSTALL

            if self.seeding_mode:
                # Use seed_with_consent for full records without workflow
                lifecycle_service.seed_with_consent(
                    agent=agent,
                    creation_pathway=pathway,
                )
            else:
                # Use on_agent_created to start consent workflow (if not exempt)
                lifecycle_service.on_agent_created(
                    agent=agent,
                    creation_pathway=pathway,
                    initiating_user_id=self.user_id,
                )

            logger.debug(f"Consent workflow triggered for agent {agent.slug} (seeding_mode={self.seeding_mode})")

        except Exception as e:
            # Non-fatal - log and continue (agent is still created)
            logger.warning(f"Failed to trigger consent workflow for {agent.slug}: {e}")

    def _build_agent_attrs(
        self,
        agent_config: Dict[str, Any],
        manifest: Dict[str, Any],
        ecosystem: Ecosystem,
        slug: str,
    ) -> Dict[str, Any]:
        """Build agent attributes from config and manifest."""
        # Generate email if not specified
        email = agent_config.get("email")
        if not email:
            email = f"{slug}@{ecosystem.slug}.system"

        # Extract access policy
        access_policy = agent_config.get("access_policy", {})

        settings = agent_config.get("settings") if isinstance(agent_config.get("settings"), dict) else {}
        if "voice_profile" in agent_config:
            normalized_profile = normalize_voice_profile(agent_config.get("voice_profile"))
            if normalized_profile:
                settings = {**settings, "voice_profile": normalized_profile}

        # Surface manifest-declared UI metadata to runtime under
        # settings.ui_surface so the chat tree can enforce the agent's
        # declared component allow-list and dispatch policy. Schema is
        # pinned in AgentPackageManifest (modules/import_package/models.py).
        # Absence means the agent opts into platform DEFAULT-ALLOW
        # behavior (current pre-2026-05 behavior). Presence means
        # strict-mode: only declared ui:// URIs render, only listed
        # tools dispatch.
        ui_components = manifest.get("ui_components")
        ui_action_policy = manifest.get("ui_action_policy")
        if ui_components or ui_action_policy:
            ui_surface: Dict[str, Any] = {}
            if ui_components is not None:
                ui_surface["components"] = ui_components
            if ui_action_policy is not None:
                ui_surface["action_policy"] = ui_action_policy
            settings = {**(settings or {}), "ui_surface": ui_surface}

        settings = normalize_settings_voice_profile(settings) if settings else None

        attrs = {
            "slug": slug,
            "name": agent_config.get("name") or manifest.get("agent_name"),
            "email": email,
            "persona": agent_config.get("persona"),
            "instructions": agent_config.get("instructions"),
            "capabilities": agent_config.get("capabilities", []),
            "tools": agent_config.get("tools", []),
            "confidence": agent_config.get("confidence", 0.8),
            "memory_scope": agent_config.get("memory_scope", "all"),
            "enabled": agent_config.get("enabled", True),
            "is_platform_agent": manifest.get("is_platform_agent", False),
            "provider": agent_config.get("provider") or manifest.get("default_provider"),
            "model": agent_config.get("model") or manifest.get("default_model"),
            "ecosystem_id": ecosystem.id,
            "public_description": agent_config.get("public_description"),
            "tags": agent_config.get("tags", []),
            "listed": access_policy.get("listed", True),
            "featured": access_policy.get("featured", False),
            "access_level": access_policy.get("access_level", "public"),
            "chat_policy": access_policy.get("chat_policy", "authenticated"),
            "fork_policy": access_policy.get("fork_policy", "disabled"),
            "embed_policy": access_policy.get("embed_policy", "disabled"),
            "avatar_enabled": agent_config.get("avatar_enabled", True),
            "avatar_config": agent_config.get("avatar_config"),
            "settings": settings,  # For federation, external agents, voice_profile, etc.
        }

        return attrs

    def _create_version_record(self, agent: Agent, manifest: Dict[str, Any]) -> None:
        """Create a version record for the installed agent."""
        try:
            import asyncio
            from modules.services.version_service import VersionService

            version_service = VersionService(self.db, user_id=self.user_id)

            # create_version is async, so we need to run it properly
            coro = version_service.create_version(
                entity_type="agent",
                entity_id=agent.id,
                change_summary=f"Installed from package {manifest.get('package_id')} v{manifest.get('version')}",
            )

            # Check if we're already in an async context
            try:
                loop = asyncio.get_running_loop()
                # We're in an async context, create a task
                asyncio.ensure_future(coro)
            except RuntimeError:
                # No running loop, use asyncio.run()
                asyncio.run(coro)

        except Exception as e:
            # Non-fatal - log and continue
            logger.warning(f"Failed to create version record: {e}")


def export_agent_to_package(
    db: Session,
    agent_id: int,
    output_dir: Optional[Path] = None,
    version: str = "1.0.0",
    **kwargs,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Convenience function to export an agent to package format.

    Args:
        db: Database session
        agent_id: ID of agent to export
        output_dir: Optional directory to write files
        version: Package version
        **kwargs: Additional options passed to exporter

    Returns:
        Tuple of (manifest_dict, agent_config_dict)
    """
    exporter = AgentPackageExporter(db)
    return exporter.export_agent(agent_id, output_dir, version, **kwargs)


def install_agent_package(
    db: Session,
    package_path: Path,
    target_ecosystem_id: int,
    user_id: Optional[int] = None,
    force: bool = False,
) -> Agent:
    """
    Convenience function to install an agent package.

    Args:
        db: Database session
        package_path: Path to package directory
        target_ecosystem_id: Ecosystem to install into
        user_id: User performing the install
        force: Update existing agent if found

    Returns:
        Created or updated Agent
    """
    installer = AgentPackageInstaller(db, user_id)
    return installer.install_from_path(package_path, target_ecosystem_id, force=force)


def seed_agents_from_packages(
    db: Session,
    packages_dir: Optional[Path] = None,
    user_id: Optional[int] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Seed agents from all packages in the agents directory.

    Discovers all valid agent packages and installs them into their
    target ecosystems.

    Args:
        db: Database session
        packages_dir: Path to packages directory (defaults to imports/packages/agents)
        user_id: User performing the seed
        force: Update existing agents if found

    Returns:
        Dictionary with seeding results
    """
    from modules.import_package.reader import find_agent_packages

    results = {
        "packages_found": 0,
        "agents_created": 0,
        "agents_updated": 0,
        "agents_skipped": 0,
        "errors": [],
    }

    if packages_dir is None:
        packages_dir = Path("imports/packages/agents")

    if not packages_dir.exists():
        logger.warning(f"Agent packages directory not found: {packages_dir}")
        return results

    # Discover all agent packages
    readers = find_agent_packages(packages_dir)
    results["packages_found"] = len(readers)

    logger.info(f"Found {len(readers)} agent packages in {packages_dir}")

    # Use seeding_mode=True for bulk seeding
    installer = AgentPackageInstaller(db, user_id, seeding_mode=True)

    for reader in readers:
        try:
            manifest = reader.manifest

            # Get target ecosystem
            target_ecosystem_slug = manifest.target_ecosystem
            if not target_ecosystem_slug:
                logger.warning(f"Package {manifest.package_id} has no target ecosystem, skipping")
                results["agents_skipped"] += 1
                continue

            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == target_ecosystem_slug).first()
            if not ecosystem:
                logger.warning(f"Ecosystem '{target_ecosystem_slug}' not found for package {manifest.package_id}")
                results["agents_skipped"] += 1
                continue

            # Check if agent already exists
            existing = db.query(Agent).filter(
                Agent.slug == manifest.agent_slug,
                Agent.ecosystem_id == ecosystem.id,
            ).first()

            if existing and not force:
                logger.debug(f"Agent {manifest.agent_slug} already exists in {target_ecosystem_slug}, skipping")
                results["agents_skipped"] += 1
                continue

            # Install the package
            try:
                agent = installer.install_from_path(
                    package_path=reader.package_path,
                    target_ecosystem_id=ecosystem.id,
                    force=force,
                )
                if existing:
                    results["agents_updated"] += 1
                    logger.info(f"Updated agent {manifest.agent_slug} in {target_ecosystem_slug}")
                else:
                    results["agents_created"] += 1
                    logger.info(f"Created agent {manifest.agent_slug} in {target_ecosystem_slug}")

            except AgentPackageError as e:
                logger.error(f"Failed to install package {manifest.package_id}: {e}")
                results["errors"].append(f"{manifest.package_id}: {e}")

        except Exception as e:
            logger.error(f"Error processing package {reader.package_path}: {e}")
            results["errors"].append(f"{reader.package_path}: {e}")

    return results
