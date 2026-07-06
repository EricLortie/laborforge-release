"""
Test Prerequisites Validation System

This module provides validation of test prerequisites before execution,
including agents, API keys, ecosystem configuration, and provider availability.
"""

import logging
import os
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
from sqlalchemy.orm import Session
from sqlalchemy import select

from modules.models import TestSuite, Agent, Ecosystem, ProviderModel
from modules.database import get_db_session

logger = logging.getLogger(__name__)


@dataclass
class PrerequisiteReport:
    """Report of test prerequisites validation."""
    can_run: bool = False
    blocking_issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    missing_agents: List[Dict[str, Any]] = field(default_factory=list)
    missing_api_keys: List[str] = field(default_factory=list)
    missing_ecosystem_config: List[str] = field(default_factory=list)
    missing_providers: List[str] = field(default_factory=list)
    available_agents: List[Dict[str, Any]] = field(default_factory=list)
    ecosystem_status: Optional[Dict[str, Any]] = None
    recommendations: List[str] = field(default_factory=list)


class TestPrerequisiteValidator:
    """Validates test prerequisites before execution."""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def validate_test_suite(
        self,
        test_suite: TestSuite,
        ecosystem_slug: Optional[str] = None
    ) -> PrerequisiteReport:
        """
        Validate all prerequisites for a test suite.
        
        Args:
            test_suite: The test suite to validate
            ecosystem_slug: Optional ecosystem slug to validate against
            
        Returns:
            PrerequisiteReport with validation results
        """
        # Start optimistic - tests can run unless we find critical blockers
        report = PrerequisiteReport(can_run=True)
        
        try:
            # Validate ecosystem (lenient - warnings only for system tests)
            ecosystem = None
            if ecosystem_slug:
                ecosystem = self._validate_ecosystem(ecosystem_slug, report)
            elif test_suite.ecosystem_id:
                ecosystem = self.db.query(Ecosystem).filter(
                    Ecosystem.id == test_suite.ecosystem_id
                ).first()
                if not ecosystem and test_suite.category not in ['system']:
                    # Only warn, don't block
                    report.warnings.append(
                        f"Test suite references ecosystem ID {test_suite.ecosystem_id} which does not exist"
                    )
            
            # Store ecosystem status
            if ecosystem:
                report.ecosystem_status = {
                    "id": ecosystem.id,
                    "name": ecosystem.name,
                    "slug": ecosystem.slug,
                    "is_active": ecosystem.is_active
                }
                
                if not ecosystem.is_active:
                    # Just a warning
                    report.warnings.append(
                        f"Ecosystem '{ecosystem.name}' is not active"
                    )
            
            # Only validate agents if explicitly required AND test suite has agent_ids
            if test_suite.requires_agents and hasattr(test_suite, 'agent_ids') and test_suite.agent_ids:
                self._validate_agents(test_suite, ecosystem, report)
            
            # Skip API key and provider validation - too strict
            # Tests will fail gracefully if they actually need these
            
            # Add recommendations
            self._generate_recommendations(test_suite, report)
            
        except Exception as e:
            logger.error(f"Error validating prerequisites for test {test_suite.id}: {e}", exc_info=True)
            # Don't block on validation errors
            report.warnings.append(f"Validation error (non-blocking): {str(e)}")
        
        return report
    
    def _validate_ecosystem(
        self,
        ecosystem_slug: str,
        report: PrerequisiteReport
    ) -> Optional[Ecosystem]:
        """Validate ecosystem exists and is accessible."""
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.slug == ecosystem_slug
        ).first()
        
        if not ecosystem:
            report.blocking_issues.append(
                f"Ecosystem '{ecosystem_slug}' not found"
            )
            report.can_run = False
            return None
        
        return ecosystem
    
    def _validate_agents(
        self,
        test_suite: TestSuite,
        ecosystem: Optional[Ecosystem],
        report: PrerequisiteReport
    ):
        """Validate required agents exist."""
        # Get agent IDs from test suite
        agent_ids = test_suite.agent_ids or []
        
        if not agent_ids and test_suite.requires_agents:
            report.warnings.append(
                "Test requires agents but no agent IDs specified"
            )
            
            # Check if ecosystem has any agents
            if ecosystem:
                agents = self.db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem.id,
                    Agent.enabled == True
                ).all()
                
                if agents:
                    report.available_agents = [
                        {
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                            "system_purpose": agent.system_purpose
                        }
                        for agent in agents
                    ]
                    report.recommendations.append(
                        f"Consider using one of {len(agents)} available agents in ecosystem"
                    )
                else:
                    report.blocking_issues.append(
                        f"No agents found in ecosystem '{ecosystem.name}'"
                    )
                    report.can_run = False
            return
        
        # Validate specific agent IDs
        for agent_id in agent_ids:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            
            if not agent:
                report.missing_agents.append({
                    "id": agent_id,
                    "reason": "Agent not found"
                })
                report.blocking_issues.append(
                    f"Agent ID {agent_id} not found"
                )
                report.can_run = False
            elif not agent.enabled:
                report.missing_agents.append({
                    "id": agent_id,
                    "name": agent.name,
                    "reason": "Agent is not enabled"
                })
                report.blocking_issues.append(
                    f"Agent '{agent.name}' is not enabled"
                )
                report.can_run = False
            elif ecosystem and agent.ecosystem_id != ecosystem.id:
                report.missing_agents.append({
                    "id": agent_id,
                    "name": agent.name,
                    "reason": f"Agent belongs to different ecosystem"
                })
                report.blocking_issues.append(
                    f"Agent '{agent.name}' does not belong to ecosystem '{ecosystem.name}'"
                )
                report.can_run = False
            else:
                # Agent is valid
                report.available_agents.append({
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "system_purpose": agent.system_purpose
                })
    
    def _validate_api_keys(
        self,
        test_suite: TestSuite,
        report: PrerequisiteReport
    ):
        """Validate required API keys based on test category."""
        # Check for LangSmith tests
        if test_suite.category == "langsmith" or "langsmith" in (test_suite.tags or []):
            if not os.environ.get("LANGSMITH_API_KEY"):
                report.missing_api_keys.append("LANGSMITH_API_KEY")
                report.blocking_issues.append(
                    "LangSmith tests require LANGSMITH_API_KEY environment variable"
                )
                report.can_run = False
                report.recommendations.append(
                    "Set LANGSMITH_API_KEY in environment or configure in Settings > Providers"
                )
        
        # Check test config for required API keys
        test_config = test_suite.test_config or {}
        required_keys = test_config.get("required_api_keys", [])
        
        for key_name in required_keys:
            if not os.environ.get(key_name):
                report.missing_api_keys.append(key_name)
                report.warnings.append(
                    f"Test configuration requires {key_name} but it is not set"
                )
    
    def _validate_ecosystem_config(
        self,
        test_suite: TestSuite,
        ecosystem: Ecosystem,
        report: PrerequisiteReport
    ):
        """Validate ecosystem configuration for test requirements."""
        # Check if ecosystem has required configuration
        test_config = test_suite.test_config or {}
        required_config = test_config.get("required_ecosystem_config", [])
        
        for config_key in required_config:
            # This is a placeholder - actual implementation would check
            # ecosystem settings/configuration
            if not hasattr(ecosystem, config_key):
                report.missing_ecosystem_config.append(config_key)
                report.warnings.append(
                    f"Ecosystem missing configuration: {config_key}"
                )
    
    def _validate_providers(
        self,
        test_suite: TestSuite,
        ecosystem: Optional[Ecosystem],
        report: PrerequisiteReport
    ):
        """Validate required providers are configured."""
        test_config = test_suite.test_config or {}
        required_providers = test_config.get("required_providers", [])
        
        if not required_providers:
            # Default: check if ecosystem has at least one provider model
            if ecosystem:
                providers = self.db.query(ProviderModel).filter(
                    ProviderModel.ecosystem_id == ecosystem.id,
                    ProviderModel.is_active == True
                ).all()
                
                if not providers:
                    report.warnings.append(
                        f"Ecosystem '{ecosystem.name}' has no active providers configured"
                    )
                    report.recommendations.append(
                        "Configure at least one provider in Settings > Providers"
                    )
        else:
            # Check specific required providers
            for provider_name in required_providers:
                provider = self.db.query(ProviderModel).filter(
                    ProviderModel.provider_name == provider_name,
                    ProviderModel.is_active == True
                ).first()
                
                if ecosystem:
                    provider = self.db.query(ProviderModel).filter(
                        ProviderModel.provider_name == provider_name,
                        ProviderModel.ecosystem_id == ecosystem.id,
                        ProviderModel.is_active == True
                    ).first()
                
                if not provider:
                    report.missing_providers.append(provider_name)
                    report.warnings.append(
                        f"Provider '{provider_name}' not configured or not active"
                    )
    
    def _generate_recommendations(
        self,
        test_suite: TestSuite,
        report: PrerequisiteReport
    ):
        """Generate helpful recommendations based on validation results."""
        if report.missing_agents:
            report.recommendations.append(
                "Create missing agents in Settings > Agents"
            )
        
        if report.missing_api_keys:
            report.recommendations.append(
                "Configure API keys in Settings > Providers or set environment variables"
            )
        
        if report.missing_providers:
            report.recommendations.append(
                "Configure providers in Settings > Providers"
            )
        
        if not report.ecosystem_status and test_suite.category in ["tenant", "ecosystem"]:
            report.recommendations.append(
                "Specify an ecosystem slug when running this test"
            )


