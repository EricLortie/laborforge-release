# Phase 4: Remote Execution Framework

**Status:** Planned
**Priority:** MEDIUM
**Estimated Effort:** 2-3 weeks
**Prerequisites:** Phase 1 (Terminal MCP Server)

---

## Overview

Phase 4 extends the terminal execution capabilities to remote targets. This enables agents to manage distributed infrastructure, execute commands on cloud VMs, Kubernetes pods, and remote servers through a unified interface with consistent security controls.

### Vision

```
┌─────────────────────────────────────────────────────────────────────┐
│                     LABORFORGE AGENT                                 │
│                           │                                          │
│                           ▼                                          │
│              ┌─────────────────────────┐                            │
│              │   Remote Execution MCP   │                            │
│              │   - Unified interface    │                            │
│              │   - Policy enforcement   │                            │
│              │   - Audit logging        │                            │
│              └─────────────────────────┘                            │
│                           │                                          │
└───────────────────────────┼─────────────────────────────────────────┘
                            │
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
┌───────────────┐   ┌───────────────┐   ┌───────────────┐
│     SSH       │   │     GCP       │   │  Kubernetes   │
│   Targets     │   │   Compute     │   │    Pods       │
│               │   │               │   │               │
│ - dev servers │   │ - VMs         │   │ - workloads   │
│ - jump hosts  │   │ - Cloud Run   │   │ - jobs        │
│ - bare metal  │   │ - GKE nodes   │   │ - debug pods  │
└───────────────┘   └───────────────┘   └───────────────┘
        │                   │                   │
        ▼                   ▼                   ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     REMOTE INFRASTRUCTURE                            │
│   Production │ Staging │ Development │ Testing                      │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Current Foundation

LaborForge already has remote execution capabilities in the launcher:

### Existing Components

| Component | Location | Purpose |
|-----------|----------|---------|
| CloudOpsClient | `installer/launcher_app/cloud/client.py` | HTTPS API client for remote ops |
| GCP VM Deploy | `installer/launcher_app/cloud/gcp_vm_deploy.py` | Create GCE instances |
| GCP VM Manage | `installer/launcher_app/cloud/gcp_vm_manage.py` | Start/stop/restart VMs |
| SSH Integration | `installer/launcher_app/cloud/` | gcloud SSH wrapper |

### Gaps to Fill

| Capability | Current State | Target State |
|------------|---------------|--------------|
| SSH Command Exec | Manual via gcloud | MCP tool with policy |
| Multi-target Mgmt | Single target | Named target registry |
| Kubernetes | None | kubectl wrapper with RBAC |
| AWS Support | None | EC2/ECS integration |
| File Transfer | None | Upload/download tools |

---

## Architecture

### Target Registry

```python
# modules/remote_execution/registry.py

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any, List


class TargetType(Enum):
    """Types of remote execution targets."""
    SSH = "ssh"
    GCP_COMPUTE = "gcp_compute"
    GCP_CLOUD_RUN = "gcp_cloud_run"
    AWS_EC2 = "aws_ec2"
    AWS_ECS = "aws_ecs"
    KUBERNETES = "kubernetes"
    DOCKER = "docker"


class TargetEnvironment(Enum):
    """Environment classification for targets."""
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TESTING = "testing"


@dataclass
class RemoteTarget:
    """Configuration for a remote execution target."""
    target_id: str
    target_type: TargetType
    display_name: str
    description: str

    # Environment classification
    environment: TargetEnvironment

    # Connection details (type-specific)
    connection_config: Dict[str, Any]

    # Access control
    ecosystem_id: int
    allowed_agent_ids: Optional[List[int]] = None  # None = all agents
    requires_confirmation: bool = True
    allowed_commands: Optional[List[str]] = None  # Allowlist patterns
    blocked_commands: Optional[List[str]] = None  # Blocklist patterns

    # Operational limits
    max_concurrent_commands: int = 5
    default_timeout_seconds: int = 300
    max_timeout_seconds: int = 3600

    # Credentials (reference to secrets provider)
    credential_ref: Optional[str] = None

    # Metadata
    tags: Dict[str, str] = None
    last_health_check: Optional[str] = None
    is_healthy: bool = True


