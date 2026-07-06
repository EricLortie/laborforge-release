#!/usr/bin/env python3
"""
Phase 1 Testing Suite Runner

This script runs all Phase 1 tests to validate:
- RBAC and Tenancy Expansion
- Streaming Coverage Enhancement  
- Tool Usage E2E Testing

Usage:
    python scripts/run_phase1_tests.py [--docker] [--verbose] [--test-type TYPE]
"""

import sys
import os
import argparse
import subprocess
import time
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.append(str(project_root))


def _get_api_container_name() -> str:
    """
    Get the backend API container name.

    Dev stack container names follow the pattern documented in .cursorrules:
    - laborforge-dev-api-1
    """
    return os.getenv("LABORFORGE_API_CONTAINER", "laborforge-dev-api-1")

def run_command(command, description, verbose=False):
    """Run a command and return success status."""
    if verbose:
        print(f"Running: {command}")
    
    try:
        result = subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
        if verbose:
            print(f"SUCCESS: {description} completed successfully")
        return True
    except subprocess.CalledProcessError as e:
        if verbose:
            print(f"ERROR: {description} failed with exit code {e.returncode}")
            if e.stdout:
                print(f"STDOUT: {e.stdout}")
            if e.stderr:
                print(f"STDERR: {e.stderr}")
        return False

def run_pytest_tests(test_path, description, verbose=False):
    """Run pytest tests for a specific test file."""
    if verbose:
        print(f"\nRunning: {description}")
    
    # Check if test file exists
    if not os.path.exists(test_path):
        if verbose:
            print(f"ERROR: Test file not found: {test_path}")
        return False
    
    # Build pytest command
    cmd = f"python -m pytest {test_path}"
    if verbose:
        cmd += " -v"
    
    try:
        result = subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True)
        if verbose:
            print(f"SUCCESS: {description} completed successfully")
        return True
    except subprocess.CalledProcessError as e:
        if verbose:
            print(f"ERROR: {description} failed with exit code {e.returncode}")
            if e.stdout:
                print(f"STDOUT: {e.stdout}")
            if e.stderr:
                print(f"STDERR: {e.stderr}")
        return False


def run_test_category(category, description, verbose=False):
    """Run all tests in a specific category."""
    if verbose:
        print(f"\nRunning: {description}")
        print(f"Category: {category}")
    
    # Check if category directory exists
    category_path = f"tests/{category}"
    if not os.path.exists(category_path):
        if verbose:
            print(f"ERROR: Category directory not found: {category_path}")
        return False
    
    # Build pytest command for the category
    cmd = f"python -m pytest {category_path}"
    if verbose:
        cmd += " -v"
    
    try:
        result = subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True)
        if verbose:
            print(f"SUCCESS: {description} completed successfully")
        return True
    except subprocess.CalledProcessError as e:
        if verbose:
            print(f"ERROR: {description} failed with exit code {e.returncode}")
            if e.stdout:
                print(f"STDOUT: {e.stdout}")
            if e.stderr:
                print(f"STDERR: {e.stderr}")
        return False


def check_docker_environment():
    """Check if Docker environment is available and running."""
    print("Checking Docker environment...")
    
    try:
        # Check if Docker is running
        result = subprocess.run(["docker", "--version"], capture_output=True, text=True)
        if result.returncode != 0:
            print("ERROR: Docker is not running or not accessible")
            return False
        
        # Check if containers are running
        result = subprocess.run(["docker", "ps"], capture_output=True, text=True)
        if result.returncode != 0:
            print("ERROR: Failed to check Docker containers")
            return False
        
        # Look for LaborForge containers
        if "laborforge" not in result.stdout.lower():
            print("ERROR: LaborForge containers not found. Make sure to run docker-compose up first.")
            return False
        
        # Check specifically for the API container
        api_container = _get_api_container_name()
        api_result = subprocess.run(["docker", "ps", "--filter", f"name={api_container}"], capture_output=True, text=True)
        if api_container not in api_result.stdout:
            print(f"ERROR: API container not found ({api_container}). Make sure to run docker compose up first.")
            print("Tip: set LABORFORGE_API_CONTAINER to override the container name.")
            return False
        
        print("SUCCESS: Docker environment is ready")
        return True
        
    except Exception as e:
        print(f"ERROR: Error checking Docker environment: {e}")
        return False

