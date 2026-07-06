"""
System Nodes for LangGraph Workflows

These nodes interact with system-level operations including task creation,
logging, and metrics tracking.
"""

import logging
import json
import uuid
from typing import Dict, Any
from datetime import datetime, timezone

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


# Level mapping for LogEntry
LOG_LEVEL_MAP = {
    "debug": 10,
    "info": 20,
    "warning": 30,
    "warn": 30,
    "error": 40,
    "critical": 50,
}


def _persist_workflow_log(
    level: str,
    message: str,
    workflow_id: str,
    execution_id: str,
    ecosystem_id: int,
    node_id: str,
    context: Dict[str, Any],
) -> str:
    """Persist a workflow log entry to the database."""
    try:
        from modules.database import SessionLocal
        from modules.models import LogEntry

        log_id = str(uuid.uuid4())
        db = SessionLocal()
        try:
            log_entry = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=LOG_LEVEL_MAP.get(level.lower(), 20),
                message=message,
                logger="workflow.node.log",
                category="workflow",
                ecosystem_id=ecosystem_id,
                workflow_id=str(workflow_id),
                task_id=str(execution_id),
                log_scope="ecosystem",
                tenant_isolated=True,
                has_details=bool(context),
                context=context,
            )
            db.add(log_entry)
            db.commit()
            return log_id
        finally:
            db.close()
    except Exception as e:
        logger.debug(f"Failed to persist workflow log: {e}")
        return None


def _record_workflow_metric(
    metric_name: str,
    metric_type: str,
    value: Any,
    tags: Dict[str, Any],
) -> None:
    """Record a workflow metric to Prometheus."""
    try:
        from prometheus_client import Counter, Gauge, Histogram, REGISTRY

        # Sanitize metric name for Prometheus
        prom_name = f"workflow_{metric_name.replace('.', '_').replace('-', '_')}"

        # Get or create metric based on type
        if metric_type == "counter":
            # Counters can only increase
            try:
                counter = Counter(prom_name, f"Workflow counter: {metric_name}", list(tags.keys()))
            except ValueError:
                # Metric already exists, get from registry
                counter = REGISTRY._names_to_collectors.get(prom_name)
                if counter:
                    counter.labels(**{k: str(v) for k, v in tags.items()}).inc(value)
                return
            counter.labels(**{k: str(v) for k, v in tags.items()}).inc(value)

        elif metric_type == "gauge":
            try:
                gauge = Gauge(prom_name, f"Workflow gauge: {metric_name}", list(tags.keys()))
            except ValueError:
                gauge = REGISTRY._names_to_collectors.get(prom_name)
                if gauge:
                    gauge.labels(**{k: str(v) for k, v in tags.items()}).set(value)
                return
            gauge.labels(**{k: str(v) for k, v in tags.items()}).set(value)

        elif metric_type in ("histogram", "timer"):
            try:
                histogram = Histogram(prom_name, f"Workflow histogram: {metric_name}", list(tags.keys()))
            except ValueError:
                histogram = REGISTRY._names_to_collectors.get(prom_name)
                if histogram:
                    histogram.labels(**{k: str(v) for k, v in tags.items()}).observe(value)
                return
            histogram.labels(**{k: str(v) for k, v in tags.items()}).observe(value)

    except Exception as e:
        logger.debug(f"Failed to record Prometheus metric: {e}")


