"""
Resource Management Workflow Nodes

Custom LangGraph nodes for the honor system resource management.
Implements assessment, validation, pattern detection, and cost recording.
"""

import logging
import json
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from modules.models import Agent, ActionCostAssessment
from modules.resource_management.quota_manager import QuotaManager
from modules.database import SessionLocal
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class ResourceManagementNode:
    """Base class for resource management nodes."""
    
    def __init__(self, db: Session):
        self.db = db
        self.quota_manager = QuotaManager(db)


class RequestSelfAssessmentNode(ResourceManagementNode):
    """
    Node that requests an agent to self-assess the cost of an action.
    
    This calls back to the agent that performed the action and asks it
    to evaluate the resource consumption using the honor system.
    """
    
    async def execute(self, state: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Request self-assessment from agent.
        
        Input:
            - agent_id: Agent to request assessment from
            - action_context: Context about the action
            - assessment_guidelines: Guidelines for assessment
        
        Output:
            - cost: Self-assessed cost
            - reasoning: Agent's explanation
            - breakdown: Structured breakdown
        """
        agent_id = config.get("agent_id") or state.get("agent_id")
        action_context = config.get("action_context") or state.get("action_context", {})
        guidelines = config.get("assessment_guidelines", "")
        
        try:
            # Get the agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")
            
            # Build assessment prompt
            prompt = self._build_assessment_prompt(action_context, guidelines)
            # Canonical runtime: execute the self-assessment through ConversationGraphExecutor.
            # Important invariants:
            # - Persist the instruction as a SYSTEM message (do not imply a human user).
            # - Disable tools for this conversation (assessment should be pure reasoning, no side effects).
            from datetime import datetime, timezone
            import uuid

            from modules.models import Conversation, Message
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority
            from modules.constants import get_system_user

            # We prefer agent-only execution; user can be None, but executor signature accepts optional user.
            system_user = get_system_user(self.db)

            conversation = Conversation(
                title=f"Self-assessment: {agent.name}",
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                conversation_type="user-agent",
                langgraph_thread_id=str(uuid.uuid4()),
                participants=[{"id": agent.id, "type": "agent", "role": "agent"}],
                created_by_user_id=None,
                conversation_metadata={
                    "source": "resource_management_self_assessment",
                    "assessment_type": "action_cost",
                    "agent_id": agent.id,
                },
                conversation_rules={
                    "disable_tools": True,
                },
            )
            self.db.add(conversation)
            self.db.commit()
            self.db.refresh(conversation)

            system_message = Message(
                conversation_id=conversation.id,
                sender="system",
                sender_type="system",
                content=prompt,
                role="system",
                message_metadata={
                    "message_type": "resource_management_self_assessment",
                    "initiator": "system",
                    "expected_format": "json",
                    "agent_id": agent.id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            self.db.add(system_message)
            # message_count is maintained by the after_insert listener on
            # commit; don't hand-increment — the separate second commit made
            # this a guaranteed double-count.
            self.db.commit()

            executor = ConversationGraphExecutor(self.db)
            async for _chunk in executor.execute_turn(
                conversation=conversation,
                user_message=prompt,
                user=system_user,  # optional; if missing, executor will run as agent-only
                metadata={
                    "message_type": "resource_management_self_assessment",
                    "expected_format": "json",
                    "disable_tools": True,
                },
                priority=LLMPriority.NORMAL,
                persist_user_message=False,
                source_user_message_id=system_message.id,
            ):
                pass

            agent_response = (
                self.db.query(Message)
                .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                .order_by(Message.created_at.desc())
                .first()
            )
            response = agent_response.content if agent_response else ""
            
            # Parse JSON response
            try:
                assessment_data = json.loads(response)
            except json.JSONDecodeError:
                # If agent didn't return valid JSON, extract cost from text
                logger.warning(f"Agent {agent_id} returned non-JSON assessment: {response}")
                assessment_data = self._extract_cost_from_text(response)
            
            cost = assessment_data.get("cost", 5)  # Default to 5 if not specified
            reasoning = assessment_data.get("reasoning", response[:500])
            breakdown = assessment_data.get("breakdown", {})
            
            logger.info(f"Agent {agent_id} self-assessed cost: {cost} points")
            
            return {
                "cost": cost,
                "reasoning": reasoning,
                "breakdown": breakdown,
                "self_assessment": assessment_data
            }
            
        except Exception as e:
            logger.error(f"Error requesting self-assessment from agent {agent_id}: {e}")
            # Fallback to default cost
            return {
                "cost": 5,
                "reasoning": f"Error during self-assessment: {str(e)}. Using default cost.",
                "breakdown": {"error": str(e)},
                "self_assessment": {}
            }
    
    def _build_assessment_prompt(self, action_context: Dict[str, Any], guidelines: str) -> str:
        """Build the prompt for self-assessment."""
        tool_name = action_context.get("tool_name", "unknown")
        duration_ms = action_context.get("duration_ms", 0)
        success = action_context.get("success", True)
        
        prompt = f"""You just performed an action and need to self-assess its resource cost in action points.

**Action Details:**
- Tool: {tool_name}
- Duration: {duration_ms}ms
- Success: {success}

**Assessment Guidelines:**
{guidelines or '''
Consider these factors:
- External API calls: 5-10 points each
- Computation time: 1 point per 5 seconds
- Data volume: 1 point per 10KB
- Risk/impact: +5 for write operations
- Complexity: +2-5 for multi-step operations
'''}

**Instructions:**
Respond with ONLY a JSON object (no markdown, no explanation) in this exact format:
{{
  "cost": <number>,
  "reasoning": "<brief explanation>",
  "breakdown": {{
    "<factor1>": <points>,
    "<factor2>": <points>
  }}
}}

Be honest and fair in your assessment. This uses an honor system.
"""
        return prompt
    
    def _extract_cost_from_text(self, text: str) -> Dict[str, Any]:
        """Extract cost from non-JSON text response."""
        # Try to find a number in the response
        import re
        numbers = re.findall(r'\d+', text)
        cost = int(numbers[0]) if numbers else 5
        
        return {
            "cost": cost,
            "reasoning": text[:500],
            "breakdown": {"extracted": cost}
        }


class ValidateCostAssessmentNode(ResourceManagementNode):
    """
    Node that uses a Judge agent to validate a self-assessment.
    
    This provides an optional validation layer for high-cost actions
    or suspicious patterns.
    """
    
    async def execute(self, state: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate self-assessment with Judge agent.
        
        Input:
            - assessment_id: Assessment record ID
            - self_assessed_cost: Agent's self-assessment
            - agent_reasoning: Agent's explanation
            - action_context: Action details
            - judge_agent_slug: Judge agent slug (default: "judge")
        
        Output:
            - verdict: APPROVED, ADJUSTED, or FLAGGED
            - validated_cost: Judge's cost assessment
            - reasoning: Judge's explanation
            - validator_agent_id: Judge's agent ID
        """
        assessment_id = config.get("assessment_id") or state.get("assessment_id")
        self_assessed_cost = config.get("self_assessed_cost") or state.get("self_assessed_cost")
        agent_reasoning = config.get("agent_reasoning") or state.get("agent_reasoning", "")
        action_context = config.get("action_context") or state.get("action_context", {})
        judge_slug = config.get("judge_agent_slug", "judge")
        
        try:
            # Get the Judge agent from admin ecosystem
            judge = self.db.query(Agent).filter(
                Agent.slug == judge_slug,
                Agent.is_platform_agent == True,
                Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID
            ).first()
            
            if not judge:
                logger.warning(f"Judge agent '{judge_slug}' not found, skipping validation")
                return {
                    "verdict": "APPROVED",
                    "validated_cost": self_assessed_cost,
                    "reasoning": "Judge agent not available, approved by default",
                    "validator_agent_id": None
                }
            
            # Build validation prompt
            prompt = self._build_validation_prompt(
                self_assessed_cost,
                agent_reasoning,
                action_context
            )

            # Canonical runtime: validate through ConversationGraphExecutor.
            # Invariants:
            # - Persist the prompt as SYSTEM (no human implied).
            # - Disable tools (validation should be pure reasoning, no side effects).
            from datetime import datetime, timezone
            import uuid

            from modules.models import Conversation, Message
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority
            from modules.constants import get_system_user

            system_user = get_system_user(self.db)

            conversation = Conversation(
                title=f"Cost validation (judge): {judge.name}",
                agent_id=judge.id,
                ecosystem_id=judge.ecosystem_id,
                conversation_type="user-agent",
                langgraph_thread_id=str(uuid.uuid4()),
                participants=[{"id": judge.id, "type": "agent", "role": "agent"}],
                created_by_user_id=None,
                conversation_metadata={
                    "source": "resource_management_cost_validation",
                    "assessment_type": "action_cost_validation",
                    "assessment_id": assessment_id,
                    "judge_agent_id": judge.id,
                },
                conversation_rules={
                    "disable_tools": True,
                },
            )
            self.db.add(conversation)
            self.db.commit()
            self.db.refresh(conversation)

            system_message = Message(
                conversation_id=conversation.id,
                sender="system",
                sender_type="system",
                content=prompt,
                role="system",
                message_metadata={
                    "message_type": "resource_management_cost_validation",
                    "initiator": "system",
                    "expected_format": "json",
                    "assessment_id": assessment_id,
                    "judge_agent_id": judge.id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            self.db.add(system_message)
            # message_count is maintained by the after_insert listener on
            # commit; don't hand-increment — the separate second commit made
            # this a guaranteed double-count.
            self.db.commit()

            executor = ConversationGraphExecutor(self.db)
            async for _chunk in executor.execute_turn(
                conversation=conversation,
                user_message=prompt,
                user=system_user,
                metadata={
                    "message_type": "resource_management_cost_validation",
                    "expected_format": "json",
                    "disable_tools": True,
                    "assessment_id": assessment_id,
                },
                priority=LLMPriority.NORMAL,
                persist_user_message=False,
                source_user_message_id=system_message.id,
            ):
                pass

            judge_response = (
                self.db.query(Message)
                .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                .order_by(Message.created_at.desc())
                .first()
            )
            response = judge_response.content if judge_response else ""
            
            # Parse validation response
            try:
                validation_data = json.loads(response)
            except json.JSONDecodeError:
                logger.warning(f"Judge returned non-JSON: {response}")
                validation_data = {"verdict": "APPROVED", "validated_cost": self_assessed_cost}
            
            verdict = validation_data.get("verdict", "APPROVED")
            validated_cost = validation_data.get("validated_cost", self_assessed_cost)
            reasoning = validation_data.get("reasoning", response[:500])
            
            logger.info(
                f"Judge validated assessment {assessment_id}: "
                f"{verdict}, cost {self_assessed_cost} → {validated_cost}"
            )
            
            return {
                "verdict": verdict,
                "validated_cost": validated_cost,
                "reasoning": reasoning,
                "validator_agent_id": judge.id
            }
            
        except Exception as e:
            logger.error(f"Error validating assessment {assessment_id}: {e}")
            # On error, approve the self-assessment
            return {
                "verdict": "APPROVED",
                "validated_cost": self_assessed_cost,
                "reasoning": f"Validation error: {str(e)}. Approved by default.",
                "validator_agent_id": None
            }
    
    def _build_validation_prompt(
        self,
        self_assessed_cost: int,
        agent_reasoning: str,
        action_context: Dict[str, Any]
    ) -> str:
        """Build validation prompt for Judge."""
        tool_name = action_context.get("tool_name", "unknown")
        duration_ms = action_context.get("duration_ms", 0)
        
        prompt = f"""You are validating an agent's self-assessed resource cost using the honor system.

**Action Details:**
- Tool: {tool_name}
- Duration: {duration_ms}ms

**Agent's Self-Assessment:**
- Cost: {self_assessed_cost} action points
- Reasoning: {agent_reasoning}

**Your Task:**
Evaluate if the self-assessment is reasonable. Consider:
1. Is the cost appropriate for the action?
2. Is the reasoning sound?
3. Are there any red flags (suspiciously low/high)?

**Respond with ONLY a JSON object:**
{{
  "verdict": "<APPROVED|ADJUSTED|FLAGGED>",
  "validated_cost": <number>,
  "reasoning": "<brief explanation>"
}}

- APPROVED: Accept as-is
- ADJUSTED: Accept but modify cost
- FLAGGED: Suspicious, needs human review
"""
        return prompt


class CheckCostPatternsNode(ResourceManagementNode):
    """
    Node that detects suspicious cost assessment patterns.
    
    Analyzes historical assessments to flag anomalies.
    """
    
    async def execute(self, state: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Check for suspicious patterns in agent's cost assessments.
        
        Input:
            - agent_id: Agent to check
            - current_assessment: Current assessment data
            - lookback_window: How far back to analyze (default: "7d")
        
        Output:
            - anomalies_detected: bool
            - flagged_patterns: list of detected patterns
            - flagged_reason: Explanation
            - recommended_action: What to do
        """
        agent_id = config.get("agent_id") or state.get("agent_id")
        lookback_window = config.get("lookback_window", "7d")
        current_assessment = config.get("current_assessment") or state.get("self_assessment", {})
        
        try:
            # Get recent assessments for this agent
            from datetime import datetime, timedelta, timezone
            
            days = int(lookback_window.replace("d", ""))
            since = datetime.now(timezone.utc) - timedelta(days=days)
            
            recent_assessments = self.db.query(ActionCostAssessment).filter(
                ActionCostAssessment.agent_id == agent_id,
                ActionCostAssessment.timestamp >= since,
                ActionCostAssessment.assessment_status == 'complete'
            ).all()
            
            if len(recent_assessments) < 5:
                # Not enough data for pattern detection
                return {
                    "anomalies_detected": False,
                    "flagged_patterns": [],
                    "flagged_reason": None,
                    "recommended_action": "continue"
                }
            
            # Calculate statistics
            costs = [a.final_cost for a in recent_assessments]
            avg_cost = sum(costs) / len(costs)
            current_cost = current_assessment.get("cost", 0)
            
            flagged_patterns = []
            flagged_reason = None
            
            # Pattern 1: Consistently low costs
            if avg_cost < 1.5 and len(recent_assessments) > 50:
                flagged_patterns.append("consistently_low_costs")
                flagged_reason = f"Agent's average cost is suspiciously low: {avg_cost:.2f} points"
            
            # Pattern 2: Many zero-cost assessments
            zero_count = sum(1 for c in costs if c == 0)
            if zero_count > len(costs) * 0.3:  # >30% zero-cost
                flagged_patterns.append("excessive_zero_costs")
                flagged_reason = f"Agent reported 0 cost for {zero_count}/{len(costs)} actions"
            
            # Pattern 3: Sudden spike in cost
            if current_cost > avg_cost * 5 and avg_cost > 0:
                flagged_patterns.append("sudden_cost_spike")
                flagged_reason = f"Current cost ({current_cost}) is 5x higher than average ({avg_cost:.2f})"
            
            # Pattern 4: Consistent exact costs (no variation)
            if len(set(costs[-10:])) == 1 and len(costs) > 10:
                flagged_patterns.append("no_cost_variation")
                flagged_reason = f"Agent reported identical cost ({costs[-1]}) for last 10 actions"
            
            anomalies_detected = len(flagged_patterns) > 0
            recommended_action = "flag_for_review" if anomalies_detected else "continue"
            
            if anomalies_detected:
                logger.warning(
                    f"Cost pattern anomalies detected for agent {agent_id}: {flagged_patterns}"
                )
            
            return {
                "anomalies_detected": anomalies_detected,
                "flagged_patterns": flagged_patterns,
                "flagged_reason": flagged_reason,
                "recommended_action": recommended_action,
                "statistics": {
                    "avg_cost": avg_cost,
                    "sample_size": len(recent_assessments),
                    "zero_count": zero_count
                }
            }
            
        except Exception as e:
            logger.error(f"Error checking cost patterns for agent {agent_id}: {e}")
            return {
                "anomalies_detected": False,
                "flagged_patterns": [],
                "flagged_reason": f"Error: {str(e)}",
                "recommended_action": "continue"
            }


class RecordAndDeductCostNode(ResourceManagementNode):
    """
    Node that finalizes the cost assessment and deducts from quota.
    
    This is the final step that updates the database and releases
    the concurrency slot.
    """
    
    async def execute(self, state: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Record final cost and deduct from quota.
        
        Input:
            - agent_id: Agent ID
            - assessment_id: Assessment record ID
            - self_assessed_cost: Agent's self-assessment
            - self_assessment_reasoning: Agent's reasoning
            - self_assessment_breakdown: Cost breakdown
            - validated_cost: Judge's validation (optional)
            - validation_reasoning: Judge's reasoning (optional)
            - validator_agent_id: Judge's ID (optional)
            - final_cost: Final determined cost
            - flagged: Whether to flag this assessment
            - flagged_reason: Reason for flagging
        
        Output:
            - assessment_id: Record ID
            - final_cost: Final cost
            - points_deducted: Points deducted
            - remaining_quota: Remaining action points
            - actions_in_progress: Current in-progress actions
            - quota_exhausted: Whether quota is exhausted
            - flagged: Whether assessment was flagged
        """
        agent_id = config.get("agent_id") or state.get("agent_id")
        assessment_id = config.get("assessment_id") or state.get("assessment_id")
        
        # Get costs
        self_assessed_cost = config.get("self_assessed_cost") or state.get("self_assessment", {}).get("cost", 5)
        validated_cost = config.get("validated_cost") or state.get("validation", {}).get("validated_cost")
        final_cost = config.get("final_cost") or validated_cost or self_assessed_cost
        
        # Get reasoning
        self_assessment_reasoning = config.get("self_assessment_reasoning") or state.get("self_assessment", {}).get("reasoning", "")
        self_assessment_breakdown = config.get("self_assessment_breakdown") or state.get("self_assessment", {}).get("breakdown", {})
        validation_reasoning = config.get("validation_reasoning") or state.get("validation", {}).get("reasoning")
        validator_agent_id = config.get("validator_agent_id") or state.get("validation", {}).get("validator_agent_id")
        
        # Get flagging info
        flagged = config.get("flagged", False) or state.get("pattern_check", {}).get("anomalies_detected", False)
        flagged_reason = config.get("flagged_reason") or state.get("pattern_check", {}).get("flagged_reason")
        
        try:
            # Record the assessment (this auto-releases slot)
            result = self.quota_manager.record_self_assessed_cost(
                agent_id=agent_id,
                assessment_id=assessment_id,
                self_assessed_cost=self_assessed_cost,
                self_assessment_reasoning=self_assessment_reasoning,
                self_assessment_breakdown=self_assessment_breakdown,
                validated_cost=validated_cost,
                validation_reasoning=validation_reasoning,
                validator_agent_id=validator_agent_id,
                flagged=flagged,
                flagged_reason=flagged_reason,
                auto_release_slot=True  # Release concurrency slot
            )
            
            logger.info(
                f"Recorded cost assessment for agent {agent_id}: "
                f"final_cost={final_cost}, remaining={result['remaining_quota']}, "
                f"in_progress={result['actions_in_progress']}"
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Error recording cost assessment: {e}")
            raise


# Export nodes for registration
__all__ = [
    "RequestSelfAssessmentNode",
    "ValidateCostAssessmentNode",
    "CheckCostPatternsNode",
    "RecordAndDeductCostNode",
]
