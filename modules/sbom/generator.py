"""
CycloneDX 1.6 SBOM Generator for LaborForge Ecosystems

Generates a machine-readable bill of materials from the live database state.
No external libraries — CycloneDX JSON is emitted directly.

Usage:
    from modules.sbom.generator import generate_ecosystem_sbom
    sbom = generate_ecosystem_sbom(db, ecosystem_id=1)
    # sbom is a CycloneDX 1.6 JSON-serializable dict
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SBOM_GENERATOR_VERSION = "1.0.0"


# =========================================================================
# PUBLIC API
# =========================================================================


def generate_ecosystem_sbom(
    db: Session,
    ecosystem_id: int,
    *,
    include_tools: bool = True,
    redact: bool = False,
) -> Dict[str, Any]:
    """Generate a CycloneDX 1.6 SBOM for a single ecosystem.

    Args:
        db: Database session.
        ecosystem_id: Target ecosystem.
        include_tools: Include per-MCP-server discovered tools (can be large).
        redact: Strip persona, instructions, system_prompt content.

    Returns:
        CycloneDX 1.6 JSON-serializable dict.
    """
    from modules.models import (
        Agent,
        AgentJobAssignment,
        DegradationState,
        Ecosystem,
        JobInstall,
        JobRelease,
        JobTemplate,
        LangGraphWorkflow,
        MCPDiscoveredTool,
        MCPServerDefinition,
        MCPServerInstance,
        Skill,
    )

    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not eco:
        raise ValueError(f"Ecosystem {ecosystem_id} not found")

    components: List[Dict[str, Any]] = []
    services: List[Dict[str, Any]] = []
    dependencies: List[Dict[str, Any]] = []
    vulnerabilities: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Agents
    # ------------------------------------------------------------------
    agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
    for agent in agents:
        ref = f"agent:{agent.slug}"
        comp = _agent_component(agent, redact=redact)
        components.append(comp)

        # Dependencies: agent → skills (via job assignments + direct tools)
        agent_deps = []

        # Job assignments
        assignments = (
            db.query(AgentJobAssignment)
            .filter(AgentJobAssignment.agent_id == agent.id)
            .all()
        )
        for asgn in assignments:
            install = db.query(JobInstall).filter(JobInstall.id == asgn.job_install_id).first()
            if install:
                # JobInstall → JobRelease → JobTemplate
                release = db.query(JobRelease).filter(JobRelease.id == install.release_id).first() if install.release_id else None
                tmpl = db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first() if release else None
                if tmpl:
                    agent_deps.append(f"job:{tmpl.slug}")

        if agent_deps:
            dependencies.append({"ref": ref, "dependsOn": agent_deps})

        # Vulnerabilities for disabled agents
        if not agent.enabled:
            vulnerabilities.append(
                _vulnerability(
                    ref=ref,
                    vuln_id=f"LF-DEGRADED-{agent.slug}",
                    description=f"Agent '{agent.name}' is disabled — check DegradationState for cause",
                    severity="medium",
                    source="laborforge:degradation-system",
                )
            )

    # ------------------------------------------------------------------
    # Skills
    # ------------------------------------------------------------------
    skills = db.query(Skill).filter(Skill.ecosystem_id == ecosystem_id).all()
    for skill in skills:
        components.append(_skill_component(skill, redact=redact))

    # ------------------------------------------------------------------
    # Workflows
    # ------------------------------------------------------------------
    workflows = (
        db.query(LangGraphWorkflow)
        .filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)
        .all()
    )
    for wf in workflows:
        components.append(_workflow_component(wf))

    # ------------------------------------------------------------------
    # Jobs (installed in this ecosystem)
    # ------------------------------------------------------------------
    job_installs = (
        db.query(JobInstall)
        .filter(JobInstall.ecosystem_id == ecosystem_id)
        .all()
    )
    for ji in job_installs:
        release = db.query(JobRelease).filter(JobRelease.id == ji.release_id).first() if ji.release_id else None
        tmpl = db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first() if release else None
        if tmpl:
            components.append(_job_component(tmpl, ji))

    # ------------------------------------------------------------------
    # MCP Servers (ecosystem-scoped + system-wide)
    # ------------------------------------------------------------------
    mcp_instances = (
        db.query(MCPServerInstance)
        .filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id)
            | (MCPServerInstance.ecosystem_id.is_(None))
        )
        .all()
    )
    for inst in mcp_instances:
        defn = (
            db.query(MCPServerDefinition)
            .filter(MCPServerDefinition.id == inst.definition_id)
            .first()
        )
        tools = []
        if include_tools:
            tools = (
                db.query(MCPDiscoveredTool)
                .filter(MCPDiscoveredTool.server_instance_id == inst.id)
                .all()
            )
        services.append(_mcp_service(defn, inst, tools))

    # ------------------------------------------------------------------
    # Degradation states → vulnerabilities
    # ------------------------------------------------------------------
    try:
        degs = (
            db.query(DegradationState)
            .filter(
                DegradationState.ecosystem_id == ecosystem_id,
                DegradationState.is_degraded == True,
            )
            .all()
        )
        for deg in degs:
            entity_ref = f"{deg.entity_type}:{deg.entity_id}"
            vulnerabilities.append(
                _vulnerability(
                    ref=entity_ref,
                    vuln_id=f"LF-DEG-{deg.id}",
                    description=str(deg.primary_reason or "Degraded entity"),
                    severity="high" if deg.status == "critical" else "medium",
                    source="laborforge:degradation-system",
                )
            )
    except Exception as e:
        logger.debug(f"Could not query degradation states: {e}")

    # ------------------------------------------------------------------
    # Assemble CycloneDX 1.6
    # ------------------------------------------------------------------
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": "laborforge-sbom-generator",
                        "version": SBOM_GENERATOR_VERSION,
                    }
                ]
            },
            "component": {
                "type": "application",
                "bom-ref": f"ecosystem:{eco.slug}",
                "name": eco.name,
                "version": "1.0.0",
                "description": (eco.description or "")[:500] if not redact else "[redacted]",
                "properties": [
                    {"name": "laborforge:ecosystem_slug", "value": eco.slug},
                    {"name": "laborforge:ecosystem_id", "value": str(eco.id)},
                    {"name": "laborforge:is_active", "value": str(eco.is_active)},
                ],
            },
        },
        "components": components,
        "services": services,
        "dependencies": dependencies,
        "vulnerabilities": vulnerabilities,
    }

    return sbom


def generate_sbom_summary(
    db: Session,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Generate a concise summary of an ecosystem's SBOM without the full payload.

    Returns component counts, vulnerability counts, signature coverage, and
    dependency graph stats — suitable for agent check-in reports.
    """
    sbom = generate_ecosystem_sbom(db, ecosystem_id, include_tools=False, redact=True)

    components = sbom.get("components", [])
    services = sbom.get("services", [])
    vulnerabilities = sbom.get("vulnerabilities", [])
    dependencies = sbom.get("dependencies", [])

    # Count by type
    type_counts: Dict[str, int] = {}
    signed_count = 0
    unsigned_count = 0
    for comp in components:
        ctype = comp.get("type", "unknown")
        type_counts[ctype] = type_counts.get(ctype, 0) + 1
        props = {p["name"]: p["value"] for p in comp.get("properties", [])}
        sig = props.get("laborforge:signature_status", "unknown")
        if sig == "signed":
            signed_count += 1
        elif sig == "unsigned":
            unsigned_count += 1

    total_components = len(components)
    signature_coverage = (
        round(signed_count / total_components * 100, 1)
        if total_components > 0
        else 0.0
    )

    return {
        "ecosystem_id": ecosystem_id,
        "ecosystem_slug": sbom["metadata"]["component"]["properties"][0]["value"],
        "generated_at": sbom["metadata"]["timestamp"],
        "component_counts": type_counts,
        "total_components": total_components,
        "total_services": len(services),
        "total_dependencies": sum(len(d.get("dependsOn", [])) for d in dependencies),
        "total_vulnerabilities": len(vulnerabilities),
        "vulnerability_severities": _count_severities(vulnerabilities),
        "signature_coverage_pct": signature_coverage,
        "signed_components": signed_count,
        "unsigned_components": unsigned_count,
        "sbom_format": "CycloneDX",
        "sbom_spec_version": "1.6",
    }


