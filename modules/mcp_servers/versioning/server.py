"""
MCP Versioning Server Implementation

This server exposes universal entity versioning tools to AI agents
for managing version history, deployments, rollbacks, and forks.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints (destructive, confirmation, etc.)
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class VersioningServer(BaseMCPServer):
    """
    MCP Server for universal entity versioning.

    Provides tools for:
    - Creating and managing entity versions
    - Comparing versions and viewing diffs
    - Deploying versions to workspaces (dev/staging/prod)
    - Rollback support with audit trail
    - Fork/clone operations with lineage tracking
    - Settings change history
    """

    SERVER_NAME = "versioning-mcp-server"
    SERVER_VERSION = "0.1.0"
    SERVER_DESCRIPTION = "Universal entity versioning and deployment management"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the versioning server."""
        super().__init__(config)
        logger.info(f"VersioningServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    # ========================================================================
    # VERSION HISTORY TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_version_history",
        title="Get Version History",
        description="Get version history for any entity with metadata including change summaries and deployment info.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_version_history(
        self,
        entity_type: str,
        entity_id: int,
        workspace: Optional[str] = None,
        limit: int = 20
    ) -> Dict[str, Any]:
        """
        Get version history for any entity.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            workspace: Optional workspace filter (development, staging, production)
            limit: Maximum versions to return (default 20)

        Returns:
            Version history with metadata including change summaries and deployment info
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            versions = await service.get_history(entity_type, entity_id, workspace, limit)

            return {
                'entity_type': entity_type,
                'entity_id': entity_id,
                'total_versions': len(versions),
                'versions': [
                    {
                        'version_number': v.version_number,
                        'version_label': v.version_label,
                        'workspace': v.workspace,
                        'is_active': v.is_active,
                        'change_summary': v.change_summary,
                        'changed_fields': v.changed_fields,
                        'config_hash': v.config_hash[:12] + '...',
                        'created_at': v.created_at.isoformat() if v.created_at else None,
                        'created_by': v.created_by,
                        'deployed_at': v.deployed_at.isoformat() if v.deployed_at else None,
                        'deployed_by': v.deployed_by,
                    }
                    for v in versions
                ]
            }
        except Exception as e:
            logger.error(f"Error getting version history: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_version_details",
        title="Get Version Details",
        description="Get detailed information about a specific version including config snapshot and diff from previous.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_version_details(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int
    ) -> Dict[str, Any]:
        """
        Get detailed information about a specific version.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            version_number: Version number to retrieve

        Returns:
            Full version details including config snapshot and diff from previous
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db)
            version = await service.get_version(entity_type, entity_id, version_number)

            if not version:
                return {'error': f'Version {version_number} not found'}

            return {
                'version_number': version.version_number,
                'version_label': version.version_label,
                'entity_type': version.entity_type,
                'entity_slug': version.entity_slug,
                'ecosystem_id': version.ecosystem_id,
                'workspace': version.workspace,
                'is_active': version.is_active,
                'change_summary': version.change_summary,
                'changed_fields': version.changed_fields,
                'diff_from_previous': version.diff_from_previous,
                'config_snapshot': version.config_snapshot,
                'config_hash': version.config_hash,
                'git_sha': version.git_sha,
                'parent_version_id': version.parent_version_id,
                'forked_from_version_id': version.forked_from_version_id,
                'created_at': version.created_at.isoformat() if version.created_at else None,
                'created_by': version.created_by,
                'deployed_at': version.deployed_at.isoformat() if version.deployed_at else None,
                'deployed_by': version.deployed_by,
            }
        except Exception as e:
            logger.error(f"Error getting version details: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # VERSION CREATION TOOLS
    # ========================================================================

    @mcp_tool(
        name="create_version",
        title="Create Version",
        description="Create a new version snapshot of an entity. Duplicate versions are automatically deduplicated.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        version_label: Optional[str] = None,
        workspace: str = "development"
    ) -> Dict[str, Any]:
        """
        Create a new version snapshot of an entity.

        This captures the current state of the entity's configuration.
        Duplicate versions (identical config) are automatically deduplicated.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity to version
            change_summary: Description of what changed
            version_label: Optional semantic version (e.g., "1.2.0")
            workspace: Target workspace (default: development)

        Returns:
            Created version details or existing version if no changes detected
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            version = await service.create_version(
                entity_type=entity_type,
                entity_id=entity_id,
                change_summary=change_summary,
                version_label=version_label,
                workspace=workspace,
            )

            return {
                'success': True,
                'version_number': version.version_number,
                'version_label': version.version_label,
                'config_hash': version.config_hash[:12] + '...',
                'changed_fields': version.changed_fields,
                'is_active': version.is_active,
                'workspace': version.workspace,
                'message': f"Created version {version.version_number} for {entity_type}:{entity_id}"
            }
        except Exception as e:
            logger.error(f"Error creating version: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # VERSION COMPARISON TOOLS
    # ========================================================================

    @mcp_tool(
        name="compare_versions",
        title="Compare Versions",
        description="Compare two versions and show detailed diff of field changes between them.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def compare_versions(
        self,
        entity_type: str,
        entity_id: int,
        from_version: int,
        to_version: int
    ) -> Dict[str, Any]:
        """
        Compare two versions and show detailed diff.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            from_version: Starting version number
            to_version: Ending version number

        Returns:
            Detailed diff showing field changes between versions
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db)
            diff = await service.compare_versions(
                entity_type, entity_id, from_version, to_version
            )

            return {
                'entity_type': entity_type,
                'entity_id': entity_id,
                'from_version': diff.get('from_version', from_version),
                'to_version': diff.get('to_version', to_version),
                'from_label': diff.get('from_label'),
                'to_label': diff.get('to_label'),
                'type': diff.get('type', 'update'),
                'changed_fields': diff.get('changed_fields', []),
                'diff': diff.get('diff', {}),
            }
        except Exception as e:
            logger.error(f"Error comparing versions: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # DEPLOYMENT TOOLS
    # ========================================================================

    @mcp_tool(
        name="deploy_version",
        title="Deploy Version",
        description="Deploy a version to a target workspace (staging, production). Requires approval if specified.",
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def deploy_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_workspace: str = "production",
        require_approval: bool = False,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Deploy a version to a target workspace.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            version_number: Version to deploy
            target_workspace: Target workspace (staging, production)
            require_approval: Whether to require approval before activation
            notes: Optional deployment notes

        Returns:
            Deployment result with status and details
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            deployment = await service.deploy_version(
                entity_type=entity_type,
                entity_id=entity_id,
                version_number=version_number,
                target_workspace=target_workspace,
                require_approval=require_approval,
                deployment_notes=notes,
            )

            status_message = (
                f"Version {version_number} pending approval for {target_workspace}"
                if deployment.status == 'pending'
                else f"Version {version_number} deployed to {target_workspace}"
            )

            return {
                'success': True,
                'deployment_id': deployment.id,
                'status': deployment.status,
                'from_version': deployment.from_version,
                'to_version': deployment.to_version,
                'target_workspace': target_workspace,
                'deployed_at': deployment.deployed_at.isoformat() if deployment.deployed_at else None,
                'message': status_message
            }
        except Exception as e:
            logger.error(f"Error deploying version: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="rollback_entity",
        title="Rollback Entity",
        description="Rollback an entity to a previous version. Creates an audit trail with reason.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def rollback_entity(
        self,
        entity_type: str,
        entity_id: int,
        target_version: Optional[int] = None,
        workspace: str = "production",
        reason: str = ""
    ) -> Dict[str, Any]:
        """
        Rollback an entity to a previous version.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            target_version: Version to rollback to (None = previous version)
            workspace: Workspace to rollback in
            reason: Reason for rollback (required for audit)

        Returns:
            Rollback result with deployment details
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            deployment = await service.rollback(
                entity_type=entity_type,
                entity_id=entity_id,
                target_version=target_version,
                workspace=workspace,
                reason=reason,
            )

            return {
                'success': True,
                'deployment_id': deployment.id,
                'rolled_back_from': deployment.from_version,
                'rolled_back_to': deployment.to_version,
                'workspace': workspace,
                'reason': reason,
                'message': f"Rolled back from v{deployment.from_version} to v{deployment.to_version} in {workspace}"
            }
        except Exception as e:
            logger.error(f"Error rolling back entity: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="restore_from_version",
        title="Restore From Version",
        description="Restore an entity's configuration from a specific version snapshot. Updates the entity's current state.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def restore_from_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        fields: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Restore an entity's configuration from a specific version snapshot.

        This actually updates the entity's current state to match the version.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            version_number: Version to restore from
            fields: Specific fields to restore (None = all versioned fields)

        Returns:
            Restoration result
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            entity = await service.restore_from_version(
                entity_type=entity_type,
                entity_id=entity_id,
                version_number=version_number,
                fields=fields,
            )

            return {
                'success': True,
                'entity_type': entity_type,
                'entity_id': entity_id,
                'restored_from_version': version_number,
                'fields_restored': fields or 'all',
                'message': f"Restored {entity_type}:{entity_id} from version {version_number}"
            }
        except Exception as e:
            logger.error(f"Error restoring from version: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # WORKSPACE TOOLS
    # ========================================================================

    @mcp_tool(
        name="list_workspaces",
        title="List Workspaces",
        description="List available workspaces with their configuration.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_workspaces(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        List available workspaces.

        Args:
            ecosystem_id: Optional ecosystem filter

        Returns:
            List of workspaces with their configuration
        """
        from modules.database import SessionLocal
        from modules.models import Workspace

        db = SessionLocal()
        try:
            query = db.query(Workspace)
            if ecosystem_id:
                query = query.filter(Workspace.ecosystem_id == ecosystem_id)

            workspaces = query.all()

            return {
                'count': len(workspaces),
                'workspaces': [
                    {
                        'id': w.id,
                        'name': w.name,
                        'type': w.workspace_type,
                        'ecosystem_id': w.ecosystem_id,
                        'protected': w.protected,
                        'requires_approval': w.requires_approval,
                        'active_versions_count': len(w.active_versions or {}),
                        'git_branch': w.git_branch,
                        'auto_sync_enabled': w.auto_sync_enabled,
                        'linked_instance_id': w.linked_instance_id,
                    }
                    for w in workspaces
                ]
            }
        except Exception as e:
            logger.error(f"Error listing workspaces: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_active_versions",
        title="Get Active Versions",
        description="Get all active versions in a workspace for an ecosystem.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_active_versions(
        self,
        ecosystem_id: int,
        workspace: str = "production"
    ) -> Dict[str, Any]:
        """
        Get all active versions in a workspace for an ecosystem.

        Args:
            ecosystem_id: Ecosystem to query
            workspace: Target workspace (default: production)

        Returns:
            Map of entity type:slug to active version details
        """
        from modules.database import SessionLocal
        from modules.models import EntityVersion

        db = SessionLocal()
        try:
            versions = db.query(EntityVersion).filter(
                EntityVersion.ecosystem_id == ecosystem_id,
                EntityVersion.workspace == workspace,
                EntityVersion.is_active == True
            ).all()

            return {
                'ecosystem_id': ecosystem_id,
                'workspace': workspace,
                'active_count': len(versions),
                'active_versions': {
                    f"{v.entity_type}:{v.entity_slug}": {
                        'version_id': v.id,
                        'version_number': v.version_number,
                        'version_label': v.version_label,
                        'config_hash': v.config_hash[:12] + '...',
                        'deployed_at': v.deployed_at.isoformat() if v.deployed_at else None,
                        'deployed_by': v.deployed_by,
                    }
                    for v in versions
                }
            }
        except Exception as e:
            logger.error(f"Error getting active versions: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # FORK TOOLS
    # ========================================================================

    @mcp_tool(
        name="fork_entity",
        title="Fork Entity",
        description="Fork an entity version to create a new entity, maintaining lineage tracking back to the source.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def fork_entity(
        self,
        entity_type: str,
        source_entity_id: int,
        source_version: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Fork an entity version to create a new entity.

        Creates a new entity with configuration from the specified version,
        maintaining lineage tracking back to the source.

        Args:
            entity_type: Type of entity
            source_entity_id: ID of source entity
            source_version: Version to fork from
            new_slug: Slug for the new entity
            target_ecosystem_id: Target ecosystem (default: same as source)

        Returns:
            New entity and version details
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(
                db,
                user_id=self.context.get('user_id'),
                ecosystem_id=self.context.get('ecosystem_id'),
            )
            result = await service.fork_version(
                entity_type=entity_type,
                source_entity_id=source_entity_id,
                source_version=source_version,
                new_slug=new_slug,
                target_ecosystem_id=target_ecosystem_id,
            )

            return {
                'success': True,
                'new_entity_id': result['entity'].id,
                'new_entity_slug': new_slug,
                'new_version_number': result['version'].version_number,
                'forked_from': {
                    'entity_type': entity_type,
                    'entity_id': source_entity_id,
                    'version': source_version,
                    'version_id': result['forked_from'].id,
                },
                'message': f"Forked {entity_type}:{source_entity_id} v{source_version} to new entity {new_slug}"
            }
        except Exception as e:
            logger.error(f"Error forking entity: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # SETTINGS AUDIT TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_settings_history",
        title="Get Settings History",
        description="Get setting change history for an entity with timestamps and attribution.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_settings_history(
        self,
        entity_type: str,
        entity_id: int,
        setting_path: Optional[str] = None,
        limit: int = 50
    ) -> Dict[str, Any]:
        """
        Get setting change history for an entity.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            setting_path: Optional specific setting path filter
            limit: Maximum entries to return

        Returns:
            List of setting changes with timestamps and attribution
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        db = SessionLocal()
        try:
            service = VersionService(db)
            changes = await service.get_setting_history(
                entity_type=entity_type,
                entity_id=entity_id,
                setting_path=setting_path,
                limit=limit,
            )

            return {
                'entity_type': entity_type,
                'entity_id': entity_id,
                'setting_path': setting_path,
                'total_changes': len(changes),
                'changes': [
                    {
                        'id': c.id,
                        'setting_path': c.setting_path,
                        'setting_category': c.setting_category,
                        'old_value': c.old_value,
                        'new_value': c.new_value,
                        'change_source': c.change_source,
                        'change_reason': c.change_reason,
                        'changed_at': c.changed_at.isoformat() if c.changed_at else None,
                        'changed_by': c.changed_by,
                    }
                    for c in changes
                ]
            }
        except Exception as e:
            logger.error(f"Error getting settings history: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    # ========================================================================
    # DEPLOYMENT HISTORY TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_deployment_history",
        title="Get Deployment History",
        description="Get deployment history with optional filters for entity type, workspace, or status.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_deployment_history(
        self,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        workspace_id: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50
    ) -> Dict[str, Any]:
        """
        Get deployment history with optional filters.

        Args:
            entity_type: Filter by entity type
            entity_id: Filter by entity ID
            workspace_id: Filter by target workspace
            status: Filter by status (pending, deployed, rolled_back)
            limit: Maximum entries to return

        Returns:
            List of deployments with full details
        """
        from modules.database import SessionLocal
        from modules.models import Deployment
        from sqlalchemy import desc

        db = SessionLocal()
        try:
            query = db.query(Deployment)

            if entity_type:
                query = query.filter(Deployment.entity_type == entity_type)
            if entity_id:
                query = query.filter(Deployment.entity_id == entity_id)
            if workspace_id:
                query = query.filter(Deployment.target_workspace_id == workspace_id)
            if status:
                query = query.filter(Deployment.status == status)

            deployments = query.order_by(desc(Deployment.requested_at)).limit(limit).all()

            return {
                'total_deployments': len(deployments),
                'filters': {
                    'entity_type': entity_type,
                    'entity_id': entity_id,
                    'workspace_id': workspace_id,
                    'status': status,
                },
                'deployments': [
                    {
                        'id': d.id,
                        'entity_type': d.entity_type,
                        'entity_id': d.entity_id,
                        'from_version': d.from_version,
                        'to_version': d.to_version,
                        'status': d.status,
                        'target_workspace_id': d.target_workspace_id,
                        'requested_at': d.requested_at.isoformat() if d.requested_at else None,
                        'requested_by': d.requested_by,
                        'deployed_at': d.deployed_at.isoformat() if d.deployed_at else None,
                        'rollback_reason': d.rollback_reason,
                        'rolled_back_at': d.rolled_back_at.isoformat() if d.rolled_back_at else None,
                        'deployment_notes': d.deployment_notes,
                    }
                    for d in deployments
                ]
            }
        except Exception as e:
            logger.error(f"Error getting deployment history: {e}")
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="approve_deployment",
        title="Approve Deployment",
        description="Approve or reject a pending deployment using natural language reasoning. "
                    "Describe your decision and rationale - the system will interpret your intent.",
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def approve_deployment(
        self,
        deployment_id: int,
        decision_reasoning: str,
    ) -> Dict[str, Any]:
        """
        Approve or reject a pending deployment.

        Args:
            deployment_id: ID of the deployment to approve/reject
            decision_reasoning: Natural language explanation of your decision.
                Examples:
                - "Approve - the changes look good and all tests passed"
                - "Looks good, deploy it"
                - "Reject - there are breaking changes that need review"
                - "Hold off on this, the feature isn't ready"

        Returns:
            Updated deployment status
        """
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService

        if not decision_reasoning or not decision_reasoning.strip():
            return {'success': False, 'error': 'decision_reasoning is required'}

        # Interpret the decision from natural language
        approved, reason = self._interpret_approval_decision(decision_reasoning)

        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            deployment = await service.approve_deployment(
                deployment_id=deployment_id,
                approved=approved,
                reason=reason,
            )

            action = "approved and deployed" if approved else "rejected"
            return {
                'success': True,
                'deployment_id': deployment.id,
                'status': deployment.status,
                'action': action,
                'interpreted_as': 'approval' if approved else 'rejection',
                'reason': reason,
                'message': f"Deployment {deployment_id} {action}"
            }
        except Exception as e:
            logger.error(f"Error approving deployment: {e}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    def _interpret_approval_decision(self, reasoning: str) -> tuple[bool, str]:
        """
        Interpret natural language reasoning to determine approval decision.

        Returns:
            Tuple of (approved: bool, reason: str)
        """
        text = reasoning.lower().strip()

        # Clear rejection signals
        rejection_signals = [
            'reject', 'deny', 'decline', 'no', 'don\'t', 'do not',
            'hold off', 'wait', 'not ready', 'needs review', 'needs work',
            'issues', 'problems', 'concerns', 'breaking', 'fail', 'failed',
            'block', 'stop', 'cancel', 'abort', 'disapprove',
        ]

        # Clear approval signals
        approval_signals = [
            'approve', 'yes', 'accept', 'good', 'lgtm', 'looks good',
            'ship it', 'deploy', 'go ahead', 'proceed', 'ok', 'okay',
            'fine', 'great', 'perfect', 'ready', 'pass', 'passed',
        ]

        # Count signals
        rejection_count = sum(1 for signal in rejection_signals if signal in text)
        approval_count = sum(1 for signal in approval_signals if signal in text)

        # Determine decision based on signal strength
        if rejection_count > approval_count:
            return False, reasoning
        elif approval_count > 0:
            return True, reasoning
        else:
            # Default to approval if ambiguous but no rejection signals
            # (matches the previous default of approved=True)
            return True, reasoning

    # =========================================================================
    # Package Diff Tools
    # =========================================================================

    @mcp_tool(
        name="diff_entity_package",
        title="Diff Entity Package",
        description="Compare a YAML package against the current database state for any supported entity type. Shows what would change if the package were applied.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "success": {"type": "boolean"},
                "entity_type": {"type": "string"},
                "entity_slug": {"type": "string"},
                "exists_in_db": {"type": "boolean"},
                "has_changes": {"type": "boolean"},
                "summary": {"type": "string"},
                "changes": {"type": "array"},
            },
        },
    )
    async def diff_entity_package(
        self,
        entity_type: str,
        package_path: str,
        ecosystem_id: int = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Compare a YAML package against database state.

        Supports agent and job package types. Shows field-by-field comparison
        to preview what would change if the package were applied.

        Args:
            entity_type: "agent" or "job"
            package_path: Path to package directory
            ecosystem_id: Target ecosystem (required for agents)

        Returns:
            Detailed diff with changes, additions, and removals
        """
        if entity_type not in ("agent", "job"):
            return {
                "success": False,
                "error": f"Unsupported entity type: {entity_type}. Use 'agent' or 'job'.",
            }

        if entity_type == "agent" and not ecosystem_id:
            return {
                "success": False,
                "error": "ecosystem_id required for agent packages",
            }

        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
            )

            if entity_type == "agent":
                diff = service.diff_agent_package(package_path, ecosystem_id)
            else:
                diff = service.diff_job_package(package_path)

            return {
                "success": True,
                **diff.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to diff package: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="diff_all_packages",
        title="Diff All Packages",
        description="Compare all YAML packages in imports/ against the database. Useful for understanding drift between packages and deployed state.",
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "success": {"type": "boolean"},
                "agents": {"type": "array"},
                "jobs": {"type": "array"},
                "summary": {"type": "object"},
            },
        },
    )
    async def diff_all_packages(
        self,
        package_type: str = None,
        ecosystem_id: int = None,
        only_with_changes: bool = True,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Compare all packages against database state.

        Args:
            package_type: "agent", "job", or None for all
            ecosystem_id: Target ecosystem for agent comparison
            only_with_changes: If True, only include packages with differences

        Returns:
            Summary of all diffs with counts
        """
        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService
            from modules.import_package.reader import find_agent_packages, find_job_packages
            import os

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
            )

            results = {"agents": [], "jobs": []}

            # Diff agents
            if package_type in (None, "agent"):
                agents_path = os.path.join(service.packages_path, "agents")
                if os.path.exists(agents_path):
                    for reader in find_agent_packages(agents_path):
                        if reader.is_valid():
                            diff = service.diff_agent_package(
                                reader.package_path,
                                ecosystem_id,
                            )
                            if not only_with_changes or diff.has_changes:
                                results["agents"].append(diff.to_dict())

            # Diff jobs
            if package_type in (None, "job"):
                jobs_path = os.path.join(service.packages_path, "jobs")
                if os.path.exists(jobs_path):
                    for reader in find_job_packages(jobs_path):
                        if reader.is_valid():
                            diff = service.diff_job_package(reader.package_path)
                            if not only_with_changes or diff.has_changes:
                                results["jobs"].append(diff.to_dict())

            # Build summary
            agents_with_changes = sum(1 for d in results["agents"] if d.get("has_changes"))
            jobs_with_changes = sum(1 for d in results["jobs"] if d.get("has_changes"))

            return {
                "success": True,
                "agents": results["agents"],
                "jobs": results["jobs"],
                "summary": {
                    "total_agents": len(results["agents"]),
                    "agents_with_changes": agents_with_changes,
                    "total_jobs": len(results["jobs"]),
                    "jobs_with_changes": jobs_with_changes,
                    "only_with_changes": only_with_changes,
                },
            }

        except Exception as e:
            logger.error(f"Failed to diff all packages: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
        finally:
            db.close()
