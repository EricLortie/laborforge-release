from __future__ import annotations

import hmac
import json
import os
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import subprocess


def _json_response(handler: BaseHTTPRequestHandler, code: int, payload: Dict[str, Any]) -> None:
    body = (json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
    try:
        length = int(handler.headers.get("Content-Length") or "0")
    except Exception:
        length = 0
    if length <= 0:
        return {}
    raw = handler.rfile.read(length) or b""
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return {}


def _require_shared_secret(handler: BaseHTTPRequestHandler) -> bool:
    expected = (os.getenv("CLOUD_OPS_RUNNER_SHARED_SECRET") or "").strip()
    if not expected:
        _json_response(handler, 503, {"ok": False, "exit_code": 503, "stderr": "ops-runner shared secret not configured"})
        return False
    # This secret is the ONLY authentication in front of docker-socket-level
    # operations. Refuse to serve at all behind a weak one (fail-closed).
    if len(expected) < 32:
        _json_response(handler, 503, {"ok": False, "exit_code": 503, "stderr": "ops-runner shared secret too short (need >= 32 chars); refusing to serve"})
        return False
    provided = (handler.headers.get("X-LaborForge-Ops-Runner-Key") or "").strip()
    if not provided:
        _json_response(handler, 401, {"ok": False, "exit_code": 401, "stderr": "missing ops-runner key"})
        return False
    if not hmac.compare_digest(provided, expected):
        _json_response(handler, 403, {"ok": False, "exit_code": 403, "stderr": "invalid ops-runner key"})
        return False
    return True


def _run(cmd: List[str], cwd: Optional[Path] = None, timeout: int = 600, env: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
        return int(result.returncode), (result.stdout or ""), (result.stderr or "")
    except subprocess.TimeoutExpired as e:
        return 124, "", f"Timed out: {e}"
    except Exception as e:
        return 1, "", str(e)


def _compose_file() -> Path:
    return Path(os.getenv("CLOUD_OPS_COMPOSE_FILE") or "/opt/laborforge/docker/docker-compose.yml")


def _compose_cmd(args: List[str]) -> List[str]:
    return ["docker", "compose", "-f", str(_compose_file())] + args


def _repo_root() -> Path:
    return Path(os.getenv("CLOUD_OPS_REPO_ROOT") or "/opt/laborforge")


def _lock_path(name: str) -> Path:
    base = Path(os.getenv("CLOUD_OPS_LOCK_DIR") or "/tmp")
    return base / f"laborforge-ops-{name}.lock"


class _Lock:
    def __init__(self, path: Path):
        self.path = path
        self.fd: Optional[int] = None

    def acquire(self) -> bool:
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, str(time.time()).encode("utf-8"))
            self.fd = fd
            return True
        except FileExistsError:
            return False
        except Exception:
            return False

    def release(self) -> None:
        try:
            if self.fd is not None:
                os.close(self.fd)
        except Exception:
            pass
        try:
            if self.path.exists():
                self.path.unlink()
        except Exception:
            pass


def _git_env() -> Dict[str, str]:
    env = dict(os.environ)
    key_path = (os.getenv("CLOUD_OPS_GIT_SSH_KEY_PATH") or "").strip()
    known_hosts = (os.getenv("CLOUD_OPS_GIT_SSH_KNOWN_HOSTS_PATH") or "").strip()
    strict = (os.getenv("CLOUD_OPS_GIT_STRICT_HOST_KEY_CHECKING") or "true").strip().lower() not in ("0", "false", "no", "off")
    if key_path:
        parts = ["ssh", "-i", key_path, "-o", "IdentitiesOnly=yes"]
        if known_hosts:
            parts += ["-o", f"UserKnownHostsFile={known_hosts}"]
        if strict:
            parts += ["-o", "StrictHostKeyChecking=yes"]
        env["GIT_SSH_COMMAND"] = " ".join(parts)
    return env


def _is_git_repo(repo: Path) -> bool:
    return (repo / ".git").exists()


def _triage(tail_lines: int) -> Tuple[int, str, str]:
    repo = _repo_root()
    pieces: List[str] = []

    def _section(title: str) -> None:
        pieces.append("\n" + ("=" * 18) + f" {title} " + ("=" * 18) + "\n")

    _section("compose ps")
    code, out, err = _run(_compose_cmd(["ps"]), cwd=repo, timeout=60)
    pieces.append(out)
    if err:
        pieces.append(err)

    _section("health probes")
    for url in ("http://localhost/healthz", "http://localhost/health"):
        c, o, e = _run(["curl", "-fsS", "-m", "8", url], cwd=repo, timeout=15)
        pieces.append(f"$ curl {url}\n")
        pieces.append(o or "")
        if e:
            pieces.append(e)
        if c != 0:
            pieces.append(f"(exit_code={c})\n")

    for svc in ("web", "api", "worker"):
        _section(f"logs:{svc} (tail {tail_lines})")
        c, o, e = _run(_compose_cmd(["logs", "--no-color", "--tail", str(tail_lines), svc]), cwd=repo, timeout=90)
        pieces.append(o or "")
        if e:
            pieces.append(e)
        if c != 0:
            pieces.append(f"(exit_code={c})\n")

    return 0, "".join(pieces), ""


def _logs_tail(service: str, tail_lines: int) -> Tuple[int, str, str]:
    repo = _repo_root()
    if not service:
        return 2, "", "Missing service"
    cmd = _compose_cmd(["logs", "--no-color", "--tail", str(tail_lines), service])
    return _run(cmd, cwd=repo, timeout=120)


def _git_deploy(repo_url: str, repo_ref: str, timeout_seconds: int) -> Tuple[int, str, str]:
    repo = _repo_root()
    if not repo_url:
        return 2, "", "Missing repo_url"
    if not repo_ref:
        repo_ref = "main"
    if not _is_git_repo(repo):
        return 2, "", f"Repo path is not a git repo: {repo}"

    lock = _Lock(_lock_path("git-deploy"))
    if not lock.acquire():
        return 409, "", "Another deploy is already running (lock held). Try again later."
    try:
        env = _git_env()
        pieces: List[str] = []

        def run_step(label: str, cmd: List[str], step_timeout: int) -> Tuple[int, str, str]:
            pieces.append(f"\n== {label} ==\n$ {' '.join(cmd)}\n")
            c, o, e = _run(cmd, cwd=repo, timeout=step_timeout, env=env)
            if o:
                pieces.append(o)
            if e:
                pieces.append(e)
            pieces.append(f"(exit_code={c})\n")
            return c, o, e

        # Ensure origin points at the requested URL (idempotent)
        run_step("git remote set-url", ["git", "-C", str(repo), "remote", "set-url", "origin", repo_url], 30)
        c, _, _ = run_step("git fetch", ["git", "-C", str(repo), "fetch", "--all", "--prune"], 180)
        if c != 0:
            return c, "".join(pieces), ""
        c, _, _ = run_step("git checkout", ["git", "-C", str(repo), "checkout", repo_ref], 120)
        if c != 0:
            return c, "".join(pieces), ""
        c, _, _ = run_step("git pull", ["git", "-C", str(repo), "pull", "--ff-only"], 300)
        if c != 0:
            return c, "".join(pieces), ""

        # Rebuild and restart the stack
        c, _, _ = run_step(
            "docker compose up -d --build",
            _compose_cmd(["up", "-d", "--build"]),
            max(60, int(timeout_seconds)),
        )
        if c != 0:
            return c, "".join(pieces), ""

        run_step("docker compose ps", _compose_cmd(["ps"]), 60)
        return 0, "".join(pieces), ""
    finally:
        lock.release()


def _shell_exec(command: str, timeout_seconds: int, working_dir: str) -> Tuple[int, str, str]:
    """
    Execute an arbitrary shell command.

    Security: This endpoint is guarded by:
    - Shared secret authentication
    - CLOUD_OPS_ENABLE_SHELL env var on API side
    - Confirmation token requirement on API side
    """
    if not command:
        return 2, "", "Missing command"

    # Default to repo root if no working dir specified
    cwd = Path(working_dir) if working_dir else _repo_root()
    if not cwd.exists():
        return 2, "", f"Working directory does not exist: {cwd}"

    # Use shell=True to allow complex commands, pipes, etc.
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=min(timeout_seconds, 600),  # Hard cap at 10 minutes
            check=False,
        )
        return int(result.returncode), (result.stdout or ""), (result.stderr or "")
    except subprocess.TimeoutExpired as e:
        return 124, "", f"Command timed out after {timeout_seconds}s: {e}"
    except Exception as e:
        return 1, "", str(e)


