from typing import Dict, Any, Optional, List
from fastapi import APIRouter, Depends, HTTPException, Header, Body
from pydantic import BaseModel

from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal, get_db
from modules.models import Agent, Conversation, User, Ecosystem
from modules.constants import UserEcosystemRole
from sqlalchemy.orm import Session

router = APIRouter(prefix="/prompts", tags=["prompts"]) 

class PromptPreviewRequest(BaseModel):
    agent_id: int
    conversation_id: Optional[int] = None

@router.post("/preview")
def preview_prompt(body: PromptPreviewRequest, user: User = Depends(current_active_user)) -> Dict[str, Any]:
    """
    Legacy prompt preview endpoint.

    Convergence note:
    - Historically this endpoint used UnifiedAgentFactory internals.
    - It now compiles using the canonical GraphFactory-based prompt compiler
      to match the runtime used by chat/workflows.
    """
    from modules.conversations.prompt_debugger import compile_prompt_for_debug

    db = SessionLocal()
    try:
        agent = db.query(Agent).filter(Agent.id == body.agent_id).first()
        if not agent:
            raise HTTPException(404, "Agent not found")
        ecosystem_id = agent.ecosystem_id
        if ecosystem_id is None:
            raise HTTPException(400, "Agent ecosystem is not set")

        require_ecosystem_membership_or_superuser(
            db,
            user,
            int(ecosystem_id),
            detail="Not authorized to preview prompts for this agent",
        )

        conv: Optional[Conversation] = None
        if body.conversation_id:
            conv = db.query(Conversation).filter(Conversation.id == body.conversation_id).first()
            if not conv:
                raise HTTPException(404, "Conversation not found")
            if conv.ecosystem_id and ecosystem_id and conv.ecosystem_id != ecosystem_id and not user.is_superuser:
                raise HTTPException(403, "Conversation not in agent ecosystem")

        result = compile_prompt_for_debug(
            db=db,
            ecosystem_id=int(ecosystem_id) if ecosystem_id is not None else 0,
            agent_id=agent.id,
            conversation_id=conv.id if conv else None,
            modality=None,
            user_message=None,
            selected_tool_names=None,
            include_memory=False,
        )

        # Preserve a broadly similar response shape for callers that expect /preview.
        return {
            "agent_id": agent.id,
            "ecosystem_id": ecosystem_id,
            "conversation_id": conv.id if conv else None,
            "meta": result.get("meta", {}),
            "sections": {
                "raw": result.get("sections_raw", {}),
                "budgeted": result.get("sections_budgeted", {}),
            },
            "final_messages": result.get("final_messages", []),
            "tools": result.get("tools", {}),
            "analytics": result.get("analytics", {}),
        }
    finally:
        db.close()

class PromptCompileRequest(BaseModel):
    ecosystem_id: int
    agent_id: int
    conversation_id: Optional[int] = None
    modality: Optional[str] = None  # text|sms|voice|video|sidebar
    user_message: Optional[str] = None
    selected_tool_names: Optional[List[str]] = None
    include_memory: bool = False


