#!/usr/bin/env python3
"""
Simple Test Runner for LaborForge

A unified test runner that works both locally and in Docker, designed for:
- Claude Code to easily run and review tests
- Developers to quickly run specific test scopes
- CI/CD integration with consistent output

Usage:
    python scripts/run_tests.py                          # Run unit tests (default)
    python scripts/run_tests.py --scope all              # Run all tests
    python scripts/run_tests.py --scope unit             # Unit tests only
    python scripts/run_tests.py --scope integration      # Integration tests
    python scripts/run_tests.py --scope prompt           # Prompt system tests
    python scripts/run_tests.py --file test_foo.py       # Specific file
    python scripts/run_tests.py --pattern "test_*budget*" # Pattern match
    python scripts/run_tests.py --docker                 # Force Docker execution
    python scripts/run_tests.py --local                  # Force local execution
    python scripts/run_tests.py --summary                # Show test summary only
    python scripts/run_tests.py --last                   # Show last test results
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Test result storage
RESULTS_DIR = PROJECT_ROOT / "logs" / "test_results"
LATEST_RESULT_FILE = RESULTS_DIR / "latest_result.json"


# =============================================================================
# TEST SCOPES
# =============================================================================

TEST_SCOPES = {
    "unit": {
        "path": "tests/unit/",
        "description": "Fast, isolated unit tests with mocked dependencies",
        "markers": "-m unit",
    },
    "integration": {
        "path": "tests/integration/",
        "description": "Integration tests with real database",
        "markers": "-m integration",
    },
    "prompt": {
        "path": "tests/unit/conversations/test_unified_prompt_builder.py tests/unit/test_prompt_budget.py",
        "description": "Prompt system tests (builder, budget, templates)",
        "markers": "",
    },
    "conversations": {
        "path": "tests/unit/conversations/ tests/integration/conversations/",
        "description": "All conversation-related tests",
        "markers": "",
    },
    "api": {
        "path": "tests/unit/api/ tests/integration/",
        "description": "API endpoint tests",
        "markers": "",
    },
    "performance": {
        "path": "tests/performance/",
        "description": "Performance and load tests",
        "markers": "-m performance",
    },
    "e2e": {
        "path": "tests/e2e/",
        "description": "End-to-end tests (excluding browser)",
        "markers": "-m e2e -k 'not browser'",
    },
    "all": {
        "path": "tests/",
        "description": "All tests",
        "markers": "",
    },
}


# =============================================================================
# DOCKER DETECTION
# =============================================================================

def is_docker_available() -> bool:
    """Check if Docker is available and the API container is running."""
    try:
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=laborforge-dev-api-1", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "laborforge-dev-api-1" in result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError):
        return False


def is_running_in_docker() -> bool:
    """Check if we're already running inside Docker."""
    return os.path.exists("/.dockerenv") or os.environ.get("DOCKER_CONTAINER") == "true"


# =============================================================================
# TEST EXECUTION
# =============================================================================

def build_pytest_command(
    scope: str = "unit",
    file_path: Optional[str] = None,
    pattern: Optional[str] = None,
    verbose: bool = True,
    coverage: bool = False,
    extra_args: Optional[List[str]] = None,
) -> List[str]:
    """Build the pytest command with appropriate arguments."""
    cmd = ["pytest"]

    # Determine test path
    if file_path:
        cmd.append(file_path)
    elif pattern:
        cmd.extend(["-k", pattern])
        if scope in TEST_SCOPES:
            cmd.append(TEST_SCOPES[scope]["path"].split()[0])  # Use first path for pattern
    elif scope in TEST_SCOPES:
        # Handle multiple paths
        paths = TEST_SCOPES[scope]["path"].split()
        cmd.extend(paths)
        if TEST_SCOPES[scope]["markers"]:
            cmd.extend(TEST_SCOPES[scope]["markers"].split())

    # Standard options
    if verbose:
        cmd.append("-v")

    cmd.append("--tb=short")  # Short traceback for readability

    if coverage:
        cmd.extend(["--cov=modules", "--cov-report=term-missing"])

    if extra_args:
        cmd.extend(extra_args)

    return cmd


def run_tests_local(cmd: List[str]) -> Dict[str, Any]:
    """Run tests locally (requires database connection)."""
    print(f"\n[LOCAL] Running: {' '.join(cmd)}\n")
    print("-" * 60)

    start_time = datetime.now()

    try:
        result = subprocess.run(
            cmd,
            cwd=PROJECT_ROOT,
            capture_output=False,  # Stream output
            text=True,
        )

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        return {
            "success": result.returncode == 0,
            "return_code": result.returncode,
            "duration_seconds": duration,
            "execution_mode": "local",
            "command": " ".join(cmd),
            "timestamp": start_time.isoformat(),
        }

    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "execution_mode": "local",
            "command": " ".join(cmd),
            "timestamp": start_time.isoformat(),
        }


def run_tests_docker(cmd: List[str]) -> Dict[str, Any]:
    """Run tests inside Docker container."""
    docker_cmd = ["docker", "exec", "laborforge-dev-api-1"] + cmd

    print(f"\n[DOCKER] Running: {' '.join(docker_cmd)}\n")
    print("-" * 60)

    start_time = datetime.now()

    try:
        result = subprocess.run(
            docker_cmd,
            capture_output=False,  # Stream output
            text=True,
        )

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        return {
            "success": result.returncode == 0,
            "return_code": result.returncode,
            "duration_seconds": duration,
            "execution_mode": "docker",
            "command": " ".join(docker_cmd),
            "timestamp": start_time.isoformat(),
        }

    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "execution_mode": "docker",
            "command": " ".join(docker_cmd),
            "timestamp": start_time.isoformat(),
        }


