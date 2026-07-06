

"""
Conversation Analysis Output Models

Pydantic models for validating and structuring conversation analysis results.
"""

import logging
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class SentimentAnalysis(BaseModel):
    """Sentiment analysis results."""
    overall_sentiment: str = Field(..., description="Overall sentiment: positive, negative, neutral, mixed")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score 0-1")
    user_sentiment: Optional[str] = Field(None, description="User's sentiment")
    agent_sentiment: Optional[str] = Field(None, description="Agent's sentiment")
    sentiment_shift: Optional[str] = Field(None, description="How sentiment changed during conversation")


class IntentAnalysis(BaseModel):
    """Intent detection results."""
    primary_intent: str = Field(..., description="Primary user intent")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score 0-1")
    secondary_intents: List[str] = Field(default_factory=list, description="Additional detected intents")
    intent_fulfilled: bool = Field(..., description="Was the intent successfully fulfilled?")
    fulfillment_reasoning: Optional[str] = Field(None, description="Why intent was/wasn't fulfilled")


class EscalationFlags(BaseModel):
    """Escalation and action flags."""
    needs_human_review: bool = Field(default=False, description="User frustration, confusion, or dissatisfaction")
    agent_performance_issue: bool = Field(default=False, description="Agent gave poor response, wrong tools, errors")
    escalation_required: bool = Field(default=False, description="Safety concern, critical issue, immediate attention")
    positive_interaction: bool = Field(default=False, description="Excellent interaction, learning opportunity")
    
    # Reasoning for flags
    human_review_reason: Optional[str] = Field(None, description="Why human review is needed")
    performance_issue_reason: Optional[str] = Field(None, description="What went wrong with agent performance")
    escalation_reason: Optional[str] = Field(None, description="Why escalation is required")
    positive_reason: Optional[str] = Field(None, description="What made this interaction excellent")


class QualityMetrics(BaseModel):
    """Quality assessment metrics."""
    response_quality: float = Field(..., ge=0.0, le=10.0, description="Response quality score 0-10")
    relevance: float = Field(..., ge=0.0, le=10.0, description="Relevance score 0-10")
    helpfulness: float = Field(..., ge=0.0, le=10.0, description="Helpfulness score 0-10")
    clarity: float = Field(..., ge=0.0, le=10.0, description="Clarity score 0-10")
    
    overall_quality: float = Field(..., ge=0.0, le=10.0, description="Overall quality score 0-10")
    quality_reasoning: Optional[str] = Field(None, description="Reasoning for quality scores")


class ToolUsageAnalysis(BaseModel):
    """Analysis of tool usage in the conversation."""
    tools_used: List[str] = Field(default_factory=list, description="List of tools used")
    tool_usage_appropriate: bool = Field(default=True, description="Were tools used appropriately?")
    missing_tools: List[str] = Field(default_factory=list, description="Tools that should have been used but weren't")
    tool_errors: List[str] = Field(default_factory=list, description="Errors encountered with tools")
    tool_usage_reasoning: Optional[str] = Field(None, description="Analysis of tool usage")


