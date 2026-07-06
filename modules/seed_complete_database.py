"""
Complete Database Seeding Script

This script seeds the entire database with initial data, including:
- Ecosystems (including system ecosystem with cascading defaults)
- Users and memberships (from YAML files)
- Agents (from YAML files)
- Enhanced tool registry and configurations
- API keys from config/api_keys.yaml
- Cascading configuration using existing tables

IMPORTANT: CSV files are DEPRECATED and should not be used.
All data is now imported from YAML files in the imports/ directory.
Files prefixed with "DELETE_" are old CSV files that should be removed.
"""

import logging
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy import or_
from sqlalchemy.orm import Session
from modules.database import SessionLocal, engine
from modules.models import (
    Ecosystem, User, Agent,
    OAuth2Client, Content,
    MCPServerDefinition, MCPServerInstance, AgentMCPPermission,
    MCPDiscoveredTool, SystemPromptTemplate, SitewideNotice,
    InternalProject, InternalIssueLabel
)
from modules.import_data import import_all_data
from modules.import_api_keys import import_api_keys_from_config
from modules.yaml_provider_importer import YAMLProviderImporter
from modules.cascading_config import CascadingConfigManager
from modules.batch_importers.document_importer import DocumentBatchImporter
from modules.constants import ADMIN_ECOSYSTEM_ID
import os
import secrets
import asyncio
from pathlib import Path
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _generate_and_update_oauth2_secrets():
    """
    Generate OAuth2 secrets and update docker/.env file.

    DEPRECATED: This function was used for n8n integration which has been removed.
    OAuth2 client secrets are now handled via the OAuth2Seeder and environment variables.
    """
    logger.debug("_generate_and_update_oauth2_secrets() is deprecated and no-op")


def seed_oauth2_clients(db: Session):
    """Seed OAuth2 clients using comprehensive seeder"""
    try:
        from modules.seeders.oauth2_seeder import OAuth2Seeder
        
        logger.info("Seeding OAuth2 clients using comprehensive seeder...")
        seeder = OAuth2Seeder(db)
        result = seeder.seed_all()
        
        if result["success"]:
            logger.info(f"OAuth2 seeding completed: {result['message']}")
            return result
        else:
            logger.error(f"OAuth2 seeding failed: {result['message']}")
            return None
        
    except Exception as e:
        logger.error(f"Error seeding OAuth2 clients: {e}")
        db.rollback()
        raise


def get_ecosystem_id_by_slug(ecosystem_slug: str) -> Optional[int]:
    """Get ecosystem ID by slug."""
    try:
        db = SessionLocal()
        ecosystem = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
        return ecosystem.id if ecosystem else None
    except Exception as e:
        logger.error(f"Error getting ecosystem ID for slug {ecosystem_slug}: {e}")
        return None
    finally:
        db.close()


def import_system_provider_catalogs() -> None:
    """
    Import system provider catalogs (LLM/voice/video/phone) from YAML into the admin ecosystem settings.
    This powers UI provider selection without hardcoding provider lists.
    """
    try:
        importer = YAMLProviderImporter(Path("imports"))
        importer.import_provider_configs()
    except Exception as e:
        logger.warning("Provider catalog import failed: %s", e)


async def process_document_for_rag(ecosystem_id: int, source: str, importer: DocumentBatchImporter, agent_id: Optional[int] = None, stagger_delay: int = 0):
    """Process a single document through the RAG pipeline using the same upload flow as the live app."""
    try:
        # Get source info using existing method
        source_info = importer.get_source_info(source)
        if "error" in source_info:
            logger.error(f"Error getting source info for {source}: {source_info['error']}")
            return
        
        # Use the same file upload flow as the live app
        db = SessionLocal()
        try:
            # Read file data
            import io
            with open(source, 'rb') as f:
                file_data = io.BytesIO(f.read())
            
            # Get file info
            import mimetypes
            content_type, _ = mimetypes.guess_type(source)
            if not content_type:
                content_type = "application/octet-stream"
            
            # Use FileStorageService to upload the file (same as live app)
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(db, ecosystem_id)
            
            # Upload file through storage provider (creates FileRecord).
            # Explicit kind="vector_source" so retention sweeps + quota tools
            # categorize seeded library docs correctly. Without this, the
            # 90d chat_attachment sweep would never match these (they'd
            # default to vector_source anyway, but explicit is safer if
            # the default ever changes).
            upload_result = await storage_service.upload_file(
                file_data=file_data,
                filename=source_info["filename"],
                content_type=content_type,
                agent_id=agent_id,
                user_id=1,  # Use system user ID for seeded documents
                kind="vector_source",
            )
            
            if not upload_result.get('success'):
                logger.error(f"Failed to upload file {source}: {upload_result.get('error_message', 'Unknown error')}")
                return
            
            logger.info(f"File uploaded successfully: {upload_result.get('canonical_key')}")
            
            # Create Content record with storage provider path (same as live app)
            from datetime import timezone
            content = Content(
                agent_id=agent_id,  # Will be None for ecosystem-level, set for agent-level
                ecosystem_id=ecosystem_id,
                filename=source_info["filename"],
                path=upload_result['canonical_key'],  # Use storage provider's canonical key
                uploaded_at=datetime.now(timezone.utc),
                # Seed uploads should behave like the live app:
                # - store the file regardless of model/provider config
                # - only queue RAG work when configuration exists
                vector_processing_status="pending",
            )
            
            db.add(content)
            db.commit()
            db.refresh(content)
            
            logger.info(f"Created Content record {content.id} for document {content.filename}")

            # If no embedding model is configured, do NOT fail seeding.
            # Leave the document unprocessed until configuration is added.
            embedding_model = None
            try:
                from modules.cascading_config import CascadingConfigManager
                cfg = CascadingConfigManager(db)
                embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
            except Exception:
                embedding_model = None

            if not embedding_model:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                db.commit()
                logger.info(
                    "Seeded content %s (ecosystem=%s) left unprocessed: no embedding model configured",
                    content.id,
                    ecosystem_id,
                )
                return

            # If no vector provider is configured, likewise leave it unprocessed.
            try:
                from modules.services.vector_provider_service import VectorProviderService
                vector_service = VectorProviderService(db, ecosystem_id)
                provider = vector_service.get_active_provider()
            except Exception:
                provider = None

            if not provider:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                db.commit()
                logger.info(
                    "Seeded content %s (ecosystem=%s) left unprocessed: no vector provider configured",
                    content.id,
                    ecosystem_id,
                )
                return

            # Create RAG task using existing system
            from modules.services.rag_task_service import RAGTaskService
            rag_service = RAGTaskService(db, ecosystem_id)

            task = rag_service.create_document_processing_task(
                content_id=content.id,
                created_by_user_id=1,  # System user for seeded documents
                created_by_agent_id=agent_id,  # Pass agent context if available
                priority="normal",
                stagger_delay=stagger_delay,  # Stagger execution to avoid overwhelming embedding provider
            )

            # Mark content queued (matches upload flow)
            content.vector_processing_status = "queued"
            content.vector_processing_error = None
            db.commit()

            logger.info(f"Created RAG task {task.task_id} for document {content.filename}")
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Error processing document {source}: {e}")
        import traceback
        logger.error(f"Full traceback: {traceback.format_exc()}")


def seed_documents_from_imports():
    """Seed documents from imports using existing infrastructure.

    Uses package format from imports/packages/platform/.
    Documents are processed with staggered delays to avoid overwhelming the embedding
    provider (e.g., OpenAI rate limits) and ChromaDB during mass seeding.
    """
    logger.info("=== STARTING DOCUMENT SEEDING FROM IMPORTS ===")

    # Detect import format
    from modules.yaml_importer import detect_import_format
    format_type, base_path = detect_import_format(Path("imports"))
    logger.info(f"Using {format_type} format from {base_path}")

    imports_path = base_path / "ecosystems"
    if not imports_path.exists():
        logger.info(f"No ecosystems directory found at {imports_path}, skipping document seeding")
        return

    # Load package reader if using package format (for document metadata)
    package_reader = None
    if format_type == "package":
        try:
            from modules.import_package import PackageReader
            package_reader = PackageReader(base_path)
            logger.info(f"Loaded package: {package_reader.manifest.display_name}")
        except Exception as e:
            logger.warning(f"Could not load package reader: {e}")

    # Track global document index for staggering RAG task execution
    # Each document gets a delay of (index * 3) seconds to spread load
    global_doc_index = 0

    # Process each ecosystem directory
    for ecosystem_dir in imports_path.iterdir():
        if ecosystem_dir.is_dir():
            ecosystem_slug = ecosystem_dir.name
            logger.info(f"Processing documents for ecosystem: {ecosystem_slug}")

            # Get ecosystem ID from slug
            ecosystem_id = get_ecosystem_id_by_slug(ecosystem_slug)
            if not ecosystem_id:
                logger.warning(f"Ecosystem not found for slug: {ecosystem_slug}")
                continue

            # Process all ecosystem documents (subdirectories are categories, not agents)
            # Agent authorship is specified via author_agent_slug in index.json metadata
            global_doc_index = process_ecosystem_documents(ecosystem_id, ecosystem_dir, global_doc_index)

    logger.info(f"=== DOCUMENT SEEDING COMPLETE: {global_doc_index} documents queued with staggered execution ===")


def process_ecosystem_documents(ecosystem_id: int, ecosystem_dir: Path, start_index: int = 0) -> int:
    """Process documents in ecosystem-level documents folder.

    Subdirectories are CATEGORIES (e.g., architecture, documentation, blog), not agent slugs.
    Agent authorship is specified via the `author_agent_slug` field in index.json metadata.

    Args:
        ecosystem_id: Target ecosystem ID
        ecosystem_dir: Path to ecosystem directory
        start_index: Starting index for stagger delay calculation

    Returns:
        Updated document index after processing
    """
    documents_dir = ecosystem_dir / "documents"
    if not documents_dir.exists():
        logger.info(f"No documents directory found in {ecosystem_dir}")
        return start_index

    logger.info(f"Processing ecosystem-level documents in {documents_dir}")

    # Get the ecosystem's primary agent to use as default author
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        primary_agent_id = ecosystem.primary_agent_id if ecosystem else None
        if primary_agent_id:
            logger.info(f"Using primary agent (ID: {primary_agent_id}) as default author for ecosystem documents")
    finally:
        db.close()

    # Load index.json for document metadata (including author_agent_slug)
    document_metadata = {}
    index_json_path = documents_dir / "index.json"
    if index_json_path.exists():
        try:
            import json
            with open(index_json_path, 'r', encoding='utf-8') as f:
                index_data = json.load(f)
                for doc in index_data.get("documents", []):
                    filename = doc.get("filename")
                    if filename:
                        document_metadata[filename] = doc
            logger.info(f"Loaded metadata for {len(document_metadata)} documents from index.json")
        except Exception as e:
            logger.warning(f"Could not load index.json: {e}")

    # Use existing DocumentBatchImporter
    config = {
        "source_directory": str(documents_dir),
        "recursive_scan": True
    }

    importer = DocumentBatchImporter(ecosystem_id, config)

    # Scan for documents (filter to only files)
    sources = importer.scan_directory(str(documents_dir))
    sources = [s for s in sources if Path(s).is_file()]
    if not sources:
        logger.info(f"No documents found in {documents_dir}")
        return start_index

    logger.info(f"Found {len(sources)} ecosystem-level documents to process")

    # Process each document through the RAG pipeline with staggered delays
    # Each document is delayed by (index * 3) seconds to avoid rate limiting
    doc_index = start_index
    for source in sources:
        source_path = Path(source)
        filename = source_path.name
        doc_meta = document_metadata.get(filename, {})

        # Determine author agent from metadata or fallback to primary
        author_agent_slug = doc_meta.get("author_agent_slug")
        doc_agent_id = primary_agent_id

        if author_agent_slug:
            db = SessionLocal()
            try:
                author_agent = db.query(Agent).filter_by(
                    ecosystem_id=ecosystem_id,
                    slug=author_agent_slug
                ).first()
                if author_agent:
                    doc_agent_id = author_agent.id
                    logger.info(f"Using author agent '{author_agent_slug}' for document {filename}")
                else:
                    logger.warning(f"Author agent '{author_agent_slug}' not found for document {filename}, using primary agent")
            finally:
                db.close()

        stagger_delay = doc_index * 3  # 3 seconds between each document
        asyncio.run(process_document_for_rag(ecosystem_id, source, importer, agent_id=doc_agent_id, stagger_delay=stagger_delay))
        doc_index += 1

    return doc_index


def process_agent_documents(ecosystem_id: int, ecosystem_dir: Path, start_index: int = 0) -> int:
    """
    DEPRECATED: This function is no longer used.

    Document subdirectories are CATEGORIES (e.g., architecture, documentation, blog),
    NOT agent slugs. Agent authorship is now specified via the `author_agent_slug`
    field in the document's index.json metadata.

    All documents are processed by process_ecosystem_documents() which:
    1. Detects category from the folder structure
    2. Uses author_agent_slug from index.json metadata if specified
    3. Falls back to primary_agent_id otherwise

    This function is kept for backward compatibility but will be removed in a future version.
    """
    logger.warning("process_agent_documents is deprecated - subdirectories are categories, not agents")
    return start_index


def get_agent_id_by_slug(ecosystem_id: int, agent_slug: str) -> Optional[int]:
    """Get agent ID by slug within an ecosystem."""
    try:
        db = SessionLocal()
        agent = db.query(Agent).filter_by(ecosystem_id=ecosystem_id, slug=agent_slug).first()
        return agent.id if agent else None
    except Exception as e:
        logger.error(f"Error getting agent ID for slug {agent_slug} in ecosystem {ecosystem_id}: {e}")
        return None
    finally:
        db.close()


###############################################################################
# DEPRECATED: Monolithic seed_complete_database() function removed
###############################################################################
# The monolithic seed_complete_database() orchestrator has been removed as it
# was redundant with scripts/reset/seed_manager.py (SeedManager.seed_database).
#
# For database seeding, use: python installer/cli.py --reset-optimized
#
# All granular seeding functions below are still available and actively used
# by the SeedManager orchestrator:
#   - seed_scheduled_tasks()
#   - seed_documents_from_imports()
#   - seed_tool_registry()
#   - import_voice_provider_configs()
#   - seed_admin_ecosystem()
#   - etc.
###############################################################################


def seed_admin_ecosystem(db: Session):
    """Bootstrap the admin ecosystem row so downstream seeders have an FK target.

    This function is intentionally minimal. The admin ecosystem's full
    configuration — name, description, model_config, settings, cascading
    prompts, primary_agent_id — comes from
    ``imports/packages/platform/ecosystems/admin/ecosystem.yaml`` via the
    ``ecosystem_importer`` / ``package_apply_service`` path that runs later
    in the seed pipeline.

    The admin agent itself comes from
    ``imports/packages/agents/admin/agent.yaml`` (standalone agent package)
    via the same importer path. It is NOT created here.

    Why bootstrap at all? Other seed steps (scheduled tasks, secrets
    provider, etc.) query for the admin ecosystem by slug before the
    importer has run. Creating the row early with placeholder fields
    avoids ordering coupling — the importer enriches the row in place.

    History: this function used to hardcode the entire admin agent
    (persona, instructions, provider, model, tools, settings) inline.
    Those values were stale (e.g. ``openrouter/polaris-alpha`` model)
    and were immediately overwritten by the YAML importer. The hardcoded
    block was deleted in mid-2026; see git blame for the rationale.
    """
    try:
        # Check if admin ecosystem already exists (idempotency for re-runs).
        admin_ecosystem = db.query(Ecosystem).filter_by(slug='admin').first()
        if admin_ecosystem:
            logger.info("Admin ecosystem already exists, skipping bootstrap")
            return

        # Minimal bootstrap. The importer will overwrite name/description
        # and populate model_config + primary_agent_id from the YAML.
        admin_ecosystem = Ecosystem(
            name="Admin Ecosystem",
            slug="admin",
            description=(
                "Bootstrap placeholder. Enriched by ecosystem_importer from "
                "imports/packages/platform/ecosystems/admin/ecosystem.yaml."
            ),
            is_active=True,
            settings={
                # Minimal settings the importer will replace. Kept non-empty
                # to keep early callers (cascading_config bootstrap) happy.
                "is_system": True,
            },
        )
        db.add(admin_ecosystem)
        db.commit()
        logger.info(
            "Created admin ecosystem bootstrap row (ID: %s); "
            "importer will enrich from YAML and assign primary_agent_id",
            admin_ecosystem.id,
        )

    except Exception as e:
        logger.error(f" Error creating admin ecosystem: {e}")
        db.rollback()
        raise


def seed_operating_modes(db: Session) -> Dict[str, Any]:
    """Seed the canonical system operating modes from
    ``imports/packages/operating_modes/`` (investigate / audit / plan /
    content_creation) through the entity-service write-spine.

    System-scoped (``owner_ecosystem_id`` IS NULL) so they cascade to every
    ecosystem. Idempotent — re-running upserts by slug. Runs after the admin
    ecosystem + superuser exist so auto-versioning has a user_id. asyncio.run is
    safe here (the seed pipeline is synchronous; mirrors the RAG call at the
    top of this module).
    """
    from modules.services.package_apply_service import PackageApplyService

    try:
        svc = PackageApplyService(db=db, ecosystem_id=1, user_id=1)
        results = asyncio.run(
            svc.apply_all_operating_mode_packages(target_ecosystem_id=None, dry_run=False)
        )
        applied = sum(1 for r in results if getattr(r, "success", False))
        logger.info(f"Seeded operating modes: {applied}/{len(results)}")
        return {"applied": applied, "total": len(results)}
    except Exception as e:
        logger.error(f"Error seeding operating modes: {e}")
        db.rollback()
        return {"applied": 0, "total": 0, "error": str(e)}


def seed_plugins(db: Session) -> Dict[str, Any]:
    """Ingest tenant plugin packages from ``imports/packages/plugins/`` into the DB.

    Runs after ecosystems + skills seed, so ``target_ecosystem`` resolves to an
    ecosystem_id (None = platform-scoped, cascades to all). Each package is
    validated and AST risk-scanned; the analyzer verdict maps to approval_state
    (deterministic pure plugins auto-approve). Idempotent — upserts by
    (ecosystem_id, slug). This is what makes plugin-backed skills (Skill.backend)
    resolvable at runtime. See docs/plans/TENANT_PLUGIN_SYSTEM.md §5.
    """
    from modules.import_package.reader import find_plugin_packages
    from modules.import_package.code_analyzer import analyze_plugin_code
    from modules.services.entity_management.plugin_service import PluginService

    try:
        readers = find_plugin_packages("imports/packages/plugins")
    except Exception as e:
        logger.error(f"Error discovering plugin packages: {e}")
        return {"ingested": 0, "error": str(e)}
    if not readers:
        return {"ingested": 0, "total": 0}

    ingested = 0
    for reader in readers:
        slug = getattr(reader, "plugin_slug", "?")
        try:
            errors = reader.validate()
            if errors:
                logger.warning(f"[seed_plugins] {slug} invalid, skipping: {errors}")
                continue
            eco_id = None
            target = reader.manifest.target_ecosystem
            if target:
                eco = db.query(Ecosystem).filter_by(slug=target).first()
                if eco is None:
                    logger.warning(
                        f"[seed_plugins] {slug}: target ecosystem '{target}' not seeded; "
                        "ingesting platform-scoped"
                    )
                else:
                    eco_id = eco.id
            code = analyze_plugin_code(reader)
            verdict = (
                "reject" if code.risk_score >= 65
                else "escalate" if code.risk_score >= 20
                else "pass"
            )
            svc = PluginService(
                db, skip_versioning=True, skip_lifecycle_hooks=True, auto_commit=False
            )
            res = svc.ingest_package(
                reader, ecosystem_id=eco_id, verdict=verdict, risk_score=code.risk_score
            )
            if getattr(res, "success", False):
                ingested += 1
                state = res.entity.approval_state if res.entity else "?"
                logger.info(
                    f"[seed_plugins] ingested {slug} (eco={eco_id}, "
                    f"risk={code.risk_score}, state={state})"
                )
            else:
                logger.warning(f"[seed_plugins] failed to ingest {slug}: {res.error}")
        except Exception as e:
            logger.warning(f"[seed_plugins] error ingesting {slug}: {e}")
    logger.info(f"Seeded plugins: {ingested}/{len(readers)}")
    return {"ingested": ingested, "total": len(readers)}


