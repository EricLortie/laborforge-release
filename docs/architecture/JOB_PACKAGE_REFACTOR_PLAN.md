# Job Package Refactor Plan

## Overview

Refactor jobs from monolithic `jobs.yaml` files into standalone job packages, mirroring the agent package pattern. This enables:
- **Reusability**: Same job can be installed in multiple ecosystems
- **Portability**: Jobs can be shared via package registries
- **Independent versioning**: Jobs evolve independently of ecosystems
- **Marketplace potential**: Third-party job packages
- **Federation**: Share jobs across LaborForge instances

## Related Systems Requiring Updates

| System | Current State | Required Changes |
|--------|--------------|------------------|
| **Package Reader** | Has `JobEntry`, `JobIndex` models | Add `JobPackageManifest`, `JobPackageReader` |
| **Versioning** | Supports agent, ecosystem, skill, workflow | Add "job" to `ENTITY_MODELS` and `SNAPSHOT_FIELDS` |
| **External Registries** | Skill registries only (ClawHub, MCP) | Add job registry support (`BaseJobRegistry`) |
| **MCP Tools** | `list_scheduled_jobs`, `trigger_job` (admin) | Add job package discovery/import tools |
| **Federation** | None for jobs | Job sharing between instances |
| **Seeding** | Reads from jobs.yaml | Also discover standalone packages |

## Current State

### Job Location
```
imports/packages/platform/ecosystems/{ecosystem}/jobs.yaml
```

### Job Structure (in jobs.yaml)
```yaml
jobs:
  - slug: researcher
    display_name: "Researcher"
    description: "..."
    category: knowledge
    owner_scope: system
    visibility: system
    assignability: any_agent
    version: "2.0.0"
    is_published: true

    mcp_requirements:
      requirements:
        - selectorType: mcp_definition
          definitionName: search
          scope: ecosystem
          required: true
          permissionLevel: read

    tool_policy:
      fallback_to_all: false
      always_include: [web_search, tavily_search]
      always_exclude: []

    workflow_policy:
      categories_allowed: [research]
      always_include: []
      always_exclude: []
      fallback_to_all: false

    scheduled_tasks:
      - key: daily_research
        display_name: "Daily research"
        cadence:
          cron: "0 10 * * *"
        enabled: true
        delivery:
          mode: per_agent_task
          dedupe_window_minutes: 720
        prompt: |
          Perform research...

    seed_installs:
      - admin
      - laborforge
      - the-lofts

    seed_assignments:
      - ecosystem_slug: admin
        agent_slug: admin
      - ecosystem_slug: laborforge
        agent_slug: the-manager
```

---

## Target State

### Directory Structure
```
imports/packages/
├── jobs/                              # Standalone job packages
│   ├── researcher/
│   │   ├── manifest.json              # Job package metadata
│   │   ├── job.yaml                   # Full job configuration
│   │   └── README.md                  # Documentation
│   ├── writer/
│   │   ├── manifest.json
│   │   ├── job.yaml
│   │   └── README.md
│   ├── project-manager/
│   │   ├── manifest.json
│   │   ├── job.yaml
│   │   └── README.md
│   └── ... (60+ jobs)
│
├── platform/
│   └── ecosystems/
│       └── admin/
│           ├── jobs/                  # Jobs specific to this ecosystem only
│           │   └── index.json         # References to bundled + standalone jobs
│           └── jobs.yaml              # DEPRECATED - kept for reference only
```

### Job Package Manifest Schema

**File**: `packages/jobs/{job-slug}/manifest.json`

```json
{
  "format_version": "1.0",
  "package_id": "researcher",
  "package_type": "job",
  "display_name": "Researcher Job",
  "description": "Multi-source research capabilities for web search, knowledge synthesis, and fact-checking.",
  "version": "2.0.0",

  "job_slug": "researcher",
  "job_display_name": "Researcher",
  "job_category": "knowledge",

  "author": "LaborForge",
  "author_url": "https://laborforge.io",
  "license": "MIT",
  "created_at": "2026-02-18",

  "owner_scope": "system",
  "visibility": "system",
  "assignability": "any_agent",

  "requires": ["platform"],
  "required_mcp_servers": ["search", "memory"],
  "required_capabilities": [],

  "components": {
    "tools": 5,
    "mcp_requirements": 2,
    "scheduled_tasks": 0
  },

  "has_scheduled_tasks": false,
  "has_workflow_policy": false,

  "tags": ["job", "research", "knowledge", "web_search"],

  "homepage": null,
  "repository": "https://github.com/laborforge/laborforge"
}
```

### Job Configuration Schema

**File**: `packages/jobs/{job-slug}/job.yaml`

