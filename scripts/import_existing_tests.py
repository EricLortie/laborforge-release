#!/usr/bin/env python3
"""
Import Existing Tests into New Database-Driven Test System

This script analyzes existing test files and converts them into TestSuite records
in the new database-driven testing system. It preserves the structure and logic
while making tests configurable and manageable through the frontend.
"""

import os
import re
import ast
import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
from datetime import datetime

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Test directories to scan
TEST_DIRS = ["tests", "scripts"]
# File patterns to include
TEST_PATTERNS = ["*.py", "test_*.py", "*_test.py"]
# Exclude patterns
EXCLUDE_PATTERNS = ["__pycache__", ".git", "node_modules", "venv", "env"]

class TestFileAnalyzer:
    """Analyzes test files to extract metadata and structure."""
    
    def __init__(self, root_path: str):
        self.root_path = Path(root_path)
        self.test_files: List[Dict[str, Any]] = []
    
    def discover_test_files(self) -> List[Dict[str, Any]]:
        """Discover all test files in the project."""
        logger.info(f"Scanning for test files in {self.root_path}")
        
        for base_dir in TEST_DIRS:
            base_path = self.root_path / base_dir
            if not base_path.exists():
                logger.warning(f"Directory {base_dir} does not exist")
                continue
            
            logger.info(f"Scanning directory: {base_dir}")
            for file_path in base_path.rglob("*.py"):
                if self._should_include_file(file_path):
                    test_info = self._analyze_test_file(file_path)
                    if test_info:
                        self.test_files.append(test_info)
        
        logger.info(f"Found {len(self.test_files)} test files")
        return self.test_files
    
    def _should_include_file(self, file_path: Path) -> bool:
        """Determine if a file should be included in the analysis."""
        # Check exclude patterns
        for pattern in EXCLUDE_PATTERNS:
            if pattern in str(file_path):
                return False
        
        # Check if it's a test file
        filename = file_path.name
        if filename.startswith("test_") or filename.endswith("_test.py"):
            return True
        
        # Check if it contains test functions or classes
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            if any(keyword in content.lower() for keyword in ["test_", "def test", "class test", "pytest"]):
                return True
        except Exception:
            pass
        
        return False
    
    def _analyze_test_file(self, file_path: Path) -> Optional[Dict[str, Any]]:
        """Analyze a single test file to extract metadata."""
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            relative_path = file_path.relative_to(self.root_path)
            
            # Parse AST
            tree = ast.parse(content)
            
            # Extract test functions and classes
            test_functions = []
            test_classes = []
            imports = []
            
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name.startswith("test"):
                    test_functions.append({
                        "name": node.name,
                        "docstring": ast.get_docstring(node) or "",
                        "lineno": node.lineno
                    })
                elif isinstance(node, ast.ClassDef) and (
                    node.name.startswith("Test") or 
                    "test" in node.name.lower()
                ):
                    class_methods = []
                    for child in ast.walk(node):
                        if isinstance(child, ast.FunctionDef) and child.name.startswith("test"):
                            class_methods.append({
                                "name": child.name,
                                "docstring": ast.get_docstring(child) or "",
                                "lineno": child.lineno
                            })
                    
                    test_classes.append({
                        "name": node.name,
                        "docstring": ast.get_docstring(node) or "",
                        "methods": class_methods,
                        "lineno": node.lineno
                    })
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    for alias in node.names:
                        imports.append(f"{module}.{alias.name}")
            
            # Determine category based on file path and content
            category = self._determine_category(relative_path, content, imports)
            
            # Determine test type
            test_type = self._determine_test_type(content, test_functions, test_classes)
            
            # Extract tags
            tags = self._extract_tags(relative_path, content)
            
            # Determine if agents are required
            requires_agents = self._requires_agents(content, imports)
            
            # Determine ecosystem
            ecosystem_id = self._determine_ecosystem(relative_path, content)
            
            return {
                "file_path": str(relative_path),
                "suite": str(relative_path.parent).replace("\\", "/"),
                "name": file_path.stem,
                "category": category,
                "test_type": test_type,
                "requires_agents": requires_agents,
                "ecosystem_id": ecosystem_id,
                "tags": tags,
                "test_functions": test_functions,
                "test_classes": test_classes,
                "imports": imports,
                "content_preview": content[:500] + "..." if len(content) > 500 else content,
                "line_count": len(content.splitlines())
            }
            
        except Exception as e:
            logger.error(f"Failed to analyze {file_path}: {e}")
            return None
    
    def _determine_category(self, file_path: Path, content: str, imports: List[str]) -> str:
        """Determine the test category based on file path and content."""
        path_str = str(file_path).lower()
        content_lower = content.lower()
        
        # Check for ecosystem-specific tests
        if any(term in path_str for term in ["ecosystem", "tenant", "laborforge"]):
            return "ecosystem"
        
        # Check for agent-specific tests
        if any(term in path_str or term in content_lower for term in ["agent", "agents", "llm", "model"]):
            return "agent"
        
        # Check for integration tests
        if any(term in path_str or term in content_lower for term in ["integration", "e2e", "end-to-end"]):
            return "integration"
        
        # Default to system tests
        return "system"
    
    def _determine_test_type(self, content: str, test_functions: List[Dict], test_classes: List[Dict]) -> str:
        """Determine the test type based on content and structure."""
        content_lower = content.lower()
        
        # Check for performance tests
        if any(term in content_lower for term in ["performance", "benchmark", "timing", "speed"]):
            return "performance"
        
        # Check for security tests
        if any(term in content_lower for term in ["security", "auth", "permission", "vulnerability"]):
            return "security"
        
        # Check for integration tests
        if any(term in content_lower for term in ["integration", "api", "database", "external"]):
            return "integration"
        
        # Default to functional tests
        return "functional"
    
    def _extract_tags(self, file_path: Path, content: str) -> List[str]:
        """Extract relevant tags from file path and content."""
        tags = set()
        path_str = str(file_path).lower()
        content_lower = content.lower()
        
        # Path-based tags
        if any(term in path_str for term in ["stream", "streaming", "sse"]):
            tags.add("streaming")
        if any(term in path_str for term in ["debate", "debates"]):
            tags.add("debates")
        if any(term in path_str for term in ["tool", "tools"]):
            tags.add("tools")
        if any(term in path_str for term in ["auth", "login", "jwt"]):
            tags.add("auth")
        if any(term in path_str for term in ["analytics"]):
            tags.add("analytics")
        if any(term in path_str for term in ["scheduler", "task"]):
            tags.add("scheduler")
        if any(term in path_str for term in ["agent", "agents"]):
            tags.add("agents")
        if any(term in path_str for term in ["conversation", "chat"]):
            tags.add("conversations")
        if any(term in path_str for term in ["database", "db", "sql"]):
            tags.add("database")
        if any(term in path_str for term in ["api", "endpoint", "http"]):
            tags.add("api")
        
        # Content-based tags
        if any(term in content_lower for term in ["async", "await", "asyncio"]):
            tags.add("async")
        if any(term in content_lower for term in ["mock", "patch", "unittest.mock"]):
            tags.add("mocking")
        if any(term in content_lower for term in ["fixture", "pytest.fixture"]):
            tags.add("fixtures")
        
        return sorted(list(tags))
    
    def _requires_agents(self, content: str, imports: List[str]) -> bool:
        """Determine if the test requires agents."""
        content_lower = content.lower()
        
        # Check imports
        agent_imports = ["agent", "llm", "model", "openai", "anthropic", "gemini"]
        if any(any(term in imp.lower() for term in agent_imports) for imp in imports):
            return True
        
        # Check content
        agent_terms = ["agent", "llm", "model", "openai", "anthropic", "gemini", "langchain"]
        if any(term in content_lower for term in agent_terms):
            return True
        
        return False
    
    def _determine_ecosystem(self, file_path: Path, content: str) -> Optional[int]:
        """Determine if the test is ecosystem-specific."""
        path_str = str(file_path).lower()
        content_lower = content.lower()
        
        # Check for LaborForge ecosystem
        if "laborforge" in path_str or "laborforge" in content_lower:
            # This would need to be updated with actual ecosystem ID from database
            return 1  # Assuming LaborForge ecosystem ID is 1
        
        return None