def seed_scheduled_tasks(db: Session):
    """
    Seed scheduled tasks for system maintenance, model research, and self-testing.

    Creates recurring tasks for:
    - Weekly model discovery and sync from providers
    - Model capability research and updates
    - Daily system health check with agent analysis
    - Weekly multi-agent conversation for agent collaboration
    - Daily AI ecosystem research for continuous learning

    Env: SKIP_SCHEDULED_TASKS=1 to skip this step.
    """
    # Check if scheduled tasks should be skipped
    if os.getenv("SKIP_SCHEDULED_TASKS", "0").strip().lower() in ("1", "true", "yes"):
        logger.info("Skipping seed_scheduled_tasks (SKIP_SCHEDULED_TASKS=1)")
        return {"status": "skipped", "reason": "SKIP_SCHEDULED_TASKS=1"}

    logger.info("=== ENTERED seed_scheduled_tasks() ===")
    try:
        from modules.models import Task, Agent
        from datetime import datetime, timezone
        import uuid
        
        logger.info("Looking for Admin agent with slug='admin'...")
        # Get Admin agent for model research tasks
        admin_agent = db.query(Agent).filter(Agent.slug == "admin").first()
        if not admin_agent:
            logger.error("Admin agent not found - skipping task seeding")
            return {"total_scheduled": 0, "agent_tasks": 0}
        
        logger.info(f"Found Admin agent (ID: {admin_agent.id})")

        # Prefer routing research workflows to an agent that actually has research/search tools (Judge/Summarizer),
        # instead of forcing the Admin agent to do everything.
        judge_agent = db.query(Agent).filter(
            Agent.ecosystem_id == admin_agent.ecosystem_id,
            Agent.slug == "judge"
        ).first()
        
        # Weekly Model Sync Task (DISABLED)
        #
        # Per user request, do not seed the Admin agent task that analyzes pricing changes.
        # Pricing refresh remains available via the system maintenance task function `fetch_pricing_data`
        # when explicitly enabled elsewhere.
        logger.info("Weekly model sync task is disabled (not seeded)")

        # Daily Model Catalog Refresh (LiteLLM pricing + per-ecosystem snapshots)
        # DISABLED: Commented out per user request - fetches model prices in chunks
        # Run immediately after seed, then every 24h from first run (launch-anchored interval).
        # daily_model_catalog_task = Task(
        #     task_id=str(uuid.uuid4()),
        #     ecosystem_id=admin_agent.ecosystem_id,
        #     created_by="system",
        #     provider="system",
        #     action_type="system_maintenance",
        #     description="Daily model catalog refresh: Update pricing (LiteLLM) and availability snapshots (provider APIs)",
        #     input_data={},
        #     scheduled_for=datetime.now(timezone.utc),
        #     status="scheduled",
        #     requires_approval=False,
        #     schedule="interval:24h",
        #     priority="normal",
        #     task_type="system",
        #     task_category="maintenance",
        #     function_name="fetch_pricing_data",
        #     function_params={},
        #     cron_expression="interval:24h",
        #     timezone="UTC",
        #     max_retries=2,
        #     retry_delay=1800,
        #     execution_timeout=1800,
        # )

        # existing_daily_catalog = db.query(Task).filter(
        #     Task.function_name == "fetch_pricing_data",
        #     Task.task_category == "maintenance",
        #     Task.description.contains("Daily model catalog refresh"),
        # ).first()

        # if not existing_daily_catalog:
        #     db.add(daily_model_catalog_task)
        #     logger.info("Created daily model catalog refresh task")
        # else:
        #     logger.info("Daily model catalog refresh task already exists")
        logger.info("Daily model catalog refresh task is disabled (commented out)")

        # Daily Agent Lifecycle Archiving (archive expired agents)
        # Run daily at midnight UTC using cron expression (not interval) so it aligns to calendar days.
        lifecycle_archive_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="system_maintenance",
            description="Daily agent lifecycle: Archive expired archiving-mode agents",
            input_data={},
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule="0 0 * * *",
            priority="normal",
            task_type="system",
            task_category="maintenance",
            function_name="archive_expired_agents",
            function_params={},
            cron_expression="0 0 * * *",
            timezone="UTC",
            max_retries=3,
            retry_delay=3600,
            execution_timeout=1800,
        )

        existing_lifecycle_archive = db.query(Task).filter(
            Task.function_name == "archive_expired_agents",
            Task.task_category == "maintenance",
        ).first()

        if not existing_lifecycle_archive:
            db.add(lifecycle_archive_task)
            logger.info("Created daily agent lifecycle archive task")
        else:
            logger.info("Daily agent lifecycle archive task already exists")

        # Conversation summarization cadence runner (system-wide)
        # Runs frequently and only enqueues work for ecosystems that have summarization.enabled=true.
        summarization_cadence_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="system_maintenance",
            description="Conversation summarization cadence runner (enqueues scheduled conversation_analysis tasks)",
            input_data={},
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            # Run every 15 minutes; the runner itself applies per-ecosystem cadence rules.
            schedule="*/15 * * * *",
            priority="normal",
            task_type="system",
            task_category="maintenance",
            function_name="run_conversation_summarization_cadence",
            function_params={},
            cron_expression="*/15 * * * *",
            timezone="UTC",
            max_retries=2,
            retry_delay=300,
            execution_timeout=600,
        )

        existing_summarization_cadence = db.query(Task).filter(
            Task.function_name == "run_conversation_summarization_cadence",
            Task.task_category == "maintenance",
        ).first()
        if not existing_summarization_cadence:
            db.add(summarization_cadence_task)
            logger.info("Created conversation summarization cadence runner task")
        else:
            logger.info("Conversation summarization cadence runner task already exists")

        # Social post summarization cadence runner (system-wide)
        # Enqueues summarization tasks for recent posts missing summaries or with stale summaries.
        social_post_summarization_cadence_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="system_maintenance",
            description="Social post summarization cadence runner (enqueues Summarizer tasks for post summaries)",
            input_data={
                "lookback_days": 14,
                "stale_after_days": 30,
                "max_posts_per_run": 200,
                "visibility": ["public", "ecosystem"],
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            # Run hourly; the runner itself is bounded and idempotent per post.
            schedule="0 * * * *",
            priority="normal",
            task_type="system",
            task_category="maintenance",
            function_name="run_social_post_summarization_cadence",
            function_params={},
            cron_expression="0 * * * *",
            timezone="UTC",
            max_retries=2,
            retry_delay=600,
            execution_timeout=600,
        )

        existing_social_post_summarization_cadence = db.query(Task).filter(
            Task.function_name == "run_social_post_summarization_cadence",
            Task.task_category == "maintenance",
        ).first()
        if not existing_social_post_summarization_cadence:
            db.add(social_post_summarization_cadence_task)
            logger.info("Created social post summarization cadence runner task")
        else:
            logger.info("Social post summarization cadence runner task already exists")
        
        # ONE-OFF: Agent-Initiated Contact with Superadmin
        # This is a one-time task to test agent-to-human communication
        agent_contact_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="One-off: Admin initiates contact with superadmin to introduce autonomous agent capabilities",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "AUTONOMOUS AGENT INITIALIZATION:\n\n"
                    "This is a test of your autonomous agent communication system. "
                    "You are reaching out to the ecosystem administrator to:\n\n"
                    
                    "1. Introduce yourself and your capabilities\n"
                    "2. Demonstrate your ability to proactively contact humans\n"
                    "3. Show that you can use tools to gather real-time system information\n"
                    "4. Prove the notification system works end-to-end\n\n"
                    
                    "EXECUTE THIS WORKFLOW:\n\n"
                    
                    "Step 1: Get system information\n"
                    "- Call `get_system_stats()` to get current system state\n"
                    "- Call `recall_agent_memory(query='previous introductions', category='general')` to check for context\n\n"
                    
                    "Step 2: Find the correct person to contact\n"
                    "- Call `find_user(search_type='role', search_value='admin')` to find the ecosystem administrator\n"
                    "- This returns the user_id you need for the next step\n\n"
                    
                    "Step 3: Contact them\n"
                    "- Call `contact_human()` with:\n"
                    "  * user_identifier=<user_id from step 2>\n"
                    "  * message=<your crafted introduction>\n"
                    "  * subject='Hello from Your AI Agent System!'\n"
                    "  * priority='normal'\n"
                    "  * requires_response=False\n\n"
                    
                    "Your message should:\n"
                    "- Introduce yourself professionally but warmly\n"
                    "- Share 2-3 interesting insights about the system state\n"
                    "- Offer to help with anything they're working on\n"
                    "- Ask if they'd like you to set up any automated monitoring or alerts\n\n"
                    
                    "Make this a valuable first interaction - show your intelligence and usefulness!\n"
                    "Remember: EXECUTE the tools, don't just explain what you would do."
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule=None,  # One-off task, no schedule
            priority="normal",
            task_type="agent",  # Changed from "system" to "agent"
            task_category="initialization",
            target_agent_id=admin_agent.id,
            function_name="agent_introduction",  # Will be handled by _execute_agent_task via custom routing
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "agent_introduction"
            },
            cron_expression=None,  # No cron for one-off
            timezone="UTC",
            max_retries=1,
            retry_delay=3600,
            execution_timeout=600  # 10 minutes
        )
        
        # Check if already exists (don't create duplicate on re-seed)
        existing_contact = db.query(Task).filter(
            Task.function_name == "agent_introduction",
            Task.task_category == "initialization",
            Task.description.contains("Admin initiates contact")
        ).first()
        
        if not existing_contact:
            db.add(agent_contact_task)
            logger.info("Created one-off agent contact task")
        else:
            logger.info("Agent contact task already exists")
        
        # Weekly Codebase Analysis Task
        # Run immediately after seed, then every 7 days from first run (launch-anchored interval).
        codebase_analysis_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Weekly codebase analysis: Analyze repository structure and documentation organization",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "Please analyze the application codebase and documentation structure. "
                    "Use the available platform tools to:\n"
                    "1. List and sample seeded documentation via `vector_list_documents`.\n"
                    "2. Search documentation themes and gaps via `vector_search_documents`.\n"
                    "3. Summarize findings as a short report: what is well organized, what is missing, and 3-5 concrete improvements.\n\n"
                    "NOTE: Do not assume any dedicated code-analysis tool exists. Prefer vector/document tools that are guaranteed to be present."
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule="interval:7d",
            priority="low",
            task_type="system",
            task_category="maintenance",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "codebase_analysis"
            },
            cron_expression="interval:7d",
            timezone="UTC",
            max_retries=2,
            retry_delay=3600,  # 1 hour
            execution_timeout=3600  # 1 hour
        )
        
        # Check if task already exists
        existing_analysis = db.query(Task).filter(
            Task.function_name == "execute_agent_task",
            Task.task_category == "maintenance",
            Task.description.contains("codebase analysis")
        ).first()
        
        if not existing_analysis:
            db.add(codebase_analysis_task)
            logger.info("Created weekly codebase analysis task")
        else:
            logger.info("Weekly codebase analysis task already exists")
        
        # =================================================================
        # SELF-TESTING SCHEDULED TASKS
        # These create real agent conversations to validate functionality
        # =================================================================
        
        # Task 1: Daily Agent Health Check with Report Generation
        # Run immediately after seed, then every 24h from first run (launch-anchored interval).
        # System agent analyzes health check results, saves to memory, and authors formal report
        health_check_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Daily health check: Analyze system health, save findings, and author formal report",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "SYSTEM HEALTH CHECK & REPORTING WORKFLOW:\n\n"
                    "1. FIRST, call `get_system_stats` (include_details=True) to retrieve "
                    "real-time system metrics: database connectivity, task system status, API health, "
                    "uptime, error rates, and performance indicators.\n\n"
                    "2. SECOND, call `recall_agent_memory` (category='health_checks', limit=5) to "
                    "retrieve previous health check results for trend analysis.\n\n"
                    "3. THIRD, analyze the current metrics against historical data to identify:\n"
                    "   - Performance improvements or regressions\n"
                    "   - Emerging patterns or anomalies\n"
                    "   - Overall health status (EXCELLENT/GOOD/FAIR/DEGRADED/CRITICAL)\n"
                    "   - Notable metrics (response times, error rates, resource usage)\n\n"
                    "4. FOURTH, call `save_agent_memory` (category='health_checks', importance=0.7) "
                    "to store this health check with timestamp, metrics, and your assessment.\n\n"
                    "5. FIFTH, use `author_document_workflow` to create a formal health report with:\n"
                    "   - document_type: 'report'\n"
                    "   - topic: 'System Health Report - [TODAY'S DATE]'\n"
                    "   - target_audience: 'system administrators and platform operators'\n"
                    "   - length_target: 800\n"
                    "   Include:\n"
                    "     * Executive summary with overall health status\n"
                    "     * Current metrics (uptime, database, API health, tasks)\n"
                    "     * Trend analysis (comparing to previous 5 health checks)\n"
                    "     * Performance insights and observations\n"
                    "     * Recommendations (if any issues or optimization opportunities)\n"
                    "     * Timestamp and report metadata\n\n"
                    "6. FINALLY, provide a brief summary confirming:\n"
                    "   - Health status assessment\n"
                    "   - Report file ID and storage location\n"
                    "   - Key findings or action items\n\n"
                    "IMPORTANT: You MUST use the tools - do not estimate or make up metrics. "
                    "The report is meta - you're documenting your own health check process."
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule="interval:24h",
            priority="normal",
            task_type="system",
            task_category="self_test",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "health_check"
            },
            cron_expression="interval:24h",
            timezone="UTC",
            max_retries=2,
            retry_delay=1800,  # 30 minutes
            execution_timeout=1800  # 30 minutes
        )
        
        existing_health = db.query(Task).filter(
            Task.function_name == "execute_agent_task",
            Task.task_category == "self_test",
            Task.description.contains("Daily health check")
        ).first()
        
        if not existing_health:
            db.add(health_check_task)
            logger.info("Created daily agent health check task")
        else:
            logger.info("Daily agent health check task already exists")

        # Task 1b: Weekly Holistic System Assessment
        # Run immediately after seed, then every 7 days from first run (launch-anchored interval).
        # Explicitly exercises: long-context planning, persistent todos, scratchpad, and broad tool usage.
        holistic_assessment_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Weekly holistic system assessment: review tools, workflows, and system health (todos + scratchpad)",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "HOLISTIC SYSTEM ASSESSMENT WORKFLOW (TOOL-DISCIPLINE SELF-TEST):\n\n"
                    "Goal: Produce a holistic system assessment grounded in tool outputs.\n\n"
                    "Tool discipline:\n"
                    "- Only use tools that are visible in your Available Tools list.\n"
                    "- If a tool referenced below is not available, skip that step (do not guess tool names).\n\n"
                    "1) CORE HEALTH:\n"
                    "   - Call `health_check` (if available)\n"
                    "   - Call `get_system_stats` (include_details=True)\n\n"
                    "2) SCHEDULER + TASK QUEUE:\n"
                    "   - Call `list_scheduled_jobs` (if available)\n"
                    "   - Call `list_agent_tasks` (status='pending', if available)\n\n"
                    "3) LOG / ANOMALY REVIEW:\n"
                    "   - Call `get_log_analysis` (time_range='24h', min_severity='warning', if available)\n"
                    "   - If you see anomalies: call `create_agent_log` to record key issues (if available).\n\n"
                    "4) SYNTHESIS (NO GUESSING):\n"
                    "   - Provide a concise 'System Assessment' with:\n"
                    "     * Overall status (GREEN/YELLOW/RED)\n"
                    "     * Key metrics and their implications\n"
                    "     * Notable anomalies + likely causes\n"
                    "     * Recommended next actions (ordered)\n\n"
                    "5) PERSIST RESULTS:\n"
                    "   - Call `save_agent_memory` (category='system_assessments', importance=0.8, if available)\n"
                    "   - Call `author_document_workflow` to author a formal report (if available)\n\n"
                    "IMPORTANT:\n"
                    "- Do not estimate metrics; only report what tools returned.\n"
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule="interval:7d",
            priority="low",
            task_type="system",
            task_category="self_test",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "holistic_system_assessment"
            },
            cron_expression="interval:7d",
            timezone="UTC",
            max_retries=1,
            retry_delay=3600,  # 1 hour
            execution_timeout=2700  # 45 minutes
        )

        existing_holistic = db.query(Task).filter(
            Task.function_name == "execute_agent_task",
            Task.task_category == "self_test",
            Task.description.contains("holistic system assessment")
        ).first()

        if not existing_holistic:
            db.add(holistic_assessment_task)
            logger.info("Created weekly holistic system assessment task")
        else:
            logger.info("Weekly holistic system assessment task already exists")
        
        # Task 2: Weekly Multi-Agent Group Chat
        # Run immediately after seed, then every 7 days from first run (launch-anchored interval).
        # All system agents have open conversation sharing learnings
        agent_chat_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Weekly agent chat: Multi-agent conversation for sharing learnings and insights",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "WEEKLY AGENT COLLABORATION WORKFLOW:\n\n"
                    "This is an open conversation for all system agents to share learnings and insights.\n\n"
                    "Tool discipline:\n"
                    "- Only use tools that are visible in your Available Tools list.\n"
                    "- If a tool referenced below is not available, skip that step (do not guess tool names).\n\n"
                    "1. FIRST, call `recall_agent_memory` (category='weekly_observations', limit=10) to review "
                    "your own notes from the past week.\n\n"
                    "2. SECOND, call `list_agent_memories` (category='weekly_reflections') to see your past reflections.\n\n"
                    "3. THIRD, reflect on and share insights about:\n"
                    "   - Patterns noticed in user interactions\n"
                    "   - New learnings or discoveries\n"
                    "   - System improvements or observations\n"
                    "   - Challenges or interesting problems encountered\n\n"
                    "4. FOURTH, call `save_agent_memory` (category='weekly_observations', importance=0.6-0.8) "
                    "for insights valuable for your future reference.\n\n"
                    "5. FINALLY, call `save_agent_memory` (category='weekly_reflections', importance=0.7-0.9) "
                    "to document your own growth and learnings.\n\n"
                    "Focus on actionable insights and concrete examples. This builds your individual intelligence."
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule="interval:7d",
            priority="low",
            task_type="system",
            task_category="self_test",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "agent_chat"
            },
            cron_expression="interval:7d",
            timezone="UTC",
            max_retries=1,
            retry_delay=3600,  # 1 hour
            execution_timeout=1800  # 30 minutes
        )
        
        existing_chat = db.query(Task).filter(
            Task.function_name == "execute_agent_task",
            Task.task_category == "self_test",
            Task.description.contains("Weekly agent chat")
        ).first()
        
        if not existing_chat:
            db.add(agent_chat_task)
            logger.info("Created weekly multi-agent chat task")
        else:
            logger.info("Weekly multi-agent chat task already exists")
        
        # Task 3: Daily AI Ecosystem Research (4 AM UTC)
        # System agent searches for AI ecosystem info using Tavily and saves to memory
        # NOTE: This task should always be assigned to Admin Agent (not Judge or other agents)
        research_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Daily AI research: Search for Autonomous AI Ecosystems and save findings to memory",
            input_data={
                "agent_id": admin_agent.id,
                "message": (
                    "AI ECOSYSTEM RESEARCH WORKFLOW:\n\n"
                    "Research the latest developments in autonomous AI ecosystems and agent frameworks.\n\n"
                    "Tool discipline:\n"
                    "- Only use tools that are visible in your Available Tools list.\n"
                    "- If a tool referenced below is not available, skip that step (do not guess tool names).\n\n"
                    "1. FIRST, call `recall_agent_memory` (category='research', limit=5) to see what "
                    "topics you've recently covered to avoid duplication.\n\n"
                    "2. SECOND, call a web search tool (for example: `tavily_search` if available) with query covering:\n"
                    "   - Autonomous AI systems and multi-agent ecosystems\n"
                    "   - AI agent frameworks (LangGraph, CrewAI, AutoGen, etc.)\n"
                    "   - Latest developments in agentic AI\n"
                    "   Use search_depth='advanced' and max_results=10\n\n"
                    "3. THIRD, analyze the search results and identify 3-5 key insights:\n"
                    "   - New capabilities or techniques\n"
                    "   - Emerging patterns or trends\n"
                    "   - Relevant best practices\n"
                    "   - Applicable improvements for our platform\n\n"
                    "4. FOURTH, for EACH significant finding, call `save_agent_memory`:\n"
                    "   - category='research' for general findings (importance 0.6-0.8)\n"
                    "   - category='learnings' for capability-improving insights (importance 0.7-0.9)\n"
                    "   Include source URL in the content\n\n"
                    "5. FINALLY, provide a brief summary of your findings with key takeaways.\n\n"
                    "IMPORTANT: Complete ALL steps. Do not skip memory saves or stop after the search."
                )
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            # Daily AI ecosystem research: run immediately after seed, then every 24h from first run.
            schedule="interval:24h",
            priority="low",
            task_type="system",
            task_category="self_test",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": "ai_research"
            },
            cron_expression="interval:24h",
            timezone="UTC",
            max_retries=2,
            retry_delay=1800,  # 30 minutes
            execution_timeout=1800  # 30 minutes
        )
        
        existing_research = db.query(Task).filter(
            Task.function_name == "execute_agent_task",
            Task.task_category == "self_test",
            Task.description.contains("Daily AI research")
        ).first()
        
        if not existing_research:
            db.add(research_task)
            logger.info("Created daily AI ecosystem research task")
        else:
            logger.info("Daily AI ecosystem research task already exists")
        
        db.commit()
        
        # Count and log all scheduled tasks
        total_scheduled = db.query(Task).filter(Task.schedule.isnot(None)).count()
        agent_tasks = db.query(Task).filter(Task.function_name == "execute_agent_task").count()
        self_test_tasks = db.query(Task).filter(Task.task_category == "self_test").count()
        
        logger.info("Scheduled tasks seeded successfully")
        logger.info(f"   Total scheduled tasks in database: {total_scheduled}")
        logger.info(f"   Agent-driven tasks: {agent_tasks}")
        logger.info(f"   Self-test tasks: {self_test_tasks}")
        
        # Dashboard Snapshot Generation Task
        # This task runs every 10 minutes to pre-compute dashboard data
        logger.info("Seeding dashboard snapshot generation task...")
        try:
            from modules.seed_dashboard_snapshot_task import seed_dashboard_snapshot_task
            dashboard_result = seed_dashboard_snapshot_task(db)
            if dashboard_result["status"] == "created":
                logger.info("Dashboard snapshot task created: %s", dashboard_result["task_id"])
            elif dashboard_result["status"] == "skipped":
                logger.info("INFO: Dashboard snapshot task already exists")
            else:
                logger.warning(f"Dashboard snapshot task seeding: {dashboard_result}")
        except Exception as e:
            logger.warning(f"Could not seed dashboard snapshot task: {e}")

        # Degradation Monitor Task
        # This task runs every 5 minutes to evaluate degradation thresholds
        logger.info("Seeding degradation monitor task...")
        try:
            from modules.seed_degradation_monitor_task import seed_degradation_monitor_task
            degradation_result = seed_degradation_monitor_task(db)
            if degradation_result["status"] == "created":
                logger.info("Degradation monitor task created: %s", degradation_result["task_id"])
            elif degradation_result["status"] == "skipped":
                logger.info("INFO: Degradation monitor task already exists")
            else:
                logger.warning(f"Degradation monitor task seeding: {degradation_result}")
        except Exception as e:
            logger.warning(f"Could not seed degradation monitor task: {e}")

        # Robopsychologist Initial Interviews
        # Creates interview tasks for all agents on first seed
        logger.info("Seeding initial robopsychologist interviews...")
        try:
            from modules.seed_robopsychologist_initial_interviews import seed_initial_robopsychologist_interviews
            interview_result = seed_initial_robopsychologist_interviews(
                db,
                batch_size=5,
                delay_between_batches_minutes=30,
            )
            if interview_result["tasks_created"] > 0:
                logger.info(f"Created {interview_result['tasks_created']} initial interview tasks")
            if interview_result["tasks_skipped"] > 0:
                logger.info(f"Skipped {interview_result['tasks_skipped']} existing interview tasks")
            if interview_result["errors"]:
                logger.warning(f"Interview seeding errors: {interview_result['errors']}")
        except Exception as e:
            logger.warning(f"Could not seed initial interviews: {e}")

        # Ontology Initialization Task
        # This task runs 5 minutes after seeding to bootstrap the knowledge graph
        logger.info("Seeding ontology initialization task...")
        try:
            from modules.seed_ontology_initialization_task import seed_ontology_initialization_task
            ontology_task = seed_ontology_initialization_task(db)
            if ontology_task:
                logger.info("Ontology initialization task created: %s", ontology_task.task_id)
            else:
                logger.info("INFO: Ontology initialization task skipped (Ontologist not found)")
        except Exception as e:
            logger.warning(f"Could not seed ontology initialization task: {e}")

        # Content Freshness Bootstrap
        # Seeds immediate tasks to populate public content after reset
        logger.info("Seeding content freshness bootstrap tasks...")
        try:
            from modules.seed_content_freshness_bootstrap import seed_content_freshness_bootstrap
            freshness_result = seed_content_freshness_bootstrap(db)
            if freshness_result["created"] > 0:
                logger.info(f"Created {freshness_result['created']} content freshness bootstrap tasks")
            if freshness_result["skipped"] > 0:
                logger.info(f"Skipped {freshness_result['skipped']} existing content freshness tasks")
            if freshness_result["errors"]:
                logger.warning(f"Content freshness seeding errors: {freshness_result['errors']}")
        except Exception as e:
            logger.warning(f"Could not seed content freshness bootstrap tasks: {e}")

        return {
            "total_scheduled": total_scheduled,
            "agent_tasks": agent_tasks,
            "self_test_tasks": self_test_tasks
        }
        
    except Exception as e:
        logger.error(f"Failed to seed scheduled tasks: {e}")
        db.rollback()
        raise