```yaml
# Job: Researcher
# Package: researcher
# Standalone job package

slug: researcher
display_name: "Researcher"
description: |
  Find information from any source - web, encyclopedias, databases.
  Works for business research, creative worldbuilding, academic inquiry.
category: knowledge
version: "2.0.0"

# Visibility and assignment
owner_scope: system           # system = available platform-wide
visibility: system            # system = cascades to all ecosystems
assignability: any_agent      # any_agent | system_agents_only | non_system_only
is_published: true

# MCP server requirements
mcp_requirements:
  requirements:
    - selectorType: mcp_definition
      definitionName: search
      scope: ecosystem
      required: true
      permissionLevel: read
    - selectorType: mcp_definition
      definitionName: memory
      scope: ecosystem
      required: false
      permissionLevel: write

# Tool access policy
tool_policy:
  fallback_to_all: false
  always_include:
    - web_search
    - tavily_search
    - wikipedia_search
    - save_agent_memory
    - recall_agent_memory
  always_exclude: []

# Workflow access policy (optional)
workflow_policy:
  categories_allowed:
    - research
  always_include: []
  always_exclude: []
  fallback_to_all: false

# Scheduled tasks (optional)
scheduled_tasks: []

# Default installation targets
seed_installs:
  - admin
  - laborforge
  - the-lofts

# Default agent assignments
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: admin
  - ecosystem_slug: admin
    agent_slug: orchestrator
  - ecosystem_slug: laborforge
    agent_slug: the-manager
  - ecosystem_slug: the-lofts
    agent_slug: the-host

# Tags for discovery
tags:
  - research
  - knowledge
  - web_search
```

---

## Implementation Plan

### Phase 1: Add Pydantic Models

**File**: `modules/import_package/models.py`

Add `JobPackageManifest` model:

```python
class JobPackageManifest(BaseModel):
    """
    Manifest for standalone job packages.

    Job packages bundle job definitions that can be installed
    into any ecosystem and assigned to agents.
    """
    # Required fields
    format_version: str
    package_id: str
    display_name: str
    description: str
    version: str

    package_type: Literal["job"] = "job"

    # Job metadata
    job_slug: str
    job_display_name: str
    job_category: str = "general"

    # Author metadata
    author: Optional[str] = None
    author_url: Optional[str] = None
    license: Optional[str] = None
    created_at: Optional[Union[date, str]] = None

    # Job scope
    owner_scope: Literal["ecosystem", "system"] = "system"
    visibility: Literal["ecosystem_only", "system", "public", "superuser_only"] = "system"
    assignability: Literal["any_agent", "system_agents_only", "non_system_only"] = "any_agent"

    # Dependencies
    requires: List[str] = Field(default_factory=list)
    required_mcp_servers: List[str] = Field(default_factory=list)
    required_capabilities: List[str] = Field(default_factory=list)

    # Content summary
    components: Dict[str, int] = Field(default_factory=dict)
    has_scheduled_tasks: bool = False
    has_workflow_policy: bool = False

    # Metadata
    tags: List[str] = Field(default_factory=list)
    homepage: Optional[str] = None
    repository: Optional[str] = None
```

### Phase 2: Add JobPackageReader

**File**: `modules/import_package/reader.py`

