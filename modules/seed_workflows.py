"""
Workflow Seeding Module
Seeds system default workflows for ecosystem 1 with cascading availability.
"""

import logging
import yaml
from typing import Dict, Any, List, Tuple
from sqlalchemy.orm import Session
from modules.models import LangGraphWorkflow, Ecosystem
from slugify import slugify
from modules.utils.text_normalization import normalize_yaml_prose
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def load_system_workflow_configs() -> dict:
    """
    Load system workflow configurations from the platform package.
    """
    from modules.import_path_resolver import get_system_path

    workflows = {}

    try:
        workflows_dir = get_system_path() / "workflows"

        if workflows_dir.exists() and workflows_dir.is_dir():
            # Use recursive glob to find all workflow files in subdirectories
            workflow_files = list(workflows_dir.glob("**/*.yaml")) + list(workflows_dir.glob("**/*.yml"))

            for workflow_file in workflow_files:
                try:
                    # Show relative path from workflows dir for clarity
                    relative_path = workflow_file.relative_to(workflows_dir)
                    logger.info(f"Loading workflow from {relative_path}")
                    
                    with open(workflow_file, 'r', encoding='utf-8') as f:
                        workflow_config = yaml.safe_load(f)
                    
                    # Validate required fields
                    if not isinstance(workflow_config, dict):
                        logger.warning("Workflow %s did not parse to a dict, skipping", relative_path)
                        continue

                    if not workflow_config.get('slug'):
                        # Legacy/hand-authored configs sometimes omit slug. Derive a stable slug from filename.
                        derived = slugify(workflow_file.stem)
                        workflow_config['slug'] = derived
                        logger.warning(
                            "Workflow %s missing 'slug'; derived '%s' from filename",
                            relative_path,
                            derived,
                        )

                    if not workflow_config.get('name'):
                        # Derive a human name from slug if missing.
                        workflow_config['name'] = (workflow_config.get('slug') or workflow_file.stem).replace('-', ' ').title()
                        logger.warning(
                            "Workflow %s missing 'name'; derived '%s'",
                            relative_path,
                            workflow_config['name'],
                        )

                    if not workflow_config.get('reactflow_definition'):
                        logger.warning("Workflow %s missing 'reactflow_definition', skipping", relative_path)
                        continue
                    
                    # Use slug as key
                    slug = workflow_config['slug']
                    workflows[slug] = workflow_config
                    logger.info("Loaded workflow '%s' from %s", slug, relative_path)

                except Exception as e:
                    logger.error(f"Failed to load workflow {relative_path}: {e}")
                    continue

            logger.info(f"Found {len(workflow_files)} workflow files in {workflows_dir} (recursive)")
        else:
            logger.warning("System workflows directory not found: %s", workflows_dir)
    except Exception as e:
        logger.warning(f"Failed to load individual workflow files: {e}")
    
    if not workflows:
        logger.info("No system workflows found")
    else:
        logger.info(f"Total workflows loaded: {len(workflows)}")
    
    return workflows