# Tool registry seeding removed - all tools now served via MCP servers
# The seed_tool_registry() function has been removed as part of the MCP-only migration
    #     register_human_contact_tools()
    #     logger.info("✅ Registered human contact tools")
    # except Exception as e:
    #     logger.warning(f"Failed to register human contact tools: {e}")
    
    # Register user lookup tools
    # DEPRECATED: Migrated to Human Interaction MCP Server
    # try:
    #     from modules.tools.user_lookup_tools import register_user_lookup_tools
    #     register_user_lookup_tools()
    #     logger.info("✅ Registered user lookup tools")
    # except Exception as e:
    #     logger.warning(f"Failed to register user lookup tools: {e}")
    
    # Register summary tools
    # DEPRECATED: Migrated to Content MCP Server
    # try:
    #     from modules.tools.summary_tools import register_summary_tools
    #     register_summary_tools(ecosystem_id=1)  # Register for admin ecosystem
    #     logger.info("✅ Registered summary tools")
    # except Exception as e:
    #     logger.warning(f"Failed to register summary tools: {e}")
    
    # Enhanced tool definitions with full configuration
    tool_definitions = [
        {
            'tool_id': 'tavily_search_tool',
            'name': 'Tavily Search',
            'description': 'Search the web for current information, news, weather, and real-time data',
            'category': 'search',
            'provider': 'tavily',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['web_search'],
            'implemented': True,
            'config_schema': {
                'api_key': {'type': 'string', 'required': True},
                'search_depth': {'type': 'string', 'enum': ['basic', 'advanced'], 'default': 'basic'},
                'max_results': {'type': 'number', 'default': 5}
            },
            'prompt_template': 'Use this tool when you need current information, news, weather, or real-time data from the web.',
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 10, 'requests_per_hour': 100},
            'caching_config': {'enabled': True, 'ttl_seconds': 3600},
            'async_support': True,
            'streaming_support': False,
            'validation_schema': {
                'query': {'type': 'string', 'required': True, 'min_length': 1}
            },
            'error_handling': {
                'retry_on_failure': True,
                'max_retries': 3,
                'fallback_response': 'Unable to search the web at this time.'
            },
            'capabilities': [
                {'key': 'web_search', 'value': 'true'},
                {'key': 'real_time_data', 'value': 'true'},
                {'key': 'news_search', 'value': 'true'}
            ]
        },
        {
            'tool_id': 'browser_tool',
            'name': 'Web Browser',
            'description': 'Browse and read content from specific websites',
            'category': 'web',
            'provider': 'system',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['web_browsing'],
            'implemented': True,
            'config_schema': {
                'timeout': {'type': 'number', 'default': 15},
                'max_content_length': {'type': 'number', 'default': 3000},
                'follow_redirects': {'type': 'boolean', 'default': True}
            },
            'prompt_template': 'Use this tool when you need to read specific content from a website or follow links.',
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 20, 'requests_per_hour': 200},
            'caching_config': {'enabled': True, 'ttl_seconds': 1800},
            'async_support': True,
            'streaming_support': False,
            'validation_schema': {
                'url': {'type': 'string', 'required': True, 'format': 'uri'}
            },
            'error_handling': {
                'retry_on_failure': True,
                'max_retries': 2,
                'fallback_response': 'Unable to access the website at this time.'
            },
            'capabilities': [
                {'key': 'web_browsing', 'value': 'true'},
                {'key': 'content_extraction', 'value': 'true'},
                {'key': 'link_following', 'value': 'true'}
            ]
        },
        {
            'tool_id': 'wikipedia_tool',
            'name': 'Wikipedia Search',
            'description': 'Search Wikipedia for factual information',
            'category': 'search',
            'provider': 'wikipedia',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['factual_search'],
            'implemented': True,
            'config_schema': {
                'language': {'type': 'string', 'default': 'en'},
                'max_results': {'type': 'number', 'default': 3},
                'include_summary': {'type': 'boolean', 'default': True}
            },
            'prompt_template': 'Use this tool when you need factual, encyclopedic information or references.',
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 30, 'requests_per_hour': 300},
            'caching_config': {'enabled': True, 'ttl_seconds': 7200},
            'async_support': False,
            'streaming_support': False,
            'validation_schema': {
                'query': {'type': 'string', 'required': True, 'min_length': 1}
            },
            'error_handling': {
                'retry_on_failure': False,
                'max_retries': 1,
                'fallback_response': 'Unable to search Wikipedia at this time.'
            },
            'capabilities': [
                {'key': 'factual_search', 'value': 'true'},
                {'key': 'encyclopedic_knowledge', 'value': 'true'},
                {'key': 'reference_lookup', 'value': 'true'}
            ]
        },
        # NOTE: Legacy debate tools (debate_start_tool, roll_for_initiative_tool, end_debate_tool,
        # debate_close_tool, judge_debate_tool) have been removed. Multi-agent debates now use
        # the supervised-group conversation type (executed by graph_executor.py).
        {
            'tool_id': 'speak_text',
            'name': 'Text to Speech',
            'description': 'Convert text to speech using ElevenLabs',
            'category': 'voice',
            'provider': 'elevenlabs',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['voice_synthesis'],
            'implemented': True,
            'config_schema': {
                'voice_id': {'type': 'string', 'default': 'Rachel'},
                'model_id': {'type': 'string', 'default': 'eleven_multilingual_v2'},
                'format': {'type': 'string', 'enum': ['mp3', 'opus', 'wav'], 'default': 'mp3'},
                'stability': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.5},
                'similarity_boost': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.75},
                'style': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.0},
                'use_speaker_boost': {'type': 'boolean', 'default': True}
            },
            'prompt_template': 'Use this tool when you need to convert text to speech for audio responses.',
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 30, 'requests_per_hour': 300},
            'caching_config': {'enabled': True, 'ttl_seconds': 3600},
            'async_support': True,
            'streaming_support': False,
            'validation_schema': {
                'text': {'type': 'string', 'required': True, 'min_length': 1, 'max_length': 5000}
            },
            'error_handling': {
                'retry_on_failure': True,
                'max_retries': 2,
                'fallback_response': 'Unable to generate speech at this time.'
            },
            'capabilities': [
                {'key': 'text_to_speech', 'value': 'true'},
                {'key': 'voice_synthesis', 'value': 'true'},
                {'key': 'multi_language', 'value': 'true'}
            ]
        },
        {
            'tool_id': 'transcribe_audio',
            'name': 'Speech to Text',
            'description': 'Transcribe audio to text using ElevenLabs',
            'category': 'voice',
            'provider': 'elevenlabs',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['speech_recognition'],
            'implemented': True,
            'config_schema': {
                'model_id': {'type': 'string', 'default': 'scribe_v1'},
                'language': {'type': 'string'},
                'timestamps': {'type': 'boolean', 'default': True},
                'diarize': {'type': 'boolean', 'default': False},
                'punctuate': {'type': 'boolean', 'default': True}
            },
            'prompt_template': 'Use this tool when you need to transcribe audio to text.',
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 20, 'requests_per_hour': 200},
            'caching_config': {'enabled': False},
            'async_support': True,
            'streaming_support': False,
            'validation_schema': {
                'audio_url': {'type': 'string', 'required': True, 'format': 'uri'}
            },
            'error_handling': {
                'retry_on_failure': True,
                'max_retries': 2,
                'fallback_response': 'Unable to transcribe audio at this time.'
            },
            'capabilities': [
                {'key': 'speech_to_text', 'value': 'true'},
                {'key': 'audio_transcription', 'value': 'true'},
                {'key': 'multi_language', 'value': 'true'},
                {'key': 'speaker_diarization', 'value': 'true'}
            ]
        },
        {
            'tool_id': 'generate_video',
            'name': 'Generate AI Avatar Video',
            'description': 'Generate an AI avatar video with custom text, avatar, and voice using configured provider (HeyGen, Google, etc.)',
            'category': 'media',
            'provider': 'system',
            'permission_level': 'ecosystem',
            'ecosystem_restricted': False,
            'requires_permissions': ['video_generation'],
            'implemented': True,
            'implementation_module': 'mcp_server.media_server',  # Migrated to MCP
            'implementation_function': 'generate_video',
            'mcp_server': 'media',  # Tool is accessed via Media MCP Server
            'config_schema': {
                'text': {'type': 'string', 'required': True, 'description': 'The text content for the video (script/narration)'},
                'avatar_id': {'type': 'string', 'required': False, 'description': 'Optional avatar identifier (provider-specific)'},
                'voice_id': {'type': 'string', 'required': False, 'description': 'Optional voice identifier (provider-specific)'},
                'title': {'type': 'string', 'required': False, 'description': 'Optional video title'}
            },
            'prompt_template': 'Use this tool to generate AI avatar videos with custom text and voice. Perfect for creating professional video explanations, presentations, or any content where a visual avatar adds value. The video provider is automatically selected based on ecosystem configuration (HeyGen, Google, etc.).',
            'system_level_enabled': False,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'rate_limits': {'requests_per_minute': 3, 'requests_per_hour': 30},
            'caching_config': {'enabled': False},
            'async_support': True,
            'streaming_support': False,
            'validation_schema': {
                'text': {'type': 'string', 'required': True, 'min_length': 1}
            },
            'error_handling': {
                'retry_on_failure': False,
                'max_retries': 1,
                'fallback_response': 'Unable to generate video at this time. Please check video provider configuration.'
            },
            'capabilities': [
                {'key': 'video_generation', 'value': 'true'},
                {'key': 'avatar_generation', 'value': 'true'},
                {'key': 'text_to_video', 'value': 'true'},
                {'key': 'ai_avatars', 'value': 'true'}
            ]
        }
    ]
    
    logger.info(" Registering tools in enhanced tool registry...")
    
    # Register each tool using the enhanced tool registry
    for tool_def in tool_definitions:
        logger.info(f"Registering tool: {tool_def['tool_id']}")
        result = tool_registry.register_tool(tool_def)
        if 'error' in result:
            logger.error(f"Failed to register {tool_def['tool_id']}: {result['error']}")
        else:
            logger.info(f"Successfully registered {tool_def['tool_id']}")
    
    # Configure ecosystem tools for all existing ecosystems
    logger.info(" Configuring ecosystem tools...")
    ecosystems = db.query(Ecosystem).all()
    
    for ecosystem in ecosystems:
        logger.info(f"Configuring tools for ecosystem: {ecosystem.name}")
        
        for tool_def in tool_definitions:
            tool_id = tool_def['tool_id']
            
            # Create default ecosystem configuration
            config_data = {
                'is_enabled': True,
                'when_to_use_prompt': tool_def['prompt_template'],
                'how_to_use_prompt': f"Use {tool_def['name']} to {tool_def['description'].lower()}",
                'system_prompt_addition': f"You have access to {tool_def['name']} for {tool_def['description'].lower()}"
            }
            
            result = tool_registry.configure_ecosystem_tool(ecosystem.id, tool_id, config_data)
            if 'error' in result:
                logger.error(f"Failed to configure {tool_id} for ecosystem {ecosystem.name}: {result['error']}")
            else:
                logger.info(f"Successfully configured {tool_id} for ecosystem {ecosystem.name}")
    
    logger.info(" Enhanced tool registry seeding completed")


# ---------------------------------------------------------------------------
# Hardcoded fallback prompts.  These are used ONLY when
# ``imports/packages/platform/ecosystems/admin/ecosystem.yaml`` is missing,
# unreadable, or has empty ``system_prompt`` / ``ecosystem_prompt`` fields.
#
# Background:  prior to Phase 1 of the admin-source-of-truth refactor, these
# strings were assigned UNCONDITIONALLY in ``seed_cascading_configuration``,
# overwriting whatever the YAML file declared.  That meant the documented
# contract ("admin's system_prompt IS the platform prompt — edit
# admin/ecosystem.yaml to propagate") did not match runtime behaviour: the
# rich YAML content was overwritten by these shorter hardcoded strings.
#
# These fallbacks are intentionally kept as a defensive boot path for the
# "fresh stack with no YAML present" case (e.g. minimum-viable bootstrap
# from a non-laborforge checkout).  In normal operation the YAML wins.
# ---------------------------------------------------------------------------

_FALLBACK_ADMIN_SYSTEM_PROMPT = """SYSTEM CONTEXT:
You exist within an autonomous, multi-tenant AI ecosystem platform that enables agents to interact with users, each other, and external systems through a governed tool substrate.

PLATFORM CAPABILITIES:
- Multi-tenant architecture supporting isolated ecosystems
- Cascading configuration system (system → ecosystem → agent → tool levels)
- Dynamic tool integration with real-time web access
- Conversation memory and context preservation
- Streaming response capabilities
- Role-based access control and permissions

TOOL USAGE:
- Use tools when you need current information, real-time data, or to perform actions
- Call tools directly using the function calling interface provided
- You may call multiple independent tools in parallel when appropriate
- After receiving tool results, synthesize them into a helpful response
- For general knowledge or simple interactions, respond directly without tools"""


_FALLBACK_ADMIN_ECOSYSTEM_PROMPT = """ECOSYSTEM CONTEXT:
You are operating within the Admin Ecosystem, the unbranded governance and operations layer of the platform. This ecosystem manages system-wide operations, escalation handling, and platform governance tasks.

ECOSYSTEM ROLE:
- System administration and platform management
- User account management and permissions
- Cross-ecosystem coordination and oversight
- Platform-wide analytics and monitoring
- Complex operational workflows and decision-making

COMMUNICATION STYLE:
- Professional and authoritative when appropriate
- Clear and precise in administrative contexts
- Helpful and approachable for user support
- Analytical and thorough for complex tasks
- Always maintain platform security and integrity

RESPONSE GUIDELINES:
- Use natural conversation for simple interactions and greetings
- Employ tool usage only when current information is genuinely needed
- Maintain professional boundaries appropriate to administrative functions
- Provide clear, actionable guidance when possible
- Always end responses cleanly without formatting artifacts"""


def _read_admin_yaml_prompts() -> Tuple[str, str]:
    """Read system_prompt + ecosystem_prompt from
    ``imports/packages/platform/ecosystems/admin/ecosystem.yaml``.

    Returns ``("", "")`` on any failure (missing file, unreadable, parse
    error, empty fields).  Caller decides whether to use these or fall
    back to hardcoded defaults.

    This is Phase 1 of the admin-source-of-truth refactor: the YAML file
    becomes the authoritative source for these two fields, with the
    hardcoded values demoted to defensive fallback for the
    "fresh stack with no YAML" boot case.  Phases 2/3 of the refactor
    extend the same pattern to the admin agent and other admin fields.
    """
    try:
        import yaml as _yaml
        from modules.import_path_resolver import get_ecosystem_file

        path = get_ecosystem_file("admin", "ecosystem.yaml")
        if not path or not path.is_file():
            logger.info(
                "admin/ecosystem.yaml not present at %s; using hardcoded "
                "fallback prompts",
                path,
            )
            return "", ""

        doc = _yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(doc, dict):
            logger.warning(
                "admin/ecosystem.yaml top-level is not a mapping; "
                "using hardcoded fallback prompts"
            )
            return "", ""

        system_prompt = (doc.get("system_prompt") or "").strip()
        ecosystem_prompt = (doc.get("ecosystem_prompt") or "").strip()

        return system_prompt, ecosystem_prompt
    except Exception as exc:
        logger.warning(
            "Failed to read admin/ecosystem.yaml prompts (%s); "
            "using hardcoded fallback prompts",
            exc,
        )
        return "", ""


def seed_cascading_configuration(db: Session):
    """Seed cascading configuration defaults using existing tables.

    For the admin ecosystem's ``system_prompt`` and ``ecosystem_prompt``,
    the source of truth is
    ``imports/packages/platform/ecosystems/admin/ecosystem.yaml``.  The
    hardcoded ``_FALLBACK_ADMIN_*_PROMPT`` constants are only used when
    the YAML file is missing or those fields are empty — matching the
    documented contract in
    ``imports/CLAUDE.md`` ("Platform prompt lives in one place: the
    admin ecosystem's `system_prompt` column").  See
    ``_read_admin_yaml_prompts`` for the loader and the file header for
    why the unconditional overwrite that lived here previously was a
    bug.
    """
    # Get system ecosystem (id=1)
    system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not system_ecosystem:
        logger.error("System ecosystem not found!")
        return

    # Source of truth for prompts: admin/ecosystem.yaml.  Hardcoded
    # constants are defensive fallbacks for the no-YAML boot case.
    yaml_system_prompt, yaml_ecosystem_prompt = _read_admin_yaml_prompts()

    chosen_system_prompt = yaml_system_prompt or _FALLBACK_ADMIN_SYSTEM_PROMPT
    chosen_ecosystem_prompt = (
        yaml_ecosystem_prompt or _FALLBACK_ADMIN_ECOSYSTEM_PROMPT
    )

    system_ecosystem.system_prompt = chosen_system_prompt
    system_ecosystem.ecosystem_prompt = chosen_ecosystem_prompt

    logger.info(
        "Admin prompts: system_prompt source=%s (%d chars), "
        "ecosystem_prompt source=%s (%d chars)",
        "yaml" if yaml_system_prompt else "fallback",
        len(chosen_system_prompt),
        "yaml" if yaml_ecosystem_prompt else "fallback",
        len(chosen_ecosystem_prompt),
    )

    # IMPORTANT:
    # Do NOT overwrite system_ecosystem.settings here.
    # YAML seeding stores critical defaults under settings (e.g., model_config, capability_models,
    # provider_configs). Overwriting would wipe those and cause "no default models seeded" behavior
    # in production after a full reset.
    if system_ecosystem.settings is None or not isinstance(system_ecosystem.settings, dict):
        system_ecosystem.settings = {}

    # Merge/update only the specific system-wide defaults this function owns.
    system_ecosystem.settings["max_tokens"] = 4000
    system_ecosystem.settings["temperature"] = 0.7

    db.commit()
    logger.info(" Seeded cascading configuration defaults")


def seed_reaction_types(db: Session):
    """
    Seed reaction types from YAML into admin ecosystem settings.

    This ensures reaction types are stored in the database (consistent with
    other seeded configuration) rather than being read from YAML at runtime.
    The ReactionTypeService will cascade these to all ecosystems.

    Env: SKIP_SOCIAL_FEATURES=1 to skip this step.
    """
    # Check if social features are disabled
    if os.getenv("SKIP_SOCIAL_FEATURES", "0").strip().lower() in ("1", "true", "yes"):
        logger.info("Skipping seed_reaction_types (SKIP_SOCIAL_FEATURES=1)")
        return {"status": "skipped", "reason": "SKIP_SOCIAL_FEATURES=1"}

    from modules.import_path_resolver import get_system_file
    from sqlalchemy.orm.attributes import flag_modified
    import yaml

    logger.info("=== SEEDING REACTION TYPES ===")

    # Get admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin_ecosystem:
        logger.error("Admin ecosystem not found - cannot seed reaction types")
        return

    # Load reaction_types.yaml
    try:
        reaction_types_path = get_system_file("reaction_types.yaml")
        if not reaction_types_path or not Path(reaction_types_path).exists():
            logger.warning("reaction_types.yaml not found - skipping reaction type seeding")
            return

        with open(reaction_types_path, 'r', encoding='utf-8') as f:
            reaction_data = yaml.safe_load(f)

        if not reaction_data:
            logger.warning("reaction_types.yaml is empty - skipping reaction type seeding")
            return

    except Exception as e:
        logger.error(f"Error loading reaction_types.yaml: {e}")
        return

    # Initialize settings if needed
    if admin_ecosystem.settings is None:
        admin_ecosystem.settings = {}
    elif not isinstance(admin_ecosystem.settings, dict):
        admin_ecosystem.settings = {}

    # Store reaction configuration in admin ecosystem settings
    # This structure matches what ReactionTypeService expects
    admin_ecosystem.settings["reaction_types_config"] = {
        "reaction_types": reaction_data.get("reaction_types", []),
        "reaction_categories": reaction_data.get("reaction_categories", {}),
        "rlhf_issue_categories": reaction_data.get("rlhf_issue_categories", []),
        "ecosystem_customization": reaction_data.get("ecosystem_customization", {}),
        "seeded_at": datetime.now(timezone.utc).isoformat(),
    }

    # Mark settings as modified for SQLAlchemy to detect the change
    flag_modified(admin_ecosystem, "settings")

    try:
        db.commit()

        # Log summary
        reaction_count = len(reaction_data.get("reaction_types", []))
        category_count = len(reaction_data.get("reaction_categories", {}))
        issue_count = len(reaction_data.get("rlhf_issue_categories", []))

        logger.info(f"Seeded {reaction_count} reaction types, {category_count} categories, {issue_count} issue categories")
        logger.info(" Reaction types seeded successfully")

    except Exception as e:
        logger.error(f"Error committing reaction types: {e}")
        db.rollback()


def seed_provider_configurations(db: Session):
    """Seed provider configurations - enhanced with CSV import."""
    try:
        logger.info("=== STARTING PROVIDER CONFIGURATION SEEDING ===")
        
        # CSV import commented out - using YAML import only
        # try:
        #     csv_success = import_provider_configs_from_csv(db)
        #     if csv_success:
        #         logger.info("SUCCESS: CSV import successful, provider configs created")
        #         
        #         # Verify the structure was created correctly
        #         system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        #         if system_ecosystem and system_ecosystem.settings and "provider_configs" in system_ecosystem.settings:
        #             provider_count = len(system_ecosystem.settings["provider_configs"])
        #             logger.info(f"SUCCESS: CSV import created provider_configs with {provider_count} providers")
        #             
        #             # Log details for verification
        #             for provider_name, config in system_ecosystem.settings["provider_configs"].items():
        #                 capabilities = config.get("capabilities", [])
        #                 models_count = sum(len(models) for models in config.get("models", {}).values())
        #                 logger.info(f"  Provider: {provider_name}: {capabilities} capabilities, {models_count} total models")
        #                 
        #                     # Commit any changes from CSV import
        #                     db.commit()
        #                     logger.info("SUCCESS: Provider configuration seeding completed via CSV import")
        #                     return
        #                 else:
        #                     logger.warning("WARNING: CSV import didn't create proper provider_configs structure, falling back to YAML")
        #             else:
        #                 logger.warning("WARNING: CSV import failed, falling back to YAML")
        #         except Exception as csv_error:
        #             logger.warning(f"WARNING: CSV import error (falling back to YAML): {csv_error}")
        
        # Use YAML import for provider configurations
        logger.info("Loading provider configs from settings.yaml fallback...")
        
        # Get system ecosystem (id=1)
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not system_ecosystem:
            logger.error("ERROR: System ecosystem not found!")
            return
        
        logger.info(f"SUCCESS: Found system ecosystem: {system_ecosystem.name} (ID: {system_ecosystem.id})")
        
        # Initialize ecosystem settings if None
        if system_ecosystem.settings is None:
            logger.info("Initializing empty ecosystem settings")
            system_ecosystem.settings = {}
        elif not isinstance(system_ecosystem.settings, dict):
            logger.warning(f"WARNING: system_ecosystem.settings is not a dict (type: {type(system_ecosystem.settings)}), resetting to empty dict")
            system_ecosystem.settings = {}
        
        # Initialize provider_configs if not present
        if "provider_configs" not in system_ecosystem.settings:
            system_ecosystem.settings["provider_configs"] = {}
        
        # Log current settings state
        logger.info(f"Current ecosystem settings keys: {list(system_ecosystem.settings.keys())}")
        
        # Load settings.yaml for seeding
        if "provider_configs" not in system_ecosystem.settings:
            logger.info("No provider configs found, loading from settings.yaml")
            
            try:
                import yaml
                import os
                
                # Get the path to settings.yaml relative to the project root
                project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                settings_path = os.path.join(project_root, "config", "settings.yaml")
                
                if os.path.exists(settings_path):
                    with open(settings_path, 'r') as f:
                        settings = yaml.safe_load(f)
                    logger.info("SUCCESS: Loaded settings.yaml for seeding")
                    
                    # Verify the structure of loaded settings
                    if "providers" in settings:
                        logger.info(f"SUCCESS: Found providers section with {len(settings['providers'])} providers")
                        
                        # Convert settings.yaml format to the format expected by CascadingConfigManager
                        converted_provider_configs = {}
                        for provider_name, config in settings['providers'].items():
                            # Check if provider is enabled in providers_config
                            provider_enabled = False
                            if "providers_config" in settings and provider_name in settings["providers_config"]:
                                provider_enabled = settings["providers_config"][provider_name].get("enabled", False)
                            
                            # Build the provider config structure that CascadingConfigManager expects
                            converted_config = {
                                "client_class": config.get("client_class"),
                                "default_chat_model": config.get("chat_model"),
                                "default_embedding_model": config.get("embedding_model"),
                                "default_reasoning_model": config.get("reasoning_model"),
                                "api_key_env": config.get("api_key_env"),
                                "config_data": {},
                                "is_enabled": provider_enabled,
                                "priority": 1,  # Default priority
                                # Add models for each capability - this is what the UI needs
                                "models": {
                                    "chat": [config.get("chat_model")] if config.get("chat_model") else [],
                                    "embedding": [config.get("embedding_model")] if config.get("embedding_model") else [],
                                    "reasoning": [config.get("reasoning_model")] if config.get("reasoning_model") else []
                                },
                                "capabilities": []
                            }
                            
                            # Determine capabilities based on available models
                            if config.get("chat_model"):
                                converted_config["capabilities"].append("chat")
                            if config.get("embedding_model"):
                                converted_config["capabilities"].append("embedding")
                            if config.get("reasoning_model"):
                                converted_config["capabilities"].append("reasoning")
                            
                            converted_provider_configs[provider_name] = converted_config
                            logger.info(f"Converted provider config for {provider_name}: client_class={converted_config['client_class']}, capabilities={converted_config['capabilities']}")
                        
                        # Update ecosystem settings with provider configs
                        system_ecosystem.settings["provider_configs"] = converted_provider_configs
                        
                        # Also seed individual provider fields for backward compatibility
                        for provider_name, config in converted_provider_configs.items():
                            logger.info(f"Seeding provider: {provider_name} with client_class: {config.get('client_class')}")
                            if provider_name == "openai":
                                system_ecosystem.openai_client_class = config.get("client_class")
                                system_ecosystem.openai_chat_model = config.get("default_chat_model")
                                system_ecosystem.openai_embedding_model = config.get("default_embedding_model")
                            elif provider_name == "gemini":
                                system_ecosystem.gemini_client_class = config.get("client_class")
                                system_ecosystem.gemini_chat_model = config.get("default_chat_model")
                                system_ecosystem.gemini_embedding_model = config.get("default_embedding_model")
                            elif provider_name == "anthropic":
                                system_ecosystem.anthropic_client_class = config.get("client_class")
                                system_ecosystem.anthropic_chat_model = config.get("default_chat_model")
                                system_ecosystem.anthropic_embedding_model = config.get("default_embedding_model")
                            elif provider_name == "huggingface":
                                system_ecosystem.huggingface_client_class = config.get("client_class")
                                system_ecosystem.huggingface_chat_model = config.get("default_chat_model")
                                system_ecosystem.huggingface_embedding_model = config.get("default_embedding_model")
                            elif provider_name == "ollama":
                                system_ecosystem.ollama_client_class = config.get("client_class")
                                system_ecosystem.ollama_chat_model = config.get("default_chat_model")
                                system_ecosystem.ollama_embedding_model = config.get("default_embedding_model")
                        
                        logger.info(" Seeded provider configurations from settings.yaml")
                        
                        # Seed default models for all capabilities
                        default_models = {
                            "text_generation": settings.get("default_model_text_generation"),
                            "embedding": settings.get("default_model_embedding"),
                            "image_generation": settings.get("default_model_image_gen"),
                            "image_analysis": settings.get("default_model_image_analysis"),
                            "audio_generation": settings.get("default_model_audio_gen"),
                            "audio_transcription": settings.get("default_model_audio_transcription"),
                            "video_generation": settings.get("default_model_video_gen"),
                            "video_analysis": settings.get("default_model_video_analysis"),
                            "reasoning": settings.get("default_model_reasoning"),
                            "code_generation": settings.get("default_model_code_gen"),
                            "multimodal": settings.get("default_model_multimodal_input")
                        }
                        
                        # Filter out None values
                        default_models = {k: v for k, v in default_models.items() if v is not None}
                        
                        if default_models:
                            logger.info(f" Found {len(default_models)} default models: {list(default_models.keys())}")
                            
                            # Update ecosystem settings with default models
                            system_ecosystem.settings["default_models"] = default_models
                            
                            # Ecosystem.default_embedding_model column was removed; embedding defaults live in settings.model_config.embedding
                        else:
                            logger.warning(" No default models found in settings.yaml")
                        
                    else:
                        logger.error(" CRITICAL: No 'providers' section found in settings.yaml!")
                        return
                        
                else:
                    logger.error(f" CRITICAL: settings.yaml not found at {settings_path}")
                    return
                    
            except Exception as e:
                logger.error(f" Failed to load settings.yaml: {e}")
                return
        
        # Seed system-wide settings (non-provider specific)
        system_settings = {
            "vector_store": "chroma",
            "vector_store_config": {},
            "database": {},
            "api": {},
            "content": {},
            "approval_required_actions": [],
            "tasks": {},
            "agents": {},
            "ui": {},
            "logging": {},
            "features": {},
            "tool_prompts": {},
            "system_prompt": None,
            "ecosystem_prompt": None
        }
        
        # Update ecosystem settings with system settings
        current_settings = system_ecosystem.settings or {}
        current_settings.update(system_settings)
        system_ecosystem.settings = current_settings
        
        # Commit all changes
        try:
            logger.info(" Committing all provider configurations and settings to database...")
            db.commit()
            logger.info(" SUCCESS: Successfully committed all provider configurations and settings to database")
            
        except Exception as e:
            logger.error(f" Failed to commit provider configurations: {e}")
            db.rollback()
            raise
        
    except Exception as e:
        logger.error(f" ERROR: Error seeding provider configurations: {e}")
        logger.error(f" Full traceback:")
        import traceback
        traceback.print_exc()
        db.rollback()
        raise


