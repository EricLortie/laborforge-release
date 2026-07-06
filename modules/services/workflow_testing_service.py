"""
Workflow Testing Service

Provides dry-run, validation, and preview capabilities for workflows.
Allows agents to test workflows without side effects.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from decimal import Decimal
import time

from sqlalchemy.orm import Session

from modules.models import (
    LangGraphWorkflow, WorkflowTestRun, WorkflowExecution,
    Agent, User
)
from modules.workflows.validator import WorkflowValidator

logger = logging.getLogger(__name__)


class WorkflowTestingService:
    """
    Service for testing and validating workflows without execution.

    Provides:
    - Input validation against schema
    - Structure validation (nodes, edges)
    - Execution path preview
    - Cost estimation
    - Node issue detection
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.validator = WorkflowValidator(db)

    async def validate_workflow_definition(
        self,
        workflow_id: int,
        triggered_by_user_id: Optional[int] = None,
        triggered_by_agent_id: Optional[int] = None,
    ) -> WorkflowTestRun:
        """
        Validate a workflow's definition without executing it.

        Checks:
        - Node structure validity
        - Edge connections
        - Required node types (trigger, etc.)
        - Node configuration validity
        """
        start_time = time.time()

        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        validation_errors = []
        warnings = []
        node_issues = []
        structure_valid = True

        try:
            # Get definitions
            reactflow_def = workflow.reactflow_definition or {}
            langgraph_def = workflow.langgraph_definition or {}

            nodes = reactflow_def.get("nodes", [])
            edges = reactflow_def.get("edges", [])

            # Check for basic structure
            if not nodes:
                validation_errors.append({
                    "type": "structure",
                    "message": "Workflow has no nodes defined",
                    "severity": "error"
                })
                structure_valid = False

            # Check for trigger node
            trigger_types = ["manual_trigger", "scheduled_trigger", "webhook_trigger", "event_trigger"]
            trigger_nodes = [n for n in nodes if n.get("data", {}).get("type") in trigger_types]
            if not trigger_nodes:
                validation_errors.append({
                    "type": "structure",
                    "message": "Workflow has no trigger node",
                    "severity": "error"
                })
                structure_valid = False

            # Check for orphan nodes (no incoming edges except triggers)
            node_ids = {n.get("id") for n in nodes}
            target_ids = {e.get("target") for e in edges}
            source_ids = {e.get("source") for e in edges}

            for node in nodes:
                node_id = node.get("id")
                node_type = node.get("data", {}).get("type", "unknown")

                # Skip trigger nodes - they shouldn't have incoming edges
                if node_type in trigger_types:
                    continue

                if node_id not in target_ids:
                    warnings.append({
                        "type": "structure",
                        "message": f"Node '{node_id}' ({node_type}) has no incoming edges",
                        "node_id": node_id,
                        "severity": "warning"
                    })
                    node_issues.append({
                        "node_id": node_id,
                        "node_type": node_type,
                        "issue": "orphan_node",
                        "message": "No incoming edges"
                    })

            # Check for dead-end nodes (no outgoing edges except terminal types)
            terminal_types = ["end", "terminate", "return"]
            for node in nodes:
                node_id = node.get("id")
                node_type = node.get("data", {}).get("type", "unknown")

                if node_type in terminal_types:
                    continue

                if node_id not in source_ids:
                    warnings.append({
                        "type": "structure",
                        "message": f"Node '{node_id}' ({node_type}) has no outgoing edges",
                        "node_id": node_id,
                        "severity": "warning"
                    })
                    node_issues.append({
                        "node_id": node_id,
                        "node_type": node_type,
                        "issue": "dead_end",
                        "message": "No outgoing edges"
                    })

            # Check for invalid edge references
            for edge in edges:
                source = edge.get("source")
                target = edge.get("target")

                if source not in node_ids:
                    validation_errors.append({
                        "type": "edge",
                        "message": f"Edge references non-existent source node: {source}",
                        "edge_id": edge.get("id"),
                        "severity": "error"
                    })
                    structure_valid = False

                if target not in node_ids:
                    validation_errors.append({
                        "type": "edge",
                        "message": f"Edge references non-existent target node: {target}",
                        "edge_id": edge.get("id"),
                        "severity": "error"
                    })
                    structure_valid = False

            # Check node configurations
            for node in nodes:
                node_id = node.get("id")
                node_data = node.get("data", {})
                node_type = node_data.get("type", "unknown")
                config = node_data.get("config", {})

                # Check agent nodes have agent_id
                if node_type == "agent_call":
                    if not config.get("agent_id") and not config.get("agent_slug"):
                        validation_errors.append({
                            "type": "config",
                            "message": f"Agent node '{node_id}' missing agent_id or agent_slug",
                            "node_id": node_id,
                            "severity": "error"
                        })
                        node_issues.append({
                            "node_id": node_id,
                            "node_type": node_type,
                            "issue": "missing_config",
                            "message": "Missing agent_id or agent_slug"
                        })

                # Check HTTP nodes have URL
                if node_type == "http_request":
                    if not config.get("url"):
                        validation_errors.append({
                            "type": "config",
                            "message": f"HTTP node '{node_id}' missing url",
                            "node_id": node_id,
                            "severity": "error"
                        })
                        node_issues.append({
                            "node_id": node_id,
                            "node_type": node_type,
                            "issue": "missing_config",
                            "message": "Missing url"
                        })

                # Check subworkflow nodes have workflow_id
                if node_type == "subworkflow":
                    if not config.get("workflow_id") and not config.get("workflow_slug"):
                        validation_errors.append({
                            "type": "config",
                            "message": f"Subworkflow node '{node_id}' missing workflow_id or workflow_slug",
                            "node_id": node_id,
                            "severity": "error"
                        })
                        node_issues.append({
                            "node_id": node_id,
                            "node_type": node_type,
                            "issue": "missing_config",
                            "message": "Missing workflow_id or workflow_slug"
                        })

            status = "passed" if structure_valid and not validation_errors else "failed"
            if status == "passed" and warnings:
                status = "warnings"

        except Exception as e:
            logger.error(f"Error validating workflow {workflow_id}: {e}")
            validation_errors.append({
                "type": "internal",
                "message": str(e),
                "severity": "error"
            })
            status = "error"
            structure_valid = False

        duration_ms = int((time.time() - start_time) * 1000)

        # Create test run record
        test_run = WorkflowTestRun(
            workflow_id=workflow_id,
            ecosystem_id=self.ecosystem_id,
            test_type="validation",
            status=status,
            validation_passed=len(validation_errors) == 0,
            structure_valid=structure_valid,
            validation_errors=validation_errors if validation_errors else None,
            warnings=warnings if warnings else None,
            nodes_analyzed=len(nodes) if 'nodes' in locals() else 0,
            node_issues=node_issues if node_issues else None,
            triggered_by_user_id=triggered_by_user_id,
            triggered_by_agent_id=triggered_by_agent_id,
            duration_ms=duration_ms,
        )
        self.db.add(test_run)
        self.db.commit()
        self.db.refresh(test_run)

        return test_run

    async def validate_workflow_input(
        self,
        workflow_id: int,
        input_data: Dict[str, Any],
        triggered_by_user_id: Optional[int] = None,
        triggered_by_agent_id: Optional[int] = None,
    ) -> WorkflowTestRun:
        """
        Validate input data against workflow's input schema.
        """
        start_time = time.time()

        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        validation_errors = []
        validation_passed = True

        try:
            input_schema = workflow.input_schema or {}

            if not input_schema:
                # No schema = any input is valid
                validation_passed = True
            else:
                # Validate required fields
                required_fields = input_schema.get("required", [])
                properties = input_schema.get("properties", {})

                for field in required_fields:
                    if field not in input_data:
                        validation_errors.append({
                            "type": "required",
                            "field": field,
                            "message": f"Required field '{field}' is missing",
                            "severity": "error"
                        })
                        validation_passed = False

                # Validate field types
                for field, value in input_data.items():
                    if field in properties:
                        prop_def = properties[field]
                        expected_type = prop_def.get("type")

                        if expected_type:
                            actual_type = type(value).__name__
                            type_mapping = {
                                "string": "str",
                                "integer": "int",
                                "number": ("int", "float"),
                                "boolean": "bool",
                                "array": "list",
                                "object": "dict",
                            }

                            expected_python = type_mapping.get(expected_type, expected_type)
                            if isinstance(expected_python, tuple):
                                if actual_type not in expected_python:
                                    validation_errors.append({
                                        "type": "type_mismatch",
                                        "field": field,
                                        "expected": expected_type,
                                        "actual": actual_type,
                                        "message": f"Field '{field}' expected {expected_type}, got {actual_type}",
                                        "severity": "error"
                                    })
                                    validation_passed = False
                            elif actual_type != expected_python:
                                validation_errors.append({
                                    "type": "type_mismatch",
                                    "field": field,
                                    "expected": expected_type,
                                    "actual": actual_type,
                                    "message": f"Field '{field}' expected {expected_type}, got {actual_type}",
                                    "severity": "error"
                                })
                                validation_passed = False

                # Check for unknown fields (warning only)
                warnings = []
                for field in input_data.keys():
                    if field not in properties:
                        warnings.append({
                            "type": "unknown_field",
                            "field": field,
                            "message": f"Field '{field}' not defined in schema",
                            "severity": "warning"
                        })

            status = "passed" if validation_passed else "failed"

        except Exception as e:
            logger.error(f"Error validating workflow input: {e}")
            validation_errors.append({
                "type": "internal",
                "message": str(e),
                "severity": "error"
            })
            status = "error"
            validation_passed = False
            warnings = []

        duration_ms = int((time.time() - start_time) * 1000)

        test_run = WorkflowTestRun(
            workflow_id=workflow_id,
            ecosystem_id=self.ecosystem_id,
            test_type="input_validation",
            input_data=input_data,
            status=status,
            validation_passed=validation_passed,
            validation_errors=validation_errors if validation_errors else None,
            warnings=warnings if 'warnings' in locals() and warnings else None,
            triggered_by_user_id=triggered_by_user_id,
            triggered_by_agent_id=triggered_by_agent_id,
            duration_ms=duration_ms,
        )
        self.db.add(test_run)
        self.db.commit()
        self.db.refresh(test_run)

        return test_run

    async def preview_execution(
        self,
        workflow_id: int,
        input_data: Optional[Dict[str, Any]] = None,
        triggered_by_user_id: Optional[int] = None,
        triggered_by_agent_id: Optional[int] = None,
    ) -> WorkflowTestRun:
        """
        Preview the execution path without actually running the workflow.

        Returns:
        - Expected node execution order
        - Estimated duration
        - Estimated cost
        - Potential issues
        """
        start_time = time.time()

        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        try:
            reactflow_def = workflow.reactflow_definition or {}
            nodes = reactflow_def.get("nodes", [])
            edges = reactflow_def.get("edges", [])

            # Build adjacency list
            adjacency = {}
            for node in nodes:
                adjacency[node.get("id")] = []
            for edge in edges:
                source = edge.get("source")
                target = edge.get("target")
                if source in adjacency:
                    adjacency[source].append(target)

            # Find trigger nodes
            trigger_types = ["manual_trigger", "scheduled_trigger", "webhook_trigger", "event_trigger"]
            trigger_nodes = [n.get("id") for n in nodes if n.get("data", {}).get("type") in trigger_types]

            # Traverse to build execution preview
            execution_preview = []
            visited = set()

            def traverse(node_id: str, depth: int = 0):
                if node_id in visited:
                    return
                visited.add(node_id)

                node = next((n for n in nodes if n.get("id") == node_id), None)
                if node:
                    node_type = node.get("data", {}).get("type", "unknown")
                    node_label = node.get("data", {}).get("label", node_id)

                    execution_preview.append({
                        "order": len(execution_preview) + 1,
                        "node_id": node_id,
                        "node_type": node_type,
                        "label": node_label,
                        "depth": depth,
                    })

                    for next_node in adjacency.get(node_id, []):
                        traverse(next_node, depth + 1)

            for trigger in trigger_nodes:
                traverse(trigger)

            # Estimate duration based on node types
            node_duration_estimates = {
                "agent_call": 5000,  # 5 seconds for LLM call
                "http_request": 1000,  # 1 second for HTTP
                "subworkflow": 10000,  # 10 seconds for subworkflow
                "log": 10,  # 10ms for logging
                "condition": 5,  # 5ms for condition evaluation
                "transform": 50,  # 50ms for data transform
                "delay": 0,  # Variable - use config
                "default": 100,  # 100ms default
            }

            total_estimated_ms = 0
            total_estimated_tokens = 0
            estimated_cost = Decimal("0.00")

            for step in execution_preview:
                node_type = step["node_type"]
                duration = node_duration_estimates.get(node_type, node_duration_estimates["default"])
                total_estimated_ms += duration

                # Estimate tokens for agent nodes
                if node_type == "agent_call":
                    total_estimated_tokens += 2000  # ~2k tokens per call estimate
                    estimated_cost += Decimal("0.01")  # $0.01 per agent call estimate

            # Check for issues
            warnings = []
            node_issues = []

            # Check for long estimated duration
            if total_estimated_ms > 60000:  # > 1 minute
                warnings.append({
                    "type": "performance",
                    "message": f"Estimated execution time is {total_estimated_ms/1000:.1f}s",
                    "severity": "warning"
                })

            # Check for high token usage
            if total_estimated_tokens > 10000:
                warnings.append({
                    "type": "cost",
                    "message": f"Estimated token usage is {total_estimated_tokens} tokens",
                    "severity": "warning"
                })

            status = "passed" if not warnings else "warnings"

        except Exception as e:
            logger.error(f"Error previewing workflow execution: {e}")
            execution_preview = []
            warnings = [{"type": "internal", "message": str(e), "severity": "error"}]
            status = "error"
            total_estimated_ms = 0
            estimated_cost = Decimal("0.00")
            total_estimated_tokens = 0
            node_issues = []

        duration_ms = int((time.time() - start_time) * 1000)

        test_run = WorkflowTestRun(
            workflow_id=workflow_id,
            ecosystem_id=self.ecosystem_id,
            test_type="preview",
            input_data=input_data,
            status=status,
            execution_preview=execution_preview,
            estimated_duration_ms=total_estimated_ms,
            estimated_cost_usd=estimated_cost,
            estimated_tokens=total_estimated_tokens,
            nodes_analyzed=len(nodes) if 'nodes' in locals() else 0,
            node_issues=node_issues if node_issues else None,
            warnings=warnings if warnings else None,
            triggered_by_user_id=triggered_by_user_id,
            triggered_by_agent_id=triggered_by_agent_id,
            duration_ms=duration_ms,
        )
        self.db.add(test_run)
        self.db.commit()
        self.db.refresh(test_run)

        return test_run

    async def dry_run(
        self,
        workflow_id: int,
        input_data: Dict[str, Any],
        triggered_by_user_id: Optional[int] = None,
        triggered_by_agent_id: Optional[int] = None,
    ) -> WorkflowTestRun:
        """
        Perform a complete dry-run: validation + preview.

        Combines:
        - Structure validation
        - Input validation
        - Execution preview
        - Cost estimation
        """
        start_time = time.time()

        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        # Run all validations
        all_errors = []
        all_warnings = []
        all_node_issues = []
        structure_valid = True
        validation_passed = True
        execution_preview = []
        estimated_duration_ms = 0
        estimated_cost = Decimal("0.00")
        estimated_tokens = 0

        try:
            # Structure validation
            struct_result = await self.validate_workflow_definition(
                workflow_id, triggered_by_user_id, triggered_by_agent_id
            )
            structure_valid = struct_result.structure_valid
            if struct_result.validation_errors:
                all_errors.extend(struct_result.validation_errors)
            if struct_result.warnings:
                all_warnings.extend(struct_result.warnings)
            if struct_result.node_issues:
                all_node_issues.extend(struct_result.node_issues)

            # Input validation
            input_result = await self.validate_workflow_input(
                workflow_id, input_data, triggered_by_user_id, triggered_by_agent_id
            )
            validation_passed = input_result.validation_passed
            if input_result.validation_errors:
                all_errors.extend(input_result.validation_errors)
            if input_result.warnings:
                all_warnings.extend(input_result.warnings)

            # Execution preview
            preview_result = await self.preview_execution(
                workflow_id, input_data, triggered_by_user_id, triggered_by_agent_id
            )
            execution_preview = preview_result.execution_preview
            estimated_duration_ms = preview_result.estimated_duration_ms
            estimated_cost = preview_result.estimated_cost_usd
            estimated_tokens = preview_result.estimated_tokens
            if preview_result.warnings:
                all_warnings.extend(preview_result.warnings)
            if preview_result.node_issues:
                all_node_issues.extend(preview_result.node_issues)

            # Determine overall status
            if all_errors:
                status = "failed"
            elif all_warnings:
                status = "warnings"
            else:
                status = "passed"

        except Exception as e:
            logger.error(f"Error in dry run: {e}")
            all_errors.append({"type": "internal", "message": str(e), "severity": "error"})
            status = "error"
            structure_valid = False
            validation_passed = False

        duration_ms = int((time.time() - start_time) * 1000)

        test_run = WorkflowTestRun(
            workflow_id=workflow_id,
            ecosystem_id=self.ecosystem_id,
            test_type="dry_run",
            input_data=input_data,
            status=status,
            validation_passed=validation_passed,
            structure_valid=structure_valid,
            validation_errors=all_errors if all_errors else None,
            warnings=all_warnings if all_warnings else None,
            execution_preview=execution_preview if execution_preview else None,
            estimated_duration_ms=estimated_duration_ms,
            estimated_cost_usd=estimated_cost,
            estimated_tokens=estimated_tokens,
            nodes_analyzed=len(execution_preview) if execution_preview else 0,
            node_issues=all_node_issues if all_node_issues else None,
            triggered_by_user_id=triggered_by_user_id,
            triggered_by_agent_id=triggered_by_agent_id,
            duration_ms=duration_ms,
        )
        self.db.add(test_run)
        self.db.commit()
        self.db.refresh(test_run)

        return test_run

    def inspect_workflow_nodes(
        self,
        workflow_id: int,
    ) -> Dict[str, Any]:
        """
        Inspect a workflow's node structure without creating a test record.

        Returns detailed node information for agent understanding.
        """
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        reactflow_def = workflow.reactflow_definition or {}
        nodes = reactflow_def.get("nodes", [])
        edges = reactflow_def.get("edges", [])

        # Build node details
        node_details = []
        for node in nodes:
            node_id = node.get("id")
            node_data = node.get("data", {})

            # Find connections
            incoming = [e.get("source") for e in edges if e.get("target") == node_id]
            outgoing = [e.get("target") for e in edges if e.get("source") == node_id]

            node_details.append({
                "id": node_id,
                "type": node_data.get("type"),
                "label": node_data.get("label"),
                "description": node_data.get("description"),
                "config": node_data.get("config", {}),
                "position": node.get("position"),
                "incoming_from": incoming,
                "outgoing_to": outgoing,
            })

        return {
            "workflow_id": workflow_id,
            "workflow_name": workflow.name,
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "nodes": node_details,
            "input_schema": workflow.input_schema,
            "output_schema": workflow.output_schema,
            "can_be_called_as_subworkflow": workflow.can_be_called_as_subworkflow,
        }

    def get_test_history(
        self,
        workflow_id: int,
        limit: int = 10,
    ) -> List[WorkflowTestRun]:
        """Get recent test runs for a workflow."""
        return self.db.query(WorkflowTestRun).filter(
            WorkflowTestRun.workflow_id == workflow_id,
            WorkflowTestRun.ecosystem_id == self.ecosystem_id,
        ).order_by(WorkflowTestRun.created_at.desc()).limit(limit).all()
