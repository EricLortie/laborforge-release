# LangGraph Workflows - Seeding Guide

## Overview

This document explains how to seed LangGraph workflows into the LaborForge database during the reset/seed process. Workflows are stored as YAML files and loaded into the `langgraph_workflows` table.

## File Structure

```
imports/
└── ecosystems/
    └── admin/
        └── workflows/
            ├── model-metadata-analysis.yaml
            ├── document-processing-pipeline.yaml
            ├── codebase-analysis.yaml
            └── research-pipeline.yaml
```

Each YAML file defines a complete workflow with:
- Metadata (name, slug, description)
- ReactFlow definition (nodes and edges)
- Execution config (schedule, timeout, etc.)

## YAML Schema

```yaml
# Workflow metadata
name: "Human-readable workflow name"
slug: "kebab-case-identifier"
description: "Detailed description of what this workflow does"

# Execution configuration
is_active: true
schedule_cron: "0 2 * * 0"  # Optional: Cron expression
timeout_seconds: 3600       # Max execution time
max_retries: 3              # Retry failed executions

# Visual workflow definition (ReactFlow format)
reactflow_definition:
  nodes:
    - id: "node_1"
      type: "schedule_trigger"
      position: { x: 250, y: 0 }
      data:
        label: "Weekly Trigger"
        type: "schedule_trigger"
        config:
          cron: "0 2 * * 0"
          timezone: "UTC"
          enabled: true
    
    - id: "node_2"
      type: "agent_call"
      position: { x: 250, y: 120 }
      data:
        label: "Analyze Data"
        type: "agent_call"
        config:
          agent_id: 1
          message: "Analyze: {{state.input}}"
          output_key: "analysis"
  
  edges:
    - id: "e1"
      source: "node_1"
      target: "node_2"
```

## Seeding Process

### 1. Alembic Migration

Create migration to add workflow tables:

```bash
# In Docker container
docker-compose -f docker-compose.dev.yml exec backend alembic revision -m "add_langgraph_workflows"
```

Edit migration file:

```python
# alembic/versions/XXXX_add_langgraph_workflows.py

def upgrade():
    # Create tables (see ARCHITECTURE.md for full schema)
    op.create_table(
        'langgraph_workflows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('slug', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('reactflow_definition', sa.JSON(), nullable=False),
        sa.Column('langgraph_definition', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), default=True),
        sa.Column('schedule_cron', sa.String(100)),
        sa.Column('timeout_seconds', sa.Integer(), default=3600),
        sa.Column('max_retries', sa.Integer(), default=3),
        sa.Column('version', sa.Integer(), default=1),
        sa.Column('created_by_user_id', sa.Integer()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
        sa.Column('last_executed_at', sa.DateTime(timezone=True)),
        sa.Column('execution_count', sa.Integer(), default=0),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'slug', name='uq_workflow_ecosystem_slug'),
        sa.CheckConstraint('timeout_seconds > 0 AND timeout_seconds <= 86400', name='ck_workflow_timeout')
    )
    
    # Additional tables (workflow_executions, workflow_node_executions)
    # See ARCHITECTURE.md for complete schema


def downgrade():
    op.drop_table('workflow_node_executions')
    op.drop_table('workflow_executions')
    op.drop_table('langgraph_workflows')
```

### 2. Seeding Function

