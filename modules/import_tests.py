"""
Test Import Module

This module imports test definitions from CSV files in the /import/tests/ subfolder structure.
It follows the same pattern as the existing import_data.py module for consistency.
"""

import csv
import os
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from datetime import datetime

from modules.database import SessionLocal
from modules.models import (
    TestSuite, TestPrompt, TestVariable, Ecosystem, Agent
)

logger = logging.getLogger(__name__)


class TestImporter:
    """Handles import of test definitions from CSV files."""
    
    def __init__(self, tests_dir: str = "imports/tests"):
        self.tests_dir = Path(tests_dir)
        self.db = SessionLocal()
        
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def import_all_tests(self) -> Dict[str, Any]:
        """Import all test definitions from CSV files."""
        results = {
            "test_suites": [],
            "test_prompts": [],
            "test_variables": [],
            "errors": []
        }
        
        if not self.tests_dir.exists():
            logger.warning(f"Tests directory {self.tests_dir} does not exist")
            return results
        
        logger.info(f"Importing test definitions from {self.tests_dir}")
        
        # Find all test category subdirectories
        test_categories = [d for d in self.tests_dir.iterdir() if d.is_dir()]
        logger.info(f"Found {len(test_categories)} test categories: {[d.name for d in test_categories]}")
        
        for category_dir in test_categories:
            category_name = category_dir.name
            logger.info(f"Processing test category: {category_name}")
            
            try:
                category_results = self._import_test_category(category_dir, category_name)
                results["test_suites"].extend(category_results["test_suites"])
                results["test_prompts"].extend(category_results["test_prompts"])
                results["test_variables"].extend(category_results["test_variables"])
                
                if category_results["errors"]:
                    results["errors"].extend(category_results["errors"])
                    
            except Exception as e:
                error_msg = f"Error importing test category {category_name}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)
        
        logger.info(f"Test import completed: {len(results['test_suites'])} test suites, {len(results['test_prompts'])} test prompts, {len(results['test_variables'])} test variables")
        return results
    
    def _import_test_category(self, category_dir: Path, category_name: str) -> Dict[str, List]:
        """Import tests from a specific category directory."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": [], "errors": []}
        
        # Import test suites
        suites_file = category_dir / "test_suites.csv"
        if suites_file.exists():
            try:
                suite_results = self._import_test_suites(suites_file, category_name)
                results["test_suites"].extend(suite_results["test_suites"])
                results["test_prompts"].extend(suite_results["test_prompts"])
                results["test_variables"].extend(suite_results["test_variables"])
                logger.info(f"  Imported {len(suite_results['test_suites'])} test suites from {category_name}")
            except Exception as e:
                error_msg = f"Error importing test suites from {category_name}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)
        else:
            logger.warning(f"  Test suites file not found: {suites_file}")
        
        # Import test prompts
        prompts_file = category_dir / "test_prompts.csv"
        if prompts_file.exists():
            try:
                prompt_results = self._import_test_prompts(prompts_file, category_name)
                results["test_prompts"].extend(prompt_results)
                logger.info(f"  Imported {len(prompt_results)} test prompts from {category_name}")
            except Exception as e:
                error_msg = f"Error importing test prompts from {category_name}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)
        else:
            logger.warning(f"  Test prompts file not found: {prompts_file}")
        
        # Import test variables
        variables_file = category_dir / "test_variables.csv"
        if variables_file.exists():
            try:
                variable_results = self._import_test_variables(variables_file, category_name)
                results["test_variables"].extend(variable_results)
                logger.info(f"  Imported {len(variable_results)} test variables from {category_name}")
            except Exception as e:
                error_msg = f"Error importing test variables from {category_name}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)
        else:
            logger.warning(f"  Test variables file not found: {variables_file}")
        
        return results
    
    def _import_test_suites(self, suites_file: Path, category_name: str) -> Dict[str, List]:
        """Import test suites from CSV file."""
        results = {"test_suites": [], "test_prompts": [], "test_variables": []}
        
        with open(suites_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # Parse JSON fields
                    test_config = self._parse_json_field(row.get('test_config', '{}'))
                    variables = self._parse_json_field(row.get('variables', '{}'))
                    tags = self._parse_list_field(row.get('tags', ''))
                    agent_ids = self._parse_list_field(row.get('agent_ids', ''))
                    
                    # Get ecosystem if specified
                    ecosystem_id = None
                    if row.get('ecosystem_slug'):
                        ecosystem = self.db.query(Ecosystem).filter_by(slug=row['ecosystem_slug']).first()
                        if ecosystem:
                            ecosystem_id = ecosystem.id
                        else:
                            logger.warning(f"Ecosystem with slug '{row['ecosystem_slug']}' not found for test suite '{row.get('name', 'Unknown')}'")
                    
                    # Parse agent IDs if specified
                    parsed_agent_ids = []
                    if agent_ids:
                        for agent_slug in agent_ids:
                            agent = self.db.query(Agent).filter_by(slug=agent_slug).first()
                            if agent:
                                parsed_agent_ids.append(agent.id)
                            else:
                                logger.warning(f"Agent with slug '{agent_slug}' not found for test suite '{row.get('name', 'Unknown')}'")
                    
                    # Create test suite
                    test_suite = TestSuite(
                        name=row.get('name', 'Unnamed Test Suite'),
                        slug=row.get('slug', f"{category_name}-{len(results['test_suites'])}"),
                        description=row.get('description', ''),
                        category=category_name,
                        test_type=row.get('test_type', 'functional'),
                        execution_mode=row.get('execution_mode', 'manual'),
                        schedule_cron=row.get('schedule_cron'),
                        requires_agents=row.get('requires_agents', 'false').lower() == 'true',
                        ecosystem_id=ecosystem_id,
                        agent_ids=parsed_agent_ids,
                        is_active=row.get('is_active', 'true').lower() == 'true',
                        timeout_seconds=int(row.get('timeout_seconds', 300)),
                        max_retries=int(row.get('max_retries', 1)),
                        parallel_execution=row.get('parallel_execution', 'false').lower() == 'true',
                        tags=tags,
                        test_config=test_config,
                        variables=variables
                    )
                    
                    self.db.add(test_suite)
                    self.db.flush()  # Get the ID
                    
                    results["test_suites"].append({
                        "id": test_suite.id,
                        "name": test_suite.name,
                        "slug": test_suite.slug,
                        "category": test_suite.category
                    })
                    
                except Exception as e:
                    logger.error(f"Error importing test suite row: {e}")
                    continue
        
        self.db.commit()
        return results
    
    def _import_test_prompts(self, prompts_file: Path, category_name: str) -> List[Dict[str, Any]]:
        """Import test prompts from CSV file."""
        results = []
        
        with open(prompts_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # Get test suite if specified
                    test_suite_id = None
                    if row.get('test_suite_slug'):
                        test_suite = self.db.query(TestSuite).filter_by(slug=row['test_suite_slug']).first()
                        if test_suite:
                            test_suite_id = test_suite.id
                        else:
                            logger.warning(f"Test suite with slug '{row['test_suite_slug']}' not found for prompt '{row.get('name', 'Unknown')}'")
                            continue
                    
                    # Get ecosystem if specified
                    ecosystem_id = None
                    if row.get('ecosystem_slug'):
                        ecosystem = self.db.query(Ecosystem).filter_by(slug=row['ecosystem_slug']).first()
                        if ecosystem:
                            ecosystem_id = ecosystem.id
                    
                    # Parse tags
                    tags = self._parse_list_field(row.get('tags', ''))
                    
                    # Create test prompt
                    test_prompt = TestPrompt(
                        name=row.get('name', 'Unnamed Prompt'),
                        description=row.get('description', ''),
                        prompt_type=row.get('prompt_type', 'instruction'),
                        content=row.get('content', ''),
                        test_suite_id=test_suite_id,
                        ecosystem_id=ecosystem_id,
                        is_system_prompt=row.get('is_system_prompt', 'false').lower() == 'true',
                        priority=int(row.get('priority', 1)),
                        is_active=row.get('is_active', 'true').lower() == 'true',
                        tags=tags
                    )
                    
                    self.db.add(test_prompt)
                    self.db.flush()  # Get the ID
                    
                    results.append({
                        "id": test_prompt.id,
                        "name": test_prompt.name,
                        "test_suite_id": test_prompt.test_suite_id,
                        "prompt_type": test_prompt.prompt_type
                    })
                    
                except Exception as e:
                    logger.error(f"Error importing test prompt row: {e}")
                    continue
        
        self.db.commit()
        return results
    
    def _import_test_variables(self, variables_file: Path, category_name: str) -> List[Dict[str, Any]]:
        """Import test variables from CSV file."""
        results = []
        
        with open(variables_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # Get test suite if specified
                    test_suite_id = None
                    if row.get('test_suite_slug'):
                        test_suite = self.db.query(TestSuite).filter_by(slug=row['test_suite_slug']).first()
                        if test_suite:
                            test_suite_id = test_suite.id
                        else:
                            logger.warning(f"Test suite with slug '{row['test_suite_slug']}' not found for variable '{row.get('name', 'Unknown')}'")
                            continue
                    
                    # Create test variable
                    test_variable = TestVariable(
                        name=row.get('name', 'unnamed_variable'),
                        value=row.get('value', ''),
                        value_type=row.get('value_type', 'string'),
                        test_suite_id=test_suite_id,
                        is_global=row.get('is_global', 'false').lower() == 'true',
                        is_encrypted=row.get('is_encrypted', 'false').lower() == 'true',
                        is_required=row.get('is_required', 'true').lower() == 'true',
                        default_value=row.get('default_value', ''),
                        description=row.get('description', '')
                    )
                    
                    self.db.add(test_variable)
                    self.db.flush()  # Get the ID
                    
                    results.append({
                        "id": test_variable.id,
                        "name": test_variable.name,
                        "test_suite_id": test_variable.test_suite_id,
                        "value_type": test_variable.value_type
                    })
                    
                except Exception as e:
                    logger.error(f"Error importing test variable row: {e}")
                    continue
        
        self.db.commit()
        return results
    
    def _parse_json_field(self, value: str) -> Any:
        """Parse JSON field from CSV string."""
        import json
        if not value or value == 'null' or value == '':
            return {}
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            logger.warning(f"Failed to parse JSON field: {value}")
            return {}
    
    def _parse_list_field(self, value: str) -> List[str]:
        """Parse list field from CSV string (comma-separated)."""
        if not value or value == '':
            return []
        try:
            # Split by comma and strip whitespace
            items = [item.strip() for item in value.split(',') if item.strip()]
            return items
        except Exception as e:
            logger.warning(f"Failed to parse list field: {value}")
            return []


def import_tests(tests_dir: str = "imports/tests") -> Dict[str, Any]:
    """Import all test definitions from CSV files."""
    importer = TestImporter(tests_dir)
    return importer.import_all_tests()


if __name__ == "__main__":
    # REMOVED: Automatic seeding - this was causing issues!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Import tests module loaded - use import_tests() function explicitly") 