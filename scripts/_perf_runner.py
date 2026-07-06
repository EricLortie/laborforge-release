"""
Shared `run_command` helper for the three docker-perf scripts.

`optimize_docker_performance.py`, `quick_performance_fix.py`, and
`safe_docker_optimization.py` each used to carry a byte-identical 27-line
copy of this function. They now import from here.

This module intentionally has no project dependencies — these scripts run
as standalone operator tools, often before the project's full venv is
ready.
"""

from __future__ import annotations

import subprocess


def run_command(command: str, description: str, capture_output: bool = True) -> bool:
    """Run a shell command and report success/failure with emoji-decorated output.

    Args:
        command: Shell command to execute via ``subprocess.run(shell=True)``.
        description: Human-readable label that appears in the status lines.
        capture_output: When True, captures and prints stdout/stderr on
            completion. When False, lets the child process stream directly
            to the terminal.

    Returns:
        ``True`` on exit code 0, ``False`` on any ``CalledProcessError``.
    """
    print(f"\n🔄 {description}...")
    print(f"Running: {command}")

    try:
        result = subprocess.run(
            command, shell=True, check=True, capture_output=capture_output
        )
        print(f"✅ {description} completed successfully")
        if capture_output and result.stdout:
            try:
                output = result.stdout.decode("utf-8", errors="ignore")
                if output.strip():
                    print(f"Output: {output}")
            except UnicodeDecodeError:
                print("Output: [binary output - encoding error]")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ {description} failed with exit code {e.returncode}")
        if capture_output and e.stderr:
            try:
                stderr = e.stderr.decode("utf-8", errors="ignore")
                if stderr.strip():
                    print(f"stderr: {stderr}")
            except UnicodeDecodeError:
                print("stderr: [binary output - encoding error]")
        return False