```python
# modules/seed_admin_ecosystem.py

from pathlib import Path
import yaml
from sqlalchemy.ext.asyncio import AsyncSession
from modules.database.models.workflow import LangGraphWorkflow
from modules.workflows.compiler import WorkflowCompiler
import logging

logger = logging.getLogger(__name__)


async def seed_admin_workflows(db: AsyncSession) -> None:
    """
    Seed workflow definitions from YAML files.
    
    Loads workflow definitions from imports/ecosystems/admin/workflows/
    and creates them in the database for the admin ecosystem.
    """
    
    logger.info("Seeding admin ecosystem workflows...")
    
    workflows_dir = Path("imports/ecosystems/admin/workflows")
    
    if not workflows_dir.exists():
        logger.warning(f"Workflows directory not found: {workflows_dir}")
        return
    
    workflow_files = list(workflows_dir.glob("*.yaml"))
    logger.info(f"Found {len(workflow_files)} workflow files")
    
    seeded_count = 0
    
    for file_path in workflow_files:
        try:
            logger.info(f"Loading workflow from {file_path.name}")
            
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            # Validate required fields
            required_fields = ['name', 'slug', 'reactflow_definition']
            missing_fields = [f for f in required_fields if f not in data]
            
            if missing_fields:
                logger.error(f"Workflow {file_path.name} missing required fields: {missing_fields}")
                continue
            
            # Compile ReactFlow definition to LangGraph
            try:
                compiler = WorkflowCompiler(data['reactflow_definition'])
                # Note: We don't actually compile here, just validate
                # Compilation happens at execution time
                langgraph_def = {
                    "compiled": False,
                    "validation": "pending"
                }
            except Exception as e:
                logger.error(f"Failed to validate workflow {file_path.name}: {e}")
                continue
            
            # Create workflow record
            workflow = LangGraphWorkflow(
                ecosystem_id=1,  # Admin ecosystem
                name=data['name'],
                slug=data['slug'],
                description=data.get('description', ''),
                reactflow_definition=data['reactflow_definition'],
                langgraph_definition=langgraph_def,
                is_active=data.get('is_active', True),
                schedule_cron=data.get('schedule_cron'),
                timeout_seconds=data.get('timeout_seconds', 3600),
                max_retries=data.get('max_retries', 3),
                version=1
            )
            
            db.add(workflow)
            seeded_count += 1
            logger.info(f"Created workflow: {workflow.name} ({workflow.slug})")
            
        except Exception as e:
            logger.error(f"Error seeding workflow from {file_path.name}: {e}")
            continue
    
    await db.commit()
    logger.info(f"Successfully seeded {seeded_count} workflows")


# Integration with main seed function
async def seed_admin_ecosystem(db: AsyncSession) -> None:
    """Seed complete admin ecosystem"""
    
    # ... existing seeding (users, agents, tools, etc.) ...
    
    # Add workflow seeding
    await seed_admin_workflows(db)
```

### 3. Integration with Reset/Seed

```python
# modules/seed_complete_database.py

async def seed_complete_database():
    """Main seeding orchestrator"""
    
    logger.info("Starting complete database seeding...")
    
    async with AsyncSessionLocal() as db:
        try:
            # Seed in order of dependencies
            await seed_providers(db)
            await seed_provider_models(db)
            await seed_ecosystems(db)
            await seed_agents(db)
            await seed_tools(db)
            await seed_scheduled_tasks(db)
            
            # NEW: Seed workflows
            await seed_admin_workflows(db)
            
            await seed_documents(db)
            await seed_system_configs(db)
            
            logger.info("Database seeding completed successfully")
            
        except Exception as e:
            logger.error(f"Database seeding failed: {e}")
            await db.rollback()
            raise
```

### 4. Scheduled Workflow Runner

Workflows with `schedule_cron` should be executed by the scheduler:

```python
# modules/services/scheduled_task_service.py

from croniter import croniter
from modules.database.models.workflow import LangGraphWorkflow
from modules.workflows.executor import WorkflowExecutor


class ScheduledTaskService:
    """Existing scheduled task service"""
    
    async def check_scheduled_workflows(self):
        """Check for workflows that should execute based on cron schedule"""
        
        async with AsyncSessionLocal() as db:
            # Get active workflows with schedules
            result = await db.execute(
                select(LangGraphWorkflow)
                .where(
                    LangGraphWorkflow.is_active == True,
                    LangGraphWorkflow.schedule_cron.isnot(None)
                )
            )
            workflows = result.scalars().all()
            
            now = datetime.utcnow()
            
            for workflow in workflows:
                # Check if workflow should run
                cron = croniter(workflow.schedule_cron, workflow.last_executed_at or now)
                next_run = cron.get_next(datetime)
                
                if next_run <= now:
                    logger.info(f"Triggering scheduled workflow: {workflow.name}")
                    
                    # Execute workflow
                    executor = WorkflowExecutor(db)
                    
                    try:
                        async for progress in executor.execute_workflow(
                            workflow=workflow,
                            input_state={},
                            trigger_type="scheduled"
                        ):
                            if progress.get("completed"):
                                # Update last executed time
                                workflow.last_executed_at = now
                                workflow.execution_count += 1
                                await db.commit()
                                
                                logger.info(
                                    f"Workflow {workflow.name} completed: {progress['status']}"
                                )
                    
                    except Exception as e:
                        logger.error(f"Workflow {workflow.name} failed: {e}")


# Add to existing scheduler loop
async def run_scheduler():
    """Main scheduler loop"""
    service = ScheduledTaskService()
    
    while True:
        try:
            # Existing task checks
            await service.check_scheduled_tasks()
            
            # NEW: Check scheduled workflows
            await service.check_scheduled_workflows()
            
        except Exception as e:
            logger.error(f"Scheduler error: {e}")
        
        await asyncio.sleep(60)  # Check every minute
```

## Example Workflow Seeds

### Model Metadata Analysis

