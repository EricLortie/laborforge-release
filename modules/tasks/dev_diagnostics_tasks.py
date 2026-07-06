"""
Dev diagnostics Celery tasks.

These tasks are **dev-only by policy** (triggered only via dev-gated API endpoints),
but the module can be safely imported in all environments.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def _is_dev_environment() -> bool:
    return (os.getenv("ENVIRONMENT") or "").strip().lower() == "development"


def _artifacts_root() -> Path:
    # Write under logs/ so it's accessible in dev mounts and can be inspected.
    root = Path("logs") / "dev_diagnostics"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _write_artifact(task_id: str, filename: str, content: str) -> str:
    base = _artifacts_root() / task_id
    base.mkdir(parents=True, exist_ok=True)
    path = base / filename
    path.write_text(content, encoding="utf-8", errors="ignore")
    return str(path)


def _safe_db_name(prefix: str) -> str:
    # Safe identifier: letters/digits/underscore only.
    ts = time.strftime("%Y%m%d_%H%M%S")
    token = secrets.token_hex(4)
    name = f"{prefix}_{ts}_{token}".replace("-", "_")
    return name


def _with_db_name(database_url: str, db_name: str) -> str:
    parsed = urlparse(database_url)
    return urlunparse(parsed._replace(path=f"/{db_name}"))


def _admin_db_url(database_url: str) -> str:
    # Connect to the "postgres" database for CREATE/DROP DATABASE.
    parsed = urlparse(database_url)
    return urlunparse(parsed._replace(path="/postgres"))


def _create_database_via_psql(db_name: str) -> Tuple[bool, str]:
    """
    Create a database using psql inside the postgres container (available in dev stack).
    We avoid SQLAlchemy admin connections here to keep dependencies minimal.
    """
    try:
        cmd = ["psql", "-U", "postgres", "-d", "postgres", "-c", f"CREATE DATABASE {db_name};"]
        res = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if res.returncode != 0:
            return False, (res.stderr or res.stdout or "").strip()
        return True, (res.stdout or "").strip()
    except Exception as e:
        return False, str(e)


def _drop_database_via_psql(db_name: str) -> None:
    try:
        # FORCE supported on Postgres 13+; best-effort.
        subprocess.run(
            ["psql", "-U", "postgres", "-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE);"],
            check=False,
            capture_output=True,
            text=True,
        )
    except Exception:
        return


def _run_alembic(database_url: str, args: List[str], timeout: int = 600) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    return subprocess.run(["alembic"] + args, check=False, capture_output=True, text=True, env=env, timeout=timeout)


def _lines(s: str) -> List[str]:
    return [ln.strip() for ln in (s or "").splitlines() if ln.strip()]


def _update_task(
    db,
    task_id: str,
    *,
    status: Optional[str] = None,
    result: Optional[str] = None,
    error: Optional[str] = None,
    tool_results: Optional[Dict[str, Any]] = None,
) -> None:
    from modules.models import Task

    row = db.query(Task).filter(Task.task_id == task_id).first()
    if not row:
        return
    if status is not None:
        row.status = status
    if result is not None:
        row.result = result
    if error is not None:
        row.error = error
        row.last_error = error
    if tool_results is not None:
        row.tool_results = tool_results
    row.updated_at = datetime.now(timezone.utc)
    db.commit()


@celery_app.task(base=DatabaseTask, bind=True, name="modules.tasks.dev_diagnostics_tasks.run_python_syntax_integrity")
def run_python_syntax_integrity(self, task_id: str) -> Dict[str, Any]:
    if not _is_dev_environment():
        return {"success": False, "error": "Not available outside development environment"}

    started = datetime.now(timezone.utc)
    _update_task(self.db, task_id, status="running", result="Running python compileall integrity check...")

    try:
        cmd = [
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
        res = subprocess.run(cmd, check=False, capture_output=True, text=True)
        out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
        artifact_path = _write_artifact(task_id, "python_compileall.txt", out.strip() + "\n")

        ok = res.returncode == 0
        _update_task(
            self.db,
            task_id,
            status="completed" if ok else "failed",
            result="Python syntax integrity check passed" if ok else "Python syntax integrity check failed",
            error=None if ok else "compileall returned non-zero exit code",
            tool_results={
                "kind": "python_syntax_integrity",
                "success": ok,
                "started_at": started.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "artifact_files": [{"name": "python_compileall.txt", "path": artifact_path}],
            },
        )
        return {"success": ok, "artifact_path": artifact_path}
    except Exception as e:
        _update_task(self.db, task_id, status="failed", result="Python syntax integrity check failed", error=str(e))
        return {"success": False, "error": str(e)}


@celery_app.task(base=DatabaseTask, bind=True, name="modules.tasks.dev_diagnostics_tasks.run_migration_integrity")
def run_migration_integrity(self, task_id: str) -> Dict[str, Any]:
    if not _is_dev_environment():
        return {"success": False, "error": "Not available outside development environment"}

    from modules.database import engine

    started = datetime.now(timezone.utc)
    _update_task(self.db, task_id, status="running", result="Running alembic upgrade head on fresh temp database...")

    base_db_url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
    temp_db = _safe_db_name("migration_integrity")
    temp_url = _with_db_name(base_db_url, temp_db)

    log_lines: List[str] = []
    log_lines.append(f"Temp database: {temp_db}")
    log_lines.append(f"Started at: {started.isoformat()}")

    created = False
    try:
        # Create DB using psql (runs inside the postgres container).
        ok, msg = _create_database_via_psql(temp_db)
        created = ok
        log_lines.append("CREATE DATABASE: " + ("OK" if ok else "FAILED"))
        if msg:
            log_lines.append(msg)
        if not ok:
            raise RuntimeError("Failed to create temporary database for migration integrity check")

        up = _run_alembic(temp_url, ["upgrade", "head"], timeout=900)
        log_lines.append("alembic upgrade head returncode=" + str(up.returncode))
        if up.stdout:
            log_lines.append("--- alembic upgrade stdout ---")
            log_lines.append(up.stdout.strip())
        if up.stderr:
            log_lines.append("--- alembic upgrade stderr ---")
            log_lines.append(up.stderr.strip())
        if up.returncode != 0:
            raise RuntimeError("alembic upgrade head failed")

        heads = _run_alembic(temp_url, ["heads"], timeout=60)
        branches = _run_alembic(temp_url, ["branches"], timeout=60)
        current = _run_alembic(temp_url, ["current"], timeout=60)

        head_lines = _lines(heads.stdout)
        branch_lines = _lines(branches.stdout)
        cur_text = (current.stdout or "").strip()

        ok = True
        if heads.returncode != 0 or len(head_lines) != 1:
            ok = False
        if branches.returncode != 0 or len(branch_lines) != 0:
            ok = False
        head_rev = head_lines[0].split()[0] if head_lines else ""
        if head_rev and head_rev not in cur_text:
            ok = False

        log_lines.append("--- alembic heads ---")
        log_lines.append((heads.stdout or "").strip())
        log_lines.append("--- alembic branches ---")
        log_lines.append((branches.stdout or "").strip())
        log_lines.append("--- alembic current ---")
        log_lines.append(cur_text)

        artifact_path = _write_artifact(task_id, "migration_integrity.txt", "\n".join(log_lines).strip() + "\n")

        _update_task(
            self.db,
            task_id,
            status="completed" if ok else "failed",
            result="Migration integrity check passed" if ok else "Migration integrity check failed",
            error=None if ok else "Integrity assertions failed (see artifact output)",
            tool_results={
                "kind": "migration_integrity",
                "success": ok,
                "temp_database": temp_db,
                "started_at": started.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "artifact_files": [{"name": "migration_integrity.txt", "path": artifact_path}],
            },
        )
        return {"success": ok, "artifact_path": artifact_path}
    except Exception as e:
        artifact_path = _write_artifact(task_id, "migration_integrity.txt", "\n".join(log_lines + [f"ERROR: {e}"]).strip() + "\n")
        _update_task(
            self.db,
            task_id,
            status="failed",
            result="Migration integrity check failed",
            error=str(e),
            tool_results={
                "kind": "migration_integrity",
                "success": False,
                "temp_database": temp_db,
                "started_at": started.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "artifact_files": [{"name": "migration_integrity.txt", "path": artifact_path}],
            },
        )
        return {"success": False, "error": str(e), "artifact_path": artifact_path}
    finally:
        if created:
            _drop_database_via_psql(temp_db)


@celery_app.task(base=DatabaseTask, bind=True, name="modules.tasks.dev_diagnostics_tasks.export_python_symbol_index")
def export_python_symbol_index(self, task_id: str) -> Dict[str, Any]:
    if not _is_dev_environment():
        return {"success": False, "error": "Not available outside development environment"}

    started = datetime.now(timezone.utc)
    _update_task(self.db, task_id, status="running", result="Exporting python symbol index (no source code)...")

    try:
        # Use the AST-based indexer script (no imports).
        out_dir = _artifacts_root() / task_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "python_symbol_index.json"

        cmd = ["python", "scripts/maintenance/python_symbol_index.py", "--root", "/app", "--out", str(out_path)]
        res = subprocess.run(cmd, check=False, capture_output=True, text=True)
        stdout = (res.stdout or "").strip()
        stderr = (res.stderr or "").strip()

        log_txt = "\n".join([x for x in [stdout, stderr] if x]).strip()
        if log_txt:
            _write_artifact(task_id, "python_symbol_index.log", log_txt + "\n")

        ok = res.returncode == 0
        artifact_path = str(out_path)

        _update_task(
            self.db,
            task_id,
            status="completed" if ok else "failed",
            result="Python symbol index exported" if ok else "Python symbol index export completed with errors",
            error=None if ok else "Parser errors detected (see output JSON errors[])",
            tool_results={
                "kind": "python_symbol_index",
                "success": ok,
                "started_at": started.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "artifact_files": [{"name": "python_symbol_index.json", "path": artifact_path}],
            },
        )
        return {"success": ok, "artifact_path": artifact_path}
    except Exception as e:
        _update_task(self.db, task_id, status="failed", result="Python symbol index export failed", error=str(e))
        return {"success": False, "error": str(e)}


