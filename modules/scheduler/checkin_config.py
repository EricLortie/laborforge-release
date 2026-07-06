"""
Agent Check-In Configuration

Retrieves check-in configuration using cascading config pattern.
Follows the same pattern as reflection_node.py for consistency.
"""

import logging
from typing import Dict, Any
from sqlalchemy.orm import Session
from modules.models import Agent, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def get_agent_checkin_config(agent: Agent, ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """
    Get check-in configuration from agent and ecosystem settings using cascading config pattern.
    
    Follows the platform's cascading configuration system where ecosystem settings inherit
    from the admin ecosystem (id=1) unless overridden.
    
    Hierarchy (following platform cascading config system):
    1. Hardcoded defaults (lowest priority)
    2. System ecosystem (id=1) settings - Admin ecosystem provides defaults for all ecosystems
    3. Ecosystem-level settings (ecosystem.settings.agent_checkin) - Overrides system defaults
    4. Agent-level settings (agent.settings.checkin_enabled) - Highest priority boolean override
    
    Args:
        agent: Agent database model
        ecosystem_id: Ecosystem ID
        db: Database session
    
    Returns:
        Check-in configuration dict with merged settings from all levels
    """
    # Hardcoded default configuration
    # This is the baseline that all ecosystems inherit from
    # Set interval_minutes > 0 only for rapid testing (minute-based scheduling).
    default_config = {
        "enabled": False,
        "interval_hours": 24,
        "interval_minutes": 0,
        "schedule_hour": 9,
        "include_tool_list": True
    }
    
    # Start with hardcoded defaults
    config = default_config.copy()
    
    # 1. Apply system ecosystem (id=1) defaults (admin ecosystem)
    # All ecosystems inherit from admin ecosystem unless overridden
    try:
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if system_ecosystem and system_ecosystem.settings:
            system_checkin = system_ecosystem.settings.get("agent_checkin", {})
            if system_checkin:
                config.update(system_checkin)
                logger.debug("Applied system ecosystem (admin) check-in defaults: %s", system_checkin)
    except Exception as e:
        logger.warning("Failed to get system ecosystem check-in config: %s", e)
    
    # 2. Apply ecosystem-level overrides (if not system ecosystem itself)
    # This allows individual ecosystems to override admin ecosystem defaults
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                ecosystem_checkin = ecosystem.settings.get("agent_checkin", {})
                if ecosystem_checkin:
                    config.update(ecosystem_checkin)
                    logger.debug("Applied ecosystem %s check-in override: %s", ecosystem_id, ecosystem_checkin)
        except Exception as e:
            logger.warning("Failed to get ecosystem check-in config: %s", e)
    
    # 3. Apply agent-level override (highest priority)
    # Agent can override enabled status with checkin_enabled boolean
    try:
        if agent.settings:
            agent_checkin_enabled = agent.settings.get("checkin_enabled")
            if agent_checkin_enabled is not None:
                # Override enabled status if explicitly set
                config["enabled"] = bool(agent_checkin_enabled)
                logger.debug("Applied agent %s check-in enabled override: %s", agent.id, agent_checkin_enabled)
    except Exception as e:
        logger.warning("Failed to get agent check-in config: %s", e)
    
    return config