```python
class JobPackageReader:
    """
    Reads and validates standalone job packages.

    Job packages contain a single job definition that can be installed
    into any ecosystem, enabling granular job management and reuse.
    """

    MANIFEST_FILENAME = "manifest.json"
    JOB_CONFIG_FILENAME = "job.yaml"

    def __init__(self, package_path: Union[str, Path]):
        self.package_path = Path(package_path)
        self._manifest: Optional[JobPackageManifest] = None
        self._job_config: Optional[Dict[str, Any]] = None
        self._load_manifest()

    def _load_manifest(self) -> None:
        """Load and validate the job package manifest."""
        manifest_path = self.package_path / self.MANIFEST_FILENAME

        if not manifest_path.exists():
            raise PackageValidationError(f"Job package manifest not found at {manifest_path}")

        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if data.get("package_type") != "job":
            raise PackageValidationError(f"Not a job package (type: {data.get('package_type')})")

        self._manifest = JobPackageManifest(**data)

    @property
    def manifest(self) -> JobPackageManifest:
        if self._manifest is None:
            raise PackageValidationError("Manifest not loaded")
        return self._manifest

    @property
    def job_slug(self) -> str:
        return self.manifest.job_slug

    def get_job_config(self) -> Dict[str, Any]:
        """Load the full job configuration from YAML."""
        if self._job_config is not None:
            return self._job_config

        config_path = self.package_path / self.JOB_CONFIG_FILENAME

        if not config_path.exists():
            raise PackageValidationError(f"Job config not found at {config_path}")

        with open(config_path, "r", encoding="utf-8") as f:
            self._job_config = yaml.safe_load(f)

        return self._job_config

    def get_seed_installs(self) -> List[str]:
        """Get ecosystems where this job should be installed."""
        config = self.get_job_config()
        return config.get("seed_installs", [])

    def get_seed_assignments(self) -> List[Dict[str, str]]:
        """Get agent assignments for this job."""
        config = self.get_job_config()
        return config.get("seed_assignments", [])

    def get_scheduled_tasks(self) -> List[Dict[str, Any]]:
        """Get scheduled tasks for this job."""
        config = self.get_job_config()
        return config.get("scheduled_tasks", [])

    def validate(self) -> List[str]:
        """Validate the job package structure."""
        errors = []

        if self._manifest is None:
            errors.append("Package manifest is not loaded")
            return errors

        config_path = self.package_path / self.JOB_CONFIG_FILENAME
        if not config_path.exists():
            errors.append(f"Job config not found at {config_path}")

        if config_path.exists():
            try:
                config = self.get_job_config()
                required_fields = ["slug", "display_name"]
                for field in required_fields:
                    if field not in config:
                        errors.append(f"Job config missing required field: {field}")
            except Exception as e:
                errors.append(f"Failed to parse job config: {e}")

        return errors

    def is_valid(self) -> bool:
        return len(self.validate()) == 0


def find_job_packages(jobs_dir: Union[str, Path]) -> List[JobPackageReader]:
    """Find and load all valid job packages in a directory."""
    jobs_path = Path(jobs_dir)
    if not jobs_path.exists():
        return []

    readers = []
    for subdir in jobs_path.iterdir():
        if not subdir.is_dir():
            continue
        if subdir.name.startswith("_") or subdir.name.startswith("."):
            continue

        manifest_path = subdir / JobPackageReader.MANIFEST_FILENAME
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("package_type") == "job":
                    reader = JobPackageReader(subdir)
                    readers.append(reader)
            except (json.JSONDecodeError, PackageValidationError) as e:
                logger.warning(f"Skipping invalid job package at {subdir}: {e}")

    return readers
```

### Phase 3: Create Migration Script

**File**: `scripts/migrate_jobs_to_packages.py`