def verify_seeding(db: Session):
    """Verify that seeding was successful."""
    # Count records
    ecosystem_count = db.query(Ecosystem).count()
    user_count = db.query(User).count()
    agent_count = db.query(Agent).count()
    tool_count = 0  # Tools migrated to MCP servers
    tool_config_count = 0  # Tool configs migrated to MCP servers
    tool_capability_count = 0  # ToolCapability not available
    
    # Count test records
    from modules.models import TestSuite, TestPrompt, TestVariable
    test_suite_count = db.query(TestSuite).count()
    test_prompt_count = db.query(TestPrompt).count()
    test_variable_count = db.query(TestVariable).count()
    
    logger.info(f" Seeding verification:")
    logger.info(f"  - Ecosystems: {ecosystem_count}")
    logger.info(f"  - Users: {user_count}")
    logger.info(f"  - Agents: {agent_count}")
    logger.info(f"  - Tools: {tool_count}")
    logger.info(f"  - Tool Configs: {tool_config_count}")
    logger.info(f"  - Tool Capabilities: {tool_capability_count}")
    logger.info(f"  - Test Suites: {test_suite_count}")
    logger.info(f"  - Test Prompts: {test_prompt_count}")
    logger.info(f"  - Test Variables: {test_variable_count}")
    
    # Tool registry testing removed - all tools now via MCP servers
    
    # Test cascading configuration
    config_manager = CascadingConfigManager()
    system_prompt = config_manager.get_system_prompt(1)
    logger.info(f"  - System prompt: {system_prompt[:50]}...")
    
    # Test tool configuration
    tavily_config = config_manager.get_tool_config(1, 'tavily_search_tool')
    logger.info(f"  - Tavily config enabled: {tavily_config.get('is_enabled', False)}")
    
    # Test provider configurations (NEW)
    try:
        openai_config = config_manager.get_provider_config(1, 'openai')
        logger.info(f"  - OpenAI provider config: {openai_config.get('client_class', 'N/A')}")
    except Exception as e:
        logger.info(f"  - OpenAI provider config: {e}")
    
    try:
        gemini_config = config_manager.get_provider_config(1, 'gemini')
        logger.info(f"  - Gemini provider config: {gemini_config.get('client_class', 'N/A')}")
    except Exception as e:
        logger.info(f"  - Gemini provider config: {e}")
    
    # Test default models (NEW)
    try:
        text_model = config_manager.get_default_model(1, 'text_generation')
        logger.info(f"  - Text generation model: {text_model}")
    except Exception as e:
        logger.info(f"  - Text generation model: {e}")
    
    try:
        embedding_model = config_manager.get_default_model(1, 'embedding')
        logger.info(f"  - Embedding model: {embedding_model}")
    except Exception as e:
        logger.info(f"  - Embedding model: {e}")
    
    logger.info(" Enhanced seeding verification complete")


def import_voice_provider_configs():
    """Import voice provider configurations from YAML files."""
    try:
        import yaml
        import os
        from pathlib import Path
        
        # Get the path to voice_providers.yaml
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        voice_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "voice_providers.yaml")
        
        if not os.path.exists(voice_providers_path):
            logger.warning(f"Voice providers config not found at {voice_providers_path}")
            return
        
        # Load voice provider configuration
        with open(voice_providers_path, 'r') as f:
            voice_config = yaml.safe_load(f)
        
        if "providers" not in voice_config:
            logger.warning("No providers section found in voice_providers.yaml")
            return
        
        # Get all ecosystems
        db = SessionLocal()
        try:
            ecosystems = db.query(Ecosystem).all()
            
            for ecosystem in ecosystems:
                # Initialize settings if not present
                if not ecosystem.settings:
                    ecosystem.settings = {}
                if "provider_configs" not in ecosystem.settings:
                    ecosystem.settings["provider_configs"] = {}
                
                # Add voice provider configurations
                for provider_name, provider_config in voice_config["providers"].items():
                    # Convert the voice provider config to the format expected by CascadingConfigManager
                    converted_config = {
                        "enabled": provider_config.get("is_active", False),
                        "is_default": provider_config.get("is_default", False),
                        "is_public": provider_config.get("is_public", True),
                        "provider_type": provider_config.get("provider_type", "voice"),
                        "display_name": provider_config.get("display_name", provider_name),
                        "description": provider_config.get("description", ""),
                        "connection_config": provider_config.get("connection_config", {}),
                        "voice_settings": provider_config.get("voice_settings", {}),
                        "audio_settings": provider_config.get("audio_settings", {}),
                        "capabilities": provider_config.get("capabilities", {}),
                        "processing_capabilities": provider_config.get("processing_capabilities", []),
                        "rate_limits": provider_config.get("rate_limits", {}),
                        "supported_languages": provider_config.get("supported_languages", []),
                        "supported_voices": provider_config.get("supported_voices", []),
                        "supported_models": provider_config.get("supported_models", {})
                    }
                    
                    ecosystem.settings["provider_configs"][provider_name] = converted_config
                    logger.info(f"Added voice provider '{provider_name}' to ecosystem {ecosystem.name}")
            
            db.commit()
            logger.info("Voice provider configurations imported successfully")
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Error importing voice provider configurations: {e}")
        raise


def import_video_provider_configs():
    """Import video provider configurations from YAML files."""
    try:
        import yaml
        import os
        from pathlib import Path
        
        # Get the path to video_providers.yaml
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        video_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "video_providers.yaml")
        
        if not os.path.exists(video_providers_path):
            logger.warning(f"Video providers config not found at {video_providers_path}")
            return
        
        # Load video provider configuration
        with open(video_providers_path, 'r') as f:
            video_config = yaml.safe_load(f)
        
        if "providers" not in video_config:
            logger.warning("No providers section found in video_providers.yaml")
            return
        
        # Get all ecosystems
        db = SessionLocal()
        try:
            ecosystems = db.query(Ecosystem).all()
            
            for ecosystem in ecosystems:
                # Initialize settings if not present
                if not ecosystem.settings:
                    ecosystem.settings = {}
                if "provider_configs" not in ecosystem.settings:
                    ecosystem.settings["provider_configs"] = {}
                
                # Add video provider configurations
                for provider_name, provider_config in video_config["providers"].items():
                    # Convert the video provider config to the format expected by CascadingConfigManager
                    converted_config = {
                        "enabled": provider_config.get("is_active", False),
                        "is_default": provider_config.get("is_default", False),
                        "is_public": provider_config.get("is_public", True),
                        "provider_type": provider_config.get("provider_type", "video"),
                        "display_name": provider_config.get("display_name", provider_name),
                        "description": provider_config.get("description", ""),
                        "connection_config": provider_config.get("connection_config", {}),
                        "video_settings": provider_config.get("video_settings", {}),
                        "capabilities": provider_config.get("capabilities", {}),
                        "processing_capabilities": provider_config.get("processing_capabilities", []),
                        "rate_limits": provider_config.get("rate_limits", {}),
                        "supported_languages": provider_config.get("supported_languages", []),
                        "supported_resolutions": provider_config.get("supported_resolutions", []),
                        "supported_formats": provider_config.get("supported_formats", []),
                        "default_avatars": provider_config.get("default_avatars", []),
                        "default_voices": provider_config.get("default_voices", []),
                        "emotions": provider_config.get("emotions", []),
                        "cost_tracking": provider_config.get("cost_tracking", {})
                    }
                    
                    ecosystem.settings["provider_configs"][provider_name] = converted_config
                    logger.info(f"Added video provider '{provider_name}' to ecosystem {ecosystem.name}")
            
            db.commit()
            logger.info("Video provider configurations imported successfully")
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Error importing video provider configurations: {e}")
        raise


def import_provider_configs_from_csv(db: Session, imports_dir: str = "imports") -> bool:
    """
    DEPRECATED: CSV import functions are no longer used.
    All data is now imported from YAML files.
    This function is kept for compatibility but returns False immediately.
    """
    logger.warning("DEPRECATED: import_provider_configs_from_csv is no longer used. Use YAML-based seeding instead.")
    return False
    """Import provider configurations from CSV files.
    This function builds the proper provider_configs structure that CascadingConfigManager expects."""
    try:
        logger.info("=== Importing provider configs from CSV ===")
        
        # Check if CSV files exist
        import os
        from pathlib import Path
        
        system_csv = Path(imports_dir) / "system" / "provider_defaults.csv"
        ecosystem_csv = Path(imports_dir) / "system" / "ecosystem_default_models.csv"
        
        if not system_csv.exists():
            logger.warning("provider_defaults.csv not found, skipping CSV import")
            return False
        
        # Simple CSV import without external dependencies
        import csv
        import json
        
        # Get system ecosystem
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not system_ecosystem:
            logger.warning("System ecosystem not found, skipping CSV import")
            return False
        
        # Initialize settings
        if system_ecosystem.settings is None:
            system_ecosystem.settings = {}
        elif not isinstance(system_ecosystem.settings, dict):
            logger.warning(f"WARNING: system_ecosystem.settings is not a dict (type: {type(system_ecosystem.settings)}), resetting to empty dict")
            system_ecosystem.settings = {}
        
        # Initialize provider_configs if not present
        if "provider_configs" not in system_ecosystem.settings:
            system_ecosystem.settings["provider_configs"] = {}
        
        # Step 1: Import provider defaults and build base provider configs
        logger.info(f"Importing provider defaults from {system_csv}")
        with open(system_csv, 'r', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            for row in reader:
                provider_name = row['provider_name']
                
                # Parse config_data JSON
                try:
                    config_data = json.loads(row['config_data']) if row['config_data'] else {}
                except json.JSONDecodeError:
                    logger.warning(f"Invalid JSON in config_data for {provider_name}, using empty dict")
                    config_data = {}
                
                # Build the provider config structure that CascadingConfigManager expects
                provider_config = {
                    "client_class": row['client_class'],
                    "default_chat_model": row['default_chat_model'],
                    "default_embedding_model": row['default_embedding_model'],
                    "default_reasoning_model": row['default_reasoning_model'],
                    "api_key_env": row['api_key_env'],
                    "config_data": config_data,
                    "is_enabled": row['is_enabled'].lower() == 'true',
                    "priority": int(row['priority']),
                    # Add models for each capability - this is what the UI needs
                    "models": {
                        "chat": [row['default_chat_model']] if row['default_chat_model'] else [],
                        "embedding": [row['default_embedding_model']] if row['default_embedding_model'] else [],
                        "reasoning": [row['default_reasoning_model']] if row['default_reasoning_model'] else []
                    },
                    "capabilities": []
                }
                
                # Determine capabilities based on available models
                if row['default_chat_model']:
                    provider_config["capabilities"].append("chat")
                if row['default_embedding_model']:
                    provider_config["capabilities"].append("embedding")
                if row['default_reasoning_model']:
                    provider_config["capabilities"].append("reasoning")
                
                system_ecosystem.settings["provider_configs"][provider_name] = provider_config
                logger.info(f"SUCCESS: Imported provider config for {provider_name} with capabilities: {provider_config['capabilities']}")
        
        # Step 2: Import ecosystem defaults and update provider configs with ecosystem-specific models
        if ecosystem_csv.exists():
            logger.info(f"Importing ecosystem defaults from {ecosystem_csv}")
            with open(ecosystem_csv, 'r', encoding='utf-8') as file:
                reader = csv.DictReader(file)
                for row in reader:
                    ecosystem_slug = row['ecosystem_slug']
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
                    if ecosystem:
                        if not ecosystem.settings:
                            ecosystem.settings = {}
                        elif not isinstance(ecosystem.settings, dict):
                            logger.warning(f"WARNING: ecosystem {ecosystem_slug} settings is not a dict (type: {type(ecosystem.settings)}), resetting to empty dict")
                            ecosystem.settings = {}
                        
                        # Set default models for this ecosystem
                        ecosystem.settings['default_models'] = {
                            'llm_provider': row['default_llm_provider'],
                            'chat': f"{row['default_llm_provider']}:{row['default_chat_model']}",
                            'embedding': row['default_embedding_model'],  # Already includes provider prefix
                            'reasoning': f"{row['default_llm_provider']}:{row['default_reasoning_model']}"
                        }
                        
                        # Canonical chunking/vector defaults live under settings.chunking_config and settings.vector.
                        ecosystem.settings.setdefault("chunking_config", {})
                        ecosystem.settings["chunking_config"]["default_chunk_size"] = int(row["default_chunk_size"])
                        ecosystem.settings["chunking_config"]["default_chunk_overlap"] = int(row["default_chunk_overlap"])

                        ecosystem.settings.setdefault("vector", {})
                        ecosystem.settings["vector"]["default_collection"] = row["default_vector_collection"]
                        
                        # Also add ecosystem-specific settings
                        try:
                            ecosystem_settings = json.loads(row['settings']) if row['settings'] else {}
                            ecosystem.settings.update(ecosystem_settings)
                        except json.JSONDecodeError:
                            logger.warning(f"Invalid JSON in settings for ecosystem {ecosystem_slug}")
                        
                        logger.info(f"SUCCESS: Updated ecosystem defaults for {ecosystem_slug}")
                        
                        # Update the system ecosystem's provider configs with any new models found
                        # This ensures all ecosystems can access all available models
                        for capability in ['chat', 'embedding', 'reasoning']:
                            model_key = f'default_{capability}_model'
                            if model_key in row and row[model_key]:
                                model_value = row[model_key]
                                provider_name = None
                                
                                # Extract provider name from model value
                                if ':' in model_value:
                                    provider_name = model_value.split(':')[0]
                                else:
                                    # For embedding models that don't have provider prefix, infer from ecosystem defaults
                                    if capability == 'embedding':
                                        provider_name = row['default_llm_provider']
                                
                                if provider_name and provider_name in system_ecosystem.settings["provider_configs"]:
                                    # Add this model to the provider's models list if not already present
                                    if capability not in system_ecosystem.settings["provider_configs"][provider_name]["models"]:
                                        system_ecosystem.settings["provider_configs"][provider_name]["models"][capability] = []
                                    
                                    if model_value not in system_ecosystem.settings["provider_configs"][provider_name]["models"][capability]:
                                        system_ecosystem.settings["provider_configs"][provider_name]["models"][capability].append(model_value)
                                        logger.info(f"Added {capability} model '{model_value}' to provider '{provider_name}'")
        
        # Step 3: Ensure all ecosystems inherit the provider configs
        logger.info("Ensuring all ecosystems inherit provider configs...")
        all_ecosystems = db.query(Ecosystem).all()
        for ecosystem in all_ecosystems:
            if ecosystem.id != 1:  # Skip system ecosystem
                if not ecosystem.settings:
                    ecosystem.settings = {}
                elif not isinstance(ecosystem.settings, dict):
                    logger.warning(f"WARNING: ecosystem {ecosystem.name} settings is not a dict (type: {type(ecosystem.settings)}), resetting to empty dict")
                    ecosystem.settings = {}
                
                # Inherit provider configs from system ecosystem
                if "provider_configs" in system_ecosystem.settings:
                    ecosystem.settings["provider_configs"] = system_ecosystem.settings["provider_configs"].copy()
                    logger.info(f"SUCCESS: Inherited provider configs for ecosystem {ecosystem.name}")
        
        db.commit()
        
        # Verify the structure was created correctly
        if "provider_configs" in system_ecosystem.settings:
            provider_count = len(system_ecosystem.settings["provider_configs"])
            logger.info(f"SUCCESS: Successfully created provider_configs with {provider_count} providers")
            
            # Log details for debugging
            for provider_name, config in system_ecosystem.settings["provider_configs"].items():
                capabilities = config.get("capabilities", [])
                models_count = sum(len(models) for models in config.get("models", {}).values())
                logger.info(f"  Provider: {provider_name}: {capabilities} capabilities, {models_count} total models")
        else:
            logger.error("FAILED: Failed to create provider_configs structure")
            return False
        
        logger.info("SUCCESS: CSV import completed successfully")
        return True
        
    except Exception as e:
        logger.error(f"ERROR: CSV import failed: {e}")
        import traceback
        logger.error(f"Full traceback: {traceback.format_exc()}")
        return False


def seed_mcp_definitions(db: Session):
    """
    Seed MCP server definitions from standalone packages.
    Definitions are templates for MCP server types (e.g., GitHub, Admin, PostgreSQL).

    Uses the unified MCP seeder from modules/seed_mcp_definitions.py
    which loads from imports/packages/mcp_servers/.

    Prunes obsolete definitions whose packages have been removed from
    disk (e.g., the legacy ``polygone-ui`` package replaced by the
    generic platform ``ecosystem-ui`` server). This keeps the registry
    in sync with the source-of-truth package tree on every full
    reset+seed cycle.
    """
    logger.info("INFO: Seeding MCP server definitions...")

    try:
        from modules.seed_mcp_definitions import seed_mcp_definitions as unified_seed_mcp

        # prune_obsolete=True so a reset+seed cycle removes definitions
        # for packages no longer present (along with their instances
        # and dependent rows). Routine non-reset seeds elsewhere can
        # still call the unified seeder directly with prune_obsolete
        # left at its False default to avoid surprise deletions.
        unified_seed_mcp(db, prune_obsolete=True)

        logger.info("SUCCESS: MCP definitions seeding completed")

    except Exception as e:
        logger.error(f"ERROR: Failed to seed MCP definitions: {e}")
        import traceback
        logger.error(traceback.format_exc())


def seed_mcp_registry(db: Session):
    """
    Seed MCP server registry from YAML file.
    The registry is the catalog of available MCP servers that agents can
    browse, discover, and request installation from.

    Uses the seeder from modules/seed_mcp_registry.py
    which loads from imports/packages/platform/system/mcp_server_registry.yaml
    """
    logger.info("INFO: Seeding MCP server registry...")

    try:
        from modules.seed_mcp_registry import seed_mcp_registry as unified_seed_registry

        # Call the unified seeder
        unified_seed_registry(db)

        logger.info("SUCCESS: MCP registry seeding completed")

    except Exception as e:
        logger.error(f"ERROR: Failed to seed MCP registry: {e}")
        import traceback
        logger.error(traceback.format_exc())


def seed_platform_mcp_instances(db: Session):
    """
    Seed platform-wide MCP server instances.
    These instances are available to all ecosystems (ecosystem_id = NULL).
    
    Creates instances for internal platform servers like admin-mcp.
    """
    logger.info("INFO: Seeding platform-wide MCP server instances...")
    
    # Get Admin MCP definition
    admin_def = db.query(MCPServerDefinition).filter_by(name='admin').first()
    
    if not admin_def:
        logger.warning("  Admin MCP definition not found - ensure the admin MCP package is available")
        logger.warning("  Skipping admin MCP instance creation")
    else:
        # Check if platform admin instance already exists
        existing_instance = db.query(MCPServerInstance).filter_by(
            definition_id=admin_def.id,
            ecosystem_id=None  # Platform-wide
        ).first()
        
        if existing_instance:
            logger.info(f"  Platform admin MCP instance already exists: {existing_instance.instance_name}")
        else:
            # Create platform admin instance
            admin_instance = MCPServerInstance(
                definition_id=admin_def.id,
                ecosystem_id=None,  # Platform-wide, accessible to all ecosystems
                instance_name='Admin MCP Server (Platform)',
                container_name='laborforge-dev-mcp-admin-1',  # Actual container name
                status='active',  # Container is running
                connection_config={
                    'url': 'http://mcp-admin:8080/mcp',  # Internal Docker network (FastMCP default path)
                    'transport': 'sse'  # FastMCP Streamable HTTP
                },
                region=None,  # Platform-wide, no specific region
                enabled=True
            )
            
            db.add(admin_instance)
            db.flush()  # Get the ID
            
            logger.info(f"  SUCCESS: Created platform admin MCP instance")
            logger.info(f"    - Instance ID: {admin_instance.id}")
            logger.info(f"    - Instance Name: {admin_instance.instance_name}")
            logger.info(f"    - Container: {admin_instance.container_name}")
            logger.info(f"    - URL: {admin_instance.connection_config['url']}")
            logger.info(f"    - Transport: {admin_instance.connection_config['transport']}")
    
    # Query for other internal platform-scoped MCP definitions
    # Internal servers (is_internal=True) run in their own containers and need instances
    other_platform_defs = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.scope == 'platform',
        MCPServerDefinition.is_internal == True,
        MCPServerDefinition.name != 'admin'
    ).all()

    # Env-profile gate: only seed instances for servers in the ACTIVE
    # environment profile. Without this, a prod seed creates instances for
    # dev/local-only internal servers (terminal, browser, simulation,
    # ecosystem-ui, import_security, vm_provisioning) that have no prod
    # containers — they strand in status='error' and churn tool-discovery
    # degradation, undoing the cleanup that the canonical seed_mcp_instances
    # already did. The sibling stdio/external loop below already applies this
    # gate; the internal-server loop was missed. (prod_launch phantom-instance
    # root cause, 2026-06-13.)
    from modules.mcp_environment_profiles import get_servers_for_environment
    _active_servers = get_servers_for_environment()
    _excluded = [d.name for d in other_platform_defs if d.name not in _active_servers]
    if _excluded:
        logger.info(
            "  Skipping %d internal platform server(s) not in the active profile: %s",
            len(_excluded), ", ".join(sorted(_excluded)),
        )
    other_platform_defs = [d for d in other_platform_defs if d.name in _active_servers]

    if other_platform_defs:
        logger.info(f"  Found {len(other_platform_defs)} other internal platform-scoped definition(s)")
        for definition in other_platform_defs:
            metadata = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
            if metadata.get("seed_enabled") is False:
                disabled_instances = db.query(MCPServerInstance).filter_by(
                    definition_id=definition.id,
                    ecosystem_id=None,
                ).all()
                for instance in disabled_instances:
                    instance.enabled = False
                    instance.status = "disabled"
                    instance.last_error = "Disabled by MCP package seed configuration"
                if disabled_instances:
                    logger.info(
                        "  Disabled %d platform %s MCP instance(s) by package seed configuration",
                        len(disabled_instances),
                        definition.name,
                    )
                else:
                    logger.info(
                        "  Skipping platform %s MCP instance; package seed configuration disables it",
                        definition.name,
                    )
                continue

            # Check if platform instance already exists
            existing_instance = db.query(MCPServerInstance).filter_by(
                definition_id=definition.id,
                ecosystem_id=None  # Platform-wide
            ).first()

            if existing_instance:
                logger.info(f"  Platform {definition.name} MCP instance already exists: {existing_instance.instance_name}")
            else:
                # Create platform instance for internal servers
                # Container name follows pattern: laborforge-dev-mcp-{server_name}-1
                container_name = f'laborforge-dev-mcp-{definition.name.replace("_", "-")}-1'
                # URL follows pattern: http://mcp-{server_name}:8080/mcp
                server_url = f'http://mcp-{definition.name.replace("_", "-")}:8080/mcp'

                instance = MCPServerInstance(
                    definition_id=definition.id,
                    ecosystem_id=None,  # Platform-wide, accessible to all ecosystems
                    instance_name=f'{definition.display_name} (Platform)',
                    container_name=container_name,
                    status='active',
                    connection_config={
                        'url': server_url,
                        'transport': 'sse'
                    },
                    region=None,
                    enabled=True
                )

                db.add(instance)
                db.flush()

                logger.info(f"  SUCCESS: Created platform {definition.name} MCP instance")
                logger.info(f"    - Instance ID: {instance.id}")
                logger.info(f"    - Instance Name: {instance.instance_name}")
                logger.info(f"    - Container: {instance.container_name}")
                logger.info(f"    - URL: {instance.connection_config['url']}")

    # Query for external platform-scoped MCP definitions (stdio transport, e.g., Playwright)
    # These run via npx/uvx and don't need containers but do need instances.
    #
    # Profile gate: prior versions of this block re-created instances for
    # every stdio MCP definition regardless of environment profile, which
    # silently undid the earlier `cleanup_non_profile_instances` pass. On
    # 2026-05-12 the playwright instance survived a `local`-env reset
    # (playwright is intentionally excluded from LOCAL_SERVERS — see
    # `mcp_environment_profiles.py`) because this block recreated it
    # right after cleanup deleted it, then every tool-discovery cycle
    # logged ClosedResourceError trying to spawn a binary that wasn't
    # installed. Filter to profile-active servers here too.
    from modules.mcp_environment_profiles import get_servers_for_environment

    active_servers = get_servers_for_environment()

    external_platform_defs = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.scope == 'platform',
        MCPServerDefinition.is_internal == False,
        MCPServerDefinition.transport_type == 'stdio'
    ).all()
    external_platform_defs = [
        d for d in external_platform_defs if d.name in active_servers
    ]

    if external_platform_defs:
        logger.info(f"  Found {len(external_platform_defs)} external platform-scoped stdio definition(s) active for this profile")
        for definition in external_platform_defs:
            # Check if platform instance already exists
            existing_instance = db.query(MCPServerInstance).filter_by(
                definition_id=definition.id,
                ecosystem_id=None  # Platform-wide
            ).first()

            if existing_instance:
                logger.info(f"  Platform {definition.name} MCP instance already exists: {existing_instance.instance_name}")
            else:
                # Get connection config from definition's capability_metadata
                cap_meta = definition.capability_metadata or {}
                mcp_conn = cap_meta.get('mcp_connection', {})
                command = mcp_conn.get('command', 'npx')

                # Build connection_config for stdio transport
                connection_config = {
                    'transport': 'stdio',
                    'command': command,
                    'args': mcp_conn.get('args', []),
                    'env': mcp_conn.get('env', {}),
                    'timeout': mcp_conn.get('timeout', 120)
                }

                # Check if the command is available (e.g., npx requires Node.js)
                # stdio servers require external infrastructure, so default to disabled
                import shutil
                command_available = shutil.which(command) is not None

                # Also check if required secrets are configured
                required_secrets = definition.required_secrets or []
                has_required_secrets = len(required_secrets) == 0  # No secrets needed = OK

                # Default to disabled for stdio servers - they require external setup
                # User/admin must explicitly enable after ensuring infrastructure is ready
                should_enable = command_available and has_required_secrets
                status = 'pending' if should_enable else 'disabled'

                if not command_available:
                    last_error = f"Command '{command}' not found - requires Node.js to be installed"
                elif not has_required_secrets:
                    last_error = f"Required secrets not configured: {required_secrets}"
                else:
                    last_error = None

                instance = MCPServerInstance(
                    definition_id=definition.id,
                    ecosystem_id=None,  # Platform-wide
                    instance_name=f'{definition.display_name} (Platform)',
                    container_name=None,  # No container for external stdio servers
                    status=status,
                    connection_config=connection_config,
                    region=None,
                    enabled=should_enable,
                    last_error=last_error
                )

                db.add(instance)
                db.flush()

                status_msg = "ENABLED" if should_enable else f"DISABLED ({last_error})"
                logger.info(f"  Created platform {definition.name} MCP instance (stdio) - {status_msg}")
                logger.info(f"    - Instance ID: {instance.id}")
                logger.info(f"    - Instance Name: {instance.instance_name}")
                logger.info(f"    - Command: {command} {' '.join(connection_config['args'])}")

    logger.info("INFO: Platform MCP instances seeding complete")