class TaskCreateNode(WorkflowNode):
    """
    Create a scheduled task.
    
    Config:
        task_type: Type of task to create
        task_name: Name for the task (supports {{state.key}} interpolation)
        task_description: Description (supports interpolation)
        schedule_cron: Cron expression for scheduling (optional)
        schedule_at: ISO timestamp for one-time execution (optional)
        task_params_key: State key containing task parameters
        target_agent_id: Agent to assign task to (optional)
        priority: Task priority (default: "normal")
        output_key: Key to store created task info (default: "created_task")
    
    Output State:
        <output_key>: Dict with task_id, status, scheduled_for
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "task_create", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.models import Task
        
        # Get configuration
        task_type = self._get_config_value("task_type", required=True)
        task_name = self._get_config_value("task_name", required=True)
        task_name = self._interpolate(task_name, state)
        
        task_description = self._get_config_value("task_description", default="")
        task_description = self._interpolate(task_description, state)
        
        schedule_cron = self._get_config_value("schedule_cron")
        schedule_at = self._get_config_value("schedule_at")
        
        task_params_key = self._get_config_value("task_params_key")
        task_params = {}
        if task_params_key:
            task_params = state.state.get(task_params_key, {})
        
        target_agent_id = self._get_config_value("target_agent_id")
        priority = self._get_config_value("priority", default="normal")
        output_key = self._get_config_value("output_key", default="created_task")
        
        # Create task
        db = SessionLocal()
        try:
            task = Task(
                ecosystem_id=state["ecosystem_id"],
                task_type=task_type,
                description=task_description,
                status="pending",
                priority=priority,
                target_agent_id=target_agent_id,
                function_params=task_params,
                cron_expression=schedule_cron,
                scheduled_for=datetime.fromisoformat(schedule_at) if schedule_at else None
            )
            
            db.add(task)
            db.commit()
            db.refresh(task)
            
            return {
                "data": {
                    output_key: {
                        "task_id": task.id,
                        "task_type": task_type,
                        "status": task.status,
                        "scheduled_for": task.scheduled_for.isoformat() if task.scheduled_for else None,
                        "cron_expression": schedule_cron
                    }
                },
                "logs": [f"Task created: {task_name} (ID: {task.id})"]
            }
        
        except Exception as e:
            db.rollback()
            raise NodeExecutionError(
                self.node_id,
                f"Task creation failed: {str(e)}",
                original_error=e
            )
        finally:
            db.close()


class LogNode(WorkflowNode):
    """
    Write structured log entry.
    
    Config:
        log_level: "debug" | "info" | "warning" | "error" (default: "info")
        message_key: State key containing log message
        message_template: Template string for message (alternative to message_key)
        context_keys: List of state keys to include in log context
        log_to_database: Whether to persist log to database (default: false)
        output_key: Key to store log info (default: "log_entry")
    
    Output State:
        <output_key>: Dict with log_id, timestamp, level
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "log", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        log_level = self._get_config_value("log_level", default="info").upper()
        message_key = self._get_config_value("message_key")
        message_template = self._get_config_value("message_template")
        context_keys = self._get_config_value("context_keys", default=[])
        log_to_database = self._get_config_value("log_to_database", default=False)
        output_key = self._get_config_value("output_key", default="log_entry")
        
        # Get message
        if message_key:
            message = state.state.get(message_key)
            if message is None:
                raise NodeExecutionError(
                    self.node_id,
                    f"Message key '{message_key}' not found in state"
                )
        elif message_template:
            try:
                message = self._interpolate(message_template, state)
            except NodeExecutionError as e:
                # If interpolation fails due to missing variables, provide fallback
                error_str = str(e)
                if "has no attribute" in error_str or "not found" in error_str.lower():
                    # Try to create a fallback message with available variables
                    logger.warning(
                        f"LogNode {self.node_id}: Template interpolation failed, using fallback. "
                        f"Error: {error_str}, Template: {message_template[:100]}"
                    )
                    # Attempt to extract what we can from the template
                    import re
                    # Try to replace missing variables with "(not available)"
                    fallback_template = message_template
                    # Find all {{state.xxx}} patterns
                    pattern = r'\{\{state\.(\w+)\}\}'
                    matches = re.findall(pattern, fallback_template)
                    for var_name in matches:
                        # Check if variable exists in state
                        if not hasattr(state, 'state') or var_name not in state.state:
                            # Replace with placeholder
                            fallback_template = fallback_template.replace(
                                f'{{{{state.{var_name}}}}}',
                                '(not available)'
                            )
                    # Try interpolation again with fallback template
                    try:
                        message = self._interpolate(fallback_template, state)
                    except:
                        # Last resort: generic message
                        message = f"Workflow log entry (some details unavailable: {error_str[:50]})"
                else:
                    # Re-raise if it's a different type of error
                    raise
        else:
            raise NodeExecutionError(
                self.node_id,
                "Must specify message_key or message_template"
            )
        
        # Build log context
        context = {}
        for key in context_keys:
            value = state.state.get(key)
            if value is not None:
                context[key] = value
        
        # Add workflow metadata
        context["workflow_id"] = self._get_state_value(state, "workflow_id")
        context["execution_id"] = self._get_state_value(state, "execution_id")
        context["ecosystem_id"] = self._get_state_value(state, "ecosystem_id")
        context["node_id"] = self.node_id
        
        # Log to Python logger
        log_func = getattr(logger, log_level.lower(), logger.info)
        log_func(f"[Workflow Log] {message}", extra={"context": context})
        
        # Optionally persist to database
        log_id = None
        if log_to_database:
            log_id = _persist_workflow_log(
                level=log_level,
                message=message,
                workflow_id=str(context.get("workflow_id", "")),
                execution_id=str(context.get("execution_id", "")),
                ecosystem_id=context.get("ecosystem_id"),
                node_id=self.node_id,
                context=context,
            )
        
        timestamp = datetime.now(timezone.utc).isoformat()
        
        return {
            "data": {
                output_key: {
                    "log_id": log_id,
                    "level": log_level,
                    "message": message,
                    "timestamp": timestamp,
                    "context": context
                }
            },
            "logs": [f"Log entry: [{log_level}] {message}"]
        }


