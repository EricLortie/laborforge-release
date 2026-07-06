"""
Test Discovery Module

This module provides utilities for discovering and categorizing tests
based on the new purpose-driven directory structure.
"""

import os
import importlib.util
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass

from modules.models import TestSuite, TestExecution


@dataclass
class DiscoveredTest:
    """Represents a discovered test file."""
    file_path: str
    test_name: str
    category: str
    subcategory: str
    test_count: int
    estimated_duration: float
    tags: List[str]
    dependencies: List[str]


class TestDiscoveryEngine:
    """Discovers and categorizes tests based on directory structure."""
    
    def __init__(self, tests_root: str = "tests"):
        self.tests_root = Path(tests_root)
        self.categories = {
            "unit": {
                "description": "Fast, mocked, isolated tests",
                "subcategories": [
                    "imports", "system", "agents", "api", "database", 
                    "auth", "tasks", "installer", "scheduler", "users", 
                    "providers", "analytics", "pricing", "frontend"
                ]
            },
            "integration": {
                "description": "LLM interactions, real APIs, tool usage",
                "subcategories": [
                    "agents", "tools", "conversations", "ecosystems", "auth"
                ]
            },
            "performance": {
                "description": "Load testing, performance validation",
                "subcategories": [
                    "streaming", "load", "memory"
                ]
            },
            "e2e": {
                "description": "Complete user workflows, admin processes",
                "subcategories": [
                    "user_workflows", "admin_workflows"
                ]
            }
        }
    
    def discover_tests(self, category: Optional[str] = None, subcategory: Optional[str] = None) -> List[DiscoveredTest]:
        """Discover tests in the specified category and subcategory."""
        discovered_tests = []
        
        if category and subcategory:
            # Discover specific subcategory
            path = self.tests_root / category / subcategory
            if path.exists():
                discovered_tests.extend(self._scan_directory(path, category, subcategory))
        elif category:
            # Discover all subcategories in category
            path = self.tests_root / category
            if path.exists():
                for subdir in path.iterdir():
                    if subdir.is_dir():
                        discovered_tests.extend(self._scan_directory(subdir, category, subdir.name))
        else:
            # Discover all tests
            for cat in self.categories:
                cat_path = self.tests_root / cat
                if cat_path.exists():
                    # Scan subdirectories
                    for subdir in cat_path.iterdir():
                        if subdir.is_dir():
                            discovered_tests.extend(self._scan_directory(subdir, cat, subdir.name))
                    
                    # Also scan the category directory itself for files directly in it
                    discovered_tests.extend(self._scan_directory(cat_path, cat, "root"))
        
        return discovered_tests
    
    def _scan_directory(self, directory: Path, category: str, subcategory: str) -> List[DiscoveredTest]:
        """Scan a directory for test files."""
        tests = []
        
        for file_path in directory.glob("test_*.py"):
            test_info = self._analyze_test_file(file_path, category, subcategory)
            if test_info:
                tests.append(test_info)
        
        return tests
    
    def _analyze_test_file(self, file_path: Path, category: str, subcategory: str) -> Optional[DiscoveredTest]:
        """Analyze a test file to extract metadata."""
        try:
            # Count test functions
            test_count = self._count_test_functions(file_path)
            
            # Include files even if they have 0 test functions (they might be scripts)
            # but mark them appropriately
            if test_count == 0:
                # Check if it's a script file
                if self._is_script_file(file_path):
                    test_count = 1  # Count as 1 "test" for scripts
                else:
                    return None  # Skip files that are neither tests nor scripts
            
            # Estimate duration based on category
            duration_map = {
                "unit": 0.1,
                "integration": 2.0,
                "performance": 10.0,
                "e2e": 5.0
            }
            estimated_duration = duration_map.get(category, 1.0) * test_count
            
            # Extract tags from file content
            tags = self._extract_tags(file_path)
            
            # Determine dependencies
            dependencies = self._extract_dependencies(file_path)
            
            return DiscoveredTest(
                file_path=str(file_path),
                test_name=file_path.stem,
                category=category,
                subcategory=subcategory,
                test_count=test_count,
                estimated_duration=estimated_duration,
                tags=tags,
                dependencies=dependencies
            )
        except Exception as e:
            print(f"Error analyzing {file_path}: {e}")
            return None
    
    def _count_test_functions(self, file_path: Path) -> int:
        """Count test functions in a test file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Simple heuristic: count lines starting with "def test_"
            lines = content.split('\n')
            test_functions = [line for line in lines if line.strip().startswith('def test_')]
            return len(test_functions)
        except Exception:
            return 0
    
    def _is_script_file(self, file_path: Path) -> bool:
        """Check if a file is a script file (has main function or print statements)."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Check for common script patterns
            lines = content.lower().split('\n')
            
            # Has main function
            if 'if __name__ == "__main__":' in content:
                return True
            
            # Has print statements (likely a script)
            if any('print(' in line for line in lines):
                return True
            
            # Has shebang
            if content.startswith('#!/'):
                return True
            
            return False
        except Exception:
            return False
    
    def _extract_tags(self, file_path: Path) -> List[str]:
        """Extract tags from test file content."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            tags = []
            
            # Look for pytest.mark decorators
            lines = content.split('\n')
            for line in lines:
                line = line.strip()
                if line.startswith('@pytest.mark.'):
                    # Extract tag name
                    tag = line.split('.')[1].split('(')[0]
                    tags.append(tag)
            
            return tags
        except Exception:
            return []
    
    def _extract_dependencies(self, file_path: Path) -> List[str]:
        """Extract dependencies from test file content."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            dependencies = []
            
            # Look for common dependency patterns
            if "docker" in content.lower():
                dependencies.append("docker")
            if "database" in content.lower():
                dependencies.append("database")
            if "network" in content.lower():
                dependencies.append("network")
            if "llm" in content.lower() or "openai" in content.lower() or "anthropic" in content.lower():
                dependencies.append("llm_api")
            
            return dependencies
        except Exception:
            return []
    
    def get_test_summary(self) -> Dict[str, Any]:
        """Get a summary of all discovered tests."""
        all_tests = self.discover_tests()
        
        summary = {
            "total_tests": len(all_tests),
            "total_test_functions": sum(t.test_count for t in all_tests),
            "estimated_total_duration": sum(t.estimated_duration for t in all_tests),
            "categories": {}
        }
        
        for category in self.categories:
            cat_tests = [t for t in all_tests if t.category == category]
            summary["categories"][category] = {
                "test_count": len(cat_tests),
                "function_count": sum(t.test_count for t in cat_tests),
                "estimated_duration": sum(t.estimated_duration for t in cat_tests),
                "subcategories": {}
            }
            
            for subcat in self.categories[category]["subcategories"]:
                subcat_tests = [t for t in cat_tests if t.subcategory == subcat]
                summary["categories"][category]["subcategories"][subcat] = {
                    "test_count": len(subcat_tests),
                    "function_count": sum(t.test_count for t in subcat_tests),
                    "estimated_duration": sum(t.estimated_duration for t in subcat_tests)
                }
        
        return summary
    
    def find_tests_by_tag(self, tag: str) -> List[DiscoveredTest]:
        """Find tests that have a specific tag."""
        all_tests = self.discover_tests()
        return [t for t in all_tests if tag in t.tags]
    
    def find_tests_by_dependency(self, dependency: str) -> List[DiscoveredTest]:
        """Find tests that require a specific dependency."""
        all_tests = self.discover_tests()
        return [t for t in all_tests if dependency in t.dependencies]


# Global instance for easy access
test_discovery = TestDiscoveryEngine() 