"""
Python Syntax/Indentation Integrity Check (Docker dev/prod stacks).

Goal:
- Catch accidental syntax/indentation regressions early (e.g., mis-indented class attributes).

Approach:
- Use Python's built-in `compileall` to compile core project directories inside the API container.
- This catches SyntaxError, IndentationError, and invalid tokens without importing modules.

Run from repo root (host):
  python scripts/maintenance/verify_python_syntax_integrity.py
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path
from typing import List


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _compose_file(env: str) -> Path:
    root = _repo_root()
    return root / "docker" / ("docker-compose.yml" if env == "prod" else "docker-compose.dev.yml")


def _compose_cmd(compose_path: Path) -> List[str]:
    return ["docker", "compose", "-f", str(compose_path)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", choices=["dev", "prod"], default="dev")
    args = ap.parse_args()

    compose_path = _compose_file(args.env)
    if not compose_path.exists():
        print(f"[ERROR] Compose file not found: {compose_path}")
        return 2

    print("=" * 70)
    print("PYTHON SYNTAX INTEGRITY CHECK")
    print("=" * 70)
    print(f"Compose env: {args.env}")
    print("")

    # Ensure api container is available (best-effort).
    subprocess.run(_compose_cmd(compose_path) + ["up", "-d", "api"], check=False)

    # Compile core code paths. These paths exist in the API image as /app/*.
    compile_cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "api",
        "python",
        "-m",
        "compileall",
        "-q",
        "/app/modules",
        "/app/runtime",
        "/app/mcp_server",
        "/app/scripts",
        "/app/installer",
    ]

    res = subprocess.run(compile_cmd, check=False)
    if res.returncode != 0:
        print("\n[ERROR] Python syntax integrity check failed (see errors above).")
        return res.returncode or 1

    print("\n[OK] Python syntax integrity check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