class MetricsNode(WorkflowNode):
    """
    Track performance metrics.
    
    Config:
        metric_name: Name of the metric (supports {{state.key}} interpolation)
        metric_type: "counter" | "gauge" | "histogram" | "timer"
        value_key: State key containing metric value
        value: Literal value (alternative to value_key)
        tags: Dict of tags for the metric
        output_key: Key to store metric info (default: "metric_recorded")
    
    Output State:
        <output_key>: Dict with metric_name, value, timestamp
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "metrics", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        metric_name = self._get_config_value("metric_name", required=True)
        metric_name = self._interpolate(metric_name, state)
        
        metric_type = self._get_config_value("metric_type", default="gauge")
        value_key = self._get_config_value("value_key")
        value = self._get_config_value("value")
        tags = self._get_config_value("tags", default={})
        output_key = self._get_config_value("output_key", default="metric_recorded")
        
        # Get metric value
        if value_key:
            metric_value = state.state.get(value_key)
            if metric_value is None:
                raise NodeExecutionError(
                    self.node_id,
                    f"Value key '{value_key}' not found in state"
                )
        elif value is not None:
            metric_value = value
        else:
            raise NodeExecutionError(
                self.node_id,
                "Must specify value_key or value"
            )
        
        # Add workflow tags
        tags = {
            **tags,
            "workflow_id": state.workflow_id,
            "execution_id": state.execution_id,
            "ecosystem_id": state.ecosystem_id,
            "node_id": self.node_id
        }
        
        # Record metric
        timestamp = datetime.now(timezone.utc)
        
        # Log metric
        logger.info(
            f"Metric recorded: {metric_name}={metric_value} type={metric_type}",
            extra={"tags": tags}
        )

        # Record to Prometheus metrics system
        _record_workflow_metric(
            metric_name=metric_name,
            metric_type=metric_type,
            value=metric_value,
            tags=tags,
        )
        
        return {
            "data": {
                output_key: {
                    "metric_name": metric_name,
                    "metric_type": metric_type,
                    "value": metric_value,
                    "tags": tags,
                    "timestamp": timestamp.isoformat()
                }
            },
            "logs": [f"Metric recorded: {metric_name}={metric_value}"]
        }


class UpdateDatabaseFieldNode(WorkflowNode):
    """
    Update a field in any database model.
    Generic node for updating database records - highly reusable.
    
    Config:
        model_name: Database model name (e.g., "Ecosystem", "Agent", "User")
        record_id: ID of the record to update (supports {{state.key}} interpolation)
        field_name: Name of the field to update
        value_key: State key containing the new value
        value: Literal value (alternative to value_key)
        output_key: Key to store update result (default: "update_result")
    
    Output State:
        <output_key>: Dict with success, model, record_id, field, old_value, new_value
    
    Example:
        # Update ecosystem logo_url from state
        {
            "model_name": "Ecosystem",
            "record_id": "{{state.ecosystem_id}}",
            "field_name": "logo_url",
            "value_key": "image_url"
        }
        
        # Update agent status to active
        {
            "model_name": "Agent",
            "record_id": "{{state.agent_id}}",
            "field_name": "is_active",
            "value": true
        }
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "update_database_field", config, label)
    
    async def execute(self, state: "WorkflowState") -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules import models
        
        # Get configuration
        model_name = self._get_config_value("model_name", required=True)
        record_id = self._get_config_value("record_id", required=True)
        record_id = self._interpolate(str(record_id), state)
        
        field_name = self._get_config_value("field_name", required=True)
        field_name = self._interpolate(field_name, state)  # Interpolate field_name from state
        
        value_key = self._get_config_value("value_key")
        value = self._get_config_value("value")
        output_key = self._get_config_value("output_key", default="update_result")
        
        # Get new value
        if value_key:
            new_value = self._get_state_value(state, value_key)
            if new_value is None:
                raise NodeExecutionError(
                    self.node_id,
                    f"Value key '{value_key}' not found in state"
                )
        elif value is not None:
            new_value = value
        else:
            raise NodeExecutionError(
                self.node_id,
                "Must specify value_key or value"
            )
        
        # Get model class
        try:
            model_class = getattr(models, model_name)
        except AttributeError:
            raise NodeExecutionError(
                self.node_id,
                f"Model '{model_name}' not found in modules.models"
            )
        
        # Validate field exists
        if not hasattr(model_class, field_name):
            raise NodeExecutionError(
                self.node_id,
                f"Field '{field_name}' not found on model '{model_name}'"
            )
        
        # Update database
        db = SessionLocal()
        try:
            # Get record
            record = db.query(model_class).filter(model_class.id == int(record_id)).first()
            
            if not record:
                raise NodeExecutionError(
                    self.node_id,
                    f"{model_name} with ID {record_id} not found"
                )
            
            # Store old value for logging
            old_value = getattr(record, field_name)
            
            # Update field
            setattr(record, field_name, new_value)
            
            db.commit()
            db.refresh(record)
            
            logger.info(
                f"[UpdateDatabaseFieldNode] Updated {model_name}#{record_id}.{field_name}: "
                f"{old_value} -> {new_value}"
            )
            
            return {
                "state": {
                    output_key: {
                        "success": True,
                        "model": model_name,
                        "record_id": int(record_id),
                        "field": field_name,
                        "old_value": str(old_value) if old_value else None,
                        "new_value": str(new_value) if new_value else None
                    }
                },
                "logs": [
                    f"Updated {model_name}#{record_id}.{field_name} = {new_value}"
                ]
            }
        
        except NodeExecutionError:
            db.rollback()
            raise
        except Exception as e:
            db.rollback()
            logger.error(f"[UpdateDatabaseFieldNode] Error: {str(e)}", exc_info=True)
            raise NodeExecutionError(
                self.node_id,
                f"Database update failed: {str(e)}",
                original_error=e
            )
        finally:
            db.close()