class TargetRegistry:
    """
    Registry of remote execution targets.

    Targets are defined per-ecosystem and can be:
    - Configured via YAML imports
    - Created dynamically via API
    - Discovered automatically (future)
    """

    def __init__(self, db_session):
        self.db = db_session
        self._cache: Dict[str, RemoteTarget] = {}

    def get_target(
        self,
        target_id: str,
        ecosystem_id: int,
    ) -> Optional[RemoteTarget]:
        """Get a target by ID within an ecosystem."""
        # Check cache first
        cache_key = f"{ecosystem_id}:{target_id}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        # Query database
        record = self.db.query(RemoteTargetModel).filter(
            RemoteTargetModel.target_id == target_id,
            RemoteTargetModel.ecosystem_id == ecosystem_id,
        ).first()

        if record:
            target = self._to_target(record)
            self._cache[cache_key] = target
            return target

        return None

    def list_targets(
        self,
        ecosystem_id: int,
        target_type: Optional[TargetType] = None,
        environment: Optional[TargetEnvironment] = None,
        tags: Optional[Dict[str, str]] = None,
    ) -> List[RemoteTarget]:
        """List targets with optional filters."""
        query = self.db.query(RemoteTargetModel).filter(
            RemoteTargetModel.ecosystem_id == ecosystem_id
        )

        if target_type:
            query = query.filter(
                RemoteTargetModel.target_type == target_type.value
            )

        if environment:
            query = query.filter(
                RemoteTargetModel.environment == environment.value
            )

        records = query.all()
        targets = [self._to_target(r) for r in records]

        # Filter by tags if specified
        if tags:
            targets = [
                t for t in targets
                if t.tags and all(t.tags.get(k) == v for k, v in tags.items())
            ]

        return targets

    def register_target(self, target: RemoteTarget) -> None:
        """Register a new target."""
        record = RemoteTargetModel(
            target_id=target.target_id,
            ecosystem_id=target.ecosystem_id,
            target_type=target.target_type.value,
            display_name=target.display_name,
            description=target.description,
            environment=target.environment.value,
            connection_config=target.connection_config,
            allowed_agent_ids=target.allowed_agent_ids,
            requires_confirmation=target.requires_confirmation,
            allowed_commands=target.allowed_commands,
            blocked_commands=target.blocked_commands,
            max_concurrent_commands=target.max_concurrent_commands,
            default_timeout_seconds=target.default_timeout_seconds,
            max_timeout_seconds=target.max_timeout_seconds,
            credential_ref=target.credential_ref,
            tags=target.tags or {},
        )
        self.db.add(record)
        self.db.commit()

    def _to_target(self, record) -> RemoteTarget:
        """Convert database record to RemoteTarget."""
        return RemoteTarget(
            target_id=record.target_id,
            target_type=TargetType(record.target_type),
            display_name=record.display_name,
            description=record.description,
            environment=TargetEnvironment(record.environment),
            connection_config=record.connection_config,
            ecosystem_id=record.ecosystem_id,
            allowed_agent_ids=record.allowed_agent_ids,
            requires_confirmation=record.requires_confirmation,
            allowed_commands=record.allowed_commands,
            blocked_commands=record.blocked_commands,
            max_concurrent_commands=record.max_concurrent_commands,
            default_timeout_seconds=record.default_timeout_seconds,
            max_timeout_seconds=record.max_timeout_seconds,
            credential_ref=record.credential_ref,
            tags=record.tags,
            last_health_check=record.last_health_check,
            is_healthy=record.is_healthy,
        )
```

### Executor Framework

```python
# modules/remote_execution/executors/base.py

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict, Any, List
from enum import Enum


class ExecutionStatus(Enum):
    """Status of a remote execution."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


@dataclass
class ExecutionResult:
    """Result of a remote command execution."""
    execution_id: str
    target_id: str
    command: str

    status: ExecutionStatus
    exit_code: Optional[int]
    stdout: str
    stderr: str

    started_at: datetime
    completed_at: Optional[datetime]
    duration_seconds: float

    # Metadata
    executor_type: str
    connection_info: Dict[str, Any]  # Sanitized connection details


@dataclass
class FileTransferResult:
    """Result of a file transfer operation."""
    transfer_id: str
    target_id: str
    direction: str  # "upload" or "download"

    local_path: str
    remote_path: str

    status: ExecutionStatus
    bytes_transferred: int
    error: Optional[str]

    started_at: datetime
    completed_at: Optional[datetime]


class RemoteExecutor(ABC):
    """
    Base class for remote execution implementations.

    Each executor handles a specific target type (SSH, GCP, K8s, etc.)
    with consistent interface and error handling.
    """

    def __init__(self, target: "RemoteTarget"):
        self.target = target

    @abstractmethod
    async def connect(self) -> bool:
        """
        Establish connection to the remote target.

        Returns True if connection successful.
        """
        raise NotImplementedError

    @abstractmethod
    async def disconnect(self) -> None:
        """Close connection to the remote target."""
        raise NotImplementedError

    @abstractmethod
    async def execute(
        self,
        command: str,
        timeout_seconds: Optional[int] = None,
        environment: Optional[Dict[str, str]] = None,
        working_directory: Optional[str] = None,
    ) -> ExecutionResult:
        """
        Execute a command on the remote target.

        Args:
            command: Command to execute
            timeout_seconds: Max execution time
            environment: Additional environment variables
            working_directory: Directory to execute in

        Returns:
            ExecutionResult with output and status
        """
        raise NotImplementedError

    @abstractmethod
    async def upload_file(
        self,
        local_path: str,
        remote_path: str,
    ) -> FileTransferResult:
        """Upload a file to the remote target."""
        raise NotImplementedError

    @abstractmethod
    async def download_file(
        self,
        remote_path: str,
        local_path: str,
    ) -> FileTransferResult:
        """Download a file from the remote target."""
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the target is reachable and healthy."""
        raise NotImplementedError

    def get_executor_type(self) -> str:
        """Return the executor type identifier."""
        return self.__class__.__name__
