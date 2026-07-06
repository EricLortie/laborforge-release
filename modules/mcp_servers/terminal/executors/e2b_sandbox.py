"""
E2B Sandbox Executor (Tier 3)

Firecracker microVM isolation via E2B for untrusted code.
Maximum security with full process/network/filesystem isolation.

Best for:
- Agent-generated code
- Untrusted user scripts
- Code that modifies system state
- Anything requiring isolation

Requires E2B API key: https://e2b.dev
"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ExecutionTier,
)

logger = logging.getLogger(__name__)

# Lazy import E2B to handle missing dependency gracefully
E2B_AVAILABLE = False
try:
    from e2b_code_interpreter import Sandbox
    E2B_AVAILABLE = True
except ImportError:
    Sandbox = None


class E2BSandboxExecutor(BaseExecutor):
    """
    Tier 3: E2B Firecracker microVM execution.

    Provides maximum isolation by running code in ephemeral
    Firecracker microVMs. Each sandbox has its own:
    - Filesystem
    - Network namespace
    - Process namespace
    - Resource limits

    Sandboxes can be persisted for multi-step workflows.
    """

    # Default sandbox templates
    TEMPLATES = {
        "python": "base",  # Python with common packages
        "node": "node-v20",  # Node.js 20
        "shell": "base",  # Basic shell
        "data-science": "data-science",  # Pandas, numpy, etc.
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)

        # Configuration
        self.api_key = self.config.get("api_key") or os.getenv("E2B_API_KEY")
        self.default_template = self.config.get("default_template", "base")
        self.default_timeout = self.config.get("default_timeout", 60)
        self.max_timeout = self.config.get("max_timeout", 300)
        self.sandbox_timeout = self.config.get("sandbox_timeout", 300)  # Sandbox lifetime

        # Sandbox pool for reuse
        self._sandbox_pool: Dict[str, Any] = {}

    @property
    def tier(self) -> ExecutionTier:
        return ExecutionTier.E2B_SANDBOX

    @property
    def is_available(self) -> bool:
        """Check if E2B is available and configured."""
        if not E2B_AVAILABLE:
            logger.warning("E2B SDK not installed. Install with: pip install e2b-code-interpreter")
            return False

        if not self.api_key:
            logger.warning("E2B_API_KEY not set. Get one at https://e2b.dev")
            return False

        return True

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """
        Execute code in E2B sandbox.

        Args:
            request: Execution request with code/command

        Returns:
            ExecutionResult with output and artifacts
        """
        if not self.is_available:
            missing = []
            if not E2B_AVAILABLE:
                missing.append("E2B SDK (pip install e2b-code-interpreter)")
            if not self.api_key:
                missing.append("E2B_API_KEY environment variable")

            return self._create_error_result(
                request,
                f"E2B not available. Missing: {', '.join(missing)}",
                error_type="dependency_missing",
            )

        started_at = datetime.now(timezone.utc)

        # Get or create sandbox
        sandbox = None
        sandbox_id = request.sandbox_id
        created_new_sandbox = False

        try:
            if sandbox_id and sandbox_id in self._sandbox_pool:
                # Reuse existing sandbox
                sandbox = self._sandbox_pool[sandbox_id]
                logger.info(f"Reusing sandbox: {sandbox_id}")
            else:
                # Create new sandbox
                template = request.sandbox_template or self.default_template
                sandbox = await self._create_sandbox(template)
                sandbox_id = sandbox.id if hasattr(sandbox, 'id') else str(id(sandbox))
                created_new_sandbox = True
                logger.info(f"Created new sandbox: {sandbox_id}")

                # Install packages if requested
                if request.install_packages:
                    await self._install_packages(sandbox, request.install_packages)

            # Execute code
            timeout = min(
                max(1, request.timeout_seconds or self.default_timeout),
                self.max_timeout
            )

            result = await self._execute_in_sandbox(
                sandbox,
                request.command,
                timeout=timeout,
                working_directory=request.working_directory,
            )

            completed_at = datetime.now(timezone.utc)
            duration_ms = int((completed_at - started_at).total_seconds() * 1000)

            # Handle sandbox persistence
            if request.persist_sandbox and sandbox_id:
                self._sandbox_pool[sandbox_id] = sandbox
            elif created_new_sandbox and sandbox:
                # Close sandbox if not persisting
                await self._close_sandbox(sandbox)
                sandbox_id = None

            return ExecutionResult(
                success=result.get("success", False),
                status=ExecutionStatus.COMPLETED if result.get("success") else ExecutionStatus.FAILED,
                tier_used=self.tier,
                exit_code=result.get("exit_code", 0 if result.get("success") else 1),
                stdout=result.get("stdout", ""),
                stderr=result.get("stderr", ""),
                sandbox_id=sandbox_id if request.persist_sandbox else None,
                artifacts=result.get("artifacts"),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                request_id=request.request_id,
            )

        except asyncio.TimeoutError:
            if created_new_sandbox and sandbox:
                await self._close_sandbox(sandbox)

            completed_at = datetime.now(timezone.utc)
            duration_ms = int((completed_at - started_at).total_seconds() * 1000)

            return ExecutionResult(
                success=False,
                status=ExecutionStatus.TIMEOUT,
                tier_used=self.tier,
                exit_code=-1,
                stderr=f"Sandbox execution timed out after {request.timeout_seconds}s",
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                error="Sandbox timeout",
                error_type="timeout",
                request_id=request.request_id,
            )

        except Exception as e:
            logger.error(f"E2B sandbox error: {e}", exc_info=True)

            if created_new_sandbox and sandbox:
                await self._close_sandbox(sandbox)

            return self._create_error_result(
                request,
                str(e),
                error_type="sandbox_error",
            )

    async def _create_sandbox(self, template: str) -> Any:
        """Create a new E2B sandbox."""
        # Run in thread pool since E2B SDK may be synchronous
        loop = asyncio.get_event_loop()

        def create():
            return Sandbox(template=template, api_key=self.api_key)

        return await loop.run_in_executor(None, create)

    async def _close_sandbox(self, sandbox: Any) -> None:
        """Close a sandbox."""
        try:
            loop = asyncio.get_event_loop()
            if hasattr(sandbox, 'close'):
                await loop.run_in_executor(None, sandbox.close)
            elif hasattr(sandbox, 'kill'):
                await loop.run_in_executor(None, sandbox.kill)
        except Exception as e:
            logger.warning(f"Error closing sandbox: {e}")

    async def _install_packages(self, sandbox: Any, packages: List[str]) -> None:
        """Install packages in sandbox."""
        loop = asyncio.get_event_loop()

        # Detect package manager based on packages
        pip_packages = [p for p in packages if not p.startswith("npm:")]
        npm_packages = [p.replace("npm:", "") for p in packages if p.startswith("npm:")]

        if pip_packages:
            pip_cmd = f"pip install {' '.join(pip_packages)}"
            await loop.run_in_executor(
                None,
                lambda: sandbox.run_code(f"import subprocess; subprocess.run('{pip_cmd}', shell=True)")
            )

        if npm_packages:
            npm_cmd = f"npm install {' '.join(npm_packages)}"
            await loop.run_in_executor(
                None,
                lambda: sandbox.run_code(f"import subprocess; subprocess.run('{npm_cmd}', shell=True)")
            )

    async def _execute_in_sandbox(
        self,
        sandbox: Any,
        code: str,
        timeout: int,
        working_directory: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute code in sandbox."""
        loop = asyncio.get_event_loop()

        def run():
            # Detect if this is shell command or Python code
            if self._is_shell_command(code):
                # Wrap shell command in subprocess call
                wrapped = f"""
import subprocess
result = subprocess.run({repr(code)}, shell=True, capture_output=True, text=True, cwd={repr(working_directory)})
print(result.stdout)
if result.stderr:
    print("STDERR:", result.stderr, file=__import__('sys').stderr)
exit(result.returncode)
"""
                return sandbox.run_code(wrapped)
            else:
                # Execute as Python code
                return sandbox.run_code(code)

        try:
            execution = await asyncio.wait_for(
                loop.run_in_executor(None, run),
                timeout=timeout
            )

            # Parse execution result
            stdout = ""
            stderr = ""
            artifacts = {}

            if hasattr(execution, 'text'):
                stdout = execution.text or ""
            if hasattr(execution, 'logs'):
                if hasattr(execution.logs, 'stdout'):
                    stdout = "\n".join(execution.logs.stdout) if execution.logs.stdout else ""
                if hasattr(execution.logs, 'stderr'):
                    stderr = "\n".join(execution.logs.stderr) if execution.logs.stderr else ""
            if hasattr(execution, 'error'):
                stderr = execution.error or stderr
            if hasattr(execution, 'results'):
                # Handle artifacts (images, files, etc.)
                for result in execution.results:
                    if hasattr(result, 'png'):
                        artifacts[f"image_{len(artifacts)}.png"] = result.png
                    if hasattr(result, 'text'):
                        stdout += result.text

            success = not stderr and not (hasattr(execution, 'error') and execution.error)

            return {
                "success": success,
                "stdout": stdout,
                "stderr": stderr,
                "artifacts": artifacts if artifacts else None,
                "exit_code": 0 if success else 1,
            }

        except Exception as e:
            return {
                "success": False,
                "stdout": "",
                "stderr": str(e),
                "exit_code": 1,
            }

    def _is_shell_command(self, code: str) -> bool:
        """Detect if code is a shell command vs Python."""
        code = code.strip()

        # Common shell command patterns
        shell_indicators = [
            code.startswith("ls ") or code == "ls",
            code.startswith("cd "),
            code.startswith("cat "),
            code.startswith("grep "),
            code.startswith("find "),
            code.startswith("git "),
            code.startswith("npm "),
            code.startswith("pip "),
            code.startswith("python ") or code.startswith("python3 "),
            code.startswith("./"),
            code.startswith("sh ") or code.startswith("bash "),
            "|" in code and not "or" in code.lower(),  # Pipe, not Python or
            "&&" in code,
            code.startswith("echo "),
            code.startswith("export "),
            code.startswith("source "),
        ]

        return any(shell_indicators)

    async def close_sandbox(self, sandbox_id: str) -> bool:
        """
        Explicitly close a persisted sandbox.

        Args:
            sandbox_id: ID of sandbox to close

        Returns:
            True if sandbox was closed, False if not found
        """
        if sandbox_id not in self._sandbox_pool:
            return False

        sandbox = self._sandbox_pool.pop(sandbox_id)
        await self._close_sandbox(sandbox)
        logger.info(f"Closed sandbox: {sandbox_id}")
        return True

    async def list_sandboxes(self) -> List[str]:
        """List active sandbox IDs."""
        return list(self._sandbox_pool.keys())

    async def health_check(self) -> Dict[str, Any]:
        """Check E2B health."""
        base_health = await super().health_check()

        base_health.update({
            "api_key_set": bool(self.api_key),
            "sdk_installed": E2B_AVAILABLE,
            "active_sandboxes": len(self._sandbox_pool),
            "default_template": self.default_template,
            "available_templates": list(self.TEMPLATES.keys()),
        })

        return base_health
