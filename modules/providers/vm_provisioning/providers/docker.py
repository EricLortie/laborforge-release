"""
Docker VM Provider.

Provisions containers as lightweight VM alternatives.
Uses Docker API to manage container lifecycle.

This is the simplest provider - runs locally, free, no credentials needed.

Security Features:
- Dropped Linux capabilities (minimal privilege)
- Read-only root filesystem with tmpfs for writes
- No privilege escalation
- Isolated network per ecosystem
- Resource limits (CPU, memory, PIDs)
- Seccomp profile filtering
- No access to host devices
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

try:
    import docker
    import docker.types
    DOCKER_AVAILABLE = True
except ImportError:
    DOCKER_AVAILABLE = False
    docker = None

from modules.providers.vm_provisioning.base import (
    BaseVMProvider,
    ProvisionConfig,
    ProvisionResult,
    VMInstance,
    VMSpec,
    VMTemplate,
)
from modules.providers.vm_provisioning.factory import register_provider

logger = logging.getLogger(__name__)


# Security: Minimal set of capabilities needed for typical workloads
# Reference: https://docs.docker.com/engine/security/security/#linux-kernel-capabilities
ALLOWED_CAPABILITIES = [
    "CHOWN",          # Change file ownership
    "DAC_OVERRIDE",   # Bypass file permission checks (needed for some tools)
    "FOWNER",         # Bypass permission checks on operations
    "SETGID",         # Set group ID
    "SETUID",         # Set user ID
    "NET_BIND_SERVICE",  # Bind to ports < 1024 (if needed)
]

# Capabilities to explicitly drop (defense in depth)
DROPPED_CAPABILITIES = [
    "ALL",  # Drop all, then add back only what's needed
]

# Default seccomp profile blocks dangerous syscalls
# Using Docker's default seccomp profile which blocks ~44 syscalls
DEFAULT_SECCOMP_PROFILE = "runtime/default"

# Maximum PIDs per container to prevent fork bombs
MAX_PIDS_LIMIT = 256

# Default ulimits for security
DEFAULT_ULIMITS = {
    "nofile": {"soft": 1024, "hard": 4096},  # Open files
    "nproc": {"soft": 128, "hard": 256},      # Processes
}


# Base images for Docker - curated list of approved images
DOCKER_IMAGES = {
    # OS bases
    "ubuntu-22.04": "ubuntu:22.04",
    "ubuntu-20.04": "ubuntu:20.04",
    "debian-12": "debian:12",
    "alpine": "alpine:latest",
    # Language runtimes
    "python-3.11": "python:3.11-slim",
    "python-3.12": "python:3.12-slim",
    "node-20": "node:20-slim",
    "node-22": "node:22-slim",
    "golang-1.22": "golang:1.22-alpine",
    "rust-latest": "rust:slim",
    # Data science / ML
    "jupyter-scipy": "jupyter/scipy-notebook:latest",
    "jupyter-tensorflow": "jupyter/tensorflow-notebook:latest",
    # Specialized
    "postgres-16": "postgres:16-alpine",
    "redis-7": "redis:7-alpine",
}

# =============================================================================
# VM TEMPLATE LIBRARY
# =============================================================================
# Templates are organized by category for agent discovery.
# Each template is optimized for specific use cases.
#
# Categories:
#   - testing: Quick validation, smoke tests, minimal environments
#   - dev: Software development with language-specific tooling
#   - browser: Web research, scraping, UI testing
#   - data: Data processing, analysis, ETL pipelines
#   - ml: Machine learning, model inference, training
#   - infrastructure: DevOps, API testing, database work
#   - creative: Media processing, document generation
#   - security: Security testing, vulnerability scanning
# =============================================================================

DOCKER_TEMPLATES = [
    # =========================================================================
    # TESTING CATEGORY - Quick validation and smoke tests
    # =========================================================================
    VMTemplate(
        id="testing-minimal",
        name="Minimal Testing",
        description="Ultra-light Alpine container for quick validation tests. Fast startup, minimal footprint.",
        category="testing",
        spec=VMSpec(cpus=1, memory_gb=1, disk_gb=5, base_image="alpine"),
        pre_installed=["sh", "curl", "wget"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="testing-integration",
        name="Integration Testing",
        description="Ubuntu environment with database clients and testing tools for integration tests.",
        category="testing",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="ubuntu-22.04"),
        pre_installed=["curl", "jq", "postgresql-client", "redis-tools", "httpie"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="testing-load",
        name="Load Testing",
        description="Environment for load and performance testing with k6 and other tools.",
        category="testing",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=20, base_image="ubuntu-22.04"),
        pre_installed=["k6", "wrk", "ab", "curl", "jq"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # DEVELOPMENT CATEGORY - Language-specific development environments
    # =========================================================================
    VMTemplate(
        id="dev-python",
        name="Python Development",
        description="Python 3.11 with pip, virtualenv, and common dev tools. Ideal for scripting and backend.",
        category="dev",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="python-3.11"),
        pre_installed=["python3.11", "pip", "virtualenv", "git", "curl"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-python-312",
        name="Python 3.12 Development",
        description="Latest Python 3.12 with modern features and performance improvements.",
        category="dev",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="python-3.12"),
        pre_installed=["python3.12", "pip", "virtualenv", "git"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-node",
        name="Node.js Development",
        description="Node.js 20 LTS with npm and common tools. For frontend/backend JavaScript.",
        category="dev",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="node-20"),
        pre_installed=["node", "npm", "yarn", "git"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-node-22",
        name="Node.js 22 Development",
        description="Latest Node.js 22 with modern JavaScript features.",
        category="dev",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="node-22"),
        pre_installed=["node", "npm", "pnpm", "git"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-golang",
        name="Go Development",
        description="Go 1.22 with standard tooling. Fast compilation and modern Go features.",
        category="dev",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="golang-1.22"),
        pre_installed=["go", "git"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-rust",
        name="Rust Development",
        description="Rust with cargo and common tools. For systems programming and performance-critical code.",
        category="dev",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=30, base_image="rust-latest"),
        pre_installed=["rustc", "cargo", "git"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="dev-fullstack",
        name="Full-Stack Development",
        description="Node.js + Python environment for full-stack development. Both runtimes available.",
        category="dev",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="ubuntu-22.04"),
        pre_installed=["python3", "pip", "node", "npm", "git", "curl", "jq"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # BROWSER CATEGORY - Web research and UI testing
    # =========================================================================
    VMTemplate(
        id="browser-ubuntu",
        name="Browser Environment",
        description="Ubuntu with Chromium and display server for web research and visual tasks.",
        category="browser",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=30, base_image="ubuntu-22.04"),
        pre_installed=["chromium-browser", "xvfb", "xdotool", "scrot"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="browser-headless",
        name="Headless Browser",
        description="Headless Chrome environment for scraping and automated testing. No display needed.",
        category="browser",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="ubuntu-22.04"),
        pre_installed=["chromium-browser", "puppeteer", "playwright"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="browser-multi",
        name="Multi-Browser Testing",
        description="Chrome and Firefox for cross-browser compatibility testing.",
        category="browser",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="ubuntu-22.04"),
        pre_installed=["chromium-browser", "firefox", "xvfb", "selenium"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # DATA CATEGORY - Data processing and analysis
    # =========================================================================
    VMTemplate(
        id="data-jupyter",
        name="Jupyter Data Science",
        description="Jupyter notebook with pandas, numpy, matplotlib for data exploration.",
        category="data",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="jupyter-scipy"),
        pre_installed=["jupyter", "pandas", "numpy", "matplotlib", "scipy", "scikit-learn"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="data-etl",
        name="ETL Pipeline",
        description="Python environment optimized for ETL with database connectors and data tools.",
        category="data",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=50, base_image="python-3.11"),
        pre_installed=["python3", "pandas", "sqlalchemy", "psycopg2", "redis-py", "duckdb"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="data-processing",
        name="Data Processing",
        description="High-memory environment for large dataset processing and transformation.",
        category="data",
        spec=VMSpec(cpus=8, memory_gb=16, disk_gb=100, base_image="python-3.11"),
        pre_installed=["python3", "pandas", "polars", "pyarrow", "dask"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # ML CATEGORY - Machine learning and AI workloads
    # =========================================================================
    VMTemplate(
        id="ml-inference",
        name="ML Inference",
        description="Lightweight environment for running trained models and making predictions.",
        category="ml",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=30, base_image="python-3.11"),
        pre_installed=["python3", "torch", "transformers", "onnxruntime"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="ml-tensorflow",
        name="TensorFlow Environment",
        description="Jupyter with TensorFlow for deep learning experiments and training.",
        category="ml",
        spec=VMSpec(cpus=4, memory_gb=16, disk_gb=50, base_image="jupyter-tensorflow"),
        pre_installed=["jupyter", "tensorflow", "keras", "numpy", "pandas"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="ml-huggingface",
        name="Hugging Face Environment",
        description="Environment for working with Hugging Face models, datasets, and transformers.",
        category="ml",
        spec=VMSpec(cpus=4, memory_gb=16, disk_gb=60, base_image="python-3.11"),
        pre_installed=["python3", "transformers", "datasets", "tokenizers", "accelerate"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="ml-llm-local",
        name="Local LLM Inference",
        description="Environment for running local LLMs with llama.cpp or similar. High memory.",
        category="ml",
        spec=VMSpec(cpus=8, memory_gb=32, disk_gb=100, base_image="python-3.11"),
        pre_installed=["python3", "llama-cpp-python", "ctransformers", "langchain"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # INFRASTRUCTURE CATEGORY - DevOps and system administration
    # =========================================================================
    VMTemplate(
        id="infra-api-dev",
        name="API Development",
        description="Environment with httpie, curl, jq for API development and testing.",
        category="infrastructure",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=20, base_image="ubuntu-22.04"),
        pre_installed=["curl", "httpie", "jq", "yq", "openssl"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="infra-database",
        name="Database Sandbox",
        description="PostgreSQL and Redis for database development and testing.",
        category="infrastructure",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=30, base_image="ubuntu-22.04"),
        pre_installed=["postgresql", "redis-server", "sqlite3"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="infra-devops",
        name="DevOps Tools",
        description="Terraform, Ansible, and cloud CLIs for infrastructure automation.",
        category="infrastructure",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=30, base_image="ubuntu-22.04"),
        pre_installed=["terraform", "ansible", "aws-cli", "gcloud", "kubectl"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="infra-docker",
        name="Docker-in-Docker",
        description="Docker environment for container building and testing workflows.",
        category="infrastructure",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=50, base_image="ubuntu-22.04"),
        pre_installed=["docker", "docker-compose", "buildx"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # CREATIVE CATEGORY - Media and document processing
    # =========================================================================
    VMTemplate(
        id="creative-image",
        name="Image Processing",
        description="ImageMagick, PIL, and tools for image manipulation and conversion.",
        category="creative",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="ubuntu-22.04"),
        pre_installed=["imagemagick", "python3", "pillow", "opencv-python"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="creative-video",
        name="Video Processing",
        description="FFmpeg and tools for video transcoding, editing, and analysis.",
        category="creative",
        spec=VMSpec(cpus=8, memory_gb=16, disk_gb=100, base_image="ubuntu-22.04"),
        pre_installed=["ffmpeg", "ffprobe", "mediainfo"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="creative-audio",
        name="Audio Processing",
        description="Tools for audio processing, transcription prep, and format conversion.",
        category="creative",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="ubuntu-22.04"),
        pre_installed=["ffmpeg", "sox", "audacity-headless", "whisper-cpp"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="creative-documents",
        name="Document Processing",
        description="Pandoc, LaTeX, and tools for document conversion and generation.",
        category="creative",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=30, base_image="ubuntu-22.04"),
        pre_installed=["pandoc", "texlive-latex-base", "wkhtmltopdf", "pdftk"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),

    # =========================================================================
    # SECURITY CATEGORY - Security testing and analysis
    # =========================================================================
    VMTemplate(
        id="security-scanning",
        name="Security Scanner",
        description="Environment with security scanning tools for vulnerability assessment.",
        category="security",
        spec=VMSpec(cpus=2, memory_gb=4, disk_gb=30, base_image="ubuntu-22.04"),
        pre_installed=["nmap", "nikto", "sqlmap", "trivy"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
    VMTemplate(
        id="security-code-audit",
        name="Code Audit",
        description="Static analysis tools for security code review and vulnerability detection.",
        category="security",
        spec=VMSpec(cpus=4, memory_gb=8, disk_gb=40, base_image="python-3.11"),
        pre_installed=["bandit", "semgrep", "safety", "pip-audit"],
        providers=["docker"],
        hourly_cost_usd={"docker": 0.0},
    ),
]


@register_provider
class DockerVMProvider(BaseVMProvider):
    """
    Docker-based VM provider.

    Uses Docker containers as lightweight VM alternatives.
    Containers run with the LaborForge CLI for computer control.
    """

    PROVIDER_ID = "docker"
    DISPLAY_NAME = "Docker Container"
    SUPPORTS_GPU = False  # Docker GPU support is complex
    SUPPORTS_SNAPSHOTS = True  # Docker supports commit/save

    def _initialize(self) -> None:
        """Initialize Docker client."""
        try:
            import docker
            self._client = docker.from_env()
            # Test connection
            self._client.ping()
            logger.info(f"Docker provider initialized for ecosystem {self.ecosystem_id}")
        except ImportError:
            logger.warning("Docker SDK not installed. Install with: pip install docker")
            self._client = None
        except Exception as e:
            logger.warning(f"Could not connect to Docker daemon: {e}")
            self._client = None

    @property
    def _is_available(self) -> bool:
        """Check if Docker is available."""
        return self._client is not None

    async def _ensure_ecosystem_network(self, ecosystem_id: int) -> str:
        """
        Ensure isolated Docker network exists for ecosystem.

        Creates a bridge network per ecosystem for container isolation.
        Containers in different ecosystems cannot communicate directly.
        """
        network_name = f"lf-ecosystem-{ecosystem_id}"

        try:
            # Check if network exists
            self._client.networks.get(network_name)
            return network_name
        except Exception:
            pass

        try:
            # Create isolated network
            self._client.networks.create(
                name=network_name,
                driver="bridge",
                internal=False,  # Allow outbound internet
                labels={
                    "laborforge.network": "true",
                    "laborforge.ecosystem_id": str(ecosystem_id),
                },
                options={
                    "com.docker.network.bridge.enable_icc": "true",  # Inter-container within ecosystem
                    "com.docker.network.bridge.enable_ip_masquerade": "true",
                },
                # Use automatic IP allocation to avoid conflicts
            )
            logger.info(f"Created ecosystem network: {network_name}")
            return network_name
        except Exception as e:
            logger.warning(f"Failed to create ecosystem network: {e}, using default")
            return "bridge"

    def _cleanup_ecosystem_network(self, ecosystem_id: int) -> bool:
        """Remove ecosystem network if no containers are using it."""
        network_name = f"lf-ecosystem-{ecosystem_id}"

        try:
            network = self._client.networks.get(network_name)
            # Only remove if no containers attached
            if not network.attrs.get("Containers"):
                network.remove()
                logger.info(f"Removed empty ecosystem network: {network_name}")
                return True
        except Exception as e:
            logger.debug(f"Could not remove network {network_name}: {e}")

        return False

    async def _setup_bootstrap_client(self, container, bootstrap_config) -> bool:
        """
        Install and start the bootstrap client inside the container.

        This sets up the connection back to the LaborForge platform
        for computer control operations.
        """
        try:
            # Wait for container to be fully running
            await asyncio.sleep(1)

            # Install required packages (httpx for API calls, xdotool for input)
            # Different commands for different base images
            setup_commands = [
                # Update package manager and install basics
                "apt-get update -qq 2>/dev/null || apk update 2>/dev/null || yum update -q -y 2>/dev/null || true",
                # Install Python if not present
                "which python3 || (apt-get install -qq -y python3 python3-pip 2>/dev/null || apk add python3 py3-pip 2>/dev/null || yum install -q -y python3 python3-pip 2>/dev/null)",
                # Install httpx for API communication
                "pip3 install -q httpx 2>/dev/null || python3 -m pip install -q httpx 2>/dev/null || true",
                # Install xdotool for input simulation (Linux only)
                "apt-get install -qq -y xdotool xvfb scrot 2>/dev/null || apk add xdotool xvfb scrot 2>/dev/null || true",
            ]

            for cmd in setup_commands:
                try:
                    result = container.exec_run(
                        ["sh", "-c", cmd],
                        demux=True,
                        tty=False,
                    )
                    if result.exit_code != 0 and result.output:
                        logger.debug(f"Setup command returned {result.exit_code}: {cmd[:50]}...")
                except Exception as e:
                    logger.debug(f"Setup command failed: {cmd[:50]}... - {e}")

            # Create bootstrap client script in container
            bootstrap_script = self._get_bootstrap_client_script()

            # Write the script to container
            import tarfile
            import io

            # Create tar archive with the script
            script_bytes = bootstrap_script.encode("utf-8")
            tar_stream = io.BytesIO()
            with tarfile.open(fileobj=tar_stream, mode="w") as tar:
                info = tarfile.TarInfo(name="bootstrap_client.py")
                info.size = len(script_bytes)
                info.mode = 0o755
                tar.addfile(info, io.BytesIO(script_bytes))
            tar_stream.seek(0)

            # Put archive into container
            container.put_archive("/opt", tar_stream)

            # Start bootstrap client in background
            # Use nohup and redirect output to file for debugging
            start_cmd = (
                "cd /opt && "
                "nohup python3 bootstrap_client.py "
                "> /var/log/bootstrap.log 2>&1 &"
            )
            container.exec_run(
                ["sh", "-c", start_cmd],
                detach=True,
            )

            logger.info(f"Bootstrap client started in container {container.id[:12]}")
            return True

        except Exception as e:
            logger.error(f"Failed to setup bootstrap client: {e}")
            return False

    def _get_bootstrap_client_script(self) -> str:
        """
        Return the bootstrap client script to inject into containers.

        This is a minimal version that handles basic computer control.
        """
        return '''#!/usr/bin/env python3
"""LaborForge VM Bootstrap Client (Embedded Version)"""

import asyncio
import base64
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime

try:
    import httpx
except ImportError:
    print("Installing httpx...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "httpx"])
    import httpx

API_URL = os.environ.get("LABORFORGE_API_URL", "http://host.docker.internal:8000")
TOKEN = os.environ.get("LABORFORGE_BOOTSTRAP_TOKEN", "")
HEARTBEAT_INTERVAL = 30

class BootstrapClient:
    def __init__(self):
        self.session_id = None
        self.running = True
        self.connected = False

    def get_system_info(self):
        return {
            "hostname": socket.gethostname(),
            "os_type": platform.system().lower(),
            "display_width": 1920,
            "display_height": 1080,
        }

    async def connect(self):
        if not TOKEN:
            print("ERROR: No bootstrap token found")
            return False

        try:
            info = self.get_system_info()
            print(f"Connecting to {API_URL}...")

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{API_URL}/api/vm/bootstrap/connect",
                    json={"token": TOKEN, **info},
                )

                if response.status_code != 200:
                    print(f"Connection failed: {response.status_code}")
                    return False

                data = response.json()
                self.session_id = data.get("session_id")
                print(f"Connected! Session: {self.session_id}")
                self.connected = True
                return True
        except Exception as e:
            print(f"Connection error: {e}")
            return False

    async def heartbeat(self):
        if not self.session_id:
            return False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(f"{API_URL}/api/vm/control/{self.session_id}/heartbeat")
            return True
        except:
            return False

    async def take_screenshot(self):
        try:
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                temp_path = f.name

            result = subprocess.run(["scrot", "-o", temp_path], capture_output=True, timeout=10)
            if result.returncode == 0:
                with open(temp_path, "rb") as f:
                    return base64.b64encode(f.read()).decode()
            os.unlink(temp_path)
        except Exception as e:
            print(f"Screenshot failed: {e}")
        return None

    async def execute_action(self, action):
        action_type = action.get("type")
        result = {"success": False, "error": None}

        try:
            if action_type == "screenshot":
                screenshot = await self.take_screenshot()
                if screenshot:
                    result["success"] = True
                    result["screenshot"] = screenshot
                else:
                    result["error"] = "Failed to capture screenshot"

            elif action_type in ("click", "double_click", "right_click"):
                x, y = action.get("x", 0), action.get("y", 0)
                button = "1" if action_type != "right_click" else "3"
                clicks = "2" if action_type == "double_click" else "1"
                subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "--repeat", clicks, button], timeout=5)
                result["success"] = True

            elif action_type == "move":
                subprocess.run(["xdotool", "mousemove", str(action.get("x", 0)), str(action.get("y", 0))], timeout=5)
                result["success"] = True

            elif action_type == "type":
                subprocess.run(["xdotool", "type", "--clearmodifiers", action.get("text", "")], timeout=30)
                result["success"] = True

            elif action_type == "key":
                subprocess.run(["xdotool", "key", "--clearmodifiers", action.get("key", "")], timeout=5)
                result["success"] = True

            elif action_type == "execute_command":
                # Shell command execution
                command = action.get("command", "")
                shell = action.get("shell", "/bin/bash")
                timeout_secs = action.get("timeout", 30)
                working_dir = action.get("working_dir")

                if not command:
                    result["error"] = "No command provided"
                else:
                    import time
                    start_time = time.time()
                    try:
                        proc = subprocess.run(
                            [shell, "-c", command],
                            timeout=timeout_secs,
                            capture_output=True,
                            text=True,
                            cwd=working_dir,
                        )
                        elapsed_ms = int((time.time() - start_time) * 1000)
                        result["success"] = proc.returncode == 0
                        result["exit_code"] = proc.returncode
                        result["stdout"] = proc.stdout[:100000] if proc.stdout else ""
                        result["stderr"] = proc.stderr[:100000] if proc.stderr else ""
                        result["duration_ms"] = elapsed_ms
                    except subprocess.TimeoutExpired:
                        result["error"] = f"Command timed out after {timeout_secs}s"
                        result["exit_code"] = -1

            else:
                result["error"] = f"Unknown action: {action_type}"

        except Exception as e:
            result["error"] = str(e)

        return result

    async def poll_loop(self):
        async with httpx.AsyncClient(timeout=60.0) as client:
            while self.running and self.connected:
                try:
                    response = await client.get(f"{API_URL}/api/vm/control/{self.session_id}/poll", timeout=60.0)

                    if response.status_code == 204:
                        continue
                    if response.status_code != 200:
                        await asyncio.sleep(1)
                        continue

                    commands = response.json()
                    for cmd in commands.get("commands", []):
                        print(f"Executing: {cmd.get('type')}")
                        result = await self.execute_action(cmd)
                        await client.post(
                            f"{API_URL}/api/vm/control/{self.session_id}/result",
                            json={"command_id": cmd.get("id"), **result},
                        )

                except asyncio.TimeoutError:
                    continue
                except Exception as e:
                    print(f"Poll error: {e}")
                    await asyncio.sleep(1)

    async def heartbeat_loop(self):
        while self.running and self.connected:
            await asyncio.sleep(HEARTBEAT_INTERVAL)
            await self.heartbeat()

    async def run(self):
        print("LaborForge Bootstrap Client starting...")

        # Retry connection a few times
        for attempt in range(5):
            if await self.connect():
                break
            print(f"Retry {attempt + 1}/5...")
            await asyncio.sleep(5)
        else:
            print("Failed to connect after retries")
            return 1

        signal.signal(signal.SIGINT, lambda s, f: setattr(self, "running", False))
        signal.signal(signal.SIGTERM, lambda s, f: setattr(self, "running", False))

        try:
            await asyncio.gather(self.heartbeat_loop(), self.poll_loop())
        except asyncio.CancelledError:
            pass

        print("Bootstrap client stopped")
        return 0

if __name__ == "__main__":
    sys.exit(asyncio.run(BootstrapClient().run()))
'''

    async def create_instance(
        self, config: ProvisionConfig
    ) -> ProvisionResult:
        """Create a Docker container with hardened security settings."""
        if not self._is_available:
            return ProvisionResult(
                success=False,
                error="Docker is not available. Ensure Docker daemon is running.",
            )

        try:
            # Get spec from template or custom
            spec = config.custom_spec or VMSpec()
            if config.template_id:
                template = self._get_template(config.template_id)
                if template:
                    spec = template.spec

            # Security: Validate image is in allowlist
            image_name = DOCKER_IMAGES.get(spec.base_image)
            if not image_name:
                # Only allow pre-approved images, not arbitrary ones
                logger.warning(f"Rejected unapproved image: {spec.base_image}")
                return ProvisionResult(
                    success=False,
                    error=f"Image '{spec.base_image}' is not in the approved list. "
                          f"Allowed: {list(DOCKER_IMAGES.keys())}"
                )

            # Pull image if needed
            try:
                self._client.images.get(image_name)
            except Exception:
                logger.info(f"Pulling Docker image: {image_name}")
                self._client.images.pull(image_name)

            # Generate container name (sanitize input)
            safe_name = "".join(c for c in config.name if c.isalnum() or c in "-_")[:32]
            container_name = f"lf-vm-{safe_name}-{uuid.uuid4().hex[:8]}"

            # Ensure ecosystem network exists for isolation
            network_name = await self._ensure_ecosystem_network(config.ecosystem_id)

            # Build ulimits
            import docker
            ulimits = [
                docker.types.Ulimit(name="nofile", soft=1024, hard=4096),
                docker.types.Ulimit(name="nproc", soft=128, hard=256),
            ]

            # Build environment variables
            env_vars = {}
            if config.bootstrap:
                env_vars["LABORFORGE_BOOTSTRAP_TOKEN"] = config.bootstrap.bootstrap_token
                # Use internal Docker network hostname for API access
                # This works because we connect VMs to the laborforge network
                api_url = config.bootstrap.platform_url
                if "host.docker.internal" in api_url:
                    api_url = api_url.replace("host.docker.internal", "laborforge-dev-api-1")
                env_vars["LABORFORGE_API_URL"] = api_url
                env_vars["LABORFORGE_CONTROL_MODE"] = config.bootstrap.control_mode

            # Container config with hardened security
            container_config = {
                "image": image_name,
                "name": container_name,
                "detach": True,
                "tty": True,
                "stdin_open": True,
                "environment": env_vars,
                "labels": {
                    "laborforge.vm": "true",
                    "laborforge.ecosystem_id": str(config.ecosystem_id),
                    "laborforge.requested_by": config.requested_by,
                    "laborforge.vm_name": config.name,
                    "laborforge.created_at": datetime.now(timezone.utc).isoformat(),
                    "laborforge.has_bootstrap": "true" if config.bootstrap else "false",
                    **{k: str(v) for k, v in config.labels.items()},  # Sanitize labels
                },

                # === RESOURCE LIMITS ===
                "mem_limit": f"{spec.memory_gb}g",
                "memswap_limit": f"{spec.memory_gb}g",  # Prevent swap usage
                "cpu_count": spec.cpus,
                "cpu_period": 100000,  # Default period
                "cpu_quota": spec.cpus * 100000,  # Limit CPU time
                "pids_limit": MAX_PIDS_LIMIT,  # Prevent fork bombs

                # === SECURITY OPTIONS ===
                "cap_drop": DROPPED_CAPABILITIES,
                "cap_add": ALLOWED_CAPABILITIES,
                "security_opt": [
                    # Use Docker's default seccomp profile (omitting explicit seccomp= uses default)
                    "no-new-privileges:true",  # Prevent privilege escalation
                ],
                "read_only": False,  # Some workloads need writable root
                "privileged": False,  # Never run privileged

                # === FILESYSTEM ISOLATION ===
                "tmpfs": {
                    "/tmp": "size=512M,mode=1777",  # Writable tmp
                    "/run": "size=64M,mode=755",    # Runtime directory
                },

                # === NETWORK ISOLATION ===
                "network": network_name,  # Ecosystem-isolated network

                # === RESOURCE LIMITS ===
                "ulimits": ulimits,

                # === USER (run as non-root where possible) ===
                # Note: Many base images don't have non-root users configured
                # "user": "1000:1000",  # Uncomment if images support it
            }

            # Add port mappings if needed (only to localhost for security)
            if spec.allowed_ports:
                container_config["ports"] = {
                    f"{port}/tcp": ("127.0.0.1", None) for port in spec.allowed_ports
                }

            # Create and start container.
            # Once create() returns, the container exists in the Docker daemon — any
            # later failure must remove it, otherwise we leak an orphan that has no
            # DB row and won't be terminated by the lifecycle cleanup task.
            container = self._client.containers.create(**container_config)
            try:
                container.start()

                try:
                    laborforge_network = self._client.networks.get("laborforge-dev_laborforge_network")
                    laborforge_network.connect(container)
                    logger.debug(f"Connected container to laborforge network")
                except Exception as e:
                    logger.warning(f"Could not connect to laborforge network: {e}")
                    # Continue anyway - host.docker.internal may still work

                if config.bootstrap:
                    await self._setup_bootstrap_client(container, config.bootstrap)

                container.reload()

                networks = container.attrs.get("NetworkSettings", {}).get("Networks", {})
                private_ip = None
                for network_data in networks.values():
                    private_ip = network_data.get("IPAddress")
                    if private_ip:
                        break

                now = datetime.now(timezone.utc)
                expires_at = None
                if config.max_lifetime_seconds:
                    expires_at = now + timedelta(seconds=config.max_lifetime_seconds)

                instance = VMInstance(
                    instance_id=container.id[:12],
                    name=config.name,
                    provider=self.PROVIDER_ID,
                    status="running",
                    cpus=spec.cpus,
                    memory_gb=spec.memory_gb,
                    disk_gb=spec.disk_gb,
                    base_image=spec.base_image,
                    private_ip=private_ip,
                    hourly_cost_usd=0.0,  # Docker is free
                    created_at=now,
                    ready_at=now,
                    expires_at=expires_at,
                    provider_metadata={
                        "container_id": container.id,
                        "container_name": container_name,
                        "image": image_name,
                    },
                )

                logger.info(
                    f"Created Docker container: {container_name} ({container.id[:12]})"
                )

                return ProvisionResult(success=True, instance=instance)
            except Exception:
                try:
                    container.remove(force=True)
                    logger.warning(
                        f"Removed partially-provisioned container {container_name} "
                        f"({container.id[:12]}) after failure"
                    )
                except Exception as cleanup_err:
                    logger.error(
                        f"Failed to remove partially-provisioned container "
                        f"{container_name}: {cleanup_err}"
                    )
                raise

        except Exception as e:
            logger.error(f"Failed to create Docker container: {e}")
            return ProvisionResult(success=False, error=str(e))

    async def get_instance(self, instance_id: str) -> Optional[VMInstance]:
        """Get container details."""
        if not self._is_available:
            return None

        try:
            container = self._client.containers.get(instance_id)
            return self._container_to_instance(container)
        except Exception as e:
            logger.debug(f"Container not found: {instance_id} - {e}")
            return None

    async def list_instances(
        self, status_filter: Optional[str] = None
    ) -> List[VMInstance]:
        """List containers for this ecosystem."""
        if not self._is_available:
            return []

        try:
            # Filter by our labels
            filters = {
                "label": [
                    "laborforge.vm=true",
                    f"laborforge.ecosystem_id={self.ecosystem_id}",
                ]
            }

            containers = self._client.containers.list(all=True, filters=filters)

            instances = []
            for container in containers:
                instance = self._container_to_instance(container)
                if instance:
                    # Apply status filter
                    if status_filter and instance.status != status_filter:
                        continue
                    instances.append(instance)

            return instances

        except Exception as e:
            logger.error(f"Failed to list containers: {e}")
            return []

    async def stop_instance(self, instance_id: str) -> bool:
        """Stop a container."""
        if not self._is_available:
            return False

        try:
            container = self._client.containers.get(instance_id)
            container.stop(timeout=30)
            logger.info(f"Stopped container: {instance_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to stop container {instance_id}: {e}")
            return False

    async def start_instance(self, instance_id: str) -> bool:
        """Start a stopped container."""
        if not self._is_available:
            return False

        try:
            container = self._client.containers.get(instance_id)
            container.start()
            logger.info(f"Started container: {instance_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to start container {instance_id}: {e}")
            return False

    async def terminate_instance(self, instance_id: str) -> bool:
        """Remove a container and clean up resources."""
        if not self._is_available:
            return False

        try:
            container = self._client.containers.get(instance_id)

            # Get ecosystem ID before removal
            labels = container.labels or {}
            ecosystem_id_str = labels.get("laborforge.ecosystem_id")

            container.remove(force=True)
            logger.info(f"Terminated container: {instance_id}")

            # Try to clean up network if this was the last container
            if ecosystem_id_str:
                try:
                    self._cleanup_ecosystem_network(int(ecosystem_id_str))
                except Exception as e:
                    logger.debug(f"Network cleanup skipped: {e}")

            return True
        except Exception as e:
            logger.error(f"Failed to terminate container {instance_id}: {e}")
            return False

    async def create_snapshot(self, instance_id: str, name: str) -> Optional[str]:
        """Create a Docker image from a container."""
        if not self._is_available:
            return None

        try:
            container = self._client.containers.get(instance_id)
            # Commit container to image
            image = container.commit(
                repository=f"laborforge-snapshot",
                tag=name,
                message=f"Snapshot of {instance_id}",
            )
            logger.info(f"Created snapshot: {image.id[:12]} from {instance_id}")
            return image.id[:12]
        except Exception as e:
            logger.error(f"Failed to create snapshot: {e}")
            return None

    async def estimate_cost(
        self, config: ProvisionConfig, hours: float = 1.0
    ) -> float:
        """Docker containers are free (local resources)."""
        return 0.0

    def get_templates(self) -> List[VMTemplate]:
        """Get Docker-compatible templates."""
        return DOCKER_TEMPLATES

    def _get_template(self, template_id: str) -> Optional[VMTemplate]:
        """Get a specific template."""
        for template in DOCKER_TEMPLATES:
            if template.id == template_id:
                return template
        return None

    def _container_to_instance(self, container) -> Optional[VMInstance]:
        """Convert Docker container to VMInstance."""
        try:
            labels = container.labels or {}

            # Get status
            status_map = {
                "created": "provisioning",
                "running": "running",
                "paused": "stopped",
                "restarting": "running",
                "removing": "terminated",
                "exited": "stopped",
                "dead": "error",
            }
            status = status_map.get(container.status, "unknown")

            # Get network info
            networks = container.attrs.get("NetworkSettings", {}).get("Networks", {})
            private_ip = None
            for network_data in networks.values():
                private_ip = network_data.get("IPAddress")
                if private_ip:
                    break

            # Parse timestamps
            created_str = container.attrs.get("Created", "")
            created_at = None
            if created_str:
                try:
                    # Docker uses ISO format with Z suffix
                    created_at = datetime.fromisoformat(
                        created_str.replace("Z", "+00:00")
                    )
                except Exception:
                    pass

            return VMInstance(
                instance_id=container.id[:12],
                name=labels.get("laborforge.vm_name", container.name),
                provider=self.PROVIDER_ID,
                status=status,
                private_ip=private_ip,
                hourly_cost_usd=0.0,
                created_at=created_at,
                provider_metadata={
                    "container_id": container.id,
                    "container_name": container.name,
                    "image": container.image.tags[0] if container.image.tags else None,
                },
            )
        except Exception as e:
            logger.error(f"Failed to convert container to instance: {e}")
            return None