# =========================================================================
# COMPONENT BUILDERS
# =========================================================================


def _agent_component(agent, *, redact: bool = False) -> Dict[str, Any]:
    props = [
        {"name": "laborforge:type", "value": "agent"},
        {"name": "laborforge:ecosystem_id", "value": str(agent.ecosystem_id)},
        {"name": "laborforge:enabled", "value": str(agent.enabled)},
        {"name": "laborforge:is_platform_agent", "value": str(agent.is_platform_agent)},
        {"name": "laborforge:provider", "value": agent.provider or "inherited"},
        {"name": "laborforge:model", "value": agent.model or "inherited"},
        {"name": "laborforge:signature_status", "value": "signed"},  # bundled agents are signed at seed
    ]
    if agent.capabilities:
        props.append({"name": "laborforge:capabilities", "value": ",".join(agent.capabilities[:20])})

    comp = {
        "type": "application",
        "bom-ref": f"agent:{agent.slug}",
        "name": agent.name,
        "version": "1.0.0",
        "description": (agent.public_description or agent.persona or "")[:300] if not redact else "[redacted]",
        "properties": props,
    }
    return comp


def _skill_component(skill, *, redact: bool = False) -> Dict[str, Any]:
    props = [
        {"name": "laborforge:type", "value": "skill"},
        {"name": "laborforge:category", "value": skill.category or "general"},
        {"name": "laborforge:is_active", "value": str(getattr(skill, "is_active", True))},
        {"name": "laborforge:signature_status", "value": "signed" if not getattr(skill, "source_registry", None) else "external"},
    ]
    if getattr(skill, "source_registry", None):
        props.append({"name": "laborforge:source_registry", "value": skill.source_registry})
        props.append({"name": "laborforge:source_version", "value": getattr(skill, "source_version", "") or ""})
    if getattr(skill, "required_tools", None):
        props.append({"name": "laborforge:required_tools", "value": ",".join(skill.required_tools[:10])})

    return {
        "type": "library",
        "bom-ref": f"skill:{skill.slug}",
        "name": skill.name or skill.slug,
        "version": getattr(skill, "version", "1.0.0") or "1.0.0",
        "description": (skill.description or "")[:200] if not redact else "[redacted]",
        "properties": props,
    }