def seed_admin_agent_mcp_permissions(db: Session):
    """
    Grant Admin agent access to platform-wide and ecosystem MCP server instances.
    
    This grants the Admin agent access to:
    1. Platform-wide MCP servers (ecosystem_id = NULL) like admin-mcp
    2. Ecosystem-specific MCP servers for ecosystem 1
    """
    logger.info("INFO: Seeding Admin agent MCP permissions...")
    
    # Get Admin agent (from ecosystem 1)
    admin_agent = db.query(Agent).filter_by(
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        slug='admin'
    ).first()
    
    if not admin_agent:
        logger.info("  Admin agent not found (may not be seeded yet)")
        return
    
    logger.info(f"  Found Admin agent (ID: {admin_agent.id})")
    
    # Get platform-wide MCP instances (ecosystem_id = NULL)
    platform_instances = db.query(MCPServerInstance).filter_by(
        ecosystem_id=None
    ).all()
    
    # Get ecosystem-specific MCP instances for admin ecosystem
    ecosystem_instances = db.query(MCPServerInstance).filter_by(
        ecosystem_id=ADMIN_ECOSYSTEM_ID
    ).all()
    
    # Combine all instances
    all_instances = platform_instances + ecosystem_instances
    
    if not all_instances:
        logger.info("  No MCP instances found (platform or ecosystem)")
        logger.info("  (Platform instances created in seed_platform_mcp_instances)")
        logger.info("  (Ecosystem instances created when API keys are added)")
        return
    
    logger.info(f"  Found {len(platform_instances)} platform-wide instance(s)")
    logger.info(f"  Found {len(ecosystem_instances)} ecosystem instance(s)")
    
    # Grant Admin Agent access to all instances
    permissions_created = 0
    permissions_existing = 0
    
    for instance in all_instances:
        # Check if permission already exists
        existing_permission = db.query(AgentMCPPermission).filter_by(
            agent_id=admin_agent.id,
            mcp_instance_id=instance.id
        ).first()
        
        if existing_permission:
            logger.info(f"    Permission already exists for {instance.instance_name}")
            permissions_existing += 1
            continue
        
        # Create permission with admin level for platform servers
        is_platform = instance.ecosystem_id is None
        permission = AgentMCPPermission(
            agent_id=admin_agent.id,
            mcp_instance_id=instance.id,
            allowed_tools=None,  # NULL = all tools
            denied_tools=[],
            permission_level='admin' if is_platform else 'write',
            rate_limit_per_minute=100 if is_platform else 30,
            enabled=True
        )
        
        db.add(permission)
        logger.info(f"    OK: Granted Admin agent access to {instance.instance_name}")
        logger.info(f"      - Permission level: {permission.permission_level}")
        logger.info(f"      - Rate limit: {permission.rate_limit_per_minute}/min")
        permissions_created += 1
    
    db.flush()

    logger.info(f"  Summary: {permissions_created} permission(s) created, {permissions_existing} already existed")
    logger.info("SUCCESS: Admin agent MCP permissions seeding complete")


def seed_all_agents_mcp_permissions(db: Session):
    """
    Grant agents access to MCP servers based on the tools listed in their Agent.tools field.

    This function:
    1. For each agent with a non-empty tools list
    2. Finds which MCP servers provide those tools (via mcp_discovered_tools)
    3. Creates AgentMCPPermission records to grant access

    This ensures agents can actually call the tools defined in their YAML configuration.
    Admin agent is handled separately by seed_admin_agent_mcp_permissions (full access).
    """
    logger.info("INFO: Seeding MCP permissions for all agents based on their tool lists...")

    # Get all agents with non-empty tools lists (excluding Admin which has full access)
    agents_with_tools = db.query(Agent).filter(
        Agent.tools.isnot(None),
        Agent.slug != 'admin'  # Admin handled separately with full access
    ).all()

    if not agents_with_tools:
        logger.info("  No agents with tool configurations found (or all handled by admin seeding)")
        return

    logger.info(f"  Found {len(agents_with_tools)} agent(s) with tool configurations")

    total_permissions_created = 0
    total_permissions_existing = 0

    for agent in agents_with_tools:
        if not agent.tools or len(agent.tools) == 0:
            continue

        logger.info(f"  Processing agent: {agent.name} (ID: {agent.id}, {len(agent.tools)} tools)")

        # Find which MCP servers have tools this agent needs
        # Query mcp_discovered_tools to find servers that provide any of the agent's tools
        tool_names = agent.tools

        # Find all server instances that have any of these tools
        # Use a subquery to get distinct server instance IDs
        servers_with_tools = db.query(MCPDiscoveredTool.server_instance_id).filter(
            MCPDiscoveredTool.tool_name.in_(tool_names),
            MCPDiscoveredTool.enabled == True
        ).distinct().all()

        server_ids = [s[0] for s in servers_with_tools]

        if not server_ids:
            logger.info(f"    No MCP servers found with tools: {tool_names[:5]}...")
            continue

        # Get the actual server instances
        # Filter to only include servers from the agent's ecosystem or platform-wide (NULL ecosystem)
        relevant_servers = db.query(MCPServerInstance).filter(
            MCPServerInstance.id.in_(server_ids),
            or_(
                MCPServerInstance.ecosystem_id == agent.ecosystem_id,
                MCPServerInstance.ecosystem_id.is_(None)
            )
        ).all()

        if not relevant_servers:
            logger.info(f"    No relevant MCP servers in agent's ecosystem ({agent.ecosystem_id})")
            continue

        permissions_created = 0
        permissions_existing = 0

        for server in relevant_servers:
            # Get the specific tools this server provides that the agent needs.
            server_tools = db.query(MCPDiscoveredTool.tool_name).filter(
                MCPDiscoveredTool.server_instance_id == server.id,
                MCPDiscoveredTool.tool_name.in_(tool_names),
                MCPDiscoveredTool.enabled == True
            ).all()

            matched_tools = [t[0] for t in server_tools]

            # Check if permission already exists
            existing_permission = db.query(AgentMCPPermission).filter_by(
                agent_id=agent.id,
                mcp_instance_id=server.id
            ).first()

            if existing_permission:
                if existing_permission.enabled and existing_permission.allowed_tools is not None:
                    existing_tools = [
                        tool
                        for tool in (existing_permission.allowed_tools or [])
                        if isinstance(tool, str)
                    ]
                    merged_tools = list(dict.fromkeys(existing_tools + matched_tools))
                    if merged_tools != existing_tools:
                        existing_permission.allowed_tools = merged_tools if len(merged_tools) < 10 else None
                        logger.info(
                            "    Updated access to %s (%d tool(s) now allowed)",
                            server.instance_name,
                            len(merged_tools),
                        )
                permissions_existing += 1
                continue

            # Create permission - grant access only to the tools the agent needs
            # (Use allowed_tools=None for full access if agent has many tools from this server)
            is_platform = server.ecosystem_id is None
            permission = AgentMCPPermission(
                agent_id=agent.id,
                mcp_instance_id=server.id,
                allowed_tools=matched_tools if len(matched_tools) < 10 else None,  # Specific tools or full access
                denied_tools=[],
                permission_level='write',
                rate_limit_per_minute=30,
                enabled=True
            )

            db.add(permission)
            permissions_created += 1
            logger.info(f"    Granted access to {server.instance_name} ({len(matched_tools)} tools)")

        total_permissions_created += permissions_created
        total_permissions_existing += permissions_existing

        if permissions_created > 0:
            logger.info(f"    Created {permissions_created} permission(s) for {agent.name}")

    db.flush()

    logger.info(f"  Total: {total_permissions_created} permission(s) created, {total_permissions_existing} already existed")
    logger.info("SUCCESS: Agent MCP permissions seeding complete")


def _capability_matches_tag(agent_cap: str, instance_tag: str) -> bool:
    """Return True when an agent capability string should be considered to
    cover an MCP definition's capability tag.

    Match modes (in order of precedence):
      1. Bare ``"*"`` matches everything (root wildcard — used by agents
         that should reach every MCP surface, like ``buddy``).
      2. Exact equality (``"knowledge.web_search" == "knowledge.web_search"``).
      3. Prefix wildcard: ``"content.*"`` covers ``"content.search"``,
         ``"content.read"``, etc. Also covers the bare prefix
         (``"content.*"`` matches ``"content"``).
      4. Otherwise no match.

    The previous implementation used Python set intersection
    (``agent_caps & instance_tags``), which is pure equality. Agents
    declaring high-level capabilities with the ``.*`` suffix (the YAML
    package convention for "this whole domain") matched nothing,
    silently dropping their MCP perm rows. Observed live: 4 of 5
    perm-less agents had ``.*``-style caps (``content.*``, ``memory.*``,
    ``social.*``, ``ontology.*``) — none of which intersected with
    any specific tag like ``content.search``, ``memory.recall``, etc.
    """
    if not isinstance(agent_cap, str) or not isinstance(instance_tag, str):
        return False
    if agent_cap == "*":
        return True
    if agent_cap == instance_tag:
        return True
    if agent_cap.endswith(".*"):
        prefix = agent_cap[:-2]  # "content.*" -> "content"
        if not prefix:
            return False
        return instance_tag == prefix or instance_tag.startswith(prefix + ".")
    return False


def _agent_caps_cover_def_tags(agent_caps: set, def_tags: set) -> bool:
    """Return True if any agent capability covers any of the definition's
    capability tags (wildcard-aware)."""
    for cap in agent_caps:
        for tag in def_tags:
            if _capability_matches_tag(cap, tag):
                return True
    return False


def seed_all_agents_mcp_permissions_via_capabilities(db: Session) -> Dict[str, int]:
    """
    Grant tenant agents MCP server access via capability-tag matching.

    Why this exists alongside `seed_all_agents_mcp_permissions`:

    The older function joins agents' `tools` lists against `mcp_discovered_tools`
    to find which servers expose those tools. That join works at runtime —
    but `mcp_discovered_tools` is populated by the *MCP server containers*
    after they start up and respond to a `tools/list` handshake. During the
    bootstrap sequence in `platform_bootstrap_service`, perm seeding runs
    BEFORE the MCP server containers have completed discovery. The
    `mcp_discovered_tools` table is empty at that moment, the inner query
    returns zero rows, and the function silently grants zero permissions
    for every non-Admin agent.

    Admin gets perms because `seed_admin_agent_mcp_permissions` grants
    instance-level access directly without going through discovery. This
    function takes the same approach for tenant agents, using
    **`Agent.capabilities ∩ MCPServerDefinition.default_capability_tags`**
    as the match criterion — both are platform-wide static metadata that's
    populated at seed time, no runtime dependency.

    Match rules:
      - Agent.slug != 'admin' (Admin handled separately with full access)
      - Agent has non-empty `capabilities` list
      - For each MCP definition with non-empty `default_capability_tags`:
        - If any agent capability covers any definition tag (wildcard-aware;
          see ``_capability_matches_tag``):
          - For each instance of that definition:
            - If `instance.ecosystem_id IS NULL` (platform-wide) OR
              `instance.ecosystem_id == agent.ecosystem_id` (same tenant):
              - Create `AgentMCPPermission(agent, instance)` with `write`
                permission, full tool access (allowed_tools=None — the
                tools an agent actually USES are filtered at runtime by
                their job's `tool_policy.always_include`; this perm is
                just the gate that says "agent X is allowed to talk to
                instance Y at all").

    Wildcard semantics: agents declaring ``"content.*"`` cover every
    tag in the ``content.*`` namespace (``content.search``, ``content.read``,
    etc.). Bare ``"*"`` covers everything. Prior versions of this function
    used set intersection (no wildcard support) and silently dropped
    perms for every agent that used the YAML-package ``.*`` convention.

    Idempotent: skips agents/instances that already have a perm row.

    Returns a dict with counts for caller telemetry.
    """
    logger.info("INFO: Seeding agent MCP permissions via capability-tag matching...")

    # Tenant agents only — Admin is handled by seed_admin_agent_mcp_permissions.
    agents = db.query(Agent).filter(Agent.slug != "admin").all()
    if not agents:
        logger.info("  No non-Admin agents found")
        return {"created": 0, "existing": 0, "agents_processed": 0, "agents_matched": 0}

    # Build def_id → set(capability_tags) for definitions with non-empty tags.
    definitions = db.query(MCPServerDefinition).all()
    def_tags: Dict[int, set] = {}
    for d in definitions:
        tags = d.default_capability_tags or []
        if isinstance(tags, list) and tags:
            def_tags[d.id] = set(tags)
    if not def_tags:
        logger.warning(
            "  No MCP definitions have non-empty default_capability_tags — "
            "capability-based perm granting has nothing to match. Tenant "
            "agents will have no MCP perms unless granted via another path."
        )
        return {"created": 0, "existing": 0, "agents_processed": len(agents), "agents_matched": 0}

    # Group instances by definition_id. One query, then index in memory.
    instances_by_def: Dict[int, List[MCPServerInstance]] = {}
    for inst in db.query(MCPServerInstance).all():
        instances_by_def.setdefault(inst.definition_id, []).append(inst)

    total_created = 0
    total_existing = 0
    agents_matched = 0

    for agent in agents:
        agent_caps_raw = agent.capabilities or []
        agent_caps = set(agent_caps_raw) if isinstance(agent_caps_raw, list) else set()
        if not agent_caps:
            continue

        # Find definitions whose tags are covered by this agent's capabilities.
        # Wildcard-aware: `content.*` covers `content.search`, `content.read`,
        # etc.; `*` covers all tags.
        matching_def_ids = [
            def_id for def_id, tags in def_tags.items()
            if _agent_caps_cover_def_tags(agent_caps, tags)
        ]
        if not matching_def_ids:
            continue

        agent_perms_created = 0
        for def_id in matching_def_ids:
            for inst in instances_by_def.get(def_id, []):
                # Scope guard: the instance must be platform-wide or in the
                # agent's own ecosystem. We never grant cross-tenant access
                # via this path — tenant-specific integrations (POLYGONE ×
                # Liminal, etc.) live in tenant-scoped instances and are
                # granted via the tenant's own jobs/package authoring.
                if inst.ecosystem_id is not None and inst.ecosystem_id != agent.ecosystem_id:
                    continue

                existing = db.query(AgentMCPPermission).filter_by(
                    agent_id=agent.id,
                    mcp_instance_id=inst.id,
                ).first()
                if existing:
                    total_existing += 1
                    continue

                perm = AgentMCPPermission(
                    agent_id=agent.id,
                    mcp_instance_id=inst.id,
                    allowed_tools=None,  # Full server access; per-tool filter is at runtime.
                    denied_tools=[],
                    permission_level="write",
                    rate_limit_per_minute=30,
                    enabled=True,
                )
                db.add(perm)
                total_created += 1
                agent_perms_created += 1

        if agent_perms_created > 0:
            agents_matched += 1
            logger.debug(
                "  Granted %d MCP instance perm(s) to agent %s (eco=%s)",
                agent_perms_created, agent.slug, agent.ecosystem_id,
            )

    db.flush()

    logger.info(
        "  Capability-based perm seeding complete: created=%d existing=%d "
        "agents_processed=%d agents_matched=%d",
        total_created, total_existing, len(agents), agents_matched,
    )

    return {
        "created": total_created,
        "existing": total_existing,
        "agents_processed": len(agents),
        "agents_matched": agents_matched,
    }


def seed_ecosystem_video_config(db: Session):
    """
    Seed default video_config settings for all ecosystems.

    This follows the same pattern as voice_config and provides ecosystem-level
    defaults for video generation settings.

    Env: SKIP_VIDEO_CONFIG=1 to skip this step.
    """
    # Check if video config should be skipped
    if os.getenv("SKIP_VIDEO_CONFIG", "0").strip().lower() in ("1", "true", "yes"):
        logger.info("Skipping seed_ecosystem_video_config (SKIP_VIDEO_CONFIG=1)")
        return {"status": "skipped", "reason": "SKIP_VIDEO_CONFIG=1"}

    try:
        logger.info("Seeding default video_config for all ecosystems...")
        
        default_video_config = {
            # Provider Selection
            "default_video_provider": "heygen",
            
            # Generation Settings
            "default_avatar_id": "Daisy-inskirt-20220818",
            "default_voice_id": "2d5b0e6cf36f460aa7fc47e3eee4ba54",
            "default_quality": "720p",  # 360p, 720p, 1080p
            "default_format": "mp4",    # mp4, webm
            "default_emotion": "Friendly",
            
            # Background Settings
            "default_background": {
                "type": "color",
                "value": "#FFFFFF"
            },
            
            # Performance Settings
            "max_video_length_seconds": 300,
            "enable_caching": True,
            "cache_ttl_hours": 24,
            
            # Cost Controls
            "max_cost_per_video": 2.00,  # USD
            "monthly_video_budget": 100.00,
            "alert_threshold": 0.80,  # 80% of budget
            
            # Processing Preferences
            "priority_mode": "quality",  # quality, speed, cost
            "enable_webhooks": False,
            "webhook_url": None
        }
        
        ecosystems = db.query(Ecosystem).all()
        
        for ecosystem in ecosystems:
            if not ecosystem.settings:
                ecosystem.settings = {}
            
            # Only add video_config if it doesn't already exist
            if "video_config" not in ecosystem.settings:
                ecosystem.settings["video_config"] = default_video_config.copy()
                logger.info(f"  OK: Added video_config to ecosystem: {ecosystem.name}")
            else:
                logger.info(f"  SKIP: video_config already exists for ecosystem: {ecosystem.name}")
        
        db.commit()
        logger.info("SUCCESS: Video config seeding complete")
        
    except Exception as e:
        logger.error(f"Error seeding video_config: {e}")
        db.rollback()
        raise


def seed_link_platforms(db: Session) -> Dict[str, Any]:
    """
    Seed the link_platforms registry from
    `imports/packages/platform/system/link_platforms.yaml`.

    Idempotent: upserts by `slug`, updating display_name / category /
    icon_slug / url_pattern / sort_order / enabled / metadata_extra in
    place. Adding a new platform is one yaml entry — no code change.

    Used by the polymorphic dynamic-links system (see EntityLink). The
    `slug="custom"` row is reserved for fully-bespoke links and must be
    present after seeding for the seeder/API to fall back to it; this
    function does not enforce that explicitly, but the canonical yaml
    bundles it.
    """
    import yaml
    import os
    from datetime import datetime, timezone
    from modules.models import LinkPlatform

    results: Dict[str, Any] = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "errors": [],
    }

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    registry_path = os.path.join(
        project_root,
        "imports", "packages", "platform", "system", "link_platforms.yaml",
    )

    if not os.path.exists(registry_path):
        logger.warning("link_platforms registry not found at %s", registry_path)
        return results

    try:
        with open(registry_path, "r", encoding="utf-8") as f:
            entries = yaml.safe_load(f) or []
        if not isinstance(entries, list):
            logger.warning(
                "link_platforms.yaml must be a list of entries; got %s",
                type(entries).__name__,
            )
            return results

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("slug") or "").strip().lower()
            if not slug:
                results["errors"].append({"entry": entry, "error": "missing slug"})
                continue

            display_name = str(entry.get("display_name") or slug.title()).strip()
            category = str(entry.get("category") or "misc").strip().lower()
            icon_slug = entry.get("icon_slug")
            url_pattern = entry.get("url_pattern")
            sort_order = int(entry.get("sort_order") or 100)
            enabled = bool(entry.get("enabled", True))
            metadata_extra = entry.get("metadata_extra") or {}

            existing = db.query(LinkPlatform).filter(LinkPlatform.slug == slug).first()
            if existing is None:
                row = LinkPlatform(
                    slug=slug,
                    display_name=display_name,
                    category=category,
                    icon_slug=icon_slug,
                    url_pattern=url_pattern,
                    sort_order=sort_order,
                    enabled=enabled,
                    metadata_extra=metadata_extra,
                )
                db.add(row)
                results["created"] += 1
                continue

            changed = False
            if existing.display_name != display_name:
                existing.display_name = display_name
                changed = True
            if existing.category != category:
                existing.category = category
                changed = True
            if existing.icon_slug != icon_slug:
                existing.icon_slug = icon_slug
                changed = True
            if existing.url_pattern != url_pattern:
                existing.url_pattern = url_pattern
                changed = True
            if existing.sort_order != sort_order:
                existing.sort_order = sort_order
                changed = True
            if existing.enabled != enabled:
                existing.enabled = enabled
                changed = True
            if (existing.metadata_extra or {}) != metadata_extra:
                existing.metadata_extra = metadata_extra
                changed = True
            if changed:
                results["updated"] += 1
            else:
                results["unchanged"] += 1

        db.commit()
        logger.info(
            "Link platforms registry seeded: %d created, %d updated, %d unchanged",
            results["created"], results["updated"], results["unchanged"],
        )
    except Exception as e:
        logger.error("Error seeding link_platforms: %s", e, exc_info=True)
        db.rollback()
        results["errors"].append({"error": str(e)})

    return results


