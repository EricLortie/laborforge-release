"""
Test Suite Seeding Module

This module creates and configures test suites for the LaborForge testing system.
It provides pre-configured test suites for system health, ecosystem validation,
agent testing, and integration scenarios.
"""

import logging
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from datetime import datetime

from modules.database import SessionLocal
from modules.models import (
    TestSuite, TestPrompt, TestVariable, Ecosystem, Agent
)

logger = logging.getLogger(__name__)


class TestSuiteSeeder:
    """Handles seeding of test suites and related configurations."""
    
    def __init__(self):
        self.db = SessionLocal()
        
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def seed_all_test_suites(self) -> Dict[str, Any]:
        """Seed all test suites and configurations."""
        results = {
            "test_suites": [],
            "test_prompts": [],
            "test_variables": [],
            "errors": []
        }
        
        try:
            # Seed system test suites
            system_results = self._seed_system_test_suites()
            results["test_suites"].extend(system_results["test_suites"])
            results["test_prompts"].extend(system_results["test_prompts"])
            results["test_variables"].extend(system_results["test_variables"])
            
            # Seed ecosystem test suites
            ecosystem_results = self._seed_ecosystem_test_suites()
            results["test_suites"].extend(ecosystem_results["test_suites"])
            results["test_prompts"].extend(ecosystem_results["test_prompts"])
            results["test_variables"].extend(ecosystem_results["test_variables"])
            
            # Seed agent test suites
            agent_results = self._seed_agent_test_suites()
            results["test_suites"].extend(agent_results["test_suites"])
            results["test_prompts"].extend(agent_results["test_prompts"])
            results["test_variables"].extend(agent_results["test_variables"])
            
            # Seed integration test suites
            integration_results = self._seed_integration_test_suites()
            results["test_suites"].extend(integration_results["test_suites"])
            results["test_prompts"].extend(integration_results["test_prompts"])
            results["test_variables"].extend(integration_results["test_variables"])
            
            # Persist all changes. Without an explicit commit, the Session will roll back on close
            # and smoke tests won't be able to find seeded suites like `reset-smoke`.
            self.db.commit()

            logger.info(f"Successfully seeded {len(results['test_suites'])} test suites")
            return results
            
        except Exception as e:
            try:
                self.db.rollback()
            except Exception:
                pass
            error_msg = f"Error seeding test suites: {e}"
            logger.error(error_msg)
            results["errors"].append(error_msg)
            return results

    def _upsert_suite(self, suite: TestSuite) -> TestSuite:
        """Upsert a TestSuite by slug (global unique)."""
        existing = self.db.query(TestSuite).filter(TestSuite.slug == suite.slug).first()
        if existing:
            # Keep identity but refresh configuration fields.
            existing.name = suite.name
            existing.description = suite.description
            existing.category = suite.category
            existing.test_type = suite.test_type
            existing.execution_mode = suite.execution_mode
            existing.schedule_cron = suite.schedule_cron
            existing.is_active = suite.is_active
            existing.requires_agents = suite.requires_agents
            existing.agent_ids = suite.agent_ids
            existing.ecosystem_id = suite.ecosystem_id
            existing.test_config = suite.test_config
            existing.variables = suite.variables
            existing.prompts = suite.prompts
            existing.timeout_seconds = suite.timeout_seconds
            existing.max_retries = suite.max_retries
            existing.parallel_execution = suite.parallel_execution
            existing.tags = suite.tags
            return existing

        self.db.add(suite)
        self.db.flush()
        return suite

    def _upsert_prompt(self, prompt: TestPrompt) -> TestPrompt:
        """Upsert a TestPrompt by name (global unique)."""
        existing = self.db.query(TestPrompt).filter(TestPrompt.name == prompt.name).first()
        if existing:
            existing.description = prompt.description
            existing.prompt_type = prompt.prompt_type
            existing.content = prompt.content
            existing.variables = prompt.variables
            existing.test_suite_id = prompt.test_suite_id
            existing.agent_id = prompt.agent_id
            existing.ecosystem_id = prompt.ecosystem_id
            existing.is_system_prompt = prompt.is_system_prompt
            existing.priority = prompt.priority
            existing.is_active = prompt.is_active
            existing.tags = prompt.tags
            return existing

        self.db.add(prompt)
        self.db.flush()
        return prompt

    def _upsert_variable(self, var: TestVariable) -> TestVariable:
        """Upsert a TestVariable by (test_suite_id, ecosystem_id, is_global, name)."""
        existing = self.db.query(TestVariable).filter(
            TestVariable.test_suite_id == var.test_suite_id,
            TestVariable.ecosystem_id == var.ecosystem_id,
            TestVariable.is_global == var.is_global,
            TestVariable.name == var.name,
        ).first()
        if existing:
            existing.value = var.value
            existing.value_type = var.value_type
            existing.is_encrypted = var.is_encrypted
            existing.is_required = var.is_required
            existing.default_value = var.default_value
            existing.validation_rules = var.validation_rules
            existing.description = var.description
            return existing

        self.db.add(var)
        self.db.flush()
        return var
    
    def _seed_system_test_suites(self) -> Dict[str, List]:
        """Seed system-level test suites."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": []}
        
        # System Health Check Suite
        health_suite = TestSuite(
            name="System Health Check",
            slug="system-health-check",
            description="Comprehensive system health and connectivity tests",
            category="system",
            test_type="functional",
            execution_mode="system_start",
            requires_agents=False,
            is_active=True,
            timeout_seconds=120,
            max_retries=1,
            parallel_execution=False,
            tags=["health", "connectivity", "system"],
            test_config={
                "pytest_path": "tests/unit/test_health_and_metrics.py",
                "pytest_markers": [],
                "check_database": True,
                "check_redis": True,
                "check_external_apis": False,
                "memory_threshold_mb": 1024,
                "cpu_threshold_percent": 80
            },
            variables={
                "health_check_timeout": 30,
                "memory_warning_threshold": 512,
                "cpu_warning_threshold": 60
            }
        )
        health_suite = self._upsert_suite(health_suite)
        
        # Add system health prompts
        health_prompts = [
            TestPrompt(
                name="System Health Validation",
                description="Validate system components are functioning",
                prompt_type="validation",
                content="Please verify that all system components are operational and within acceptable performance thresholds.",
                test_suite_id=health_suite.id,
                is_system_prompt=True,
                priority=1,
                is_active=True,
                tags=["health", "validation"]
            ),
            TestPrompt(
                name="Database Connectivity Test",
                description="Test database connection and basic operations",
                prompt_type="instruction",
                content="Execute a simple database query to verify connectivity and response time.",
                test_suite_id=health_suite.id,
                is_system_prompt=False,
                priority=2,
                is_active=True,
                tags=["database", "connectivity"]
            )
        ]
        
        for prompt in health_prompts:
            results["test_prompts"].append(self._upsert_prompt(prompt))
        
        # Add system health variables
        health_variables = [
            TestVariable(
                name="db_connection_timeout",
                value="5",
                value_type="number",
                test_suite_id=health_suite.id,
                is_global=False,
                is_encrypted=False,
                is_required=True,
                default_value="5",
                description="Database connection timeout in seconds"
            ),
            TestVariable(
                name="health_check_interval",
                value="60",
                value_type="number",
                test_suite_id=health_suite.id,
                is_global=False,
                is_encrypted=False,
                is_required=True,
                default_value="60",
                description="Health check interval in seconds"
            )
        ]
        
        for variable in health_variables:
            results["test_variables"].append(self._upsert_variable(variable))
        
        results["test_suites"].append(health_suite)

        # Reset Smoke Suite (post-seed, no external keys)
        reset_smoke_suite = TestSuite(
            name="Reset Smoke Suite",
            slug="reset-smoke",
            description="Post-seed smoke checks for reset/install: DB, Redis, MCP discovery, API health",
            category="system",
            test_type="functional",
            execution_mode="system_start",
            requires_agents=False,
            is_active=True,
            timeout_seconds=120,
            max_retries=0,
            parallel_execution=False,
            tags=["reset", "smoke", "system"],
            test_config={
                "pytest_path": "tests/unit/system/test_reset_smoke.py",
                "pytest_markers": [],
                "check_external_apis": False,
            },
            variables={},
        )
        reset_smoke_suite = self._upsert_suite(reset_smoke_suite)
        results["test_suites"].append(reset_smoke_suite)
        
        # System Performance Suite
        perf_suite = TestSuite(
            name="System Performance Baseline",
            slug="system-performance-baseline",
            description="Real API and database performance tests with actual metrics (no mocks). Measures response times, throughput, and error rates for Admin Agent analysis.",
            category="system",
            test_type="performance",
            execution_mode="manual",  # Changed to manual for now
            schedule_cron=None,  # Can be enabled later: "0 */6 * * *"
            requires_agents=False,
            is_active=True,
            timeout_seconds=600,  # Increased for performance tests
            max_retries=0,
            parallel_execution=False,
            tags=["performance", "baseline", "monitoring", "api", "database"],
            test_config={
                "pytest_path": "tests/performance/test_api_performance.py",
                "pytest_markers": [],  # No markers needed, run all tests in file
                "measure_response_times": True,
                "measure_memory_usage": True,
                "measure_cpu_usage": True,
                "baseline_threshold": 0.2  # 20% degradation threshold
            },
            variables={
                "performance_threshold": 0.2,
                "measurement_duration": 60,
                "sample_interval": 5
            }
        )
        perf_suite = self._upsert_suite(perf_suite)
        
        results["test_suites"].append(perf_suite)
        
        self.db.commit()
        return results
    
    def _seed_ecosystem_test_suites(self) -> Dict[str, List]:
        """Seed ecosystem-specific test suites."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": []}
        
        # Get first ecosystem for seeding
        ecosystem = self.db.query(Ecosystem).first()
        if not ecosystem:
            logger.warning("No ecosystems found, skipping ecosystem test suites")
            return results
        
        # Ecosystem Configuration Validation Suite
        # NOTE: Only runs stable ecosystem tests (excludes invite tests which have fixture issues)
        config_suite = TestSuite(
            name="Ecosystem Configuration Validation",
            slug="ecosystem-config-validation",
            description="Validate ecosystem configuration and settings",
            category="ecosystem",
            test_type="functional",
            execution_mode="system_start",
            requires_agents=False,
            ecosystem_id=ecosystem.id,
            is_active=True,
            timeout_seconds=60,
            max_retries=1,
            parallel_execution=False,
            tags=["ecosystem", "configuration", "validation"],
            test_config={
                # Only run ecosystem creation test - invite tests have fixture issues in post-seed mode
                "pytest_path": "tests/integration/ecosystems/test_ecosystem_creation.py",
                "pytest_markers": [],
                "validate_settings": True,
                "validate_tools": True,
                "validate_permissions": True
            },
            variables={
                "config_validation_timeout": 30,
                "required_settings": ["system_prompt", "ecosystem_prompt"],
                "optional_settings": ["logo_url", "website_url"]
            }
        )
        config_suite = self._upsert_suite(config_suite)
        
        # Add ecosystem config prompts
        config_prompts = [
            TestPrompt(
                name="Ecosystem Settings Validation",
                description="Validate ecosystem configuration settings",
                prompt_type="validation",
                content="Verify that all required ecosystem settings are properly configured and valid.",
                test_suite_id=config_suite.id,
                ecosystem_id=ecosystem.id,
                is_system_prompt=True,
                priority=1,
                is_active=True,
                tags=["ecosystem", "settings", "validation"]
            )
        ]
        
        for prompt in config_prompts:
            results["test_prompts"].append(self._upsert_prompt(prompt))
        
        results["test_suites"].append(config_suite)
        
        # Ecosystem Tool Integration Suite
        tool_suite = TestSuite(
            name="Ecosystem Tool Integration",
            slug="ecosystem-tool-integration",
            description="Test ecosystem tool configuration and functionality",
            category="ecosystem",
            test_type="integration",
            execution_mode="manual",
            requires_agents=True,
            ecosystem_id=ecosystem.id,
            is_active=True,
            timeout_seconds=180,
            max_retries=2,
            parallel_execution=False,
            tags=["ecosystem", "tools", "integration"],
            test_config={
                "pytest_path": "tests/integration/test_tools.py",
                "pytest_markers": [],  # Run all tests in file
                "test_tool_configs": True,
                "test_tool_permissions": True,
                "test_tool_functionality": True
            },
            variables={
                "tool_test_timeout": 30,
                "required_tools": ["tavily_search_tool"],
                "optional_tools": ["web_search_tool"]
            }
        )
        tool_suite = self._upsert_suite(tool_suite)
        
        results["test_suites"].append(tool_suite)
        
        self.db.commit()
        return results
    
    def _seed_agent_test_suites(self) -> Dict[str, List]:
        """Seed agent-specific test suites."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": []}
        
        # Get system agents for testing
        system_agents = self.db.query(Agent).filter(Agent.is_platform_agent == True).all()
        if not system_agents:
            logger.warning("No system agents found, skipping agent test suites")
            return results
        
        # Agent Capability Test Suite
        # NOTE: Disabled because tests/integration/agents directory doesn't exist yet
        capability_suite = TestSuite(
            name="Agent Capability Validation",
            slug="agent-capability-validation",
            description="Test agent capabilities and tool usage (disabled: no tests yet)",
            category="agent",
            test_type="functional",
            execution_mode="manual",
            requires_agents=True,
            agent_ids=[agent.id for agent in system_agents[:3]],  # Test first 3 agents
            is_active=False,  # Disabled until tests/integration/agents exists
            timeout_seconds=300,
            max_retries=1,
            parallel_execution=True,
            tags=["agent", "capabilities", "tools"],
            test_config={
                "pytest_path": "tests/integration/agents",
                "pytest_markers": [],  # Run all tests in directory
                "test_tool_usage": True,
                "test_response_formats": True,
                "test_memory_functionality": True
            },
            variables={
                "capability_test_timeout": 60,
                "required_capabilities": ["tool_usage", "memory"],
                "test_scenarios": ["simple_query", "tool_integration", "memory_recall"]
            }
        )
        capability_suite = self._upsert_suite(capability_suite)
        
        # Add agent capability prompts
        capability_prompts = [
            TestPrompt(
                name="Agent Tool Usage Test",
                description="Test agent's ability to use tools effectively",
                prompt_type="scenario",
                content="You are a test agent. Please demonstrate your ability to use available tools by performing a simple search query.",
                test_suite_id=capability_suite.id,
                is_system_prompt=False,
                priority=1,
                is_active=True,
                tags=["agent", "tools", "testing"]
            ),
            TestPrompt(
                name="Agent Memory Test",
                description="Test agent's memory and recall capabilities",
                prompt_type="scenario",
                content="Please demonstrate your memory capabilities by recalling information from our previous conversation.",
                test_suite_id=capability_suite.id,
                is_system_prompt=False,
                priority=2,
                is_active=True,
                tags=["agent", "memory", "testing"]
            )
        ]
        
        for prompt in capability_prompts:
            results["test_prompts"].append(self._upsert_prompt(prompt))
        
        results["test_suites"].append(capability_suite)
        
        # Agent Interaction Test Suite
        interaction_suite = TestSuite(
            name="Agent Interaction Testing",
            slug="agent-interaction-testing",
            description="Test agent-to-agent and agent-to-user interactions",
            category="agent",
            test_type="integration",
            execution_mode="manual",
            requires_agents=True,
            agent_ids=[agent.id for agent in system_agents[:2]],  # Test first 2 agents
            is_active=True,
            timeout_seconds=240,
            max_retries=1,
            parallel_execution=False,
            tags=["agent", "interaction", "conversation"],
            test_config={
                "pytest_path": "tests/integration/conversations",
                "pytest_markers": [],  # Run all tests in directory
                "test_conversation_flow": True,
                "test_multi_agent_scenarios": True,
                "test_response_quality": True
            },
            variables={
                "interaction_test_timeout": 45,
                "conversation_topics": ["general_knowledge", "problem_solving", "creative_tasks"],
                "quality_metrics": ["relevance", "completeness", "helpfulness"]
            }
        )
        interaction_suite = self._upsert_suite(interaction_suite)
        
        results["test_suites"].append(interaction_suite)
        
        self.db.commit()
        return results
    
    def _seed_integration_test_suites(self) -> Dict[str, List]:
        """Seed integration test suites."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": []}
        
        # End-to-End Workflow Suite
        # NOTE: Disabled because tests/e2e directory has no test files yet (only conftest)
        workflow_suite = TestSuite(
            name="End-to-End Workflow Testing",
            slug="e2e-workflow-testing",
            description="Test complete user workflows from start to finish (disabled: no tests yet)",
            category="integration",
            test_type="integration",
            execution_mode="manual",
            requires_agents=True,
            is_active=False,  # Disabled until tests/e2e has actual test files
            timeout_seconds=600,
            max_retries=1,
            parallel_execution=False,
            tags=["integration", "workflow", "e2e"],
            test_config={
                "pytest_path": "tests/e2e",
                "pytest_markers": [],  # Run all tests in directory
                "test_user_journey": True,
                "test_data_flow": True,
                "test_error_handling": True
            },
            variables={
                "workflow_timeout": 120,
                "test_scenarios": ["user_onboarding", "agent_creation", "conversation_flow"],
                "error_scenarios": ["network_failure", "invalid_input", "timeout"]
            }
        )
        workflow_suite = self._upsert_suite(workflow_suite)
        
        # Add workflow prompts
        workflow_prompts = [
            TestPrompt(
                name="User Onboarding Workflow",
                description="Test complete user onboarding process",
                prompt_type="scenario",
                content="Simulate a new user onboarding process: account creation, ecosystem selection, and first agent interaction.",
                test_suite_id=workflow_suite.id,
                is_system_prompt=False,
                priority=1,
                is_active=True,
                tags=["workflow", "onboarding", "user_journey"]
            ),
            TestPrompt(
                name="Agent Creation Workflow",
                description="Test agent creation and configuration workflow",
                prompt_type="scenario",
                content="Test the complete agent creation workflow: configuration, tool assignment, and initial testing.",
                test_suite_id=workflow_suite.id,
                is_system_prompt=False,
                priority=2,
                is_active=True,
                tags=["workflow", "agent_creation", "configuration"]
            )
        ]
        
        for prompt in workflow_prompts:
            results["test_prompts"].append(self._upsert_prompt(prompt))
        
        results["test_suites"].append(workflow_suite)
        
        # API Integration Suite
        api_suite = TestSuite(
            name="API Integration Testing",
            slug="api-integration-testing",
            description="Test API endpoints and integration points",
            category="integration",
            test_type="functional",
            execution_mode="manual",
            requires_agents=False,
            is_active=True,
            timeout_seconds=300,
            max_retries=2,
            parallel_execution=True,
            tags=["integration", "api", "endpoints"],
            test_config={
                "pytest_path": "tests/unit/api",
                "pytest_markers": [],  # Run all tests in directory
                "test_auth_endpoints": True,
                "test_conversation_endpoints": True,
                "test_agent_endpoints": True,
                "test_tool_endpoints": True
            },
            variables={
                "api_test_timeout": 30,
                "required_endpoints": ["/auth", "/conversations", "/agents", "/tools"],
                "test_data_size": "medium"
            }
        )
        api_suite = self._upsert_suite(api_suite)
        
        results["test_suites"].append(api_suite)
        
        self.db.commit()
        return results
    
    def cleanup_test_suites(self):
        """Remove all test suites and related data."""
        try:
            # Delete in order due to foreign key constraints
            self.db.query(TestVariable).delete()
            self.db.query(TestPrompt).delete()
            self.db.query(TestSuite).delete()
            self.db.commit()
            logger.info("Cleaned up all test suites and related data")
        except Exception as e:
            logger.error(f"Error cleaning up test suites: {e}")
            self.db.rollback()


def seed_test_suites() -> Dict[str, Any]:
    """Main function to seed test suites."""
    seeder = TestSuiteSeeder()
    return seeder.seed_all_test_suites()


def cleanup_test_suites():
    """Main function to cleanup test suites."""
    seeder = TestSuiteSeeder()
    seeder.cleanup_test_suites()


if __name__ == "__main__":
    # REMOVED: Automatic seeding - this was causing issues!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Test suite seed module loaded - use seed_test_suites() function explicitly") 