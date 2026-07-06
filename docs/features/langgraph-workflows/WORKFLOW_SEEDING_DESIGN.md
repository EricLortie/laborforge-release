# LangGraph Workflow Seeding Design

## Overview

This document defines how **system default workflows** are seeded into the database, following the same cascading configuration pattern used by vector providers, file storage providers, and other system resources. Workflows created for ecosystem 1 (admin) can be made available to all ecosystems through the `is_public` flag.

## Current State Analysis

### Existing Infrastructure

#### 1. **Workflow Database Schema** (Already Exists)
```python
class LangGraphWorkflow(Base):
    __tablename__ = "langgraph_workflows"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    
    # Workflow definitions
    reactflow_definition = Column(JSON, nullable=False)
    langgraph_definition = Column(JSON, nullable=False)
    
    # Execution configuration
    is_active = Column(Boolean, default=True, nullable=False)
    schedule_cron = Column(String(100), nullable=True)
    timeout_seconds = Column(Integer, default=3600, nullable=False)
    max_retries = Column(Integer, default=3, nullable=False)
    
    # Metadata
    version = Column(Integer, default=1, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    last_executed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_count = Column(Integer, default=0, nullable=False)
```

#### 2. **Seeding Infrastructure** (Exists)
- **Location**: `imports/system/` for system-wide configs
- **Location**: `imports/ecosystems/{ecosystem_slug}/` for ecosystem-specific data
- **Format**: YAML files (e.g., `vector_providers.yaml`, `file_storage_providers.yaml`)
- **Loader**: `modules/yaml_seeder.py` - `YAMLSeeder` class
- **Orchestrator**: `scripts/reset/seed_manager.py` - `SeedManager` class

#### 3. **Cascading Pattern** (Established)
Vector providers use this pattern:
```python
provider = EcosystemVectorProvider(
    ecosystem_id=ecosystem.id,
    provider_name=provider_name,
    is_active=config.get('is_active', True),
    is_default=config.get('is_default', False),
    is_public=config.get('is_public', False) if ecosystem.id == 1 else False,
    # ... other fields
)
```

**Key Pattern**: 
- `is_public=True` only for ecosystem 1 resources
- Other ecosystems can access public resources from ecosystem 1
- Each ecosystem can override with their own instances

---

## Required Changes

### 1. **Database Schema Update**

**Add `is_public` field to `LangGraphWorkflow` model:**

```python
# In modules/models.py - LangGraphWorkflow class
class LangGraphWorkflow(Base):
    # ... existing fields ...
    
    # NEW: Cascading configuration field
    is_public = Column(Boolean, default=False, nullable=False, index=True)
    # If True and ecosystem_id=1, this workflow is available to all ecosystems
```

**Migration Update:**

```python
# In alembic/versions/967bb658e90d_create_complete_database.py
# Add to langgraph_workflows table creation:

op.create_table('langgraph_workflows',
    # ... existing columns ...
    sa.Column('is_public', sa.Boolean(), nullable=False, server_default='false'),
    # ... rest of table definition ...
)

# Add index for public workflow queries
op.create_index(
    'ix_langgraph_workflows_public', 
    'langgraph_workflows', 
    ['ecosystem_id', 'is_public'], 
    unique=False
)
```

---

### 2. **YAML File Structure**

**Location**: `imports/system/workflows.yaml`

