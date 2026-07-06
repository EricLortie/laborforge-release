"""
Tool Optimization Service

This module provides tool performance comparison and optimization capabilities,
enabling data-driven tool selection and performance improvement.
"""

from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import statistics
import math
from modules.log_handlers_utils import get_logger

logger = get_logger("tool_optimization")

@dataclass
class ToolPerformanceMetrics:
    """Performance metrics for a tool."""
    tool_name: str
    ecosystem_id: Optional[int]
    agent_id: Optional[int]
    avg_execution_time_ms: float
    success_rate: float
    error_rate: float
    total_calls: int
    successful_calls: int
    failed_calls: int
    cost_per_call: float
    last_updated: datetime
    created_at: datetime

@dataclass
class ToolComparison:
    """Comparison between two tools."""
    tool_a_name: str
    tool_b_name: str
    comparison_metric: str
    tool_a_value: float
    tool_b_value: float
    winner: Optional[str]
    confidence_score: Optional[float]
    sample_size: int
    comparison_period_start: datetime
    comparison_period_end: datetime
    created_at: datetime

@dataclass
class OptimizationRecommendation:
    """Recommendation for tool optimization."""
    tool_name: str
    recommendation_type: str
    current_value: float
    recommended_value: float
    improvement_percentage: float
    confidence: float
    reasoning: str
    priority: str  # high, medium, low

@dataclass
class PerformancePrediction:
    """Prediction of tool performance."""
    tool_name: str
    predicted_success_rate: float
    predicted_execution_time_ms: float
    confidence: float
    factors: List[str]
    created_at: datetime