def _reset_seed(profile: str) -> Tuple[int, str, str]:
    """
    Perform reset/seed operations without killing the ops-runner process mid-request.

    IMPORTANT:
    - ops-runner is itself part of the compose project, so we must NOT call
      `docker compose down` for the entire stack here.
    - Instead, we stop other services, wipe selected named volumes, and bring
      the stack back up.

    Supported profiles:
    - seed-only: run scripts/seed/run_seed.py
    - reset-full: wipe core data volumes (postgres/redis/chroma), then migrate+seed
    """
    repo = _repo_root()
    profile = (profile or "").strip()
    if profile not in ("seed-only", "reset-full"):
        return 2, "", f"Unknown profile: {profile}"

    lock = _Lock(_lock_path("reset-seed"))
    if not lock.acquire():
        return 409, "", "Another reset/seed is already running (lock held). Try again later."

    try:
        pieces: List[str] = []

        def run_step(label: str, cmd: List[str], step_timeout: int) -> Tuple[int, str, str]:
            pieces.append(f"\n== {label} ==\n$ {' '.join(cmd)}\n")
            c, o, e = _run(cmd, cwd=repo, timeout=step_timeout)
            if o:
                pieces.append(o)
            if e:
                pieces.append(e)
            pieces.append(f"(exit_code={c})\n")
            return c, o, e

        if profile == "seed-only":
            c, _, _ = run_step(
                "seed (scripts/seed/run_seed.py)",
                _compose_cmd(["exec", "-T", "api", "python", "scripts/seed/run_seed.py"]),
                1800,
            )
            return c, "".join(pieces), ""

        # reset-full: stop core services, wipe core named volumes, then start + migrate + seed
        # Keep ops-runner up while performing the reset.
        run_step(
            "stop services (excluding ops-runner)",
            _compose_cmd(["stop", "web", "api", "worker", "celery-beat", "postgres", "redis", "chroma"]),
            300,
        )

        # Wipe core named volumes (postgres/redis/chroma). Keep logs/uploads by default.
        # Compose project name is explicitly set to "laborforge" in docker-compose.yml.
        for vol in ("laborforge_postgres_data", "laborforge_redis_data", "laborforge_chroma_data"):
            run_step("docker volume rm", ["docker", "volume", "rm", "-f", vol], 60)

        # Start core services back up (includes ops-runner dependencies).
        c, _, _ = run_step(
            "start core services",
            _compose_cmd(["up", "-d", "postgres", "redis", "chroma", "api", "web", "worker", "celery-beat"]),
            900,
        )
        if c != 0:
            return c, "".join(pieces), ""

        # Migrations + seed
        seed_failed = False
        c, _, _ = run_step("migrate (alembic upgrade head)", _compose_cmd(["exec", "-T", "api", "alembic", "upgrade", "head"]), 1800)
        if c != 0:
            # Migration failure is critical - still start remaining containers for debugging
            seed_failed = True
            pieces.append("\n[!] Migration failed - will still start remaining containers\n")

        if not seed_failed:
            c, _, _ = run_step("seed (scripts/seed/run_seed.py)", _compose_cmd(["exec", "-T", "api", "python", "scripts/seed/run_seed.py"]), 1800)
            if c != 0:
                seed_failed = True
                pieces.append("\n[!] Seed failed - will still start remaining containers\n")

        # Always start ALL remaining containers (including MCP servers) for full functionality
        # This ensures the platform is operational even if seeding had issues
        run_step(
            "start all remaining containers (including MCP servers)",
            _compose_cmd(["up", "-d"]),
            600,
        )

        run_step("docker compose ps", _compose_cmd(["ps"]), 90)

        if seed_failed:
            pieces.append("\n[!] Reset completed with errors - check logs above\n")
            return 1, "".join(pieces), ""

        return 0, "".join(pieces), ""
    finally:
        lock.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "LaborForgeOpsRunner/1.0"

    def do_GET(self) -> None:
        if self.path.startswith("/healthz"):
            _json_response(self, 200, {"ok": True, "status": "ok"})
            return
        _json_response(self, 404, {"ok": False, "exit_code": 404, "stderr": "not found"})

    def do_POST(self) -> None:
        if not _require_shared_secret(self):
            return

        try:
            path = urllib.parse.urlparse(self.path).path
            payload = _read_json(self)

            if path == "/v1/triage":
                tail = int(payload.get("tail_lines") or 200)
                code, out, err = _triage(tail)
                _json_response(self, 200, {"ok": code == 0, "exit_code": code, "stdout": out, "stderr": err})
                return

            if path == "/v1/logs_tail":
                service = str(payload.get("service") or "").strip()
                tail = int(payload.get("tail_lines") or 200)
                code, out, err = _logs_tail(service, tail)
                _json_response(self, 200, {"ok": code == 0, "exit_code": code, "stdout": out, "stderr": err})
                return

            if path == "/v1/git_deploy":
                repo_url = str(payload.get("repo_url") or "").strip()
                repo_ref = str(payload.get("repo_ref") or "main").strip() or "main"
                timeout_seconds = int(payload.get("timeout_seconds") or 1800)
                code, out, err = _git_deploy(repo_url, repo_ref, timeout_seconds)
                status = 200 if code not in (401, 403, 404, 409) else int(code)
                _json_response(self, status, {"ok": code == 0, "exit_code": code, "stdout": out, "stderr": err})
                return

            if path == "/v1/reset_seed":
                profile = str(payload.get("profile") or "").strip() or "seed-only"
                code, out, err = _reset_seed(profile)
                status = 200 if code not in (401, 403, 404, 409) else int(code)
                _json_response(self, status, {"ok": code == 0, "exit_code": code, "stdout": out, "stderr": err})
                return

            if path == "/v1/shell_exec":
                # Arbitrary shell on a docker-socket-holding container is the
                # most dangerous capability here. Default-deny at the RUNNER
                # (not only the API side), mirroring CLOUD_OPS_ENABLE_GIT_DEPLOY:
                # an operator must explicitly opt in on the ops-runner service.
                if (os.getenv("CLOUD_OPS_ENABLE_SHELL_EXEC") or "").strip().lower() != "true":
                    _json_response(self, 403, {
                        "ok": False,
                        "exit_code": 403,
                        "stderr": (
                            "shell_exec is disabled on this ops-runner. Set "
                            "CLOUD_OPS_ENABLE_SHELL_EXEC=true on the ops-runner "
                            "service to enable it (off by default). The dedicated "
                            "endpoints (git_deploy, reset_seed, triage, logs_tail) "
                            "remain available."
                        ),
                    })
                    return
                command = str(payload.get("command") or "").strip()
                timeout_seconds = int(payload.get("timeout_seconds") or 60)
                working_dir = str(payload.get("working_dir") or "").strip()
                code, out, err = _shell_exec(command, timeout_seconds, working_dir)
                _json_response(self, 200, {"ok": code == 0, "exit_code": code, "stdout": out, "stderr": err})
                return

            _json_response(self, 404, {"ok": False, "exit_code": 404, "stderr": "not found"})
        except Exception as e:
            tb = traceback.format_exc()
            _json_response(self, 500, {"ok": False, "exit_code": 500, "stderr": f"{e}\n{tb}"})


def main() -> None:
    host = os.getenv("OPS_RUNNER_HOST") or "0.0.0.0"
    port = int(os.getenv("OPS_RUNNER_PORT") or "8099")
    httpd = HTTPServer((host, port), Handler)
    httpd.serve_forever()


if __name__ == "__main__":
    main()