```python
#!/usr/bin/env python3
"""
Migrate jobs from monolithic jobs.yaml files to standalone job packages.

Usage:
    python scripts/migrate_jobs_to_packages.py

This script:
1. Reads all jobs.yaml files from ecosystem directories
2. Creates individual job packages in imports/packages/jobs/
3. Generates manifest.json and job.yaml for each job
4. Creates an index.json in each ecosystem's jobs/ directory
"""

import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List

import yaml


def slugify(text: str) -> str:
    """Convert text to URL-safe slug."""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[-\s]+', '-', text)
    return text


def extract_mcp_servers(job: Dict[str, Any]) -> List[str]:
    """Extract MCP server names from job requirements."""
    servers = []
    mcp_reqs = job.get("mcp_requirements", {}).get("requirements", [])
    for req in mcp_reqs:
        if req.get("selectorType") == "mcp_definition":
            servers.append(req.get("definitionName", ""))
    return [s for s in servers if s]


def count_tools(job: Dict[str, Any]) -> int:
    """Count tools in tool_policy."""
    policy = job.get("tool_policy", {})
    return len(policy.get("always_include", []))


def create_manifest(job: Dict[str, Any], job_slug: str) -> Dict[str, Any]:
    """Create manifest.json content for a job package."""
    return {
        "format_version": "1.0",
        "package_id": job_slug,
        "package_type": "job",
        "display_name": f"{job.get('display_name', job_slug)} Job",
        "description": job.get("description", "").strip(),
        "version": job.get("version", "1.0.0"),

        "job_slug": job_slug,
        "job_display_name": job.get("display_name", job_slug),
        "job_category": job.get("category", "general"),

        "author": "LaborForge",
        "author_url": "https://laborforge.io",
        "license": "MIT",
        "created_at": str(date.today()),

        "owner_scope": job.get("owner_scope", "system"),
        "visibility": job.get("visibility", "system"),
        "assignability": job.get("assignability", "any_agent"),

        "requires": ["platform"],
        "required_mcp_servers": extract_mcp_servers(job),
        "required_capabilities": [],

        "components": {
            "tools": count_tools(job),
            "mcp_requirements": len(job.get("mcp_requirements", {}).get("requirements", [])),
            "scheduled_tasks": len(job.get("scheduled_tasks", []))
        },

        "has_scheduled_tasks": len(job.get("scheduled_tasks", [])) > 0,
        "has_workflow_policy": "workflow_policy" in job,

        "tags": ["job", job.get("category", "general")] + job.get("tags", []),

        "homepage": None,
        "repository": "https://github.com/laborforge/laborforge"
    }


def create_job_yaml(job: Dict[str, Any]) -> Dict[str, Any]:
    """Create job.yaml content from a job definition."""
    # Copy relevant fields
    job_yaml = {
        "slug": job.get("slug"),
        "display_name": job.get("display_name"),
        "description": job.get("description"),
        "category": job.get("category", "general"),
        "version": job.get("version", "1.0.0"),

        "owner_scope": job.get("owner_scope", "system"),
        "visibility": job.get("visibility", "system"),
        "assignability": job.get("assignability", "any_agent"),
        "is_published": job.get("is_published", True),
    }

    # Copy complex fields if present
    if "mcp_requirements" in job:
        job_yaml["mcp_requirements"] = job["mcp_requirements"]

    if "tool_policy" in job:
        job_yaml["tool_policy"] = job["tool_policy"]

    if "workflow_policy" in job:
        job_yaml["workflow_policy"] = job["workflow_policy"]

    if "scheduled_tasks" in job:
        job_yaml["scheduled_tasks"] = job["scheduled_tasks"]

    # Installation targets
    job_yaml["seed_installs"] = job.get("seed_installs", [])
    job_yaml["seed_assignments"] = job.get("seed_assignments", [])

    # Tags
    if "tags" in job:
        job_yaml["tags"] = job["tags"]

    return job_yaml


def migrate_jobs():
    """Main migration function."""
    project_root = Path(__file__).parent.parent
    ecosystems_dir = project_root / "imports" / "packages" / "platform" / "ecosystems"
    jobs_packages_dir = project_root / "imports" / "packages" / "jobs"

    # Create jobs packages directory
    jobs_packages_dir.mkdir(parents=True, exist_ok=True)

    all_jobs = {}  # slug -> job config
    job_sources = {}  # slug -> source ecosystem

    # Read all jobs from all ecosystems
    for eco_dir in ecosystems_dir.iterdir():
        if not eco_dir.is_dir():
            continue

        jobs_yaml = eco_dir / "jobs.yaml"
        if not jobs_yaml.exists():
            continue

        print(f"Reading jobs from {eco_dir.name}/jobs.yaml")

        with open(jobs_yaml, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data:
            continue

        jobs_list = data.get("jobs", data if isinstance(data, list) else [])

        for job in jobs_list:
            if not isinstance(job, dict):
                continue

            slug = job.get("slug")
            if not slug:
                continue

            # Track first source ecosystem
            if slug not in job_sources:
                job_sources[slug] = eco_dir.name

            # Merge seed_installs and seed_assignments
            if slug in all_jobs:
                existing = all_jobs[slug]
                # Merge seed_installs
                existing_installs = set(existing.get("seed_installs", []))
                new_installs = set(job.get("seed_installs", []))
                existing["seed_installs"] = sorted(existing_installs | new_installs)

                # Merge seed_assignments
                existing_assignments = existing.get("seed_assignments", [])
                new_assignments = job.get("seed_assignments", [])
                # Dedupe by (ecosystem_slug, agent_slug)
                seen = {(a["ecosystem_slug"], a["agent_slug"]) for a in existing_assignments}
                for a in new_assignments:
                    key = (a["ecosystem_slug"], a["agent_slug"])
                    if key not in seen:
                        existing_assignments.append(a)
                        seen.add(key)
                existing["seed_assignments"] = existing_assignments
            else:
                all_jobs[slug] = job

    print(f"\nFound {len(all_jobs)} unique jobs")

    # Create job packages
    for slug, job in all_jobs.items():
        job_dir = jobs_packages_dir / slug
        job_dir.mkdir(exist_ok=True)

        # Create manifest.json
        manifest = create_manifest(job, slug)
        with open(job_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        # Create job.yaml
        job_yaml = create_job_yaml(job)
        with open(job_dir / "job.yaml", "w", encoding="utf-8") as f:
            yaml.dump(job_yaml, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

        # Create README.md
        readme = f"""# {job.get('display_name', slug)}

{job.get('description', 'No description.')}

## Category
{job.get('category', 'general')}

## Required MCP Servers
{', '.join(extract_mcp_servers(job)) or 'None'}

## Installation
This job is installed in: {', '.join(job.get('seed_installs', []))}

## Version
{job.get('version', '1.0.0')}
"""
        with open(job_dir / "README.md", "w", encoding="utf-8") as f:
            f.write(readme)

        print(f"  Created package: {slug}")

    print(f"\nMigration complete. Created {len(all_jobs)} job packages.")


if __name__ == "__main__":
    migrate_jobs()
```

### Phase 4: Update Seeder

**File**: `modules/seed_complete_database.py`

Add job package discovery and seeding:

```python
from modules.import_package.reader import find_job_packages, JobPackageReader

def seed_job_packages(db: Session):
    """Seed jobs from standalone job packages."""
    jobs_dir = Path(project_root) / "imports" / "packages" / "jobs"

    if not jobs_dir.exists():
        logger.info("No job packages directory found")
        return

    job_readers = find_job_packages(jobs_dir)
    logger.info(f"Found {len(job_readers)} job packages")

    for reader in job_readers:
        try:
            seed_job_from_package(db, reader)
        except Exception as e:
            logger.error(f"Failed to seed job package {reader.job_slug}: {e}")


def seed_job_from_package(db: Session, reader: JobPackageReader):
    """Seed a single job from a package."""
    config = reader.get_job_config()
    manifest = reader.manifest

    # Create or update JobTemplate
    job_template = db.query(JobTemplate).filter(
        JobTemplate.slug == manifest.job_slug
    ).first()

    if not job_template:
        job_template = JobTemplate(
            slug=manifest.job_slug,
            display_name=config.get("display_name"),
            description=config.get("description"),
            category=config.get("category", "general"),
            owner_scope=config.get("owner_scope", "system"),
            visibility=config.get("visibility", "system"),
            assignability=config.get("assignability", "any_agent"),
            is_published=config.get("is_published", True),
            mcp_requirements=config.get("mcp_requirements"),
            tool_policy=config.get("tool_policy"),
            workflow_policy=config.get("workflow_policy"),
            scheduled_tasks=config.get("scheduled_tasks"),
        )
        db.add(job_template)
        db.flush()
        logger.info(f"Created job template: {manifest.job_slug}")
    else:
        # Update existing
        job_template.display_name = config.get("display_name")
        job_template.description = config.get("description")
        # ... update other fields
        logger.info(f"Updated job template: {manifest.job_slug}")

    # Create JobRelease
    release = JobRelease(
        job_template_id=job_template.id,
        version=config.get("version", "1.0.0"),
        release_notes="Seeded from job package",
        config_snapshot=config,
    )
    db.add(release)
    db.flush()

    # Process seed_installs
    for eco_slug in reader.get_seed_installs():
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
        if not ecosystem:
            logger.warning(f"Ecosystem {eco_slug} not found for job {manifest.job_slug}")
            continue

        # Create or update JobInstall
        install = db.query(JobInstall).filter(
            JobInstall.job_template_id == job_template.id,
            JobInstall.ecosystem_id == ecosystem.id,
        ).first()

        if not install:
            install = JobInstall(
                job_template_id=job_template.id,
                ecosystem_id=ecosystem.id,
                release_id=release.id,
                is_enabled=True,
            )
            db.add(install)

    # Process seed_assignments
    for assignment in reader.get_seed_assignments():
        eco_slug = assignment.get("ecosystem_slug")
        agent_slug = assignment.get("agent_slug")

        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
        if not ecosystem:
            continue

        agent = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == ecosystem.id,
        ).first()

        if not agent:
            continue

        # Create AgentJobAssignment
        existing = db.query(AgentJobAssignment).filter(
            AgentJobAssignment.agent_id == agent.id,
            AgentJobAssignment.job_template_id == job_template.id,
        ).first()

        if not existing:
            assignment_record = AgentJobAssignment(
                agent_id=agent.id,
                job_template_id=job_template.id,
                ecosystem_id=ecosystem.id,
                assigned_by="seed",
            )
            db.add(assignment_record)

    db.commit()
```

### Phase 5: Create Ecosystem Job Index

After migration, each ecosystem can have a `jobs/index.json` that references:
1. Bundled jobs (ecosystem-specific)
2. Standalone job packages to install

**File**: `imports/packages/platform/ecosystems/admin/jobs/index.json`

```json
{
  "description": "Admin ecosystem job configuration",
  "default_visibility": "system",

  "standalone_jobs": [
    "researcher",
    "writer",
    "project-manager",
    "general-coordinator"
  ],

  "bundled_jobs": []
}
```

---

## Migration Steps

### Step 1: Run Migration Script
```bash
python scripts/migrate_jobs_to_packages.py
```

This creates:
- `imports/packages/jobs/{job-slug}/manifest.json`
- `imports/packages/jobs/{job-slug}/job.yaml`
- `imports/packages/jobs/{job-slug}/README.md`

### Step 2: Update Pydantic Models
Add `JobPackageManifest` to `modules/import_package/models.py`

### Step 3: Add JobPackageReader
Add `JobPackageReader` and `find_job_packages()` to `modules/import_package/reader.py`

### Step 4: Update Seeder
Add `seed_job_packages()` to `modules/seed_complete_database.py`

### Step 5: Test
```bash
# Re-seed database
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database

# Verify jobs exist
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import JobTemplate
db = SessionLocal()
print('Jobs:', db.query(JobTemplate).count())
db.close()
"
```

### Step 6: Archive Original jobs.yaml
Rename original files to `jobs.yaml.archived` for reference.

---

## Compatibility Notes

1. **Backward Compatibility**: The seeder should check both:
   - `imports/packages/jobs/` for standalone packages
   - `ecosystems/{slug}/jobs.yaml` for legacy bundled jobs