class TestSuiteGenerator:
    """Generates TestSuite records from analyzed test files."""
    
    def __init__(self, db_session):
        self.db_session = db_session
    
    def generate_test_suites(self, test_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Generate TestSuite records from analyzed test files."""
        test_suites = []
        
        for test_file in test_files:
            try:
                test_suite = self._create_test_suite_from_file(test_file)
                if test_suite:
                    test_suites.append(test_suite)
            except Exception as e:
                logger.error(f"Failed to generate test suite for {test_file['file_path']}: {e}")
        
        return test_suites
    
    def _create_test_suite_from_file(self, test_file: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Create a TestSuite record from a test file."""
        # Generate name from file path
        name = self._generate_suite_name(test_file)
        
        # Generate description
        description = self._generate_description(test_file)
        
        # Generate test configuration
        test_config = self._generate_test_config(test_file)
        
        # Generate variables
        variables = self._generate_variables(test_file)
        
        # Generate prompts
        prompts = self._generate_prompts(test_file)
        
        # Determine execution mode
        execution_mode = self._determine_execution_mode(test_file)
        
        return {
            "name": name,
            "description": description,
            "category": test_file["category"],
            "test_type": test_file["test_type"],
            "execution_mode": execution_mode,
            "is_active": True,
            "requires_agents": test_file["requires_agents"],
            "agent_ids": [],
            "ecosystem_id": test_file["ecosystem_id"],
            "test_config": test_config,
            "variables": variables,
            "prompts": prompts,
            "timeout_seconds": 300,  # Default 5 minutes
            "max_retries": 0,
            "parallel_execution": False,
            "tags": test_file["tags"],
            "source_file": test_file["file_path"]
        }
    
    def _generate_suite_name(self, test_file: Dict[str, Any]) -> str:
        """Generate a human-readable name for the test suite."""
        file_path = test_file["file_path"]
        name = test_file["name"]
        
        # Convert snake_case or kebab-case to Title Case
        name = re.sub(r'[-_]', ' ', name)
        name = name.title()
        
        # Add category prefix if not obvious
        if test_file["category"] != "system":
            name = f"{test_file['category'].title()} {name}"
        
        return name
    
    def _generate_description(self, test_file: Dict[str, Any]) -> str:
        """Generate a description for the test suite."""
        parts = []
        
        # Add file path
        parts.append(f"Auto-generated from {test_file['file_path']}")
        
        # Add test count
        total_tests = len(test_file["test_functions"]) + len(test_file["test_classes"])
        if total_tests > 0:
            parts.append(f"Contains {total_tests} test(s)")
        
        # Add category info
        if test_file["category"] != "system":
            parts.append(f"Category: {test_file['category']}")
        
        # Add tags
        if test_file["tags"]:
            parts.append(f"Tags: {', '.join(test_file['tags'])}")
        
        return ". ".join(parts)
    
    def _generate_test_config(self, test_file: Dict[str, Any]) -> Dict[str, Any]:
        """Generate test configuration from file analysis."""
        config = {
            "source_file": test_file["file_path"],
            "line_count": test_file["line_count"],
            "test_functions": test_file["test_functions"],
            "test_classes": test_file["test_classes"],
            "imports": test_file["imports"],
            "category": test_file["category"],
            "test_type": test_file["test_type"]
        }
        
        # Add specific configurations based on category
        if test_file["category"] == "ecosystem":
            config["ecosystem_specific"] = True
            config["ecosystem_id"] = test_file["ecosystem_id"]
        
        if test_file["requires_agents"]:
            config["agent_required"] = True
            config["agent_types"] = self._extract_agent_types(test_file)
        
        return config
    
    def _generate_variables(self, test_file: Dict[str, Any]) -> Dict[str, Any]:
        """Generate test variables from file analysis."""
        variables = {}
        
        # Extract potential environment variables
        content = test_file["content_preview"]
        env_pattern = r'os\.environ\[["\']([^"\']+)["\']\]'
        env_vars = re.findall(env_pattern, content)
        
        for env_var in env_vars:
            variables[env_var] = {
                "type": "environment",
                "required": True,
                "description": f"Environment variable: {env_var}"
            }
        
        # Extract potential configuration variables
        config_pattern = r'config\[["\']([^"\']+)["\']\]'
        config_vars = re.findall(config_pattern, content)
        
        for config_var in config_vars:
            variables[config_var] = {
                "type": "configuration",
                "required": False,
                "description": f"Configuration variable: {config_var}"
            }
        
        return variables
    
    def _generate_prompts(self, test_file: Dict[str, Any]) -> Dict[str, Any]:
        """Generate test prompts from file analysis."""
        prompts = {}
        
        # Extract potential test prompts from docstrings
        content = test_file["content_preview"]
        
        # Look for docstrings that might contain prompts
        docstring_pattern = r'"""(.*?)"""'
        docstrings = re.findall(docstring_pattern, content, re.DOTALL)
        
        for i, docstring in enumerate(docstrings):
            if len(docstring.strip()) > 20:  # Only consider substantial docstrings
                prompts[f"prompt_{i+1}"] = {
                    "type": "instruction",
                    "content": docstring.strip(),
                    "source": "docstring"
                }
        
        return prompts
    
    def _determine_execution_mode(self, test_file: Dict[str, Any]) -> str:
        """Determine the appropriate execution mode for the test suite."""
        # System tests should run on startup
        if test_file["category"] == "system":
            return "system_start"
        
        # Integration tests might run on restart
        if test_file["category"] == "integration":
            return "system_restart"
        
        # Default to manual execution
        return "manual"
    
    def _extract_agent_types(self, test_file: Dict[str, Any]) -> List[str]:
        """Extract agent types from imports and content."""
        agent_types = []
        content_lower = test_file["content_preview"].lower()
        
        if "openai" in content_lower:
            agent_types.append("openai")
        if "anthropic" in content_lower:
            agent_types.append("anthropic")
        if "gemini" in content_lower:
            agent_types.append("gemini")
        if "langchain" in content_lower:
            agent_types.append("langchain")
        
        return agent_types


def main():
    """Main function to run the test import process."""
    logger.info("Starting test import process...")
    
    # Get current working directory
    root_path = os.getcwd()
    logger.info(f"Working directory: {root_path}")
    
    # Analyze test files
    analyzer = TestFileAnalyzer(root_path)
    test_files = analyzer.discover_test_files()
    
    if not test_files:
        logger.warning("No test files found")
        return
    
    # Generate test suite definitions
    # Note: In a real implementation, you would have a database session here
    # For now, we'll just generate the definitions
    generator = TestSuiteGenerator(None)
    test_suites = generator.generate_test_suites(test_files)
    
    # Output results
    logger.info(f"Generated {len(test_suites)} test suite definitions")
    
    # Save to JSON file for review
    output_file = "imported_test_suites.json"
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(test_suites, f, indent=2, ensure_ascii=False)
    
    logger.info(f"Test suite definitions saved to {output_file}")
    
    # Print summary
    print("\n" + "="*80)
    print("TEST IMPORT SUMMARY")
    print("="*80)
    
    for suite in test_suites:
        print(f"\n{suite['name']}")
        print(f"  Category: {suite['category']}")
        print(f"  Type: {suite['test_type']}")
        print(f"  Execution: {suite['execution_mode']}")
        print(f"  Source: {suite['source_file']}")
        print(f"  Tags: {', '.join(suite['tags'])}")
        if suite['requires_agents']:
            print(f"  Requires Agents: Yes")
        if suite['ecosystem_id']:
            print(f"  Ecosystem ID: {suite['ecosystem_id']}")
    
    print(f"\nTotal: {len(test_suites)} test suites")
    print(f"Details saved to: {output_file}")
    
    logger.info("Test import process completed successfully")


if __name__ == "__main__":
    main() 