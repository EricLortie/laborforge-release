"""
Campaigns MCP Server

MCP tools for agents to manage campaigns, phases, artifacts, and executions.
Provides campaign orchestration capabilities to AI agents.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.database import SessionLocal
from modules.campaign_providers import (
    get_internal_campaign_client,
    CampaignStatus,
    PhaseStatus,
    CampaignType,
    GateType,
    AgentAssignmentRole,
    ArtifactType,
    TriggerType,
)
from modules.campaign_providers.base import (
    CreateCampaignRequest,
    CreatePhaseRequest,
    CreateArtifactRequest,
    AssignAgentRequest,
    HandoffType,
)

logger = logging.getLogger(__name__)


class CampaignsServer(BaseMCPServer):
    """
    MCP server providing campaign/sprint orchestration tools.

    Enables agents to:
    - List and manage campaigns
    - Create and transition phases
    - Track artifacts and deliverables
    - Manage campaign execution
    - Log progress and activities
    """

    SERVER_NAME = "campaigns-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Campaign and sprint orchestration for AI agents"

    # =========================================================================
    # Campaign Management Tools
    # =========================================================================

    @mcp_tool(
        name="list_campaigns",
        title="List Campaigns",
        description="List campaigns in the ecosystem with optional filtering",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        cacheable=True,
    )
    async def _list_campaigns(
        self,
        status: Optional[str] = None,
        campaign_type: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List campaigns with optional status and type filtering.

        Args:
            status: Filter by status (draft, scheduled, active, paused, completed, cancelled)
            campaign_type: Filter by type (marketing, sprint, publishing, research, custom)
            limit: Maximum number to return (default 20)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            status_filter = CampaignStatus(status) if status else None
            type_filter = CampaignType(campaign_type) if campaign_type else None

            campaigns = await client.list_campaigns(
                status_filter=status_filter,
                type_filter=type_filter,
                limit=limit,
            )

            return {
                "status": "success",
                "campaigns": [
                    {
                        "id": c.id,
                        "name": c.name,
                        "slug": c.slug,
                        "campaign_type": c.campaign_type.value,
                        "status": c.status.value,
                        "start_date": c.start_date.isoformat() if c.start_date else None,
                        "target_end_date": c.target_end_date.isoformat() if c.target_end_date else None,
                        "lead_agent_id": c.lead_agent_id,
                    }
                    for c in campaigns
                ],
                "count": len(campaigns),
            }

        finally:
            db.close()

    @mcp_tool(
        name="get_campaign",
        title="Get Campaign Details",
        description="Get detailed information about a specific campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _get_campaign(
        self,
        campaign_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get full details of a campaign including phases.

        Args:
            campaign_id: Campaign ID to retrieve
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            campaign = await client.get_campaign(str(campaign_id))
            if not campaign:
                return {"status": "not_found", "message": f"Campaign {campaign_id} not found"}

            phases = await client.list_phases(str(campaign_id))

            return {
                "status": "success",
                "campaign": {
                    "id": campaign.id,
                    "name": campaign.name,
                    "slug": campaign.slug,
                    "description": campaign.description,
                    "campaign_type": campaign.campaign_type.value,
                    "status": campaign.status.value,
                    "start_date": campaign.start_date.isoformat() if campaign.start_date else None,
                    "target_end_date": campaign.target_end_date.isoformat() if campaign.target_end_date else None,
                    "actual_end_date": campaign.actual_end_date.isoformat() if campaign.actual_end_date else None,
                    "visibility": campaign.visibility,
                    "lead_agent_id": campaign.lead_agent_id,
                    "settings": campaign.settings,
                },
                "phases": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "sequence_order": p.sequence_order,
                        "status": p.status.value,
                        "gate_type": p.gate_type.value,
                        "workflow_id": p.workflow_id,
                    }
                    for p in phases
                ],
            }

        finally:
            db.close()

    @mcp_tool(
        name="create_campaign",
        title="Create Campaign",
        description="Create a new campaign or sprint",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _create_campaign(
        self,
        name: str,
        campaign_type: str = "custom",
        description: Optional[str] = None,
        start_date: Optional[str] = None,
        target_end_date: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new campaign.

        Args:
            name: Campaign name
            campaign_type: Type (marketing, sprint, publishing, research, custom)
            description: Optional description
            start_date: Optional start date (YYYY-MM-DD)
            target_end_date: Optional target end date (YYYY-MM-DD)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            from datetime import date

            request = CreateCampaignRequest(
                name=name,
                campaign_type=CampaignType(campaign_type),
                description=description,
                start_date=date.fromisoformat(start_date) if start_date else None,
                target_end_date=date.fromisoformat(target_end_date) if target_end_date else None,
                lead_agent_id=agent_id,
            )

            campaign = await client.create_campaign(request)

            logger.info(f"Agent {agent_id} created campaign {campaign.id}")

            return {
                "status": "success",
                "message": f"Created campaign '{name}'",
                "campaign_id": campaign.id,
                "campaign_slug": campaign.slug,
            }

        finally:
            db.close()

    @mcp_tool(
        name="update_campaign_status",
        title="Update Campaign Status",
        description="Update the status of a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _update_campaign_status(
        self,
        campaign_id: int,
        new_status: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update a campaign's status.

        Args:
            campaign_id: Campaign ID
            new_status: New status (draft, scheduled, active, paused, completed, cancelled)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        valid_statuses = ["draft", "scheduled", "active", "paused", "completed", "cancelled"]
        if new_status not in valid_statuses:
            return {"status": "error", "error": f"Invalid status. Must be one of: {valid_statuses}"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            campaign = await client.update_campaign_status(
                str(campaign_id), CampaignStatus(new_status)
            )

            return {
                "status": "success",
                "message": f"Campaign status updated to '{new_status}'",
                "campaign_id": campaign.id,
                "campaign_status": campaign.status.value,
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Phase Management Tools
    # =========================================================================

    @mcp_tool(
        name="list_phases",
        title="List Campaign Phases",
        description="List all phases for a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _list_phases(
        self,
        campaign_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all phases for a campaign ordered by sequence.

        Args:
            campaign_id: Campaign ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            phases = await client.list_phases(str(campaign_id))

            return {
                "status": "success",
                "phases": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "sequence_order": p.sequence_order,
                        "status": p.status.value,
                        "gate_type": p.gate_type.value,
                        "planned_start_date": p.planned_start_date.isoformat() if p.planned_start_date else None,
                        "planned_end_date": p.planned_end_date.isoformat() if p.planned_end_date else None,
                        "actual_start_date": p.actual_start_date.isoformat() if p.actual_start_date else None,
                        "actual_end_date": p.actual_end_date.isoformat() if p.actual_end_date else None,
                        "workflow_id": p.workflow_id,
                        "project_id": p.project_id,
                    }
                    for p in phases
                ],
                "count": len(phases),
            }

        finally:
            db.close()

    @mcp_tool(
        name="get_current_phase",
        title="Get Current Phase",
        description="Get the currently active phase for a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _get_current_phase(
        self,
        campaign_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the current in-progress phase for a campaign.

        Args:
            campaign_id: Campaign ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            phase = await client.get_current_phase(str(campaign_id))

            if not phase:
                return {
                    "status": "success",
                    "phase": None,
                    "message": "No phase currently in progress",
                }

            return {
                "status": "success",
                "phase": {
                    "id": phase.id,
                    "name": phase.name,
                    "sequence_order": phase.sequence_order,
                    "status": phase.status.value,
                    "gate_type": phase.gate_type.value,
                    "gate_config": phase.gate_config,
                    "workflow_id": phase.workflow_id,
                    "project_id": phase.project_id,
                },
            }

        finally:
            db.close()

    @mcp_tool(
        name="create_phase",
        title="Create Phase",
        description="Create a new phase for a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _create_phase(
        self,
        campaign_id: int,
        name: str,
        sequence_order: int,
        description: Optional[str] = None,
        gate_type: str = "manual",
        workflow_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new phase for a campaign.

        Args:
            campaign_id: Campaign ID
            name: Phase name
            sequence_order: Order in campaign (1, 2, 3...)
            description: Optional description
            gate_type: Gate type (manual, auto_on_complete, approval_required, scheduled)
            workflow_id: Optional workflow to execute during phase
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            request = CreatePhaseRequest(
                campaign_id=str(campaign_id),
                name=name,
                sequence_order=sequence_order,
                description=description,
                gate_type=GateType(gate_type),
                workflow_id=workflow_id,
            )

            phase = await client.create_phase(request)

            return {
                "status": "success",
                "message": f"Created phase '{name}'",
                "phase_id": phase.id,
            }

        finally:
            db.close()

    @mcp_tool(
        name="advance_phase",
        title="Advance to Next Phase",
        description="Complete current phase and start the next one",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _advance_phase(
        self,
        campaign_id: int,
        notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Complete the current phase and start the next one.

        Args:
            campaign_id: Campaign ID
            notes: Optional notes about the transition
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            next_phase = await client.advance_phase(str(campaign_id), notes)

            if not next_phase:
                return {
                    "status": "success",
                    "message": "All phases completed - campaign finished",
                    "next_phase": None,
                }

            return {
                "status": "success",
                "message": f"Advanced to phase '{next_phase.name}'",
                "next_phase": {
                    "id": next_phase.id,
                    "name": next_phase.name,
                    "sequence_order": next_phase.sequence_order,
                },
            }

        finally:
            db.close()

    @mcp_tool(
        name="complete_phase",
        title="Complete Phase",
        description="Mark a phase as completed with optional handoff data",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _complete_phase(
        self,
        campaign_id: int,
        phase_id: int,
        handoff_data: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Complete a specific phase with optional handoff data for the next phase.

        Args:
            campaign_id: Campaign ID
            phase_id: Phase ID to complete
            handoff_data: Optional data to pass to the next phase
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            # Transition to completed
            phase = await client.transition_phase(str(phase_id), PhaseStatus.COMPLETED)

            # Create handoff if data provided and there's a next phase
            if handoff_data:
                phases = await client.list_phases(str(campaign_id))
                next_phases = [p for p in phases if p.sequence_order > phase.sequence_order]
                if next_phases:
                    await client.create_handoff(
                        campaign_id=str(campaign_id),
                        source_phase_id=str(phase_id),
                        target_phase_id=next_phases[0].id,
                        handoff_data=handoff_data,
                        handoff_type=HandoffType.MANUAL,
                    )

            return {
                "status": "success",
                "message": f"Phase '{phase.name}' marked as completed",
                "phase_id": phase.id,
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Agent Assignment Tools
    # =========================================================================

    @mcp_tool(
        name="assign_agent",
        title="Assign Agent to Campaign",
        description="Assign an agent to a campaign with a specific role",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _assign_agent(
        self,
        campaign_id: int,
        agent_id: int,
        role: str = "contributor",
        phase_id: Optional[int] = None,
        checkin_enabled: bool = False,
        checkin_interval_hours: int = 24,
        can_complete_phase: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Assign an agent to a campaign or specific phase.

        Args:
            campaign_id: Campaign ID
            agent_id: Agent ID to assign
            role: Role (lead, contributor, reviewer, observer)
            phase_id: Optional phase ID for phase-specific assignment
            checkin_enabled: Enable periodic check-ins for this agent
            checkin_interval_hours: Hours between check-ins (default 24)
            can_complete_phase: Whether agent can mark phases complete
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        valid_roles = ["lead", "contributor", "reviewer", "observer"]
        if role not in valid_roles:
            return {"status": "error", "error": f"Invalid role. Must be one of: {valid_roles}"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
            )

            request = AssignAgentRequest(
                campaign_id=str(campaign_id),
                phase_id=str(phase_id) if phase_id else None,
                agent_id=agent_id,
                role=AgentAssignmentRole(role),
                checkin_enabled=checkin_enabled,
                checkin_interval_hours=checkin_interval_hours,
                can_complete_phase=can_complete_phase,
                can_create_artifacts=True,
                can_trigger_workflows=role in ("lead", "contributor"),
            )

            assignment = await client.assign_agent(request)

            logger.info(f"Assigned agent {agent_id} to campaign {campaign_id} as {role}")

            return {
                "status": "success",
                "message": f"Assigned agent {agent_id} to campaign as {role}",
                "assignment_id": assignment.id,
                "checkin_enabled": checkin_enabled,
            }

        except Exception as e:
            logger.exception(f"Error assigning agent: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_assignments",
        title="List Campaign Assignments",
        description="List agent assignments for a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _list_assignments(
        self,
        campaign_id: int,
        phase_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List agent assignments for a campaign or phase.

        Args:
            campaign_id: Campaign ID
            phase_id: Optional phase ID to filter by
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            assignments = await client.list_assignments(
                str(campaign_id),
                str(phase_id) if phase_id else None,
            )

            return {
                "status": "success",
                "assignments": [
                    {
                        "id": a.id,
                        "agent_id": a.agent_id,
                        "role": a.role.value,
                        "phase_id": a.phase_id,
                        "checkin_enabled": a.checkin_enabled,
                        "checkin_interval_hours": a.checkin_interval_hours,
                        "can_complete_phase": a.can_complete_phase,
                    }
                    for a in assignments
                ],
                "count": len(assignments),
            }

        finally:
            db.close()

    # =========================================================================
    # Artifact Tools
    # =========================================================================

    @mcp_tool(
        name="create_artifact",
        title="Create Artifact",
        description="Create a new artifact (deliverable) for a campaign phase",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _create_artifact(
        self,
        campaign_id: int,
        name: str,
        artifact_type: str = "document",
        phase_id: Optional[int] = None,
        description: Optional[str] = None,
        content_id: Optional[int] = None,
        resource_url: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create an artifact for tracking deliverables.

        Args:
            campaign_id: Campaign ID
            name: Artifact name
            artifact_type: Type (document, code, dataset, media, report, other)
            phase_id: Optional phase ID
            description: Optional description
            content_id: Optional content ID reference
            resource_url: Optional external URL
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            request = CreateArtifactRequest(
                campaign_id=str(campaign_id),
                name=name,
                artifact_type=ArtifactType(artifact_type),
                phase_id=str(phase_id) if phase_id else None,
                description=description,
                content_id=content_id,
                resource_url=resource_url,
            )

            artifact = await client.create_artifact(request)

            return {
                "status": "success",
                "message": f"Created artifact '{name}'",
                "artifact_id": artifact.id,
            }

        finally:
            db.close()

    @mcp_tool(
        name="list_artifacts",
        title="List Artifacts",
        description="List artifacts for a campaign or phase",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _list_artifacts(
        self,
        campaign_id: int,
        phase_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List artifacts for a campaign or specific phase.

        Args:
            campaign_id: Campaign ID
            phase_id: Optional phase ID to filter by
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            artifacts = await client.list_artifacts(
                str(campaign_id),
                str(phase_id) if phase_id else None,
            )

            return {
                "status": "success",
                "artifacts": [
                    {
                        "id": a.id,
                        "name": a.name,
                        "artifact_type": a.artifact_type.value,
                        "status": a.status.value,
                        "content_id": a.content_id,
                        "resource_url": a.resource_url,
                        "phase_id": a.phase_id,
                    }
                    for a in artifacts
                ],
                "count": len(artifacts),
            }

        finally:
            db.close()

    # =========================================================================
    # Execution Tools
    # =========================================================================

    @mcp_tool(
        name="get_execution_status",
        title="Get Execution Status",
        description="Get the current execution status of a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
    )
    async def _get_execution_status(
        self,
        campaign_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get current execution status including phase and state.

        Args:
            campaign_id: Campaign ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            execution = await client.get_current_execution(str(campaign_id))

            if not execution:
                return {
                    "status": "success",
                    "execution": None,
                    "message": "No active execution",
                }

            return {
                "status": "success",
                "execution": {
                    "id": execution.id,
                    "status": execution.status.value,
                    "current_phase_id": execution.current_phase_id,
                    "trigger_type": execution.trigger_type.value,
                    "started_at": execution.started_at.isoformat() if execution.started_at else None,
                    "execution_state": execution.execution_state,
                },
            }

        finally:
            db.close()

    @mcp_tool(
        name="start_campaign",
        title="Start Campaign Execution",
        description="Start executing a campaign",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _start_campaign(
        self,
        campaign_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Start campaign execution, activating the first phase.

        Args:
            campaign_id: Campaign ID to start
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            execution = await client.start_execution(
                campaign_id=str(campaign_id),
                trigger_type=TriggerType.MANUAL,
                triggered_by_agent_id=agent_id,
            )

            return {
                "status": "success",
                "message": "Campaign execution started",
                "execution_id": execution.id,
                "current_phase_id": execution.current_phase_id,
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="log_progress",
        title="Log Progress",
        description="Log a progress update for a campaign or phase",
        estimated_duration=DurationEstimate.FAST,
        read_only=False,
    )
    async def _log_progress(
        self,
        campaign_id: int,
        message: str,
        phase_id: Optional[int] = None,
        activity_metadata: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Log a progress update or milestone for a campaign.

        Args:
            campaign_id: Campaign ID
            message: Progress message
            phase_id: Optional phase ID
            activity_metadata: Optional additional metadata
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            client = get_internal_campaign_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

            await client.log_activity(
                campaign_id=str(campaign_id),
                activity_type="progress_logged",
                phase_id=str(phase_id) if phase_id else None,
                new_value=message,
                actor_agent_id=agent_id,
                activity_metadata=activity_metadata,
            )

            return {
                "status": "success",
                "message": "Progress logged",
            }

        finally:
            db.close()

    # =========================================================================
    # Helper Methods
    # =========================================================================

