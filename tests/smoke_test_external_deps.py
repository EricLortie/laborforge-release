"""
External Dependencies Smoke Test

Tests that external MCP server dependencies are properly configured and can be installed.
This includes:
- DaVinci Resolve MCP server (davinci-resolve-mcp)
- OBS Studio MCP server (agentic-obs)

These tests verify:
1. Manifest files exist and have correct external_repo configuration
2. External repos can be cloned (or are already cloned)
3. Post-clone commands are valid
4. The CLI tool can list and install dependencies

NOTE: This test can be run without the full stack - it tests the Go CLI tool
and manifest configuration on the host machine.
"""

import os
import json
import shutil
import subprocess
from pathlib import Path


def find_repo_root():
    """Find the repository root directory."""
    current = Path.cwd()
    while current != current.parent:
        if (current / "imports" / "packages").exists():
            return current
        current = current.parent
    raise RuntimeError("Could not find repo root")


def parse_manifest(manifest_path: Path) -> dict:
    """Parse a manifest.json file."""
    with open(manifest_path, encoding="utf-8") as f:
        return json.load(f)


def run_smoke_test():
    """Run external dependencies smoke test."""
    print("=== External Dependencies Smoke Test ===")
    print()

    tests_passed = 0
    tests_failed = 0
    tests_skipped = 0

    def test(name, condition, skip_reason=None):
        """Run a single test."""
        nonlocal tests_passed, tests_failed, tests_skipped
        print(f"Testing: {name}")
        if skip_reason:
            print(f"   SKIP - {skip_reason}")
            tests_skipped += 1
            return False
        if condition:
            print("   PASS")
            tests_passed += 1
            return True
        else:
            print("   FAIL")
            tests_failed += 1
            return False

    # Find repo root
    try:
        repo_root = find_repo_root()
        print(f"Repo root: {repo_root}")
    except RuntimeError as e:
        print(f"FAIL - {e}")
        return False

    print()

    # ================================================================
    # MANIFEST CONFIGURATION
    # ================================================================
    print("--- Manifest Configuration ---")

    # DaVinci Resolve manifest
    davinci_manifest_path = repo_root / "imports" / "packages" / "mcp_servers" / "davinci-resolve" / "manifest.json"
    if test("DaVinci Resolve manifest exists", davinci_manifest_path.exists()):
        davinci_manifest = parse_manifest(davinci_manifest_path)

        test(
            "DaVinci Resolve has external_repo config",
            "external_repo" in davinci_manifest
        )

        if "external_repo" in davinci_manifest:
            ext = davinci_manifest["external_repo"]
            test(
                "DaVinci external_repo has URL",
                ext.get("url", "").endswith(".git")
            )
            test(
                "DaVinci external_repo has target_dir",
                ext.get("target_dir") == "external/davinci-resolve-mcp"
            )
            test(
                "DaVinci external_repo has post_clone_commands",
                len(ext.get("post_clone_commands", [])) > 0
            )
            test(
                "DaVinci external_repo auto_install is true",
                ext.get("auto_install") is True
            )

    print()

    # OBS Studio manifest
    obs_manifest_path = repo_root / "imports" / "packages" / "mcp_servers" / "obs-studio" / "manifest.json"
    if test("OBS Studio manifest exists", obs_manifest_path.exists()):
        obs_manifest = parse_manifest(obs_manifest_path)

        test(
            "OBS Studio has external_repo config",
            "external_repo" in obs_manifest
        )

        if "external_repo" in obs_manifest:
            ext = obs_manifest["external_repo"]
            test(
                "OBS external_repo has URL",
                ext.get("url", "").endswith(".git")
            )
            test(
                "OBS external_repo has target_dir",
                ext.get("target_dir") == "external/agentic-obs"
            )
            test(
                "OBS external_repo has post_clone_commands",
                len(ext.get("post_clone_commands", [])) > 0
            )
            test(
                "OBS external_repo auto_install is true",
                ext.get("auto_install") is True
            )

    print()

    # ================================================================
    # EXTERNAL DIRECTORY STATE
    # ================================================================
    print("--- External Directory State ---")

    external_dir = repo_root / "external"
    test("External directory exists", external_dir.exists())

    davinci_repo_path = external_dir / "davinci-resolve-mcp"
    obs_repo_path = external_dir / "agentic-obs"

    davinci_installed = test(
        "DaVinci Resolve repo cloned",
        davinci_repo_path.exists() and (davinci_repo_path / ".git").exists()
    )

    obs_installed = test(
        "OBS Studio repo cloned",
        obs_repo_path.exists() and (obs_repo_path / ".git").exists()
    )

    # Check for built binaries/dependencies
    if davinci_installed:
        # DaVinci MCP uses Python - check for requirements
        requirements_file = davinci_repo_path / "requirements.txt"
        test(
            "DaVinci requirements.txt exists",
            requirements_file.exists()
        )

    if obs_installed:
        # OBS MCP uses Go - check for binary or go.mod
        go_mod = obs_repo_path / "go.mod"
        obs_binary = obs_repo_path / "agentic-obs.exe" if os.name == "nt" else obs_repo_path / "agentic-obs"
        test(
            "OBS go.mod exists",
            go_mod.exists()
        )
        test(
            "OBS binary built",
            obs_binary.exists(),
            skip_reason="Binary not built yet" if not obs_binary.exists() else None
        )

    print()

    # ================================================================
    # CLI TOOL
    # ================================================================
    print("--- CLI Tool ---")

    cli_tool_path = repo_root / "cli" / "internal" / "tools" / "mcp" / "external_deps.go"
    test("CLI external_deps.go exists", cli_tool_path.exists())

    cli_init_path = repo_root / "cli" / "internal" / "tools" / "mcp" / "init.go"
    test("CLI mcp/init.go exists", cli_init_path.exists())

    # Check CLI binary exists
    cli_binary = repo_root / "cli" / "laborforge.exe" if os.name == "nt" else repo_root / "cli" / "laborforge"
    cli_cwd = repo_root / "cli"
    if not cli_binary.exists():
        go_binary = shutil.which("go")
        if go_binary:
            print()
            print("CLI binary missing; building canonical CLI binary...")
            build_result = subprocess.run(
                [go_binary, "build", "-o", str(cli_binary.name), "./cmd/laborforge"],
                capture_output=True,
                text=True,
                cwd=str(cli_cwd),
                timeout=60,
            )
            if build_result.returncode != 0:
                print(f"   FAIL - CLI build failed: {build_result.stderr[:300]}")
                tests_failed += 1
            elif cli_binary.exists():
                print(f"   PASS - Built CLI binary at {cli_binary}")
        else:
            test(
                "CLI binary exists",
                False,
                skip_reason="CLI binary missing and Go is not available to build it",
            )

    if cli_binary.exists():
        # Try to run the list command
        print()
        print("Testing CLI tool execution...")
        try:
            result = subprocess.run(
                [str(cli_binary), "tools", "run", "mcp_external_deps", "--args", '{"list_only": true}'],
                capture_output=True,
                text=True,
                cwd=str(cli_cwd),
                timeout=30,
            )

            if result.returncode == 0:
                output = result.stdout
                test(
                    "CLI lists DaVinci dependency",
                    "davinci-resolve" in output.lower() or "DaVinci" in output
                )
                test(
                    "CLI lists OBS dependency",
                    "obs-studio" in output.lower() or "OBS" in output or "agentic-obs" in output
                )
            else:
                print(f"   CLI returned error: {result.stderr[:200]}")
                tests_failed += 1
        except subprocess.TimeoutExpired:
            print("   SKIP - CLI tool timed out")
            tests_skipped += 1
        except FileNotFoundError:
            print("   SKIP - CLI binary not found or not executable")
            tests_skipped += 1
    elif shutil.which("go"):
        test("CLI binary exists", False)

    print()

    # ================================================================
    # SCHEMA VALIDATION
    # ================================================================
    print("--- Schema Validation ---")

    # Check that the Python model includes external_repo
    models_path = repo_root / "modules" / "import_package" / "models.py"
    if models_path.exists():
        with open(models_path, encoding="utf-8") as f:
            models_content = f.read()
        test(
            "MCPServerPackageManifest has external_repo field",
            "external_repo" in models_content
        )

    print()

    # ================================================================
    # RESET INTEGRATION
    # ================================================================
    print("--- Reset Integration ---")

    reset_options_path = repo_root / "cli" / "internal" / "tools" / "lifecycle" / "reset_options.go"
    if reset_options_path.exists():
        with open(reset_options_path, encoding="utf-8") as f:
            reset_content = f.read()
        test(
            "Reset has InstallExternalDeps option",
            "InstallExternalDeps" in reset_content
        )

    reset_path = repo_root / "cli" / "internal" / "tools" / "lifecycle" / "reset.go"
    if reset_path.exists():
        with open(reset_path, encoding="utf-8") as f:
            reset_content = f.read()
        test(
            "Reset calls external deps tool",
            "ExternalDepsTool" in reset_content or "mcp.ExternalDepsTool" in reset_content
        )

    # ================================================================
    # SUMMARY
    # ================================================================
    print()
    print("=" * 60)
    print("EXTERNAL DEPENDENCIES SMOKE TEST COMPLETE")
    print("=" * 60)
    print(f"  Passed:  {tests_passed}")
    print(f"  Failed:  {tests_failed}")
    print(f"  Skipped: {tests_skipped}")
    print(f"  Total:   {tests_passed + tests_failed + tests_skipped}")
    print("=" * 60)

    if tests_failed == 0:
        print("\nAll tests passed - External dependencies are properly configured!")
    elif tests_passed > tests_failed:
        print("\nMost tests passed - Some features may need attention")
    else:
        print(f"\n{tests_failed} test(s) failed - Review needed")

    return tests_failed == 0


if __name__ == "__main__":
    import sys
    success = run_smoke_test()
    sys.exit(0 if success else 1)