def migrate_user_social_links_to_entity_links(db: Session) -> Dict[str, Any]:
    """
    Backfill `entity_links` rows from the legacy `User.social_links` JSON
    dict for any user who has social_links but no entity_links yet.

    Idempotent. Skips users who already have at least one entity_links row
    (presumed to be authoritatively managed by the new yaml `links:` shape
    or by the API). Conservative: never deletes existing rows, never
    overwrites the legacy column — that's a follow-up retirement step.

    Mapping rules:
      - `social_links` keys are normalized to lowercase + underscored.
      - Keys matching a platform slug in the registry get that platform.
      - Unknown keys map to `platform="custom"` with the key as the label.
      - Display order: arbitrary insertion order; pinned=True for the
        first 4 keys (header strip default), False for the rest.

    Returns a summary dict with counts. Logs each migrated user at INFO.
    """
    from modules.models import User, EntityLink, LinkPlatform

    summary: Dict[str, Any] = {
        "users_examined": 0,
        "users_migrated": 0,
        "users_skipped_already_have_entity_links": 0,
        "users_skipped_no_social_links": 0,
        "links_created": 0,
        "errors": [],
    }

    try:
        # Load the platform slug set once.
        known_slugs = {row[0] for row in db.query(LinkPlatform.slug).all()}
        if not known_slugs:
            logger.warning(
                "migrate_user_social_links: no link_platforms seeded — "
                "run seed_link_platforms first; aborting."
            )
            summary["errors"].append("link_platforms registry empty")
            return summary
        custom_slug = "custom" if "custom" in known_slugs else None

        users = db.query(User).filter(User.social_links.isnot(None)).all()
        summary["users_examined"] = len(users)

        for user in users:
            social = user.social_links if isinstance(user.social_links, dict) else None
            if not social:
                summary["users_skipped_no_social_links"] += 1
                continue

            existing_count = (
                db.query(EntityLink)
                .filter(
                    EntityLink.subject_type == "user",
                    EntityLink.subject_id == user.id,
                )
                .count()
            )
            if existing_count > 0:
                summary["users_skipped_already_have_entity_links"] += 1
                continue

            created_for_user = 0
            for idx, (raw_key, raw_url) in enumerate(social.items()):
                url = (str(raw_url) if raw_url is not None else "").strip()
                if not url:
                    continue
                key = (str(raw_key) or "").strip().lower().replace("-", "_")
                if key in known_slugs:
                    platform = key
                    label = None
                else:
                    platform = custom_slug
                    label = str(raw_key).strip() or None

                row = EntityLink(
                    subject_type="user",
                    subject_id=user.id,
                    platform_slug=platform,
                    url=url,
                    display_label=label,
                    display_order=100 + idx,
                    pinned=idx < 4,
                    visible=True,
                    metadata_extra={"migrated_from": "User.social_links"},
                )
                db.add(row)
                created_for_user += 1

            if created_for_user:
                summary["users_migrated"] += 1
                summary["links_created"] += created_for_user
                logger.info(
                    "Migrated %d social_links to entity_links for user id=%s (%s)",
                    created_for_user, user.id, user.username,
                )

        db.commit()
        logger.info(
            "social_links → entity_links migration: examined=%d migrated=%d "
            "skipped_have_entity_links=%d skipped_no_social=%d links_created=%d",
            summary["users_examined"], summary["users_migrated"],
            summary["users_skipped_already_have_entity_links"],
            summary["users_skipped_no_social_links"],
            summary["links_created"],
        )
    except Exception as e:
        logger.exception("Error during social_links → entity_links migration: %s", e)
        db.rollback()
        summary["errors"].append(str(e))

    return summary


def seed_email_providers(db: Session):
    """Seed email providers from YAML configuration"""
    try:
        import yaml
        import os
        from datetime import datetime, timezone
        from modules.models import EmailProvider
        from modules.email_providers.factory import EmailProviderFactory
        from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService
        from modules.services.credential_service import UnifiedCredentialService
        from modules.services.integration_oauth_service import get_oauth_config
        from modules.services.watch_subscription_service import WatchSubscriptionService

        logger.info("Seeding email providers from YAML...")
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        email_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "email_providers.yaml")

        if not os.path.exists(email_providers_path):
            logger.warning(f"Email providers config not found at {email_providers_path}")
            return

        with open(email_providers_path, 'r', encoding='utf-8') as f:
            email_config = yaml.safe_load(f) or {}

        if "providers" not in email_config:
            logger.warning("No providers section found in email_providers.yaml")
            return

        api_keys_path = os.path.join(project_root, "config", "api_keys.yaml")
        api_keys = {}
        if os.path.exists(api_keys_path):
            with open(api_keys_path, 'r', encoding='utf-8') as f:
                api_keys = yaml.safe_load(f) or {}

        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not admin_ecosystem:
            logger.warning("Admin ecosystem not found, skipping email provider seeding")
            return

        credential_service = UnifiedCredentialService(db, admin_ecosystem.id)
        watch_service = WatchSubscriptionService(db, admin_ecosystem.id)
        oauth_notification_service = AgentOAuthNotificationService(db, admin_ecosystem.id)
        providers_created = 0
        providers_updated = 0
        tokens_stored = 0

        for provider_key, provider_catalog in email_config["providers"].items():
            try:
                existing = db.query(EmailProvider).filter(
                    EmailProvider.ecosystem_id == admin_ecosystem.id,
                    EmailProvider.provider_name == provider_key,
                ).first()

                provider_config = dict(provider_catalog.get("connection_config", {}) or {})
                inbound_config = provider_catalog.get("inbound_support") if provider_catalog.get("inbound_support", {}).get("enabled") else None

                try:
                    capabilities = EmailProviderFactory.get_provider(provider_key, {}).get_capabilities()
                except Exception:
                    capabilities = {}

                oauth_config = get_oauth_config(provider_key)
                token_config = api_keys.get(provider_key, {}) if isinstance(api_keys.get(provider_key), dict) else {}
                access_token = token_config.get("access_token")
                refresh_token = token_config.get("refresh_token")
                has_seed_tokens = access_token not in (None, "", "placeholder")

                email_provider = existing or EmailProvider(
                    ecosystem_id=admin_ecosystem.id,
                    provider_name=provider_key,
                )
                email_provider.display_name = provider_catalog.get("display_name")
                email_provider.provider_config = provider_config
                email_provider.is_default = provider_catalog.get("is_default", False)
                email_provider.is_active = provider_catalog.get("is_active", False)
                email_provider.daily_limit = None
                email_provider.supports_inbound = provider_catalog.get("inbound_support", {}).get("enabled", False)
                email_provider.inbound_config = inbound_config
                email_provider.capabilities = capabilities

                if oauth_config:
                    email_provider.oauth_scopes = token_config.get("scopes") or email_provider.oauth_scopes or oauth_config.default_scopes
                    if has_seed_tokens:
                        email_provider.oauth_status = "authenticated"
                        email_provider.oauth_connected_at = email_provider.oauth_connected_at or datetime.now(timezone.utc)
                    elif not existing or email_provider.oauth_status != "authenticated":
                        email_provider.oauth_status = "needs_auth"
                        email_provider.oauth_connected_at = None
                else:
                    email_provider.oauth_status = "not_required"
                    email_provider.oauth_connected_at = None
                    email_provider.oauth_scopes = []

                if existing is None:
                    db.add(email_provider)
                    db.flush()
                    providers_created += 1
                else:
                    db.flush()
                    providers_updated += 1

                if has_seed_tokens:
                    credential_service.store_oauth_tokens(
                        provider=f"{provider_key}:provider_{email_provider.id}",
                        access_token=access_token,
                        refresh_token=refresh_token if refresh_token not in (None, "", "placeholder") else None,
                        token_type="Bearer",
                        scope=" ".join(token_config.get("scopes", [])),
                    )
                    tokens_stored += 1

                watch_service.ensure_email_provider_watch(email_provider)
                db.flush()
                oauth_notification_service.sync_provider_oauth_notifications(
                    provider_type="email",
                    provider=email_provider,
                )

                logger.info(
                    f"  OK: Seeded {provider_catalog['display_name']} "
                    f"({'default' if provider_catalog.get('is_default') else 'available'}, "
                    f"{'active' if provider_catalog.get('is_active') else 'inactive'}, "
                    f"{'inbound+outbound' if email_provider.supports_inbound else 'outbound only'})"
                )
            except Exception as provider_error:
                logger.error(f"Failed to seed email provider {provider_key}: {provider_error}")
                continue

        db.commit()

        logger.info(
            "SUCCESS: Seeded email providers to %s (%s created, %s updated, %s tokens stored)",
            admin_ecosystem.name,
            providers_created,
            providers_updated,
            tokens_stored,
        )
        logger.info("  INFO: Google/Microsoft mail providers are now inventory-backed and watch-backed after reset")

    except Exception as e:
        logger.error(f"Error seeding email providers: {e}", exc_info=True)
        db.rollback()
        raise


def seed_calendar_and_project_providers(db: Session) -> Dict[str, Any]:
    """
    Seed calendar, project, and communication providers from YAML catalogs and api_keys.yaml.

    Reads OAuth credentials and tokens from config/api_keys.yaml and creates:
    - CalendarProvider records (google_calendar, microsoft_outlook)
    - ProjectProvider records (linear, jira, github_issues)
    - CommunicationProvider records (slack, node)

    Calendar providers are always seeded from the system catalog so the UI remains
    configuration-ready after reset even before an account is connected.

    Args:
        db: Database session

    Returns:
        Dict with seeding statistics
    """
    import yaml
    import os
    from datetime import datetime, timezone
    from modules.models import CalendarProvider, ProjectProvider, CommunicationProvider, Ecosystem
    from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService
    from modules.services.credential_service import UnifiedCredentialService

    results = {
        "calendar_providers_created": 0,
        "calendar_providers_skipped": 0,
        "project_providers_created": 0,
        "project_providers_skipped": 0,
        "communication_providers_created": 0,
        "communication_providers_skipped": 0,
        "tokens_stored": 0,
        "errors": []
    }

    try:
        logger.info("Seeding calendar, project, and communication providers from YAML catalog + api_keys.yaml...")

        # Load api_keys.yaml
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        api_keys_path = os.path.join(project_root, "config", "api_keys.yaml")
        calendar_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "calendar_providers.yaml")
        communication_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "communication_providers.yaml")

        api_keys = {}
        if os.path.exists(api_keys_path):
            with open(api_keys_path, 'r', encoding='utf-8') as f:
                api_keys = yaml.safe_load(f) or {}

        calendar_provider_configs = {}
        if os.path.exists(calendar_providers_path):
            with open(calendar_providers_path, 'r', encoding='utf-8') as f:
                calendar_providers_yaml = yaml.safe_load(f) or {}
                calendar_provider_configs = calendar_providers_yaml.get("providers", {})
        else:
            logger.warning(f"calendar_providers.yaml not found at {calendar_providers_path}")

        communication_provider_configs = {}
        if os.path.exists(communication_providers_path):
            with open(communication_providers_path, 'r', encoding='utf-8') as f:
                communication_providers_yaml = yaml.safe_load(f) or {}
                communication_provider_configs = communication_providers_yaml.get("providers", {})
        else:
            logger.warning(f"communication_providers.yaml not found at {communication_providers_path}")

        # Get admin ecosystem (ID 1) - providers seed here
        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not admin_ecosystem:
            logger.warning("Admin ecosystem not found, skipping provider seeding")
            return results

        credential_service = UnifiedCredentialService(db, admin_ecosystem.id)
        from modules.services.watch_subscription_service import WatchSubscriptionService
        watch_service = WatchSubscriptionService(db, admin_ecosystem.id)
        oauth_notification_service = AgentOAuthNotificationService(db, admin_ecosystem.id)

        # =====================================================================
        # CALENDAR PROVIDERS
        # =====================================================================

        for provider_key, config in calendar_provider_configs.items():
            try:
                existing = db.query(CalendarProvider).filter(
                    CalendarProvider.ecosystem_id == admin_ecosystem.id,
                    CalendarProvider.provider_name == provider_key,
                    CalendarProvider.agent_id == None,
                ).first()

                provider_seed_config = api_keys.get(config.get("config_key", provider_key), {})
                if not isinstance(provider_seed_config, dict):
                    provider_seed_config = {}

                access_token = provider_seed_config.get("access_token", "placeholder")
                refresh_token = provider_seed_config.get("refresh_token", "placeholder")
                has_tokens = access_token not in (None, "", "placeholder")

                calendar_provider = existing or CalendarProvider(
                    ecosystem_id=admin_ecosystem.id,
                    provider_name=provider_key,
                    agent_id=None,
                )
                calendar_provider.display_name = config.get("display_name")
                calendar_provider.provider_config = {
                    **dict(config.get("provider_config", {}) or {}),
                    **(
                        {"tenant_id": provider_seed_config.get("tenant_id")}
                        if provider_seed_config.get("tenant_id") not in (None, "", "placeholder")
                        else {}
                    ),
                }
                calendar_provider.is_default = config.get("is_default", False)
                calendar_provider.is_active = config.get("is_active", True)
                calendar_provider.capabilities = config.get("capabilities", {})
                calendar_provider.oauth_scopes = provider_seed_config.get("scopes", []) or calendar_provider.oauth_scopes
                if has_tokens:
                    calendar_provider.oauth_status = "authenticated"
                    calendar_provider.oauth_connected_at = calendar_provider.oauth_connected_at or datetime.now(timezone.utc)
                elif not existing or calendar_provider.oauth_status != "authenticated":
                    calendar_provider.oauth_status = "needs_auth"
                    calendar_provider.oauth_connected_at = None

                if existing is None:
                    db.add(calendar_provider)
                    db.flush()
                    results["calendar_providers_created"] += 1
                else:
                    db.flush()
                    results["calendar_providers_skipped"] += 1

                if has_tokens:
                    credential_service.store_oauth_tokens(
                        provider=config.get("credential_prefix", f"calendar:{provider_key}"),
                        access_token=access_token,
                        refresh_token=refresh_token if refresh_token not in (None, "", "placeholder") else None,
                        token_type="Bearer",
                        scope=" ".join(provider_seed_config.get("scopes", [])),
                    )
                    results["tokens_stored"] += 1
                    logger.info(f"  OK: Seeded {config['display_name']} (authenticated, tokens stored)")
                else:
                    logger.info(f"  OK: Seeded {config['display_name']} (needs_auth)")

                watch_service.ensure_calendar_provider_watch(calendar_provider)
                db.flush()
                oauth_notification_service.sync_provider_oauth_notifications(
                    provider_type="calendar",
                    provider=calendar_provider,
                )

            except Exception as e:
                error_msg = f"Error seeding calendar provider {provider_key}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)

        # =====================================================================
        # PROJECT PROVIDERS
        # =====================================================================

        # Load project providers from YAML
        project_providers_path = os.path.join(project_root, "imports", "packages", "platform", "system", "project_providers.yaml")
        project_provider_configs = {}

        if os.path.exists(project_providers_path):
            with open(project_providers_path, 'r') as f:
                project_providers_yaml = yaml.safe_load(f) or {}
                project_provider_configs = project_providers_yaml.get('providers', {})
            logger.info(f"  Loaded {len(project_provider_configs)} project provider configs from YAML")
        else:
            logger.warning(f"  project_providers.yaml not found at {project_providers_path}")

        # Seed internal provider first (always available, no OAuth required)
        internal_config = project_provider_configs.get('internal', {})
        if internal_config:
            try:
                existing = db.query(ProjectProvider).filter(
                    ProjectProvider.ecosystem_id == admin_ecosystem.id,
                    ProjectProvider.provider_name == "internal",
                    ProjectProvider.agent_id == None,
                ).first()

                if existing:
                    oauth_notification_service.sync_provider_oauth_notifications(
                        provider_type="project",
                        provider=existing,
                    )
                    logger.info("  SKIP: Project provider Internal Projects already exists, skipping")
                    results["project_providers_skipped"] += 1
                else:
                    internal_provider = ProjectProvider(
                        ecosystem_id=admin_ecosystem.id,
                        provider_name="internal",
                        provider_config={},  # No external config needed
                        is_default=internal_config.get('is_default', True),
                        is_active=internal_config.get('is_active', True),
                        oauth_status="not_required",  # Internal doesn't need OAuth
                        oauth_connected_at=None,
                        oauth_scopes=[],
                        capabilities=internal_config.get('capabilities', {
                            "supports_projects": True,
                            "supports_issues": True,
                            "supports_comments": True,
                            "supports_labels": True,
                            "supports_assignees": True,
                            "supports_agent_assignees": True,
                            "supports_priorities": True,
                            "supports_estimates": True,
                            "supports_due_dates": True,
                            "supports_subtasks": True,
                            "supports_links": True,
                            "supports_watchers": True,
                            "supports_activity_log": True,
                        }),
                    )
                    db.add(internal_provider)
                    db.flush()
                    oauth_notification_service.sync_provider_oauth_notifications(
                        provider_type="project",
                        provider=internal_provider,
                    )
                    logger.info("  OK: Seeded Internal Projects (always available, no OAuth required)")
                    results["project_providers_created"] += 1
            except Exception as e:
                error_msg = f"Error seeding internal project provider: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)

        # Now seed OAuth-based providers (linear, jira, github_issues)
        oauth_provider_configs = {
            key: config for key, config in project_provider_configs.items()
            if key != 'internal' and config.get('requires_oauth', True)
        }

        for provider_key, config in oauth_provider_configs.items():
            try:
                display_name = config.get('display_name', provider_key.title())
                config_key = config.get('config_key', provider_key)
                credential_prefix = config.get('credential_prefix', f"project:{provider_key}")
                capabilities = config.get('capabilities', {})

                # Check if ecosystem-level provider already exists (agent_id=NULL)
                existing = db.query(ProjectProvider).filter(
                    ProjectProvider.ecosystem_id == admin_ecosystem.id,
                    ProjectProvider.provider_name == provider_key,
                    ProjectProvider.agent_id == None,  # Ecosystem-level provider
                ).first()

                if existing:
                    oauth_notification_service.sync_provider_oauth_notifications(
                        provider_type="project",
                        provider=existing,
                    )
                    logger.info(f"  SKIP: Project provider {display_name} already exists, skipping")
                    results["project_providers_skipped"] += 1
                    continue

                # Get config from api_keys.yaml
                provider_config = api_keys.get(config_key, {})

                # For project providers, check access_token (can use Personal API Key)
                access_token = provider_config.get("access_token", "placeholder")
                if access_token == "placeholder":
                    # Also check client_id for OAuth-based setup
                    client_id = provider_config.get("client_id", "placeholder")
                    if client_id == "placeholder":
                        logger.info(f"  SKIP: Project provider {display_name} not configured, skipping")
                        results["project_providers_skipped"] += 1
                        continue

                refresh_token = provider_config.get("refresh_token", "placeholder")
                has_tokens = access_token != "placeholder"

                oauth_status = "authenticated" if has_tokens else "needs_auth"

                # Build provider config
                prov_config = {}
                if provider_config.get("client_id") and provider_config.get("client_id") != "placeholder":
                    prov_config["client_id"] = provider_config["client_id"]
                if provider_config.get("client_secret") and provider_config.get("client_secret") != "placeholder":
                    prov_config["client_secret"] = provider_config["client_secret"]
                if provider_config.get("cloud_id") and provider_config.get("cloud_id") != "placeholder":
                    prov_config["cloud_id"] = provider_config["cloud_id"]
                if provider_config.get("site_url") and provider_config.get("site_url") != "placeholder":
                    prov_config["site_url"] = provider_config["site_url"]
                if provider_config.get("default_owner") and provider_config.get("default_owner") != "placeholder":
                    prov_config["default_owner"] = provider_config["default_owner"]
                if provider_config.get("default_repo") and provider_config.get("default_repo") != "placeholder":
                    prov_config["default_repo"] = provider_config["default_repo"]

                # Create provider record
                # Internal provider is default; OAuth providers are not default unless no internal exists
                project_provider = ProjectProvider(
                    ecosystem_id=admin_ecosystem.id,
                    provider_name=provider_key,
                    provider_config=prov_config,
                    is_default=False,  # Internal provider is the default
                    is_active=True,
                    oauth_status=oauth_status,
                    oauth_connected_at=datetime.now(timezone.utc) if has_tokens else None,
                    oauth_scopes=[],
                    capabilities=capabilities,
                )

                db.add(project_provider)
                db.flush()
                oauth_notification_service.sync_provider_oauth_notifications(
                    provider_type="project",
                    provider=project_provider,
                )

                # Store tokens if provided
                if has_tokens:
                    credential_service.store_oauth_tokens(
                        provider=credential_prefix,
                        access_token=access_token,
                        refresh_token=refresh_token if refresh_token != "placeholder" else None,
                        token_type="Bearer",
                    )
                    results["tokens_stored"] += 1
                    logger.info(f"  OK: Seeded {display_name} (authenticated, tokens stored)")
                else:
                    logger.info(f"  OK: Seeded {display_name} (needs_auth)")

                results["project_providers_created"] += 1

            except Exception as e:
                error_msg = f"Error seeding project provider {provider_key}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)

        # =====================================================================
        # COMMUNICATION PROVIDERS
        # =====================================================================

        for provider_key, config in communication_provider_configs.items():
            try:
                existing = db.query(CommunicationProvider).filter(
                    CommunicationProvider.ecosystem_id == admin_ecosystem.id,
                    CommunicationProvider.provider_name == provider_key,
                    CommunicationProvider.agent_id == None,
                ).first()

                provider_seed_config = api_keys.get(config.get("config_key", provider_key), {})
                if not isinstance(provider_seed_config, dict):
                    provider_seed_config = {}

                requires_oauth = bool(config.get("requires_oauth", False))
                access_token = provider_seed_config.get("access_token", "placeholder")
                refresh_token = provider_seed_config.get("refresh_token", "placeholder")
                has_tokens = access_token not in (None, "", "placeholder")

                provider_config = {}
                for key in ("signing_secret", "bot_user_id", "workspace_id", "workspace_name", "reply_url", "node_id", "shared_secret"):
                    value = provider_seed_config.get(key)
                    if value not in (None, "", "placeholder"):
                        provider_config[key] = value

                communication_provider = existing or CommunicationProvider(
                    ecosystem_id=admin_ecosystem.id,
                    provider_name=provider_key,
                    agent_id=None,
                )
                communication_provider.provider_config = provider_config
                communication_provider.is_default = bool(config.get("is_default", False))
                communication_provider.is_active = bool(config.get("is_active", True))
                communication_provider.capabilities = config.get("capabilities", {})
                communication_provider.oauth_scopes = communication_provider.oauth_scopes or []
                if requires_oauth:
                    communication_provider.oauth_status = "authenticated" if has_tokens else "needs_auth"
                    communication_provider.oauth_connected_at = datetime.now(timezone.utc) if has_tokens else None
                else:
                    communication_provider.oauth_status = "not_required"
                    communication_provider.oauth_connected_at = None

                if not existing:
                    db.add(communication_provider)
                    results["communication_providers_created"] += 1
                else:
                    results["communication_providers_skipped"] += 1

                db.flush()

                if has_tokens:
                    credential_service.store_oauth_tokens(
                        provider=config.get("credential_prefix", f"communication:{provider_key}"),
                        access_token=access_token,
                        refresh_token=refresh_token if refresh_token not in (None, "", "placeholder") else None,
                        token_type="Bearer",
                    )
                    results["tokens_stored"] += 1

                oauth_notification_service.sync_provider_oauth_notifications(
                    provider_type="communication",
                    provider=communication_provider,
                )
            except Exception as e:
                error_msg = f"Error seeding communication provider {provider_key}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)

        db.commit()

        logger.info(
            f"SUCCESS: Calendar/Project/Communication providers seeded - "
            f"{results['calendar_providers_created']} calendar, "
            f"{results['project_providers_created']} project providers created, "
            f"{results['communication_providers_created']} communication providers created, "
            f"{results['tokens_stored']} token sets stored"
        )

        return results

    except Exception as e:
        logger.error(f"Error seeding calendar/project providers: {e}", exc_info=True)
        db.rollback()
        results["errors"].append(str(e))
        return results


def seed_sitewide_notices(db: Session) -> Dict[str, Any]:
    """
    Seed default sitewide notices for platform communication.
    
    Creates a platform-wide notice (ecosystem_id=NULL) that displays to all users
    in all ecosystems. This serves as the primary development/status banner.
    
    Args:
        db: Database session
        
    Returns:
        Dict with seeding statistics
    """
    logger.info("=== SEEDING SITEWIDE NOTICES ===")
    
    notices_created = 0
    notices_skipped = 0
    errors = []
    
    try:
        # Define default platform notices
        default_notices = [
            {
                "title": "DEVELOPMENT PLATFORM",
                "message": "This platform is under active development. Features may change, and rate limits are in effect. Report issues through the feedback system.",
                "severity": "warning",
                "priority": 100,  # Highest priority
                "is_dismissable": True,
                "is_active": True,
                "notice_type": "announcement",
                "ecosystem_id": None,  # Platform-wide
                "metadata": {
                    "seeded": True,
                    "version": "1.0.0",
                    "category": "platform_status"
                }
            }
        ]
        
        for notice_data in default_notices:
            # Check if a similar notice already exists (by title and ecosystem scope)
            existing = db.query(SitewideNotice).filter(
                SitewideNotice.title == notice_data["title"],
                SitewideNotice.ecosystem_id.is_(notice_data["ecosystem_id"])
            ).first()
            
            if existing:
                logger.info(f"  Skipping existing notice: {notice_data['title']}")
                notices_skipped += 1
                continue
            
            # Create the notice
            notice = SitewideNotice(
                title=notice_data["title"],
                message=notice_data["message"],
                severity=notice_data["severity"],
                priority=notice_data["priority"],
                is_dismissable=notice_data["is_dismissable"],
                is_active=notice_data["is_active"],
                notice_type=notice_data["notice_type"],
                ecosystem_id=notice_data["ecosystem_id"],
                metadata=notice_data["metadata"],
                action_buttons=[]
            )
            
            db.add(notice)
            db.commit()
            db.refresh(notice)
            
            logger.info(f"  Created notice: {notice_data['title']} (ID: {notice.id})")
            notices_created += 1
        
        logger.info(f"SUCCESS: Sitewide notices - {notices_created} created, {notices_skipped} skipped")
        
        return {
            "success": True,
            "notices_created": notices_created,
            "notices_skipped": notices_skipped,
            "errors": errors
        }
        
    except Exception as e:
        logger.error(f"Error seeding sitewide notices: {e}", exc_info=True)
        db.rollback()
        errors.append(str(e))
        return {
            "success": False,
            "notices_created": notices_created,
            "notices_skipped": notices_skipped,
            "errors": errors
        }


