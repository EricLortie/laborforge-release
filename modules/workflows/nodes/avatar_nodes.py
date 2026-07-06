"""
Avatar Workflow Nodes

Workflow nodes for avatar generation and management in LangGraph workflows.
"""

from typing import Dict, Any, Optional
from modules.workflows.nodes.base import WorkflowNode
from modules.services.sprite_avatar_service import SpriteAvatarService
from modules.database import get_db_session


class GenerateAvatarNode(WorkflowNode):
    """
    Workflow node for generating agent avatars.
    
    Inputs:
        - agent_id: ID of agent to generate avatar for
        - ecosystem_id: Ecosystem context
        - style_preferences: Optional style preferences
        - approval_required: Whether to require user approval
    
    Outputs:
        - avatar_id: ID of generated avatar
        - status: Generation status
        - design: Design details
    """
    
    node_type = "generate_avatar"
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Execute avatar generation."""
        agent_id = self.get_input(state, "agent_id")
        ecosystem_id = self.get_input(state, "ecosystem_id")
        style_preferences = self.get_input(state, "style_preferences", [])
        approval_required = self.get_input(state, "approval_required", False)
        user_id = self.get_input(state, "user_id")
        
        if not agent_id or not ecosystem_id:
            return {
                "error": "agent_id and ecosystem_id are required",
                "status": "failed"
            }
        
        async with get_db_session() as db:
            service = SpriteAvatarService(db)
            
            result = await service.execute_self_design(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                style_preferences=style_preferences or ["anime", "professional"],
                approval_required=approval_required
            )
            
        return {
            "avatar_id": result.get("avatar_id"),
            "status": result.get("status"),
            "design": result.get("design"),
            "message": result.get("message")
        }


class ApplyAvatarToAgentNode(WorkflowNode):
    """
    Workflow node for applying an avatar to an agent.
    
    Inputs:
        - agent_id: ID of agent
        - avatar_id: ID of avatar to apply
        - enable_avatar: Whether to enable the avatar
    
    Outputs:
        - success: Whether operation succeeded
        - agent_id: Agent ID
        - avatar_id: Applied avatar ID
    """
    
    node_type = "apply_avatar_to_agent"
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Execute avatar application."""
        agent_id = self.get_input(state, "agent_id")
        avatar_id = self.get_input(state, "avatar_id")
        enable_avatar = self.get_input(state, "enable_avatar", True)
        
        if not agent_id or not avatar_id:
            return {
                "success": False,
                "error": "agent_id and avatar_id are required"
            }

        # Apply avatar to agent
        from modules.database import SessionLocal
        from modules.models import Agent, AgentAvatar

        db = SessionLocal()
        try:
            # Get agent and avatar
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            avatar = db.query(AgentAvatar).filter(AgentAvatar.id == avatar_id).first()

            if not agent:
                return {"success": False, "error": f"Agent {agent_id} not found"}
            if not avatar:
                return {"success": False, "error": f"Avatar {avatar_id} not found"}

            # Deactivate other avatars for this agent
            db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == agent_id,
                AgentAvatar.id != avatar_id
            ).update({"is_active": False})

            # Activate the selected avatar and link to agent
            avatar.agent_id = agent_id
            avatar.is_active = True

            # Update agent's avatar_enabled flag
            agent.avatar_enabled = enable_avatar

            db.commit()

            return {
                "success": True,
                "agent_id": agent_id,
                "avatar_id": avatar_id,
                "avatar_enabled": enable_avatar,
                "message": f"Avatar {avatar_id} applied to agent {agent_id}"
            }
        except Exception as e:
            db.rollback()
            return {"success": False, "error": str(e)}
        finally:
            db.close()


class UpdateAvatarConfigNode(WorkflowNode):
    """
    Workflow node for updating avatar configuration.
    
    Inputs:
        - avatar_id: ID of avatar to update
        - config_updates: Dictionary of config updates
    
    Outputs:
        - success: Whether operation succeeded
        - avatar_id: Updated avatar ID
    """
    
    node_type = "update_avatar_config"
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Execute avatar config update."""
        avatar_id = self.get_input(state, "avatar_id")
        config_updates = self.get_input(state, "config_updates", {})
        
        if not avatar_id:
            return {
                "success": False,
                "error": "avatar_id is required"
            }

        # Update avatar configuration
        from modules.database import SessionLocal
        from modules.models import AgentAvatar
        from sqlalchemy.orm.attributes import flag_modified

        db = SessionLocal()
        try:
            avatar = db.query(AgentAvatar).filter(AgentAvatar.id == avatar_id).first()

            if not avatar:
                return {"success": False, "error": f"Avatar {avatar_id} not found"}

            # Merge config updates into existing config
            current_config = avatar.avatar_config or {}
            current_config.update(config_updates)
            avatar.avatar_config = current_config

            # Mark JSONB field as modified for SQLAlchemy
            flag_modified(avatar, "avatar_config")

            db.commit()

            return {
                "success": True,
                "avatar_id": avatar_id,
                "config_updates": config_updates,
                "updated_config": current_config,
                "message": f"Avatar {avatar_id} configuration updated"
            }
        except Exception as e:
            db.rollback()
            return {"success": False, "error": str(e)}
        finally:
            db.close()


class AgentSelfDesignNode(WorkflowNode):
    """
    Workflow node for agent self-design capability.
    
    This is a specialized node that allows an agent to design its own appearance
    within a workflow context.
    
    Inputs:
        - agent_id: ID of agent (can use {{current_agent_id}})
        - ecosystem_id: Ecosystem context (can use {{ecosystem_id}})
        - style_preferences: Optional style preferences
        - auto_approve: Whether to auto-approve without user input
    
    Outputs:
        - avatar_id: ID of generated avatar
        - design: Design details (description, reasoning, prompt)
        - status: pending_approval or completed
    """
    
    node_type = "agent_self_design"
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Execute agent self-design."""
        agent_id = self.get_input(state, "agent_id")
        ecosystem_id = self.get_input(state, "ecosystem_id")
        style_preferences = self.get_input(state, "style_preferences", ["anime", "professional"])
        auto_approve = self.get_input(state, "auto_approve", False)
        user_id = self.get_input(state, "user_id")
        
        if not agent_id or not ecosystem_id:
            return {
                "error": "agent_id and ecosystem_id are required",
                "status": "failed"
            }
        
        async with get_db_session() as db:
            service = AvatarSelfDesignService(db)
            
            result = await service.execute_self_design(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                user_id=user_id,
                approval_required=not auto_approve,
                style_preferences=style_preferences
            )
            
        return {
            "avatar_id": result.get("avatar_id"),
            "design": result.get("design"),
            "status": result.get("status"),
            "message": result.get("message"),
            "designed_by_agent": True
        }


# Node registry for workflow system
AVATAR_WORKFLOW_NODES = {
    "generate_avatar": GenerateAvatarNode,
    "apply_avatar_to_agent": ApplyAvatarToAgentNode,
    "update_avatar_config": UpdateAvatarConfigNode,
    "agent_self_design": AgentSelfDesignNode
}