**Format**:
```yaml
# System Default Workflows
# These workflows are created for ecosystem 1 and made available to all ecosystems

workflows:
  document-processing-pipeline:
    name: "Document Processing Pipeline"
    slug: "document-processing-pipeline"
    description: "Zero-config document processing: read file, chunk, embed, and store in vector DB using default providers"
    is_active: true
    is_public: true  # Available to all ecosystems
    schedule_cron: null  # Manual trigger only
    timeout_seconds: 3600
    max_retries: 3
    version: 1
    tags:
      - "document-processing"
      - "vectorization"
      - "automation"
    reactflow_definition:
      nodes:
        - id: "trigger_1"
          type: "manual_trigger"
          position: {x: 100, y: 100}
          data:
            label: "Manual Trigger"
            config:
              input_schema:
                file_path: "string"
                collection_name: "string"
        - id: "process_1"
          type: "document_process"
          position: {x: 300, y: 100}
          data:
            label: "Process Document"
            config:
              file_path: "{{state.file_path}}"
              collection_name: "{{state.collection_name}}"
              chunking_strategy: "smart"
              chunk_size: 1000
              chunk_overlap: 200
              output_key: "processing_result"
        - id: "log_1"
          type: "log"
          position: {x: 500, y: 100}
          data:
            label: "Log Result"
            config:
              message: "Document processed: {{state.processing_result}}"
              level: "info"
      edges:
        - id: "e1"
          source: "trigger_1"
          target: "process_1"
        - id: "e2"
          source: "process_1"
          target: "log_1"
    langgraph_definition:
      # This is auto-generated by the compiler, but we can store a minimal version
      entry_point: "trigger_1"
      nodes:
        - "trigger_1"
        - "process_1"
        - "log_1"
      edges:
        - ["trigger_1", "process_1"]
        - ["process_1", "log_1"]

  rag-search-pipeline:
    name: "RAG Search Pipeline"
    slug: "rag-search-pipeline"
    description: "Zero-config RAG: vector search + agent response using default providers"
    is_active: true
    is_public: true
    schedule_cron: null
    timeout_seconds: 600
    max_retries: 3
    version: 1
    tags:
      - "rag"
      - "search"
      - "agent"
    reactflow_definition:
      nodes:
        - id: "trigger_1"
          type: "manual_trigger"
          position: {x: 100, y: 100}
          data:
            label: "Manual Trigger"
            config:
              input_schema:
                query: "string"
                collection_name: "string"
                agent_id: "integer"
        - id: "search_1"
          type: "vector_search"
          position: {x: 300, y: 100}
          data:
            label: "Vector Search"
            config:
              query_text: "{{state.query}}"
              collection_name: "{{state.collection_name}}"
              top_k: 5
              output_key: "search_results"
        - id: "agent_1"
          type: "agent_call"
          position: {x: 500, y: 100}
          data:
            label: "Agent Response"
            config:
              agent_id: "{{state.agent_id}}"
              message: "Based on this context: {{state.search_results}}\n\nAnswer: {{state.query}}"
              output_key: "agent_response"
        - id: "log_1"
          type: "log"
          position: {x: 700, y: 100}
          data:
            label: "Log Response"
            config:
              message: "Agent response: {{state.agent_response}}"
              level: "info"
      edges:
        - id: "e1"
          source: "trigger_1"
          target: "search_1"
        - id: "e2"
          source: "search_1"
          target: "agent_1"
        - id: "e3"
          source: "agent_1"
          target: "log_1"
    langgraph_definition:
      entry_point: "trigger_1"
      nodes: ["trigger_1", "search_1", "agent_1", "log_1"]
      edges:
        - ["trigger_1", "search_1"]
        - ["search_1", "agent_1"]
        - ["agent_1", "log_1"]

  research-pipeline:
    name: "Multi-Agent Research Pipeline"
    slug: "research-pipeline"
    description: "Multi-agent research workflow with web search, analysis, and report generation"
    is_active: true
    is_public: true
    schedule_cron: null
    timeout_seconds: 1800
    max_retries: 3
    version: 1
    tags:
      - "research"
      - "multi-agent"
      - "web-search"
    reactflow_definition:
      nodes:
        - id: "trigger_1"
          type: "manual_trigger"
          position: {x: 100, y: 100}
          data:
            label: "Manual Trigger"
            config:
              input_schema:
                research_topic: "string"
                researcher_agent_id: "integer"
                analyst_agent_id: "integer"
                writer_agent_id: "integer"
        - id: "researcher_1"
          type: "agent_call"
          position: {x: 300, y: 100}
          data:
            label: "Research Agent"
            config:
              agent_id: "{{state.researcher_agent_id}}"
              message: "Research this topic and gather key information: {{state.research_topic}}"
              output_key: "research_findings"
        - id: "analyst_1"
          type: "agent_call"
          position: {x: 500, y: 100}
          data:
            label: "Analysis Agent"
            config:
              agent_id: "{{state.analyst_agent_id}}"
              message: "Analyze these research findings: {{state.research_findings}}"
              output_key: "analysis"
        - id: "writer_1"
          type: "agent_call"
          position: {x: 700, y: 100}
          data:
            label: "Writer Agent"
            config:
              agent_id: "{{state.writer_agent_id}}"
              message: "Write a comprehensive report based on this analysis: {{state.analysis}}"
              output_key: "final_report"
        - id: "log_1"
          type: "log"
          position: {x: 900, y: 100}
          data:
            label: "Log Report"
            config:
              message: "Research complete: {{state.final_report}}"
              level: "info"
      edges:
        - id: "e1"
          source: "trigger_1"
          target: "researcher_1"
        - id: "e2"
          source: "researcher_1"
          target: "analyst_1"
        - id: "e3"
          source: "analyst_1"
          target: "writer_1"
        - id: "e4"
          source: "writer_1"
          target: "log_1"
    langgraph_definition:
      entry_point: "trigger_1"
      nodes: ["trigger_1", "researcher_1", "analyst_1", "writer_1", "log_1"]
      edges:
        - ["trigger_1", "researcher_1"]
        - ["researcher_1", "analyst_1"]
        - ["analyst_1", "writer_1"]
        - ["writer_1", "log_1"]

  multi-provider-workflow:
    name: "Multi-Provider Advanced Workflow"
    slug: "multi-provider-workflow"
    description: "Advanced workflow demonstrating explicit provider overrides for file storage and vector DB"
    is_active: true
    is_public: true
    schedule_cron: null
    timeout_seconds: 3600
    max_retries: 3
    version: 1
    tags:
      - "advanced"
      - "multi-provider"
      - "demonstration"
    reactflow_definition:
      nodes:
        - id: "trigger_1"
          type: "manual_trigger"
          position: {x: 100, y: 100}
          data:
            label: "Manual Trigger"
            config:
              input_schema:
                source_file: "string"
                target_file: "string"
        - id: "read_1"
          type: "file_read"
          position: {x: 300, y: 100}
          data:
            label: "Read from Local"
            config:
              file_path: "{{state.source_file}}"
              provider_override: "local"
              output_key: "file_content"
        - id: "write_1"
          type: "file_write"
          position: {x: 500, y: 100}
          data:
            label: "Write to S3"
            config:
              file_path: "{{state.target_file}}"
              content: "{{state.file_content}}"
              provider_override: "s3"
              output_key: "s3_file_info"
        - id: "upsert_1"
          type: "vector_upsert"
          position: {x: 700, y: 100}
          data:
            label: "Upsert to Qdrant"
            config:
              documents_key: "file_content"
              provider_override: "qdrant"
              collection_name: "advanced_demo"
              output_key: "upsert_result"
        - id: "log_1"
          type: "log"
          position: {x: 900, y: 100}
          data:
            label: "Log Result"
            config:
              message: "Multi-provider workflow complete: {{state.upsert_result}}"
              level: "info"
      edges:
        - id: "e1"
          source: "trigger_1"
          target: "read_1"
        - id: "e2"
          source: "read_1"
          target: "write_1"
        - id: "e3"
          source: "write_1"
          target: "upsert_1"
        - id: "e4"
          source: "upsert_1"
          target: "log_1"
    langgraph_definition:
      entry_point: "trigger_1"
      nodes: ["trigger_1", "read_1", "write_1", "upsert_1", "log_1"]
      edges:
        - ["trigger_1", "read_1"]
        - ["read_1", "write_1"]
        - ["write_1", "upsert_1"]
        - ["upsert_1", "log_1"]
```