```

### SSH Executor

```python
# modules/remote_execution/executors/ssh.py

import asyncio
import asyncssh
from datetime import datetime
from typing import Optional, Dict, Any
import uuid

from .base import (
    RemoteExecutor,
    ExecutionResult,
    FileTransferResult,
    ExecutionStatus,
)


class SSHExecutor(RemoteExecutor):
    """
    SSH-based remote execution.

    Supports:
    - Password authentication
    - Key-based authentication
    - Jump host/bastion
    - Tunneling
    """

    def __init__(self, target: "RemoteTarget"):
        super().__init__(target)
        self._connection: Optional[asyncssh.SSHClientConnection] = None
        self._config = target.connection_config

    async def connect(self) -> bool:
        """Establish SSH connection."""
        try:
            connect_kwargs = {
                "host": self._config["host"],
                "port": self._config.get("port", 22),
                "username": self._config["username"],
                "known_hosts": None,  # TODO: Proper known_hosts handling
            }

            # Authentication method
            if "password" in self._config:
                connect_kwargs["password"] = self._config["password"]
            elif "private_key" in self._config:
                connect_kwargs["client_keys"] = [self._config["private_key"]]
            elif "private_key_path" in self._config:
                connect_kwargs["client_keys"] = [self._config["private_key_path"]]

            # Jump host support
            if "jump_host" in self._config:
                jump_config = self._config["jump_host"]
                tunnel = await asyncssh.connect(
                    host=jump_config["host"],
                    port=jump_config.get("port", 22),
                    username=jump_config["username"],
                    known_hosts=None,
                )
                connect_kwargs["tunnel"] = tunnel

            self._connection = await asyncssh.connect(**connect_kwargs)
            return True

        except Exception as e:
            # Log error but don't expose details
            return False

    async def disconnect(self) -> None:
        """Close SSH connection."""
        if self._connection:
            self._connection.close()
            await self._connection.wait_closed()
            self._connection = None

    async def execute(
        self,
        command: str,
        timeout_seconds: Optional[int] = None,
        environment: Optional[Dict[str, str]] = None,
        working_directory: Optional[str] = None,
    ) -> ExecutionResult:
        """Execute command via SSH."""
        execution_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        if not self._connection:
            await self.connect()

        try:
            # Build command with working directory
            if working_directory:
                command = f"cd {working_directory} && {command}"

            # Add environment variables
            if environment:
                env_prefix = " ".join(f"{k}={v}" for k, v in environment.items())
                command = f"{env_prefix} {command}"

            # Execute with timeout
            timeout = timeout_seconds or self.target.default_timeout_seconds
            result = await asyncio.wait_for(
                self._connection.run(command),
                timeout=timeout,
            )

            completed_at = datetime.utcnow()

            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.COMPLETED if result.exit_status == 0 else ExecutionStatus.FAILED,
                exit_code=result.exit_status,
                stdout=result.stdout or "",
                stderr=result.stderr or "",
                started_at=started_at,
                completed_at=completed_at,
                duration_seconds=(completed_at - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={
                    "host": self._config["host"],
                    "port": self._config.get("port", 22),
                    "username": self._config["username"],
                },
            )

        except asyncio.TimeoutError:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.TIMEOUT,
                exit_code=None,
                stdout="",
                stderr="Command timed out",
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=timeout_seconds or self.target.default_timeout_seconds,
                executor_type=self.get_executor_type(),
                connection_info={},
            )

        except Exception as e:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.FAILED,
                exit_code=None,
                stdout="",
                stderr=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=(datetime.utcnow() - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={},
            )

    async def upload_file(
        self,
        local_path: str,
        remote_path: str,
    ) -> FileTransferResult:
        """Upload file via SFTP."""
        transfer_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        if not self._connection:
            await self.connect()

        try:
            async with self._connection.start_sftp_client() as sftp:
                await sftp.put(local_path, remote_path)

            # Get file size
            import os
            file_size = os.path.getsize(local_path)

            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.COMPLETED,
                bytes_transferred=file_size,
                error=None,
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

        except Exception as e:
            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.FAILED,
                bytes_transferred=0,
                error=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

    async def download_file(
        self,
        remote_path: str,
        local_path: str,
    ) -> FileTransferResult:
        """Download file via SFTP."""
        transfer_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        if not self._connection:
            await self.connect()

        try:
            async with self._connection.start_sftp_client() as sftp:
                await sftp.get(remote_path, local_path)

            # Get file size
            import os
            file_size = os.path.getsize(local_path)

            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="download",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.COMPLETED,
                bytes_transferred=file_size,
                error=None,
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

        except Exception as e:
            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="download",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.FAILED,
                bytes_transferred=0,
                error=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

    async def health_check(self) -> bool:
        """Check SSH connectivity."""
        try:
            if not self._connection:
                await self.connect()
            result = await self._connection.run("echo ok")
            return result.exit_status == 0
        except Exception:
            return False