def seed_system_workflows(db: Session):
    """
    Seed system default workflows for ecosystem 1.
    
    These workflows are marked as is_public=True and are available to all ecosystems
    through the cascading configuration pattern.
    """
    try:
        # Get ecosystem 1 (admin/system ecosystem)
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not system_ecosystem:
            logger.error("Ecosystem 1 not found, cannot seed system workflows")
            return {
                "seeded": 0,
                "skipped": 0,
                "total": 0,
                "error": "Ecosystem 1 not found"
            }
        
        # Load workflow configurations
        workflow_configs = load_system_workflow_configs()
        if not workflow_configs:
            logger.info("No system workflows to seed")
            return {
                "seeded": 0,
                "skipped": 0,
                "total": 0
            }
        
        logger.info(f"Seeding {len(workflow_configs)} system workflows for ecosystem 1...")
        
        seeded_count = 0
        updated_count = 0
        skipped_count = 0
        errors = []
        
        for slug, config in workflow_configs.items():
            try:
                # Check if workflow already exists
                existing_workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    LangGraphWorkflow.slug == slug
                ).first()
                
                config_version = config.get('version', 1)
                
                if existing_workflow:
                    # Update if version increased
                    if config_version > existing_workflow.version:
                        logger.info(f"Workflow '{slug}' version upgrade: v{existing_workflow.version} -> v{config_version}")
                    else:
                        logger.info(f"Workflow '{slug}' already exists at v{existing_workflow.version}, skipping")
                        skipped_count += 1
                        continue
                
                # Validate and normalize ReactFlow definition
                reactflow_def = config.get('reactflow_definition', {})
                if not reactflow_def.get('nodes') or not reactflow_def.get('edges'):
                    logger.warning(f"Workflow '{slug}' has invalid ReactFlow definition, skipping")
                    skipped_count += 1
                    errors.append(f"{slug}: Invalid ReactFlow definition")
                    continue
                
                # Normalize nodes: ensure data.type is set from node.type
                # ReactFlow custom nodes expect type in data for rendering
                normalized_nodes = []
                for node in reactflow_def.get('nodes', []):
                    normalized_node = node.copy()
                    if 'data' in normalized_node:
                        # Ensure data.type matches node.type for frontend compatibility
                        normalized_node['data'] = {**normalized_node['data'], 'type': normalized_node.get('type')}
                    normalized_nodes.append(normalized_node)
                
                reactflow_def['nodes'] = normalized_nodes

                # Validate the workflow definition against the runtime compiler so we don't seed "pretty YAML"
                # that cannot execute (unknown node types, invalid graphs, etc.).
                # Also generate the langgraph_definition (workflow metadata) for consistency with API-created workflows.
                langgraph_definition = {}
                try:
                    from modules.workflows.compiler import WorkflowCompiler
                    compiler = WorkflowCompiler(reactflow_def, user_role="superuser")
                    validation_errors = compiler.validate()
                    if validation_errors:
                        logger.warning(
                            "Workflow '%s' failed compiler validation; skipping seed. Errors: %s",
                            slug,
                            validation_errors,
                        )
                        skipped_count += 1
                        errors.append(f"{slug}: Compiler validation failed: {validation_errors}")
                        continue

                    # Generate langgraph_definition (workflow metadata) from the compiler
                    # This matches what the API does when creating/updating workflows
                    langgraph_definition = compiler.get_workflow_info()
                    logger.debug("Generated langgraph_definition for '%s': %s nodes", slug, langgraph_definition.get('node_count', 0))

                except Exception as e:
                    # Never block seeding due to validator issues; log and proceed.
                    logger.warning("Workflow '%s' compiler validation threw; seeding anyway. Error: %s", slug, e)
                
                # Convergence: net-new + update writes route through
                # WorkflowService so a row seeded here is bit-identical
                # to one created via the REST API or future MCP write
                # tools. The seeder retains version-gating + ReactFlow
                # normalization + the explicit `version` write (the
                # service treats `version` as a managed field and won't
                # overwrite it from the updates blob).
                # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                from modules.services.entity_management import WorkflowService

                cb_cfg = config.get('circuit_breaker') if isinstance(config.get('circuit_breaker'), dict) else {}
                seeder_fields = {
                    "is_active": config.get('is_active', True),
                    "is_public": config.get('is_public', True),
                    "is_system": True,
                    "schedule_cron": config.get('schedule_cron'),
                    "timeout_seconds": config.get('timeout_seconds', 3600),
                    "max_retries": config.get('max_retries', 3),
                    "workflow_category": config.get('workflow_category', 'standard'),
                    "conversation_integration": config.get('conversation_integration', False),
                    "participant_config": config.get('participant_config'),
                    "can_be_called_as_subworkflow": config.get('can_be_called_as_subworkflow', False),
                    "input_schema": config.get('input_schema'),
                    "output_schema": config.get('output_schema'),
                    # Circuit breaker: default opt-IN, not opt-out. Previously
                    # all 15 system workflows shipped with the breaker
                    # disabled -- the conversation-analysis cascade (92
                    # failures, 182h of burned compute) would have been cut
                    # off at 5 failures if this had been True. Yaml can
                    # still override with
                    # circuit_breaker: {enabled: false, max_failures: N, reset_seconds: N}.
                    "circuit_breaker_enabled": bool(cb_cfg.get('enabled', True)),
                    "circuit_breaker_max_failures": int(cb_cfg.get('max_failures', 5)),
                    "circuit_breaker_reset_seconds": int(cb_cfg.get('reset_seconds', 300)),
                }
                workflow_service = WorkflowService(
                    db,
                    auto_commit=False,
                    skip_versioning=True,
                    skip_lifecycle_hooks=True,
                )

                if existing_workflow:
                    update_result = workflow_service.update(
                        workflow_id=existing_workflow.id,
                        updates={
                            "name": config.get('name', slug),
                            "description": normalize_yaml_prose(config.get('description', '')),
                            "reactflow_definition": reactflow_def,
                            "langgraph_definition": langgraph_definition or config.get('langgraph_definition', {}),
                            **seeder_fields,
                        },
                        bump_version=False,
                        allow_system=True,
                    )
                    if not update_result.success:
                        raise RuntimeError(
                            f"WorkflowService.update failed for {slug}: {update_result.error}"
                        )
                    # `version` is in the service's IGNORE_FIELDS so it
                    # didn't propagate from the updates blob. Set it
                    # explicitly to the YAML-declared version.
                    existing_workflow.version = config_version
                    updated_count += 1
                    logger.info(f"Updated system workflow: {slug} v{config_version}")
                else:
                    create_result = workflow_service.create(
                        ecosystem_id=ADMIN_ECOSYSTEM_ID,
                        name=config.get('name', slug),
                        slug=slug,
                        description=normalize_yaml_prose(config.get('description', '')),
                        reactflow_definition=reactflow_def,
                        langgraph_definition=langgraph_definition or config.get('langgraph_definition', {}),
                        fields=seeder_fields,
                    )
                    if not create_result.success or create_result.entity is None:
                        raise RuntimeError(
                            f"WorkflowService.create failed for {slug}: {create_result.error}"
                        )
                    workflow = create_result.entity
                    workflow.version = config_version
                    seeded_count += 1
                    logger.info(f"Created system workflow: {slug} v{config_version}")


            except Exception as e:
                logger.error(f"Error seeding workflow '{slug}': {e}")
                errors.append(f"{slug}: {str(e)}")
                continue
        
        # Commit all workflows
        try:
            db.commit()
            logger.info(f"System workflow seeding complete: {seeded_count} created, {updated_count} updated, {skipped_count} skipped")
        except Exception as e:
            logger.error(f"Error committing workflows: {e}")
            db.rollback()
            return {
                "seeded": 0,
                "updated": 0,
                "skipped": skipped_count,
                "total": len(workflow_configs),
                "error": f"Commit failed: {str(e)}",
                "errors": errors
            }
        
        result = {
            "seeded": seeded_count,
            "updated": updated_count,
            "skipped": skipped_count,
            "total": len(workflow_configs)
        }
        
        if errors:
            result["errors"] = errors
        
        return result
        
    except Exception as e:
        logger.error(f"Error during system workflow seeding: {e}")
        db.rollback()
        return {
            "seeded": 0,
            "skipped": 0,
            "total": 0,
            "error": str(e)
        }


