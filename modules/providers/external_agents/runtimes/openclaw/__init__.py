"""
OpenClaw External Agent Runtime

Provides integration with OpenClaw, an autonomous AI agent runtime
that supports browser automation, file system access, and code execution.

https://github.com/openclaw/openclaw
https://docs.openclaw.ai
"""

from modules.providers.external_agents.runtimes.openclaw.client import OpenClawClient
from modules.providers.external_agents.runtimes.openclaw.config import OpenClawConfigGenerator

__all__ = ["OpenClawClient", "OpenClawConfigGenerator"]