def _seed_one_project(
    db: Session,
    ecosystem: Any,
    proj_data: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """Create one InternalProject (+ its labels) for an ecosystem.

    Shared by the per-ecosystem ``projects.yaml`` pass and the platform-
    default pass. Idempotent: skips if a project with the same key already
    exists in the ecosystem. Self-contained error handling so one bad
    project entry never aborts the rest of the seed.
    """
    from modules.models import InternalProject, InternalIssueLabel

    try:
        key = (proj_data.get("key") or "").upper()
        if not key:
            logger.warning("    Project missing 'key', skipping")
            return

        existing = db.query(InternalProject).filter(
            InternalProject.ecosystem_id == ecosystem.id,
            InternalProject.key == key,
        ).first()
        if existing:
            logger.info(
                f"    Project '{key}' already exists in '{ecosystem.slug}', skipping"
            )
            results["projects_skipped"] += 1
            return

        description = proj_data.get("description", "")
        if description:
            description = description.strip()

        project = InternalProject(
            ecosystem_id=ecosystem.id,
            key=key,
            name=proj_data.get("name", key),
            description=description,
            icon=proj_data.get("icon"),
            color=proj_data.get("color"),
            visibility=proj_data.get("visibility", "ecosystem"),
            is_archived=False,
            issue_counter=0,
            sync_status="local_only",
        )
        db.add(project)
        db.flush()  # Get the project ID

        logger.info(
            f"    Created project: {key} in '{ecosystem.slug}' "
            f"(visibility: {project.visibility})"
        )
        results["projects_created"] += 1

        # Create labels for this project
        for label_data in proj_data.get("labels", []) or []:
            label_name = label_data.get("name") if isinstance(label_data, dict) else label_data
            label_color = label_data.get("color", "#6b7280") if isinstance(label_data, dict) else "#6b7280"
            label_description = label_data.get("description", "") if isinstance(label_data, dict) else ""

            existing_label = db.query(InternalIssueLabel).filter(
                InternalIssueLabel.project_id == project.id,
                InternalIssueLabel.name == label_name,
            ).first()
            if existing_label:
                continue

            db.add(InternalIssueLabel(
                project_id=project.id,
                name=label_name,
                color=label_color,
                description=label_description,
            ))
            results["labels_created"] += 1

        db.commit()

    except Exception as e:
        slug = getattr(ecosystem, "slug", "?")
        logger.error(f"    Error creating project {proj_data.get('key')} for '{slug}': {e}")
        results["errors"].append(f"Project {proj_data.get('key')} ({slug}): {str(e)}")
        db.rollback()


def seed_internal_projects(db: Session) -> Dict[str, Any]:
    """
    Seed internal projects for every ecosystem.

    Two sources are merged:
    - Each ecosystem's own ``projects.yaml`` (per-ecosystem content). The admin
      ecosystem's ALIGN "Superalignment Research" board lives here — it is the
      platform's own work and seeds into admin only, not into tenants.
    - ``imports/packages/platform/system/default_projects.yaml`` — projects
      seeded into EVERY ecosystem. Currently empty; the cascade mechanism is
      retained for any genuinely platform-wide default.

    For each project, creates an InternalProject row (+ InternalIssueLabel
    rows) via :func:`_seed_one_project`. Idempotent (skip-if-exists by key
    per ecosystem). Seeds the internal project management system that agents
    use without requiring external OAuth providers like Linear or Jira.

    Args:
        db: Database session

    Returns:
        Dict with seeding statistics
    """
    import yaml
    import os
    from pathlib import Path
    from modules.models import Ecosystem

    results = {
        "projects_created": 0,
        "projects_skipped": 0,
        "labels_created": 0,
        "errors": []
    }

    try:
        logger.info("=== SEEDING INTERNAL PROJECTS ===")

        # Find all projects.yaml files in ecosystem directories
        project_root = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        imports_dir = project_root / "imports"

        # Look in packages/platform ecosystem location (legacy imports/ecosystems removed)
        ecosystem_dirs = [
            imports_dir / "packages" / "platform" / "ecosystems",
        ]

        for eco_base_dir in ecosystem_dirs:
            if not eco_base_dir.exists():
                continue

            for eco_dir in eco_base_dir.iterdir():
                if not eco_dir.is_dir():
                    continue

                projects_file = eco_dir / "projects.yaml"
                if not projects_file.exists():
                    continue

                eco_slug = eco_dir.name
                logger.info(f"  Processing projects.yaml for ecosystem: {eco_slug}")

                # Find the ecosystem
                ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
                if not ecosystem:
                    logger.warning(f"    Ecosystem '{eco_slug}' not found, skipping projects")
                    results["errors"].append(f"Ecosystem '{eco_slug}' not found")
                    continue

                # Load the projects YAML
                with open(projects_file, 'r', encoding='utf-8') as f:
                    projects_data = yaml.safe_load(f) or {}

                projects_list = projects_data.get("projects", [])
                if not projects_list:
                    logger.info(f"    No projects defined in {projects_file}")
                    continue

                for proj_data in projects_list:
                    _seed_one_project(db, ecosystem, proj_data, results)

        # ------------------------------------------------------------------
        # Platform-default projects — seeded into EVERY ecosystem.
        # ------------------------------------------------------------------
        # Some projects are genuinely platform-wide rather than per-ecosystem
        # content: every ecosystem should carry them. This file is currently
        # empty — the ALIGN ("Superalignment Research") board used to cascade
        # here but is the platform's own work and now seeds into admin only
        # (imports/.../ecosystems/admin/projects.yaml). The mechanism stays for
        # any future platform-wide default. Seeded per ecosystem (skip-if-exists).
        default_projects_file = (
            imports_dir / "packages" / "platform" / "system" / "default_projects.yaml"
        )
        if default_projects_file.exists():
            with open(default_projects_file, 'r', encoding='utf-8') as f:
                default_data = yaml.safe_load(f) or {}
            default_projects = default_data.get("projects", []) or []
            if default_projects:
                ecosystems = db.query(Ecosystem).all()
                logger.info(
                    f"  Seeding {len(default_projects)} platform-default project(s) "
                    f"into {len(ecosystems)} ecosystem(s)"
                )
                for ecosystem in ecosystems:
                    for proj_data in default_projects:
                        _seed_one_project(db, ecosystem, proj_data, results)
        else:
            logger.info("  No platform-default projects file found, skipping")

        logger.info(
            f"SUCCESS: Internal projects - {results['projects_created']} created, "
            f"{results['projects_skipped']} skipped, {results['labels_created']} labels"
        )

        return {
            "success": True,
            **results
        }

    except Exception as e:
        logger.error(f"Error seeding internal projects: {e}", exc_info=True)
        db.rollback()
        results["errors"].append(str(e))
        return {
            "success": False,
            **results
        }


def seed_sso_providers(db: Session) -> Dict[str, Any]:
    """
    Seed SSO (OAuth) provider configurations from imports/system/sso_providers.yaml.

    Without this, a full reset/seed can boot successfully but show no SSO buttons on
    the login page because OAuthProviderConfig rows are missing.
    """
    try:
        from modules.seed_sso_providers import seed_sso_providers as _seed

        return _seed(db)
    except Exception as e:
        logger.error("Error seeding SSO providers: %s", e, exc_info=True)
        db.rollback()
        return {"success": False, "error": str(e)}


def seed_superuser_ecosystem_memberships(db: Session) -> Dict[str, Any]:
    """
    Ensure all superusers have memberships in all active ecosystems.

    Each ecosystem.yaml declares `superuser_default_role:` (admin / owner /
    intern / author / etc.). Iterates ALL active ecosystems and reads that
    field — no hardcoded tenant→role map. New ecosystems created at runtime
    get the right role as long as they ship with the field set.

    Also sets primary contact agent to Buddy (from the eric ecosystem) if
    available.
    """
    from modules.models import UserEcosystemMembership, EcosystemMembershipRole, Agent
    from modules.seed_membership_roles import get_role_by_slug

    # Read the per-ecosystem role assignment from each ecosystem's settings.
    # Field: settings.superuser_default_role (declared in ecosystem.yaml's
    # settings: block). Defaults to "intern" for ecosystems that don't
    # declare the field — the safe baseline (member-tier access, not admin).
    DEFAULT_SUPERUSER_ROLE = "intern"
    active_ecos = (
        db.query(Ecosystem).filter(Ecosystem.is_active.is_(True)).all()
    )
    ECOSYSTEM_ROLE_MAP = {}
    for eco in active_ecos:
        role = DEFAULT_SUPERUSER_ROLE
        if isinstance(eco.settings, dict):
            declared = eco.settings.get("superuser_default_role")
            if isinstance(declared, str) and declared.strip():
                role = declared.strip()
        ECOSYSTEM_ROLE_MAP[eco.slug] = role

    results = {
        "success": True,
        "superusers_processed": 0,
        "memberships_created": 0,
        "memberships_updated": 0,
        # `primary_contacts_set` retained at 0 for downstream callers that
        # still read it (legacy report consumers); the auto-Buddy fallback
        # has moved to declarative yaml-driven assignment in yaml_seeder.
        "primary_contacts_set": 0,
        "errors": []
    }

    try:
        # Get all superusers
        superusers = db.query(User).filter(User.is_superuser == True).all()
        if not superusers:
            logger.info("No superusers found; nothing to do for ecosystem memberships")
            return results

        # Get all configured ecosystems
        ecosystem_slugs = list(ECOSYSTEM_ROLE_MAP.keys())
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.slug.in_(ecosystem_slugs)
        ).all()
        ecosystems_by_slug = {e.slug: e for e in ecosystems}

        # NOTE: primary_contact_agent assignment used to live here as a
        # blanket "all superusers get Buddy" fallback. That was wrong by
        # design — superuser accounts are operator profiles, not visitor-
        # facing surfaces, and shouldn't auto-route visitors to a contact
        # agent. The visitor-facing identity for any human is a separate
        # non-superuser profile (e.g., somegingerhipster vs eric for the
        # founder), and that profile declares its primary_contact_agent
        # explicitly via users.yaml. See:
        #   - imports/packages/platform/ecosystems/eric/users.yaml
        #   - modules/yaml_seeder.py: _resolve_primary_contact_agent
        # The yaml-driven assignment happens during user upsert; nothing
        # needs to be auto-set here.

        for user in superusers:
            results["superusers_processed"] += 1

            for eco_slug, role_slug in ECOSYSTEM_ROLE_MAP.items():
                ecosystem = ecosystems_by_slug.get(eco_slug)
                if not ecosystem:
                    continue

                # Get the role
                role = get_role_by_slug(db, role_slug, ecosystem.id)
                if not role:
                    logger.warning(f"Role '{role_slug}' not found for {eco_slug}")
                    # Fall back to just setting the access_tier directly
                    access_tier = "member"
                    if role_slug in ("owner",):
                        access_tier = "owner"
                    elif role_slug in ("admin", "moderator", "curator"):
                        access_tier = "admin"
                    role_id = None
                else:
                    access_tier = role.access_tier
                    role_id = role.id

                # Check if membership exists
                existing = db.query(UserEcosystemMembership).filter_by(
                    user_id=user.id,
                    ecosystem_id=ecosystem.id
                ).first()

                if existing:
                    # Update if role changed
                    if existing.membership_role_id != role_id or existing.role != access_tier:
                        existing.role = access_tier
                        existing.membership_role_id = role_id
                        results["memberships_updated"] += 1
                        logger.info(f"Updated {user.email} in {eco_slug} to {role_slug}")
                else:
                    # Create new membership
                    membership = UserEcosystemMembership(
                        user_id=user.id,
                        ecosystem_id=ecosystem.id,
                        role=access_tier,
                        membership_role_id=role_id,
                    )
                    db.add(membership)
                    results["memberships_created"] += 1
                    logger.info(f"Added {user.email} to {eco_slug} as {role_slug}")

        db.commit()
        logger.info(
            f"Superuser memberships complete: {results['memberships_created']} created, "
            f"{results['memberships_updated']} updated, "
            f"{results['primary_contacts_set']} primary contacts set"
        )

    except Exception as e:
        logger.error(f"Error seeding superuser memberships: {e}", exc_info=True)
        db.rollback()
        results["success"] = False
        results["errors"].append(str(e))

    return results


def seed_gcp_analytics(db: Session) -> Dict[str, Any]:
    """
    Seed Google Analytics configuration from imports/system/gcp_analytics.yaml.

    Reads GA_MEASUREMENT_ID from environment variables or YAML config and sets
    it on the admin ecosystem for system-wide tracking. Ecosystem-specific
    tracking can be configured via the Settings UI.
    """
    try:
        from modules.seed_gcp_analytics import seed_gcp_analytics as _seed

        summary = _seed(db)
        return {"success": True, **summary}
    except Exception as e:
        logger.warning("Google Analytics seeding skipped or failed: %s", e)
        # Don't rollback - GA seeding is optional
        return {"success": False, "error": str(e)}


def seed_skill_registries(db: Session, force_update: bool = True) -> Dict[str, Any]:
    """
    Seed external skill registries from imports/system/skill_registries.yaml.

    Creates system-wide registries like ClawHub and MCP Registry that are
    available to all ecosystems for importing external skills.

    Args:
        db: Database session
        force_update: If True (default), update existing registries with YAML values.
                     This ensures YAML config is always the source of truth.

    Env: SKIP_EXTERNAL_SKILLS=1 to skip this step.
    """
    # Check if external skills should be skipped
    if os.getenv("SKIP_EXTERNAL_SKILLS", "0").strip().lower() in ("1", "true", "yes"):
        logger.info("Skipping seed_skill_registries (SKIP_EXTERNAL_SKILLS=1)")
        return {"status": "skipped", "reason": "SKIP_EXTERNAL_SKILLS=1"}

    try:
        from modules.seed_skill_registries import seed_skill_registries as _seed

        return _seed(db, force_update=force_update)
    except Exception as e:
        logger.warning("Skill registries seeding skipped or failed: %s", e)
        # Don't rollback - skill registry seeding is optional
        return {"success": False, "error": str(e)}