class ConversationAnalysisOutput(BaseModel):
    """
    Complete conversation analysis output.
    
    This is the expected structure that the Summarizer agent should return.
    Used for validation and storage in task.result.
    """
    # Core analysis
    sentiment: SentimentAnalysis
    intent: IntentAnalysis
    quality: QualityMetrics
    flags: EscalationFlags
    
    # Tool analysis
    tool_usage: Optional[ToolUsageAnalysis] = None
    
    # Summary and recommendations
    summary: str = Field(..., description="Brief summary of the conversation")
    key_points: List[str] = Field(default_factory=list, description="Key points from the conversation")
    recommendations: List[str] = Field(default_factory=list, description="Recommendations for improvement")
    
    # Follow-up actions
    follow_up_required: bool = Field(default=False, description="Does this require follow-up?")
    follow_up_actions: List[str] = Field(default_factory=list, description="Specific follow-up actions")
    
    # Metadata
    analysis_depth: str = Field(default="standard", description="Depth of analysis performed")
    analyzed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="When analysis was performed")
    analyzer_agent_id: Optional[int] = Field(None, description="ID of agent that performed analysis")
    
    class Config:
        json_schema_extra = {
            "example": {
                "sentiment": {
                    "overall_sentiment": "positive",
                    "confidence": 0.85,
                    "user_sentiment": "satisfied",
                    "agent_sentiment": "helpful",
                    "sentiment_shift": "neutral → positive"
                },
                "intent": {
                    "primary_intent": "get_weather_information",
                    "confidence": 0.92,
                    "secondary_intents": ["casual_conversation"],
                    "intent_fulfilled": True,
                    "fulfillment_reasoning": "Agent successfully provided weather information using Tavily search"
                },
                "quality": {
                    "response_quality": 8.5,
                    "relevance": 9.0,
                    "helpfulness": 8.0,
                    "clarity": 9.0,
                    "overall_quality": 8.6,
                    "quality_reasoning": "Agent provided accurate, relevant information in a clear manner"
                },
                "flags": {
                    "needs_human_review": False,
                    "agent_performance_issue": False,
                    "escalation_required": False,
                    "positive_interaction": True,
                    "positive_reason": "Excellent use of tools, clear communication, user satisfaction"
                },
                "tool_usage": {
                    "tools_used": ["tavily_search_tool"],
                    "tool_usage_appropriate": True,
                    "missing_tools": [],
                    "tool_errors": [],
                    "tool_usage_reasoning": "Agent correctly identified need for real-time weather data and used search tool"
                },
                "summary": "User asked about weather in Halifax. Agent used search tool to provide current weather information. User was satisfied.",
                "key_points": [
                    "User requested weather information for Halifax",
                    "Agent successfully used Tavily search",
                    "Provided accurate current weather data",
                    "User expressed satisfaction"
                ],
                "recommendations": [
                    "Consider caching recent weather queries to reduce API calls",
                    "Add follow-up question about weather forecast"
                ],
                "follow_up_required": False,
                "follow_up_actions": [],
                "analysis_depth": "standard",
                "analyzer_agent_id": 3
            }
        }


class QuickAnalysisOutput(BaseModel):
    """
    Simplified analysis output for quick/lightweight analysis.
    
    Used when analysis_depth='quick' to reduce cost.
    """
    sentiment: str = Field(..., description="Overall sentiment: positive, negative, neutral")
    quality_score: float = Field(..., ge=0.0, le=10.0, description="Overall quality 0-10")
    flags: EscalationFlags
    summary: str = Field(..., description="Brief summary")
    
    class Config:
        json_schema_extra = {
            "example": {
                "sentiment": "positive",
                "quality_score": 8.5,
                "flags": {
                    "needs_human_review": False,
                    "agent_performance_issue": False,
                    "escalation_required": False,
                    "positive_interaction": True
                },
                "summary": "User asked about weather, agent provided accurate information using search tool. Positive interaction."
            }
        }


def validate_analysis_output(output: Dict[str, Any], depth: str = "standard") -> Optional[ConversationAnalysisOutput]:
    """
    Validate analysis output against expected schema.
    
    Args:
        output: Raw analysis output from agent
        depth: Analysis depth ('quick', 'standard', 'deep')
    
    Returns:
        Validated ConversationAnalysisOutput or None if validation fails
    """
    try:
        if depth == "quick":
            # Validate as QuickAnalysisOutput first
            quick = QuickAnalysisOutput(**output)
            # Convert to full format
            return ConversationAnalysisOutput(
                sentiment=SentimentAnalysis(
                    overall_sentiment=quick.sentiment,
                    confidence=0.8,  # Default confidence for quick analysis
                    user_sentiment=None,
                    agent_sentiment=None,
                    sentiment_shift=None
                ),
                intent=IntentAnalysis(
                    primary_intent="unknown",
                    confidence=0.5,
                    secondary_intents=[],
                    intent_fulfilled=True,
                    fulfillment_reasoning="Quick analysis - intent not analyzed"
                ),
                quality=QualityMetrics(
                    response_quality=quick.quality_score,
                    relevance=quick.quality_score,
                    helpfulness=quick.quality_score,
                    clarity=quick.quality_score,
                    overall_quality=quick.quality_score,
                    quality_reasoning="Quick analysis - single quality score"
                ),
                flags=quick.flags,
                summary=quick.summary,
                key_points=[],
                recommendations=[],
                follow_up_required=any([
                    quick.flags.needs_human_review,
                    quick.flags.agent_performance_issue,
                    quick.flags.escalation_required
                ]),
                follow_up_actions=[],
                analysis_depth=depth
            )
        else:
            # Validate as full ConversationAnalysisOutput
            return ConversationAnalysisOutput(**output)
    except Exception as e:
        logger.error(f"Failed to validate analysis output: {e}")
        logger.debug(f"Invalid output: {output}")
        return None