```

### GCP Compute Executor

```python
# modules/remote_execution/executors/gcp.py

import asyncio
import subprocess
from datetime import datetime
from typing import Optional, Dict, Any
import uuid
import json

from .base import (
    RemoteExecutor,
    ExecutionResult,
    FileTransferResult,
    ExecutionStatus,
)


class GCPComputeExecutor(RemoteExecutor):
    """
    GCP Compute Engine execution via gcloud.

    Uses gcloud compute ssh for command execution.
    Supports IAP tunneling for instances without public IPs.
    """

    def __init__(self, target: "RemoteTarget"):
        super().__init__(target)
        self._config = target.connection_config
        self._project = self._config.get("project")
        self._zone = self._config.get("zone")
        self._instance = self._config.get("instance")
        self._use_iap = self._config.get("use_iap", True)

    async def connect(self) -> bool:
        """Verify gcloud is configured and instance is reachable."""
        try:
            # Check gcloud is available
            result = await self._run_gcloud(["--version"])
            if result.returncode != 0:
                return False

            # Check instance exists and is running
            result = await self._run_gcloud([
                "compute", "instances", "describe",
                self._instance,
                f"--project={self._project}",
                f"--zone={self._zone}",
                "--format=json",
            ])

            if result.returncode != 0:
                return False

            instance_info = json.loads(result.stdout)
            return instance_info.get("status") == "RUNNING"

        except Exception:
            return False

    async def disconnect(self) -> None:
        """No persistent connection to close."""
        pass

    async def execute(
        self,
        command: str,
        timeout_seconds: Optional[int] = None,
        environment: Optional[Dict[str, str]] = None,
        working_directory: Optional[str] = None,
    ) -> ExecutionResult:
        """Execute command on GCP instance via gcloud ssh."""
        execution_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        try:
            # Build the full command
            if working_directory:
                command = f"cd {working_directory} && {command}"

            if environment:
                env_prefix = " ".join(f"{k}={v}" for k, v in environment.items())
                command = f"{env_prefix} {command}"

            # Build gcloud ssh command
            gcloud_args = [
                "compute", "ssh",
                self._instance,
                f"--project={self._project}",
                f"--zone={self._zone}",
                "--command", command,
            ]

            if self._use_iap:
                gcloud_args.append("--tunnel-through-iap")

            timeout = timeout_seconds or self.target.default_timeout_seconds
            result = await asyncio.wait_for(
                self._run_gcloud(gcloud_args),
                timeout=timeout,
            )

            completed_at = datetime.utcnow()

            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.COMPLETED if result.returncode == 0 else ExecutionStatus.FAILED,
                exit_code=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
                started_at=started_at,
                completed_at=completed_at,
                duration_seconds=(completed_at - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={
                    "project": self._project,
                    "zone": self._zone,
                    "instance": self._instance,
                },
            )

        except asyncio.TimeoutError:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.TIMEOUT,
                exit_code=None,
                stdout="",
                stderr="Command timed out",
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=timeout_seconds or self.target.default_timeout_seconds,
                executor_type=self.get_executor_type(),
                connection_info={},
            )

        except Exception as e:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.FAILED,
                exit_code=None,
                stdout="",
                stderr=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=(datetime.utcnow() - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={},
            )

    async def upload_file(
        self,
        local_path: str,
        remote_path: str,
    ) -> FileTransferResult:
        """Upload file via gcloud scp."""
        transfer_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        try:
            gcloud_args = [
                "compute", "scp",
                local_path,
                f"{self._instance}:{remote_path}",
                f"--project={self._project}",
                f"--zone={self._zone}",
            ]

            if self._use_iap:
                gcloud_args.append("--tunnel-through-iap")

            result = await self._run_gcloud(gcloud_args)

            import os
            file_size = os.path.getsize(local_path) if result.returncode == 0 else 0

            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.COMPLETED if result.returncode == 0 else ExecutionStatus.FAILED,
                bytes_transferred=file_size,
                error=result.stderr if result.returncode != 0 else None,
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

        except Exception as e:
            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.FAILED,
                bytes_transferred=0,
                error=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

    async def download_file(
        self,
        remote_path: str,
        local_path: str,
    ) -> FileTransferResult:
        """Download file via gcloud scp."""
        transfer_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        try:
            gcloud_args = [
                "compute", "scp",
                f"{self._instance}:{remote_path}",
                local_path,
                f"--project={self._project}",
                f"--zone={self._zone}",
            ]

            if self._use_iap:
                gcloud_args.append("--tunnel-through-iap")

            result = await self._run_gcloud(gcloud_args)

            import os
            file_size = os.path.getsize(local_path) if result.returncode == 0 else 0

            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="download",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.COMPLETED if result.returncode == 0 else ExecutionStatus.FAILED,
                bytes_transferred=file_size,
                error=result.stderr if result.returncode != 0 else None,
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

        except Exception as e:
            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="download",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.FAILED,
                bytes_transferred=0,
                error=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

    async def health_check(self) -> bool:
        """Check instance is running and reachable."""
        result = await self.execute("echo ok", timeout_seconds=30)
        return result.status == ExecutionStatus.COMPLETED

    async def _run_gcloud(self, args: list) -> subprocess.CompletedProcess:
        """Run a gcloud command."""
        proc = await asyncio.create_subprocess_exec(
            "gcloud",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        return subprocess.CompletedProcess(
            args=["gcloud"] + args,
            returncode=proc.returncode,
            stdout=stdout.decode(),
            stderr=stderr.decode(),
        )
```

### Kubernetes Executor

```python
# modules/remote_execution/executors/kubernetes.py

import asyncio
import subprocess
from datetime import datetime
from typing import Optional, Dict, Any
import uuid

from .base import (
    RemoteExecutor,
    ExecutionResult,
    FileTransferResult,
    ExecutionStatus,
)


class KubernetesExecutor(RemoteExecutor):
    """
    Kubernetes pod execution via kubectl.

    Supports:
    - exec into existing pods
    - run debug pods
    - namespace isolation
    - context switching
    """

    def __init__(self, target: "RemoteTarget"):
        super().__init__(target)
        self._config = target.connection_config
        self._context = self._config.get("context")
        self._namespace = self._config.get("namespace", "default")
        self._pod_selector = self._config.get("pod_selector")
        self._container = self._config.get("container")

    async def connect(self) -> bool:
        """Verify kubectl access and pod availability."""
        try:
            # Check kubectl is available
            result = await self._run_kubectl(["version", "--client"])
            if result.returncode != 0:
                return False

            # Check we can access the cluster
            result = await self._run_kubectl(["cluster-info"])
            if result.returncode != 0:
                return False

            # Check pod exists
            result = await self._run_kubectl([
                "get", "pods",
                "-l", self._pod_selector,
                "-n", self._namespace,
                "-o", "jsonpath={.items[0].metadata.name}",
            ])

            return result.returncode == 0 and result.stdout.strip()

        except Exception:
            return False

    async def disconnect(self) -> None:
        """No persistent connection to close."""
        pass

    async def execute(
        self,
        command: str,
        timeout_seconds: Optional[int] = None,
        environment: Optional[Dict[str, str]] = None,
        working_directory: Optional[str] = None,
    ) -> ExecutionResult:
        """Execute command in Kubernetes pod."""
        execution_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        try:
            # Get pod name
            pod_result = await self._run_kubectl([
                "get", "pods",
                "-l", self._pod_selector,
                "-n", self._namespace,
                "-o", "jsonpath={.items[0].metadata.name}",
            ])

            if pod_result.returncode != 0 or not pod_result.stdout.strip():
                return ExecutionResult(
                    execution_id=execution_id,
                    target_id=self.target.target_id,
                    command=command,
                    status=ExecutionStatus.FAILED,
                    exit_code=None,
                    stdout="",
                    stderr="Pod not found",
                    started_at=started_at,
                    completed_at=datetime.utcnow(),
                    duration_seconds=0,
                    executor_type=self.get_executor_type(),
                    connection_info={},
                )

            pod_name = pod_result.stdout.strip()

            # Build command
            if working_directory:
                command = f"cd {working_directory} && {command}"

            if environment:
                env_exports = " && ".join(
                    f"export {k}={v}" for k, v in environment.items()
                )
                command = f"{env_exports} && {command}"

            # Build kubectl exec command
            kubectl_args = [
                "exec",
                pod_name,
                "-n", self._namespace,
            ]

            if self._container:
                kubectl_args.extend(["-c", self._container])

            kubectl_args.extend(["--", "sh", "-c", command])

            timeout = timeout_seconds or self.target.default_timeout_seconds
            result = await asyncio.wait_for(
                self._run_kubectl(kubectl_args),
                timeout=timeout,
            )

            completed_at = datetime.utcnow()

            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.COMPLETED if result.returncode == 0 else ExecutionStatus.FAILED,
                exit_code=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
                started_at=started_at,
                completed_at=completed_at,
                duration_seconds=(completed_at - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={
                    "namespace": self._namespace,
                    "pod": pod_name,
                    "container": self._container,
                },
            )

        except asyncio.TimeoutError:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.TIMEOUT,
                exit_code=None,
                stdout="",
                stderr="Command timed out",
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=timeout_seconds or self.target.default_timeout_seconds,
                executor_type=self.get_executor_type(),
                connection_info={},
            )

        except Exception as e:
            return ExecutionResult(
                execution_id=execution_id,
                target_id=self.target.target_id,
                command=command,
                status=ExecutionStatus.FAILED,
                exit_code=None,
                stdout="",
                stderr=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
                duration_seconds=(datetime.utcnow() - started_at).total_seconds(),
                executor_type=self.get_executor_type(),
                connection_info={},
            )

    async def upload_file(
        self,
        local_path: str,
        remote_path: str,
    ) -> FileTransferResult:
        """Upload file via kubectl cp."""
        transfer_id = str(uuid.uuid4())
        started_at = datetime.utcnow()

        try:
            # Get pod name
            pod_result = await self._run_kubectl([
                "get", "pods",
                "-l", self._pod_selector,
                "-n", self._namespace,
                "-o", "jsonpath={.items[0].metadata.name}",
            ])

            pod_name = pod_result.stdout.strip()

            # Build destination path
            dest = f"{self._namespace}/{pod_name}:{remote_path}"
            if self._container:
                dest = f"{self._namespace}/{pod_name}:{remote_path} -c {self._container}"

            result = await self._run_kubectl([
                "cp",
                local_path,
                f"{self._namespace}/{pod_name}:{remote_path}",
            ])

            import os
            file_size = os.path.getsize(local_path) if result.returncode == 0 else 0

            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.COMPLETED if result.returncode == 0 else ExecutionStatus.FAILED,
                bytes_transferred=file_size,
                error=result.stderr if result.returncode != 0 else None,
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

        except Exception as e:
            return FileTransferResult(
                transfer_id=transfer_id,
                target_id=self.target.target_id,
                direction="upload",
                local_path=local_path,
                remote_path=remote_path,
                status=ExecutionStatus.FAILED,
                bytes_transferred=0,
                error=str(e),
                started_at=started_at,
                completed_at=datetime.utcnow(),
            )

    async def download_file(
        self,
        remote_path: str,
        local_path: str,
    ) -> FileTransferResult:
        """Download file via kubectl cp."""
        # Similar to upload_file but reversed
        # Implementation omitted for brevity
        pass

    async def health_check(self) -> bool:
        """Check pod is running."""
        result = await self.execute("echo ok", timeout_seconds=30)
        return result.status == ExecutionStatus.COMPLETED

    async def _run_kubectl(self, args: list) -> subprocess.CompletedProcess:
        """Run a kubectl command."""
        full_args = ["kubectl"]
        if self._context:
            full_args.extend(["--context", self._context])
        full_args.extend(args)

        proc = await asyncio.create_subprocess_exec(
            *full_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        return subprocess.CompletedProcess(
            args=full_args,
            returncode=proc.returncode,
            stdout=stdout.decode(),
            stderr=stderr.decode(),
        )
```

---

## MCP Tools

```python
# modules/mcp_servers/remote/server.py

from mcp import mcp_tool, MCPContext
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field

from modules.remote_execution.registry import (
    TargetRegistry,
    RemoteTarget,
    TargetType,
    TargetEnvironment,
)
from modules.remote_execution.executor_factory import get_executor
from modules.remote_execution.policy import RemoteExecutionPolicy


class TargetInfo(BaseModel):
    """Information about a remote target."""
    target_id: str
    display_name: str
    target_type: str
    environment: str
    is_healthy: bool
    requires_confirmation: bool


@mcp_tool(
    name="list_remote_targets",
    description="""
    List configured remote execution targets.

    Returns available SSH servers, GCP instances, Kubernetes pods, etc.
    that the agent can execute commands on.
    """,
)
async def list_remote_targets(
    target_type: Optional[str] = Field(
        default=None,
        description="Filter by type: ssh, gcp_compute, kubernetes"
    ),
    environment: Optional[str] = Field(
        default=None,
        description="Filter by environment: development, staging, production"
    ),
    ctx: MCPContext = None,
) -> List[TargetInfo]:
    """List available remote targets."""
    registry = TargetRegistry(ctx.db)

    type_filter = TargetType(target_type) if target_type else None
    env_filter = TargetEnvironment(environment) if environment else None

    targets = registry.list_targets(
        ecosystem_id=ctx.ecosystem_id,
        target_type=type_filter,
        environment=env_filter,
    )

    return [
        TargetInfo(
            target_id=t.target_id,
            display_name=t.display_name,
            target_type=t.target_type.value,
            environment=t.environment.value,
            is_healthy=t.is_healthy,
            requires_confirmation=t.requires_confirmation,
        )
        for t in targets
    ]


class RemoteExecResult(BaseModel):
    """Result of remote command execution."""
    execution_id: str
    target_id: str
    command: str
    status: str
    exit_code: Optional[int]
    stdout: str
    stderr: str
    duration_seconds: float


@mcp_tool(
    name="execute_remote",
    description="""
    Execute a command on a remote target.

    The command runs on the specified remote server, VM, or pod.
    Results include stdout, stderr, and exit code.

    SECURITY: Commands are validated against the target's policy.
    Production targets require confirmation.
    """,
)
async def execute_remote(
    target_id: str = Field(
        description="ID of the remote target"
    ),
    command: str = Field(
        description="Command to execute"
    ),
    timeout_seconds: int = Field(
        default=300,
        description="Maximum execution time"
    ),
    working_directory: Optional[str] = Field(
        default=None,
        description="Directory to run command in"
    ),
    environment: Optional[Dict[str, str]] = Field(
        default=None,
        description="Additional environment variables"
    ),
    ctx: MCPContext = None,
) -> RemoteExecResult:
    """Execute command on remote target."""
    registry = TargetRegistry(ctx.db)
    target = registry.get_target(target_id, ctx.ecosystem_id)

    if not target:
        raise ValueError(f"Target {target_id} not found")

    # Check policy
    policy = RemoteExecutionPolicy(target)
    if not policy.is_command_allowed(command):
        raise ValueError(f"Command blocked by policy: {command[:50]}...")

    # Get executor
    executor = get_executor(target)

    # Execute
    result = await executor.execute(
        command=command,
        timeout_seconds=timeout_seconds,
        environment=environment,
        working_directory=working_directory,
    )

    # Log execution
    # ... audit logging ...

    return RemoteExecResult(
        execution_id=result.execution_id,
        target_id=result.target_id,
        command=result.command,
        status=result.status.value,
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_seconds=result.duration_seconds,
    )


class FileTransferResultSchema(BaseModel):
    """Result of file transfer."""
    transfer_id: str
    target_id: str
    direction: str
    status: str
    bytes_transferred: int
    error: Optional[str]


@mcp_tool(
    name="remote_upload_file",
    description="Upload a local file to a remote target.",
)
async def remote_upload_file(
    target_id: str = Field(description="Remote target ID"),
    local_path: str = Field(description="Local file path"),
    remote_path: str = Field(description="Destination path on remote"),
    ctx: MCPContext = None,
) -> FileTransferResultSchema:
    """Upload file to remote target."""
    registry = TargetRegistry(ctx.db)
    target = registry.get_target(target_id, ctx.ecosystem_id)

    if not target:
        raise ValueError(f"Target {target_id} not found")

    executor = get_executor(target)
    result = await executor.upload_file(local_path, remote_path)

    return FileTransferResultSchema(
        transfer_id=result.transfer_id,
        target_id=result.target_id,
        direction=result.direction,
        status=result.status.value,
        bytes_transferred=result.bytes_transferred,
        error=result.error,
    )


@mcp_tool(
    name="remote_download_file",
    description="Download a file from a remote target.",
)
async def remote_download_file(
    target_id: str = Field(description="Remote target ID"),
    remote_path: str = Field(description="Path on remote"),
    local_path: str = Field(description="Local destination path"),
    ctx: MCPContext = None,
) -> FileTransferResultSchema:
    """Download file from remote target."""
    registry = TargetRegistry(ctx.db)
    target = registry.get_target(target_id, ctx.ecosystem_id)

    if not target:
        raise ValueError(f"Target {target_id} not found")

    executor = get_executor(target)
    result = await executor.download_file(remote_path, local_path)

    return FileTransferResultSchema(
        transfer_id=result.transfer_id,
        target_id=result.target_id,
        direction=result.direction,
        status=result.status.value,
        bytes_transferred=result.bytes_transferred,
        error=result.error,
    )


class RemoteStatusResult(BaseModel):
    """Status of a remote target."""
    target_id: str
    is_healthy: bool
    last_check: str
    details: Dict[str, Any]


@mcp_tool(
    name="get_remote_status",
    description="Get health status of a remote target.",
)
async def get_remote_status(
    target_id: str = Field(description="Remote target ID"),
    ctx: MCPContext = None,
) -> RemoteStatusResult:
    """Get remote target status."""
    registry = TargetRegistry(ctx.db)
    target = registry.get_target(target_id, ctx.ecosystem_id)

    if not target:
        raise ValueError(f"Target {target_id} not found")

    executor = get_executor(target)
    is_healthy = await executor.health_check()

    return RemoteStatusResult(
        target_id=target_id,
        is_healthy=is_healthy,
        last_check=datetime.utcnow().isoformat(),
        details={
            "target_type": target.target_type.value,
            "environment": target.environment.value,
        },
    )
```

---

## Database Schema

```sql
-- Remote execution targets
CREATE TABLE remote_targets (
    id SERIAL PRIMARY KEY,
    target_id VARCHAR(100) NOT NULL,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),

    target_type VARCHAR(50) NOT NULL,  -- ssh, gcp_compute, kubernetes, etc.
    display_name VARCHAR(200) NOT NULL,
    description TEXT,

    environment VARCHAR(30) NOT NULL,  -- development, staging, production

    -- Connection (encrypted JSON)
    connection_config JSONB NOT NULL,

    -- Access control
    allowed_agent_ids INTEGER[],
    requires_confirmation BOOLEAN DEFAULT TRUE,
    allowed_commands TEXT[],  -- Regex patterns
    blocked_commands TEXT[],  -- Regex patterns

    -- Limits
    max_concurrent_commands INTEGER DEFAULT 5,
    default_timeout_seconds INTEGER DEFAULT 300,
    max_timeout_seconds INTEGER DEFAULT 3600,

    -- Credentials reference
    credential_ref VARCHAR(200),

    -- Metadata
    tags JSONB DEFAULT '{}',
    last_health_check TIMESTAMP WITH TIME ZONE,
    is_healthy BOOLEAN DEFAULT TRUE,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    UNIQUE(ecosystem_id, target_id)
);