@router.get("/debug/ecosystems")
async def list_debug_ecosystems(user: User = Depends(current_active_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")
    ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
    return {
        "ecosystems": [{"id": e.id, "name": e.name, "slug": e.slug, "is_active": e.is_active} for e in ecosystems]
    }


@router.get("/debug/agents")
async def list_debug_agents(
    ecosystem_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")
    agents = (
        db.query(Agent)
        .filter(Agent.ecosystem_id == ecosystem_id)
        .order_by(Agent.id.asc())
        .all()
    )
    return {
        "ecosystem_id": ecosystem_id,
        "agents": [
            {
                "id": a.id,
                "name": a.name,
                "slug": a.slug,
                "provider": a.provider,
                "model": a.model,
                "is_platform_agent": a.is_platform_agent,
                "response_format": a.response_format,
            }
            for a in agents
        ],
    }


@router.post("/compile")
async def compile_prompt(
    body: PromptCompileRequest,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Superadmin-only prompt compiler for debugging.
    Compiles the exact prompt/messages payload that would be sent to the LLM, without executing the graph.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")

    try:
        from modules.conversations.prompt_debugger import compile_prompt_for_debug

        result = compile_prompt_for_debug(
            db=db,
            ecosystem_id=body.ecosystem_id,
            agent_id=body.agent_id,
            conversation_id=body.conversation_id,
            modality=body.modality,
            user_message=body.user_message,
            selected_tool_names=body.selected_tool_names,
            include_memory=bool(body.include_memory),
        )
        return {"success": True, "result": result}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to compile prompt")


# Template management endpoints

@router.get("/templates")
async def list_prompt_templates(
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    template_type: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """List all prompt templates for ecosystem, organized by type."""
    try:
        # Verify user has access to ecosystem
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership and not user.is_superuser:
            raise HTTPException(403, "Access denied to ecosystem")
        
        config_manager = CascadingConfigManager(db)
        templates = config_manager.list_prompt_templates(
            ecosystem_id=ecosystem_id,
            template_type=template_type
        )
        
        # Organize templates by type for better UI organization
        templates_by_type = {}
        for template in templates:
            template_type = template.get("template_type", "other")
            if template_type not in templates_by_type:
                templates_by_type[template_type] = []
            templates_by_type[template_type].append(template)
        
        # Type metadata for UI organization
        type_metadata = {
            "agent": {
                "name": "Agent Behavior",
                "description": "Core behavioral guidelines for agents - response rules, escalation, refusal",
                "icon": "psychology",
                "order": 1
            },
            "analysis": {
                "name": "Conversation Analysis",
                "description": "Templates for analyzing conversation quality, sentiment, and escalation needs",
                "icon": "analytics",
                "order": 2
            },
            "checkin": {
                "name": "Agent Check-In",
                "description": "Prompts for autonomous agent self-check-in and review",
                "icon": "schedule",
                "order": 3
            },
            "autonomy": {
                "name": "Agent Autonomy",
                "description": "Prompts for agent autonomy moments and self-directed work",
                "icon": "auto_awesome",
                "order": 4
            },
            "system_task": {
                "name": "System Tasks",
                "description": "Prompts for automated system tasks like analytics collection",
                "icon": "settings",
                "order": 5
            },
            "structured_output": {
                "name": "Structured Output",
                "description": "Instructions for structured response formats",
                "icon": "code",
                "order": 6
            },
            "memory": {
                "name": "Memory",
                "description": "Rules and templates for using memory to avoid duplicate work and preserve progress",
                "icon": "storage",
                "order": 7
            },
            "other": {
                "name": "Other Templates",
                "description": "Custom and miscellaneous prompt templates",
                "icon": "more_horiz",
                "order": 99
            }
        }
        
        return {
            "templates": templates,
            "templates_by_type": templates_by_type,
            "type_metadata": type_metadata,
            "count": len(templates),
            "ecosystem_id": ecosystem_id
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to list templates: {str(e)}")


@router.get("/templates/{template_key}")
async def get_prompt_template(
    template_key: str,
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Get specific prompt template with inheritance chain."""
    try:
        # Verify user has access to ecosystem
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership and not user.is_superuser:
            raise HTTPException(403, "Access denied to ecosystem")
        
        config_manager = CascadingConfigManager(db)
        
        # Get template content
        template_content = config_manager.get_system_prompt_template(
            template_key=template_key,
            ecosystem_id=ecosystem_id
        )
        
        # Get inheritance chain
        inheritance_chain = config_manager.get_prompt_template_inheritance_chain(
            template_key=template_key,
            ecosystem_id=ecosystem_id
        )
        
        # Get template metadata
        templates = config_manager.list_prompt_templates(
            ecosystem_id=ecosystem_id,
            template_type=None
        )
        template_meta = next((t for t in templates if t["template_key"] == template_key), None)
        
        # Extract variables from content for preview
        from modules.utils.prompt_utils import extract_template_variables
        variables_in_content = extract_template_variables(template_content) if template_content else []
        
        return {
            "template_key": template_key,
            "ecosystem_id": ecosystem_id,
            "content": template_content,
            "content_length": len(template_content) if template_content else 0,
            "variables": variables_in_content,
            "inheritance_chain": inheritance_chain,
            "metadata": template_meta
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to get template: {str(e)}")


class UpdateTemplateRequest(BaseModel):
    content: str
    variables: Optional[List[str]] = None
    name: Optional[str] = None
    description: Optional[str] = None


@router.put("/templates/{template_key}")
async def update_prompt_template(
    template_key: str,
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    body: UpdateTemplateRequest = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Update ecosystem-specific prompt template override."""
    try:
        # Verify user has admin access to ecosystem
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership and not user.is_superuser:
            raise HTTPException(403, "Access denied to ecosystem")

        # Check if user has admin role
        if membership and membership.role not in UserEcosystemRole.admin_roles() and not user.is_superuser:
            raise HTTPException(403, "Admin access required to modify templates")

        config_manager = CascadingConfigManager(db)
        success = config_manager.set_prompt_template(
            template_key=template_key,
            ecosystem_id=ecosystem_id,
            content=body.content,
            variables=body.variables,
            name=body.name,
            description=body.description
        )
        
        if not success:
            raise HTTPException(500, "Failed to update template")
        
        return {
            "success": True,
            "template_key": template_key,
            "ecosystem_id": ecosystem_id,
            "message": "Template updated successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to update template: {str(e)}")


@router.delete("/templates/{template_key}")
async def delete_prompt_template_override(
    template_key: str,
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Delete ecosystem override to inherit from system."""
    try:
        # Verify user has admin access to ecosystem
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership and not user.is_superuser:
            raise HTTPException(403, "Access denied to ecosystem")

        # Check if user has admin role
        if membership and membership.role not in UserEcosystemRole.admin_roles() and not user.is_superuser:
            raise HTTPException(403, "Admin access required to modify templates")

        config_manager = CascadingConfigManager(db)
        success = config_manager.reset_prompt_template_to_inherit(
            template_key=template_key,
            ecosystem_id=ecosystem_id
        )
        
        if not success:
            raise HTTPException(500, "Failed to delete template override")
        
        return {
            "success": True,
            "template_key": template_key,
            "ecosystem_id": ecosystem_id,
            "message": "Template override deleted, now inheriting from system"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to delete template override: {str(e)}")


@router.get("/templates/{template_key}/inheritance-chain")
async def get_inheritance_chain(
    template_key: str,
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """Get inheritance chain showing where template comes from."""
    try:
        # Verify user has access to ecosystem
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership and not user.is_superuser:
            raise HTTPException(403, "Access denied to ecosystem")
        
        config_manager = CascadingConfigManager(db)
        chain = config_manager.get_prompt_template_inheritance_chain(
            template_key=template_key,
            ecosystem_id=ecosystem_id
        )

        return chain
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to get inheritance chain: {str(e)}")


@router.get("/efficiency")
async def get_prompt_efficiency(
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    agent_id: Optional[int] = None,
    sample_size: int = 5,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Analyze prompt efficiency across recent conversations.

    This endpoint samples recent conversations and compiles their prompts
    to provide insights into token budget usage and tool relevance.

    Args:
        ecosystem_id: Ecosystem to analyze
        agent_id: Optional filter for specific agent
        sample_size: Number of conversations to sample (max 10)

    Returns:
        Prompt efficiency metrics including:
        - Average token budget utilization
        - Section token distribution
        - Tool relevance patterns
        - Truncation frequency
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")

    try:
        from modules.models import Conversation, Agent
        from modules.conversations.prompt_debugger import compile_prompt_for_debug
        from datetime import datetime, timedelta

        sample_size = min(max(1, sample_size), 10)
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)

        # Get recent conversations
        conv_query = db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id,
            Conversation.created_at >= cutoff,
        )
        if agent_id:
            conv_query = conv_query.filter(Conversation.agent_id == agent_id)

        conversations = conv_query.order_by(Conversation.created_at.desc()).limit(sample_size).all()

        if not conversations:
            return {
                "success": True,
                "sample_size": 0,
                "message": "No recent conversations found",
                "efficiency_metrics": {},
            }

        # Analyze each conversation
        analyses = []
        section_totals: Dict[str, int] = {}
        total_budget_used = 0.0
        truncation_count = 0
        tool_relevance_sum = 0.0
        tool_count = 0

        for conv in conversations:
            if not conv.agent_id:
                continue

            try:
                result = compile_prompt_for_debug(
                    db=db,
                    ecosystem_id=ecosystem_id,
                    agent_id=conv.agent_id,
                    conversation_id=conv.id,
                    include_memory=False,
                )

                budgeted = result.get("sections_budgeted", {})
                section_counts = budgeted.get("section_token_counts", {})
                budget_pct = budgeted.get("budget_used_pct", 0)
                truncated = budgeted.get("truncated_sections", [])
                rankings = result.get("tools", {}).get("relevance_rankings", [])

                # Accumulate metrics
                total_budget_used += budget_pct
                if truncated:
                    truncation_count += 1

                for section, count in section_counts.items():
                    section_totals[section] = section_totals.get(section, 0) + count

                # Average relevance score of top 3 tools
                top_scores = [r["relevance_score"] for r in rankings[:3] if r.get("relevance_score")]
                if top_scores:
                    tool_relevance_sum += sum(top_scores) / len(top_scores)
                    tool_count += 1

                analyses.append({
                    "conversation_id": conv.id,
                    "agent_id": conv.agent_id,
                    "budget_used_pct": round(budget_pct, 1),
                    "truncated_sections": len(truncated),
                    "total_tokens": budgeted.get("total_tokens", 0),
                })

            except Exception as e:
                analyses.append({
                    "conversation_id": conv.id,
                    "error": str(e),
                })

        # Calculate averages
        n = len([a for a in analyses if "error" not in a])
        avg_budget_used = total_budget_used / n if n > 0 else 0
        avg_tool_relevance = tool_relevance_sum / tool_count if tool_count > 0 else 0
        avg_section_tokens = {k: round(v / n) for k, v in section_totals.items()} if n > 0 else {}

        # Sort sections by average token usage
        sorted_sections = sorted(avg_section_tokens.items(), key=lambda x: x[1], reverse=True)

        return {
            "success": True,
            "sample_size": len(analyses),
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "efficiency_metrics": {
                "avg_budget_utilization_pct": round(avg_budget_used, 1),
                "truncation_rate_pct": round((truncation_count / n) * 100, 1) if n > 0 else 0,
                "avg_tool_relevance_score": round(avg_tool_relevance, 3),
                "top_sections_by_tokens": sorted_sections[:5],
                "section_token_distribution": avg_section_tokens,
            },
            "sampled_conversations": analyses,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to analyze prompt efficiency")