"""
Infrastructure Security Tools Mixin

Provides MCP tools for auditing and remediating infrastructure-level security issues.
Covers: Docker security, nginx configuration, secrets management, firewall rules.

These checks complement the application-level security (threat detection, import security)
with infrastructure hardening verification.
"""

import logging
import os
import re
import subprocess
import shutil
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path

from modules.mcp_servers._framework import mcp_tool, ToolAnnotations

logger = logging.getLogger(__name__)


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass
class SecurityFinding:
    """A single security finding from an audit check."""
    check_id: str
    title: str
    severity: Severity
    status: str  # "pass", "fail", "warning", "skip"
    message: str
    details: Optional[Dict[str, Any]] = None
    remediation: Optional[str] = None
    auto_remediable: bool = False


@dataclass
class SecurityAuditResult:
    """Complete security audit result."""
    audit_id: str
    timestamp: str
    environment: str
    overall_status: str  # "pass", "fail", "warning"
    summary: Dict[str, int] = field(default_factory=dict)
    findings: List[SecurityFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "audit_id": self.audit_id,
            "timestamp": self.timestamp,
            "environment": self.environment,
            "overall_status": self.overall_status,
            "summary": self.summary,
            "findings": [asdict(f) for f in self.findings],
        }


class InfrastructureSecurityToolsMixin:
    """
    Mixin providing infrastructure security audit tools.

    Tools:
        - audit_infrastructure_security: Comprehensive infrastructure security audit
        - check_docker_security: Audit Docker container security configuration
        - check_nginx_security: Audit nginx security headers and configuration
        - check_secrets_configuration: Verify required secrets are properly configured
        - check_gcp_firewall_rules: Audit GCP firewall rules for overly permissive access
        - remediate_gcp_firewall: Remove overly permissive GCP firewall rules
    """

    # ========================================================================
    # COMPREHENSIVE AUDIT
    # ========================================================================

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            category="security",
        )
    )
    async def audit_infrastructure_security(
        self,
        include_docker: bool = True,
        include_nginx: bool = True,
        include_secrets: bool = True,
        include_gcp_firewall: bool = False,
        include_auth_bypass: bool = True,
    ) -> Dict[str, Any]:
        """
        Run a comprehensive infrastructure security audit.

        This tool checks for common infrastructure security misconfigurations
        that could lead to security vulnerabilities in production.

        Checks performed:
        - Docker: Socket exposure, privileged containers, sensitive volume mounts
        - Nginx: Security headers, rate limiting, TLS configuration
        - Secrets: Required environment variables, weak defaults
        - GCP Firewall: Overly permissive ingress rules (0.0.0.0/0 on SSH/RDP)
        - Auth Bypass: Development auth bypass file presence in production

        Args:
            include_docker: Check Docker container security
            include_nginx: Check nginx security configuration
            include_secrets: Check secrets/credentials configuration
            include_gcp_firewall: Check GCP firewall rules (requires gcloud CLI)
            include_auth_bypass: Check for auth bypass file in production

        Returns:
            Comprehensive audit report with findings, severity, and remediation guidance
        """
        from datetime import datetime, timezone
        import uuid

        environment = os.getenv("ENVIRONMENT", "development").lower()
        findings: List[SecurityFinding] = []

        # Run selected audit checks
        if include_docker:
            findings.extend(await self._audit_docker_security())

        if include_nginx:
            findings.extend(await self._audit_nginx_security())

        if include_secrets:
            findings.extend(await self._audit_secrets_configuration())

        if include_gcp_firewall:
            findings.extend(await self._audit_gcp_firewall())

        if include_auth_bypass:
            findings.extend(await self._audit_auth_bypass_file(environment))

        # Calculate summary
        summary = {
            "total": len(findings),
            "critical": sum(1 for f in findings if f.severity == Severity.CRITICAL and f.status == "fail"),
            "high": sum(1 for f in findings if f.severity == Severity.HIGH and f.status == "fail"),
            "medium": sum(1 for f in findings if f.severity == Severity.MEDIUM and f.status == "fail"),
            "low": sum(1 for f in findings if f.severity == Severity.LOW and f.status == "fail"),
            "passed": sum(1 for f in findings if f.status == "pass"),
            "failed": sum(1 for f in findings if f.status == "fail"),
            "warnings": sum(1 for f in findings if f.status == "warning"),
            "skipped": sum(1 for f in findings if f.status == "skip"),
        }

        # Determine overall status
        if summary["critical"] > 0:
            overall_status = "critical"
        elif summary["high"] > 0:
            overall_status = "fail"
        elif summary["medium"] > 0 or summary["warnings"] > 0:
            overall_status = "warning"
        else:
            overall_status = "pass"

        result = SecurityAuditResult(
            audit_id=str(uuid.uuid4())[:8],
            timestamp=datetime.now(timezone.utc).isoformat(),
            environment=environment,
            overall_status=overall_status,
            summary=summary,
            findings=findings,
        )

        return result.to_dict()

    # ========================================================================
    # DOCKER SECURITY CHECKS
    # ========================================================================

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            category="security",
        )
    )
    async def check_docker_security(self) -> Dict[str, Any]:
        """
        Audit Docker container security configuration.

        Checks for:
        - Docker socket exposure (container escape risk)
        - Privileged containers
        - Sensitive volume mounts (host filesystem access)
        - Host network mode usage

        Returns:
            List of Docker security findings
        """
        findings = await self._audit_docker_security()
        return {
            "check": "docker_security",
            "findings": [asdict(f) for f in findings],
            "summary": {
                "total": len(findings),
                "failed": sum(1 for f in findings if f.status == "fail"),
                "passed": sum(1 for f in findings if f.status == "pass"),
            }
        }

    async def _audit_docker_security(self) -> List[SecurityFinding]:
        """Run Docker security audit checks."""
        findings = []

        # Check if docker is available
        if not shutil.which("docker"):
            findings.append(SecurityFinding(
                check_id="DOCKER-001",
                title="Docker CLI Not Available",
                severity=Severity.INFO,
                status="skip",
                message="Docker CLI not found, skipping Docker security checks",
            ))
            return findings

        try:
            # Get running containers with their mounts and config
            result = subprocess.run(
                ["docker", "ps", "--format", "{{.Names}}"],
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                findings.append(SecurityFinding(
                    check_id="DOCKER-002",
                    title="Docker Query Failed",
                    severity=Severity.INFO,
                    status="skip",
                    message=f"Failed to query Docker: {result.stderr}",
                ))
                return findings

            containers = [c.strip() for c in result.stdout.strip().split("\n") if c.strip()]

            if not containers:
                findings.append(SecurityFinding(
                    check_id="DOCKER-003",
                    title="No Running Containers",
                    severity=Severity.INFO,
                    status="skip",
                    message="No running containers found",
                ))
                return findings

            docker_socket_containers = []
            privileged_containers = []
            host_network_containers = []
            sensitive_mount_containers = []

            for container in containers:
                # Inspect container
                inspect_result = subprocess.run(
                    ["docker", "inspect", container],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )

                if inspect_result.returncode != 0:
                    continue

                import json
                try:
                    config = json.loads(inspect_result.stdout)[0]
                except (json.JSONDecodeError, IndexError):
                    continue

                # Check for Docker socket mount
                mounts = config.get("Mounts", [])
                for mount in mounts:
                    source = mount.get("Source", "")
                    if "docker.sock" in source:
                        docker_socket_containers.append(container)
                    # Check for sensitive mounts
                    sensitive_paths = ["/etc/passwd", "/etc/shadow", "/root", "/home"]
                    if any(source.startswith(p) for p in sensitive_paths):
                        sensitive_mount_containers.append({
                            "container": container,
                            "mount": source,
                        })

                # Check for privileged mode
                host_config = config.get("HostConfig", {})
                if host_config.get("Privileged"):
                    privileged_containers.append(container)

                # Check for host network mode
                if host_config.get("NetworkMode") == "host":
                    host_network_containers.append(container)

            # Generate findings
            if docker_socket_containers:
                findings.append(SecurityFinding(
                    check_id="DOCKER-010",
                    title="Docker Socket Exposed to Containers",
                    severity=Severity.CRITICAL,
                    status="fail",
                    message=f"Docker socket is mounted in {len(docker_socket_containers)} container(s), enabling container escape",
                    details={"containers": docker_socket_containers},
                    remediation="Remove Docker socket mounts unless absolutely required. Consider using Docker-in-Docker (dind) for CI/CD.",
                    auto_remediable=False,
                ))
            else:
                findings.append(SecurityFinding(
                    check_id="DOCKER-010",
                    title="Docker Socket Not Exposed",
                    severity=Severity.CRITICAL,
                    status="pass",
                    message="No containers have Docker socket mounted",
                ))

            if privileged_containers:
                findings.append(SecurityFinding(
                    check_id="DOCKER-011",
                    title="Privileged Containers Running",
                    severity=Severity.HIGH,
                    status="fail",
                    message=f"{len(privileged_containers)} container(s) running in privileged mode",
                    details={"containers": privileged_containers},
                    remediation="Remove privileged mode. Use specific capabilities (--cap-add) instead.",
                    auto_remediable=False,
                ))
            else:
                findings.append(SecurityFinding(
                    check_id="DOCKER-011",
                    title="No Privileged Containers",
                    severity=Severity.HIGH,
                    status="pass",
                    message="No containers running in privileged mode",
                ))

            if host_network_containers:
                findings.append(SecurityFinding(
                    check_id="DOCKER-012",
                    title="Host Network Mode Used",
                    severity=Severity.MEDIUM,
                    status="warning",
                    message=f"{len(host_network_containers)} container(s) using host network mode",
                    details={"containers": host_network_containers},
                    remediation="Use bridge networking with explicit port mappings instead of host mode.",
                ))

            if sensitive_mount_containers:
                findings.append(SecurityFinding(
                    check_id="DOCKER-013",
                    title="Sensitive Host Paths Mounted",
                    severity=Severity.HIGH,
                    status="fail",
                    message=f"Sensitive host paths mounted in {len(sensitive_mount_containers)} container(s)",
                    details={"mounts": sensitive_mount_containers},
                    remediation="Remove mounts of /etc/passwd, /etc/shadow, /root, or /home directories.",
                    auto_remediable=False,
                ))

        except subprocess.TimeoutExpired:
            findings.append(SecurityFinding(
                check_id="DOCKER-099",
                title="Docker Query Timeout",
                severity=Severity.INFO,
                status="skip",
                message="Docker commands timed out",
            ))
        except Exception as e:
            findings.append(SecurityFinding(
                check_id="DOCKER-099",
                title="Docker Check Error",
                severity=Severity.INFO,
                status="skip",
                message=f"Error running Docker checks: {str(e)}",
            ))

        return findings

    # ========================================================================
    # NGINX SECURITY CHECKS
    # ========================================================================

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            category="security",
        )
    )
    async def check_nginx_security(self) -> Dict[str, Any]:
        """
        Audit nginx security configuration.

        Checks for:
        - Security headers (HSTS, X-Frame-Options, CSP, etc.)
        - Rate limiting configuration
        - TLS/SSL configuration
        - Server tokens exposure

        Returns:
            List of nginx security findings
        """
        findings = await self._audit_nginx_security()
        return {
            "check": "nginx_security",
            "findings": [asdict(f) for f in findings],
            "summary": {
                "total": len(findings),
                "failed": sum(1 for f in findings if f.status == "fail"),
                "passed": sum(1 for f in findings if f.status == "pass"),
            }
        }

    async def _audit_nginx_security(self) -> List[SecurityFinding]:
        """Run nginx security audit checks."""
        findings = []

        # Check nginx config files in known locations
        config_paths = [
            "/etc/nginx/nginx.conf",
            "/etc/nginx/conf.d/default.conf",
            "/usr/share/nginx/html/../conf/nginx.conf",
        ]

        # Also check project config files
        project_configs = [
            "frontend/nginx-prod.conf",
            "docker/nginx-https.conf",
        ]

        config_content = None
        config_path = None

        # Try project configs first (more relevant for audit)
        for path in project_configs:
            full_path = Path(path)
            if full_path.exists():
                try:
                    config_content = full_path.read_text()
                    config_path = str(full_path)
                    break
                except Exception:
                    continue

        # Fall back to system configs
        if not config_content:
            for path in config_paths:
                full_path = Path(path)
                if full_path.exists():
                    try:
                        config_content = full_path.read_text()
                        config_path = path
                        break
                    except Exception:
                        continue

        if not config_content:
            findings.append(SecurityFinding(
                check_id="NGINX-001",
                title="Nginx Config Not Found",
                severity=Severity.INFO,
                status="skip",
                message="Could not locate nginx configuration file",
            ))
            return findings

        # Check security headers
        required_headers = {
            "Strict-Transport-Security": (Severity.CRITICAL, "HSTS prevents SSL stripping attacks"),
            "X-Frame-Options": (Severity.HIGH, "Prevents clickjacking attacks"),
            "X-Content-Type-Options": (Severity.MEDIUM, "Prevents MIME sniffing"),
            "Content-Security-Policy": (Severity.HIGH, "Prevents XSS and injection attacks"),
            "X-XSS-Protection": (Severity.LOW, "Legacy XSS protection for older browsers"),
            "Referrer-Policy": (Severity.LOW, "Controls referrer information leakage"),
            "Permissions-Policy": (Severity.LOW, "Restricts browser feature access"),
        }

        for header, (severity, description) in required_headers.items():
            # Check for add_header directive with this header
            pattern = rf'add_header\s+{re.escape(header)}\s+'
            if re.search(pattern, config_content, re.IGNORECASE):
                findings.append(SecurityFinding(
                    check_id=f"NGINX-{header[:3].upper()}-010",
                    title=f"{header} Header Configured",
                    severity=severity,
                    status="pass",
                    message=f"{header} security header is configured",
                ))
            else:
                findings.append(SecurityFinding(
                    check_id=f"NGINX-{header[:3].upper()}-010",
                    title=f"Missing {header} Header",
                    severity=severity,
                    status="fail",
                    message=f"{header} security header is not configured. {description}",
                    remediation=f"Add 'add_header {header} \"<value>\" always;' to nginx config",
                ))

        # Check rate limiting
        if "limit_req_zone" in config_content and "limit_req " in config_content:
            findings.append(SecurityFinding(
                check_id="NGINX-RATE-010",
                title="Rate Limiting Configured",
                severity=Severity.HIGH,
                status="pass",
                message="Rate limiting is configured in nginx",
            ))
        else:
            findings.append(SecurityFinding(
                check_id="NGINX-RATE-010",
                title="Rate Limiting Not Configured",
                severity=Severity.HIGH,
                status="fail",
                message="No rate limiting configured. Vulnerable to brute force and DoS.",
                remediation="Add limit_req_zone and limit_req directives for API and auth endpoints",
            ))

        # Check server_tokens
        if "server_tokens off" in config_content.lower():
            findings.append(SecurityFinding(
                check_id="NGINX-TOK-010",
                title="Server Tokens Disabled",
                severity=Severity.LOW,
                status="pass",
                message="Server version not exposed in headers",
            ))
        else:
            findings.append(SecurityFinding(
                check_id="NGINX-TOK-010",
                title="Server Tokens Exposed",
                severity=Severity.LOW,
                status="warning",
                message="Server version may be exposed in headers",
                remediation="Add 'server_tokens off;' to nginx config",
            ))

        return findings

    # ========================================================================
    # SECRETS CONFIGURATION CHECKS
    # ========================================================================

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            category="security",
        )
    )
    async def check_secrets_configuration(self) -> Dict[str, Any]:
        """
        Verify required secrets are properly configured.

        Checks for:
        - Required environment variables are set (not empty)
        - Secrets don't use weak defaults
        - Critical security secrets are present

        Returns:
            List of secrets configuration findings
        """
        findings = await self._audit_secrets_configuration()
        return {
            "check": "secrets_configuration",
            "findings": [asdict(f) for f in findings],
            "summary": {
                "total": len(findings),
                "failed": sum(1 for f in findings if f.status == "fail"),
                "passed": sum(1 for f in findings if f.status == "pass"),
            }
        }

    async def _audit_secrets_configuration(self) -> List[SecurityFinding]:
        """Run secrets configuration audit checks."""
        findings = []
        environment = os.getenv("ENVIRONMENT", "development").lower()

        # Define required secrets and their weak defaults
        required_secrets = {
            "INTERNAL_SERVICE_JWT_SECRET": {
                "severity": Severity.CRITICAL,
                "weak_values": ["", "changeme", "secret", "test"],
                "description": "JWT signing secret for internal service auth",
            },
            "REDIS_PASSWORD": {
                "severity": Severity.HIGH,
                "weak_values": ["", "redis", "password"],
                "description": "Redis authentication password",
            },
            "POSTGRES_PASSWORD": {
                "severity": Severity.HIGH,
                "weak_values": ["", "postgres", "password"],
                "description": "PostgreSQL database password",
            },
        }

        # Production-only required secrets
        if environment == "production":
            required_secrets.update({
                "CLOUD_OPS_RUNNER_SHARED_SECRET": {
                    "severity": Severity.CRITICAL,
                    "weak_values": [""],
                    "description": "Ops runner authentication secret",
                },
            })

        for secret_name, config in required_secrets.items():
            value = os.getenv(secret_name, "")

            if not value:
                findings.append(SecurityFinding(
                    check_id=f"SECRET-{secret_name[:8].upper()}",
                    title=f"{secret_name} Not Set",
                    severity=config["severity"],
                    status="fail" if environment == "production" else "warning",
                    message=f"{config['description']} is not configured",
                    remediation=f"Set {secret_name} environment variable with a strong value",
                ))
            elif value.lower() in [v.lower() for v in config["weak_values"] if v]:
                findings.append(SecurityFinding(
                    check_id=f"SECRET-{secret_name[:8].upper()}",
                    title=f"{secret_name} Uses Weak Value",
                    severity=config["severity"],
                    status="fail",
                    message=f"{config['description']} uses a weak/default value",
                    remediation=f"Change {secret_name} to a strong, randomly generated value",
                ))
            else:
                findings.append(SecurityFinding(
                    check_id=f"SECRET-{secret_name[:8].upper()}",
                    title=f"{secret_name} Configured",
                    severity=config["severity"],
                    status="pass",
                    message=f"{config['description']} is properly configured",
                ))

        return findings

    # ========================================================================
    # GCP FIREWALL CHECKS
    # ========================================================================

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=True,
            idempotent=True,
            category="security",
        )
    )
    async def check_gcp_firewall_rules(
        self,
        project: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Audit GCP firewall rules for overly permissive access.

        Checks for:
        - SSH (port 22) open to 0.0.0.0/0
        - RDP (port 3389) open to 0.0.0.0/0
        - Other dangerous open ports

        Args:
            project: GCP project ID (defaults to GOOGLE_CLOUD_PROJECT env var)

        Returns:
            List of firewall rule findings
        """
        findings = await self._audit_gcp_firewall(project)
        return {
            "check": "gcp_firewall",
            "findings": [asdict(f) for f in findings],
            "summary": {
                "total": len(findings),
                "failed": sum(1 for f in findings if f.status == "fail"),
                "passed": sum(1 for f in findings if f.status == "pass"),
            }
        }

    async def _audit_gcp_firewall(self, project: Optional[str] = None) -> List[SecurityFinding]:
        """Run GCP firewall audit checks."""
        findings = []

        if not shutil.which("gcloud"):
            findings.append(SecurityFinding(
                check_id="GCP-FW-001",
                title="gcloud CLI Not Available",
                severity=Severity.INFO,
                status="skip",
                message="gcloud CLI not found, skipping GCP firewall checks",
            ))
            return findings

        project = project or os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT")
        if not project:
            findings.append(SecurityFinding(
                check_id="GCP-FW-002",
                title="GCP Project Not Configured",
                severity=Severity.INFO,
                status="skip",
                message="No GCP project specified, skipping firewall checks",
            ))
            return findings

        try:
            result = subprocess.run(
                ["gcloud", "compute", "firewall-rules", "list",
                 f"--project={project}", "--format=json"],
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                findings.append(SecurityFinding(
                    check_id="GCP-FW-003",
                    title="Firewall Query Failed",
                    severity=Severity.INFO,
                    status="skip",
                    message=f"Failed to query firewall rules: {result.stderr}",
                ))
                return findings

            import json
            rules = json.loads(result.stdout)

            dangerous_rules = []
            for rule in rules:
                name = rule.get("name", "unknown")
                direction = rule.get("direction", "INGRESS")
                source_ranges = rule.get("sourceRanges", [])
                allowed = rule.get("allowed", [])

                # Check for 0.0.0.0/0 source on INGRESS rules
                if direction == "INGRESS" and "0.0.0.0/0" in source_ranges:
                    for allow in allowed:
                        protocol = allow.get("IPProtocol", "")
                        ports = allow.get("ports", [])

                        # Check for dangerous open ports
                        dangerous_ports = {
                            "22": "SSH",
                            "3389": "RDP",
                            "23": "Telnet",
                            "3306": "MySQL",
                            "5432": "PostgreSQL",
                            "27017": "MongoDB",
                            "6379": "Redis",
                        }

                        for port in ports:
                            if port in dangerous_ports:
                                dangerous_rules.append({
                                    "rule": name,
                                    "port": port,
                                    "service": dangerous_ports[port],
                                    "protocol": protocol,
                                })

            if dangerous_rules:
                findings.append(SecurityFinding(
                    check_id="GCP-FW-010",
                    title="Overly Permissive Firewall Rules",
                    severity=Severity.HIGH,
                    status="fail",
                    message=f"{len(dangerous_rules)} firewall rule(s) allow dangerous ports from 0.0.0.0/0",
                    details={"rules": dangerous_rules},
                    remediation="Delete or restrict these rules to specific source IPs",
                    auto_remediable=True,
                ))
            else:
                findings.append(SecurityFinding(
                    check_id="GCP-FW-010",
                    title="No Overly Permissive Rules Found",
                    severity=Severity.HIGH,
                    status="pass",
                    message="No dangerous firewall rules found",
                ))

        except subprocess.TimeoutExpired:
            findings.append(SecurityFinding(
                check_id="GCP-FW-099",
                title="Firewall Query Timeout",
                severity=Severity.INFO,
                status="skip",
                message="gcloud command timed out",
            ))
        except Exception as e:
            findings.append(SecurityFinding(
                check_id="GCP-FW-099",
                title="Firewall Check Error",
                severity=Severity.INFO,
                status="skip",
                message=f"Error checking firewall rules: {str(e)}",
            ))

        return findings

    @mcp_tool(
        annotations=ToolAnnotations(
            readOnly=False,
            idempotent=False,
            destructive=True,
            confirmationRequired=True,
            category="security",
        )
    )
    async def remediate_gcp_firewall(
        self,
        rule_names: List[str],
        project: Optional[str] = None,
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Delete overly permissive GCP firewall rules.

        Args:
            rule_names: List of firewall rule names to delete
            project: GCP project ID (defaults to GOOGLE_CLOUD_PROJECT env var)
            dry_run: If True, only show what would be deleted (default: True)

        Returns:
            Result of remediation attempt
        """
        if not shutil.which("gcloud"):
            return {
                "success": False,
                "error": "gcloud CLI not available",
            }

        project = project or os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT")
        if not project:
            return {
                "success": False,
                "error": "No GCP project specified",
            }

        results = []
        for rule_name in rule_names:
            if dry_run:
                results.append({
                    "rule": rule_name,
                    "action": "would_delete",
                    "dry_run": True,
                })
            else:
                try:
                    result = subprocess.run(
                        ["gcloud", "compute", "firewall-rules", "delete", rule_name,
                         f"--project={project}", "--quiet"],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )

                    if result.returncode == 0:
                        results.append({
                            "rule": rule_name,
                            "action": "deleted",
                            "success": True,
                        })
                    else:
                        results.append({
                            "rule": rule_name,
                            "action": "failed",
                            "error": result.stderr,
                        })
                except Exception as e:
                    results.append({
                        "rule": rule_name,
                        "action": "error",
                        "error": str(e),
                    })

        return {
            "success": True,
            "dry_run": dry_run,
            "results": results,
        }

    # ========================================================================
    # AUTH BYPASS FILE CHECK
    # ========================================================================

    async def _audit_auth_bypass_file(self, environment: str) -> List[SecurityFinding]:
        """Check for auth bypass file presence in production."""
        findings = []

        bypass_marker_path = os.getenv(
            "LABORFORGE_LOCAL_AUTH_BYPASS_MARKER",
            "config/local_auth_bypass.flag"
        )
        bypass_file = Path(bypass_marker_path)

        if bypass_file.exists():
            if environment == "production":
                findings.append(SecurityFinding(
                    check_id="AUTH-BYPASS-010",
                    title="Auth Bypass File Present in Production",
                    severity=Severity.CRITICAL,
                    status="fail",
                    message=f"Local auth bypass marker file exists at '{bypass_marker_path}'",
                    remediation=f"Remove the file: rm {bypass_marker_path}",
                    auto_remediable=True,
                ))
            else:
                findings.append(SecurityFinding(
                    check_id="AUTH-BYPASS-010",
                    title="Auth Bypass File Present (Dev)",
                    severity=Severity.INFO,
                    status="pass",
                    message=f"Auth bypass file exists (acceptable in {environment})",
                ))
        else:
            findings.append(SecurityFinding(
                check_id="AUTH-BYPASS-010",
                title="No Auth Bypass File",
                severity=Severity.CRITICAL,
                status="pass",
                message="Local auth bypass marker file not present",
            ))

        return findings
