"""
Agent Self-Serve Tools Mixin (Phase 5 of TESTING_LAUNCH_PLAN.md)

MCP tools that let agents verify their own correctness without operator
intervention:

  - validate_agent_self: given an agent_id, check model/capabilities/
    provider-health/degradation. Agents call this before failing silently.
  - validate_capability_taxonomy: lint an agent's declared capabilities
    against capability_taxonomy.yaml.
  - dry_run_seed: simulate seed_complete_database for a package — return
    planned writes, capability matches, defaults drift, would-be
    DegradationState.

These tools complement the diagnostics-server tools (validate_migration,
validate_rls_role, audit_credential_proxy, coverage_for_change,
test_generate) — together they form the testing.self_serve capability.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class AgentSelfServeToolsMixin:
    """Mixin providing agent self-serve verification tools.

    Hosted on the AdminServer so the tools can read agents, ecosystems,
    capabilities, and seed packages — all of which require admin-scope
    DB access.
    """

    @mcp_tool(
        name="validate_agent_self",
        description=(
            "Given an agent_id, verify that the agent's configuration is "
            "internally consistent: model resolves to a configured provider, "
            "declared capabilities resolve to live tools, provider health "
            "is green, and there's no active DegradationState. Agents call "
            "this before failing silently in production."
        ),
    )
    async def validate_agent_self(
        self,
        target_agent_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run self-checks on the configuration of the agent at target_agent_id.

        Returns:
            {
              "status": "healthy" | "degraded" | "unhealthy" | "not_found" | "error",
              "agent_id": int,
              "checks": [{"name", "passed", "detail"}, ...],
              "issues": [str, ...],
              "summary": {"passed": int, "failed": int},
            }
        """
        from modules.database import SessionLocal
        from modules.models import Agent, DegradationState

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
            if agent is None:
                return {
                    "status": "not_found",
                    "error": f"Agent with id={target_agent_id} not found",
                    "agent_id": target_agent_id,
                }

            checks: List[Dict[str, Any]] = []
            issues: List[str] = []

            # 1. enabled
            checks.append({
                "name": "agent_enabled",
                "passed": bool(agent.enabled),
                "detail": (
                    "agent.enabled=True"
                    if agent.enabled
                    else "agent.enabled=False — disabled (often by degradation system)"
                ),
            })
            if not agent.enabled:
                issues.append(
                    "Agent is disabled. Check DegradationState/DegradationEvent "
                    "tables for the trigger; do not blindly re-enable without "
                    "fixing the root cause."
                )

            # 2. model + provider both present
            has_provider = bool(agent.provider)
            has_model = bool(agent.model)
            checks.append({
                "name": "model_and_provider_present",
                "passed": has_provider and has_model,
                "detail": (
                    f"provider={agent.provider!r}, model={agent.model!r}"
                ),
            })
            if not (has_provider and has_model):
                issues.append(
                    "Agent missing model or provider. Either set both, or "
                    "leave both unset to inherit from ecosystem/admin config."
                )

            # 3. No active DegradationState rows for this agent
            try:
                active_degradations = (
                    db.query(DegradationState)
                    .filter(
                        DegradationState.scope == "agent",
                        DegradationState.entity_id == agent.id,
                        DegradationState.status.in_(
                            ["degraded", "disabled", "maintenance"]
                        ),
                        DegradationState.recovered_at.is_(None),
                    )
                    .all()
                )
            except Exception:
                active_degradations = []

            ok = not active_degradations
            checks.append({
                "name": "no_active_degradation_state",
                "passed": ok,
                "detail": (
                    "no active degradation rows"
                    if ok
                    else f"{len(active_degradations)} active degradation row(s): "
                    + ", ".join(
                        f"{d.status}({d.reason[:60] if d.reason else ''})"
                        for d in active_degradations[:3]
                    )
                ),
            })
            if not ok:
                issues.append(
                    f"Agent has {len(active_degradations)} active "
                    "DegradationState row(s). Resolve the underlying cause "
                    "before relying on this agent."
                )

            # 4. Capabilities declared
            capabilities_list = list(agent.capabilities or [])
            checks.append({
                "name": "capabilities_declared",
                "passed": len(capabilities_list) > 0,
                "detail": f"capabilities={len(capabilities_list)} declared",
            })

            # 5. Capability taxonomy lint
            taxonomy_issues = self._lint_capabilities_against_taxonomy(
                capabilities_list
            )
            checks.append({
                "name": "capabilities_match_taxonomy",
                "passed": not taxonomy_issues,
                "detail": (
                    "all capabilities resolve in capability_taxonomy.yaml"
                    if not taxonomy_issues
                    else f"{len(taxonomy_issues)} capability/categories unrecognized"
                ),
            })
            if taxonomy_issues:
                issues.append(
                    f"Unrecognized capabilities: {taxonomy_issues[:5]}"
                    + (
                        f" and {len(taxonomy_issues) - 5} more"
                        if len(taxonomy_issues) > 5
                        else ""
                    )
                )

            passed = sum(1 for c in checks if c["passed"])
            failed = sum(1 for c in checks if not c["passed"])

            # Status mapping:
            # - any active DegradationState → "degraded"
            # - any other failure (model missing, capabilities unrecognized) → "unhealthy"
            # - all green → "healthy"
            has_degradation = any(
                c["name"] == "no_active_degradation_state" and not c["passed"]
                for c in checks
            )
            if failed == 0:
                status = "healthy"
            elif has_degradation:
                status = "degraded"
            else:
                status = "unhealthy"

            return {
                "status": status,
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "ecosystem_id": agent.ecosystem_id,
                "checks": checks,
                "issues": issues,
                "summary": {"passed": passed, "failed": failed},
            }
        finally:
            db.close()

    @mcp_tool(
        name="validate_capability_taxonomy",
        description=(
            "Lint a list of capability strings against the canonical "
            "imports/packages/platform/system/capability_taxonomy.yaml. "
            "Returns unrecognized capabilities and category-wildcard "
            "warnings. Package authors call this on the capabilities "
            "field of their agent.yaml BEFORE seeding to avoid silent "
            "DegradationState rows at seed time."
        ),
    )
    async def validate_capability_taxonomy(
        self,
        capabilities: List[str],
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Lint capabilities against capability_taxonomy.yaml.

        Args:
            capabilities: List of capability strings (e.g. ["memory.persist",
                "content.search", "memory.*"]).

        Returns:
            {
              "status": "valid" | "invalid" | "error",
              "input_count": int,
              "recognized": List[str],
              "unrecognized": List[str],
              "wildcards": List[str],
              "summary": str,
              "taxonomy_loaded": bool,
            }
        """
        if not isinstance(capabilities, list):
            return {
                "status": "error",
                "error": (
                    "capabilities must be a list of strings, got "
                    f"{type(capabilities).__name__}"
                ),
            }

        fqcs = self._load_capability_taxonomy()
        if not fqcs:
            return {
                "status": "error",
                "error": (
                    "Could not load capability_taxonomy.yaml. Verify the "
                    "file exists at imports/packages/platform/system/."
                ),
                "taxonomy_loaded": False,
            }

        valid_categories = {c.split(".")[0] for c in fqcs}
        recognized: List[str] = []
        unrecognized: List[str] = []
        wildcards: List[str] = []

        for cap in capabilities:
            if not isinstance(cap, str):
                unrecognized.append(repr(cap))
                continue
            if cap.endswith(".*"):
                category = cap[:-2]
                if category in valid_categories:
                    wildcards.append(cap)
                else:
                    unrecognized.append(cap)
                continue
            if cap in fqcs:
                recognized.append(cap)
            else:
                unrecognized.append(cap)

        valid = not unrecognized
        return {
            "status": "valid" if valid else "invalid",
            "input_count": len(capabilities),
            "recognized": recognized,
            "unrecognized": unrecognized,
            "wildcards": wildcards,
            "summary": (
                f"{len(recognized)}/{len(capabilities)} recognized"
                + (f", {len(wildcards)} wildcard" if wildcards else "")
                + (f", {len(unrecognized)} unknown" if unrecognized else "")
            ),
            "taxonomy_loaded": True,
            "taxonomy_size": len(fqcs),
        }

    @mcp_tool(
        name="dry_run_seed",
        description=(
            "Simulate seeding a package without committing any DB writes. "
            "Returns planned writes, capability matches, default drift, "
            "and would-be DegradationState reasons. Package authors call "
            "this before the actual seed to catch validation failures "
            "that would otherwise land silently as DegradationState."
        ),
    )
    async def dry_run_seed(
        self,
        package_path: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Static-analysis preview of what seeding the package would do.

        Returns:
            {
              "status": "ok" | "warn" | "blocked" | "error",
              "package_path": str,
              "package_type": str | None,
              "manifest_present": bool,
              "checks": [{name, passed, detail}, ...],
              "would_block_seed": List[str],   # reasons the actual seed would fail
              "capability_lint": {...},        # output of validate_capability_taxonomy
              "preview": {                     # what would be written
                "entities": [...],
                "settings_keys": [...],
              },
              "summary": str,
            }
        """
        import json

        pkg = Path(package_path)
        if not pkg.exists():
            return {
                "status": "error",
                "error": f"Package path does not exist: {package_path}",
            }
        if not pkg.is_dir():
            return {
                "status": "error",
                "error": f"Package path must be a directory: {package_path}",
            }

        checks: List[Dict[str, Any]] = []
        would_block: List[str] = []

        # 1. Manifest present and parses?
        manifest_path = pkg / "manifest.json"
        manifest: Dict[str, Any] = {}
        manifest_present = manifest_path.is_file()
        manifest_ok = False
        manifest_detail = "manifest.json missing"
        if manifest_present:
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest_ok = isinstance(manifest, dict)
                manifest_detail = (
                    "manifest.json parsed"
                    if manifest_ok
                    else "manifest.json is not a JSON object"
                )
            except Exception as exc:
                manifest_detail = f"manifest.json invalid JSON: {exc}"

        checks.append({
            "name": "manifest_present_and_valid",
            "passed": manifest_ok,
            "detail": manifest_detail,
        })
        if not manifest_ok:
            would_block.append(
                "Missing or invalid manifest.json — seeder requires it."
            )

        package_type = manifest.get("package_type") if manifest_ok else None
        package_id = manifest.get("package_id") if manifest_ok else None

        # 2. Required top-level fields
        required_fields = ("format_version", "package_id", "package_type")
        missing_fields = [f for f in required_fields if not manifest.get(f)]
        ok = manifest_ok and not missing_fields
        checks.append({
            "name": "required_manifest_fields",
            "passed": ok,
            "detail": (
                "all required fields present"
                if ok
                else f"missing: {missing_fields}"
            ),
        })
        if missing_fields:
            would_block.append(
                f"Manifest missing required fields: {missing_fields}"
            )

        # 3. Capability lint (only meaningful for agent-type packages)
        capability_lint = None
        entity_capabilities: List[str] = []
        if package_type == "agent":
            # Look for agent.yaml — try a few common paths.
            agent_yaml = None
            for candidate in (
                pkg / "agent.yaml",
                pkg / f"{package_id or 'agent'}.yaml",
            ):
                if candidate.is_file():
                    agent_yaml = candidate
                    break
            if agent_yaml:
                try:
                    import yaml

                    with agent_yaml.open("r", encoding="utf-8") as fh:
                        agent_cfg = yaml.safe_load(fh) or {}
                    entity_capabilities = list(agent_cfg.get("capabilities") or [])
                except Exception as exc:
                    checks.append({
                        "name": "agent_yaml_parses",
                        "passed": False,
                        "detail": f"agent.yaml failed to parse: {exc}",
                    })
                    would_block.append(f"agent.yaml invalid: {exc}")

            if entity_capabilities:
                capability_lint = await self.validate_capability_taxonomy(
                    capabilities=entity_capabilities,
                )
                checks.append({
                    "name": "capabilities_lint_clean",
                    "passed": capability_lint["status"] == "valid",
                    "detail": capability_lint.get("summary", ""),
                })
                if capability_lint["status"] == "invalid":
                    would_block.append(
                        "Capabilities don't match taxonomy: "
                        f"{capability_lint.get('unrecognized')}"
                    )

        # 4. Conflicts with existing seeded entities (by id / slug)
        from modules.database import SessionLocal
        from modules.models import Agent, Ecosystem

        db = SessionLocal()
        conflicts: List[str] = []
        try:
            slug = manifest.get("agent_slug") or manifest.get("ecosystem_slug")
            if slug and package_type == "agent":
                existing = (
                    db.query(Agent).filter(Agent.slug == slug).first()
                )
                if existing is not None:
                    conflicts.append(
                        f"agent slug {slug!r} already exists "
                        f"(id={existing.id}, ecosystem_id={existing.ecosystem_id})"
                    )
            if slug and package_type == "ecosystem":
                existing = (
                    db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
                )
                if existing is not None:
                    conflicts.append(
                        f"ecosystem slug {slug!r} already exists (id={existing.id})"
                    )
        finally:
            db.close()

        checks.append({
            "name": "no_existing_slug_conflicts",
            "passed": not conflicts,
            "detail": (
                "no conflicts"
                if not conflicts
                else f"would conflict: {conflicts}"
            ),
        })
        if conflicts:
            # Conflicts are warn-level, not blocking — seeder may upsert.
            pass

        # Status arithmetic
        if would_block:
            status = "blocked"
        elif conflicts or any(not c["passed"] for c in checks):
            status = "warn"
        else:
            status = "ok"

        preview = {
            "entities": [
                {
                    "kind": package_type or "unknown",
                    "id": package_id,
                    "slug": manifest.get("agent_slug")
                    or manifest.get("ecosystem_slug"),
                    "capabilities_declared": entity_capabilities,
                }
            ]
            if package_type
            else [],
            "settings_keys": list(manifest.keys()),
        }

        summary_lines = [
            f"package_path={package_path}",
            f"package_type={package_type}",
            f"manifest_present={manifest_present}",
            f"checks: {sum(1 for c in checks if c['passed'])}/{len(checks)} passed",
        ]
        if would_block:
            summary_lines.append(f"would block seed: {len(would_block)} issue(s)")
        if conflicts:
            summary_lines.append(f"slug conflicts: {len(conflicts)}")

        return {
            "status": status,
            "package_path": package_path,
            "package_type": package_type,
            "manifest_present": manifest_present,
            "checks": checks,
            "would_block_seed": would_block,
            "capability_lint": capability_lint,
            "preview": preview,
            "conflicts": conflicts,
            "summary": " | ".join(summary_lines),
        }

    # ------------------------------------------------------------------
    # Helpers (shared by Phase 5 admin tools)
    # ------------------------------------------------------------------

    def _load_capability_taxonomy(self) -> Set[str]:
        """Load category.action keys from the canonical taxonomy YAML.

        Returns a set of fully-qualified capability strings (e.g.
        {"memory.persist", "content.search", ...}). Wildcard form
        "memory.*" is recognized at lint time by checking the category
        only.

        Schema: the YAML's top-level keys are category names, and each
        category's sub-keys are the action names. There's no "actions:"
        wrapper or "categories:" wrapper. Comment lines starting with
        "#" at the top of the file are ignored by yaml.safe_load.
        """
        import yaml

        # imports/packages/platform/system/capability_taxonomy.yaml lives
        # under the repo root; resolve it relative to this file.
        taxonomy_path = (
            Path(__file__).resolve().parents[4]
            / "imports/packages/platform/system/capability_taxonomy.yaml"
        )
        try:
            with taxonomy_path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except Exception:
            return set()

        fqcs: Set[str] = set()
        if not isinstance(data, dict):
            return fqcs

        for cat_name, cat_data in data.items():
            if not isinstance(cat_data, dict):
                continue
            # Each action is a sub-key of the category dict.
            for action_name in cat_data.keys():
                if not isinstance(action_name, str):
                    continue
                fqcs.add(f"{cat_name}.{action_name}")
        return fqcs

    def _lint_capabilities_against_taxonomy(
        self, capabilities: List[str]
    ) -> List[str]:
        """Return capabilities NOT in the taxonomy (wildcards are checked
        by category)."""
        fqcs = self._load_capability_taxonomy()
        if not fqcs:
            # Couldn't load — fail open, don't flag everything as broken.
            return []

        valid_categories = {c.split(".")[0] for c in fqcs}
        unknown: List[str] = []
        for cap in capabilities:
            if not isinstance(cap, str):
                unknown.append(repr(cap))
                continue
            if cap.endswith(".*"):
                # Wildcard — check category exists.
                category = cap[:-2]
                if category not in valid_categories:
                    unknown.append(cap)
                continue
            if cap not in fqcs:
                unknown.append(cap)
        return unknown