CREATE INDEX idx_remote_targets_ecosystem ON remote_targets(ecosystem_id);
CREATE INDEX idx_remote_targets_type ON remote_targets(target_type);
CREATE INDEX idx_remote_targets_env ON remote_targets(environment);

-- Remote execution audit log
CREATE TABLE remote_execution_log (
    id SERIAL PRIMARY KEY,
    execution_id VARCHAR(100) UNIQUE NOT NULL,
    target_id VARCHAR(100) NOT NULL,
    ecosystem_id INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,

    -- Command details
    command TEXT NOT NULL,
    working_directory TEXT,
    environment JSONB,

    -- Results
    status VARCHAR(30) NOT NULL,
    exit_code INTEGER,
    stdout TEXT,
    stderr TEXT,

    -- Timing
    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE,
    duration_seconds FLOAT,

    -- Executor info
    executor_type VARCHAR(50),
    connection_info JSONB,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_remote_exec_log_target ON remote_execution_log(target_id);
CREATE INDEX idx_remote_exec_log_agent ON remote_execution_log(agent_id);
CREATE INDEX idx_remote_exec_log_created ON remote_execution_log(created_at);

-- File transfers log
CREATE TABLE remote_file_transfers (
    id SERIAL PRIMARY KEY,
    transfer_id VARCHAR(100) UNIQUE NOT NULL,
    target_id VARCHAR(100) NOT NULL,
    ecosystem_id INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,

    direction VARCHAR(10) NOT NULL,  -- upload, download
    local_path TEXT NOT NULL,
    remote_path TEXT NOT NULL,

    status VARCHAR(30) NOT NULL,
    bytes_transferred BIGINT,
    error TEXT,

    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

---

## Configuration

### YAML Target Definition

```yaml
# imports/system/remote_targets.yaml

targets:
  - target_id: staging-api
    target_type: gcp_compute
    display_name: "Staging API Server"
    description: "Main API server in staging environment"
    environment: staging
    connection_config:
      project: my-project
      zone: us-central1-a
      instance: staging-api-01
      use_iap: true
    requires_confirmation: false
    allowed_commands:
      - "^docker.*"
      - "^systemctl status.*"
      - "^tail.*"
      - "^cat /var/log.*"
    blocked_commands:
      - "^rm -rf.*"
      - "^shutdown.*"
      - "^reboot.*"
    tags:
      service: api
      tier: staging

  - target_id: prod-api
    target_type: gcp_compute
    display_name: "Production API Server"
    description: "Production API - handle with care!"
    environment: production
    connection_config:
      project: my-project-prod
      zone: us-central1-a
      instance: prod-api-01
      use_iap: true
    requires_confirmation: true  # ALWAYS confirm for production
    allowed_commands:
      - "^docker ps.*"
      - "^docker logs.*"
      - "^tail -f.*"
    blocked_commands:
      - ".*"  # Block everything not explicitly allowed
    tags:
      service: api
      tier: production

  - target_id: k8s-staging
    target_type: kubernetes
    display_name: "Staging Kubernetes"
    description: "Staging K8s cluster workloads"
    environment: staging
    connection_config:
      context: gke_my-project_us-central1_staging
      namespace: default
      pod_selector: "app=api"
    requires_confirmation: false
    tags:
      platform: kubernetes
      tier: staging
```

---

## Job Template

```yaml
# imports/ecosystems/admin/jobs.yaml

- slug: core-remote-execution
  display_name: "Core: Remote Execution"
  description: |
    Execute commands on remote servers, VMs, and containers.

    Capabilities:
    - SSH to remote servers
    - Execute on GCP Compute instances
    - Run commands in Kubernetes pods
    - Upload/download files

    Security:
    - Commands validated against target policies
    - Production targets require confirmation
    - Full audit logging
  category: infrastructure
  is_published: true
  visibility: system
  assignability: superuser_only

  mcp_requirements:
    - type: server
      server_slug: remote
      required_tools:
        - list_remote_targets
        - execute_remote
        - remote_upload_file
        - remote_download_file
        - get_remote_status

  tool_policy:
    always_include:
      - list_remote_targets
      - execute_remote
      - remote_upload_file
      - remote_download_file
      - get_remote_status
```

---

## Security Considerations

### 1. Target-Level Policies

Each target has its own security policy:
- Allowed/blocked command patterns
- Confirmation requirements
- Agent restrictions
- Timeout limits

### 2. Environment-Based Defaults

| Environment | Default Confirmation | Max Timeout | Command Policy |
|-------------|---------------------|-------------|----------------|
| Development | No | 1 hour | Permissive |
| Staging | No | 30 min | Moderate |
| Production | **Yes** | 10 min | Restrictive |

### 3. Credential Isolation

- Credentials stored in secrets provider
- Never logged or exposed in output
- Per-ecosystem credential isolation

### 4. Audit Trail

Every remote execution is logged:
- Full command text
- Agent and user context
- Execution results
- Timing information

---

## Related Documents

- [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md) - Master roadmap
- [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md) - Terminal foundation
- [SELF_HEALING_SYSTEMS.md](./SELF_HEALING_SYSTEMS.md) - Uses remote execution
- [QUICK_REFERENCE.md](./QUICK_REFERENCE.md) - Developer quick reference