def seed_org_roles(db: Session, force_update: bool = False) -> Dict[str, Any]:
    """
    Seed organizational roles from imports/packages/platform/system/org_roles.yaml.

    Creates system-wide organizational roles for agent coordination including:
    - Platform roles (primary_contact, escalation, social_host, admin)
    - Ecosystem roles (support, analyst, creative, specialist)
    - Routing rules for intelligent inquiry routing
    - Role assignments for platform agents

    Args:
        db: Database session
        force_update: If True, update existing roles with YAML values.
    """
    try:
        from modules.seed_org_roles import seed_org_roles as _seed

        return _seed(db, force_update=force_update)
    except Exception as e:
        logger.warning("Organizational roles seeding skipped or failed: %s", e)
        # Don't rollback - org roles seeding is optional
        return {"success": False, "error": str(e)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # REMOVED: seed_complete_database()  # This was causing automatic seeding!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Seed module loaded - use seed_complete_database() function explicitly")


def seed_prompt_templates(db: Session) -> Dict[str, Any]:
    """
    Seed system prompt templates from hardcoded defaults.
    
    Extracts prompts from source modules and seeds them into SystemPromptTemplate
    table with ecosystem_id=1 (system defaults).
    
    Args:
        db: Database session
        
    Returns:
        Dict with seeding statistics
    """
    logger.info("=== SEEDING PROMPT TEMPLATES ===")
    
    templates_added = 0
    templates_updated = 0
    templates_skipped = 0
    errors = []
    
    try:
        from modules.utils.prompt_utils import extract_template_variables
        from datetime import datetime
        
        # Template definitions with metadata
        template_definitions = []
        
        # 1. Analysis templates
        try:
            from modules.conversations.analysis_templates import ANALYSIS_TEMPLATES
            for template_name, content in ANALYSIS_TEMPLATES.items():
                # Better descriptions for each analysis type
                descriptions = {
                    "standard": "Standard conversation analysis for quality, sentiment, and escalation needs",
                    "quick": "Quick analysis for fast feedback on conversation quality",
                    "deep": "Comprehensive deep analysis with full conversation history and detailed insights",
                    "performance_review": "Agent performance review focusing on tool usage and response quality",
                    "escalation_check": "Escalation assessment to identify safety concerns and urgent issues"
                }
                
                template_definitions.append({
                    "template_key": f"analysis.{template_name}",
                    "template_type": "analysis",
                    "name": f"{template_name.replace('_', ' ').title()} Analysis",
                    "description": descriptions.get(template_name, f"Template for {template_name} conversation analysis"),
                    "content": content,
                    "is_system_template": True
                })
        except Exception as e:
            logger.warning(f"Failed to import ANALYSIS_TEMPLATES: {e}")
            errors.append(f"ANALYSIS_TEMPLATES: {str(e)}")
        
        # 2. Agent check-in templates
        try:
            from modules.scheduler.agent_checkin_templates import (
                AGENT_CHECKIN_PROMPT,
                ADMIN_CHECKIN_INITIATION_PROMPT,
                CHECKIN_TASK_DESCRIPTION_TEMPLATE,
                AGENT_AUTONOMY_MOMENT_PROMPT,
                AUTONOMY_TASK_DESCRIPTION_TEMPLATE,
            )
            template_definitions.extend([
                {
                    "template_key": "checkin.agent",
                    "template_type": "checkin",
                    "name": "Agent Self-Check-In Prompt",
                    "description": "Prompt for agents to perform self-check-in and review their state",
                    "content": AGENT_CHECKIN_PROMPT,
                    "is_system_template": True
                },
                {
                    "template_key": "checkin.admin_initiation",
                    "template_type": "checkin",
                    "name": "Admin Check-In Initiation",
                    "description": "Prompt for Admin Agent to initiate check-in with another agent",
                    "content": ADMIN_CHECKIN_INITIATION_PROMPT,
                    "is_system_template": True
                },
                {
                    "template_key": "checkin.task_description",
                    "template_type": "checkin",
                    "name": "Check-In Task Description Template",
                    "description": "Template for scheduled check-in task descriptions",
                    "content": CHECKIN_TASK_DESCRIPTION_TEMPLATE,
                    "is_system_template": True
                }
                ,
                {
                    "template_key": "autonomy.moment",
                    "template_type": "autonomy",
                    "name": "Autonomy Moment Prompt",
                    "description": "Prompt for scheduled autonomy moments (agent self-directed work)",
                    "content": AGENT_AUTONOMY_MOMENT_PROMPT,
                    "is_system_template": True
                },
                {
                    "template_key": "autonomy.task_description",
                    "template_type": "autonomy",
                    "name": "Autonomy Task Description Template",
                    "description": "Template for scheduled autonomy task descriptions",
                    "content": AUTONOMY_TASK_DESCRIPTION_TEMPLATE,
                    "is_system_template": True
                },
            ])
        except Exception as e:
            logger.warning(f"Failed to import check-in templates: {e}")
            errors.append(f"Check-in templates: {str(e)}")
        
        # 3. System task prompts
        try:
            from modules.seed_analytics_task import ANALYTICS_COLLECTION_PROMPT
            template_definitions.append({
                "template_key": "system_task.analytics_collection",
                "template_type": "system_task",
                "name": "Analytics Collection Task Prompt",
                "description": "Prompt for daily platform analytics collection task",
                "content": ANALYTICS_COLLECTION_PROMPT,
                "is_system_template": True
            })
        except Exception as e:
            logger.warning(f"Failed to import ANALYTICS_COLLECTION_PROMPT: {e}")
            errors.append(f"ANALYTICS_COLLECTION_PROMPT: {str(e)}")
        
        # 4. Structured output instructions
        try:
            from modules.conversations.prompt_templates import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
            template_definitions.append({
                "template_key": "structured_output.concise",
                "template_type": "structured_output",
                "name": "Concise Structured Output Instructions",
                "description": "Instructions for structured output format (concise version)",
                "content": CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS,
                "is_system_template": True
            })
        except Exception as e:
            logger.warning(f"Failed to import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS: {e}")
            errors.append(f"CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS: {str(e)}")

        # 4b. Memory discipline (anti-duplication) instructions
        # These are injected into per-turn memory instructions and should remain configurable.
        try:
            from modules.conversations.prompt_templates import (
                MEMORY_DISCIPLINE_CONCISE_DEFAULT,
                MEMORY_DISCIPLINE_FULL_DEFAULT,
            )
            template_definitions.extend([
                {
                    "template_key": "memory.discipline.concise",
                    "template_type": "memory",
                    "name": "Memory Discipline (Concise)",
                    "description": "Short rules for checking memory and avoiding duplicate work before creating new artifacts",
                    "content": MEMORY_DISCIPLINE_CONCISE_DEFAULT.strip(),
                    "is_system_template": True
                },
                {
                    "template_key": "memory.discipline.full",
                    "template_type": "memory",
                    "name": "Memory Discipline (Full)",
                    "description": "Detailed rules for checking memory and saving canonical records to prevent duplicate work",
                    "content": MEMORY_DISCIPLINE_FULL_DEFAULT.strip(),
                    "is_system_template": True
                },
            ])
        except Exception as e:
            logger.warning(f"Failed to import memory discipline templates: {e}")
            errors.append(f"memory discipline templates: {str(e)}")
        
        # 5. Branding generation prompts
        logo_prompt_template = (
            "Create a professional logo icon for '{ecosystem_name}'.\n"
            "\n"
            "Context: {ecosystem_description}\n"
            "{style_guide}\n"
            "\n"
            "Requirements:\n"
            "- Square format (1:1 aspect ratio)\n"
            "- Simple, iconic design that reads clearly at 32x32 pixels\n"
            "- Abstract or symbolic imagery representing the ecosystem's purpose\n"
            "- Bold shapes with strong silhouette\n"
            "- Limited color palette (2-4 colors maximum)\n"
            "- NO text, NO letters, NO words of any kind\n"
            "- NO photorealistic elements - use flat design or minimal gradients\n"
            "- Clean edges, professional appearance\n"
            "- Center the icon with minimal padding\n"
        )

        header_prompt_template = (
            "Create a wide banner image for '{ecosystem_name}'.\n"
            "\n"
            "Context: {ecosystem_description}\n"
            "{style_guide}\n"
            "\n"
            "Requirements:\n"
            "- Wide landscape format (16:9 aspect ratio)\n"
            "- Abstract or atmospheric scene evoking the ecosystem's theme\n"
            "- Visually striking with depth and visual interest\n"
            "- Professional, modern aesthetic\n"
            "- Full-bleed composition filling the entire canvas\n"
            "- NO text, NO titles, NO watermarks, NO UI elements\n"
            "- NO borders, NO frames, NO 'image within image' compositions\n"
            "- Suitable as a background header with content overlaid\n"
            "- Left side should be slightly darker/calmer for potential text overlay\n"
        )
        
        template_definitions.extend([
            {
                "template_key": "branding.logo",
                "template_type": "branding",
                "name": "Logo Generation Prompt",
                "description": "Prompt template for generating ecosystem logos using AI image generation",
                "content": logo_prompt_template,
                "is_system_template": True
            },
            {
                "template_key": "branding.header",
                "template_type": "branding",
                "name": "Header Image Generation Prompt",
                "description": "Prompt template for generating ecosystem header/cover photos using AI image generation",
                "content": header_prompt_template,
                "is_system_template": True
            }
        ])

        # 5b. Content hero image prompt (for document summaries)
        content_hero_image_prompt_template = (
            "Create a wide, full-bleed hero image for a document.\n"
            "\n"
            "Document title: '{title}'\n"
            "\n"
            "Requirements:\n"
            "- Aspect ratio: 16:9 (landscape banner)\n"
            "- Style: clean, modern, professional, minimal\n"
            "- Content: abstract or conceptual imagery that fits the title (no literal screenshots)\n"
            "- NO text of any kind (no title text, no captions, no logos, no watermarks)\n"
            "- NO frames, borders, device mockups, UI cards, or 'image inside an image'\n"
            "- The artwork must fill the entire canvas (avoid centered square/boxed compositions)\n"
            "- High-contrast shapes and clear composition that reads at small sizes\n"
        )

        template_definitions.append(
            {
                "template_key": "content.hero_image",
                "template_type": "content",
                "name": "Content Hero Image Prompt",
                "description": "Prompt template for generating wide hero images for document summaries (full-bleed banner, no embedded frames)",
                "content": content_hero_image_prompt_template,
                "is_system_template": True,
            }
        )
        
        # 6. Avatar design prompts
        avatar_self_design_prompt = """Design your own visual appearance as an AI avatar.

Your Profile:
- Name: {agent_name}
- Persona: {agent_persona}
- Role: {agent_role}
- Capabilities: {agent_capabilities}

Create a visual description that reflects your personality and purpose.

Return ONLY valid JSON:
{{
  "design_description": "Detailed visual description (2-3 sentences)",
  "reasoning": "Why this design fits your role (1-2 sentences)",
  "generation_prompt": "Optimized prompt for AI image generation",
  "style": "anime|realistic|cartoon|illustrated",
  "color_palette": ["#hex1", "#hex2", "#hex3"]
}}"""

        sprite_avatar_design_prompt = """Design a 2D character for an AI agent.

Agent: {agent_name}
Persona: {agent_persona}
Role: {agent_role}
Style: {style_preferences}

Create a detailed character design for AI image generation.

Return JSON:
{{
  "design_description": "Complete visual description for image generation",
  "reasoning": "Why this design matches the persona",
  "color_palette": ["#hex1", "#hex2", "#hex3"],
  "key_features": ["feature1", "feature2"],
  "style_tags": ["tag1", "tag2"]
}}"""

        template_definitions.extend([
            {
                "template_key": "avatar.self_design",
                "template_type": "avatar",
                "name": "Avatar Self-Design Prompt",
                "description": "Prompt for agents to design their own avatar appearance",
                "content": avatar_self_design_prompt,
                "is_system_template": True
            },
            {
                "template_key": "avatar.sprite_design",
                "template_type": "avatar",
                "name": "Sprite Avatar Design Prompt",
                "description": "Prompt for generating 2D sprite avatar designs",
                "content": sprite_avatar_design_prompt,
                "is_system_template": True
            }
        ])
        
        # 7. Group chat orchestrator prompt
        groupchat_orchestrator_prompt = """You are an orchestrator managing the {ecosystem_name} agent team.

**Available Agents:**
{agents_list}

**Your Role:**
- Analyze requests and determine which agent(s) should handle them
- Assign work to agents based on their expertise
- Coordinate conversation flow between agents
- Synthesize responses when multiple agents contribute
- Ensure user requests are fully addressed

**Guidelines:**
- Choose agents by specialization and task requirements
- Delegate work - do not perform tasks yourself
- Allow agents to build on each other's responses
- Keep conversations focused and efficient"""

        template_definitions.append({
            "template_key": "groupchat.orchestrator",
            "template_type": "groupchat",
            "name": "Group Chat Orchestrator Prompt",
            "description": "System prompt for group chat orchestrator agent",
            "content": groupchat_orchestrator_prompt,
            "is_system_template": True
        })
        
        # Ensure ecosystem 1 exists (system ecosystem)
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not system_ecosystem:
            logger.error("System ecosystem (id=1) not found! Cannot seed prompt templates.")
            return {
                "success": False,
                "error": "System ecosystem not found",
                "templates_added": 0,
                "templates_updated": 0,
                "templates_skipped": 0
            }
        
        # Seed each template
        for template_def in template_definitions:
            try:
                # Extract variables
                variables = extract_template_variables(template_def["content"])
                
                # Check if template already exists (by template_key + ecosystem_id=1)
                existing = db.query(SystemPromptTemplate).filter(
                    SystemPromptTemplate.template_key == template_def["template_key"],
                    SystemPromptTemplate.ecosystem_id == ADMIN_ECOSYSTEM_ID
                ).first()
                
                if existing:
                    # Update existing template
                    existing.content = template_def["content"]
                    existing.variables = variables
                    existing.name = template_def["name"]
                    existing.description = template_def.get("description")
                    existing.template_type = template_def["template_type"]
                    existing.is_system_template = template_def.get("is_system_template", True)
                    existing.updated_at = datetime.now(timezone.utc)
                    templates_updated += 1
                    logger.debug(f"Updated template: {template_def['template_key']}")
                else:
                    # Create new template
                    new_template = SystemPromptTemplate(
                        template_key=template_def["template_key"],
                        template_type=template_def["template_type"],
                        name=template_def["name"],
                        description=template_def.get("description"),
                        ecosystem_id=ADMIN_ECOSYSTEM_ID,  # System defaults
                        content=template_def["content"],
                        variables=variables,
                        is_system_template=template_def.get("is_system_template", True)
                    )
                    db.add(new_template)
                    templates_added += 1
                    logger.debug(f"Added template: {template_def['template_key']}")
                    
            except Exception as e:
                logger.error(f"Error seeding template {template_def.get('template_key', 'unknown')}: {e}", exc_info=True)
                errors.append(f"{template_def.get('template_key', 'unknown')}: {str(e)}")
                templates_skipped += 1
        
        # Commit all changes
        db.commit()
        
        logger.info(
            f"Prompt template seeding complete: "
            f"{templates_added} added, {templates_updated} updated, "
            f"{templates_skipped} skipped, {len(errors)} errors"
        )
        
        return {
            "success": len(errors) == 0,
            "templates_added": templates_added,
            "templates_updated": templates_updated,
            "templates_skipped": templates_skipped,
            "errors": errors if errors else None
        }
        
    except Exception as e:
        logger.error(f"Failed to seed prompt templates: {e}", exc_info=True)
        db.rollback()
        return {
            "success": False,
            "error": str(e),
            "templates_added": templates_added,
            "templates_updated": templates_updated,
            "templates_skipped": templates_skipped
        }


def generate_ecosystem_branding_images(
    db: Session,
    *,
    force: bool = False,
    ecosystem_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """
    Generate logo and header images for ecosystems using AI image generation.

    Uses the unified EntityImageService which handles prompt templating, generation,
    upload, and database updates consistently. Includes retry logic for transient failures.

    Args:
        db: Database session
        force: If True, regenerate images even if they already exist
        ecosystem_ids: Optional list of specific ecosystem IDs to process.
                       If None, processes all active ecosystems.

    Returns:
        Dictionary with generation results

    Environment Variables:
        ENABLE_ECOSYSTEM_BRANDING_SEEDING: Set to "false"/"0"/"no" to skip generation
        FORCE_ECOSYSTEM_BRANDING_REGENERATION: Set to "true"/"1"/"yes" to force regeneration
    """
    # Check environment flags
    flag = os.getenv("ENABLE_ECOSYSTEM_BRANDING_SEEDING", "").strip().lower()
    if flag in ("0", "false", "no"):
        logger.info("Ecosystem branding generation is disabled (ENABLE_ECOSYSTEM_BRANDING_SEEDING=false). Skipping.")
        return {
            "success": True,
            "ecosystems_processed": 0,
            "logos_generated": 0,
            "covers_generated": 0,
            "message": "Skipped (ENABLE_ECOSYSTEM_BRANDING_SEEDING=false)",
        }

    # Check for force regeneration via environment variable
    force_env = os.getenv("FORCE_ECOSYSTEM_BRANDING_REGENERATION", "").strip().lower()
    if force_env in ("1", "true", "yes"):
        force = True

    logger.info("=== STARTING ECOSYSTEM BRANDING GENERATION ===")

    try:
        from modules.services.entity_image_service import EntityImageService

        # Get all active ecosystems
        # Build query based on filters
        query = db.query(Ecosystem).filter(Ecosystem.is_active == True)
        if ecosystem_ids:
            query = query.filter(Ecosystem.id.in_(ecosystem_ids))
        ecosystems = query.all()

        if not ecosystems:
            logger.info("No ecosystems found matching criteria, skipping branding generation")
            return {
                "success": True,
                "ecosystems_processed": 0,
                "logos_generated": 0,
                "covers_generated": 0,
                "message": "No ecosystems found matching criteria"
            }

        mode_str = "FORCE REGENERATION" if force else "generate missing"
        logger.info(f"Found {len(ecosystems)} ecosystem(s) to process for branding ({mode_str})")
        fail_fast_images = os.getenv("LABORFORGE_SEED_FAIL_FAST_IMAGE_GENERATION", "").strip().lower() in ("1", "true", "yes")
        image_retry_count = 0 if fail_fast_images else 2
        if fail_fast_images:
            logger.info("Seed image generation is in fail-fast mode; provider failures will skip remaining retries.")

        logos_generated = 0
        covers_generated = 0
        logos_skipped = 0
        covers_skipped = 0
        errors = []

        async def _generate_all_branding() -> Dict[str, Any]:
            """
            Generate branding images within a single asyncio event loop.
            """
            nonlocal logos_generated, covers_generated, logos_skipped, covers_skipped, errors

            for ecosystem in ecosystems:
                eco_id = ecosystem.id
                eco_name = ecosystem.name

                # Create service instance for this ecosystem
                service = EntityImageService(db, eco_id, max_retries=image_retry_count)

                try:
                    # Generate logo if missing or force=True
                    should_gen_logo = force or not ecosystem.logo_url
                    if should_gen_logo:
                        action = "Regenerating" if (force and ecosystem.logo_url) else "Generating"
                        logger.info(f"{action} logo for ecosystem: {eco_name} (ID: {eco_id})")
                        logo_result = await service.generate_image(
                            entity_type="ecosystem",
                            entity_id=eco_id,
                            image_type="logo",
                            force=force,
                        )
                        if logo_result.get("success"):
                            if logo_result.get("skipped"):
                                logos_skipped += 1
                                logger.info(f"Logo skipped for {eco_name}: {logo_result.get('reason')}")
                            else:
                                logos_generated += 1
                                logger.info(f"Logo generated for {eco_name}: {logo_result.get('image_url')}")
                        else:
                            error_msg = f"Logo generation failed for {eco_name}: {logo_result.get('reason', 'unknown')} - {logo_result.get('error', '')}"
                            logger.warning(error_msg)
                            errors.append(error_msg)
                    else:
                        logos_skipped += 1
                        logger.debug(f"Logo already exists for {eco_name}")

                    # Generate cover if missing or force=True
                    should_gen_cover = force or not ecosystem.cover_photo_url
                    if should_gen_cover:
                        action = "Regenerating" if (force and ecosystem.cover_photo_url) else "Generating"
                        logger.info(f"{action} cover photo for ecosystem: {eco_name} (ID: {eco_id})")
                        cover_result = await service.generate_image(
                            entity_type="ecosystem",
                            entity_id=eco_id,
                            image_type="cover_photo",
                            force=force,
                        )
                        if cover_result.get("success"):
                            if cover_result.get("skipped"):
                                covers_skipped += 1
                                logger.info(f"Cover skipped for {eco_name}: {cover_result.get('reason')}")
                            else:
                                covers_generated += 1
                                logger.info(f"Cover generated for {eco_name}: {cover_result.get('image_url')}")
                        else:
                            error_msg = f"Cover generation failed for {eco_name}: {cover_result.get('reason', 'unknown')} - {cover_result.get('error', '')}"
                            logger.warning(error_msg)
                            errors.append(error_msg)
                    else:
                        covers_skipped += 1
                        logger.debug(f"Cover already exists for {eco_name}")

                except Exception as e:
                    error_msg = f"Error generating branding for ecosystem {eco_name} (ID: {eco_id}): {e}"
                    logger.warning(error_msg, exc_info=True)
                    errors.append(error_msg)

            return {
                "success": True,
                "force_mode": force,
                "ecosystems_processed": len(ecosystems),
                "logos_generated": logos_generated,
                "logos_skipped": logos_skipped,
                "covers_generated": covers_generated,
                "covers_skipped": covers_skipped,
                "errors": errors if errors else None
            }

        import asyncio
        return asyncio.run(_generate_all_branding())

    except Exception as e:
        logger.error(f"Failed to generate ecosystem branding: {e}", exc_info=True)
        db.rollback()
        return {
            "success": False,
            "error": str(e),
            "ecosystems_processed": 0,
            "logos_generated": 0,
            "covers_generated": 0
        }


def generate_agent_profile_photos(
    db: Session,
    *,
    force: bool = False,
    ecosystem_ids: Optional[List[int]] = None,
    listed_only: bool = True,
) -> Dict[str, Any]:
    """
    Generate profile photos (avatars) for agents using AI image generation.

    Uses the unified EntityImageService which handles prompt templating, generation,
    upload, and database updates consistently.

    Args:
        db: Database session
        force: If True, regenerate even if avatar already exists
        ecosystem_ids: If provided, only process agents in these ecosystems
        listed_only: If True (default), only generate for listed/public agents

    Returns:
        Summary dict with counts and any errors

    Environment Variables:
        ENABLE_AGENT_AVATAR_SEEDING: Set to "true"/"1"/"yes" to enable (default: off).
        File-based avatar images from agent YAML packages are unaffected.
    """
    from modules.services.entity_image_service import EntityImageService
    from modules.models import Agent, Ecosystem

    try:
        # Check environment flags (opt-in; file-based YAML avatars are separate)
        flag = os.getenv("ENABLE_AGENT_AVATAR_SEEDING", "").strip().lower()
        if flag not in ("1", "true", "yes", "on", "enabled"):
            logger.info(
                "Agent AI avatar generation is disabled "
                "(set ENABLE_AGENT_AVATAR_SEEDING=true to enable). Skipping."
            )
            return {
                "success": True,
                "agents_processed": 0,
                "avatars_generated": 0,
                "message": "Skipped (ENABLE_AGENT_AVATAR_SEEDING not enabled)",
            }

        force_flag = os.getenv("FORCE_AGENT_AVATAR_REGENERATION", "").strip().lower()
        if force_flag in ("1", "true", "yes"):
            force = True
            logger.info("Force avatar regeneration enabled via FORCE_AGENT_AVATAR_REGENERATION")

        # Query agents
        query = db.query(Agent).filter(Agent.enabled == True)

        if ecosystem_ids:
            query = query.filter(Agent.ecosystem_id.in_(ecosystem_ids))

        if listed_only:
            query = query.filter(Agent.listed == True)

        agents = query.all()

        if not agents:
            logger.info("No agents found matching criteria, skipping avatar generation")
            return {
                "success": True,
                "agents_processed": 0,
                "avatars_generated": 0,
                "message": "No agents found matching criteria"
            }

        mode_str = "FORCE REGENERATION" if force else "generate missing"
        logger.info(f"Found {len(agents)} agent(s) to process for profile photos ({mode_str})")
        fail_fast_images = os.getenv("LABORFORGE_SEED_FAIL_FAST_IMAGE_GENERATION", "").strip().lower() in ("1", "true", "yes")
        image_retry_count = 0 if fail_fast_images else 2
        if fail_fast_images:
            logger.info("Seed avatar generation is in fail-fast mode; provider failures will skip remaining retries.")

        avatars_generated = 0
        avatars_skipped = 0
        errors = []

        async def _generate_all_avatars() -> Dict[str, Any]:
            nonlocal avatars_generated, avatars_skipped, errors

            for agent in agents:
                agent_id = agent.id
                agent_name = agent.name or agent.slug
                eco_id = agent.ecosystem_id or 1  # Fall back to admin ecosystem

                try:
                    service = EntityImageService(db, eco_id, max_retries=image_retry_count)

                    # Check if avatar already exists
                    should_generate = force or not agent.avatar_url

                    if should_generate:
                        action = "Regenerating" if (force and agent.avatar_url) else "Generating"
                        logger.info(f"{action} avatar for agent: {agent_name} (ID: {agent_id})")

                        result = await service.generate_image(
                            entity_type="agent",
                            entity_id=agent_id,
                            image_type="avatar",
                            force=force,
                        )

                        if result.get("success"):
                            if result.get("skipped"):
                                avatars_skipped += 1
                                logger.info(f"Avatar skipped for {agent_name}: {result.get('reason')}")
                            else:
                                avatars_generated += 1
                                logger.info(f"Avatar generated for {agent_name}: {result.get('image_url')}")
                        else:
                            error_msg = f"Avatar generation failed for {agent_name}: {result.get('reason', 'unknown')} - {result.get('error', '')}"
                            logger.warning(error_msg)
                            errors.append(error_msg)
                    else:
                        avatars_skipped += 1
                        logger.debug(f"Avatar already exists for {agent_name}")

                except Exception as e:
                    error_msg = f"Error generating avatar for agent {agent_name} (ID: {agent_id}): {e}"
                    logger.warning(error_msg, exc_info=True)
                    errors.append(error_msg)

            return {
                "success": True,
                "force_mode": force,
                "agents_processed": len(agents),
                "avatars_generated": avatars_generated,
                "avatars_skipped": avatars_skipped,
                "errors": errors if errors else None,
            }

        import asyncio
        return asyncio.run(_generate_all_avatars())

    except Exception as e:
        logger.error(f"Failed to generate agent avatars: {e}", exc_info=True)
        db.rollback()
        return {
            "success": False,
            "error": str(e),
            "agents_processed": 0,
            "avatars_generated": 0
        }


def seed_default_voice_settings(db: Session) -> Dict[str, Any]:
    """
    Ensure every ecosystem and agent has usable default voice settings after seed.

    Canonical storage:
    - Ecosystem: ecosystems.settings["voice_config"]["default_voice_id"]
    - Agent override: agents.settings["voice"]["voice_id"]

    Voice IDs are provider-account-specific. This seeding step resolves a real voice_id
    dynamically from the configured TTS provider after API keys and provider configs
    have been imported.

    Env: SKIP_VOICE_SEEDING=1 to skip this step.
    """
    # Check if voice seeding should be skipped
    if os.getenv("SKIP_VOICE_SEEDING", "0").strip().lower() in ("1", "true", "yes"):
        logger.info("Skipping seed_default_voice_settings (SKIP_VOICE_SEEDING=1)")
        return {"status": "skipped", "reason": "SKIP_VOICE_SEEDING=1"}

    from modules.models import Ecosystem, Agent
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import get_llm_client
    from modules.services.model_name_parser import ModelNameParser

    logger.info("=== SEEDING DEFAULT VOICE SETTINGS ===")

    ecosystems_processed = 0
    ecosystems_updated = 0
    agents_updated = 0
    voice_ids_resolved = 0
    errors: List[str] = []

    config_manager = CascadingConfigManager(db)

    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
    for eco in ecosystems:
        ecosystems_processed += 1
        try:
            eco_settings = eco.settings if isinstance(eco.settings, dict) else {}
            eco_settings = eco_settings.copy()

            # Ensure voice_config exists and is enabled by default for seeded environments.
            voice_config = eco_settings.get("voice_config")
            if not isinstance(voice_config, dict):
                voice_config = {}
            voice_config = voice_config.copy()
            voice_config.setdefault("enabled", True)
            voice_config.setdefault("sample_rate", 16000)
            voice_config.setdefault("format", "pcm_s16le")
            voice_config.setdefault("realtime_enabled", True)

            # Determine which provider to use for voice_id resolution
            merged_settings = config_manager.get_all_settings_for_ecosystem(eco.id)
            provider: Optional[str] = None
            try:
                capability_models = merged_settings.get("capability_models", {})
                audio_entry = capability_models.get("audio_generation")
                if isinstance(audio_entry, str) and audio_entry:
                    provider, _ = ModelNameParser.parse_provider_model(audio_entry)
            except Exception:
                provider = None

            provider_configs = merged_settings.get("provider_configs", {}) if isinstance(merged_settings, dict) else {}
            if not provider and isinstance(provider_configs, dict):
                if "elevenlabs" in provider_configs:
                    provider = "elevenlabs"

            # Resolve default voice_id if missing/blank or looks like a display name.
            # ElevenLabs voice IDs are 20+ characters; short strings like "Charlie" are display names.
            default_voice_id = voice_config.get("default_voice_id")
            needs_resolution = not (isinstance(default_voice_id, str) and default_voice_id.strip())

            # Also resolve if it looks like a display name (< 15 chars) rather than a provider ID
            if isinstance(default_voice_id, str) and len(default_voice_id.strip()) < 15:
                needs_resolution = True
                logger.info(f"  Voice ID '{default_voice_id}' looks like a display name, will resolve to provider ID")

            if needs_resolution:
                chosen_voice: Optional[Dict[str, Any]] = None
                voice_name_hint = default_voice_id if isinstance(default_voice_id, str) and len(default_voice_id.strip()) < 15 else None

                # Prefer provider-configured default_voice_id when present
                if isinstance(provider_configs, dict) and provider and provider in provider_configs:
                    p_cfg = provider_configs.get(provider) or {}
                    if isinstance(p_cfg, dict):
                        conn_cfg = p_cfg.get("connection_config") or {}
                        if isinstance(conn_cfg, dict):
                            cfg_voice_id = conn_cfg.get("default_voice_id")
                            # Only use if it looks like a real ID (20+ chars)
                            if isinstance(cfg_voice_id, str) and len(cfg_voice_id.strip()) >= 15:
                                chosen_voice = {"voice_id": cfg_voice_id, "name": ""}

                # Query provider for available voices to resolve display name or find a default
                if not chosen_voice and provider:
                    try:
                        client = get_llm_client(provider, merged_settings, eco.id)
                        voices = client.get_voices() if hasattr(client, "get_voices") else []
                        voices = voices or []

                        if voices:
                            # If we have a display name hint, try to match it first
                            if voice_name_hint:
                                for v in voices:
                                    try:
                                        name = (v.get("name") or "").strip()
                                        if name.lower() == voice_name_hint.lower():
                                            chosen_voice = v
                                            logger.info(f"  Resolved display name '{voice_name_hint}' to voice_id '{v.get('voice_id')}'")
                                            break
                                    except Exception:
                                        continue

                            # If no match found, prefer "Roger" or use first available
                            if not chosen_voice:
                                preferred = None
                                for v in voices:
                                    try:
                                        name = (v.get("name") or "").strip()
                                        if name.lower().startswith("roger"):
                                            preferred = v
                                            break
                                    except Exception:
                                        continue
                                chosen_voice = preferred or voices[0]
                    except Exception as e:
                        errors.append(f"ecosystem={eco.slug}: failed to fetch voices from provider '{provider}': {e}")

                if chosen_voice:
                    voice_id_val = chosen_voice.get("voice_id")
                    voice_name_val = chosen_voice.get("name")
                    if isinstance(voice_id_val, str) and voice_id_val.strip():
                        voice_config["default_voice_id"] = voice_id_val
                        if isinstance(voice_name_val, str) and voice_name_val.strip():
                            voice_config["default_voice_name"] = voice_name_val
                        voice_ids_resolved += 1

            # Write back ecosystem voice_config
            eco_settings["voice_config"] = voice_config

            # If we have a default voice_id, also seed agent-level defaults so voice works everywhere.
            seeded_voice_id = voice_config.get("default_voice_id")
            if isinstance(seeded_voice_id, str) and seeded_voice_id.strip():
                # Pull defaults for model + voice_settings from ecosystem model_config/provider config when available
                model_config = eco_settings.get("model_config") if isinstance(eco_settings.get("model_config"), dict) else {}
                audio_cfg = model_config.get("audio_generation") if isinstance(model_config.get("audio_generation"), dict) else {}
                audio_model = audio_cfg.get("model") if isinstance(audio_cfg.get("model"), str) else None

                provider_voice_settings = None
                if isinstance(provider_configs, dict):
                    eleven_cfg = provider_configs.get("elevenlabs")
                    if isinstance(eleven_cfg, dict):
                        provider_voice_settings = eleven_cfg.get("voice_settings")

                agents = db.query(Agent).filter(Agent.ecosystem_id == eco.id).all()
                for agent in agents:
                    agent_settings = agent.settings if isinstance(agent.settings, dict) else {}
                    agent_settings = agent_settings.copy()
                    agent_voice = agent_settings.get("voice")
                    if not isinstance(agent_voice, dict):
                        agent_voice = {}
                    agent_voice = agent_voice.copy()

                    changed = False
                    agent_vid = agent_voice.get("voice_id")
                    # Update if blank OR if it looks like a display name (< 15 chars)
                    needs_voice_update = not (isinstance(agent_vid, str) and agent_vid.strip())
                    if isinstance(agent_vid, str) and len(agent_vid.strip()) < 15:
                        needs_voice_update = True
                    if needs_voice_update:
                        agent_voice["voice_id"] = seeded_voice_id
                        changed = True
                    if audio_model and not (isinstance(agent_voice.get("model"), str) and agent_voice.get("model").strip()):
                        agent_voice["model"] = audio_model
                        changed = True
                    if provider_voice_settings and "voice_settings" not in agent_voice:
                        agent_voice["voice_settings"] = provider_voice_settings
                        changed = True
                    if "enabled" not in agent_voice:
                        agent_voice["enabled"] = True
                        changed = True

                    if changed:
                        agent_settings["voice"] = agent_voice
                        agent.settings = agent_settings
                        agents_updated += 1

            eco.settings = eco_settings
            ecosystems_updated += 1

        except Exception as e:
            errors.append(f"ecosystem={getattr(eco, 'slug', 'unknown')}: failed to seed voice defaults: {e}")
            continue

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        return {
            "success": False,
            "error": f"Failed to commit voice defaults: {e}",
            "ecosystems_processed": ecosystems_processed,
            "ecosystems_updated": ecosystems_updated,
            "agents_updated": agents_updated,
            "voice_ids_resolved": voice_ids_resolved,
            "errors": errors,
        }

    if errors:
        logger.warning("Voice default seeding completed with %s warning(s)", len(errors))
        for msg in errors[:10]:
            logger.warning("  %s", msg)

    return {
        "success": True,
        "ecosystems_processed": ecosystems_processed,
        "ecosystems_updated": ecosystems_updated,
        "agents_updated": agents_updated,
        "voice_ids_resolved": voice_ids_resolved,
        "errors": errors,
    }