def repair_workflow_definitions(db: Session) -> Dict[str, Any]:
    """
    Repair workflows with empty or missing langgraph_definition.

    This function finds all workflows where langgraph_definition is empty ({})
    or None, validates their ReactFlow definition, and generates the proper
    langgraph_definition (workflow metadata) using the compiler.

    Workflows that fail validation are deactivated to prevent execution failures.

    Args:
        db: Database session

    Returns:
        Dict with repair statistics
    """
    from modules.workflows.compiler import WorkflowCompiler

    repaired_count = 0
    deactivated_count = 0
    skipped_count = 0
    errors = []

    try:
        # Get all workflows
        workflows = db.query(LangGraphWorkflow).all()

        for workflow in workflows:
            # Check if langgraph_definition is empty or None
            if workflow.langgraph_definition and workflow.langgraph_definition != {}:
                skipped_count += 1
                continue

            # Check if ReactFlow definition exists
            reactflow_def = workflow.reactflow_definition
            if not reactflow_def or not isinstance(reactflow_def, dict):
                logger.warning(
                    "Workflow '%s' (id=%s) has no ReactFlow definition; deactivating",
                    workflow.name, workflow.id
                )
                workflow.is_active = False
                deactivated_count += 1
                errors.append(f"{workflow.slug}: No ReactFlow definition")
                continue

            nodes = reactflow_def.get('nodes', [])
            if not nodes:
                logger.warning(
                    "Workflow '%s' (id=%s) has empty ReactFlow definition (no nodes); deactivating",
                    workflow.name, workflow.id
                )
                workflow.is_active = False
                deactivated_count += 1
                errors.append(f"{workflow.slug}: Empty ReactFlow definition")
                continue

            # Attempt to validate and generate langgraph_definition
            try:
                compiler = WorkflowCompiler(reactflow_def, user_role="superuser")
                validation_errors = compiler.validate()

                if validation_errors:
                    logger.warning(
                        "Workflow '%s' (id=%s) failed validation; deactivating. Errors: %s",
                        workflow.name, workflow.id, validation_errors
                    )
                    workflow.is_active = False
                    deactivated_count += 1
                    errors.append(f"{workflow.slug}: Validation failed: {validation_errors}")
                    continue

                # Generate langgraph_definition
                workflow.langgraph_definition = compiler.get_workflow_info()
                repaired_count += 1
                logger.info(
                    "Repaired workflow '%s' (id=%s): %s nodes",
                    workflow.name, workflow.id, workflow.langgraph_definition.get('node_count', 0)
                )

            except Exception as e:
                logger.warning(
                    "Workflow '%s' (id=%s) failed compilation; deactivating. Error: %s",
                    workflow.name, workflow.id, e
                )
                workflow.is_active = False
                deactivated_count += 1
                errors.append(f"{workflow.slug}: Compilation failed: {e}")
                continue

        db.commit()
        logger.info(
            "Workflow repair complete: %s repaired, %s deactivated, %s skipped",
            repaired_count, deactivated_count, skipped_count
        )

        result = {
            "repaired": repaired_count,
            "deactivated": deactivated_count,
            "skipped": skipped_count,
            "total": len(workflows)
        }

        if errors:
            result["errors"] = errors

        return result

    except Exception as e:
        logger.error(f"Error during workflow repair: {e}")
        db.rollback()
        return {
            "repaired": 0,
            "deactivated": 0,
            "skipped": 0,
            "total": 0,
            "error": str(e)
        }