```yaml
# imports/ecosystems/admin/workflows/model-metadata-analysis.yaml
name: "Model Metadata Analysis & Update"
slug: "model-metadata-weekly"
description: "Fetches latest model info from providers, analyzes capabilities, updates YAML config"
is_active: true
schedule_cron: "0 2 * * 0"  # Sunday 2 AM UTC
timeout_seconds: 3600
max_retries: 3

reactflow_definition:
  nodes:
    - id: "start"
      type: "schedule_trigger"
      position: { x: 250, y: 0 }
      data:
        label: "Weekly Trigger"
        type: "schedule_trigger"
        config:
          cron: "0 2 * * 0"
          timezone: "UTC"
    
    - id: "fetch_openrouter"
      type: "http_request"
      position: { x: 100, y: 120 }
      data:
        label: "Fetch OpenRouter Models"
        type: "http_request"
        config:
          method: "GET"
          url: "https://openrouter.ai/api/v1/models"
          headers:
            Authorization: "Bearer {{env.OPENROUTER_API_KEY}}"
          output_key: "openrouter_models"
    
    # ... more nodes (see examples/model-metadata-analysis.md)
  
  edges:
    - { source: "start", target: "fetch_openrouter" }
    # ... more edges
```

### Document Processing Pipeline

```yaml
# imports/ecosystems/admin/workflows/document-processing-pipeline.yaml
name: "Document Processing Pipeline"
slug: "document-processing"
description: "Automated document import, chunking, embedding, and vectorization"
is_active: true
schedule_cron: "*/15 * * * *"  # Every 15 minutes
timeout_seconds: 7200

reactflow_definition:
  nodes:
    - id: "scan_imports"
      type: "file_system_scan"
      data:
        config:
          directory: "/app/imports/documents"
          pattern: "*.{pdf,docx,txt,md}"
          respect_gitignore: true
          output_key: "new_files"
    
    - id: "process_each"
      type: "loop"
      data:
        config:
          input_key: "new_files"
          loop_nodes: ["extract_content", "chunk_content", "generate_embeddings"]
          item_key: "current_file"
          output_key: "processed_files"
    
    # ... more nodes
  
  edges:
    - { source: "scan_imports", target: "process_each" }
    # ... more edges
```

### Codebase Analysis

```yaml
# imports/ecosystems/admin/workflows/codebase-analysis.yaml
name: "Automated Codebase Analysis"
slug: "codebase-analysis-weekly"
description: "Weekly comprehensive codebase analysis with AST parsing and architecture detection"
is_active: true
schedule_cron: "0 3 * * 0"  # Sunday 3 AM UTC
timeout_seconds: 7200

reactflow_definition:
  nodes:
    - id: "start"
      type: "schedule_trigger"
      data:
        config:
          cron: "0 3 * * 0"
    
    - id: "create_output_file"
      type: "file_write"
      data:
        config:
          file_path: "/app/storage/analyses/codebase_{{timestamp}}.md"
          content: "# Codebase Analysis\n\nStarted: {{now}}\n\n"
          mode: "overwrite"
          output_key: "analysis_file"
    
    - id: "analyze_structure"
      type: "agent_call"
      data:
        config:
          agent_id: 1  # Admin Agent
          message: "Use the scan_codebase_structure tool to analyze the repository structure."
          tools: ["scan_codebase_structure"]
          output_key: "structure_analysis"
    
    # ... more nodes (see examples/codebase-analysis.md)
  
  edges:
    - { source: "start", target: "create_output_file" }
    - { source: "create_output_file", target: "analyze_structure" }
    # ... more edges
```

## Testing Workflows

### Manual Execution via API

```bash
# Execute workflow manually
curl -X POST http://localhost:8000/api/workflows/1/execute \
  -H "Content-Type: application/json" \
  -d '{
    "input_state": {},
    "trigger_type": "manual"
  }'

# Response
{
  "execution_id": 123,
  "status": "running",
  "workflow_id": 1,
  "started_at": "2025-10-06T15:30:00Z"
}
```

### Stream Execution Progress

```bash
# Server-Sent Events stream
curl -N http://localhost:8000/api/workflows/executions/123/stream

# Events
data: {"node_id": "start", "status": "running"}
data: {"node_id": "start", "status": "completed"}
data: {"node_id": "fetch_openrouter", "status": "running"}
data: {"node_id": "fetch_openrouter", "status": "completed"}
...
data: {"execution_id": 123, "status": "completed", "completed": true}
```

### Check Execution Status

```bash
# Get execution details
curl http://localhost:8000/api/workflows/executions/123

# Response
{
  "id": 123,
  "workflow_id": 1,
  "status": "completed",
  "trigger_type": "manual",
  "input_state": {},
  "output_state": {
    "models_updated": 175,
    "file_path": "/app/config/model_metadata.yaml",
    "success": true
  },
  "started_at": "2025-10-06T15:30:00Z",
  "completed_at": "2025-10-06T15:30:45Z",
  "duration_ms": 45000,
  "nodes_executed": 10
}
```