2. **Priority**: Standalone packages take precedence over bundled jobs with same slug

3. **Ecosystem-Specific Jobs**: Jobs that are truly ecosystem-specific (not reusable) can remain in the ecosystem's `jobs/` directory as individual YAML files

---

## Future Enhancements

1. **Job Registry API**: API endpoint to list available job packages
2. **Job Marketplace**: UI for browsing/installing job packages
3. **Version Management**: Support multiple job versions per ecosystem
4. **Job Dependencies**: Jobs can depend on other jobs
5. **Job Composition**: Compose jobs from smaller building blocks

---

## File Summary

| File | Action |
|------|--------|
| `modules/import_package/models.py` | Add `JobPackageManifest` |
| `modules/import_package/reader.py` | Add `JobPackageReader`, `find_job_packages()` |
| `modules/seed_complete_database.py` | Add `seed_job_packages()`, `seed_job_from_package()` |
| `scripts/migrate_jobs_to_packages.py` | Create (new script) |
| `imports/packages/jobs/` | Create directory with migrated packages |
| `imports/packages/platform/ecosystems/*/jobs.yaml` | Archive after migration |

---

## Related System: Versioning Integration

### Current Versioning Support
The version service (`modules/services/version_service.py`) currently supports:
- `agent`
- `ecosystem`
- `skill`
- `workflow`

### Required Changes

**File**: `modules/services/version_service.py`

```python
# Add to imports
from modules.models import JobTemplate

# Update ENTITY_MODELS
ENTITY_MODELS: Dict[str, Type] = {
    "agent": Agent,
    "ecosystem": Ecosystem,
    "skill": Skill,
    "workflow": LangGraphWorkflow,
    "job": JobTemplate,  # ADD THIS
}

# Add to SNAPSHOT_FIELDS
SNAPSHOT_FIELDS: Dict[str, List[str]] = {
    # ... existing entries ...

    "job": [
        # Identity
        "slug", "display_name", "description", "category", "version",
        # Visibility
        "owner_scope", "visibility", "assignability", "is_published",
        # Requirements
        "mcp_requirements", "tool_policy", "workflow_policy",
        # Scheduled tasks
        "scheduled_tasks",
        # Tags
        "tags",
    ],
}
```

**File**: `modules/mcp_servers/versioning/server.py`

Add job support to version tools' entity_type parameters.

---

## Related System: External Job Registry

Following the skill registry pattern (`modules/registries/`), create parallel job registry infrastructure.

### Types

**File**: `modules/registries/job_types.py`

```python
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class JobSyncPolicy(str, Enum):
    """Sync policy for imported jobs."""
    MANUAL = "manual"
    DAILY = "daily"
    ON_ACCESS = "on_access"


@dataclass
class ExternalJobMetadata:
    """Lightweight metadata for a job from an external registry."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)

    # Registry source info
    registry_slug: str = ""
    source_url: Optional[str] = None

    # Capabilities summary
    required_mcp_servers: List[str] = field(default_factory=list)
    tool_count: int = 0
    has_scheduled_tasks: bool = False

    # Popularity signals
    installs: int = 0
    stars: int = 0

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class ExternalJobContent:
    """Full content of a job from an external registry."""
    # Identity
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    version: Optional[str] = None

    # Configuration
    owner_scope: str = "system"
    visibility: str = "system"
    assignability: str = "any_agent"
    is_published: bool = True

    # Requirements
    mcp_requirements: Dict[str, Any] = field(default_factory=dict)
    tool_policy: Dict[str, Any] = field(default_factory=dict)
    workflow_policy: Dict[str, Any] = field(default_factory=dict)

    # Scheduled tasks
    scheduled_tasks: List[Dict[str, Any]] = field(default_factory=list)

    # Metadata
    author: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)

    # Registry info
    registry_slug: str = ""
    checksum: Optional[str] = None

    # Raw content
    raw_content: Optional[str] = None
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class JobRegistrySearchResult:
    """Result from searching a job registry."""
    jobs: List[ExternalJobMetadata]
    total_count: int
    offset: int = 0
    limit: int = 20
    query: str = ""
    category: Optional[str] = None
    registry_slug: str = ""
    next_cursor: Optional[str] = None

    @property
    def has_more(self) -> bool:
        if self.next_cursor:
            return True
        return self.offset + len(self.jobs) < self.total_count


@dataclass
class JobImportResult:
    """Result from importing a job from an external registry."""
    success: bool
    job_id: Optional[int] = None
    job_slug: Optional[str] = None
    error: Optional[str] = None

    registry_slug: str = ""
    source_slug: str = ""
    source_version: Optional[str] = None
    source_checksum: Optional[str] = None

    warnings: List[str] = field(default_factory=list)
```

### Base Registry Adapter

