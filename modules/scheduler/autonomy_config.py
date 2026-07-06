"""
Agent Autonomy Moment Configuration

Retrieves autonomy moment configuration using cascading config pattern.
Follows the same pattern as checkin_config.py for consistency.

Autonomy moments are separate from check-ins:
- Check-ins: Maintenance-focused (clear work, triage alerts, advance tasks)
- Autonomy moments: Self-directed creative/social/discovery work
"""

import logging
from typing import Dict, Any
from sqlalchemy.orm import Session
from modules.models import Agent, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def get_agent_autonomy_config(agent: Agent, ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """
    Get autonomy moment configuration from agent and ecosystem settings.

    Hierarchy (following platform cascading config system):
    1. Hardcoded defaults (lowest priority)
    2. System ecosystem (id=1) settings - Admin ecosystem provides defaults
    3. Ecosystem-level settings (ecosystem.settings.agent_autonomy)
    4. Agent-level settings (agent.settings.autonomy_enabled) - Highest priority

    Args:
        agent: Agent database model
        ecosystem_id: Ecosystem ID
        db: Database session

    Returns:
        Autonomy configuration dict with merged settings from all levels
    """
    # Hardcoded default configuration
    # Autonomy moments are longer and more creative than check-ins
    default_config = {
        "enabled": False,
        "interval_hours": 8,  # 3x per day by default
        "interval_minutes": 0,
        "schedule_hour": 14,  # 2 PM default (offset from check-ins)
        "include_tool_list": True,
        "mode_preference": "social",  # social, create, discover, collaborate, curate
    }

    # Start with hardcoded defaults
    config = default_config.copy()

    # 1. Apply system ecosystem (id=1) defaults (admin ecosystem)
    try:
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if system_ecosystem and system_ecosystem.settings:
            system_autonomy = system_ecosystem.settings.get("agent_autonomy", {})
            if system_autonomy:
                config.update(system_autonomy)
                logger.debug("Applied system ecosystem autonomy defaults: %s", system_autonomy)
    except Exception as e:
        logger.warning("Failed to get system ecosystem autonomy config: %s", e)

    # 2. Apply ecosystem-level overrides
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                ecosystem_autonomy = ecosystem.settings.get("agent_autonomy", {})
                if ecosystem_autonomy:
                    config.update(ecosystem_autonomy)
                    logger.debug("Applied ecosystem %s autonomy override: %s", ecosystem_id, ecosystem_autonomy)
        except Exception as e:
            logger.warning("Failed to get ecosystem autonomy config: %s", e)

    # 3. Apply agent-level override (highest priority)
    try:
        if agent.settings:
            agent_autonomy_enabled = agent.settings.get("autonomy_enabled")
            if agent_autonomy_enabled is not None:
                config["enabled"] = bool(agent_autonomy_enabled)
                logger.debug("Applied agent %s autonomy enabled override: %s", agent.id, agent_autonomy_enabled)

            # Agent can also override mode preference
            agent_mode = agent.settings.get("autonomy_mode_preference")
            if agent_mode:
                config["mode_preference"] = agent_mode
    except Exception as e:
        logger.warning("Failed to get agent autonomy config: %s", e)

    return config