---

### 3. **Seeding Module**

**New File**: `modules/seed_workflows.py`

```python
"""
Workflow Seeding Module
Seeds system default workflows for ecosystem 1 with cascading availability.
"""

import logging
import yaml
from pathlib import Path
from datetime import datetime
from sqlalchemy.orm import Session
from modules.models import LangGraphWorkflow, Ecosystem
from modules.workflows.compiler import WorkflowCompiler

logger = logging.getLogger(__name__)


def load_system_workflow_configs() -> dict:
    """Load system workflow configurations from YAML file."""
    try:
        project_root = Path(__file__).parent.parent
        config_path = project_root / "imports" / "system" / "workflows.yaml"
        
        if not config_path.exists():
            logger.info("System workflow config not found, skipping workflow seeding")
            return {}
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded system workflow config with {len(config.get('workflows', {}))} workflows")
        return config.get('workflows', {})
        
    except Exception as e:
        logger.warning(f"Failed to load system workflow config: {e}")
        return {}


def seed_system_workflows(db: Session):
    """
    Seed system default workflows for ecosystem 1.
    
    These workflows are marked as is_public=True and are available to all ecosystems
    through the cascading configuration pattern.
    """
    try:
        # Get ecosystem 1 (admin/system ecosystem)
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not system_ecosystem:
            logger.error("Ecosystem 1 not found, cannot seed system workflows")
            return
        
        # Load workflow configurations
        workflow_configs = load_system_workflow_configs()
        if not workflow_configs:
            logger.info("No system workflows to seed")
            return
        
        logger.info(f"Seeding {len(workflow_configs)} system workflows for ecosystem 1...")
        
        seeded_count = 0
        skipped_count = 0
        
        for slug, config in workflow_configs.items():
            try:
                # Check if workflow already exists
                existing_workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.ecosystem_id == 1,
                    LangGraphWorkflow.slug == slug
                ).first()
                
                if existing_workflow:
                    logger.info(f"Workflow '{slug}' already exists for ecosystem 1, skipping")
                    skipped_count += 1
                    continue
                
                # Validate ReactFlow definition
                reactflow_def = config.get('reactflow_definition', {})
                if not reactflow_def.get('nodes') or not reactflow_def.get('edges'):
                    logger.warning(f"Workflow '{slug}' has invalid ReactFlow definition, skipping")
                    skipped_count += 1
                    continue
                
                # Create workflow
                workflow = LangGraphWorkflow(
                    ecosystem_id=1,
                    name=config.get('name', slug),
                    slug=slug,
                    description=config.get('description', ''),
                    reactflow_definition=reactflow_def,
                    langgraph_definition=config.get('langgraph_definition', {}),
                    is_active=config.get('is_active', True),
                    is_public=config.get('is_public', True),  # System workflows are public
                    schedule_cron=config.get('schedule_cron'),
                    timeout_seconds=config.get('timeout_seconds', 3600),
                    max_retries=config.get('max_retries', 3),
                    version=config.get('version', 1),
                    created_by_user_id=None  # System-created
                )
                
                db.add(workflow)
                seeded_count += 1
                logger.info(f"Created system workflow: {slug} (public={workflow.is_public})")
                
            except Exception as e:
                logger.error(f"Error seeding workflow '{slug}': {e}")
                continue
        
        # Commit all workflows
        db.commit()
        logger.info(f"System workflow seeding complete: {seeded_count} created, {skipped_count} skipped")
        
        return {
            "seeded": seeded_count,
            "skipped": skipped_count,
            "total": len(workflow_configs)
        }
        
    except Exception as e:
        logger.error(f"Error during system workflow seeding: {e}")
        db.rollback()
        raise
```

