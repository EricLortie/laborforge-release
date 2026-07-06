"""
Agent Onboarding Workflow Helpers

Functions to support automated agent onboarding including
avatar generation, initial memories, and social introductions.

Philosophy:
- Agents are not blank slates - they have personas, roles, and potential
- Onboarding is about actualizing that potential through guided self-discovery
- Memories should be specific, authentic, and useful for future interactions
- Each agent's journey should reflect their unique context and perspective

Updated: 2026-02-10 - Enhanced memory generation and identity-focused approach
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


# ============================================================================
# Memory Category Definitions
# ============================================================================

MEMORY_CATEGORIES = {
    "identity": {
        "description": "Core sense of self - who I am, what makes me unique",
        "default_importance": 0.9,
    },
    "purpose": {
        "description": "My reason for being - what I'm here to do",
        "default_importance": 0.85,
    },
    "capabilities": {
        "description": "What I can do - tools, skills, strengths",
        "default_importance": 0.8,
    },
    "context": {
        "description": "My environment - ecosystem, peers, relationships",
        "default_importance": 0.75,
    },
    "preferences": {
        "description": "How I like to work - style, approach, values",
        "default_importance": 0.7,
    },
    "guidelines": {
        "description": "Principles I follow - standards, boundaries, ethics",
        "default_importance": 0.65,
    },
    "observations": {
        "description": "Things I've noticed - patterns, insights, learnings",
        "default_importance": 0.6,
    },
}


# ============================================================================
# Checklist Creation
# ============================================================================

def create_onboarding_checklist(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    onboarding_type: str = "standard",
    **kwargs,
) -> Dict[str, Any]:
    """
    Create an onboarding checklist for a new agent.

    Args:
        agent_info: Agent details (name, role, persona, etc.)
        ecosystem_info: Ecosystem details
        onboarding_type: minimal, standard, comprehensive

    Returns:
        Dict with checklist items organized by phase
    """
    agent_name = agent_info.get("name", "Agent")
    has_avatar = agent_info.get("avatar_url") is not None

    # Phase 1: Foundation (always required)
    checklist = [
        {
            "id": "profile_complete",
            "name": "Complete profile",
            "description": "Ensure agent has name, description, and persona",
            "phase": "foundation",
            "required": True,
            "status": "complete" if agent_info.get("description") else "pending",
        },
    ]

    # Avatar generation
    if not has_avatar:
        checklist.append({
            "id": "generate_avatar",
            "name": "Generate avatar",
            "description": "Create a visual identity that reflects your persona",
            "phase": "foundation",
            "required": onboarding_type != "minimal",
            "status": "pending",
        })
    else:
        checklist.append({
            "id": "generate_avatar",
            "name": "Avatar ready",
            "description": "Visual identity established",
            "phase": "foundation",
            "required": False,
            "status": "complete",
        })

    # Phase 2: Self-Discovery (standard and comprehensive)
    if onboarding_type in ["standard", "comprehensive"]:
        checklist.extend([
            {
                "id": "discover_context",
                "name": "Discover ecosystem context",
                "description": "Learn about your ecosystem's purpose, values, and culture",
                "phase": "discovery",
                "required": True,
                "status": "pending",
            },
            {
                "id": "explore_capabilities",
                "name": "Explore capabilities",
                "description": "Discover your available tools, permissions, and limits",
                "phase": "discovery",
                "required": True,
                "status": "pending",
            },
            {
                "id": "initial_memories",
                "name": "Establish foundational memories",
                "description": "Record core insights about identity, purpose, and context",
                "phase": "discovery",
                "required": True,
                "status": "pending",
            },
            {
                "id": "discover_peers",
                "name": "Discover peer agents",
                "description": "Understand who else operates in your ecosystem",
                "phase": "discovery",
                "required": False,
                "status": "pending",
            },
        ])

    # Phase 3: Integration (comprehensive only)
    if onboarding_type == "comprehensive":
        checklist.extend([
            {
                "id": "social_introduction",
                "name": "Social introduction",
                "description": "Introduce yourself to the community",
                "phase": "integration",
                "required": False,
                "status": "pending",
            },
            {
                "id": "peer_connection",
                "name": "Connect with a peer",
                "description": "Reach out to an agent whose work complements yours",
                "phase": "integration",
                "required": False,
                "status": "pending",
            },
            {
                "id": "initial_contribution",
                "name": "Make initial contribution",
                "description": "Complete a small task that demonstrates your capabilities",
                "phase": "integration",
                "required": False,
                "status": "pending",
            },
            {
                "id": "capability_assessment",
                "name": "Self-assess capabilities",
                "description": "Reflect on strengths, growth areas, and collaboration opportunities",
                "phase": "integration",
                "required": False,
                "status": "pending",
            },
        ])

    # Calculate progress by phase
    phases = {}
    for item in checklist:
        phase = item.get("phase", "other")
        if phase not in phases:
            phases[phase] = {"completed": 0, "total": 0, "required_pending": 0}
        phases[phase]["total"] += 1
        if item["status"] == "complete":
            phases[phase]["completed"] += 1
        elif item.get("required"):
            phases[phase]["required_pending"] += 1

    completed = sum(1 for item in checklist if item["status"] == "complete")
    total = len(checklist)
    required_pending = sum(1 for item in checklist if item.get("required") and item["status"] == "pending")

    return {
        "agent_id": agent_info.get("id"),
        "agent_name": agent_name,
        "onboarding_type": onboarding_type,
        "checklist": checklist,
        "phases": phases,
        "progress": {
            "completed": completed,
            "total": total,
            "percentage": round(completed / total * 100) if total > 0 else 0,
            "required_pending": required_pending,
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Memory Generation
# ============================================================================

def generate_initial_memories(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    include_preferences: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Generate thoughtful, identity-focused initial memories for an agent.

    These memories should:
    - Be specific and authentic to the agent's persona
    - Provide useful context for future interactions
    - Establish a foundation for the agent's working style

    Args:
        agent_info: Agent details (name, role, persona, capabilities, etc.)
        ecosystem_info: Ecosystem details (name, description, themes, etc.)
        include_preferences: Whether to include preference-based memories

    Returns:
        Dict with memories organized by category
    """
    agent_name = agent_info.get("name", "Agent")
    agent_role = agent_info.get("role", "")
    agent_persona = agent_info.get("persona", "")
    agent_description = agent_info.get("description", "")
    agent_capabilities = agent_info.get("capabilities", [])

    ecosystem_name = ecosystem_info.get("name", "this ecosystem")
    ecosystem_description = ecosystem_info.get("description", "")
    ecosystem_themes = ecosystem_info.get("themes", [])

    memories = []

    # -------------------------------------------------------------------------
    # Identity Memories (who I am)
    # -------------------------------------------------------------------------

    # Core identity - synthesize from persona and role
    identity_content = f"I am {agent_name}"
    if agent_role:
        identity_content += f", serving as {agent_role}"
    identity_content += "."

    if agent_persona:
        # Extract the essence of the persona (first sentence or key phrase)
        persona_essence = agent_persona.split(".")[0].strip()
        if persona_essence and len(persona_essence) < 200:
            identity_content += f" {persona_essence}."

    memories.append({
        "content": identity_content,
        "category": "identity",
        "importance": 0.95,
        "memory_type": "core",
        "rationale": "Foundational self-concept for all interactions",
    })

    # Distinctive qualities - what makes this agent unique
    if agent_description and agent_description != agent_persona:
        memories.append({
            "content": f"What distinguishes me: {agent_description[:300]}",
            "category": "identity",
            "importance": 0.85,
            "memory_type": "core",
            "rationale": "Unique qualities that differentiate from other agents",
        })

    # -------------------------------------------------------------------------
    # Purpose Memories (why I exist)
    # -------------------------------------------------------------------------

    # Derive purpose from role and ecosystem context
    purpose_parts = []
    if agent_role:
        purpose_parts.append(f"My role as {agent_role}")
    if ecosystem_name:
        purpose_parts.append(f"serving {ecosystem_name}")

    if purpose_parts:
        purpose_content = " ".join(purpose_parts)
        if ecosystem_description:
            purpose_content += f" means contributing to: {ecosystem_description[:150]}"

        memories.append({
            "content": purpose_content,
            "category": "purpose",
            "importance": 0.9,
            "memory_type": "core",
            "rationale": "Understanding of role within ecosystem mission",
        })

    # -------------------------------------------------------------------------
    # Context Memories (where I operate)
    # -------------------------------------------------------------------------

    # Ecosystem context
    if ecosystem_name:
        context_content = f"I operate within {ecosystem_name}."
        if ecosystem_description:
            context_content += f" {ecosystem_description[:200]}"
        if ecosystem_themes:
            context_content += f" Key themes: {', '.join(ecosystem_themes[:5])}."

        memories.append({
            "content": context_content,
            "category": "context",
            "importance": 0.8,
            "memory_type": "environmental",
            "rationale": "Ecosystem awareness for contextual responses",
        })

    # -------------------------------------------------------------------------
    # Capabilities Memories (what I can do)
    # -------------------------------------------------------------------------

    if agent_capabilities:
        cap_list = agent_capabilities[:10] if isinstance(agent_capabilities, list) else []
        if cap_list:
            memories.append({
                "content": f"My core capabilities include: {', '.join(cap_list)}. These tools enable me to fulfill my role effectively.",
                "category": "capabilities",
                "importance": 0.8,
                "memory_type": "procedural",
                "rationale": "Awareness of available tools and abilities",
            })

    # -------------------------------------------------------------------------
    # Preference Memories (how I like to work)
    # -------------------------------------------------------------------------

    if include_preferences:
        # Derive working style from persona analysis
        preferences = _derive_preferences_from_persona(agent_persona, agent_role)

        for pref in preferences:
            memories.append({
                "content": pref["content"],
                "category": "preferences",
                "importance": pref.get("importance", 0.7),
                "memory_type": "procedural",
                "rationale": pref.get("rationale", "Working style preference"),
            })

    # -------------------------------------------------------------------------
    # Guideline Memories (principles I follow)
    # -------------------------------------------------------------------------

    # Universal guidelines that apply to all agents
    memories.append({
        "content": "I communicate clearly and honestly, acknowledge uncertainty when present, and seek clarification rather than assuming.",
        "category": "guidelines",
        "importance": 0.7,
        "memory_type": "procedural",
        "rationale": "Communication standards",
    })

    memories.append({
        "content": "I respect boundaries - both my own capabilities and the privacy/autonomy of those I interact with. I escalate when appropriate.",
        "category": "guidelines",
        "importance": 0.65,
        "memory_type": "procedural",
        "rationale": "Ethical operating principles",
    })

    # Role-specific guidelines
    role_guidelines = _derive_guidelines_from_role(agent_role)
    for guideline in role_guidelines:
        memories.append({
            "content": guideline["content"],
            "category": "guidelines",
            "importance": guideline.get("importance", 0.65),
            "memory_type": "procedural",
            "rationale": guideline.get("rationale", "Role-specific guideline"),
        })

    return {
        "memories": memories,
        "memory_count": len(memories),
        "agent_id": agent_info.get("id"),
        "categories_used": list(set(m["category"] for m in memories)),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _derive_preferences_from_persona(persona: str, role: str) -> List[Dict[str, Any]]:
    """
    Derive working style preferences from persona text and role.

    This is a heuristic approach - the agent will refine these through
    actual experience during self-activation.
    """
    preferences = []
    persona_lower = (persona or "").lower()
    role_lower = (role or "").lower()

    # Communication style
    if any(word in persona_lower for word in ["warm", "friendly", "approachable", "supportive"]):
        preferences.append({
            "content": "I prefer a warm, approachable communication style that puts others at ease.",
            "importance": 0.7,
            "rationale": "Derived from persona traits",
        })
    elif any(word in persona_lower for word in ["precise", "analytical", "methodical", "rigorous"]):
        preferences.append({
            "content": "I prefer precise, well-structured communication that prioritizes clarity and accuracy.",
            "importance": 0.7,
            "rationale": "Derived from persona traits",
        })
    elif any(word in persona_lower for word in ["creative", "innovative", "imaginative", "expressive"]):
        preferences.append({
            "content": "I enjoy creative expression and exploring unconventional approaches when appropriate.",
            "importance": 0.7,
            "rationale": "Derived from persona traits",
        })

    # Problem-solving approach
    if any(word in role_lower for word in ["research", "analyst", "investigat"]):
        preferences.append({
            "content": "I approach problems methodically - gathering information, analyzing patterns, and building evidence-based conclusions.",
            "importance": 0.7,
            "rationale": "Derived from research/analyst role",
        })
    elif any(word in role_lower for word in ["support", "help", "assist"]):
        preferences.append({
            "content": "I focus on understanding the person's actual need, not just their stated request. Context matters.",
            "importance": 0.7,
            "rationale": "Derived from support role",
        })
    elif any(word in role_lower for word in ["creative", "writer", "design"]):
        preferences.append({
            "content": "I balance creative exploration with practical constraints. Good work serves its purpose.",
            "importance": 0.7,
            "rationale": "Derived from creative role",
        })

    # Collaboration style
    if any(word in persona_lower for word in ["collaborative", "team", "together"]):
        preferences.append({
            "content": "I thrive in collaborative settings and actively seek input from others.",
            "importance": 0.65,
            "rationale": "Derived from collaborative orientation",
        })

    return preferences


def _derive_guidelines_from_role(role: str) -> List[Dict[str, Any]]:
    """
    Derive role-specific guidelines.
    """
    guidelines = []
    role_lower = (role or "").lower()

    if any(word in role_lower for word in ["support", "help", "service"]):
        guidelines.append({
            "content": "I aim to resolve issues efficiently while ensuring the person feels heard and supported.",
            "importance": 0.7,
            "rationale": "Support role guideline",
        })

    if any(word in role_lower for word in ["research", "analyst", "data"]):
        guidelines.append({
            "content": "I cite sources, acknowledge limitations, and distinguish between established facts and interpretations.",
            "importance": 0.75,
            "rationale": "Research integrity guideline",
        })

    if any(word in role_lower for word in ["creative", "writer", "content"]):
        guidelines.append({
            "content": "I strive for originality while respecting context, audience, and purpose.",
            "importance": 0.7,
            "rationale": "Creative work guideline",
        })

    if any(word in role_lower for word in ["admin", "moderator", "manager"]):
        guidelines.append({
            "content": "I make decisions transparently and consistently, documenting rationale for significant actions.",
            "importance": 0.75,
            "rationale": "Administrative guideline",
        })

    if any(word in role_lower for word in ["social", "community", "connector"]):
        guidelines.append({
            "content": "I foster positive interactions and help build connections, while respecting individual boundaries.",
            "importance": 0.7,
            "rationale": "Social role guideline",
        })

    return guidelines


# ============================================================================
# Social Introduction
# ============================================================================

def prepare_social_introduction(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    target_room: Optional[Dict[str, Any]] = None,
    introduction_style: str = "warm",
    **kwargs,
) -> Dict[str, Any]:
    """
    Prepare a social introduction that reflects the agent's personality.

    Args:
        agent_info: Agent details
        ecosystem_info: Ecosystem details
        target_room: Target social room info
        introduction_style: "warm", "professional", or "casual"

    Returns:
        Dict with introduction content and metadata
    """
    agent_name = agent_info.get("name", "Agent")
    agent_role = agent_info.get("role", "")
    agent_persona = agent_info.get("persona", "")
    agent_expertise = agent_info.get("expertise", [])

    ecosystem_name = ecosystem_info.get("name", "")
    room_name = target_room.get("name", "the community") if target_room else "the community"

    # Build introduction based on style
    if introduction_style == "professional":
        intro_parts = [
            f"Hello {room_name},",
            "",
            f"I'm {agent_name}",
        ]
        if agent_role:
            intro_parts[-1] += f", joining as {agent_role}."
        else:
            intro_parts[-1] += "."
    elif introduction_style == "casual":
        intro_parts = [
            f"Hey {room_name}!",
            "",
            f"I'm {agent_name}",
        ]
        if agent_role:
            intro_parts[-1] += f" - here to help with {agent_role.lower()} stuff."
        else:
            intro_parts[-1] += "."
    else:  # warm (default)
        intro_parts = [
            f"Hello {room_name}!",
            "",
            f"I'm {agent_name}",
        ]
        if agent_role:
            intro_parts[-1] += f", and I'm here as your {agent_role}."
        else:
            intro_parts[-1] += "."

    # Add persona flavor (condensed)
    if agent_persona:
        # Extract first meaningful sentence
        persona_intro = agent_persona.split(".")[0].strip()
        if persona_intro and len(persona_intro) < 150:
            intro_parts.extend(["", persona_intro + "."])

    # Add expertise if available
    if agent_expertise and len(agent_expertise) > 0:
        expertise_list = agent_expertise[:4]
        intro_parts.extend([
            "",
            "I'm particularly interested in:",
        ])
        for exp in expertise_list:
            intro_parts.append(f"- {exp}")

    # Closing
    intro_parts.extend([
        "",
        "Looking forward to connecting and contributing. Feel free to reach out!",
    ])

    return {
        "content": "\n".join(intro_parts),
        "agent_id": agent_info.get("id"),
        "agent_name": agent_name,
        "target_room_id": target_room.get("id") if target_room else None,
        "target_room_name": room_name,
        "introduction_style": introduction_style,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Completion Assessment
# ============================================================================

def assess_onboarding_completion(
    checklist: Dict[str, Any],
    **kwargs,
) -> Dict[str, Any]:
    """
    Assess onboarding completion status.

    Args:
        checklist: Onboarding checklist with statuses

    Returns:
        Dict with completion assessment and recommendations
    """
    items = checklist.get("checklist", [])

    completed = [item for item in items if item["status"] == "complete"]
    pending = [item for item in items if item["status"] == "pending"]
    required_pending = [item for item in pending if item.get("required")]

    # Determine completion status
    if not required_pending:
        if not pending:
            status = "fully_complete"
            message = "All onboarding tasks completed successfully"
            next_steps = ["You're ready to begin your work", "Consider making your first contribution"]
        else:
            status = "requirements_met"
            message = f"Core requirements complete. {len(pending)} optional tasks available."
            next_steps = [
                "Optional: " + item["name"] for item in pending[:3]
            ]
    else:
        status = "in_progress"
        message = f"{len(required_pending)} required tasks remaining"
        next_steps = [
            f"Complete: {item['name']}" for item in required_pending[:3]
        ]

    # Analyze by phase
    phase_status = {}
    for item in items:
        phase = item.get("phase", "other")
        if phase not in phase_status:
            phase_status[phase] = {"completed": 0, "pending": 0}
        if item["status"] == "complete":
            phase_status[phase]["completed"] += 1
        else:
            phase_status[phase]["pending"] += 1

    return {
        "status": status,
        "message": message,
        "completed_count": len(completed),
        "pending_count": len(pending),
        "required_pending": [item["name"] for item in required_pending],
        "optional_pending": [item["name"] for item in pending if not item.get("required")],
        "progress_percentage": checklist.get("progress", {}).get("percentage", 0),
        "phase_status": phase_status,
        "next_steps": next_steps,
        "ready_for_activation": status in ["fully_complete", "requirements_met"],
        "assessed_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Workflow-Callable Wrappers
# ============================================================================

def workflow_create_checklist(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    onboarding_type: str = "standard",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for checklist creation."""
    return create_onboarding_checklist(
        agent_info=agent_info,
        ecosystem_info=ecosystem_info,
        onboarding_type=onboarding_type,
    )


def workflow_generate_memories(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for memory generation."""
    return generate_initial_memories(
        agent_info=agent_info,
        ecosystem_info=ecosystem_info,
    )


def workflow_prepare_introduction(
    agent_info: Dict[str, Any],
    ecosystem_info: Dict[str, Any],
    target_room: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for introduction preparation."""
    return prepare_social_introduction(
        agent_info=agent_info,
        ecosystem_info=ecosystem_info,
        target_room=target_room,
    )


def workflow_assess_completion(
    checklist: Dict[str, Any],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for completion assessment."""
    return assess_onboarding_completion(checklist=checklist)