## Validation

### YAML Validation

```python
# scripts/validate_workflows.py

import yaml
from pathlib import Path
from modules.workflows.compiler import WorkflowCompiler


def validate_workflow_yaml(file_path: Path) -> bool:
    """Validate workflow YAML structure"""
    
    try:
        with open(file_path, 'r') as f:
            data = yaml.safe_load(f)
        
        # Check required fields
        required = ['name', 'slug', 'reactflow_definition']
        for field in required:
            if field not in data:
                print(f"❌ {file_path.name}: Missing required field '{field}'")
                return False
        
        # Validate ReactFlow definition
        rf_def = data['reactflow_definition']
        if 'nodes' not in rf_def or 'edges' not in rf_def:
            print(f"❌ {file_path.name}: Invalid ReactFlow definition")
            return False
        
        # Try to compile
        compiler = WorkflowCompiler(rf_def)
        # compiler.validate()  # Add validation method
        
        print(f"✅ {file_path.name}: Valid")
        return True
        
    except Exception as e:
        print(f"❌ {file_path.name}: {e}")
        return False


if __name__ == "__main__":
    workflows_dir = Path("imports/ecosystems/admin/workflows")
    files = list(workflows_dir.glob("*.yaml"))
    
    print(f"Validating {len(files)} workflow files...\n")
    
    results = [validate_workflow_yaml(f) for f in files]
    
    print(f"\n{sum(results)}/{len(results)} workflows valid")
```

Run validation:
```bash
docker-compose -f docker-compose.dev.yml exec backend python scripts/validate_workflows.py
```

## Troubleshooting

### Workflow Not Executing

1. **Check if active**:
   ```sql
   SELECT id, name, is_active, schedule_cron 
   FROM langgraph_workflows 
   WHERE slug = 'model-metadata-weekly';
   ```

2. **Check scheduler logs**:
   ```bash
   docker-compose -f docker-compose.dev.yml logs -f backend | grep "scheduled workflow"
   ```

3. **Manually trigger**:
   ```python
   # In Python console
   from modules.workflows.executor import WorkflowExecutor
   from modules.database.session import AsyncSessionLocal
   
   async with AsyncSessionLocal() as db:
       workflow = await db.get(LangGraphWorkflow, 1)
       executor = WorkflowExecutor(db)
       
       async for progress in executor.execute_workflow(
           workflow, {}, "manual"
       ):
           print(progress)
   ```

### Node Execution Failing

1. **Check node execution logs**:
   ```sql
   SELECT 
     node_id, 
     node_label, 
     status, 
     error_message 
   FROM workflow_node_executions 
   WHERE execution_id = 123;
   ```

2. **Validate node configuration**:
   - Check that all required config fields are present
   - Verify state interpolation ({{state.key}}) references exist
   - Ensure environment variables ({{env.VAR}}) are set

3. **Test node in isolation**:
   ```python
   from modules.workflows.nodes import NODE_REGISTRY
   from modules.workflows.state import WorkflowState
   
   node_class = NODE_REGISTRY['agent_call']
   node = node_class('test_node', {
       'agent_id': 1,
       'message': 'Test message',
       'output_key': 'result'
   })
   
   state = WorkflowState(
       workflow_id=1,
       execution_id=1,
       ecosystem_id=1,
       state={}
   )
   
   result = await node.execute(state)
   print(result)
   ```

## Best Practices

1. **Start Simple** - Test basic workflows before adding complexity
2. **Use Descriptive Labels** - Make nodes easy to understand visually
3. **Add Logging** - Use `log_event` nodes at key points
4. **Error Handling** - Add conditional nodes to handle failures
5. **Version Control** - Track workflow YAML files in git
6. **Test Locally** - Run `validate_workflows.py` before committing
7. **Monitor Executions** - Check execution history regularly
8. **Set Timeouts** - Prevent runaway workflows
9. **Document Intent** - Use clear descriptions in YAML
10. **Modular Design** - Break complex workflows into reusable parts

## Next Steps

1. Create workflow YAML files for your use cases
2. Run validation script
3. Commit to git
4. Trigger database reset/seed
5. Monitor first execution
6. Iterate and improve

## Related Documentation

- [Node Library](./NODE_LIBRARY.md) - All available node types
- [Architecture](./ARCHITECTURE.md) - System design
- [API Reference](./API_REFERENCE.md) - API endpoints
- [Examples](./examples/) - Complete workflow examples