def _workflow_component(wf) -> Dict[str, Any]:
    props = [
        {"name": "laborforge:type", "value": "workflow"},
        {"name": "laborforge:is_active", "value": str(getattr(wf, "is_active", True))},
        {"name": "laborforge:is_public", "value": str(getattr(wf, "is_public", False))},
        {"name": "laborforge:signature_status", "value": "signed"},
    ]
    if getattr(wf, "schedule_cron", None):
        props.append({"name": "laborforge:schedule_cron", "value": wf.schedule_cron})

    return {
        "type": "framework",
        "bom-ref": f"workflow:{wf.slug}",
        "name": wf.name or wf.slug,
        "version": getattr(wf, "version", "1.0.0") or "1.0.0",
        "description": (getattr(wf, "description", "") or "")[:200],
        "properties": props,
    }


def _job_component(tmpl, install) -> Dict[str, Any]:
    props = [
        {"name": "laborforge:type", "value": "job"},
        {"name": "laborforge:category", "value": getattr(tmpl, "category", "") or ""},
        {"name": "laborforge:install_status", "value": getattr(install, "status", "active") or "active"},
        {"name": "laborforge:signature_status", "value": "signed"},
    ]
    mcp_reqs = getattr(tmpl, "mcp_requirements", None) or []
    if mcp_reqs:
        if isinstance(mcp_reqs, dict):
            names = list(mcp_reqs.keys())[:10]
        elif isinstance(mcp_reqs, (list, tuple)):
            names = [r.get("server_name", "") if isinstance(r, dict) else str(r) for r in list(mcp_reqs)[:10]]
        else:
            names = [str(mcp_reqs)]
        props.append({"name": "laborforge:required_mcp_servers", "value": ",".join(names)})

    return {
        "type": "library",
        "bom-ref": f"job:{tmpl.slug}",
        "name": tmpl.display_name or tmpl.slug,
        "version": "1.0.0",
        "description": (getattr(tmpl, "description", "") or "")[:200],
        "properties": props,
    }


def _mcp_service(defn, inst, tools) -> Dict[str, Any]:
    svc: Dict[str, Any] = {
        "bom-ref": f"mcp:{defn.name if defn else inst.id}",
        "name": defn.display_name if defn else f"mcp-instance-{inst.id}",
        "description": (defn.description or "")[:200] if defn else "",
        "properties": [
            {"name": "laborforge:type", "value": "mcp_server"},
            {"name": "laborforge:transport", "value": getattr(defn, "transport_type", "http") or "http"},
            {"name": "laborforge:scope", "value": "system" if inst.ecosystem_id is None else "ecosystem"},
            {"name": "laborforge:status", "value": getattr(inst, "status", "unknown") or "unknown"},
            {"name": "laborforge:enabled", "value": str(getattr(inst, "enabled", True))},
            {"name": "laborforge:is_official", "value": str(getattr(defn, "is_official", False))},
            {"name": "laborforge:tool_count", "value": str(len(tools))},
        ],
    }

    if tools:
        svc["data"] = {
            "flows": [
                {"name": t.tool_name, "description": (t.description or "")[:100]}
                for t in tools[:50]  # Cap at 50 tools per server for payload size
            ]
        }

    return svc


def _vulnerability(
    ref: str,
    vuln_id: str,
    description: str,
    severity: str = "medium",
    source: str = "laborforge:platform",
) -> Dict[str, Any]:
    return {
        "id": vuln_id,
        "source": {"name": source},
        "description": description[:500],
        "affects": [{"ref": ref}],
        "ratings": [
            {
                "severity": severity,
                "method": "other",
                "source": {"name": source},
            }
        ],
    }


def _count_severities(vulns: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for v in vulns:
        for rating in v.get("ratings", []):
            sev = rating.get("severity", "unknown")
            counts[sev] = counts.get(sev, 0) + 1
    return counts
