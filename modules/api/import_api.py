# modules/api/import.py

import tempfile
from pathlib import Path
from fastapi import APIRouter, HTTPException, UploadFile, File, Depends, Header
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.import_data import import_all_data
from modules.api.auth import get_current_superuser
from modules.models import User
from modules.services.ecosystem_importer import EcosystemImporter
from modules.constants import ADMIN_ECOSYSTEM_ID

router = APIRouter(prefix="/import", tags=["import"])


def _csv_import_removed() -> HTTPException:
    return HTTPException(
        status_code=410,
        detail="CSV import has been removed. Use package/YAML seeding or ecosystem ZIP imports instead.",
    )

@router.post("/scan-and-import")
async def scan_and_import_all(
    user: User = Depends(get_current_superuser)
):
    """Seed the package/YAML import tree into the database."""
    try:
        _ = user
        results = import_all_data()
        return {
            "success": True,
            "message": "Package/YAML seed completed successfully",
            "results": results
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Import failed") from e

@router.post("/upload-csv")
async def upload_csv(
    ecosystem: str,
    data_type: str,  # "ecosystem", "users", "agents"
    file: UploadFile = File(...),
    user: User = Depends(get_current_superuser)
):
    """Legacy CSV upload endpoint removed."""
    _ = ecosystem, data_type, file, user
    raise _csv_import_removed()

@router.get("/status")
async def get_import_status(
    user: User = Depends(get_current_superuser)
):
    """Get the current package/YAML import status."""
    try:
        _ = user
        imports_dir = Path("imports")
        package_root = imports_dir / "packages" / "platform"
        if not imports_dir.exists():
            return {
                "imports_directory_exists": False,
                "package_root_exists": False,
                "csv_support": False,
            }

        return {
            "imports_directory_exists": True,
            "package_root_exists": package_root.exists(),
            "package_root": str(package_root),
            "csv_support": False,
            "supported_import_modes": ["package_yaml", "ecosystem_zip"],
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail="Status check failed") from e

@router.get("/template/{data_type}")
async def get_csv_template(
    data_type: str,
    user: User = Depends(get_current_superuser)
):
    """Legacy CSV template endpoint removed."""
    _ = data_type, user
    raise _csv_import_removed()

@router.delete("/ecosystem/{ecosystem_name}")
async def delete_ecosystem_imports(
    ecosystem_name: str,
    user: User = Depends(get_current_superuser)
):
    """Legacy CSV deletion endpoint removed."""
    _ = ecosystem_name, user
    raise _csv_import_removed()


# ============================================================================
# Ecosystem ZIP Import Endpoints (Superuser in Ecosystem 1 only)
# ============================================================================

def _verify_admin_ecosystem_superuser(
    user: User,
    x_ecosystem_id: str
) -> None:
    """
    Verify the user is a superuser accessing from ecosystem 1 (admin).
    Raises HTTPException if not authorized.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Ecosystem import requires superuser privileges"
        )
    
    try:
        ecosystem_id = int(x_ecosystem_id) if x_ecosystem_id else None
    except (ValueError, TypeError):
        ecosystem_id = None
    
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        raise HTTPException(
            status_code=403,
            detail=f"Ecosystem import is only available from the admin ecosystem (ID {ADMIN_ECOSYSTEM_ID})"
        )


@router.post("/ecosystem-zip/validate")
async def validate_ecosystem_zip(
    file: UploadFile = File(...),
    user: User = Depends(get_current_superuser),
    x_ecosystem_id: str = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db)
):
    """
    Validate an ecosystem ZIP file before import.
    
    Returns a preview of what will be imported including:
    - Ecosystem name and slug
    - Number of agents, users, jobs, documents
    - Validation errors if any
    
    Requires: Superuser in ecosystem 1 (admin)
    """
    _verify_admin_ecosystem_superuser(user, x_ecosystem_id)
    
    if not file.filename or not file.filename.endswith('.zip'):
        raise HTTPException(
            status_code=400,
            detail="File must be a ZIP archive (.zip)"
        )
    
    # Save uploaded file to temp location
    temp_file = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix='.zip') as tf:
            content = await file.read()
            tf.write(content)
            temp_file = Path(tf.name)
        
        # Validate the ZIP structure
        importer = EcosystemImporter(db)
        is_valid, errors, preview_data = importer.validate_zip_structure(temp_file)
        
        return {
            "valid": is_valid,
            "errors": errors,
            "preview": preview_data
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Validation failed"
        ) from e
    finally:
        if temp_file and temp_file.exists():
            try:
                temp_file.unlink()
            except Exception:
                pass


@router.post("/ecosystem-zip/import")
async def import_ecosystem_zip(
    file: UploadFile = File(...),
    seed_documents: bool = True,
    user: User = Depends(get_current_superuser),
    x_ecosystem_id: str = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db)
):
    """
    Import a new ecosystem from a package bundle ZIP file.
    
    Requires: Superuser in ecosystem 1 (admin)
    """
    _verify_admin_ecosystem_superuser(user, x_ecosystem_id)
    
    if not file.filename or not file.filename.endswith('.zip'):
        raise HTTPException(
            status_code=400,
            detail="File must be a ZIP archive (.zip)"
        )
    
    # Save uploaded file to temp location
    temp_file = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix='.zip') as tf:
            content = await file.read()
            tf.write(content)
            temp_file = Path(tf.name)
        
        # Import the ecosystem
        importer = EcosystemImporter(db)
        result = importer.import_ecosystem_from_zip(
            temp_file,
            seed_documents=seed_documents
        )
        
        if not result['success'] and result['errors']:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Ecosystem import failed",
                    "errors": result['errors']
                }
            )
        
        return {
            "success": result['success'],
            "ecosystem": {
                "id": result['ecosystem_id'],
                "slug": result['ecosystem_slug'],
                "name": result['ecosystem_name']
            },
            "created": {
                "agents": result['agents_created'],
                "users": result['users_created'],
                "jobs": result['jobs_created'],
                "documents": result['documents_created']
            },
            "warnings": result['warnings'],
            "errors": result['errors']
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Import failed"
        ) from e
    finally:
        if temp_file and temp_file.exists():
            try:
                temp_file.unlink()
            except Exception:
                pass


@router.get("/ecosystem-zip/template")
async def get_ecosystem_import_template(
    user: User = Depends(get_current_superuser),
    x_ecosystem_id: str = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db)
):
    """
    Get the expected structure for an ecosystem import ZIP file.
    
    Requires: Superuser in ecosystem 1 (admin)
    """
    _verify_admin_ecosystem_superuser(user, x_ecosystem_id)
    
    importer = EcosystemImporter(db)
    return importer.get_import_template_structure()


@router.get("/ecosystem-zip/example-yaml")
async def get_example_ecosystem_yaml(
    user: User = Depends(get_current_superuser),
    x_ecosystem_id: str = Header(None, alias="X-Ecosystem-ID")
):
    """
    Get example package-bundle content for ecosystem imports.
    
    Requires: Superuser in ecosystem 1 (admin)
    """
    _verify_admin_ecosystem_superuser(user, x_ecosystem_id)
    
    example_manifest = """{
  "format_version": "1.0",
  "package_id": "my-ecosystem-platform",
  "package_type": "platform",
  "display_name": "My Ecosystem Import Bundle",
  "description": "Package bundle for importing a single ecosystem.",
  "version": "1.0.0",
  "ecosystems": ["my-new-ecosystem"]
}"""

    example_ecosystem = """# packages/platform/ecosystems/my-new-ecosystem/ecosystem.yaml
name: "My New Ecosystem"
slug: "my-new-ecosystem"
description: |
  Description of what this ecosystem does and its purpose.
  Can be multiple lines.

ecosystem_prompt: |
  You are an AI agent in the My New Ecosystem workspace.
  Context about the ecosystem and how agents should behave.

logo_url: ""
website_url: "https://example.com"
contact_email: "contact@example.com"
is_active: true
primary_agent_name: "Primary Agent"

# Access Policy
access_policy:
  listed: true
  indexable: true
  featured: false
  is_system: false
  access_level: public
  access_config:
    show_agents: true
    show_activity_metrics: true
    show_creation_date: true
    show_member_count: false
    anonymize_users: false
  interaction_policy:
    default_chat_policy: rate_limited
    default_fork_policy: disabled
    allow_anonymous: true
  rate_limits:
    views_per_hour: 500
    chats_per_hour: 50

# Chunk Settings (for document processing)
default_chunk_size: 512
default_chunk_overlap: 80

# Model configuration (inherits from Admin ecosystem if not specified)
model_config: {}

settings:
  agent_checkin:
    enabled: true
    interval_hours: 24
    schedule_hour: 9
    include_tool_list: true
"""
    
    example_agent_manifest = """{
  "format_version": "1.0",
  "package_id": "primary-agent",
  "package_type": "agent",
  "display_name": "Primary Agent",
  "description": "Primary agent package for the imported ecosystem.",
  "version": "1.0.0",
  "agent_slug": "primary-agent",
  "author": "LaborForge"
}"""

    example_agent_config = """# packages/agents/primary-agent/agent.yaml
name: "Primary Agent"
slug: "primary-agent"
persona: |
  You are the primary agent for this ecosystem.
  Your role is to assist users with their questions.
instructions: |
  Be helpful, accurate, and concise.
  Use tools when appropriate.
capabilities:
  - text_generation
  - reasoning
is_platform_agent: false
enabled: true
listed: true
chat_enabled: true
"""
    
    example_users = """# User Definitions
- email: "admin@example.com"
  username: "ecosystem-admin"
  role: "admin"
  is_active: true

- email: "member@example.com"
  username: "member"
  role: "member"
  is_active: true
"""
    
    return {
        "packages/platform/manifest.json": example_manifest,
        "packages/platform/ecosystems/my-new-ecosystem/ecosystem.yaml": example_ecosystem,
        "packages/agents/primary-agent/manifest.json": example_agent_manifest,
        "packages/agents/primary-agent/agent.yaml": example_agent_config,
        "packages/platform/ecosystems/my-new-ecosystem/users.yaml": example_users
    } 