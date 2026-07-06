"""
Task Spawner Node

Creates multiple tasks from a list for non-blocking parallel execution.

This node enables workflows to spawn many tasks efficiently, allowing
for scalable parallel processing without blocking the main workflow.

Created: 2025-11-09
"""

import logging
import uuid
from typing import Dict, Any, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState
from modules.models import Task

logger = logging.getLogger(__name__)


class TaskSpawnerNode(WorkflowNode):
    """
    Spawns multiple tasks from a list (non-blocking parallel execution).
    
    Takes a list of items (e.g., agents, documents, etc.) and creates
    a task for each one. Tasks execute asynchronously and don't block
    the workflow.
    
    Config:
        source_key: State key containing list of items (default: "discovered_agents")
        task_action: Task action type (default: "agent_outreach")
        task_category: Task category (default: "agent_collaboration")
        task_priority: Priority (default: "low")
        task_timeout: Timeout in seconds (default: 300)
        description_template: Template for task description with {item} placeholder
        input_data_template: Dict template for task input_data
        output_key: State key to store task IDs (default: "spawned_tasks")
        max_tasks: Maximum tasks to spawn (default: None = all)
    
    Output State:
        {output_key}: List of spawned task IDs
        task_count: Number of tasks spawned
    
    Example Config:
        {
            "source_key": "discovered_agents",
            "task_action": "agent_outreach",
            "description_template": "Outreach to {item[name]}",
            "output_key": "outreach_tasks"
        }
    """
    
    NODE_TYPE = "task_spawner"
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, config, label)
        self.source_key = self._get_config_value("source_key", default="discovered_agents")
        self.task_action = self._get_config_value("task_action", default="agent_outreach")
        self.task_category = self._get_config_value("task_category", default="agent_collaboration")
        self.task_priority = self._get_config_value("task_priority", default="low")
        self.task_timeout = self._get_config_value("task_timeout", default=300)
        self.description_template = self._get_config_value(
            "description_template",
            default="Process {item[name]}"
        )
        self.input_data_template = self._get_config_value("input_data_template", default={})
        self.output_key = self._get_config_value("output_key", default="spawned_tasks")
        self.max_tasks = self._get_config_value("max_tasks", default=None)
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """
        Spawn tasks for each item in the source list.
        
        Args:
            state: Workflow state containing source list and metadata
        
        Returns:
            Dictionary with spawned task IDs and count
        """
        db = next(self.get_db_session())
        
        try:
            # Get source list
            items = state.state.get(self.source_key, [])
            if not items:
                logger.warning(f"No items found in state['{self.source_key}'], spawning 0 tasks")
                return {
                    self.output_key: [],
                    "task_count": 0
                }
            
            # Get workflow metadata
            ecosystem_id = state.state.get("ecosystem_id")
            agent_id = state.state.get("agent_id")  # The agent running the workflow
            
            if not ecosystem_id:
                raise NodeExecutionError("Missing ecosystem_id in workflow state")
            
            # Apply max_tasks limit
            if self.max_tasks and self.max_tasks > 0:
                items = items[:self.max_tasks]
            
            spawned_task_ids = []
            
            for item in items:
                try:
                    # Generate description from template
                    description = self._render_template(self.description_template, item)
                    
                    # Generate input_data from template
                    input_data = self._render_input_data(self.input_data_template, item, state)
                    
                    # Add standard fields
                    input_data.update({
                        "spawned_by_workflow": True,
                        "parent_workflow_id": state.state.get("workflow_id"),
                        "parent_agent_id": agent_id,
                        "spawned_at": datetime.now(timezone.utc).isoformat()
                    })
                    
                    # Create task
                    task = Task(
                        task_id=str(uuid.uuid4()),
                        ecosystem_id=ecosystem_id,
                        created_by="system",
                        provider="system",
                        action_type=self.task_action,
                        function_name=self.task_action,  # Scheduler routes on this field
                        description=description,
                        input_data=input_data,
                        scheduled_for=datetime.now(timezone.utc),
                        status="scheduled",
                        priority=self.task_priority,
                        task_type="system",
                        task_category=self.task_category,
                        target_agent_id=agent_id,
                        requires_approval=False,
                        execution_timeout=self.task_timeout
                    )
                    
                    db.add(task)
                    spawned_task_ids.append(task.task_id)
                    
                    logger.debug(f"Created task {task.task_id}: {description}")
                    
                except Exception as e:
                    logger.error(f"Failed to create task for item {item}: {e}", exc_info=True)
                    # Continue with other items
            
            db.commit()
            
            task_count = len(spawned_task_ids)
            
            logger.info(
                f"Spawned {task_count} tasks "
                f"(action: {self.task_action}, category: {self.task_category})"
            )
            
            return {
                self.output_key: spawned_task_ids,
                "task_count": task_count,
                "task_action": self.task_action,
                "task_category": self.task_category
            }
            
        except Exception as e:
            logger.error(f"Task spawning failed: {e}", exc_info=True)
            raise NodeExecutionError(f"Task spawning failed: {str(e)}")
        finally:
            db.close()
    
    def _render_template(self, template: str, item: Dict[str, Any]) -> str:
        """
        Render a template string with item data.
        
        Supports {item[key]} syntax for accessing item fields.
        """
        try:
            # Simple template rendering
            result = template
            for key, value in item.items():
                placeholder = f"{{item[{key}]}}"
                if placeholder in result:
                    result = result.replace(placeholder, str(value))
            return result
        except Exception as e:
            logger.warning(f"Template rendering failed: {e}, using default")
            return f"Task for {item.get('name', item.get('id', 'unknown'))}"
    
    def _render_input_data(
        self,
        template: Dict[str, Any],
        item: Dict[str, Any],
        state: WorkflowState
    ) -> Dict[str, Any]:
        """
        Render input_data template with item and state data.
        
        Merges template with item data and adds workflow context.
        """
        input_data = template.copy()
        
        # Add item fields with 'target_' prefix
        for key, value in item.items():
            input_data[f"target_{key}"] = value
        
        # Add workflow context
        input_data["ecosystem_id"] = state.state.get("ecosystem_id")
        input_data["workflow_id"] = state.state.get("workflow_id")
        
        return input_data