class ToolOptimizationService:
    """Service for tool performance optimization."""
    
    def __init__(self, db):
        self.db = db
        self.performance_cache: Dict[str, ToolPerformanceMetrics] = {}
        self.comparison_cache: Dict[str, ToolComparison] = {}
    
    def calculate_performance_metrics(self, tool_name: str, ecosystem_id: Optional[int] = None, 
                                    agent_id: Optional[int] = None, days: int = 30) -> ToolPerformanceMetrics:
        """Calculate comprehensive performance metrics for a tool."""
        try:
            from modules.models import Message
            from sqlalchemy import func, and_
            
            # Calculate date range
            end_date = datetime.now(timezone.utc)
            start_date = end_date - timedelta(days=days)
            
            # Build query for messages with tool calls
            query = self.db.query(Message).filter(
                Message.has_tool_calls == True,
                Message.created_at >= start_date,
                Message.created_at <= end_date
            )
            
            if ecosystem_id:
                query = query.filter(Message.ecosystem_id == ecosystem_id)
            
            # Get all messages with tool calls
            messages = query.all()
            
            # Filter for specific tool
            tool_calls = []
            for message in messages:
                if message.tool_calls:
                    for tool_call in message.tool_calls:
                        if tool_call.get('name') == tool_name:
                            tool_calls.append({
                                'message_id': message.id,
                                'tool_call': tool_call,
                                'created_at': message.created_at,
                                'ecosystem_id': message.ecosystem_id
                            })
            
            if not tool_calls:
                return ToolPerformanceMetrics(
                    tool_name=tool_name,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    avg_execution_time_ms=0.0,
                    success_rate=0.0,
                    error_rate=0.0,
                    total_calls=0,
                    successful_calls=0,
                    failed_calls=0,
                    cost_per_call=0.0,
                    last_updated=datetime.now(timezone.utc),
                    created_at=datetime.now(timezone.utc)
                )
            
            # Calculate metrics
            total_calls = len(tool_calls)
            successful_calls = sum(1 for tc in tool_calls if tc['tool_call'].get('status') == 'completed')
            failed_calls = total_calls - successful_calls
            
            success_rate = (successful_calls / total_calls) * 100 if total_calls > 0 else 0.0
            error_rate = 100.0 - success_rate
            
            # Calculate average execution time
            execution_times = []
            for tc in tool_calls:
                if 'response_time_ms' in tc['tool_call']:
                    execution_times.append(tc['tool_call']['response_time_ms'])
            
            avg_execution_time_ms = statistics.mean(execution_times) if execution_times else 0.0
            
            # Calculate cost per call (placeholder - would need actual cost data)
            cost_per_call = self._calculate_cost_per_call(tool_name, avg_execution_time_ms)
            
            metrics = ToolPerformanceMetrics(
                tool_name=tool_name,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                avg_execution_time_ms=avg_execution_time_ms,
                success_rate=success_rate,
                error_rate=error_rate,
                total_calls=total_calls,
                successful_calls=successful_calls,
                failed_calls=failed_calls,
                cost_per_call=cost_per_call,
                last_updated=datetime.now(timezone.utc),
                created_at=datetime.now(timezone.utc)
            )
            
            # Cache the metrics
            cache_key = f"{tool_name}_{ecosystem_id}_{agent_id}"
            self.performance_cache[cache_key] = metrics
            
            logger.info(f"Calculated performance metrics for {tool_name}: {success_rate:.1f}% success, {avg_execution_time_ms:.1f}ms avg")
            
            return metrics
            
        except Exception as e:
            logger.error(f"Failed to calculate performance metrics for {tool_name}: {e}")
            raise
    
    def compare_tools(self, tool_a: str, tool_b: str, metric: str, 
                     ecosystem_id: Optional[int] = None, agent_id: Optional[int] = None,
                     days: int = 30) -> ToolComparison:
        """Compare two tools on a specific metric."""
        try:
            # Get performance metrics for both tools
            metrics_a = self.calculate_performance_metrics(tool_a, ecosystem_id, agent_id, days)
            metrics_b = self.calculate_performance_metrics(tool_b, ecosystem_id, agent_id, days)
            
            # Get metric values
            if metric == 'success_rate':
                value_a = metrics_a.success_rate
                value_b = metrics_b.success_rate
            elif metric == 'execution_time':
                value_a = metrics_a.avg_execution_time_ms
                value_b = metrics_b.avg_execution_time_ms
            elif metric == 'cost':
                value_a = metrics_a.cost_per_call
                value_b = metrics_b.cost_per_call
            else:
                raise ValueError(f"Unknown metric: {metric}")
            
            # Determine winner
            if metric == 'execution_time' or metric == 'cost':
                # Lower is better
                winner = tool_a if value_a < value_b else tool_b
                confidence = self._calculate_confidence(value_a, value_b, metrics_a.total_calls, metrics_b.total_calls)
            else:
                # Higher is better
                winner = tool_a if value_a > value_b else tool_b
                confidence = self._calculate_confidence(value_a, value_b, metrics_a.total_calls, metrics_b.total_calls)
            
            comparison = ToolComparison(
                tool_a_name=tool_a,
                tool_b_name=tool_b,
                comparison_metric=metric,
                tool_a_value=value_a,
                tool_b_value=value_b,
                winner=winner,
                confidence_score=confidence,
                sample_size=min(metrics_a.total_calls, metrics_b.total_calls),
                comparison_period_start=datetime.now(timezone.utc) - timedelta(days=days),
                comparison_period_end=datetime.now(timezone.utc),
                created_at=datetime.now(timezone.utc)
            )
            
            # Cache the comparison
            cache_key = f"{tool_a}_{tool_b}_{metric}_{ecosystem_id}_{agent_id}"
            self.comparison_cache[cache_key] = comparison
            
            logger.info(f"Compared {tool_a} vs {tool_b} on {metric}: {winner} wins with {confidence:.2f} confidence")
            
            return comparison
            
        except Exception as e:
            logger.error(f"Failed to compare tools {tool_a} vs {tool_b}: {e}")
            raise
    
    def get_optimization_recommendations(self, agent_id: int, ecosystem_id: Optional[int] = None) -> List[OptimizationRecommendation]:
        """Get optimization recommendations for an agent."""
        try:
            recommendations = []
            
            # Get all tools used by the agent
            from modules.models import Message
            from sqlalchemy import distinct
            
            query = self.db.query(Message).filter(
                Message.has_tool_calls == True,
                Message.ecosystem_id == ecosystem_id
            )
            
            if ecosystem_id:
                query = query.filter(Message.ecosystem_id == ecosystem_id)
            
            messages = query.all()
            
            # Get unique tools
            tools = set()
            for message in messages:
                if message.tool_calls:
                    for tool_call in message.tool_calls:
                        tools.add(tool_call.get('name'))
            
            # Analyze each tool
            for tool_name in tools:
                metrics = self.calculate_performance_metrics(tool_name, ecosystem_id, agent_id)
                
                # Generate recommendations based on metrics
                if metrics.success_rate < 80.0:
                    recommendations.append(OptimizationRecommendation(
                        tool_name=tool_name,
                        recommendation_type="success_rate",
                        current_value=metrics.success_rate,
                        recommended_value=90.0,
                        improvement_percentage=((90.0 - metrics.success_rate) / metrics.success_rate) * 100,
                        confidence=0.8,
                        reasoning=f"Success rate is {metrics.success_rate:.1f}%, below recommended 90%",
                        priority="high" if metrics.success_rate < 70.0 else "medium"
                    ))
                
                if metrics.avg_execution_time_ms > 5000.0:  # 5 seconds
                    recommendations.append(OptimizationRecommendation(
                        tool_name=tool_name,
                        recommendation_type="execution_time",
                        current_value=metrics.avg_execution_time_ms,
                        recommended_value=3000.0,  # 3 seconds
                        improvement_percentage=((metrics.avg_execution_time_ms - 3000.0) / metrics.avg_execution_time_ms) * 100,
                        confidence=0.7,
                        reasoning=f"Average execution time is {metrics.avg_execution_time_ms:.1f}ms, above recommended 3000ms",
                        priority="medium" if metrics.avg_execution_time_ms < 10000.0 else "high"
                    ))
                
                if metrics.cost_per_call > 0.01:  # $0.01
                    recommendations.append(OptimizationRecommendation(
                        tool_name=tool_name,
                        recommendation_type="cost",
                        current_value=metrics.cost_per_call,
                        recommended_value=0.005,  # $0.005
                        improvement_percentage=((metrics.cost_per_call - 0.005) / metrics.cost_per_call) * 100,
                        confidence=0.6,
                        reasoning=f"Cost per call is ${metrics.cost_per_call:.4f}, above recommended $0.005",
                        priority="low"
                    ))
            
            # Sort by priority and confidence
            priority_order = {"high": 3, "medium": 2, "low": 1}
            recommendations.sort(key=lambda r: (priority_order[r.priority], r.confidence), reverse=True)
            
            logger.info(f"Generated {len(recommendations)} optimization recommendations for agent {agent_id}")
            
            return recommendations
            
        except Exception as e:
            logger.error(f"Failed to get optimization recommendations for agent {agent_id}: {e}")
            raise
    
    def predict_performance(self, tool_name: str, context: Dict[str, Any]) -> PerformancePrediction:
        """Predict tool performance based on context."""
        try:
            # Get historical performance
            metrics = self.calculate_performance_metrics(tool_name)
            
            # Simple prediction based on historical data and context
            base_success_rate = metrics.success_rate
            base_execution_time = metrics.avg_execution_time_ms
            
            # Adjust based on context factors
            factors = []
            predicted_success_rate = base_success_rate
            predicted_execution_time = base_execution_time
            
            # Time of day factor
            current_hour = datetime.now(timezone.utc).hour
            if 9 <= current_hour <= 17:  # Business hours
                predicted_success_rate *= 1.05  # Slightly better during business hours
                factors.append("business_hours")
            else:
                predicted_success_rate *= 0.95  # Slightly worse outside business hours
                factors.append("off_hours")
            
            # Load factor (if available in context)
            if 'load_factor' in context:
                load = context['load_factor']
                if load > 0.8:  # High load
                    predicted_success_rate *= 0.9
                    predicted_execution_time *= 1.2
                    factors.append("high_load")
                elif load < 0.3:  # Low load
                    predicted_success_rate *= 1.05
                    predicted_execution_time *= 0.9
                    factors.append("low_load")
            
            # Calculate confidence based on sample size
            confidence = min(0.95, 0.5 + (metrics.total_calls / 100) * 0.45)
            
            prediction = PerformancePrediction(
                tool_name=tool_name,
                predicted_success_rate=min(100.0, max(0.0, predicted_success_rate)),
                predicted_execution_time_ms=max(0.0, predicted_execution_time),
                confidence=confidence,
                factors=factors,
                created_at=datetime.now(timezone.utc)
            )
            
            logger.info(f"Predicted performance for {tool_name}: {predicted_success_rate:.1f}% success, {predicted_execution_time:.1f}ms execution")
            
            return prediction
            
        except Exception as e:
            logger.error(f"Failed to predict performance for {tool_name}: {e}")
            raise
    
    def _calculate_cost_per_call(self, tool_name: str, execution_time_ms: float) -> float:
        """Calculate estimated cost per call for a tool."""
        # This is a simplified cost calculation
        # In a real implementation, this would use actual pricing data
        
        base_costs = {
            'tavily_search': 0.001,  # $0.001 per call
            'calculator': 0.0001,    # $0.0001 per call
            'web_search': 0.002,     # $0.002 per call
            'file_operations': 0.0005, # $0.0005 per call
            'database_query': 0.0002, # $0.0002 per call
            'api_call': 0.0015,      # $0.0015 per call
        }
        
        base_cost = base_costs.get(tool_name, 0.001)
        
        # Adjust cost based on execution time
        time_factor = min(2.0, execution_time_ms / 1000.0)  # Cap at 2x for long executions
        
        return base_cost * time_factor
    
    def _calculate_confidence(self, value_a: float, value_b: float, sample_a: int, sample_b: int) -> float:
        """Calculate statistical confidence for a comparison."""
        # Simplified confidence calculation based on sample sizes
        min_sample = min(sample_a, sample_b)
        
        if min_sample < 10:
            return 0.3  # Low confidence for small samples
        elif min_sample < 50:
            return 0.6  # Medium confidence
        elif min_sample < 100:
            return 0.8  # High confidence
        else:
            return 0.9  # Very high confidence

# Global instance
_tool_optimization_service = None


def get_tool_optimization_service(db) -> ToolOptimizationService:
    """
    Get the global tool optimization service instance.

    IMPORTANT: The db session is refreshed on every call to prevent stale session
    issues in Celery worker environments where tasks close their sessions after
    completion but the singleton persists across tasks.

    Args:
        db: SQLAlchemy session (required)

    Returns:
        ToolOptimizationService instance with performance/comparison caches preserved
    """
    global _tool_optimization_service

    if db is None:
        raise ValueError("Database session required for tool optimization service")

    if _tool_optimization_service is None:
        _tool_optimization_service = ToolOptimizationService(db)
    else:
        # Always refresh the db session to prevent stale session errors
        # in Celery workers where tasks close their sessions after completion
        _tool_optimization_service.db = db

    return _tool_optimization_service


def reset_tool_optimization_service():
    """Reset global tool optimization service (for testing)."""
    global _tool_optimization_service
    _tool_optimization_service = None
