"""Ecosystem Package Exporter.

Produces a directory matching the import package format so that
``modules.import_package.reader.PackageReader`` can load it and the YAML
seeder can install it into a fresh stack.

Layout produced::

    {output_dir}/{package_id}/
    +-- manifest.json                              # PackageManifest shape
    +-- ecosystems/{slug}/
        +-- ecosystem.yaml                          # serialized Ecosystem row
        +-- agents/{slug}.yaml                      # one file per agent
        +-- documents/index.json                    # DocumentIndex (metadata)
        +-- jobs.yaml                               # JobIndex

Round-trip contract: the resulting directory passes
``PackageReader(path).validate()`` with zero errors, every emitted index
parses through the matching Pydantic model, and the YAML seeder can install
the package into a fresh stack to recreate equivalent ecosystem state.

What this exporter does NOT do (by design):

* Conversation / message history -- use
  :mod:`modules.export.ecosystem_export` for runtime data JSON.
* Encrypted secrets -- ``ecosystem_secrets`` ciphertext is bound to the
  source stack's ``APP_SECRET``. The optional ``required_secrets.json``
  sidecar lists the KEYS so the target-stack operator knows what to
  re-enter; values are never exported.
* Document body files -- the index reflects DB ``Content`` rows but the
  bodies themselves live in file storage. Source ``imports/packages/...``
  trees on the target stack typically already carry the .md files.

Usage::

    from modules.export.ecosystem_package_export import (
        EcosystemPackageExporter,
        EcosystemPackageExportOptions,
    )

    exporter = EcosystemPackageExporter(db, output_dir="logs/exports/packages")
    result = exporter.export(ecosystem_id=1)
    print(result.package_path)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


FORMAT_VERSION = "1.0"
PACKAGE_VERSION = "1.0.0"


# Fields on the Ecosystem ORM that round-trip through the package format.
# Excludes stack-bound state: id, counters (view/interaction/fork_count),
# timestamps, forked_from_id. The seeder repopulates those.
ECOSYSTEM_YAML_FIELDS: Tuple[str, ...] = (
    "name",
    "slug",
    "description",
    "system_prompt",
    "ecosystem_prompt",
    "logo_url",
    "cover_photo_url",
    "website_url",
    "contact_email",
    "access_level",
    "access_config",
    "interaction_policy",
    "rate_limits",
    "default_tools",
    "system_agent_default_tools",
    "is_active",
    "is_platform",
    "listed",
    "featured",
    "verified",
    "indexable",
    "tags",
    "categories",
    "fork_policy",
    "attribution_required",
    "commercial_use_allowed",
    "settings",
    "a2a_enabled",
    "a2a_public_discovery",
    "primary_agent_name",
    "primary_agent_slug",
)


@dataclass
class EcosystemPackageExportOptions:
    """Knobs for the ecosystem package exporter."""

    include_agents: bool = True
    include_documents: bool = True
    include_jobs: bool = True
    include_users: bool = True
    include_content_categories: bool = True
    include_social_rooms: bool = True
    include_prompt_templates: bool = True
    include_ecosystem_tools: bool = True
    include_skills: bool = True
    include_workflows: bool = True
    include_runtime: bool = False
    include_document_bodies: bool = False
    include_required_secrets: bool = True
    redact_pii: bool = False
    author: str = "LaborForge"
    license: str = "MIT"
    description_override: Optional[str] = None
    package_id_override: Optional[str] = None


@dataclass
class EcosystemPackageExportStats:
    ecosystems: int = 0
    agents: int = 0
    documents: int = 0
    jobs: int = 0
    users: int = 0
    content_categories: int = 0
    social_rooms: int = 0
    prompt_templates: int = 0
    ecosystem_tools: int = 0
    skills: int = 0
    workflows: int = 0
    conversations: int = 0
    messages: int = 0
    memories: int = 0
    social_posts: int = 0
    workflow_executions: int = 0
    document_bodies: int = 0
    required_secrets: int = 0
    files_written: int = 0


# User profile fields that round-trip through users.yaml. Mirrors the seed
# shape at imports/packages/platform/ecosystems/{slug}/users.yaml. Excludes
# stack-bound state (id, password hash, timestamps).
USER_YAML_FIELDS: Tuple[str, ...] = (
    "first_name",
    "last_name",
    "bio",
    "location",
    "website_url",
    "social_links",
    "timezone",
    "ap_federation_enabled",
    "ap_discoverable",
    "ap_indexable",
    "is_verified",
)


@dataclass
class EcosystemPackageExportResult:
    success: bool
    package_path: Optional[str] = None
    manifest_path: Optional[str] = None
    stats: EcosystemPackageExportStats = field(default_factory=EcosystemPackageExportStats)
    duration_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class EcosystemPackageExporter:
    """Reads a live Ecosystem and writes a package-format directory.

    Construction is cheap (no DB queries). All reads happen during
    :meth:`export`. Failures during a single section (agents, documents,
    jobs) append a warning but never abort the export -- the package is
    written with whatever subsections succeeded.
    """

    def __init__(
        self,
        db: Session,
        output_dir: str = "logs/exports/packages",
        options: Optional[EcosystemPackageExportOptions] = None,
    ) -> None:
        self.db = db
        self.output_dir = Path(output_dir)
        self.options = options or EcosystemPackageExportOptions()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def export(self, ecosystem_id: int) -> EcosystemPackageExportResult:
        from modules.models import Ecosystem

        start = datetime.now(timezone.utc)
        stats = EcosystemPackageExportStats()
        warnings: List[str] = []

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem is None:
            return EcosystemPackageExportResult(
                success=False,
                errors=[f"Ecosystem {ecosystem_id} not found"],
            )

        package_id = self.options.package_id_override or self._default_package_id(ecosystem.slug)
        package_root = self.output_dir / package_id
        ecosystem_root = package_root / "ecosystems" / ecosystem.slug

        ecosystem_root.mkdir(parents=True, exist_ok=True)

        try:
            self._write_ecosystem_yaml(ecosystem_root, ecosystem, stats)

            if self.options.include_agents:
                try:
                    stats.agents = self._write_agents(ecosystem_root, ecosystem.id, stats, warnings)
                except Exception as exc:
                    logger.exception("agent export failed")
                    warnings.append(f"agents: {exc}")

            if self.options.include_documents:
                try:
                    stats.documents = self._write_document_index(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("document export failed")
                    warnings.append(f"documents: {exc}")

            if self.options.include_jobs:
                try:
                    stats.jobs = self._write_jobs(
                        ecosystem_root, ecosystem.id, ecosystem.slug, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("job export failed")
                    warnings.append(f"jobs: {exc}")

            if self.options.include_users:
                try:
                    stats.users = self._write_users(
                        ecosystem_root, ecosystem.id, ecosystem.slug, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("user export failed")
                    warnings.append(f"users: {exc}")

            if self.options.include_content_categories:
                try:
                    stats.content_categories = self._write_content_categories(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("content_categories export failed")
                    warnings.append(f"content_categories: {exc}")

            if self.options.include_social_rooms:
                try:
                    stats.social_rooms = self._write_social_rooms(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("social_rooms export failed")
                    warnings.append(f"social_rooms: {exc}")

            if self.options.include_prompt_templates:
                try:
                    stats.prompt_templates = self._write_prompt_templates(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("prompt_templates export failed")
                    warnings.append(f"prompt_templates: {exc}")

            if self.options.include_ecosystem_tools:
                try:
                    stats.ecosystem_tools = self._write_ecosystem_tools(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("ecosystem_tools export failed")
                    warnings.append(f"ecosystem_tools: {exc}")

            if self.options.include_skills:
                try:
                    stats.skills = self._write_skills(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("skills export failed")
                    warnings.append(f"skills: {exc}")

            if self.options.include_workflows:
                try:
                    stats.workflows = self._write_workflows(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("workflows export failed")
                    warnings.append(f"workflows: {exc}")

            if self.options.include_runtime:
                try:
                    self._write_runtime_data(
                        ecosystem_root, ecosystem.id, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("runtime export failed")
                    warnings.append(f"runtime: {exc}")

            if self.options.include_required_secrets:
                try:
                    stats.required_secrets = self._write_required_secrets(
                        ecosystem_root, ecosystem.id, ecosystem.slug, stats, warnings
                    )
                except Exception as exc:
                    logger.exception("required_secrets export failed")
                    warnings.append(f"required_secrets: {exc}")

            stats.ecosystems = 1
            manifest_path = self._write_manifest(package_root, package_id, ecosystem, stats)

        except Exception as exc:
            logger.exception("package export failed")
            return EcosystemPackageExportResult(
                success=False,
                package_path=str(package_root),
                stats=stats,
                errors=[str(exc)],
                warnings=warnings,
                duration_seconds=(datetime.now(timezone.utc) - start).total_seconds(),
            )

        duration = (datetime.now(timezone.utc) - start).total_seconds()
        logger.info(
            "ecosystem package export complete: %s agents=%s docs=%s jobs=%s (%.2fs)",
            package_root,
            stats.agents,
            stats.documents,
            stats.jobs,
            duration,
        )
        return EcosystemPackageExportResult(
            success=True,
            package_path=str(package_root),
            manifest_path=str(manifest_path),
            stats=stats,
            duration_seconds=duration,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Section writers
    # ------------------------------------------------------------------

    def _write_ecosystem_yaml(
        self,
        ecosystem_root: Path,
        ecosystem: Any,
        stats: EcosystemPackageExportStats,
    ) -> Path:
        data = self.build_ecosystem_yaml(ecosystem)
        path = ecosystem_root / "ecosystem.yaml"
        _write_yaml(path, data)
        stats.files_written += 1
        return path

    def _write_agents(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        from modules.models import Agent

        agents_dir = ecosystem_root / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)

        agents = (
            self.db.query(Agent)
            .filter(Agent.ecosystem_id == ecosystem_id)
            .order_by(Agent.slug.asc())
            .all()
        )

        index_entries: List[Dict[str, Any]] = []
        written = 0
        for sort_order, agent in enumerate(agents):
            try:
                agent_yaml = self.build_agent_yaml(agent)
            except Exception as exc:
                logger.exception("agent %s export failed", getattr(agent, "slug", "?"))
                warnings.append(f"agent {getattr(agent, 'slug', '?')}: {exc}")
                continue

            config_filename = f"{agent.slug}.yaml"
            _write_yaml(agents_dir / config_filename, agent_yaml)
            stats.files_written += 1
            written += 1

            index_entries.append(
                {
                    "slug": agent.slug,
                    "config_file": config_filename,
                    "enabled": bool(getattr(agent, "enabled", True)),
                    "sort_order": sort_order,
                }
            )

        # Explicit index.json gives the importer a stable order and lets
        # downstream tooling read the agent roster without re-globbing.
        index_path = agents_dir / "index.json"
        _write_json(index_path, {"agents": index_entries})
        stats.files_written += 1

        return written

    def _write_document_index(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write documents/index.json and optionally extract body files.

        When ``options.include_document_bodies`` is True, each Content
        row's body is fetched via FileStorageService and written to
        ``documents/{category}/{filename}`` so the target stack can
        seed identical content without sharing the source's file
        storage. Bodies that can't be fetched or decoded as UTF-8 are
        warned-and-skipped, but the row still appears in index.json.
        """
        from modules.models import Content

        docs_dir = ecosystem_root / "documents"
        docs_dir.mkdir(parents=True, exist_ok=True)

        rows = (
            self.db.query(Content)
            .filter(Content.ecosystem_id == ecosystem_id)
            .order_by(Content.id.asc())
            .all()
        )

        documents: List[Dict[str, Any]] = []
        for row in rows:
            entry: Dict[str, Any] = {
                "filename": getattr(row, "filename", None) or f"content-{row.id}.md",
                "title": (
                    getattr(row, "title", None)
                    or getattr(row, "filename", None)
                    or f"Document {row.id}"
                ),
            }
            category = getattr(row, "category", None)
            if category:
                entry["category"] = category
            tags = getattr(row, "tags", None)
            if tags:
                entry["tags"] = list(tags) if isinstance(tags, (list, tuple)) else [tags]
            agent_slug = self._resolve_author_agent_slug(row)
            if agent_slug:
                entry["agent_slug"] = agent_slug
            rag_enabled = getattr(row, "rag_enabled", None)
            if rag_enabled is not None:
                entry["rag_enabled"] = bool(rag_enabled)
            documents.append(entry)

        # Empty packages should still write an index so importers don't
        # fall back to filesystem auto-generation against a non-existent
        # documents/ tree.
        index = {
            "default_category": "documentation",
            "default_rag_enabled": True,
            "documents": documents,
        }
        _write_json(docs_dir / "index.json", index)
        stats.files_written += 1

        if documents and not self.options.include_document_bodies:
            warnings.append(
                "documents/index.json written from DB Content rows; "
                "body files (.md/.txt) are not extracted by this exporter -- "
                "pass include_document_bodies=True (or --include-document-bodies) "
                "or supply them from the target stack's own imports/ tree."
            )
        elif self.options.include_document_bodies:
            stats.document_bodies = self._extract_document_bodies(
                docs_dir, ecosystem_id, rows, stats, warnings
            )

        return len(documents)

    def _resolve_author_agent_slug(self, content_row: Any) -> Optional[str]:
        """Best-effort lookup of the agent who authored a Content row.

        The Content table stores ``agent_id`` (and ``created_by_agent_id``)
        as integer FKs; the package format expects the agent's slug. Falls
        back to None on miss.
        """
        from modules.models import Agent

        agent_id = getattr(content_row, "agent_id", None) or getattr(
            content_row, "created_by_agent_id", None
        )
        if not agent_id:
            return None
        try:
            agent = self.db.get(Agent, int(agent_id))
        except Exception:
            agent = None
        return getattr(agent, "slug", None) if agent else None

    def _extract_document_bodies(
        self,
        docs_dir: Path,
        ecosystem_id: int,
        rows: List[Any],
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Fetch each Content row's body via FileStorageService and write to disk.

        Returns the number of bodies successfully extracted. Failures
        (missing storage record, network error, non-UTF8 body) warn
        and are skipped; the document still appears in index.json.

        Uses asyncio.run to bridge the async FileStorageService into
        the sync exporter. One run per document keeps the loop simple;
        for huge ecosystems consider batching in a follow-up.
        """
        import asyncio

        from modules.services.file_storage_service import FileStorageService

        service = FileStorageService(self.db, ecosystem_id)
        extracted = 0
        for row in rows:
            filename = getattr(row, "filename", None) or f"content-{row.id}.md"
            category = getattr(row, "category", None) or "general"
            canonical_key = getattr(row, "path", None)
            if not canonical_key:
                warnings.append(
                    f"document body: id={row.id} {filename} has no storage key; skipped"
                )
                continue
            try:
                body_io = asyncio.run(service.download_file_by_key(canonical_key))
            except Exception as exc:
                warnings.append(
                    f"document body: id={row.id} {filename} download failed: {exc}"
                )
                continue
            if body_io is None:
                warnings.append(
                    f"document body: id={row.id} {filename} not found in storage"
                )
                continue
            try:
                payload = body_io.read()
                text = payload.decode("utf-8")
            except (UnicodeDecodeError, AttributeError) as exc:
                warnings.append(
                    f"document body: id={row.id} {filename} non-UTF8/binary; skipped ({exc})"
                )
                continue
            target = docs_dir / category / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            stats.files_written += 1
            extracted += 1
        return extracted

    def _write_jobs(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        ecosystem_slug: str,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write jobs.yaml from JobInstall + AgentJobAssignment rows.

        Tenant ecosystems rarely OWN job templates -- templates live in
        ``imports/packages/jobs/`` and the platform installs them per
        tenant. The original implementation queried
        ``JobTemplate.owner_ecosystem_id == ecosystem_id`` and found
        nothing for typical tenants (verified live on hipster-energy:
        0 owned templates, 17 installs, 101 assignments).

        The correct restoration unit is JobInstall + AgentJobAssignment,
        joined back to JobRelease (carrying the canonical manifest_json)
        and JobTemplate (for the human-readable display_name). The seeder
        at ``yaml_importer._import_jobs`` reads this shape directly.
        """
        from modules.models import (
            Agent,
            AgentJobAssignment,
            JobInstall,
            JobRelease,
            JobTemplate,
        )

        installs = (
            self.db.query(JobInstall)
            .filter(JobInstall.ecosystem_id == ecosystem_id)
            .all()
        )
        if not installs:
            return 0

        # Bulk-fetch the related releases and templates so we don't N+1.
        release_ids = {i.release_id for i in installs if i.release_id}
        releases = {
            r.id: r
            for r in (
                self.db.query(JobRelease)
                .filter(JobRelease.id.in_(release_ids))
                .all()
                if release_ids else []
            )
        }
        template_ids = {r.template_id for r in releases.values() if r.template_id}
        templates = {
            t.id: t
            for t in (
                self.db.query(JobTemplate)
                .filter(JobTemplate.id.in_(template_ids))
                .all()
                if template_ids else []
            )
        }

        # Per-install assignments -> agent slugs for seed_assignments.
        install_ids = [i.id for i in installs]
        assignments = (
            self.db.query(AgentJobAssignment)
            .filter(AgentJobAssignment.job_install_id.in_(install_ids))
            .all()
            if install_ids else []
        )
        agent_ids = {a.agent_id for a in assignments}
        agents_by_id = {
            a.id: a
            for a in (
                self.db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
                if agent_ids else []
            )
        }

        # Group assignments per install.
        assignments_by_install: Dict[int, List[Any]] = {}
        for assignment in assignments:
            assignments_by_install.setdefault(assignment.job_install_id, []).append(
                assignment
            )

        entries: List[Dict[str, Any]] = []
        for install in installs:
            release = releases.get(install.release_id) if install.release_id else None
            template = (
                templates.get(release.template_id)
                if release and release.template_id
                else None
            )
            if template is None:
                warnings.append(
                    f"jobs: install {install.id} has no resolvable template "
                    f"(release_id={install.release_id}); skipped"
                )
                continue

            entry: Dict[str, Any] = {
                "slug": template.slug,
                "display_name": getattr(template, "display_name", None) or template.slug,
            }
            if getattr(template, "description", None):
                entry["description"] = template.description
            if getattr(template, "category", None):
                entry["category"] = template.category
            if getattr(template, "visibility", None):
                entry["visibility"] = template.visibility
            if getattr(template, "assignability", None):
                entry["assignability"] = template.assignability

            # Carry the canonical manifest from the release so the importer
            # can reconstitute mcp_requirements, tool_policy, etc. without
            # having to look the standalone job package up by slug.
            if release and getattr(release, "manifest_json", None):
                manifest_json = release.manifest_json
                if isinstance(manifest_json, dict):
                    for key in (
                        "mcp_requirements",
                        "tool_policy",
                        "workflow_policy",
                        "required_capabilities",
                        "tags",
                        "scheduled_tasks",
                    ):
                        if manifest_json.get(key):
                            entry[key] = manifest_json[key]
            if release and getattr(release, "version", None):
                entry["version"] = release.version
            entry["is_published"] = bool(getattr(template, "is_published", False))

            # seed_installs: the importer treats this list of ecosystem slugs
            # as "install this job in each of these ecosystems". A per-tenant
            # export naturally always lists exactly this tenant.
            entry["seed_installs"] = [ecosystem_slug]

            # seed_assignments: which agents in this ecosystem have the job.
            install_assignments = assignments_by_install.get(install.id, [])
            seed_assignments: List[Dict[str, Any]] = []
            for assignment in install_assignments:
                agent = agents_by_id.get(assignment.agent_id)
                if not agent or not getattr(agent, "slug", None):
                    continue
                seed_assignments.append(
                    {
                        "ecosystem_slug": ecosystem_slug,
                        "agent_slug": agent.slug,
                    }
                )
            if seed_assignments:
                entry["seed_assignments"] = seed_assignments

            entries.append(entry)

        if not entries:
            return 0

        # Sort by slug for stable diffs across exports.
        entries.sort(key=lambda e: e["slug"])
        _write_yaml(ecosystem_root / "jobs.yaml", {"jobs": entries})
        stats.files_written += 1
        return len(entries)

    def _write_users(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        ecosystem_slug: str,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        from modules.models import User, UserEcosystemMembership

        memberships = (
            self.db.query(UserEcosystemMembership)
            .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
            .all()
        )
        if not memberships:
            return 0

        rows: List[Dict[str, Any]] = []
        for membership in memberships:
            try:
                user = self.db.get(User, int(membership.user_id))
            except Exception:
                user = None
            if user is None:
                warnings.append(
                    f"users: membership {membership.user_id} -> missing User row, skipped"
                )
                continue
            rows.append(self.build_user_yaml(user, membership, ecosystem_slug))

        if not rows:
            return 0

        _write_yaml(ecosystem_root / "users.yaml", rows)
        stats.files_written += 1
        return len(rows)

    # Conversation types that represent social rooms (forum / multi-agent
    # rooms surfaced through Agent Rooms). Mirrors the filter used by the
    # legacy YAMLEcosystemExporter._export_social_rooms_yaml.
    SOCIAL_ROOM_CONVERSATION_TYPES = (
        "mixed-group",
        "network-group",
        "supervised-group",
        "social-room",
    )

    def _write_social_rooms(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write social_rooms.yaml in the seed shape.

        Rooms live on the ``conversations`` table with a group-style
        ``conversation_type`` and a ``conversation_metadata["room"]`` blob
        (or top-level ``room_format`` / ``slug`` etc.) carrying the room
        identity. SocialRoomSubscription rows hold per-agent membership.

        This export is pragmatic: it carries the identifying + display
        fields (slug, display_name, description, tags, room_format,
        active_speaker_cap, conversation_type, is_public, scope,
        featured, is_system_room) plus the agent_subscriptions list.
        Per-subscription engagement tuning (event_triggers,
        ambient_engagement_rate, etc.) is intentionally NOT carried --
        those are operational tuning that the seeder restores from
        defaults; carrying them would couple migrated rooms to a
        specific stack's tuning history.
        """
        from modules.models import Agent, Conversation, SocialRoomSubscription

        rooms = (
            self.db.query(Conversation)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.conversation_type.in_(self.SOCIAL_ROOM_CONVERSATION_TYPES),
            )
            .all()
        )
        if not rooms:
            return 0

        # Only export rooms that LOOK like seeded rooms -- runtime group
        # conversations (ad-hoc agent-agent calls etc.) share the same
        # conversation_type. The metadata marker is the discriminant.
        seed_rooms = [r for r in rooms if self._looks_like_seed_room(r)]
        if not seed_rooms:
            return 0

        # Bulk-fetch subscriptions + agents to avoid N+1.
        room_ids = [r.id for r in seed_rooms]
        subscriptions = (
            self.db.query(SocialRoomSubscription)
            .filter(SocialRoomSubscription.conversation_id.in_(room_ids))
            .all()
        )
        agent_ids = {s.agent_id for s in subscriptions}
        agents_by_id = {
            a.id: a
            for a in (
                self.db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
                if agent_ids else []
            )
        }
        subs_by_room: Dict[int, List[Any]] = {}
        for sub in subscriptions:
            subs_by_room.setdefault(sub.conversation_id, []).append(sub)

        entries: List[Dict[str, Any]] = []
        for room in seed_rooms:
            entry = self.build_social_room_yaml(
                room,
                subs_by_room.get(room.id, []),
                agents_by_id,
            )
            if entry is None:
                warnings.append(
                    f"social_rooms: conversation {room.id} has no resolvable slug; skipped"
                )
                continue
            entries.append(entry)

        if not entries:
            return 0

        entries.sort(key=lambda e: e["slug"])
        _write_yaml(ecosystem_root / "social_rooms.yaml", entries)
        stats.files_written += 1
        return len(entries)

    @staticmethod
    def _looks_like_seed_room(room: Any) -> bool:
        """A heuristic to separate seeded rooms from ad-hoc group conversations.

        Seeded rooms carry a marker in ``conversation_metadata`` -- either a
        ``room`` blob (the canonical Agent Rooms shape), an
        ``is_social_room`` flag, or a top-level ``room_format`` /
        ``slug``. Ad-hoc agent-agent group conversations have none of
        these.
        """
        metadata = getattr(room, "conversation_metadata", None) or {}
        if not isinstance(metadata, dict):
            return False
        if metadata.get("room"):
            return True
        if metadata.get("is_social_room"):
            return True
        if metadata.get("room_format"):
            return True
        if metadata.get("slug"):
            return True
        return False

    def _write_content_categories(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write content_categories.yaml in the seed shape.

        Mirrors the shape used by every existing seed at
        ``imports/packages/platform/ecosystems/{slug}/content_categories.yaml``
        -- a single ``{"categories": [...]}`` mapping. Each entry carries
        the display metadata (name, description, icon, color) plus the
        flags that drive UI ordering and visibility
        (display_order, is_public, is_system, default_rag_enabled).

        Tenants frequently have zero ContentCategory rows (their Content
        rows just carry a category string), in which case this writes
        nothing -- empty seed files would confuse the importer.
        """
        from modules.models import ContentCategory

        categories = (
            self.db.query(ContentCategory)
            .filter(ContentCategory.ecosystem_id == ecosystem_id)
            .order_by(ContentCategory.display_order.asc().nullslast(),
                      ContentCategory.slug.asc())
            .all()
        )
        if not categories:
            return 0

        entries = [self.build_content_category_yaml(cat) for cat in categories]
        _write_yaml(
            ecosystem_root / "content_categories.yaml",
            {"categories": entries},
        )
        stats.files_written += 1
        return len(entries)

    def _write_prompt_templates(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write prompt_templates.yaml in the seed shape.

        Mirrors the format at
        ``imports/packages/platform/ecosystems/{slug}/prompt_templates.yaml``
        -- a top-level list of templates with template_key, name,
        description (optional), template_type (optional), content,
        variables (optional). Only emits ecosystem-scoped rows
        (``ecosystem_id == target``); system defaults (where
        ``ecosystem_id IS NULL``) cascade automatically on the target
        stack and shouldn't be re-exported per tenant.
        """
        from modules.models import SystemPromptTemplate

        templates = (
            self.db.query(SystemPromptTemplate)
            .filter(SystemPromptTemplate.ecosystem_id == ecosystem_id)
            .order_by(SystemPromptTemplate.template_key.asc())
            .all()
        )
        if not templates:
            return 0

        entries = [self.build_prompt_template_yaml(t) for t in templates]
        _write_yaml(ecosystem_root / "prompt_templates.yaml", entries)
        stats.files_written += 1
        return len(entries)

    def _write_ecosystem_tools(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write ecosystem_tools.yaml from MCPServerInstance rows.

        Captures per-ecosystem MCP server bindings: which platform-level
        MCPServerDefinition is installed for this tenant, its instance
        name, container hint, and any oauth_status / capability_metadata
        the runtime maintains. Excludes credentials -- those flow
        through required_secrets.json. Empty list -> file omitted.
        """
        from modules.models import MCPServerDefinition, MCPServerInstance

        instances = (
            self.db.query(MCPServerInstance)
            .filter(MCPServerInstance.ecosystem_id == ecosystem_id)
            .order_by(MCPServerInstance.instance_name.asc())
            .all()
        )
        if not instances:
            return 0

        # Bulk-fetch definitions for slug resolution (the seeder keys by
        # definition name, not numeric id).
        def_ids = {i.definition_id for i in instances if i.definition_id}
        defs_by_id = {
            d.id: d
            for d in (
                self.db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id.in_(def_ids))
                .all()
                if def_ids else []
            )
        }

        entries = [
            self.build_ecosystem_tool_yaml(inst, defs_by_id.get(inst.definition_id))
            for inst in instances
        ]
        entries = [e for e in entries if e is not None]
        if not entries:
            return 0

        _write_yaml(ecosystem_root / "ecosystem_tools.yaml", {"instances": entries})
        stats.files_written += 1
        return len(entries)

    def _write_skills(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write per-ecosystem skills into ``skills/{category}/{slug}.yaml``.

        Mirrors the seed layout at
        ``imports/packages/platform/ecosystems/{slug}/skills/...`` so
        the yaml_seeder picks them up at install time. Only includes
        Skill rows owned by this ecosystem (``ecosystem_id == target``);
        system skills cascade from admin and shouldn't be re-exported.
        """
        from modules.models import Skill

        skills = (
            self.db.query(Skill)
            .filter(Skill.ecosystem_id == ecosystem_id)
            .filter(Skill.is_system == False)  # noqa: E712
            .order_by(Skill.category.asc(), Skill.slug.asc())
            .all()
        )
        if not skills:
            return 0

        skills_dir = ecosystem_root / "skills"
        for skill in skills:
            entry = self.build_skill_yaml(skill)
            category = entry.get("category") or "general"
            cat_dir = skills_dir / category
            _write_yaml(cat_dir / f"{skill.slug}.yaml", entry)
            stats.files_written += 1

        return len(skills)

    def _write_workflows(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write per-ecosystem workflows into ``workflows/{slug}.yaml``.

        Mirrors the seed layout that seed_ecosystem_workflows reads.
        Excludes system workflows (those cascade from admin) and only
        emits rows owned by this ecosystem.
        """
        from modules.models import LangGraphWorkflow

        workflows = (
            self.db.query(LangGraphWorkflow)
            .filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)
            .filter(LangGraphWorkflow.is_system == False)  # noqa: E712
            .order_by(LangGraphWorkflow.slug.asc())
            .all()
        )
        if not workflows:
            return 0

        wf_dir = ecosystem_root / "workflows"
        for wf in workflows:
            entry = self.build_workflow_yaml(wf)
            _write_yaml(wf_dir / f"{wf.slug}.yaml", entry)
            stats.files_written += 1

        return len(workflows)

    def _write_runtime_data(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> None:
        """Stream runtime data into ``runtime/*.jsonl`` via RuntimeDataExporter.

        Off by default -- runtime data is bulky and the existing
        ``modules.export.tenant_state_export`` pair is the canonical path
        for full operational state. Enable when you want a single
        self-contained package with both seed config and runtime data.

        Files produced under ``runtime/``: conversations.jsonl,
        messages.jsonl, memories.jsonl, social_posts.jsonl,
        social_reactions.jsonl, workflow_executions.jsonl.

        Embeddings are emitted alongside memory text -- on import,
        ``tenant_state_import.memory_embedding_mode`` controls whether
        the target stack keeps them or re-embeds.
        """
        from modules.export.runtime_data_export import (
            RuntimeDataExporter,
            RuntimeExportOptions,
        )

        runtime_dir = ecosystem_root / "runtime"
        runtime_options = RuntimeExportOptions(
            include_memories=True,
            include_social=True,
            include_workflows=True,
            include_analytics=False,  # analytics are operational, not portable
            redact_pii=self.options.redact_pii,
        )
        # RLS-forced tables (agent_memories + memory_*) are invisible to the app
        # DB role without tenant context — a plain SessionLocal here would
        # silently export ZERO memories while still reporting success. The
        # package exporter filters every table by explicit ecosystem_id, so
        # reading runtime data under the admin (BYPASSRLS) role is safe and
        # captures memories correctly. Mirrors tenant_state_export, which uses
        # AdminSessionLocal for _export_memories.
        from modules.database import AdminSessionLocal

        runtime_db = AdminSessionLocal()
        try:
            runtime_exporter = RuntimeDataExporter(
                runtime_db, ecosystem_id, runtime_dir, runtime_options
            )
            runtime_stats = runtime_exporter.export_all()
        finally:
            runtime_db.close()

        # Roll up into our stats so the manifest carries the totals.
        stats.conversations = runtime_stats.conversations
        stats.messages = runtime_stats.messages
        stats.memories = runtime_stats.memories
        stats.social_posts = runtime_stats.social_posts
        stats.workflow_executions = runtime_stats.workflow_executions
        # Count each JSONL we actually wrote -- this is approximate;
        # RuntimeExportStats doesn't expose a files_written count.
        for jsonl in runtime_dir.glob("*.jsonl"):
            if jsonl.is_file():
                stats.files_written += 1
        if runtime_stats.errors:
            for err in runtime_stats.errors:
                warnings.append(f"runtime: {err}")

    def _write_required_secrets(
        self,
        ecosystem_root: Path,
        ecosystem_id: int,
        ecosystem_slug: str,
        stats: EcosystemPackageExportStats,
        warnings: List[str],
    ) -> int:
        """Write required_secrets.json -- KEY NAMES ONLY, never values.

        ``ecosystem_secrets.encrypted_value`` is Fernet ciphertext bound to
        the source stack's ``APP_SECRET``; ciphertext cannot decrypt on a
        target stack with a different secret. Rather than re-encrypting at
        export time (a credential decision that belongs to the operator,
        not the exporter) this sidecar lists what the target stack needs
        and the operator re-enters values there.

        See docs/architecture/ECOSYSTEM_PACKAGE_EXPORT.md for the recovery
        flow.
        """
        from modules.models import EcosystemSecret

        secrets = (
            self.db.query(EcosystemSecret)
            .filter(EcosystemSecret.ecosystem_id == ecosystem_id)
            .order_by(EcosystemSecret.secret_key.asc())
            .all()
        )
        listing = self.build_required_secrets_list(secrets, ecosystem_slug)

        path = ecosystem_root / "required_secrets.json"
        _write_json(path, listing)
        stats.files_written += 1

        if listing["secrets_required"]:
            warnings.append(
                f"required_secrets.json lists {len(listing['secrets_required'])} "
                "secret KEYS that must be re-entered on the target stack -- "
                "values were intentionally NOT exported"
            )

        return len(listing["secrets_required"])

    def _write_manifest(
        self,
        package_root: Path,
        package_id: str,
        ecosystem: Any,
        stats: EcosystemPackageExportStats,
    ) -> Path:
        manifest = self.build_manifest(package_id, ecosystem, stats)
        path = package_root / "manifest.json"
        _write_json(path, manifest)
        stats.files_written += 1
        return path

    # ------------------------------------------------------------------
    # Builders (pure functions; testable without writing files)
    # ------------------------------------------------------------------

    def build_ecosystem_yaml(self, ecosystem: Any) -> Dict[str, Any]:
        """Project an Ecosystem ORM row onto the ecosystem.yaml shape.

        Only fields in :data:`ECOSYSTEM_YAML_FIELDS` are emitted. Empty
        dicts/lists are kept (the importer uses them as override signals).
        ``None`` values are dropped to keep the YAML readable.

        Also resolves ``primary_agent_id`` (numeric FK, not portable)
        into ``primary_agent_name`` + ``primary_agent_slug`` so the
        platform validator at :func:`modules.schema_definitions.SchemaDefinitions.get_ecosystem_schema`
        is satisfied -- ``primary_agent_name`` is in its required-fields
        list and an export missing it fails install at the validation
        gate before any rows are touched.
        """
        out: Dict[str, Any] = {}
        for field_name in ECOSYSTEM_YAML_FIELDS:
            value = getattr(ecosystem, field_name, None)
            if value is None:
                continue
            out[field_name] = value

        # Redact contact_email under PII mode -- matches the algorithm used
        # by ecosystem_export.py:_maybe_redact (first two chars + ***@domain).
        if self.options.redact_pii and out.get("contact_email"):
            out["contact_email"] = _redact_email(out["contact_email"])

        primary_agent_id = getattr(ecosystem, "primary_agent_id", None)
        if primary_agent_id is not None and self.db is not None:
            try:
                from modules.models import Agent
                agent = self.db.get(Agent, int(primary_agent_id))
            except Exception:
                agent = None
            if agent is not None:
                # primary_agent_name is REQUIRED by the platform validator;
                # primary_agent_slug mirrors the seed shape so the seeder
                # can rewire the FK on install.
                name = getattr(agent, "name", None)
                slug = getattr(agent, "slug", None)
                if name:
                    out["primary_agent_name"] = name
                if slug:
                    out["primary_agent_slug"] = slug

        return out

    def build_social_room_yaml(
        self,
        room: Any,
        subscriptions: List[Any],
        agents_by_id: Dict[int, Any],
    ) -> Optional[Dict[str, Any]]:
        """Project a Conversation room + its subscriptions onto the seed shape.

        Returns None if the room has no resolvable slug -- a room without
        a stable identifier cannot round-trip and shouldn't ship.
        """
        metadata = getattr(room, "conversation_metadata", None) or {}
        if not isinstance(metadata, dict):
            metadata = {}
        room_meta = metadata.get("room") if isinstance(metadata.get("room"), dict) else {}

        # Slug resolution: explicit room.slug -> metadata.slug ->
        # metadata.room.slug. No fallback to room.id -- numeric ids don't
        # round-trip stably across stacks.
        slug = (
            metadata.get("slug")
            or room_meta.get("slug")
        )
        if not slug:
            return None

        display_name = (
            getattr(room, "title", None)
            or metadata.get("display_name")
            or room_meta.get("display_name")
            or slug
        )

        entry: Dict[str, Any] = {
            "slug": slug,
            "display_name": display_name,
        }

        description = (
            metadata.get("description")
            or room_meta.get("description")
        )
        if description:
            entry["description"] = description

        tags = metadata.get("tags") or room_meta.get("tags")
        if tags:
            entry["tags"] = list(tags) if isinstance(tags, (list, tuple)) else [tags]

        room_format = room_meta.get("room_format") or metadata.get("room_format")
        if room_format:
            entry["room_format"] = room_format
        active_speaker_cap = (
            room_meta.get("active_speaker_cap") or metadata.get("active_speaker_cap")
        )
        if active_speaker_cap is not None:
            entry["active_speaker_cap"] = active_speaker_cap

        conversation_type = getattr(room, "conversation_type", None)
        if conversation_type:
            entry["conversation_type"] = conversation_type

        # Visibility flags. Default is_public True so a room missing the
        # explicit flag still surfaces; the importer can override.
        is_public = metadata.get("is_public", room_meta.get("is_public", True))
        entry["is_public"] = bool(is_public)

        scope = metadata.get("scope") or room_meta.get("scope")
        if scope:
            entry["scope"] = scope

        for flag in ("featured", "is_system_room"):
            value = metadata.get(flag, room_meta.get(flag))
            if value is not None:
                entry[flag] = bool(value)

        # agent_subscriptions: per-agent membership. Skipped engagement
        # tuning by design -- see _write_social_rooms docstring.
        agent_subs: List[Dict[str, Any]] = []
        for sub in subscriptions:
            agent = agents_by_id.get(sub.agent_id)
            if not agent or not getattr(agent, "slug", None):
                continue
            sub_entry: Dict[str, Any] = {
                "agent_slug": agent.slug,
                "role": getattr(sub, "role", "participant") or "participant",
            }
            if sub_entry["role"] == "facilitator":
                sub_entry["is_facilitator"] = True
            if not getattr(sub, "is_active", True):
                sub_entry["is_active"] = False
            agent_subs.append(sub_entry)
        if agent_subs:
            entry["agent_subscriptions"] = agent_subs

        return entry

    def build_prompt_template_yaml(self, template):
        """Project a SystemPromptTemplate row onto the seed YAML shape.

        Required: template_key, name, content. Optional: template_type,
        description, variables, is_system_template.
        """
        out = {
            "template_key": getattr(template, "template_key", None),
            "name": getattr(template, "name", None),
        }
        for field_name in (
            "template_type", "description", "variables", "is_system_template",
        ):
            value = getattr(template, field_name, None)
            if value is None or value == "":
                continue
            out[field_name] = value
        content = getattr(template, "content", None)
        if content:
            out["content"] = content
        return out

    def build_ecosystem_tool_yaml(self, instance, definition):
        """Project an MCPServerInstance row + its definition onto YAML.

        Returns None when no resolvable definition slug is available --
        an instance without a definition name can't round-trip.
        """
        if definition is None:
            return None
        definition_name = getattr(definition, "name", None)
        if not definition_name:
            return None
        out = {
            "definition_name": definition_name,
            "instance_name": getattr(instance, "instance_name", None) or definition_name,
        }
        display_name = getattr(definition, "display_name", None)
        if display_name:
            out["display_name"] = display_name

        for src_field, out_field in (
            ("enabled", "enabled"),
            ("status", "status"),
            ("scope", "scope"),
            ("container_name", "container_name"),
            ("oauth_status", "oauth_status"),
            ("capability_metadata", "capability_metadata"),
        ):
            value = getattr(instance, src_field, None)
            if value is None or value == "":
                continue
            out[out_field] = value
        return out

    def build_skill_yaml(self, skill):
        """Project a Skill row onto the seed YAML shape.

        Mirrors imports/packages/platform/ecosystems/admin/skills/*.yaml.
        Optional fields are dropped when None/empty.
        """
        out = {
            "slug": getattr(skill, "slug", None),
            "name": getattr(skill, "name", None),
        }
        for field_name in (
            "description", "category", "prompt_template",
            "input_schema", "output_schema", "output_format",
            "required_tools", "required_capabilities",
            "visibility", "tags", "icon", "is_active",
            "is_published", "fork_policy", "version", "author",
        ):
            value = getattr(skill, field_name, None)
            if value is None or value == "" or value == [] or value == {}:
                continue
            out[field_name] = value
        # Source-tracking for external-registry skills (so re-imported
        # skills carry their origin across stacks).
        source_registry = getattr(skill, "source_registry", None)
        if source_registry:
            source_block = {
                "registry": source_registry,
                "slug": getattr(skill, "source_slug", out["slug"]),
            }
            version = getattr(skill, "source_version", None)
            if version:
                source_block["version"] = version
            out["source"] = source_block
        return out

    def build_workflow_yaml(self, workflow):
        """Project a LangGraphWorkflow row onto the seed YAML shape."""
        out = {
            "slug": getattr(workflow, "slug", None),
            "name": getattr(workflow, "name", None),
        }
        for field_name in (
            "description", "workflow_category", "schedule_cron",
            "reactflow_definition", "langgraph_definition",
            "input_schema", "output_schema",
            "is_active", "is_public", "timeout_seconds",
            "max_retries", "conversation_integration",
            "can_be_called_as_subworkflow", "version",
        ):
            value = getattr(workflow, field_name, None)
            if value is None or value == "" or value == [] or value == {}:
                continue
            out[field_name] = value
        return out

    def build_content_category_yaml(self, category: Any) -> Dict[str, Any]:
        """Project a ContentCategory row onto the seed YAML shape.

        Matches the entry shape in
        ``imports/packages/platform/ecosystems/admin/content_categories.yaml``.
        Optional fields are emitted only when populated to keep the file
        diff-friendly.
        """
        out: Dict[str, Any] = {
            "slug": getattr(category, "slug", None),
            "name": getattr(category, "name", None),
        }
        for field_name in (
            "description", "icon", "color",
            "is_public", "is_system", "display_order",
            "default_rag_enabled",
        ):
            value = getattr(category, field_name, None)
            if value is None or value == "":
                continue
            out[field_name] = value
        return out

    def build_required_secrets_list(
        self,
        secrets: List[Any],
        ecosystem_slug: str,
    ) -> Dict[str, Any]:
        """Project EcosystemSecret rows onto the required_secrets.json shape.

        Values are NEVER included. The sidecar exists so an operator on
        the target stack can re-enter each secret via the
        UnifiedCredentialService instead of trying to transport
        APP_SECRET-bound ciphertext across stacks.
        """
        entries: List[Dict[str, Any]] = []
        for secret in secrets:
            entry: Dict[str, Any] = {
                "secret_key": getattr(secret, "secret_key", None),
            }
            metadata = getattr(secret, "secret_metadata", None)
            if metadata:
                entry["metadata"] = metadata
            expires_at = getattr(secret, "expires_at", None)
            if expires_at is not None:
                entry["expires_at"] = (
                    expires_at.isoformat()
                    if hasattr(expires_at, "isoformat")
                    else str(expires_at)
                )
            version = getattr(secret, "version", None)
            if version is not None:
                entry["version"] = int(version)
            entries.append(entry)

        return {
            "format_version": FORMAT_VERSION,
            "ecosystem_slug": ecosystem_slug,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "policy": (
                "Encrypted values are intentionally omitted. Source ciphertext "
                "is bound to the source stack's APP_SECRET and cannot decrypt "
                "elsewhere. Re-enter each key on the target stack via the "
                "UnifiedCredentialService (e.g. POST /api/ecosystems/{id}/secrets)."
            ),
            "secrets_required": entries,
        }

    def build_user_yaml(
        self,
        user: Any,
        membership: Any,
        ecosystem_slug: str,
    ) -> Dict[str, Any]:
        """Project a User + its UserEcosystemMembership onto users.yaml shape.

        Matches the seed format at
        ``imports/packages/platform/ecosystems/{slug}/users.yaml``:

        * ``email`` and ``username`` are required identity columns.
        * ``hashed_password`` is intentionally blank -- accounts move with
          their identity, never with their password material. SSO/OIDC
          attaches to these accounts by matching email on the target stack.
        * ``role`` is the per-ecosystem membership role.
        * ``ecosystem_name`` carries the slug (the seeder treats this key
          as a slug-keyed lookup; matches the AgentSnapshot quirk).
        """
        email = getattr(user, "email", None)
        if email and self.options.redact_pii:
            email = _redact_email(email)

        out: Dict[str, Any] = {
            "email": email,
            "username": getattr(user, "username", None),
            "hashed_password": "",
            "is_active": bool(getattr(user, "is_active", True)),
            "is_superuser": bool(getattr(user, "is_superuser", False)),
            "role": getattr(membership, "role", None),
            "ecosystem_name": ecosystem_slug,
        }
        for field_name in USER_YAML_FIELDS:
            value = getattr(user, field_name, None)
            if value is None or value == "":
                continue
            out[field_name] = value
        return out

    def build_agent_yaml(self, agent: Any) -> Dict[str, Any]:
        """Project an Agent ORM row onto the agents/{slug}.yaml shape.

        Delegates to :class:`modules.snapshots.AgentSnapshot` which is the
        single source of truth for the export shape -- this keeps the
        exporter in lockstep with the import reader's expectations and the
        legacy AgentExporter byte-format pinned by snapshot tests.
        """
        from modules.snapshots import AgentSnapshot

        snap = AgentSnapshot.build_minimal(self.db, agent)
        return snap.to_export_dict(redact_pii=self.options.redact_pii)

    def build_manifest(
        self,
        package_id: str,
        ecosystem: Any,
        stats: EcosystemPackageExportStats,
    ) -> Dict[str, Any]:
        return {
            "format_version": FORMAT_VERSION,
            "package_id": package_id,
            "display_name": getattr(ecosystem, "name", None) or ecosystem.slug,
            "description": (
                self.options.description_override
                or f"Exported package for ecosystem '{ecosystem.slug}'"
            ),
            "version": PACKAGE_VERSION,
            "package_type": "ecosystem",
            "author": self.options.author,
            "license": self.options.license,
            "created_at": datetime.now(timezone.utc).date().isoformat(),
            "ecosystems": [ecosystem.slug],
            "components": {
                "ecosystems": stats.ecosystems,
                "agents": stats.agents,
                "documents": stats.documents,
                "jobs": stats.jobs,
                "users": stats.users,
                "content_categories": stats.content_categories,
                "social_rooms": stats.social_rooms,
                "prompt_templates": stats.prompt_templates,
                "ecosystem_tools": stats.ecosystem_tools,
                "skills": stats.skills,
                "workflows": stats.workflows,
                "required_secrets": stats.required_secrets,
                "runtime_conversations": stats.conversations,
                "runtime_messages": stats.messages,
                "runtime_memories": stats.memories,
                "runtime_social_posts": stats.social_posts,
                "runtime_workflow_executions": stats.workflow_executions,
                "document_bodies": stats.document_bodies,
            },
            "tags": ["export", "ecosystem"],
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _default_package_id(ecosystem_slug: str) -> str:
        # Timestamp uses UTC seconds, no microseconds -- short enough to
        # paste into a shell and stable across the export run.
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return f"ecosystem-{ecosystem_slug}-{ts}"


# ----------------------------------------------------------------------
# Module-level convenience function (mirrors the pattern in
# modules.export.package_export for CLI parity)
# ----------------------------------------------------------------------


def export_ecosystem_package(
    db: Session,
    ecosystem_id: int,
    output_dir: str = "logs/exports/packages",
    options: Optional[EcosystemPackageExportOptions] = None,
) -> EcosystemPackageExportResult:
    return EcosystemPackageExporter(db, output_dir, options).export(ecosystem_id)


# ----------------------------------------------------------------------
# Filesystem helpers (small enough not to warrant a separate module)
# ----------------------------------------------------------------------


def _write_yaml(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(
            data,
            fh,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=120,
        )


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False, default=str)


def bundle_package(
    package_dir: Path,
    output_zip: Optional[Path] = None,
    bundle_name: Optional[str] = None,
) -> Path:
    """Wrap a single-ecosystem package directory into the
    EcosystemImporter-compatible ZIP layout.

    The exporter writes ``{output_dir}/{package_id}/manifest.json +
    ecosystems/{slug}/...``. The platform's existing
    :class:`modules.services.ecosystem_importer.EcosystemImporter`
    expects a ZIP whose root directory contains
    ``packages/platform/`` carrying that same shape. This helper does
    the wrap + zip in one call so the round-trip driver doesn't have
    to know the importer's directory contract.

    Args:
        package_dir: Path to a package directory written by
            :meth:`EcosystemPackageExporter.export`. Must contain
            ``manifest.json``.
        output_zip: Destination ZIP path. Defaults to
            ``{package_dir}.zip`` (sibling of the package directory).
        bundle_name: Name of the root directory inside the ZIP.
            Defaults to ``package_dir.name``. The ZIP unpacker uses
            this to anchor the extracted tree.

    Returns:
        Path to the written ZIP.

    Raises:
        FileNotFoundError: if ``package_dir`` doesn't exist or has no
            ``manifest.json`` (the importer rejects bundles without it).
    """
    import zipfile

    package_dir = Path(package_dir)
    if not package_dir.is_dir():
        raise FileNotFoundError(f"package directory not found: {package_dir}")
    if not (package_dir / "manifest.json").is_file():
        raise FileNotFoundError(
            f"package directory is missing manifest.json: {package_dir}"
        )

    bundle_name = bundle_name or package_dir.name
    output_zip = Path(output_zip) if output_zip else package_dir.with_suffix(".zip")
    output_zip.parent.mkdir(parents=True, exist_ok=True)

    # Walk the package directory and write each file under the bundle
    # prefix. ZIP entries use forward slashes per spec; on Windows the
    # extraction stays consistent.
    prefix = f"{bundle_name}/packages/platform/"
    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for src_path in sorted(package_dir.rglob("*")):
            if not src_path.is_file():
                continue
            rel = src_path.relative_to(package_dir).as_posix()
            zf.write(src_path, prefix + rel)

    logger.info("bundled package %s -> %s", package_dir, output_zip)
    return output_zip


def _redact_email(value: str) -> str:
    parts = str(value).split("@")
    if len(parts) != 2:
        return value
    local, domain = parts
    return f"{local[:2]}***@{domain}"


__all__ = [
    "bundle_package",
    "ECOSYSTEM_YAML_FIELDS",
    "USER_YAML_FIELDS",
    "EcosystemPackageExportOptions",
    "EcosystemPackageExportResult",
    "EcosystemPackageExportStats",
    "EcosystemPackageExporter",
    "export_ecosystem_package",
    "FORMAT_VERSION",
    "PACKAGE_VERSION",
]


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------


def _build_argument_parser() -> argparse.ArgumentParser:
    """Return the argument parser. Split out so tests can introspect it."""
    parser = argparse.ArgumentParser(
        description=(
            "Export an ecosystem as an installable package directory matching "
            "the import package format (PackageReader-compatible)."
        )
    )
    parser.add_argument(
        "--ecosystem-id", "-e",
        type=int,
        required=True,
        help="Numeric id of the ecosystem to export",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default="logs/exports/packages",
        help="Directory where the package is written (default: logs/exports/packages)",
    )
    parser.add_argument(
        "--package-id",
        default=None,
        help="Override the auto-generated package id (default: ecosystem-{slug}-{ts})",
    )
    parser.add_argument(
        "--no-agents", action="store_true",
        help="Skip agents/{slug}.yaml export",
    )
    parser.add_argument(
        "--no-documents", action="store_true",
        help="Skip documents/index.json export",
    )
    parser.add_argument(
        "--no-jobs", action="store_true",
        help="Skip jobs.yaml export",
    )
    parser.add_argument(
        "--no-users", action="store_true",
        help="Skip users.yaml export",
    )
    parser.add_argument(
        "--no-content-categories", action="store_true",
        help="Skip content_categories.yaml export",
    )
    parser.add_argument(
        "--no-social-rooms", action="store_true",
        help="Skip social_rooms.yaml export",
    )
    parser.add_argument(
        "--no-prompt-templates", action="store_true",
        help="Skip prompt_templates.yaml export",
    )
    parser.add_argument(
        "--no-ecosystem-tools", action="store_true",
        help="Skip ecosystem_tools.yaml export",
    )
    parser.add_argument(
        "--no-skills", action="store_true",
        help="Skip per-ecosystem skills/ export",
    )
    parser.add_argument(
        "--no-workflows", action="store_true",
        help="Skip per-ecosystem workflows/ export",
    )
    parser.add_argument(
        "--include-runtime", action="store_true",
        help=(
            "Also stream runtime data (conversations/messages/memories/"
            "social posts/workflow runs) as JSONL under runtime/. "
            "Off by default -- bulky; use tenant_state_export for full state."
        ),
    )
    parser.add_argument(
        "--bundle", action="store_true",
        help=(
            "After writing the package directory, also produce a "
            "single ZIP file in the EcosystemImporter-compatible layout "
            "({pkg}/packages/platform/...). Path is printed at the end "
            "of the run."
        ),
    )
    parser.add_argument(
        "--include-document-bodies", action="store_true",
        help=(
            "Fetch each Content row's body via FileStorageService and "
            "write to documents/{category}/{filename}. Off by default -- "
            "storage I/O is slow; relies on the target stack's seed tree "
            "to supply bodies otherwise."
        ),
    )
    parser.add_argument(
        "--no-required-secrets", action="store_true",
        help=(
            "Skip required_secrets.json sidecar. Default is to write it; "
            "values are never exported"
        ),
    )
    parser.add_argument(
        "--redact-pii", action="store_true",
        help="Mask email addresses in ecosystem.yaml / users.yaml",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point. Returns the exit code.

    Usage::

        docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_package_export \\
            --ecosystem-id 1 \\
            --output-dir logs/exports/packages
    """
    args = _build_argument_parser().parse_args(argv)

    from modules.database import SessionLocal

    options = EcosystemPackageExportOptions(
        include_agents=not args.no_agents,
        include_documents=not args.no_documents,
        include_jobs=not args.no_jobs,
        include_users=not args.no_users,
        include_content_categories=not args.no_content_categories,
        include_social_rooms=not args.no_social_rooms,
        include_prompt_templates=not args.no_prompt_templates,
        include_ecosystem_tools=not args.no_ecosystem_tools,
        include_skills=not args.no_skills,
        include_workflows=not args.no_workflows,
        include_runtime=args.include_runtime,
        include_document_bodies=args.include_document_bodies,
        include_required_secrets=not args.no_required_secrets,
        redact_pii=args.redact_pii,
        package_id_override=args.package_id,
    )

    db = SessionLocal()
    try:
        result = EcosystemPackageExporter(db, args.output_dir, options).export(
            args.ecosystem_id
        )
    finally:
        db.close()

    # Optional ZIP bundle in the EcosystemImporter-compatible layout.
    bundle_path: Optional[Path] = None
    if result.success and args.bundle and result.package_path:
        try:
            bundle_path = bundle_package(Path(result.package_path))
        except Exception as exc:  # pragma: no cover - exercised in tests
            logger.exception("bundle step failed")
            result.warnings.append(f"bundle: {exc}")

    bar = "=" * 60
    print(bar)
    print(f"ECOSYSTEM PACKAGE EXPORT (ecosystem_id={args.ecosystem_id})")
    print(bar)
    print(f"  Success:          {result.success}")
    print(f"  Package path:     {result.package_path}")
    print(f"  Manifest path:    {result.manifest_path}")
    print(f"  Agents:           {result.stats.agents}")
    print(f"  Documents:        {result.stats.documents}")
    print(f"  Jobs:             {result.stats.jobs}")
    print(f"  Users:            {result.stats.users}")
    print(f"  Content categories: {result.stats.content_categories}")
    print(f"  Social rooms:     {result.stats.social_rooms}")
    print(f"  Prompt templates: {result.stats.prompt_templates}")
    print(f"  Ecosystem tools:  {result.stats.ecosystem_tools}")
    print(f"  Skills:           {result.stats.skills}")
    print(f"  Workflows:        {result.stats.workflows}")
    if result.stats.document_bodies:
        print(f"  Document bodies:  {result.stats.document_bodies}")
    if result.stats.conversations or result.stats.memories:
        print(f"  Conversations:    {result.stats.conversations}")
        print(f"  Messages:         {result.stats.messages}")
        print(f"  Memories:         {result.stats.memories}")
        print(f"  Social posts:     {result.stats.social_posts}")
        print(f"  Workflow runs:    {result.stats.workflow_executions}")
    print(f"  Required secrets: {result.stats.required_secrets}")
    print(f"  Files written:    {result.stats.files_written}")
    print(f"  Duration:         {result.duration_seconds:.2f}s")

    if result.warnings:
        print("\n  Warnings:")
        for warning in result.warnings:
            print(f"    - {warning}")

    if result.errors:
        print("\n  Errors:")
        for error in result.errors:
            print(f"    - {error}")

    if bundle_path is not None:
        print(f"  Bundle ZIP:       {bundle_path}")
    print()
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
