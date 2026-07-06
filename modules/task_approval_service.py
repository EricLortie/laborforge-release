"""
Task Approval Service

Handles task approval workflows including:
- Auto-approval for low-risk tasks
- Agent approval using Judge Agent or Ethicist Agent
- Manual approval for high-risk tasks
- Ethical review integration
"""

import asyncio
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
import uuid
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.database import get_db
from modules.models import (
    Task,
    TaskApproval,
    EcosystemTaskApprovalRule,
    Agent,
    User,
    Ecosystem,
    Conversation,
    Message,
)
from modules.log_handlers_utils import get_logger
from modules.constants import SYSTEM_USER_ID, get_system_user_or_raise

logger = get_logger(__name__)


class TaskApprovalService:
    """Service for handling task approval workflows."""
    
    def __init__(self):
        self.logger = get_logger(__name__)
    
    async def process_task_approval(
        self, 
        task_id: str, 
        task_type: str, 
        action_type: str, 
        ecosystem_id: int,
        db: Session
    ) -> Dict[str, Any]:
        """
        Process task approval based on ecosystem rules.
        
        Returns:
            Dict with approval status and details
        """
        try:
            # Get approval rule for this task type and action
            approval_rule = db.query(EcosystemTaskApprovalRule).filter(
                and_(
                    EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id,
                    EcosystemTaskApprovalRule.task_type == task_type,
                    EcosystemTaskApprovalRule.action_type == action_type,
                    EcosystemTaskApprovalRule.is_active == True
                )
            ).first()
            
            if not approval_rule:
                # Default to auto-approval if no rule exists
                return await self._auto_approve_task(task_id, ecosystem_id, db)
            
            # Process based on approval level
            if approval_rule.approval_level == "auto":
                return await self._auto_approve_task(task_id, ecosystem_id, db)
            elif approval_rule.approval_level == "agent":
                return await self._agent_approve_task(
                    task_id, ecosystem_id, approval_rule, db
                )
            elif approval_rule.approval_level == "manual":
                return await self._manual_approve_task(task_id, ecosystem_id, db)
            else:
                # Default to auto-approval
                return await self._auto_approve_task(task_id, ecosystem_id, db)
                
        except Exception as e:
            self.logger.error(f"Error processing task approval for {task_id}: {e}")
            # Default to auto-approval on error
            return await self._auto_approve_task(task_id, ecosystem_id, db)
    
    async def _auto_approve_task(
        self, 
        task_id: str, 
        ecosystem_id: int, 
        db: Session
    ) -> Dict[str, Any]:
        """Auto-approve a task."""
        # Create approval record
        approval = TaskApproval(
            task_id=task_id,
            ecosystem_id=ecosystem_id,
            approval_status="auto_approved",
            approval_level="auto",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        db.add(approval)
        
        # Update task status
        task = db.query(Task).filter(Task.task_id == task_id).first()
        if task:
            task.status = "approved"
            task.approval_status = "auto_approved"
        
        db.commit()
        
        self.logger.info(f"Task {task_id} auto-approved")
        
        return {
            "task_id": task_id,
            "approval_status": "auto_approved",
            "approval_level": "auto",
            "message": "Task auto-approved"
        }
    
    async def _agent_approve_task(
        self, 
        task_id: str, 
        ecosystem_id: int, 
        approval_rule: EcosystemTaskApprovalRule,
        db: Session
    ) -> Dict[str, Any]:
        """Use an agent to approve a task."""
        try:
            # Get the approval agent
            approval_agent = db.query(Agent).filter(
                Agent.id == approval_rule.approval_agent_id
            ).first()
            
            if not approval_agent:
                self.logger.error(f"Approval agent {approval_rule.approval_agent_id} not found")
                return await self._auto_approve_task(task_id, ecosystem_id, db)
            
            # Get the task details
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if not task:
                raise ValueError(f"Task {task_id} not found")
            
            # Create approval record
            approval = TaskApproval(
                task_id=task_id,
                ecosystem_id=ecosystem_id,
                approval_status="pending",
                approval_level="agent",
                approval_agent_id=approval_agent.id,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc)
            )
            db.add(approval)
            db.commit()
            db.refresh(approval)
            
            # Prepare approval prompt
            approval_prompt = self._build_approval_prompt(task, approval_rule)
            
            # Get agent response
            agent_response = await self._get_agent_approval(
                approval_agent, approval_prompt, db
            )
            
            # Process agent decision
            is_approved = self._parse_agent_decision(agent_response)
            
            # Update approval record
            approval.approval_status = "approved" if is_approved else "rejected"
            approval.approval_message = agent_response
            approval.approved_at = datetime.now(timezone.utc)
            approval.updated_at = datetime.now(timezone.utc)
            
            # Update task status
            task.status = "approved" if is_approved else "rejected"
            task.approval_status = "approved" if is_approved else "rejected"
            
            db.commit()
            
            self.logger.info(f"Task {task_id} agent-{'approved' if is_approved else 'rejected'}")
            
            return {
                "task_id": task_id,
                "approval_status": "approved" if is_approved else "rejected",
                "approval_level": "agent",
                "approval_agent_id": approval_agent.id,
                "approval_message": agent_response,
                "is_approved": is_approved
            }
            
        except Exception as e:
            self.logger.error(f"Error in agent approval for task {task_id}: {e}")
            return await self._auto_approve_task(task_id, ecosystem_id, db)
    
    async def _manual_approve_task(
        self, 
        task_id: str, 
        ecosystem_id: int, 
        db: Session
    ) -> Dict[str, Any]:
        """Create a manual approval request."""
        # Create approval record
        approval = TaskApproval(
            task_id=task_id,
            ecosystem_id=ecosystem_id,
            approval_status="pending",
            approval_level="manual",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        db.add(approval)
        
        # Update task status
        task = db.query(Task).filter(Task.task_id == task_id).first()
        if task:
            task.status = "pending_approval"
            task.approval_status = "pending"
        
        db.commit()
        
        self.logger.info(f"Task {task_id} requires manual approval")
        
        return {
            "task_id": task_id,
            "approval_status": "pending",
            "approval_level": "manual",
            "message": "Task requires manual approval"
        }
    
    def _build_approval_prompt(self, task: Task, approval_rule: EcosystemTaskApprovalRule) -> str:
        """Build the approval prompt for the agent."""
        base_prompt = approval_rule.system_prompt or """You are a task approval agent. Your job is to review tasks and determine if they should be approved or rejected.

Consider the following factors:
- Task safety and security
- Resource usage and cost
- Impact on the ecosystem
- Compliance with policies
- Potential risks

Respond with either "APPROVE" or "REJECT" followed by your reasoning."""
        
        task_details = f"""
Task Details:
- Task ID: {task.task_id}
- Action: {task.action_type}
- Description: {task.description}
- Created by: {task.created_by}
- Scheduled for: {task.scheduled_for}
- Input data: {task.input_data}
"""
        
        return f"{base_prompt}\n\n{task_details}\n\nDecision:"
    
    async def _get_agent_approval(
        self, 
        agent: Agent, 
        prompt: str, 
        db: Session
    ) -> str:
        """Get approval decision from an agent."""
        try:
            from modules.conversations.graph_executor import ConversationGraphExecutor
            
            conversation = Conversation(
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                title=f"Task Approval - {datetime.now(timezone.utc)}",
                status="active",
                created_by_user_id=SYSTEM_USER_ID,
                message_count=0,
                total_tokens=0,
                langgraph_thread_id=str(uuid.uuid4()),
            )
            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            system_user = get_system_user_or_raise(db)

            executor = ConversationGraphExecutor(db)
            async for _chunk in executor.execute_turn(
                conversation=conversation,
                user_message=prompt,
                user=system_user,
                metadata={"task_approval": True, "approval_type": "agent_review"},
            ):
                pass

            agent_msg = (
                db.query(Message)
                .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                .order_by(Message.created_at.desc())
                .first()
            )
            return agent_msg.content if agent_msg else "APPROVE - No response generated"
            
        except Exception as e:
            self.logger.error(f"Error getting agent approval: {e}")
            return "APPROVE - Auto-approved due to error"
    
    def _parse_agent_decision(self, response: str) -> bool:
        """Parse the agent's decision from their response."""
        response_lower = response.lower().strip()
        
        # Look for clear approval/rejection indicators
        if any(word in response_lower for word in ["approve", "approved", "yes", "accept", "allow"]):
            return True
        elif any(word in response_lower for word in ["reject", "rejected", "no", "deny", "block"]):
            return False
        else:
            # Default to approve if unclear
            self.logger.warning(f"Unclear agent decision: {response}, defaulting to approve")
            return True
    
    async def get_ethical_review(
        self, 
        task_id: str, 
        ethicist_agent_id: int,
        db: Session
    ) -> Dict[str, Any]:
        """Get ethical review from Ethicist Agent (non-blocking)."""
        try:
            ethicist_agent = db.query(Agent).filter(Agent.id == ethicist_agent_id).first()
            if not ethicist_agent:
                return {"error": "Ethicist agent not found"}
            
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if not task:
                return {"error": "Task not found"}
            
            # Build ethical review prompt
            ethical_prompt = f"""You are an ethical review agent. Please provide an ethical analysis of this task:

Task ID: {task.task_id}
Description: {task.description}
Action: {task.action_type}

Please consider:
- Ethical implications
- Potential harm or benefit
- Fairness and bias
- Privacy concerns
- Societal impact

Provide your ethical analysis (this is for review only, not for blocking the task):"""
            
            # Get ethical review
            ethical_response = await self._get_agent_approval(ethicist_agent, ethical_prompt, db)
            
            # Update task approval record with ethical review
            task_approval = db.query(TaskApproval).filter(TaskApproval.task_id == task_id).first()
            if task_approval:
                task_approval.ethical_review_agent_id = ethicist_agent.id
                task_approval.ethical_review_message = ethical_response
                task_approval.updated_at = datetime.now(timezone.utc)
                db.commit()
            
            return {
                "task_id": task_id,
                "ethical_review": ethical_response,
                "ethicist_agent_id": ethicist_agent.id
            }
            
        except Exception as e:
            self.logger.error(f"Error getting ethical review for task {task_id}: {e}")
            return {"error": str(e)}


# Global instance
task_approval_service = TaskApprovalService() 