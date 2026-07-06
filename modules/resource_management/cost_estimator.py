"""
Cost Estimator

Provides cost estimates for actions before they execute.
Uses historical data, pre-configured values, and heuristics.
"""

import logging
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, and_

from modules.models import ActionCostAssessment, Agent

logger = logging.getLogger(__name__)


class CostEstimator:
    """
    Estimates the cost of actions before they execute.
    
    Uses multiple strategies:
    1. Historical average for this agent + action type
    2. Historical average across all agents for this action
    3. Pre-configured fallback values
    """
    
    # Default fallback estimates (used if no historical data)
    DEFAULT_ESTIMATES = {
        'tool_call': 5,
        'mcp_call': 5,
        'message': 1,
        'scheduled_task': 10,
        'workflow_node': 2,
    }
    
    # Tool-specific estimates (override defaults)
    TOOL_ESTIMATES = {
        # Utility tools (free/cheap)
        'get_current_time': 0,
        'format_string': 0,
        'simple_math': 0,
        
        # Standard tools
        'web_search': 5,
        'query_knowledge_base': 3,
        'parse_document': 2,
        
        # Expensive tools
        'generate_image': 15,
        'generate_video': 25,
        'execute_code': 20,
        'send_email': 10,
    }
    
    def __init__(self, db: Session):
        self.db = db
    
    def estimate_action_cost(
        self,
        agent_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None
    ) -> int:
        """
        Estimate the cost of an action.
        
        Args:
            agent_id: Agent performing the action
            action_type: Type of action (tool_call, mcp_call, etc.)
            context: Additional context (tool_name, mcp_server, etc.)
        
        Returns:
            Estimated cost in action points
        """
        context = context or {}
        
        # Strategy 1: Check for tool-specific estimate
        if action_type == 'tool_call' and 'tool_name' in context:
            tool_estimate = self._estimate_tool_cost(context['tool_name'], agent_id)
            if tool_estimate is not None:
                logger.debug(f"Tool-specific estimate for {context['tool_name']}: {tool_estimate}")
                return tool_estimate
        
        # Strategy 2: Use agent's historical average for this action type
        agent_avg = self._get_agent_historical_average(agent_id, action_type, context)
        if agent_avg is not None:
            logger.debug(f"Agent historical average for {action_type}: {agent_avg}")
            return agent_avg
        
        # Strategy 3: Use system-wide historical average for this action type
        system_avg = self._get_system_historical_average(action_type, context)
        if system_avg is not None:
            logger.debug(f"System historical average for {action_type}: {system_avg}")
            return system_avg
        
        # Strategy 4: Use default fallback
        default_estimate = self.DEFAULT_ESTIMATES.get(action_type, 5)
        logger.debug(f"Using default estimate for {action_type}: {default_estimate}")
        return default_estimate
    
    def _estimate_tool_cost(self, tool_name: str, agent_id: int) -> Optional[int]:
        """
        Estimate cost for a specific tool.
        
        Checks:
        1. Tool-specific pre-configured estimate
        2. Agent's historical average for this tool
        3. System-wide historical average for this tool
        """
        # Check pre-configured estimates
        if tool_name in self.TOOL_ESTIMATES:
            return self.TOOL_ESTIMATES[tool_name]
        
        # Check agent's historical average for this specific tool
        agent_tool_avg = self.db.query(
            func.avg(ActionCostAssessment.final_cost).label('avg_cost')
        ).filter(
            and_(
                ActionCostAssessment.agent_id == agent_id,
                ActionCostAssessment.action_type == 'tool_call',
                ActionCostAssessment.action_details['tool_name'].astext == tool_name,
                ActionCostAssessment.assessment_status == 'complete'
            )
        ).scalar()
        
        if agent_tool_avg:
            return int(agent_tool_avg)
        
        # Check system-wide average for this tool
        system_tool_avg = self.db.query(
            func.avg(ActionCostAssessment.final_cost).label('avg_cost')
        ).filter(
            and_(
                ActionCostAssessment.action_type == 'tool_call',
                ActionCostAssessment.action_details['tool_name'].astext == tool_name,
                ActionCostAssessment.assessment_status == 'complete'
            )
        ).scalar()
        
        if system_tool_avg:
            return int(system_tool_avg)
        
        return None
    
    def _get_agent_historical_average(
        self,
        agent_id: int,
        action_type: str,
        context: Dict[str, Any]
    ) -> Optional[int]:
        """
        Get agent's historical average cost for this action type.
        
        Uses last 30 completed assessments.
        """
        query = self.db.query(
            func.avg(ActionCostAssessment.final_cost).label('avg_cost'),
            func.count(ActionCostAssessment.id).label('count')
        ).filter(
            and_(
                ActionCostAssessment.agent_id == agent_id,
                ActionCostAssessment.action_type == action_type,
                ActionCostAssessment.assessment_status == 'complete'
            )
        ).limit(30)
        
        result = query.first()
        
        if result and result.count >= 5:  # Require at least 5 samples
            return int(result.avg_cost)
        
        return None
    
    def _get_system_historical_average(
        self,
        action_type: str,
        context: Dict[str, Any]
    ) -> Optional[int]:
        """
        Get system-wide historical average cost for this action type.
        
        Uses last 100 completed assessments across all agents.
        """
        query = self.db.query(
            func.avg(ActionCostAssessment.final_cost).label('avg_cost'),
            func.count(ActionCostAssessment.id).label('count')
        ).filter(
            and_(
                ActionCostAssessment.action_type == action_type,
                ActionCostAssessment.assessment_status == 'complete'
            )
        ).limit(100)
        
        result = query.first()
        
        if result and result.count >= 10:  # Require at least 10 samples
            return int(result.avg_cost)
        
        return None
    
    def estimate_tool_cost(self, tool_name: str, agent_id: int) -> int:
        """
        Convenience method for estimating tool costs.
        Backward compatible with existing code.
        """
        estimate = self._estimate_tool_cost(tool_name, agent_id)
        if estimate is not None:
            return estimate
        
        # Fallback to default tool_call estimate
        return self.DEFAULT_ESTIMATES['tool_call']


