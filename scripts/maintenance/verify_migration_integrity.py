"""
Migration Integrity Verification (dev/prod Docker stacks).

Goal:
- Catch migration regressions early by simulating a "fresh DB" Alembic upgrade.

What it does:
1) Ensures required services are up (postgres + api) for the chosen compose env
2) Creates a temporary Postgres database
3) Runs `alembic upgrade head` against that temp database (via API container)
4) Validates:
   - single alembic head
   - no branches
   - current revision == head
5) Drops the temporary database (unless --keep-db)

Run from repo root (host):
  python scripts/maintenance/verify_migration_integrity.py

Or run via the installer launcher:
  Advanced Tools -> Migration Integrity Check
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlparse, urlunparse


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _compose_file(env: str) -> Path:
    root = _repo_root()
    if env == "prod":
        return root / "docker" / "docker-compose.yml"
    return root / "docker" / "docker-compose.dev.yml"


def _run(cmd: List[str], *, check: bool = False, capture: bool = True, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        check=check,
        capture_output=capture,
        text=True,
        timeout=timeout,
    )


def _compose_cmd(compose_path: Path) -> List[str]:
    return ["docker", "compose", "-f", str(compose_path)]


def _ensure_services_running(compose_path: Path, services: List[str]) -> None:
    # Best-effort: start minimal services needed for migration verification.
    cmd = _compose_cmd(compose_path) + ["up", "-d"] + services
    _run(cmd, check=False, capture=False)


def _get_api_database_url(compose_path: Path) -> str:
    """
    Fetch DATABASE_URL from the api container environment when possible.
    Fallback to a sane dev default.
    """
    # Try to read DATABASE_URL from inside the API container without requiring bash/sh.
    cmd = _compose_cmd(compose_path) + ["exec", "-T", "api", "python", "-c", "import os; print(os.getenv('DATABASE_URL',''))"]
    res = _run(cmd, check=False, capture=True, timeout=20)
    url = (res.stdout or "").strip()
    if url:
        return url
    # Fallback: matches tests/conftest.py default.
    return "postgresql://postgres:postgres@postgres:5432/app_db"


def _with_db_name(database_url: str, db_name: str) -> str:
    parsed = urlparse(database_url)
    # urlparse puts the path as "/dbname"
    new_path = f"/{db_name}"
    return urlunparse(parsed._replace(path=new_path))


def _create_db(compose_path: Path, db_name: str) -> Tuple[bool, str]:
    sql = f"CREATE DATABASE {db_name};"
    cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-c",
        sql,
    ]
    res = _run(cmd, check=False, capture=True, timeout=30)
    ok = res.returncode == 0
    return ok, (res.stderr or res.stdout or "").strip()


def _drop_db(compose_path: Path, db_name: str) -> None:
    # FORCE is supported on Postgres 13+; this is best-effort.
    sql = f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE);"
    cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-c",
        sql,
    ]
    _run(cmd, check=False, capture=True, timeout=30)


def _alembic(compose_path: Path, database_url: str, args: List[str], timeout: int = 300) -> subprocess.CompletedProcess:
    # Use `env` so we don't depend on a shell being present in the container.
    cmd = _compose_cmd(compose_path) + ["exec", "-T", "api", "env", f"DATABASE_URL={database_url}", "alembic"] + args
    return _run(cmd, check=False, capture=True, timeout=timeout)


def _count_nonempty_lines(s: str) -> int:
    return len([ln for ln in (s or "").splitlines() if ln.strip()])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", choices=["dev", "prod"], default="dev")
    ap.add_argument("--keep-db", action="store_true", help="Do not drop the temporary database on success/failure")
    ap.add_argument("--timeout", type=int, default=600, help="Max seconds for alembic upgrade head")
    args = ap.parse_args()

    compose_path = _compose_file(args.env)
    if not compose_path.exists():
        print(f"[ERROR] Compose file not found: {compose_path}")
        return 2

    # Safe DB name (identifier): letters/underscores/digits only.
    db_name = f"migration_integrity_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}"
    db_name = db_name.replace("-", "_")

    print("=" * 70)
    print("MIGRATION INTEGRITY CHECK")
    print("=" * 70)
    print(f"Compose env: {args.env}")
    print(f"Temp DB: {db_name}")
    print("")

    _ensure_services_running(compose_path, ["postgres", "api"])

    base_url = _get_api_database_url(compose_path)
    test_url = _with_db_name(base_url, db_name)

    ok, msg = _create_db(compose_path, db_name)
    if not ok:
        print("[ERROR] Failed to create temporary database")
        if msg:
            print(msg)
        if not args.keep_db:
            _drop_db(compose_path, db_name)
        return 1

    try:
        print("[INFO] Running alembic upgrade head...")
        up = _alembic(compose_path, test_url, ["upgrade", "head"], timeout=int(args.timeout))
        if up.returncode != 0:
            print("[ERROR] alembic upgrade head failed")
            if up.stdout:
                print(up.stdout.strip())
            if up.stderr:
                print(up.stderr.strip())
            return 1

        heads = _alembic(compose_path, test_url, ["heads"], timeout=60)
        if heads.returncode != 0:
            print("[ERROR] alembic heads failed")
            print((heads.stderr or heads.stdout or "").strip())
            return 1
        head_lines = [ln.strip() for ln in (heads.stdout or "").splitlines() if ln.strip()]
        if len(head_lines) != 1:
            print("[ERROR] Expected exactly one alembic head")
            print((heads.stdout or "").strip())
            return 1

        branches = _alembic(compose_path, test_url, ["branches"], timeout=60)
        if branches.returncode != 0:
            print("[ERROR] alembic branches failed")
            print((branches.stderr or branches.stdout or "").strip())
            return 1
        if _count_nonempty_lines(branches.stdout or "") > 0:
            print("[ERROR] Expected no alembic branches (should be empty)")
            print((branches.stdout or "").strip())
            return 1

        current = _alembic(compose_path, test_url, ["current"], timeout=60)
        if current.returncode != 0:
            print("[ERROR] alembic current failed")
            print((current.stderr or current.stdout or "").strip())
            return 1

        # Basic equivalence check: revision id should appear in both outputs.
        head_rev = head_lines[0].split()[0].strip()
        cur_txt = (current.stdout or "").strip()
        if head_rev and head_rev not in cur_txt:
            print("[ERROR] Current revision does not match head")
            print(f"head: {head_lines[0]}")
            print(f"current: {cur_txt}")
            return 1

        print("[OK] Migration integrity check passed")
        print(f"[OK] Head: {head_lines[0]}")
        print(f"[OK] Current: {cur_txt}")
        return 0
    finally:
        if not args.keep_db:
            _drop_db(compose_path, db_name)


if __name__ == "__main__":
    raise SystemExit(main())


