"""
Ecosystem Importer Service

Handles importing ecosystems from ZIP files containing package-based configuration data.
This allows superusers to import new ecosystems after the initial system deployment.
"""

import json
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import yaml

from sqlalchemy.orm import Session

from modules.import_package import PackageReader
from modules.yaml_importer import YAMLImporter
from modules.yaml_seeder import YAMLSeeder
from modules.data_validator import DataValidator
from modules.models import Ecosystem

logger = logging.getLogger(__name__)


class EcosystemImportError(Exception):
    """Exception raised during ecosystem import."""
    pass


class EcosystemImporter:
    """
    Handles importing ecosystems from package bundles.

    Expected ZIP structure:
    bundle-name/
        packages/
            platform/
                manifest.json
                ecosystems/
                    my-ecosystem/
                        ecosystem.yaml
                        users.yaml                # Optional
                        social_rooms.yaml         # Optional
                        content_categories.yaml   # Optional
                        ecosystem_tools.yaml      # Optional
                        documents/                # Optional
            agents/                              # Optional standalone agent packages
            jobs/                                # Optional standalone job packages
            skills/                              # Optional standalone skill packages
            workflows/                           # Optional standalone workflow packages
            content/                             # Optional standalone content packages
    """

    def __init__(self, db: Session):
        self.db = db
        self.validator = DataValidator()

    def _extract_bundle_root(self, temp_dir: str) -> Path:
        extracted_dirs = [d for d in os.listdir(temp_dir) if os.path.isdir(os.path.join(temp_dir, d))]
        if not extracted_dirs:
            raise EcosystemImportError("No directory found after extraction")
        if len(extracted_dirs) > 1:
            raise EcosystemImportError(
                f"ZIP should contain exactly one root directory, found: {sorted(extracted_dirs)}"
            )
        return Path(temp_dir) / extracted_dirs[0]

    def _build_package_paths(self, bundle_root: Path) -> Tuple[Path, Path]:
        packages_dir = bundle_root / "packages"
        platform_path = packages_dir / "platform"
        if not (platform_path / "manifest.json").exists():
            raise EcosystemImportError(
                "Package bundle must include packages/platform/manifest.json"
            )
        return packages_dir, platform_path

    def _import_runtime_memories(
        self,
        *,
        platform_path: Path,
        ecosystem_dir_name: str,
        target_ecosystem_id: int,
        memory_embedding_mode: str = "re_embed",
        warnings: List[str],
    ) -> int:
        """Restore ``agent_memories`` rows from ``runtime/memories.jsonl``.

        Bundle layout produced by ``EcosystemPackageExporter`` when
        ``include_runtime=True``::

            packages/platform/ecosystems/<slug>/runtime/memories.jsonl

        Each line is a ``RuntimeDataExporter._serialize_memory`` blob.
        The exporter intentionally omits the embedding vector itself
        (it's recomputed here via ``_resolve_memory_embedding`` so the
        target stack's configured embedding model wins on dim mismatches).

        Direct ORM writes are used here intentionally: importer paths are
        exempt from the "never write directly to agent_memories" rule
        (see ``tenant_state_import._import_memories`` for the same
        pattern). The classifier is bypassed because the source already
        classified -- re-running would re-fire dup detection on every
        round-trip.

        Idempotency: rows keyed by ``memory_id`` (UUID) -- existing rows
        are skipped.

        Returns the number of rows newly inserted.
        """
        memories_path = (
            platform_path
            / "ecosystems"
            / ecosystem_dir_name
            / "runtime"
            / "memories.jsonl"
        )
        if not memories_path.exists():
            logger.debug(
                "No runtime/memories.jsonl in bundle for %s; skipping memory restore",
                ecosystem_dir_name,
            )
            return 0

        from modules.database import AdminSessionLocal
        from modules.models import AgentMemory, Agent

        # The memory write needs BYPASSRLS to insert into agent_memories.
        # Borrow an AdminSessionLocal handle; the rest of the import
        # already runs under self.db (which may be a regular session).
        admin_db = AdminSessionLocal()
        imported = 0
        try:
            # Build an agent slug map so memories pointing at agents
            # rebind to the freshly-seeded rows' ids. (The seeder
            # creates new autoincrement ids on each import.)
            agent_slug_to_id: Dict[str, int] = {
                a.slug: a.id
                for a in admin_db.query(Agent).filter(
                    Agent.ecosystem_id == target_ecosystem_id
                ).all()
            }
            # Also build an id->id map keyed by the source agent_id
            # carried in each memory row. The exporter writes the
            # source's agent id; we map back via slug when the bundle's
            # agents.yaml is present. For now we just resolve agent
            # references by looking up the slug from the row's
            # ``entity_id`` if it happens to also be present, else we
            # leave entity_id as the source id (audit warning below).

            with open(memories_path, "r", encoding="utf-8") as f:
                for line_no, line in enumerate(f, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError as exc:
                        warnings.append(
                            f"runtime/memories.jsonl line {line_no}: "
                            f"invalid JSON ({exc}); skipped"
                        )
                        continue

                    mem_id = row.get("memory_id")
                    if not mem_id:
                        continue

                    # Idempotency check.
                    existing = admin_db.query(AgentMemory).filter(
                        AgentMemory.memory_id == mem_id
                    ).first()
                    if existing is not None:
                        continue

                    # Re-embed using the target stack's embedding service.
                    text = row.get("content") or ""
                    embedding = self._resolve_memory_embedding(
                        text=text,
                        mode=memory_embedding_mode,
                        ecosystem_id=target_ecosystem_id,
                        warnings=warnings,
                    )

                    # entity_id mapping: memories with entity_type='agent'
                    # carry the source's agent_id. We can't reliably
                    # rebind without a slug carried alongside, so for
                    # now we only restore memories where the source
                    # entity_id happens to match an existing agent in
                    # the target ecosystem (covers the same-stack
                    # round-trip case). Cross-stack restores should use
                    # the dedicated ``tenant_state_import`` path which
                    # carries full FK remapping.
                    entity_id = row.get("entity_id")
                    if (
                        row.get("entity_type") == "agent"
                        and entity_id is not None
                        and entity_id not in {a_id for a_id in agent_slug_to_id.values()}
                    ):
                        # Skip rather than insert a dangling reference.
                        warnings.append(
                            f"memory {mem_id} references agent id {entity_id} "
                            f"not present in target ecosystem; skipped"
                        )
                        continue

                    new_mem = AgentMemory(
                        memory_id=mem_id,
                        ecosystem_id=target_ecosystem_id,
                        entity_type=row.get("entity_type"),
                        entity_id=entity_id,
                        memory_category=row.get("memory_category"),
                        memory_type=row.get("memory_type"),
                        tier=row.get("tier"),
                        schema_version=row.get("schema_version"),
                        content=text,
                        content_hash=row.get("content_hash"),
                        structured_data=row.get("structured_data"),
                        temporal_context=row.get("temporal_context"),
                        importance_score=row.get("importance_score") or 0.5,
                        accessed_count=row.get("accessed_count") or 0,
                        occurrence_count=row.get("occurrence_count") or 1,
                        write_capability=row.get("write_capability") or "personal",
                        visibility=row.get("visibility") or "private",
                        is_institutional=bool(row.get("is_institutional")),
                        about_entity_type=row.get("about_entity_type"),
                        about_entity_id=row.get("about_entity_id"),
                        creator_agent_id=row.get("creator_agent_id"),
                        conversation_id=row.get("conversation_id"),
                        contradicts_memory_ids=row.get("contradicts_memory_ids") or [],
                        distilled_from_memory_ids=row.get("distilled_from_memory_ids") or [],
                        requires_verification=bool(row.get("requires_verification")),
                        verification_prompt=row.get("verification_prompt"),
                        verification_count=row.get("verification_count") or 0,
                    )
                    # Dimension-routed embedding column. The unified
                    # embedding service returns a vector matching the
                    # ecosystem's configured model; we trust dim metadata
                    # from the source for the column selection but use
                    # the freshly-computed vector.
                    if embedding is not None:
                        dim = len(embedding)
                        if dim == 1536:
                            new_mem.embedding_1536 = embedding
                        elif dim == 1024:
                            new_mem.embedding_1024 = embedding
                        else:
                            # Unknown dim -- log and leave NULL so the
                            # backfill task can re-vectorize later.
                            warnings.append(
                                f"memory {mem_id}: re-embed produced "
                                f"unsupported dimension {dim}; left NULL"
                            )
                        new_mem.embedding_dim = dim
                        new_mem.embedding_model = row.get("embedding_model")
                    admin_db.add(new_mem)
                    imported += 1

            admin_db.commit()
            logger.info(
                "Imported %s runtime memories for ecosystem %s",
                imported, target_ecosystem_id,
            )
        except Exception:
            admin_db.rollback()
            raise
        finally:
            admin_db.close()

        return imported

    @staticmethod
    def _resolve_memory_embedding(
        *,
        text: str,
        mode: str,
        ecosystem_id: int,
        warnings: List[str],
    ) -> Optional[List[float]]:
        """Decide what vector to write for a re-imported memory.

        Mirrors ``tenant_state_import._resolve_memory_embedding`` but
        scoped to the round-trip ``re_embed`` / ``skip`` axis (we don't
        carry the source vector in the round-trip bundle).
        """
        if mode == "skip":
            return None
        if not text or not text.strip():
            return None
        try:
            from modules.utils import get_embedding

            return get_embedding(
                text,
                ecosystem_id=ecosystem_id,
                operation="ecosystem_importer_runtime",
            )
        except Exception as exc:
            warnings.append(
                f"memory re-embed failed (ecosystem_id={ecosystem_id}): {exc} -- "
                "embedding left NULL; backfill required for search"
            )
            return None

    def _collect_documents_preview(self, ecosystem_dir: Path) -> List[Dict[str, Any]]:
        documents_dir = ecosystem_dir / "documents"
        if not documents_dir.exists():
            return []

        doc_list: List[Dict[str, Any]] = []
        for file_path in sorted(p for p in documents_dir.rglob("*") if p.is_file()):
            relative_path = file_path.relative_to(documents_dir)
            doc_list.append(
                {
                    "path": str(relative_path).replace("\\", "/"),
                    "size": file_path.stat().st_size,
                    "extension": file_path.suffix.lower(),
                }
            )
        return doc_list
    
    def _extract_schema_preview(self, data: Any, obj_type: str) -> Dict[str, Any]:
        """
        Extract a schema-based preview of an object, showing structure not specific values.
        
        Args:
            data: The parsed YAML data for an object
            obj_type: Type of object (ecosystem, agent, user, job, etc.)
            
        Returns:
            Dictionary with schema information for display
        """
        if not isinstance(data, dict):
            return {'_raw': str(data)[:100]}
        
        # Define which fields to show for each object type (schema-focused)
        schema_fields = {
            'ecosystem': {
                'identity': ['name', 'slug', 'description'],
                'access': ['access_policy.access_level', 'access_policy.listed', 'access_policy.is_system'],
                'features': ['primary_agent_name', 'default_chunk_size', 'default_chunk_overlap'],
                'urls': ['website_url', 'contact_email', 'logo_url'],
            },
            'agent': {
                'identity': ['name', 'slug'],
                'behavior': ['persona', 'instructions'],
                'capabilities': ['capabilities', 'tools'],
                'config': ['is_platform_agent', 'enabled', 'listed', 'chat_enabled'],
            },
            'user': {
                'identity': ['email', 'username'],
                'access': ['role', 'is_active', 'is_superuser'],
            },
            'job': {
                'identity': ['slug', 'display_name', 'description'],
                'config': ['category', 'visibility', 'assignability'],
                'requirements': ['mcp_requirements', 'tool_policy'],
            },
            'social_room': {
                'identity': ['slug', 'name', 'description'],
                'config': ['access_policy', 'default_participants'],
            },
        }
        
        fields_config = schema_fields.get(obj_type, {})
        preview = {}
        
        for category, fields in fields_config.items():
            category_data = {}
            for field_path in fields:
                # Support nested field paths like 'access_policy.access_level'
                parts = field_path.split('.')
                value = data
                for part in parts:
                    if isinstance(value, dict):
                        value = value.get(part)
                    else:
                        value = None
                        break
                
                if value is not None:
                    # Show type and truncated value for schema preview
                    if isinstance(value, list):
                        category_data[field_path] = {
                            'type': 'list',
                            'count': len(value),
                            'sample': value[:3] if len(value) <= 3 else value[:3] + ['...']
                        }
                    elif isinstance(value, dict):
                        category_data[field_path] = {
                            'type': 'object',
                            'keys': list(value.keys())[:5]
                        }
                    elif isinstance(value, bool):
                        category_data[field_path] = {'type': 'boolean', 'value': value}
                    elif isinstance(value, (int, float)):
                        category_data[field_path] = {'type': 'number', 'value': value}
                    elif isinstance(value, str):
                        # Truncate long strings
                        display_value = value[:100] + '...' if len(value) > 100 else value
                        category_data[field_path] = {'type': 'string', 'value': display_value}
                    else:
                        category_data[field_path] = {'type': type(value).__name__, 'value': str(value)[:50]}
            
            if category_data:
                preview[category] = category_data
        
        return preview

    def validate_zip_structure(self, zip_path: Path) -> Tuple[bool, List[str], Dict[str, Any]]:
        """
        Validate the structure of an ecosystem ZIP file.
        
        Returns:
            Tuple of (is_valid, errors, preview_data)
        """
        errors = []
        preview_data = {
            'ecosystem_name': None,
            'ecosystem_slug': None,
            'files_found': [],
            'directories_found': [],
            'agents_count': 0,
            'users_count': 0,
            'jobs_count': 0,
            'documents_count': 0,
            # Detailed schema previews
            'ecosystem_schema': None,
            'agents_schema': [],
            'users_schema': [],
            'jobs_schema': [],
            'social_rooms_schema': [],
            'documents_list': [],
        }
        
        if not zip_path.exists():
            errors.append(f"ZIP file not found: {zip_path}")
            return False, errors, preview_data
        
        temp_dir = None
        try:
            temp_dir = tempfile.mkdtemp(prefix='ecosystem_zip_validate_')
            with zipfile.ZipFile(zip_path, 'r') as zf:
                zf.extractall(temp_dir)

            bundle_root = self._extract_bundle_root(temp_dir)
            _, platform_path = self._build_package_paths(bundle_root)

            reader = PackageReader(platform_path)
            ecosystem_slugs = reader.get_ecosystem_slugs()
            if len(ecosystem_slugs) != 1:
                errors.append(
                    f"Ecosystem import bundle must declare exactly one ecosystem; found {len(ecosystem_slugs)}"
                )
                return False, errors, preview_data

            ecosystem_slug = ecosystem_slugs[0]
            ecosystem_dir = reader.get_ecosystem_path(ecosystem_slug)
            ecosystem_data = reader.get_ecosystem_config(ecosystem_slug)
            if not ecosystem_data:
                errors.append(f"Missing or invalid ecosystem config for '{ecosystem_slug}'")
                return False, errors, preview_data

            preview_data['ecosystem_name'] = ecosystem_data.get('name', ecosystem_slug)
            preview_data['ecosystem_slug'] = ecosystem_data.get('slug', ecosystem_slug)
            preview_data['ecosystem_schema'] = self._extract_schema_preview(ecosystem_data, 'ecosystem')

            validation_result = self.validator.validate_ecosystem(ecosystem_data)
            if not validation_result.is_valid:
                for error in validation_result.errors:
                    errors.append(f"ecosystem.yaml validation: {error}")
                return False, errors, preview_data

            existing = self.db.query(Ecosystem).filter_by(slug=preview_data['ecosystem_slug']).first()
            if existing:
                errors.append(
                    f"Ecosystem with slug '{preview_data['ecosystem_slug']}' already exists (ID: {existing.id})"
                )
                return False, errors, preview_data

            for path in bundle_root.rglob("*"):
                rel_path = str(path.relative_to(bundle_root)).replace("\\", "/")
                if path.is_dir():
                    preview_data['directories_found'].append(rel_path)
                else:
                    preview_data['files_found'].append(rel_path)

            importer = YAMLImporter(bundle_root)
            imported = importer.import_all(ecosystem_slugs=[ecosystem_slug])

            preview_data['agents_count'] = len(imported.get('agents', []))
            preview_data['agents_schema'] = [
                self._extract_schema_preview(agent, 'agent')
                for agent in imported.get('agents', [])
            ]

            preview_data['users_count'] = len(imported.get('users', []))
            preview_data['users_schema'] = [
                self._extract_schema_preview(user, 'user')
                for user in imported.get('users', [])
            ]

            preview_data['jobs_count'] = len(imported.get('jobs', []))
            preview_data['jobs_schema'] = [
                self._extract_schema_preview(job, 'job')
                for job in imported.get('jobs', [])
            ]

            social_rooms_path = ecosystem_dir / "social_rooms.yaml"
            if social_rooms_path.exists():
                try:
                    with open(social_rooms_path, 'r', encoding='utf-8') as f:
                        rooms_data = yaml.safe_load(f) or []
                    rooms_list = rooms_data if isinstance(rooms_data, list) else rooms_data.get('rooms', [])
                    preview_data['social_rooms_schema'] = [
                        self._extract_schema_preview(room, 'social_room')
                        for room in rooms_list
                        if isinstance(room, dict)
                    ]
                except Exception as exc:
                    logger.warning("Could not parse social_rooms.yaml for preview: %s", exc)

            preview_data['documents_list'] = self._collect_documents_preview(ecosystem_dir)
            preview_data['documents_count'] = len(preview_data['documents_list'])
        except zipfile.BadZipFile:
            errors.append("Invalid ZIP file format")
            return False, errors, preview_data
        except Exception as e:
            errors.append(f"Error reading ZIP file: {str(e)}")
            return False, errors, preview_data
        finally:
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir)
                except Exception as exc:
                    logger.warning("Failed to cleanup validation temp dir %s: %s", temp_dir, exc)
        
        return len(errors) == 0, errors, preview_data
    
    def import_ecosystem_from_zip(
        self,
        zip_path: Path,
        seed_documents: bool = True,
        memory_embedding_mode: str = "re_embed",
    ) -> Dict[str, Any]:
        """
        Import an ecosystem from a ZIP file.

        Args:
            zip_path: Path to the uploaded ZIP file
            seed_documents: Whether to seed documents from the documents/ folder
            memory_embedding_mode: How to handle agent_memory embeddings on
                import. ``re_embed`` (default) calls the target stack's
                embedding service; ``keep_source`` writes whatever vector
                the source emitted (risky if dims differ); ``skip`` leaves
                NULL and lets the backfill job re-vectorize later.

        Returns:
            Dictionary with import results
        """
        result = {
            'success': False,
            'ecosystem_id': None,
            'ecosystem_slug': None,
            'ecosystem_name': None,
            'agents_created': 0,
            'users_created': 0,
            'jobs_created': 0,
            'documents_created': 0,
            'memories_imported': 0,
            'errors': [],
            'warnings': [],
        }
        
        # First validate the ZIP structure
        is_valid, errors, preview_data = self.validate_zip_structure(zip_path)
        if not is_valid:
            result['errors'] = errors
            return result
        
        # Extract to a temporary directory
        temp_dir = None
        try:
            temp_dir = tempfile.mkdtemp(prefix='ecosystem_import_')
            logger.info(f"Extracting ZIP to temporary directory: {temp_dir}")
            
            with zipfile.ZipFile(zip_path, 'r') as zf:
                zf.extractall(temp_dir)
            
            bundle_root = self._extract_bundle_root(temp_dir)
            _, platform_path = self._build_package_paths(bundle_root)
            ecosystem_slugs = PackageReader(platform_path).get_ecosystem_slugs()
            if len(ecosystem_slugs) != 1:
                result['errors'].append(
                    f"Ecosystem import bundle must declare exactly one ecosystem; found {len(ecosystem_slugs)}"
                )
                return result

            ecosystem_dir_name = ecosystem_slugs[0]

            logger.info(f"Using package bundle at: {bundle_root}")

            # Use the package seeder to import just this ecosystem
            seeder = YAMLSeeder(bundle_root)
            seeder.db = self.db  # Share the database session
            
            # Seed only this specific ecosystem
            seed_result = seeder.seed_all(
                use_threaded_embeddings=True,
                seed_documents=seed_documents,
                ecosystem_slugs=[ecosystem_dir_name]
            )
            
            # Extract results
            if 'error' in seed_result:
                result['errors'].append(seed_result.get('error', 'Unknown error during seeding'))
                if seed_result.get('details'):
                    result['errors'].extend(seed_result['details'])
                return result
            
            # Surface sub-entity counts regardless of overall success, so callers
            # can see what the seeder claimed to do even on a silent-rollback.
            agents_result = seed_result.get('agents', [])
            result['agents_created'] = len([a for a in agents_result if a.get('status') == 'created'])

            users_result = seed_result.get('users', [])
            result['users_created'] = len([u for u in users_result if u.get('status') == 'created'])

            jobs_result = seed_result.get('jobs', [])
            if isinstance(jobs_result, list):
                result['jobs_created'] = len([j for j in jobs_result if j.get('status') == 'created'])
            elif isinstance(jobs_result, dict):
                result['jobs_created'] = jobs_result.get('created', 0)

            documents_result = seed_result.get('documents', {})
            if isinstance(documents_result, dict):
                result['documents_created'] = documents_result.get('files_processed', 0)

            if isinstance(seed_result.get('errors'), list):
                result['errors'].extend(seed_result['errors'])

            # Authoritative success signal: did an Ecosystem row actually land?
            # The seeder can swallow exceptions or roll back its transaction
            # after reporting per-step success in seed_result, so trusting
            # seed_result['ecosystems'] alone produces false positives (see
            # PR #593's defensive _verify_install_landed workaround in the
            # round-trip driver). Tie success to the post-install DB query.
            ecosystem = self.db.query(Ecosystem).filter_by(
                slug=preview_data['ecosystem_slug']
            ).first()
            if ecosystem is None:
                result['errors'].append(
                    f"Import did not land: no Ecosystem row exists for slug "
                    f"'{preview_data['ecosystem_slug']}' after seeding. The "
                    f"seeder may have silently rolled back. Check the API "
                    f"container logs for the seeding transaction."
                )
                return result

            result['ecosystem_id'] = ecosystem.id
            result['ecosystem_slug'] = ecosystem.slug
            result['ecosystem_name'] = ecosystem.name

            ecosystems_result = seed_result.get('ecosystems', [])
            matched = next(
                (e for e in ecosystems_result
                 if isinstance(e, dict) and e.get('slug') == preview_data['ecosystem_slug']),
                None,
            )
            if matched and matched.get('status') == 'exists':
                result['warnings'].append('Ecosystem already existed, may have been updated')

            # Runtime memory restore. The package bundle MAY carry
            # ``runtime/memories.jsonl`` when exported with
            # ``include_runtime=True``; the YAML seeder above only handles
            # declarative seed data, so we restore runtime state here.
            # Skipping silently is the right default for bundles that
            # didn't include runtime data.
            try:
                memories_imported = self._import_runtime_memories(
                    platform_path=platform_path,
                    ecosystem_dir_name=ecosystem_dir_name,
                    target_ecosystem_id=ecosystem.id,
                    memory_embedding_mode=memory_embedding_mode,
                    warnings=result['warnings'],
                )
                result['memories_imported'] = memories_imported
            except Exception as exc:
                logger.warning(
                    f"Runtime memory restore failed (non-fatal): {exc}",
                    exc_info=True,
                )
                result['warnings'].append(
                    f"Runtime memory restore failed: {exc}"
                )

            result['success'] = True
            logger.info(f"Successfully imported ecosystem: {result['ecosystem_name']} (ID: {result['ecosystem_id']})")

            if result.get('documents_created', 0) > 0 or result.get('agents_created', 0) > 0:
                try:
                    from modules.launch.lifecycle import mark_ecosystem_import_convergence

                    mark_ecosystem_import_convergence(
                        self.db,
                        int(result['ecosystem_id']),
                        slug=result.get('ecosystem_slug'),
                        source="zip_import",
                    )
                except Exception as exc:
                    logger.warning(
                        "Import convergence hook failed for ecosystem %s: %s",
                        result.get('ecosystem_id'),
                        exc,
                    )

        except Exception as e:
            logger.error(f"Error importing ecosystem: {e}", exc_info=True)
            result['errors'].append(f"Import failed: {str(e)}")
        finally:
            # Cleanup temporary directories
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir)
                except Exception as e:
                    logger.warning(f"Failed to cleanup temp dir {temp_dir}: {e}")
        
        return result
    
    def get_import_template_structure(self) -> Dict[str, Any]:
        """
        Returns the expected structure for an ecosystem import ZIP file.
        """
        return {
            'description': 'Expected ZIP file structure for a package-based ecosystem import bundle',
            'root_directory': '{bundle-name}/',
            'required_files': {
                'packages/platform/manifest.json': {
                    'description': 'Platform package manifest declaring exactly one ecosystem for import',
                    'example_fields': ['package_id', 'package_type', 'ecosystems', 'version']
                },
                'packages/platform/ecosystems/{ecosystem-slug}/ecosystem.yaml': {
                    'description': 'Ecosystem configuration (name, slug, description, settings)',
                    'example_fields': ['name', 'slug', 'description', 'ecosystem_prompt', 'access_policy', 'settings']
                }
            },
            'optional_files': {
                'packages/platform/ecosystems/{ecosystem-slug}/users.yaml': {
                    'description': 'User definitions (list of users)',
                    'example_fields': ['email', 'username', 'role', 'is_active']
                },
                'packages/platform/ecosystems/{ecosystem-slug}/social_rooms.yaml': {
                    'description': 'Social room definitions',
                    'example_fields': ['slug', 'name', 'description', 'access_policy']
                },
                'packages/platform/ecosystems/{ecosystem-slug}/content_categories.yaml': {
                    'description': 'Content category definitions',
                    'example_fields': ['slug', 'name', 'description', 'parent_slug']
                },
                'packages/platform/ecosystems/{ecosystem-slug}/ecosystem_tools.yaml': {
                    'description': 'Ecosystem tool visibility/configuration',
                    'example_fields': ['default_tool_ids', 'hidden_tool_ids']
                },
                'packages/agents/*': {
                    'description': 'Standalone agent packages referenced by ecosystem.yaml agent_packages',
                    'example_fields': ['manifest.json', 'agent.yaml']
                },
                'packages/jobs/*': {
                    'description': 'Standalone job packages to install with the ecosystem bundle',
                    'example_fields': ['manifest.json', 'job.yaml']
                }
            },
            'optional_directories': {
                'packages/platform/ecosystems/{ecosystem-slug}/documents/': {
                    'description': 'Documents to seed into the ecosystem content',
                    'supported_formats': ['.md', '.txt', '.html', '.pdf']
                }
            },
            'example_structure': [
                'my-ecosystem-bundle/',
                '  packages/',
                '    platform/',
                '      manifest.json',
                '      ecosystems/',
                '        my-ecosystem/',
                '          ecosystem.yaml',
                '          users.yaml',
                '          documents/',
                '            getting-started.md',
                '    agents/',
                '      primary-agent/',
                '        manifest.json',
                '        agent.yaml',
            ]
        }