def run_docker_tests(test_type=None):
    """Run tests inside Docker container."""
    print(f"Running {test_type or 'all'} tests in Docker container...")
    
    # Build the test path based on test type
    if test_type and test_type in ['unit', 'integration', 'performance', 'e2e']:
        test_path = f"tests/{test_type}"
        description = f"{test_type.title()} Tests"
        
        # Validate that the test directory exists
        if not os.path.exists(test_path):
            print(f"ERROR: Test directory not found: {test_path}")
            print("Available test directories:")
            for cat in ['unit', 'integration', 'performance', 'e2e']:
                if os.path.exists(f"tests/{cat}"):
                    print(f"  - tests/{cat}")
            return False
    else:
        test_path = "tests"
        description = "All Tests"
    
    api_container = _get_api_container_name()

    # Run tests in the API container
    cmd = f"docker exec {api_container} python -m pytest {test_path} -v --tb=short --maxfail=5"
    
    print(f"Executing Docker command: {cmd}")
    
    # First, let's check if pytest is available in Docker
    pytest_check = f"docker exec {api_container} python -c \"import pytest; print(f'pytest version: {pytest.__version__}')\""
    print(f"Debug: Checking pytest availability...")
    pytest_result = subprocess.run(pytest_check, shell=True, capture_output=True, text=True)
    if pytest_result.stdout:
        print(f"pytest check: {pytest_result.stdout.strip()}")
    if pytest_result.stderr:
        print(f"pytest check stderr: {pytest_result.stderr.strip()}")
    
    # Check what's in the test directory inside Docker
    debug_cmd = f"docker exec {api_container} ls -la {test_path}"
    print(f"Debug: Checking test directory contents...")
    debug_result = subprocess.run(debug_cmd, shell=True, capture_output=True, text=True)
    if debug_result.stdout:
        print(f"Test directory contents:")
        print(debug_result.stdout)
    if debug_result.stderr:
        print(f"Debug stderr: {debug_result.stderr}")
    
    try:
        # Capture output to parse test results
        result = subprocess.run(cmd, shell=True, check=False, capture_output=True, text=True)
        
        if result.returncode == 0:
            print(f"Docker {description} completed successfully")
        else:
            print(f"Docker {description} failed with exit code {result.returncode}")
        
        # Display test output
        if result.stdout:
            print("\n" + "="*60)
            print("           DOCKER TEST OUTPUT")
            print("="*60)
            print(result.stdout)
        
        if result.stderr:
            print("\n" + "="*60)
            print("           DOCKER TEST ERRORS")
            print("="*60)
            print(result.stderr)
        
        # Display test results summary
        if result.stdout:
            # Count test results from output
            lines = result.stdout.split('\n')
            passed = sum(1 for line in lines if 'PASSED' in line or 'passed' in line)
            failed = sum(1 for line in lines if 'FAILED' in line or 'failed' in line)
            errors = sum(1 for line in lines if 'ERROR' in line or 'error' in line)
            
            print(f"\nTest Summary:")
            print(f"  Passed: {passed}")
            print(f"  Failed: {failed}")
            print(f"  Errors: {errors}")
            print(f"  Total: {passed + failed + errors}")
        
        return result.returncode == 0
        
    except Exception as e:
        print(f"Error executing Docker command: {e}")
        return False

def run_specific_test_type(test_type, verbose=False):
    """Run tests for a specific type."""
    test_mapping = {
        # New purpose-based categories
        'unit': {
            'path': 'tests/unit',
            'description': 'Unit Tests (Fast, Mocked)'
        },
        'integration': {
            'path': 'tests/integration',
            'description': 'Integration Tests (LLM Interactions)'
        },
        'performance': {
            'path': 'tests/performance',
            'description': 'Performance Tests (Load & Streaming)'
        },
        'e2e': {
            'path': 'tests/e2e',
            'description': 'E2E Tests (User Workflows)'
        },
        # Legacy Phase 1 categories (for backward compatibility)
        'rbac': {
            'path': 'tests/integration/ecosystems/test_rbac_expanded.py',
            'description': 'RBAC and Tenancy Expansion Tests'
        },
        'streaming': {
            'path': 'tests/performance/streaming/test_streaming_coverage.py', 
            'description': 'Streaming Coverage Enhancement Tests'
        },
        'tools': {
            'path': 'tests/integration/tools/test_tool_usage_e2e.py',
            'description': 'Tool Usage E2E Tests'
        },
        'legacy_phase1': {
            'path': 'tests/integration',
            'description': 'Legacy Phase 1 Tests'
        }
    }
    
    if test_type not in test_mapping:
        print(f"ERROR: Unknown test type: {test_type}")
        print(f"Available types: {', '.join(test_mapping.keys())}")
        return False
    
    test_info = test_mapping[test_type]
    
    # Use category-based execution for new test types
    if test_type in ['unit', 'integration', 'performance', 'e2e']:
        return run_test_category(test_type, test_info['description'], verbose)
    else:
        # Use file-based execution for legacy test types
        return run_pytest_tests(test_info['path'], test_info['description'], verbose)

def main():
    """Main test runner function."""
    parser = argparse.ArgumentParser(description='Run Phase 1 Testing Suite')
    parser.add_argument('--docker', action='store_true', help='Run tests in Docker container')
    parser.add_argument('--verbose', action='store_true', help='Verbose output')
    parser.add_argument('--test-type', 
                       choices=['unit', 'integration', 'performance', 'e2e', 'rbac', 'streaming', 'tools', 'legacy_phase1', 'all'], 
                       default='all', help='Type of tests to run')
    
    args = parser.parse_args()
    
    print("Phase 1 Testing Suite Runner")
    print("=" * 50)
    
    # Check environment
    if args.docker:
        if not check_docker_environment():
            print("ERROR: Cannot proceed with Docker tests. Exiting.")
            return 1
        
        print(f"Docker mode enabled. Running {args.test_type} tests...")
        # Pass test_type to Docker function
        return run_docker_tests(args.test_type)
    
    # Run local tests
    if args.test_type == 'all':
        print("Running all tests...")
        
        test_results = []
        
        # Unit Tests
        test_results.append(
            run_test_category('unit', 'Unit Tests', args.verbose)
        )
        
        # Integration Tests
        test_results.append(
            run_test_category('integration', 'Integration Tests', args.verbose)
        )
        
        # Performance Tests
        test_results.append(
            run_test_category('performance', 'Performance Tests', args.verbose)
        )
        
        # E2E Tests
        test_results.append(
            run_test_category('e2e', 'E2E Tests', args.verbose)
        )
        
        # Summary
        passed = sum(test_results)
        total = len(test_results)
        
        print(f"\nTest Summary:")
        print(f"Passed: {passed}/{total}")
        print(f"Failed: {total - passed}/{total}")
        
        if passed == total:
            print("SUCCESS: All Phase 1 tests passed!")
            return 0
        else:
            print("ERROR: Some Phase 1 tests failed")
            return 1
    
    else:
        # Run specific test type
        return run_specific_test_type(args.test_type, args.verbose)

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code) 