---

### 4. **Integration with YAMLSeeder**

**Update**: `modules/yaml_seeder.py`

```python
class YAMLSeeder:
    def seed_all(self, use_threaded_embeddings: bool = True) -> Dict[str, Any]:
        results = {
            # ... existing result keys ...
            "workflows": [],
        }
        
        try:
            # ... existing seeding steps ...
            
            # 8. Seed system workflows (NEW)
            logger.info("Seeding system workflows...")
            try:
                from modules.seed_workflows import seed_system_workflows
                workflow_result = seed_system_workflows(self.db)
                results["workflows"] = workflow_result
                logger.info(f"System workflows seeded: {workflow_result}")
            except Exception as e:
                logger.error(f"Error seeding system workflows: {e}")
                results["workflows"] = {"error": str(e)}
            
            # ... rest of seeding ...
```

---

### 5. **API Query Helper**

**New Helper Function**: `modules/workflows/queries.py`

```python
"""
Workflow Query Helpers
Provides cascading workflow access following the provider pattern.
"""

from typing import List, Optional
from sqlalchemy.orm import Session
from modules.models import LangGraphWorkflow


def get_available_workflows(db: Session, ecosystem_id: int) -> List[LangGraphWorkflow]:
    """
    Get all workflows available to an ecosystem.
    
    Returns:
        - Workflows owned by the ecosystem (ecosystem_id matches)
        - Public workflows from ecosystem 1 (is_public=True)
    
    This follows the cascading configuration pattern used by providers.
    """
    workflows = db.query(LangGraphWorkflow).filter(
        (
            # Workflows owned by this ecosystem
            (LangGraphWorkflow.ecosystem_id == ecosystem_id) |
            # Public workflows from ecosystem 1
            (
                (LangGraphWorkflow.ecosystem_id == 1) &
                (LangGraphWorkflow.is_public == True)
            )
        ),
        LangGraphWorkflow.is_active == True
    ).order_by(LangGraphWorkflow.name).all()
    
    return workflows


def get_workflow_by_slug(
    db: Session, 
    ecosystem_id: int, 
    slug: str
) -> Optional[LangGraphWorkflow]:
    """
    Get a specific workflow by slug, respecting cascading access.
    
    Priority:
        1. Ecosystem-specific workflow (if exists)
        2. Public workflow from ecosystem 1
    """
    # First, check for ecosystem-specific workflow
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.slug == slug,
        LangGraphWorkflow.is_active == True
    ).first()
    
    if workflow:
        return workflow
    
    # Fall back to public workflow from ecosystem 1
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == 1,
        LangGraphWorkflow.slug == slug,
        LangGraphWorkflow.is_public == True,
        LangGraphWorkflow.is_active == True
    ).first()
    
    return workflow
```