**File**: `modules/registries/job_base.py`

```python
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .job_types import (
    ExternalJobContent,
    ExternalJobMetadata,
    JobRegistrySearchResult,
    RegistryConfig,
    RegistryHealthResult,
)


class BaseJobRegistry(ABC):
    """Abstract base class for job registry adapters."""

    def __init__(self, config: RegistryConfig):
        self.config = config
        self.slug = config.slug
        self.name = config.name
        self.base_url = config.base_url.rstrip("/")
        self.api_key = config.api_key

    @property
    def adapter_type(self) -> str:
        return self.config.adapter_type

    @abstractmethod
    async def health_check(self) -> RegistryHealthResult:
        """Check registry connection health."""
        pass

    @abstractmethod
    async def search(
        self,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> JobRegistrySearchResult:
        """Search for jobs in the registry."""
        pass

    @abstractmethod
    async def get_job(self, job_slug: str) -> Optional[ExternalJobContent]:
        """Fetch full content for a specific job."""
        pass

    @abstractmethod
    async def list_categories(self) -> List[str]:
        """List available job categories."""
        pass

    def compute_checksum(self, content: ExternalJobContent) -> str:
        """Compute SHA-256 checksum for job content."""
        import hashlib
        import json

        canonical_data = {
            "slug": content.slug,
            "name": content.name,
            "description": content.description,
            "mcp_requirements": content.mcp_requirements,
            "tool_policy": content.tool_policy,
            "workflow_policy": content.workflow_policy,
            "scheduled_tasks": content.scheduled_tasks,
            "version": content.version,
        }

        canonical_json = json.dumps(canonical_data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
```

### Job Registry Service

**File**: `modules/services/external_job_service.py`

```python
class ExternalJobService:
    """Service for importing and syncing jobs from external registries."""

    def __init__(self, db: Session, ecosystem_id: int, user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    def list_registries(self) -> List[Dict[str, Any]]:
        """List available job registries."""
        # Similar to ExternalSkillService.list_registries()
        pass

    async def search_registry(
        self,
        registry_slug: str,
        query: str,
        category: Optional[str] = None,
        limit: int = 20,
    ) -> JobRegistrySearchResult:
        """Search a registry for jobs."""
        pass

    async def preview_job(
        self,
        registry_slug: str,
        job_slug: str,
    ) -> Dict[str, Any]:
        """Preview job details before import."""
        pass

    async def import_job(
        self,
        registry_slug: str,
        job_slug: str,
        install_ecosystems: Optional[List[str]] = None,
        sync_policy: str = "manual",
    ) -> JobImportResult:
        """Import a job from an external registry."""
        pass

    async def sync_job(self, job_id: int) -> Dict[str, Any]:
        """Sync an imported job with its source registry."""
        pass
```

---

## Related System: MCP Tools for Jobs

### New Jobs MCP Server

**File**: `modules/mcp_servers/jobs/server.py`

```python
class JobsServer(BaseMCPServer):
    """
    MCP Server for job management operations.

    Provides tools for:
    - Listing available job packages
    - Searching job registries
    - Importing jobs from registries
    - Managing job installations
    - Job version control
    """

    SERVER_NAME = "jobs"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Job package management and registry operations"

    @mcp_tool()
    async def list_job_packages(
        self,
        category: Optional[str] = None,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """List available job packages."""
        pass

    @mcp_tool()
    async def get_job_details(
        self,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Get detailed information about a job package."""
        pass

    @mcp_tool()
    async def list_job_registries(
        self,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """List available external job registries."""
        pass

    @mcp_tool()
    async def search_job_registry(
        self,
        registry: str,
        query: str,
        category: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Search an external registry for jobs."""
        pass

    @mcp_tool()
    async def preview_external_job(
        self,
        registry: str,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Preview a job from an external registry before importing."""
        pass

    @mcp_tool()
    async def import_job(
        self,
        registry: str,
        job_slug: str,
        install_ecosystems: Optional[List[str]] = None,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Import a job from an external registry."""
        pass

    @mcp_tool()
    async def install_job(
        self,
        job_slug: str,
        ecosystem_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Install a job package into an ecosystem."""
        pass

    @mcp_tool()
    async def uninstall_job(
        self,
        job_slug: str,
        ecosystem_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Uninstall a job from an ecosystem."""
        pass

    @mcp_tool()
    async def assign_job_to_agent(
        self,
        job_slug: str,
        agent_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Assign a job to an agent."""
        pass

    @mcp_tool()
    async def get_job_version_history(
        self,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """Get version history for a job."""
        pass
```

---

## Related System: Federation

### Job Sharing Between Instances

When jobs are modular packages, they can be shared:

1. **Export**: Package a job for sharing
2. **Publish**: Push to a job registry (ClawHub, etc.)
3. **Discover**: Search registries from other instances
4. **Import**: Pull jobs from registries