def save_result(result: Dict[str, Any], scope: str):
    """Save test result to file for later review."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    result["scope"] = scope

    # Save as latest
    with open(LATEST_RESULT_FILE, "w") as f:
        json.dump(result, f, indent=2)

    # Also save timestamped version
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    timestamped_file = RESULTS_DIR / f"result_{timestamp}_{scope}.json"
    with open(timestamped_file, "w") as f:
        json.dump(result, f, indent=2)


def show_last_result():
    """Display the last test result."""
    if not LATEST_RESULT_FILE.exists():
        print("No previous test results found.")
        return

    with open(LATEST_RESULT_FILE) as f:
        result = json.load(f)

    print("\n" + "=" * 60)
    print("LAST TEST RESULT")
    print("=" * 60)
    print(f"Scope:     {result.get('scope', 'unknown')}")
    print(f"Status:    {'PASSED' if result.get('success') else 'FAILED'}")
    print(f"Duration:  {result.get('duration_seconds', 0):.1f}s")
    print(f"Mode:      {result.get('execution_mode', 'unknown')}")
    print(f"Timestamp: {result.get('timestamp', 'unknown')}")
    if result.get('error'):
        print(f"Error:     {result['error']}")
    print("=" * 60)


def show_summary():
    """Show summary of available test scopes and recent results."""
    print("\n" + "=" * 60)
    print("LABORFORGE TEST RUNNER")
    print("=" * 60)

    print("\nAvailable Scopes:")
    for name, info in TEST_SCOPES.items():
        print(f"  {name:15} - {info['description']}")

    # Docker status
    print("\nEnvironment:")
    if is_running_in_docker():
        print("  Running inside Docker container")
    elif is_docker_available():
        print("  Docker available (laborforge-dev-api-1 running)")
    else:
        print("  Docker not available (will run locally if possible)")

    # Last result
    if LATEST_RESULT_FILE.exists():
        with open(LATEST_RESULT_FILE) as f:
            result = json.load(f)
        status = "PASSED" if result.get("success") else "FAILED"
        print(f"\nLast Run: {result.get('scope', 'unknown')} - {status} ({result.get('duration_seconds', 0):.1f}s)")

    print("\nUsage Examples:")
    print("  python scripts/run_tests.py                  # Run unit tests")
    print("  python scripts/run_tests.py --scope prompt   # Prompt system tests")
    print("  python scripts/run_tests.py --scope all      # All tests")
    print("  python scripts/run_tests.py --last           # Show last result")
    print("=" * 60)


# =============================================================================
# MAIN
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Simple test runner for LaborForge",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Scopes:
  unit          Fast unit tests with mocked dependencies (default)
  integration   Integration tests with real database
  prompt        Prompt system tests (builder, budget, templates)
  conversations All conversation-related tests
  api           API endpoint tests
  performance   Performance and load tests
  e2e           End-to-end tests (excluding browser)
  all           All tests
        """,
    )

    parser.add_argument(
        "--scope", "-s",
        choices=list(TEST_SCOPES.keys()),
        default="unit",
        help="Test scope to run (default: unit)",
    )
    parser.add_argument(
        "--file", "-f",
        help="Specific test file to run",
    )
    parser.add_argument(
        "--pattern", "-k",
        help="Pattern to match test names",
    )
    parser.add_argument(
        "--docker", "-d",
        action="store_true",
        help="Force Docker execution",
    )
    parser.add_argument(
        "--local", "-l",
        action="store_true",
        help="Force local execution (skip Docker)",
    )
    parser.add_argument(
        "--coverage", "-c",
        action="store_true",
        help="Run with coverage report",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        default=True,
        help="Verbose output (default: True)",
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="Minimal output",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Show test summary and available scopes",
    )
    parser.add_argument(
        "--last",
        action="store_true",
        help="Show last test result",
    )
    parser.add_argument(
        "extra_args",
        nargs="*",
        help="Additional pytest arguments",
    )

    args = parser.parse_args()

    # Handle special commands
    if args.summary:
        show_summary()
        return 0

    if args.last:
        show_last_result()
        return 0

    # Build pytest command
    cmd = build_pytest_command(
        scope=args.scope,
        file_path=args.file,
        pattern=args.pattern,
        verbose=not args.quiet,
        coverage=args.coverage,
        extra_args=args.extra_args if args.extra_args else None,
    )

    # Determine execution mode
    if args.local:
        use_docker = False
    elif args.docker:
        use_docker = True
    elif is_running_in_docker():
        use_docker = False  # Already in Docker
    else:
        use_docker = is_docker_available()

    # Run tests
    if use_docker:
        result = run_tests_docker(cmd)
    else:
        result = run_tests_local(cmd)

    # Save result
    save_result(result, args.scope)

    # Print summary
    print("\n" + "=" * 60)
    if result["success"]:
        print(f"TESTS PASSED ({result.get('duration_seconds', 0):.1f}s)")
    else:
        print(f"TESTS FAILED (exit code: {result.get('return_code', 'unknown')})")
    print("=" * 60)

    return 0 if result["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