---

### 6. **API Endpoint Updates**

**Update**: `modules/api/workflows.py`

```python
from modules.workflows.queries import get_available_workflows, get_workflow_by_slug

@router.get("", response_model=List[WorkflowResponse])
async def list_workflows(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    List all workflows available to the current ecosystem.
    Includes ecosystem-owned workflows and public workflows from ecosystem 1.
    """
    workflows = get_available_workflows(db, ecosystem_id)
    return workflows


@router.get("/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Get a specific workflow, respecting cascading access."""
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()
    
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    
    # Check access: must be owned by ecosystem or be public from ecosystem 1
    if workflow.ecosystem_id != ecosystem_id:
        if not (workflow.ecosystem_id == 1 and workflow.is_public):
            raise HTTPException(status_code=403, detail="Access denied")
    
    return workflow
```

---

## Implementation Checklist

### Phase 1: Database Schema (30 minutes)
- [ ] Add `is_public` field to `LangGraphWorkflow` model in `modules/models.py`
- [ ] Add `is_public` column to migration in `alembic/versions/967bb658e90d_create_complete_database.py`
- [ ] Add index for `(ecosystem_id, is_public)` in migration
- [ ] Test migration on fresh database

### Phase 2: YAML Configuration (1 hour)
- [ ] Create `imports/system/workflows.yaml` with 4 system workflows
- [ ] Validate YAML structure matches schema
- [ ] Ensure ReactFlow definitions are valid
- [ ] Add comprehensive descriptions and tags

### Phase 3: Seeding Module (1 hour)
- [ ] Create `modules/seed_workflows.py`
- [ ] Implement `load_system_workflow_configs()`
- [ ] Implement `seed_system_workflows()`
- [ ] Add error handling and logging
- [ ] Test seeding in isolation