### Database Fields for External Jobs

**File**: `modules/models.py` - Add to `JobTemplate` model:

```python
# External source tracking (for imported jobs)
source_registry = Column(String(50), nullable=True)  # e.g., "clawhub"
source_slug = Column(String(100), nullable=True)     # Original slug
source_version = Column(String(20), nullable=True)   # Version at import
source_checksum = Column(String(64), nullable=True)  # SHA-256 for drift
sync_policy = Column(String(20), default="manual")   # manual, daily, on_access
last_synced_at = Column(DateTime(timezone=True), nullable=True)
```

### Job Registry Configuration

**File**: `imports/packages/platform/system/job_registries.yaml`

```yaml
# Job Registry Configuration
# Similar to skill_registries.yaml

registries:
  clawhub-jobs:
    name: "ClawHub Jobs"
    adapter_type: "clawhub"
    base_url: "https://api.clawhub.io/v1/jobs"
    description: "Community job packages from ClawHub"
    is_system: true
    rate_limit_rpm: 30
    cache_ttl_seconds: 3600

  laborforge-public:
    name: "LaborForge Public Jobs"
    adapter_type: "laborforge"
    base_url: "https://registry.laborforge.io/v1/jobs"
    description: "Official LaborForge job packages"
    is_system: true
    rate_limit_rpm: 60
    cache_ttl_seconds: 1800
```

---

## Related System: API Endpoints

### Job Package API

**File**: `modules/api/job_packages.py`

```python
router = APIRouter(prefix="/jobs/packages", tags=["job-packages"])

@router.get("/")
async def list_job_packages(
    category: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List available job packages."""
    pass

@router.get("/{slug}")
async def get_job_package(
    slug: str,
    db: Session = Depends(get_db),
):
    """Get job package details."""
    pass

@router.post("/{slug}/install")
async def install_job_package(
    slug: str,
    ecosystem_slugs: List[str],
    db: Session = Depends(get_db),
):
    """Install a job package into ecosystems."""
    pass
```

### External Job Registry API

**File**: `modules/api/external_jobs.py`

```python
router = APIRouter(prefix="/jobs/external", tags=["external-jobs"])

@router.get("/registries")
async def list_job_registries(...):
    """List available job registries."""
    pass

@router.get("/registries/{registry}/search")
async def search_job_registry(...):
    """Search a registry for jobs."""
    pass

@router.post("/registries/{registry}/import")
async def import_job_from_registry(...):
    """Import a job from a registry."""
    pass

@router.post("/{job_id}/sync")
async def sync_imported_job(...):
    """Sync an imported job with its source."""
    pass
```

---

## Complete File Summary

| File | Action | Description |
|------|--------|-------------|
| **Package System** |||
| `modules/import_package/models.py` | Add | `JobPackageManifest` model |
| `modules/import_package/reader.py` | Add | `JobPackageReader`, `find_job_packages()` |
| **Seeding** |||
| `modules/seed_complete_database.py` | Update | Add `seed_job_packages()` |
| `scripts/migrate_jobs_to_packages.py` | Create | Migration script |
| **Versioning** |||
| `modules/services/version_service.py` | Update | Add "job" to `ENTITY_MODELS` and `SNAPSHOT_FIELDS` |
| `modules/mcp_servers/versioning/server.py` | Update | Support job entity type |
| **Registries** |||
| `modules/registries/job_types.py` | Create | Job registry type definitions |
| `modules/registries/job_base.py` | Create | `BaseJobRegistry` ABC |
| `modules/registries/adapters/clawhub_jobs.py` | Create | ClawHub job adapter |
| `modules/registries/adapters/laborforge_jobs.py` | Create | LaborForge job adapter |
| **Services** |||
| `modules/services/external_job_service.py` | Create | Job import/sync service |
| **MCP** |||
| `modules/mcp_servers/jobs/server.py` | Create | Jobs MCP server |
| `modules/mcp_servers/jobs/__init__.py` | Create | Package init |
| `imports/.../mcp_server_definitions.yaml` | Update | Register jobs MCP server |
| **API** |||
| `modules/api/job_packages.py` | Create | Job package REST API |
| `modules/api/external_jobs.py` | Create | External jobs REST API |
| **Tasks** |||
| `modules/tasks/job_registry_tasks.py` | Create | Job sync Celery tasks |
| **Config** |||
| `imports/.../job_registries.yaml` | Create | Registry configuration |
| **Packages** |||
| `imports/packages/jobs/` | Create | Directory with 60+ job packages |

---

## Estimated Impact

- **Jobs to migrate**: ~60+ unique jobs across ecosystems
- **Files created**: ~180 (3 per job: manifest.json, job.yaml, README.md) + ~15 new code files
- **Code changes**: ~2000+ lines for full registry/federation support
