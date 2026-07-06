"""
Workflow Version Manager

Manages workflow versioning, tracking changes, and enabling rollback functionality.
"""

import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import LangGraphWorkflow, WorkflowVersion, User

logger = logging.getLogger(__name__)


class WorkflowVersionManager:
    """
    Manages workflow versions and history.
    
    Features:
    - Automatic version creation on workflow updates
    - Version comparison and diff
    - Rollback to previous versions
    - Version history and audit trail
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def create_version_snapshot(
        self,
        workflow: LangGraphWorkflow,
        user: Optional[User] = None,
        change_summary: Optional[str] = None
    ) -> WorkflowVersion:
        """
        Create a snapshot of the current workflow state as a new version.
        
        Args:
            workflow: Workflow to snapshot
            user: User making the change
            change_summary: Description of what changed
        
        Returns:
            Created WorkflowVersion instance
        """
        # Mark any previous active version as inactive
        self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.is_active_version == True
        ).update({"is_active_version": False})
        
        # Create new version
        version = WorkflowVersion(
            workflow_id=workflow.id,
            version_number=workflow.version,
            reactflow_definition=workflow.reactflow_definition,
            langgraph_definition=workflow.langgraph_definition,
            created_by_user_id=user.id if user else None,
            change_summary=change_summary or f"Version {workflow.version} created",
            is_active_version=True
        )
        
        self.db.add(version)
        self.db.commit()
        self.db.refresh(version)
        
        logger.info(
            f"Created version snapshot for workflow {workflow.id}: "
            f"v{version.version_number}"
        )
        
        return version
    
    def get_version_history(
        self,
        workflow_id: int,
        limit: int = 50
    ) -> List[WorkflowVersion]:
        """
        Get version history for a workflow.
        
        Args:
            workflow_id: ID of workflow
            limit: Maximum number of versions to return
        
        Returns:
            List of WorkflowVersion instances, newest first
        """
        versions = self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow_id
        ).order_by(
            WorkflowVersion.version_number.desc()
        ).limit(limit).all()
        
        return versions
    
    def get_version(
        self,
        workflow_id: int,
        version_number: int
    ) -> Optional[WorkflowVersion]:
        """
        Get a specific version of a workflow.
        
        Args:
            workflow_id: ID of workflow
            version_number: Version number to retrieve
        
        Returns:
            WorkflowVersion instance or None if not found
        """
        version = self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number == version_number
        ).first()
        
        return version
    
    def rollback_to_version(
        self,
        workflow: LangGraphWorkflow,
        version_number: int,
        user: Optional[User] = None
    ) -> LangGraphWorkflow:
        """
        Rollback workflow to a previous version.
        
        This creates a new version (doesn't delete history) with the
        definitions from the target version.
        
        Args:
            workflow: Workflow to rollback
            version_number: Version to rollback to
            user: User performing the rollback
        
        Returns:
            Updated workflow instance
        
        Raises:
            ValueError: If target version not found
        """
        # Get target version
        target_version = self.get_version(workflow.id, version_number)
        
        if not target_version:
            raise ValueError(
                f"Version {version_number} not found for workflow {workflow.id}"
            )
        
        logger.info(
            f"Rolling back workflow {workflow.id} from v{workflow.version} "
            f"to v{version_number}"
        )
        
        # Update workflow with definitions from target version
        workflow.reactflow_definition = target_version.reactflow_definition
        workflow.langgraph_definition = target_version.langgraph_definition
        workflow.version += 1  # Increment version for rollback
        workflow.updated_at = datetime.now(timezone.utc)
        
        # Create new version snapshot documenting the rollback
        self.create_version_snapshot(
            workflow,
            user,
            f"Rolled back to version {version_number}"
        )
        
        self.db.commit()
        self.db.refresh(workflow)
        
        logger.info(
            f"Rollback complete: workflow {workflow.id} is now v{workflow.version} "
            f"(restored from v{version_number})"
        )
        
        return workflow
    
    def compare_versions(
        self,
        workflow_id: int,
        version_a: int,
        version_b: int
    ) -> Dict[str, Any]:
        """
        Compare two versions of a workflow.
        
        Args:
            workflow_id: ID of workflow
            version_a: First version number
            version_b: Second version number
        
        Returns:
            Dictionary with comparison results
        
        Raises:
            ValueError: If either version not found
        """
        v_a = self.get_version(workflow_id, version_a)
        v_b = self.get_version(workflow_id, version_b)
        
        if not v_a:
            raise ValueError(f"Version {version_a} not found")
        if not v_b:
            raise ValueError(f"Version {version_b} not found")
        
        # Basic comparison
        comparison = {
            "workflow_id": workflow_id,
            "version_a": version_a,
            "version_b": version_b,
            "created_at_a": v_a.created_at.isoformat(),
            "created_at_b": v_b.created_at.isoformat(),
            "change_summary_a": v_a.change_summary,
            "change_summary_b": v_b.change_summary,
            "differences": {
                "reactflow": self._compare_definitions(
                    v_a.reactflow_definition,
                    v_b.reactflow_definition
                ),
                "langgraph": self._compare_definitions(
                    v_a.langgraph_definition,
                    v_b.langgraph_definition
                )
            }
        }
        
        return comparison
    
    def _compare_definitions(
        self,
        def_a: Dict[str, Any],
        def_b: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Compare two workflow definitions.
        
        Returns:
            Dictionary with node count changes and other differences
        """
        # Count nodes
        nodes_a = len(def_a.get("nodes", [])) if isinstance(def_a, dict) else 0
        nodes_b = len(def_b.get("nodes", [])) if isinstance(def_b, dict) else 0
        
        # Count edges
        edges_a = len(def_a.get("edges", [])) if isinstance(def_a, dict) else 0
        edges_b = len(def_b.get("edges", [])) if isinstance(def_b, dict) else 0
        
        return {
            "nodes_changed": nodes_a != nodes_b,
            "node_count_a": nodes_a,
            "node_count_b": nodes_b,
            "node_count_diff": nodes_b - nodes_a,
            "edges_changed": edges_a != edges_b,
            "edge_count_a": edges_a,
            "edge_count_b": edges_b,
            "edge_count_diff": edges_b - edges_a,
            "identical": def_a == def_b
        }
    
    def prune_old_versions(
        self,
        workflow_id: int,
        keep_count: int = 10
    ) -> int:
        """
        Remove old versions, keeping only the most recent N versions.
        
        Args:
            workflow_id: ID of workflow
            keep_count: Number of recent versions to keep
        
        Returns:
            Number of versions deleted
        """
        versions = self.get_version_history(workflow_id, limit=9999)
        
        if len(versions) <= keep_count:
            return 0
        
        # Delete old versions (keep the most recent keep_count)
        versions_to_delete = versions[keep_count:]
        
        for version in versions_to_delete:
            self.db.delete(version)
        
        self.db.commit()
        
        logger.info(
            f"Pruned {len(versions_to_delete)} old versions for workflow {workflow_id}"
        )
        
        return len(versions_to_delete)