# =============================================================================
# Ecosystem-scoped workflows
# =============================================================================
# Tenant ecosystems can author their own workflows under
#   imports/packages/platform/ecosystems/<tenant-slug>/workflows/*.yaml
# These get seeded under the tenant's ecosystem_id (not admin) and default
# to is_system=False / is_public=False. They are NOT visible to other
# tenants. The system workflows in imports/packages/platform/system/
# remain the cascading platform-wide set; this function adds tenant-owned
# ones on top.

def _load_ecosystem_workflow_configs() -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Walk all packaged ecosystems and return tenant workflows keyed by
    (ecosystem_slug, workflow_slug)."""
    from modules.import_path_resolver import get_packages_dir

    ecosystems_dir = get_packages_dir() / "platform" / "ecosystems"
    if not ecosystems_dir.exists():
        return {}

    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for eco_dir in sorted(ecosystems_dir.iterdir()):
        if not eco_dir.is_dir():
            continue
        wf_dir = eco_dir / "workflows"
        if not wf_dir.exists() or not wf_dir.is_dir():
            continue

        wf_files = list(wf_dir.glob("**/*.yaml")) + list(wf_dir.glob("**/*.yml"))
        for wf_file in wf_files:
            try:
                with open(wf_file, "r", encoding="utf-8") as f:
                    cfg = yaml.safe_load(f) or {}
                if not isinstance(cfg, dict):
                    continue
                slug = cfg.get("slug") or slugify(wf_file.stem)
                if not cfg.get("reactflow_definition"):
                    logger.warning(
                        "Tenant workflow %s missing reactflow_definition; skipping",
                        wf_file,
                    )
                    continue
                cfg["slug"] = slug
                out[(eco_dir.name, slug)] = cfg
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to load tenant workflow %s: %s", wf_file, e)

    return out


def seed_ecosystem_workflows(db: Session) -> Dict[str, Any]:
    """Seed tenant-owned workflows under their respective ecosystem_ids.

    Mirrors the system seeder's upsert behaviour (version-gated update,
    compiler validation) but resolves ecosystem_id from the package path
    rather than hard-coding admin. Tenant workflows default to
    is_system=False and is_public=False unless the YAML overrides.
    """
    from modules.workflows.compiler import WorkflowCompiler

    configs = _load_ecosystem_workflow_configs()
    if not configs:
        logger.info("No ecosystem-scoped workflows found")
        return {"seeded": 0, "updated": 0, "skipped": 0, "total": 0}

    seeded_count = 0
    updated_count = 0
    skipped_count = 0
    errors: List[str] = []

    for (eco_slug, slug), cfg in configs.items():
        try:
            eco = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
            if eco is None:
                logger.warning(
                    "Ecosystem '%s' not in DB yet; skipping tenant workflow '%s'",
                    eco_slug,
                    slug,
                )
                skipped_count += 1
                continue

            existing = (
                db.query(LangGraphWorkflow)
                .filter(
                    LangGraphWorkflow.ecosystem_id == eco.id,
                    LangGraphWorkflow.slug == slug,
                )
                .first()
            )

            cfg_version = cfg.get("version", 1)
            if existing and cfg_version <= existing.version:
                skipped_count += 1
                continue

            reactflow_def = cfg.get("reactflow_definition", {})
            if not reactflow_def.get("nodes") or not reactflow_def.get("edges"):
                logger.warning(
                    "Tenant workflow %s/%s has invalid reactflow_definition; skipping",
                    eco_slug,
                    slug,
                )
                skipped_count += 1
                continue

            normalized_nodes = []
            for node in reactflow_def.get("nodes", []):
                normalized = node.copy()
                if "data" in normalized:
                    normalized["data"] = {**normalized["data"], "type": normalized.get("type")}
                normalized_nodes.append(normalized)
            reactflow_def["nodes"] = normalized_nodes

            langgraph_definition: Dict[str, Any] = {}
            try:
                compiler = WorkflowCompiler(reactflow_def, user_role="superuser")
                v_errors = compiler.validate()
                if v_errors:
                    logger.warning(
                        "Tenant workflow %s/%s failed compiler validation: %s",
                        eco_slug,
                        slug,
                        v_errors,
                    )
                    skipped_count += 1
                    errors.append("%s/%s: %s" % (eco_slug, slug, v_errors))
                    continue
                langgraph_definition = compiler.get_workflow_info()
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "Tenant workflow %s/%s compiler check threw; seeding anyway: %s",
                    eco_slug,
                    slug,
                    e,
                )

            cb_cfg = cfg.get("circuit_breaker") if isinstance(cfg.get("circuit_breaker"), dict) else {}

            # Convergence: tenant workflow writes route through
            # WorkflowService just like the system path. The version
            # gating + reactflow normalization stay above; the row
            # write goes through the service.
            from modules.services.entity_management import WorkflowService

            tenant_fields = {
                "is_active": cfg.get("is_active", True),
                "is_public": cfg.get("is_public", False),
                "is_system": cfg.get("is_system", False),
                "schedule_cron": cfg.get("schedule_cron"),
                "timeout_seconds": cfg.get("timeout_seconds", 3600),
                "max_retries": cfg.get("max_retries", 3),
                "workflow_category": cfg.get("workflow_category", "standard"),
                "conversation_integration": cfg.get("conversation_integration", False),
                "participant_config": cfg.get("participant_config"),
                "can_be_called_as_subworkflow": cfg.get("can_be_called_as_subworkflow", False),
                "input_schema": cfg.get("input_schema"),
                "output_schema": cfg.get("output_schema"),
                "circuit_breaker_enabled": bool(cb_cfg.get("enabled", True)),
                "circuit_breaker_max_failures": int(cb_cfg.get("max_failures", 5)),
                "circuit_breaker_reset_seconds": int(cb_cfg.get("reset_seconds", 300)),
            }
            workflow_service = WorkflowService(
                db,
                auto_commit=False,
                skip_versioning=True,
                skip_lifecycle_hooks=True,
            )

            if existing:
                update_result = workflow_service.update(
                    workflow_id=existing.id,
                    updates={
                        "name": cfg.get("name", slug),
                        "description": normalize_yaml_prose(cfg.get("description", "")),
                        "reactflow_definition": reactflow_def,
                        "langgraph_definition": langgraph_definition or cfg.get("langgraph_definition", {}),
                        **tenant_fields,
                    },
                    bump_version=False,
                    allow_system=True,
                )
                if not update_result.success:
                    raise RuntimeError(
                        "WorkflowService.update failed for %s/%s: %s"
                        % (eco_slug, slug, update_result.error)
                    )
                # `version` is in IGNORE_FIELDS; set it explicitly to
                # the YAML-declared version.
                existing.version = cfg_version
                updated_count += 1
                logger.info("Updated tenant workflow %s/%s v%s", eco_slug, slug, cfg_version)
            else:
                create_result = workflow_service.create(
                    ecosystem_id=eco.id,
                    name=cfg.get("name", slug),
                    slug=slug,
                    description=normalize_yaml_prose(cfg.get("description", "")),
                    reactflow_definition=reactflow_def,
                    langgraph_definition=langgraph_definition or cfg.get("langgraph_definition", {}),
                    fields=tenant_fields,
                )
                if not create_result.success or create_result.entity is None:
                    raise RuntimeError(
                        "WorkflowService.create failed for %s/%s: %s"
                        % (eco_slug, slug, create_result.error)
                    )
                workflow = create_result.entity
                workflow.version = cfg_version
                seeded_count += 1
                logger.info("Created tenant workflow %s/%s v%s", eco_slug, slug, cfg_version)

        except Exception as e:  # noqa: BLE001
            logger.error("Error seeding tenant workflow %s/%s: %s", eco_slug, slug, e)
            errors.append("%s/%s: %s" % (eco_slug, slug, e))
            continue

    try:
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.error("Error committing tenant workflows: %s", e)
        db.rollback()
        return {
            "seeded": 0,
            "updated": 0,
            "skipped": skipped_count,
            "total": len(configs),
            "error": "Commit failed: %s" % e,
            "errors": errors,
        }

    result = {
        "seeded": seeded_count,
        "updated": updated_count,
        "skipped": skipped_count,
        "total": len(configs),
    }
    if errors:
        result["errors"] = errors
    return result