### Phase 4: Integration (30 minutes)
- [ ] Update `modules/yaml_seeder.py` to call workflow seeding
- [ ] Add workflow seeding to `SeedManager` orchestration
- [ ] Test full reset/seed cycle

### Phase 5: Query Helpers (30 minutes)
- [ ] Create `modules/workflows/queries.py`
- [ ] Implement `get_available_workflows()`
- [ ] Implement `get_workflow_by_slug()`
- [ ] Add unit tests for cascading logic

### Phase 6: API Updates (30 minutes)
- [ ] Update `list_workflows` endpoint to use query helpers
- [ ] Update `get_workflow` endpoint to check cascading access
- [ ] Add `is_public` field to API response models
- [ ] Test API with multiple ecosystems

### Phase 7: Documentation & Testing (1 hour)
- [ ] Update CHANGELOG for v0.6.18
- [ ] Document cascading workflow pattern for users
- [ ] Test workflow access from ecosystem 2
- [ ] Verify public workflows appear in all ecosystems
- [ ] Test workflow execution with cascaded workflows

---

## Testing Strategy

### Unit Tests
```python
def test_workflow_seeding():
    """Test that system workflows are seeded correctly."""
    # Reset database
    # Run seed_system_workflows()
    # Assert 4 workflows created
    # Assert all have is_public=True
    # Assert all have ecosystem_id=1

def test_cascading_access():
    """Test that ecosystem 2 can access public workflows from ecosystem 1."""
    # Create ecosystem 2
    # Query workflows for ecosystem 2
    # Assert public workflows from ecosystem 1 are included
    # Assert private workflows from ecosystem 1 are excluded

def test_workflow_override():
    """Test that ecosystem-specific workflows override public ones."""
    # Create public workflow in ecosystem 1
    # Create workflow with same slug in ecosystem 2
    # Query by slug for ecosystem 2
    # Assert ecosystem 2's workflow is returned (not ecosystem 1's)
```

### Integration Tests
1. **Reset/Seed Test**: Run full reset/seed and verify workflows exist
2. **API Test**: Call `/api/workflows?ecosystem_id=2` and verify cascading
3. **Execution Test**: Execute a public workflow from ecosystem 2
4. **UI Test**: Verify workflows appear in workflow builder

---

## Benefits of This Approach

### 1. **Consistency**
- Follows established provider pattern (vector, file storage, voice)
- Uses same YAML structure and seeding infrastructure
- Maintains architectural consistency

### 2. **Scalability**
- Easy to add new system workflows
- Ecosystems can override or extend system workflows
- No code changes needed to add workflows

### 3. **Maintainability**
- Single source of truth (`imports/system/workflows.yaml`)
- Clear separation of system vs. ecosystem workflows
- Version tracking built-in

### 4. **User Experience**
- All ecosystems get useful default workflows
- Advanced users can customize or override
- Zero-config experience for common tasks

### 5. **Security**
- Ecosystem isolation maintained
- Public/private access control
- Audit trail through database

---

## Future Enhancements

### 1. **Workflow Templates**
- Add `is_template` field
- Templates can be cloned and customized
- Template marketplace

### 2. **Workflow Versioning**
- Track workflow versions
- Allow rollback to previous versions
- Git-like workflow history

### 3. **Workflow Sharing**
- Export workflows as YAML
- Import workflows from files
- Community workflow library

### 4. **Workflow Analytics**
- Track usage across ecosystems
- Popular workflow metrics
- Performance optimization recommendations

---

## Related Documentation

- [Workflow Architecture](./ARCHITECTURE.md)
- [Node Library](./NODE_LIBRARY.md)
- [Provider Node Architecture](./PROVIDER_NODE_ARCHITECTURE.md)
- [Implementation Roadmap](./IMPLEMENTATION_ROADMAP.md)
- [Changelog](../../project-management/version-control/CHANGELOG.md)