class ReflectionNode(WorkflowNode):
    """
    Enable systematic reflection in any workflow.
    
    This node prompts an agent to reflect on workflow results, analyze outcomes,
    and optionally save insights to memory or take follow-up actions.
    
    Typical usage:
    1. After data collection (analytics, metrics, reports)
    2. After complex multi-step operations
    3. After agent collaboration/handoffs
    4. After error recovery or exception handling
    
    Config:
        reflection_prompt: Prompt guiding what to reflect on (supports {{state.key}})
        reflection_scope: What to reflect on ("workflow_result", "data", "errors", "all")
        auto_memory_save: Automatically save reflection to agent memory (default: false)
        memory_category: Category for memory save (default: "workflow_reflection")
        memory_importance: Importance for memory (0.0-1.0, default: 0.75)
        output_key: Key to store reflection results (default: "reflection_result")
        agent_id_key: State key for agent_id (default: "agent_id")
    
    Output State:
        <output_key>: Dict with reflection_text, memory_saved, follow_up_suggested
        reflection_completed: Boolean flag (true)
    
    Example Workflow:
        1. AgentCallNode → Collect analytics
        2. ReflectionNode → Analyze findings
        3. ConditionalNode → Check if action needed
        4. TaskCreateNode / NotificationNode → Take action
    
    Example Config:
        ```yaml
        - id: reflection_1
          type: reflection
          data:
            config:
              reflection_prompt: |
                Review the analytics data collected:
                - Platform metrics: {{state.platform_metrics}}
                - Ecosystem metrics: {{state.ecosystem_metrics}}
                
                Reflect on:
                1. What patterns or trends do you see?
                2. Are there any anomalies or concerns?
                3. What actions should be taken?
              reflection_scope: "data"
              auto_memory_save: true
              memory_category: "analytics_reflection"
              memory_importance: 0.85
        ```
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "reflection", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute reflection by preparing a reflection prompt and optionally saving to memory.
        
        Note: This node doesn't call an LLM directly - it prepares the reflection prompt
        and context. The actual reflection happens when the workflow state is passed
        to the next agent node, or when auto_memory_save triggers a tool call.
        """
        # Get configuration
        reflection_prompt = self._get_config_value("reflection_prompt", required=True)
        reflection_prompt = self._interpolate(reflection_prompt, state)
        
        reflection_scope = self._get_config_value("reflection_scope", default="all")
        auto_memory_save = self._get_config_value("auto_memory_save", default=False)
        memory_category = self._get_config_value("memory_category", default="workflow_reflection")
        memory_importance = self._get_config_value("memory_importance", default=0.75)
        output_key = self._get_config_value("output_key", default="reflection_result")
        agent_id_key = self._get_config_value("agent_id_key", default="agent_id")
        
        # Get agent_id from state
        agent_id = state.get(agent_id_key)
        if not agent_id:
            raise NodeExecutionError(
                self.node_id,
                f"Agent ID not found in state (key: {agent_id_key})"
            )
        
        # Build reflection context based on scope
        reflection_context = self._build_reflection_context(state, reflection_scope)
        
        # Prepare reflection data
        reflection_data = {
            "reflection_prompt": reflection_prompt,
            "reflection_context": reflection_context,
            "reflection_scope": reflection_scope,
            "agent_id": agent_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "workflow_id": state.workflow_id,
            "execution_id": state.execution_id
        }
        
        # If auto_memory_save is enabled, save reflection to memory
        # Note: This is a simplified approach - in production, you'd want the agent
        # to explicitly call save_agent_memory tool with its reflection
        memory_saved = False
        if auto_memory_save:
            try:
                # NOTE: Memory saving now uses Memory MCP Server
                # The save_agent_memory tool has been migrated to MCP
                from modules.database import SessionLocal
                from modules.services.memory_service import AgentMemoryService
                
                # Save reflection context to memory
                memory_content = f"Reflection from workflow {state.workflow_id}:\n\n"
                memory_content += f"Prompt: {reflection_prompt[:200]}...\n\n"
                memory_content += f"Context: {json.dumps(reflection_context, indent=2)[:500]}..."
                
                db = SessionLocal()
                try:
                    # Use memory service directly instead of legacy tool
                    memory_service = AgentMemoryService(db, state.ecosystem_id)
                    memory_result = memory_service.save_memory(
                        agent_id=agent_id,
                        content=memory_content,
                        category=memory_category,
                        importance=memory_importance
                    )
                    memory_saved = True
                    logger.info(
                        f"[ReflectionNode] Auto-saved reflection to memory: "
                        f"agent={agent_id}, category={memory_category}"
                    )
                finally:
                    db.close()
            
            except Exception as e:
                logger.warning(
                    f"[ReflectionNode] Failed to auto-save reflection to memory: {e}"
                )
                # Don't fail the workflow if memory save fails
        
        # Return state updates
        return {
            "data": {
                output_key: {
                    "reflection_prepared": True,
                    "memory_saved": memory_saved,
                    "reflection_prompt": reflection_prompt,
                    "reflection_scope": reflection_scope,
                    "agent_id": agent_id
                },
                "reflection_enabled": True,
                "reflection_data": reflection_data
            },
            "logs": [
                f"[{self.node_id}] Reflection phase initiated",
                f"Scope: {reflection_scope}, Memory save: {memory_saved}"
            ]
        }
    
    def _build_reflection_context(
        self,
        state: Dict[str, Any],
        reflection_scope: str
    ) -> Dict[str, Any]:
        """
        Build reflection context based on scope.
        
        Args:
            state: Current workflow state
            reflection_scope: What to include ("workflow_result", "data", "errors", "all")
        
        Returns:
            Dict with relevant context for reflection
        """
        context = {}
        
        if reflection_scope in ["all", "data"]:
            # Include workflow data
            context["data"] = state.state
        
        if reflection_scope in ["all", "errors"]:
            # Include errors if any
            context["errors"] = state.errors
        
        if reflection_scope in ["all", "workflow_result"]:
            # Include workflow execution metadata
            context["workflow_execution"] = {
                "workflow_id": state.workflow_id,
                "execution_id": state.execution_id,
                "ecosystem_id": state.ecosystem_id,
                "conversation_id": state.state.get("conversation_id"),
                "logs": state.logs
            }
        
        return context