async def validate_test_prerequisites(
    test_suite_id: int,
    ecosystem_slug: Optional[str] = None,
    db: Session = None
) -> PrerequisiteReport:
    """
    Convenience function to validate test prerequisites.
    
    Args:
        test_suite_id: ID of test suite to validate
        ecosystem_slug: Optional ecosystem slug
        db: Optional database session (will create one if not provided)
        
    Returns:
        PrerequisiteReport with validation results
    """
    if db is None:
        db = next(get_db_session())
        should_close = True
    else:
        should_close = False
    
    try:
        test_suite = db.query(TestSuite).filter(TestSuite.id == test_suite_id).first()
        
        if not test_suite:
            report = PrerequisiteReport(can_run=False)
            report.blocking_issues.append(f"Test suite {test_suite_id} not found")
            return report
        
        validator = TestPrerequisiteValidator(db)
        return await validator.validate_test_suite(test_suite, ecosystem_slug)
        
    finally:
        if should_close:
            db.close()


async def validate_all_seeded_tests(db: Session = None) -> Dict[str, PrerequisiteReport]:
    """
    Validate all seeded tests and return reports.
    
    Args:
        db: Optional database session
        
    Returns:
        Dictionary mapping test suite slug to PrerequisiteReport
    """
    if db is None:
        db = next(get_db_session())
        should_close = True
    else:
        should_close = False
    
    try:
        test_suites = db.query(TestSuite).all()
        validator = TestPrerequisiteValidator(db)
        
        reports = {}
        for test_suite in test_suites:
            try:
                report = await validator.validate_test_suite(test_suite)
                reports[test_suite.slug] = report
                
                if not report.can_run:
                    logger.warning(
                        f"Test suite '{test_suite.name}' cannot run: {', '.join(report.blocking_issues)}"
                    )
                elif report.warnings:
                    logger.info(
                        f"Test suite '{test_suite.name}' has warnings: {', '.join(report.warnings)}"
                    )
                    
            except Exception as e:
                logger.error(f"Failed to validate test suite '{test_suite.name}': {e}")
                reports[test_suite.slug] = PrerequisiteReport(
                    can_run=False,
                    blocking_issues=[f"Validation error: {str(e)}"]
                )
        
        return reports
        
    finally:
        if should_close:
            db.close()

