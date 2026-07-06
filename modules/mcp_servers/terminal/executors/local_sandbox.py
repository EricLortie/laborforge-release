"""LocalSandboxExecutor — a free, self-hosted execution backend.

Runs code in a child process with a **scrubbed environment** (no ambient
secrets), **POSIX resource limits** (cpu / mem / fsize / nofile via ``setrlimit``),
a **hard wall-clock timeout**, and an **ephemeral working directory**. No Docker
daemon, no cloud, no key — the dev/local counterpart to the E2B Firecracker
backend. Python is launched with ``-I`` (isolated mode: no PYTHON* env, no user
site, no cwd on sys.path) so the plugin cannot import the host app.

Honest scope: a plain subprocess shares the host kernel, so this is NOT a microVM.
Its strong guarantees are **no reachable secrets, bounded cpu/memory/time, and
process isolation**. Hard network/filesystem denial for *arbitrary untrusted*
code needs a microVM / namespace backend (E2B, gVisor, self-hosted Firecracker).
Use this backend for the deterministic / no-egress / low-risk plugin class; route
higher-risk classes to E2B. See docs/plans/TENANT_PLUGIN_SYSTEM.md §2.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from typing import Callable, Optional

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ExecutionTier,
)

logger = logging.getLogger(__name__)

# The only environment variables the sandboxed process may see. Everything else
# — APP_SECRET, provider keys, DATABASE_URL — is dropped.
_ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TZ")

try:
    import resource  # POSIX only
    _HAS_RESOURCE = True
except Exception:  # pragma: no cover - non-POSIX
    _HAS_RESOURCE = False


class LocalSandboxExecutor(BaseExecutor):
    """Subprocess execution with a scrubbed env, rlimits, and a hard timeout."""

    @property
    def tier(self) -> ExecutionTier:
        return ExecutionTier.LOCAL_SANDBOX

    @property
    def is_available(self) -> bool:
        # Works anywhere Python can spawn a subprocess; rlimits are POSIX-only and
        # soft-degrade elsewhere.
        return True

    def _preexec(self, cpu_seconds: int, memory_mb: int) -> Optional[Callable[[], None]]:
        """Return a preexec_fn applying rlimits + a new session (POSIX only)."""
        if not _HAS_RESOURCE:
            return None

        def _apply() -> None:
            os.setsid()  # own process group -> clean kill of the whole tree on timeout
            cpu = max(1, int(cpu_seconds))
            try:
                resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
            except (ValueError, OSError):
                pass
            mem = max(32, int(memory_mb)) * 1024 * 1024
            for lim in ("RLIMIT_AS", "RLIMIT_DATA"):
                rl = getattr(resource, lim, None)
                if rl is not None:
                    try:
                        resource.setrlimit(rl, (mem, mem))
                    except (ValueError, OSError):
                        pass
            try:
                resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024))
            except (ValueError, OSError):
                pass
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
            except (ValueError, OSError):
                pass

        return _apply

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        # The sandbox is inherently blocking (spawn → wait → timeout); run it in a
        # thread so we honour the async interface without asyncio's subprocess
        # child-watcher (which leaves "event loop closed" noise on repeated runs).
        return await asyncio.get_event_loop().run_in_executor(None, self._run_blocking, request)

    def _run_blocking(self, request: ExecutionRequest) -> ExecutionResult:
        import subprocess

        started = datetime.now(timezone.utc)
        workdir = tempfile.mkdtemp(prefix="lfplugin_")

        # Scrubbed environment — nothing inherited except the allowlist.
        env = {k: os.environ[k] for k in _ENV_ALLOW if k in os.environ}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        env["HOME"] = workdir
        env["TMPDIR"] = workdir
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if request.environment:
            env.update(request.environment)

        main = os.path.join(workdir, "__plugin_main__.py")
        with open(main, "w", encoding="utf-8") as fh:
            fh.write(request.command)

        timeout = max(1, int(request.timeout_seconds or 10))
        memory_mb = int(self.config.get("memory_mb", 256))
        preexec = self._preexec(timeout, memory_mb)

        proc = None
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-B", main],
                cwd=workdir,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=preexec,
                start_new_session=(preexec is None),
                text=True,
            )
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._kill(proc)
                try:
                    out, err = proc.communicate(timeout=5)
                except Exception:
                    out, err = "", ""
                completed = datetime.now(timezone.utc)
                return ExecutionResult(
                    success=False,
                    status=ExecutionStatus.TIMEOUT,
                    tier_used=self.tier,
                    stdout=out or "",
                    stderr=err or "",
                    error=f"execution exceeded {timeout}s wall-clock",
                    error_type="timeout",
                    started_at=started,
                    completed_at=completed,
                    duration_ms=int((completed - started).total_seconds() * 1000),
                    request_id=request.request_id,
                )
            rc = proc.returncode if proc.returncode is not None else -1
            completed = datetime.now(timezone.utc)
            return ExecutionResult(
                success=(rc == 0),
                status=ExecutionStatus.COMPLETED if rc == 0 else ExecutionStatus.FAILED,
                tier_used=self.tier,
                exit_code=rc,
                stdout=out or "",
                stderr=err or "",
                started_at=started,
                completed_at=completed,
                duration_ms=int((completed - started).total_seconds() * 1000),
                request_id=request.request_id,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("[LOCAL_SANDBOX] execution failed: %s", exc)
            return self._create_error_result(request, str(exc))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    @staticmethod
    def _kill(proc) -> None:
        import signal

        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
