"""
Contextual Artifacts API Endpoints

API endpoints for fetching contextual artifacts during conversations.
Used by the "podcast mode" to surface relevant content in real-time.

This follows the "agent as code" paradigm:
- The Curator agent (not code) analyzes messages and identifies relevant content
- The agent uses its LLM to understand context and extract keywords
- The agent uses its MCP tools to search the knowledge base
"""

import logging
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.services.contextual_artifacts_service import ContextualArtifactsService
from modules.models import User, Conversation, Agent

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/contextual-artifacts", tags=["contextual-artifacts"])


# ============================================================================
# Pydantic Models
# ============================================================================

class ContextualArtifactsRequest(BaseModel):
    """Request for contextual artifacts based on message content."""
    message_content: str = Field(..., min_length=1, max_length=10000, description="The message text to analyze")
    conversation_context: Optional[List[str]] = Field(
        default=None, 
        max_length=10,
        description="Previous messages for additional context (optional)"
    )
    max_artifacts: int = Field(default=5, ge=1, le=10, description="Maximum artifacts to return")
    min_relevance: float = Field(default=0.65, ge=0.0, le=1.0, description="Minimum relevance score")
    agent_id: Optional[int] = Field(default=None, description="Agent ID for scoped searches")
    conversation_id: Optional[int] = Field(default=None, description="Conversation ID for context")


class ContextualArtifact(BaseModel):
    """A single contextual artifact."""
    artifact_id: str
    display_type: str
    title: str
    content: str
    source: Optional[str] = None
    source_url: Optional[str] = None
    relevance_score: float = 0.0
    timestamp: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class ContextualArtifactsResponse(BaseModel):
    """Response containing contextual artifacts."""
    success: bool
    artifacts: List[ContextualArtifact]
    keywords_extracted: List[str] = []
    message: Optional[str] = None


class KeywordExtractionRequest(BaseModel):
    """Request for keyword extraction only."""
    text: str = Field(..., min_length=1, max_length=10000)


class KeywordExtractionResponse(BaseModel):
    """Response with extracted keywords."""
    success: bool
    keywords: List[str]


# ============================================================================
# API Endpoints
# ============================================================================

@router.post("/analyze", response_model=ContextualArtifactsResponse)
async def analyze_message_for_artifacts(
    request: ContextualArtifactsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Analyze a message and return relevant contextual artifacts.
    
    This endpoint invokes the Curator agent to:
    1. Analyze the message using LLM intelligence (not code)
    2. Identify relevant keywords and concepts
    3. Use MCP tools to search the knowledge base
    4. Return structured artifacts for display
    
    This follows the "agent as code" paradigm - the agent's intelligence
    replaces what would traditionally be done with regex and hardcoded logic.
    """
    try:
        require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

        if request.conversation_id is not None:
            conversation = (
                db.query(Conversation)
                .filter(Conversation.id == int(request.conversation_id))
                .first()
            )
            if not conversation or int(conversation.ecosystem_id or 0) != int(ecosystem_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

        if request.agent_id is not None:
            agent = db.query(Agent).filter(Agent.id == int(request.agent_id)).first()
            if not agent or int(agent.ecosystem_id or 0) not in {int(ecosystem_id), 1}:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

        service = ContextualArtifactsService(db, ecosystem_id)
        
        # Invoke the Curator agent to analyze and find artifacts
        # The agent uses its LLM to identify keywords and its tools to search
        result = await service.get_contextual_artifacts(
            message_content=request.message_content,
            conversation_context=request.conversation_context,
            max_artifacts=request.max_artifacts,
            min_relevance=request.min_relevance,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id
        )
        
        # Extract keywords and artifacts from agent response
        keywords = result.get("keywords", [])
        artifacts = result.get("artifacts", [])
        
        logger.info(
            f"Contextual artifacts (via Curator): ecosystem={ecosystem_id}, "
            f"keywords={len(keywords)}, artifacts={len(artifacts)}"
        )
        
        return ContextualArtifactsResponse(
            success=True,
            artifacts=artifacts,
            keywords_extracted=keywords,
            message=f"Found {len(artifacts)} relevant artifacts"
        )
        
    except Exception as e:
        logger.error(f"Error analyzing message for artifacts: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to analyze message"
        )


@router.post("/keywords", response_model=KeywordExtractionResponse)
async def extract_keywords(
    request: KeywordExtractionRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Extract keywords from text using the Curator agent's LLM.
    
    This uses the agent's intelligence (not regex) to identify
    meaningful concepts and terms.
    """
    try:
        require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
        service = ContextualArtifactsService(db, ecosystem_id)
        
        # Use the Curator agent to extract keywords
        keywords = await service.extract_keywords_with_agent(request.text)
        
        return KeywordExtractionResponse(
            success=True,
            keywords=keywords
        )
        
    except Exception as e:
        logger.error(f"Error extracting keywords: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to extract keywords"
        )


@router.get("/types")
async def get_artifact_types():
    """
    Get available contextual artifact types.
    
    Returns the list of artifact types that can be surfaced.
    """
    from modules.services.contextual_artifacts_service import ContextualArtifactType
    
    return {
        "success": True,
        "types": [
            {
                "type": t.value,
                "description": _get_type_description(t.value)
            }
            for t in ContextualArtifactType
        ]
    }


def _get_type_description(artifact_type: str) -> str:
    """Get human-readable description for artifact types."""
    descriptions = {
        "definition": "Term definitions with source attribution",
        "content_link": "Links to relevant ecosystem content with previews",
        "reference": "Academic or technical references with citations",
        "keyword_match": "Semantic matches from vector search with context",
        "related_topic": "Related topics the user might want to explore"
    }
    return descriptions.get(artifact_type, "Unknown artifact type")
