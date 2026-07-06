"""
Unified Import Package Analyzer.

Single entrypoint that runs three layers of validation against a seed tree
(``imports/packages/**``) or a single external package, producing one
authoritative ImportAnalysisReport that drives:

- Pre-reset launch gate (``lf analyze``)
- Admin HTTP endpoint (``POST /admin/packages/analyze``)
- Admin + Guard MCP tools (``analyze_package_imports``)
- Post-launch Guard scheduled check-ins
- CI gates on PRs touching ``imports/packages/**``

Layers:

1. **Structural** — every ``*PackageReader.validate()`` run against raw YAML/JSON.
2. **Composition** — slug alignment, platform-prompt presence, stale rebrand
   absence, prompt ASSEMBLY_ORDER integrity. Ported from the earlier
   ``scripts/validate_prompt_composition.py``, now living here as the
   canonical home.
3. **Security** — signature verification, capability wildcard rules, prompt
   injection scan, and aggregated risk scoring. Reuses ``security.py`` and
   ``signature_verifier.py`` without modification.

Two rule profiles control strictness:

- ``seed`` (default for bundled ``imports/packages/platform/**``): wildcards are
  allowed for ``is_platform_agent: true`` packages signed by the platform;
  unsigned manifests warn rather than fail. This models the trust boundary
  for content the platform ships in its own release.
- ``strict`` (for external uploads and anything under ``imports/packages/external/``):
  all hard rules from ``security.py`` apply. Unsigned manifests reject.

The analyzer never touches the database.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

import yaml

logger = logging.getLogger(__name__)

# -------------------------------------------------------------------------
# Version + canonical assembly order for composition checks
# -------------------------------------------------------------------------

ANALYZER_VERSION = "1.0"

# Mirrors UnifiedPromptBuilder.ASSEMBLY_ORDER (cache-first layout).
# Kept as a duplicate constant on purpose: the analyzer must run without
# importing the LangGraph builder (keeps the analyzer DB-free and fast).
# If the builder reorders, the composition check here must be updated.
EXPECTED_ASSEMBLY_ORDER: List[str] = [
    "platform_prompt",
    "instance_context",
    "agent_identity",
    "agent_instructions",
    "agent_voice_contract",
    "ecosystem_prompt",
    "ecosystem_system_delta",
    "ecosystem_resources",
    "agent_capabilities",
    "behavior_guidelines",
    "tool_strategy",
    "tool_descriptions",
    "structured_output_instructions",
    "memory_stable",           # cache-stable memory slice (high-importance recall)
    "audience_context",
    "modality_context",
    "interaction_context",
    "conversation_context",
    "alerts",
    "security_context",
    "memory_context",          # turn-dynamic retrieved memories
    "operating_mode_posture",  # active operating-mode behavioral frame (late = high salience)
    "resumption_context",      # "you were interrupted by X" — turn-dynamic, just before scratchpad
    "scratchpad",
]

# Historical stale-text patterns that previously triggered STALE_REBRAND.
#
# Earlier work merged display names and slugs ("The Lofts" was also the slug,
# "LaborForge" was also the ecosystem slug). The platform has since separated
# those concerns: slugs are technical identifiers (brand, social) and display
# names are brand identities ("LaborForge", "The Lofts"). The two can and
# should diverge — that's a feature, not a bug.
#
# As a result, neither "The Lofts" nor "LaborForge ecosystem" are stale any
# more; they are the canonical brand names for slug=social and slug=brand.
# The list is retained (empty) as the insertion point if genuinely stale
# patterns appear in the future.
STALE_REBRAND_PATTERNS: List[Tuple[str, str]] = []

PROMPT_BEARING_FIELDS = (
    "system_prompt",
    "ecosystem_prompt",
    "persona",
    "voice_profile",
    "instructions",
    "description",
)


# -------------------------------------------------------------------------
# Result types
# -------------------------------------------------------------------------


Verdict = Literal["pass", "escalate", "reject"]
IssueLevel = Literal["error", "warning", "info"]


@dataclass
class Issue:
    """A single finding. `code` is a stable machine-readable identifier."""

    level: IssueLevel
    code: str
    scope: str          # e.g. "ecosystem:admin", "agent:guard", "cross-package"
    message: str
    remediation: Optional[str] = None


@dataclass
class PackageAnalysis:
    """Per-package analysis row."""

    package_id: str
    package_type: str
    path: str
    target_ecosystem: Optional[str] = None
    signed: bool = False
    signature_valid: Optional[bool] = None
    signature_error: Optional[str] = None
    is_platform_agent: bool = False
    risk_score: int = 0
    verdict: Verdict = "pass"
    structural_issues: List[Issue] = field(default_factory=list)
    composition_issues: List[Issue] = field(default_factory=list)
    security_issues: List[Issue] = field(default_factory=list)

    @property
    def all_issues(self) -> List[Issue]:
        return self.structural_issues + self.composition_issues + self.security_issues

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.all_issues if i.level == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.all_issues if i.level == "warning")


@dataclass
class ImportAnalysisReport:
    """Aggregated report across every package in the analyzed root."""

    verdict: Verdict
    profile: Literal["seed", "strict"]
    root: str
    packages: List[PackageAnalysis] = field(default_factory=list)
    cross_package_issues: List[Issue] = field(default_factory=list)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    analyzer_version: str = ANALYZER_VERSION

    @property
    def summary(self) -> Dict[str, Any]:
        errors = sum(p.error_count for p in self.packages) + sum(
            1 for i in self.cross_package_issues if i.level == "error"
        )
        warnings = sum(p.warning_count for p in self.packages) + sum(
            1 for i in self.cross_package_issues if i.level == "warning"
        )
        return {
            "packages_total": len(self.packages),
            "packages_pass": sum(1 for p in self.packages if p.verdict == "pass"),
            "packages_escalate": sum(
                1 for p in self.packages if p.verdict == "escalate"
            ),
            "packages_reject": sum(1 for p in self.packages if p.verdict == "reject"),
            "error_count": errors,
            "warning_count": warnings,
            "max_risk_score": max((p.risk_score for p in self.packages), default=0),
            "unsigned_count": sum(1 for p in self.packages if not p.signed),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "profile": self.profile,
            "root": self.root,
            "generated_at": self.generated_at,
            "analyzer_version": self.analyzer_version,
            "summary": self.summary,
            "packages": [asdict(p) for p in self.packages],
            "cross_package_issues": [asdict(i) for i in self.cross_package_issues],
        }

    def should_halt(self, fail_on: Literal["reject", "escalate", "any"]) -> bool:
        """Should the caller abort based on the verdict?"""
        if fail_on == "any":
            return self.verdict != "pass"
        if fail_on == "escalate":
            return self.verdict in ("escalate", "reject")
        return self.verdict == "reject"


# -------------------------------------------------------------------------
# Public entrypoint
# -------------------------------------------------------------------------


def analyze_imports(
    root: Optional[Path] = None,
    *,
    profile: Literal["seed", "strict"] = "seed",
    public_key_path: Optional[Path] = None,
) -> ImportAnalysisReport:
    """
    Run structural, composition, and security analysis over an imports tree.

    Args:
        root: Root directory to scan. Defaults to the repo's
            ``imports/packages`` dir resolved from the analyzer file location.
        profile: ``seed`` (default) or ``strict``. See module docstring.
        public_key_path: PEM public key for signature verification.
            Defaults to ``keys/manifest_public.pem`` at repo root.

    Returns:
        Aggregated ImportAnalysisReport.
    """
    repo_root = _repo_root()
    if root is None:
        root = repo_root / "imports" / "packages"
    if public_key_path is None:
        public_key_path = repo_root / "keys" / "manifest_public.pem"

    logger.info(
        "analyze_imports starting: root=%s profile=%s key=%s",
        root,
        profile,
        public_key_path,
    )

    packages = _discover_packages(root)
    analyses: List[PackageAnalysis] = []
    for pkg_dir in packages:
        try:
            analyses.append(
                _analyze_package(
                    pkg_dir,
                    profile=profile,
                    public_key_path=public_key_path,
                )
            )
        except Exception as e:  # pragma: no cover - defensive
            logger.exception("Analyzer crashed on package %s", pkg_dir)
            analyses.append(
                PackageAnalysis(
                    package_id=pkg_dir.name,
                    package_type="unknown",
                    path=str(pkg_dir),
                    verdict="reject",
                    structural_issues=[
                        Issue(
                            level="error",
                            code="ANALYZER_CRASH",
                            scope=f"package:{pkg_dir.name}",
                            message=f"Analyzer error: {e}",
                        )
                    ],
                )
            )

    cross = _run_cross_package_checks(root, analyses)
    verdict = _aggregate_verdict(analyses, cross)

    report = ImportAnalysisReport(
        verdict=verdict,
        profile=profile,
        root=str(root),
        packages=analyses,
        cross_package_issues=cross,
    )

    logger.info(
        "analyze_imports complete: verdict=%s packages=%d errors=%d warnings=%d",
        report.verdict,
        len(report.packages),
        report.summary["error_count"],
        report.summary["warning_count"],
    )
    return report


# -------------------------------------------------------------------------
# Per-package analysis
# -------------------------------------------------------------------------


def _analyze_package(
    pkg_dir: Path,
    *,
    profile: Literal["seed", "strict"],
    public_key_path: Path,
) -> PackageAnalysis:
    """Run the three layers against one package directory."""
    manifest_path = pkg_dir / "manifest.json"
    agent_yaml = pkg_dir / "agent.yaml"

    pa = PackageAnalysis(
        package_id=pkg_dir.name,
        package_type="unknown",
        path=str(pkg_dir),
    )

    # Load manifest
    manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            pa.package_id = manifest.get("package_id", pa.package_id)
            pa.package_type = manifest.get("package_type", "unknown")
            pa.target_ecosystem = manifest.get("target_ecosystem")
            pa.is_platform_agent = bool(manifest.get("is_platform_agent", False))
            pa.signed = bool(manifest.get("signature"))
        except json.JSONDecodeError as e:
            pa.structural_issues.append(
                Issue(
                    level="error",
                    code="MANIFEST_PARSE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"manifest.json is not valid JSON: {e}",
                )
            )
    else:
        pa.structural_issues.append(
            Issue(
                level="error",
                code="MANIFEST_MISSING",
                scope=f"package:{pkg_dir.name}",
                message="manifest.json not found",
                remediation="Create manifest.json with at least package_id and package_type",
            )
        )

    # Load agent config if present
    agent_config: Dict[str, Any] = {}
    if agent_yaml.exists():
        try:
            agent_config = yaml.safe_load(agent_yaml.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            pa.structural_issues.append(
                Issue(
                    level="error",
                    code="AGENT_YAML_PARSE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"agent.yaml is not valid YAML: {e}",
                )
            )

    # --- Layer 1: structural via the existing reader ---
    if pa.package_type == "agent" and manifest_path.exists():
        try:
            from modules.import_package.reader import AgentPackageReader

            reader = AgentPackageReader(str(pkg_dir))
            for err in reader.validate():
                pa.structural_issues.append(
                    Issue(
                        level="error",
                        code="PKG_VALIDATE",
                        scope=f"package:{pkg_dir.name}",
                        message=err,
                    )
                )
        except Exception as e:
            pa.structural_issues.append(
                Issue(
                    level="warning",
                    code="READER_UNAVAILABLE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"AgentPackageReader could not load: {e}",
                )
            )

    # Tenant-state snapshots get their own structural validation.
    # They should never appear in the seed sweep (live in
    # imports/snapshots/, not imports/packages/) — but the analyzer
    # can still be pointed at them explicitly, e.g., by the importer
    # to pre-check a snapshot before restore.
    if pa.package_type == "tenant-state" and manifest_path.exists():
        try:
            from modules.import_package.reader import TenantStatePackageReader

            reader = TenantStatePackageReader(str(pkg_dir))
            for err in reader.validate():
                pa.structural_issues.append(
                    Issue(
                        level="error",
                        code="TENANT_STATE_VALIDATE",
                        scope=f"package:{pkg_dir.name}",
                        message=err,
                    )
                )
        except Exception as e:
            pa.structural_issues.append(
                Issue(
                    level="warning",
                    code="READER_UNAVAILABLE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"TenantStatePackageReader could not load: {e}",
                )
            )

    # Operating-mode packages get the same Layer-1 structural validation
    # (slug/display_name present, policy fields well-typed, enforcement valid).
    if pa.package_type == "operating_mode" and manifest_path.exists():
        try:
            from modules.import_package.reader import OperatingModePackageReader

            reader = OperatingModePackageReader(str(pkg_dir))
            for err in reader.validate():
                pa.structural_issues.append(
                    Issue(
                        level="error",
                        code="OPERATING_MODE_VALIDATE",
                        scope=f"package:{pkg_dir.name}",
                        message=err,
                    )
                )
        except Exception as e:
            pa.structural_issues.append(
                Issue(
                    level="warning",
                    code="READER_UNAVAILABLE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"OperatingModePackageReader could not load: {e}",
                )
            )

    # Plugin packages get Layer-1 structural validation PLUS a code-analysis
    # layer: an AST scan of the plugin source that raises the risk score for
    # dangerous constructs (dynamic exec, subprocess/socket, dunder-escape, ...).
    # This is a FILTER feeding the review gate — the sandbox (Phase 2) is the
    # actual security boundary. See docs/plans/TENANT_PLUGIN_SYSTEM.md.
    if pa.package_type == "plugin" and manifest_path.exists():
        try:
            from modules.import_package.reader import PluginPackageReader

            plugin_reader = PluginPackageReader(str(pkg_dir))
            for err in plugin_reader.validate():
                pa.structural_issues.append(
                    Issue(
                        level="error",
                        code="PLUGIN_VALIDATE",
                        scope=f"package:{pkg_dir.name}",
                        message=err,
                    )
                )

            from modules.import_package.code_analyzer import analyze_plugin_code

            code_result = analyze_plugin_code(plugin_reader)
            for ci in code_result.issues:
                pa.security_issues.append(
                    Issue(
                        level=ci.level,
                        code=ci.code,
                        scope=f"package:{pkg_dir.name}:{ci.line}",
                        message=ci.message,
                    )
                )
            # Plugin code risk always counts regardless of profile — a plugin is
            # the one package type whose CODE crosses the trust boundary, so it is
            # always treated as untrusted. The verdict thresholds in security.py
            # (auto-approve <20 / review 20-64 / reject >=65) decide the outcome.
            pa.risk_score = max(pa.risk_score, code_result.risk_score)
        except Exception as e:
            pa.security_issues.append(
                Issue(
                    level="warning",
                    code="READER_UNAVAILABLE",
                    scope=f"package:{pkg_dir.name}",
                    message=f"PluginPackageReader could not load: {e}",
                )
            )

    # --- Layer 2: composition (prompt-bearing fields only) ---
    for field_name in PROMPT_BEARING_FIELDS:
        value = agent_config.get(field_name)
        if isinstance(value, str):
            for pattern, remediation in STALE_REBRAND_PATTERNS:
                if pattern in value.lower():
                    pa.composition_issues.append(
                        Issue(
                            level="error",
                            code="STALE_REBRAND",
                            scope=f"package:{pkg_dir.name}:{field_name}",
                            message=f"Contains stale rebrand phrase '{pattern}'",
                            remediation=remediation,
                        )
                    )

    voice_profile = agent_config.get("voice_profile")
    if voice_profile is None and isinstance(agent_config.get("settings"), dict):
        voice_profile = agent_config["settings"].get("voice_profile")
    if voice_profile is not None:
        try:
            from modules.agents.voice_profile import (
                collect_voice_profile_prompt_text,
                normalize_voice_profile,
            )
            normalized_voice_profile = normalize_voice_profile(voice_profile)
            for value in collect_voice_profile_prompt_text(normalized_voice_profile):
                for pattern, remediation in STALE_REBRAND_PATTERNS:
                    if pattern in value.lower():
                        pa.composition_issues.append(
                            Issue(
                                level="error",
                                code="STALE_REBRAND",
                                scope=f"package:{pkg_dir.name}:voice_profile",
                                message=f"Contains stale rebrand phrase '{pattern}'",
                                remediation=remediation,
                            )
                        )
        except Exception as e:
            pa.structural_issues.append(
                Issue(
                    level="error",
                    code="VOICE_PROFILE_INVALID",
                    scope=f"package:{pkg_dir.name}:voice_profile",
                    message=str(e),
                    remediation="Conform voice_profile to the structured agent voice contract",
                )
            )

    # agent.yaml ecosystem_name should match manifest target_ecosystem
    eco_name = agent_config.get("ecosystem_name")
    if eco_name and pa.target_ecosystem and eco_name != pa.target_ecosystem:
        pa.composition_issues.append(
            Issue(
                level="error",
                code="ECOSYSTEM_SLUG_MISMATCH",
                scope=f"package:{pkg_dir.name}",
                message=(
                    f"agent.yaml ecosystem_name={eco_name!r} does not match "
                    f"manifest.target_ecosystem={pa.target_ecosystem!r}"
                ),
                remediation="Make both fields the same ecosystem slug",
            )
        )

    # --- Layer 3: security ---
    # Signature verification
    if manifest_path.exists() and public_key_path.exists():
        try:
            from modules.import_package.signature_verifier import (
                ManifestSignatureVerifier,
            )

            verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
            is_valid, sig_error = verifier.verify_manifest_dict(manifest)
            pa.signature_valid = is_valid
            pa.signature_error = sig_error
            if not is_valid:
                level: IssueLevel = "error" if profile == "strict" else "warning"
                pa.security_issues.append(
                    Issue(
                        level=level,
                        code="SIGNATURE_INVALID" if pa.signed else "SIGNATURE_MISSING",
                        scope=f"package:{pkg_dir.name}",
                        message=f"Signature verification failed: {sig_error}",
                        remediation=(
                            "Sign with `python -m modules.import_package.signature_verifier "
                            "--sign <manifest.json>` using the platform key"
                        ),
                    )
                )
        except ImportError:
            pa.security_issues.append(
                Issue(
                    level="warning",
                    code="CRYPTO_UNAVAILABLE",
                    scope=f"package:{pkg_dir.name}",
                    message="cryptography library not installed; signature check skipped",
                )
            )
    elif manifest_path.exists() and not public_key_path.exists():
        pa.security_issues.append(
            Issue(
                level="info",
                code="SIG_KEY_MISSING",
                scope="runtime",
                message=f"Platform public key not found at {public_key_path}",
            )
        )

    # Capability + instruction scan via security.py.
    #
    # IMPORTANT: security.py was written for untrusted EXTERNAL package uploads
    # and hard-rejects wildcards, >30 capabilities, >5000 char instructions.
    # In the seed profile those findings are informational — bundled platform
    # packages are trusted code shipping with the release. In strict profile
    # (external uploads) the findings are promoted to blocking errors.
    seed_severity: IssueLevel = "info" if profile == "seed" else "error"
    seed_code_suffix = "_SEED" if profile == "seed" else ""

    capabilities = agent_config.get("capabilities") or []
    if capabilities and isinstance(capabilities, list):
        try:
            from modules.import_package.security import validate_capabilities

            cap_result = validate_capabilities(capabilities, pa.package_id)
            for err in cap_result.errors:
                pa.security_issues.append(
                    Issue(
                        level=seed_severity,
                        code=f"CAP_VALIDATION{seed_code_suffix}",
                        scope=f"package:{pkg_dir.name}",
                        message=err,
                        remediation=(
                            "Bundled seed packages may use wildcards and larger "
                            "capability counts; external uploads must not."
                        )
                        if profile == "seed"
                        else None,
                    )
                )
            for warn in cap_result.warnings:
                pa.security_issues.append(
                    Issue(
                        level="warning",
                        code="CAP_WARNING",
                        scope=f"package:{pkg_dir.name}",
                        message=warn,
                    )
                )
            # Risk score contributes to verdict only in strict mode; in seed
            # mode we don't let security.py's hard thresholds auto-reject
            # trusted platform packages.
            if profile == "strict":
                pa.risk_score = max(pa.risk_score, cap_result.risk_score)
        except Exception as e:
            pa.security_issues.append(
                Issue(
                    level="warning",
                    code="SECURITY_SCAN_ERROR",
                    scope=f"package:{pkg_dir.name}",
                    message=f"Capability scan failed: {e}",
                )
            )

    instructions = agent_config.get("instructions") or ""
    if isinstance(instructions, str) and instructions:
        try:
            from modules.import_package.security import validate_instructions

            inst_result = validate_instructions(instructions, pa.package_id)
            for err in inst_result.errors:
                pa.security_issues.append(
                    Issue(
                        level=seed_severity,
                        code=f"PROMPT_INJECTION{seed_code_suffix}",
                        scope=f"package:{pkg_dir.name}:instructions",
                        message=err,
                    )
                )
            for warn in inst_result.warnings:
                pa.security_issues.append(
                    Issue(
                        level="warning",
                        code="PROMPT_SUSPICIOUS",
                        scope=f"package:{pkg_dir.name}:instructions",
                        message=warn,
                    )
                )
            if profile == "strict":
                pa.risk_score = max(pa.risk_score, inst_result.risk_score)
        except Exception as e:
            pa.security_issues.append(
                Issue(
                    level="warning",
                    code="SECURITY_SCAN_ERROR",
                    scope=f"package:{pkg_dir.name}:instructions",
                    message=f"Instruction scan failed: {e}",
                )
            )

    if voice_profile is not None:
        try:
            from modules.agents.voice_profile import collect_voice_profile_prompt_text, normalize_voice_profile
            from modules.import_package.security import validate_instructions

            normalized_voice_profile = normalize_voice_profile(voice_profile)
            voice_text = "\n".join(collect_voice_profile_prompt_text(normalized_voice_profile))
            if voice_text:
                voice_result = validate_instructions(voice_text, pa.package_id)
                for err in voice_result.errors:
                    pa.security_issues.append(
                        Issue(
                            level=seed_severity,
                            code=f"PROMPT_INJECTION{seed_code_suffix}",
                            scope=f"package:{pkg_dir.name}:voice_profile",
                            message=err,
                        )
                    )
                for warn in voice_result.warnings:
                    pa.security_issues.append(
                        Issue(
                            level="warning",
                            code="PROMPT_SUSPICIOUS",
                            scope=f"package:{pkg_dir.name}:voice_profile",
                            message=warn,
                        )
                    )
                if profile == "strict":
                    pa.risk_score = max(pa.risk_score, voice_result.risk_score)
        except Exception as e:
            pa.security_issues.append(
                Issue(
                    level="warning",
                    code="SECURITY_SCAN_ERROR",
                    scope=f"package:{pkg_dir.name}:voice_profile",
                    message=f"Voice profile scan failed: {e}",
                )
            )

    # Per-package verdict
    pa.verdict = _package_verdict(pa, profile=profile)
    return pa


def _package_verdict(
    pa: PackageAnalysis, *, profile: Literal["seed", "strict"]
) -> Verdict:
    """Resolve per-package verdict.

    Rules:
      - Any error-level issue -> at least 'escalate'.
      - risk_score >= 65 -> 'reject'.
      - 20 <= risk_score < 65 -> 'escalate'.
      - In strict profile, any SIG_MISSING error -> 'reject'.
    """
    from modules.import_package.security import AUTO_REJECT_MIN_RISK, MANDATORY_REVIEW_MIN_RISK

    if pa.risk_score >= AUTO_REJECT_MIN_RISK:
        return "reject"

    has_error = any(i.level == "error" for i in pa.all_issues)
    if has_error:
        # In strict mode errors are blocking; in seed mode they still block,
        # but we route through 'escalate' unless risk score demands reject.
        if profile == "strict":
            return "reject"
        return "escalate"

    if pa.risk_score >= MANDATORY_REVIEW_MIN_RISK:
        return "escalate"

    return "pass"


# -------------------------------------------------------------------------
# Cross-package / composition checks
# -------------------------------------------------------------------------


def _run_cross_package_checks(
    root: Path, analyses: List[PackageAnalysis]
) -> List[Issue]:
    """Checks that require looking across multiple packages at once.

    Only relevant for seed-bundle scans (``imports/packages/**``). A
    tenant-state snapshot collection (``imports/snapshots/**``) is a
    different animal: it intentionally contains only tenant-state
    packages and does NOT carry the platform/admin/ecosystem
    composition that these checks look for. If every analyzed package
    is a tenant-state snapshot, we short-circuit with no issues —
    composition is not meaningful at that layer.
    """
    if analyses and all(p.package_type == "tenant-state" for p in analyses):
        return []

    issues: List[Issue] = []
    repo_root = _repo_root()

    # Load ecosystem YAMLs
    eco_root = root.parent / "ecosystems" if root.name == "packages" else root
    # Normalize: if we're at imports/packages, ecosystem YAMLs live at
    # imports/packages/platform/ecosystems/*/ecosystem.yaml
    ecosystem_yamls = list(root.glob("platform/ecosystems/*/ecosystem.yaml"))

    eco_data: Dict[str, Dict[str, Any]] = {}
    for path in ecosystem_yamls:
        try:
            d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            slug = d.get("slug")
            if slug:
                eco_data[slug] = d
        except yaml.YAMLError as e:
            issues.append(
                Issue(
                    level="error",
                    code="ECOSYSTEM_YAML_PARSE",
                    scope=f"ecosystem:{path.parent.name}",
                    message=f"Failed to parse: {e}",
                )
            )

    # --- Slug alignment: ecosystem.agent_packages vs manifest.target_ecosystem ---
    pkg_to_target = {
        p.package_id: p.target_ecosystem for p in analyses if p.target_ecosystem
    }
    for eco_slug, eco in eco_data.items():
        for pkg in eco.get("agent_packages", []) or []:
            target = pkg_to_target.get(pkg)
            if target is None:
                issues.append(
                    Issue(
                        level="error",
                        code="MANIFEST_MISSING_FOR_ECOSYSTEM",
                        scope=f"ecosystem:{eco_slug}",
                        message=(
                            f"Ecosystem {eco_slug} declares agent_package '{pkg}' "
                            "but no matching manifest found"
                        ),
                    )
                )
            elif target != eco_slug:
                issues.append(
                    Issue(
                        level="error",
                        code="ECOSYSTEM_SLUG_MISMATCH",
                        scope=f"ecosystem:{eco_slug}",
                        message=(
                            f"{pkg}.manifest.target_ecosystem={target!r} but ecosystem "
                            f"{eco_slug!r} claims it in agent_packages"
                        ),
                        remediation="Align manifest.json target_ecosystem with ecosystem slug",
                    )
                )

    # --- Platform prompt presence (admin.system_prompt) ---
    admin = eco_data.get("admin")
    if not admin:
        issues.append(
            Issue(
                level="error",
                code="ADMIN_ECOSYSTEM_MISSING",
                scope="composition",
                message="No admin ecosystem found — platform prompt source is missing",
            )
        )
    else:
        sp = (admin.get("system_prompt") or "").strip()
        if not sp:
            issues.append(
                Issue(
                    level="error",
                    code="PLATFORM_PROMPT_EMPTY",
                    scope="ecosystem:admin",
                    message=(
                        "admin.system_prompt is empty. Under Option A, this column "
                        "IS the platform prompt for every agent."
                    ),
                    remediation="Populate imports/packages/platform/ecosystems/admin/ecosystem.yaml::system_prompt",
                )
            )
        else:
            # Spot-check for contract keywords
            required_phrases = ("Honesty", "tool", "as data")
            missing = [p for p in required_phrases if p.lower() not in sp.lower()]
            if missing:
                issues.append(
                    Issue(
                        level="warning",
                        code="PLATFORM_PROMPT_INCOMPLETE",
                        scope="ecosystem:admin",
                        message=(
                            f"admin.system_prompt missing platform contract phrases: {missing}"
                        ),
                        remediation="Restore Honesty / Tool / Injection-robustness sections",
                    )
                )

    # --- Non-admin system_prompt is delta-only ---
    for slug, eco in eco_data.items():
        if slug == "admin":
            continue
        sp = (eco.get("system_prompt") or "").strip()
        if not sp:
            continue
        # Rough token-ish check. Deltas should be small.
        if len(sp) > 1200:
            issues.append(
                Issue(
                    level="warning",
                    code="ECOSYSTEM_DELTA_OVERSIZED",
                    scope=f"ecosystem:{slug}",
                    message=(
                        f"{slug}.system_prompt is {len(sp)} chars. Non-admin "
                        "system_prompt should be a small additive delta (usually empty)."
                    ),
                )
            )

    # --- Stale rebrand in ecosystem prompt-bearing fields ---
    for slug, eco in eco_data.items():
        for field_name in PROMPT_BEARING_FIELDS:
            value = eco.get(field_name)
            if not isinstance(value, str):
                continue
            for pattern, remediation in STALE_REBRAND_PATTERNS:
                if pattern in value.lower():
                    issues.append(
                        Issue(
                            level="error",
                            code="STALE_REBRAND",
                            scope=f"ecosystem:{slug}:{field_name}",
                            message=f"Contains stale rebrand phrase '{pattern}'",
                            remediation=remediation,
                        )
                    )

    # --- Membership roles YAML structural sanity ---
    # The file is optional (seeder falls back to a hardcoded constant), but
    # when present it must be well-formed so the seed-time invariant check
    # and the CRUD API get consistent data.
    issues.extend(_check_membership_roles_yaml(root))

    # --- ASSEMBLY_ORDER sanity (imported to check drift) ---
    try:
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        if UnifiedPromptBuilder.ASSEMBLY_ORDER != EXPECTED_ASSEMBLY_ORDER:
            issues.append(
                Issue(
                    level="error",
                    code="ASSEMBLY_ORDER_DRIFT",
                    scope="composition",
                    message=(
                        "UnifiedPromptBuilder.ASSEMBLY_ORDER has drifted from the "
                        "cache-first layout the analyzer expects"
                    ),
                    remediation="Align ASSEMBLY_ORDER with modules/import_package/analyzer.py::EXPECTED_ASSEMBLY_ORDER",
                )
            )
    except Exception as e:
        issues.append(
            Issue(
                level="info",
                code="ASSEMBLY_ORDER_UNCHECKED",
                scope="composition",
                message=f"Could not import UnifiedPromptBuilder for drift check: {e}",
            )
        )

    return issues


# -------------------------------------------------------------------------
# Composition: membership_roles.yaml
# -------------------------------------------------------------------------

_MEMBERSHIP_ROLE_ALLOWED_TIERS = {"owner", "admin", "member", "viewer"}


def _check_membership_roles_yaml(root: Path) -> List[Issue]:
    """Structural validation for imports/.../membership_roles.yaml.

    Absence is fine (the seeder falls back to a hardcoded constant).  When
    the file is present we require:

    - Parseable YAML with a top-level ``roles`` list.
    - Every role has ``slug``, ``display_name``, ``access_tier``.
    - ``access_tier`` must be one of {owner, admin, member, viewer}.
    - ``role_config`` must be a dict when supplied.
    - No duplicate slugs within the file.

    Duplicate slugs are treated as hard errors (``reject`` verdict for this
    issue class).  Other structural problems escalate rather than reject, so
    a typo in a custom role doesn't halt the whole reset — the seeder's
    fallback path keeps the platform bootable while an operator fixes the
    YAML.
    """
    issues: List[Issue] = []

    candidates = (
        root / "platform" / "system" / "membership_roles.yaml",
        root.parent / "system" / "membership_roles.yaml",
    )
    yaml_path: Optional[Path] = next((c for c in candidates if c.exists()), None)
    if yaml_path is None:
        return issues

    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        issues.append(
            Issue(
                level="warning",
                code="MEMBERSHIP_ROLES_PARSE",
                scope="composition:membership_roles",
                message=f"Failed to parse membership_roles.yaml: {e}",
                remediation=(
                    "Fix YAML syntax. Seeder will fall back to hardcoded "
                    "SYSTEM_ROLES until this is resolved."
                ),
            )
        )
        return issues

    if not isinstance(data, dict):
        issues.append(
            Issue(
                level="warning",
                code="MEMBERSHIP_ROLES_SHAPE",
                scope="composition:membership_roles",
                message="membership_roles.yaml top-level must be a mapping",
            )
        )
        return issues

    roles = data.get("roles")
    if not isinstance(roles, list) or not roles:
        issues.append(
            Issue(
                level="warning",
                code="MEMBERSHIP_ROLES_EMPTY",
                scope="composition:membership_roles",
                message="membership_roles.yaml has no 'roles' list or it is empty",
            )
        )
        return issues

    seen_slugs: Dict[str, int] = {}
    for idx, entry in enumerate(roles):
        scope = f"membership_roles[{idx}]"
        if not isinstance(entry, dict):
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_SHAPE",
                    scope=scope,
                    message="Each role must be a mapping",
                )
            )
            continue

        slug = entry.get("slug")
        display_name = entry.get("display_name")
        access_tier = entry.get("access_tier")

        if not slug or not isinstance(slug, str):
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_MISSING_SLUG",
                    scope=scope,
                    message="Role missing 'slug'",
                )
            )
            continue

        if not display_name:
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_MISSING_DISPLAY",
                    scope=f"membership_roles:{slug}",
                    message=f"Role '{slug}' missing 'display_name'",
                )
            )

        if not access_tier:
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_MISSING_TIER",
                    scope=f"membership_roles:{slug}",
                    message=f"Role '{slug}' missing 'access_tier'",
                )
            )
        elif access_tier not in _MEMBERSHIP_ROLE_ALLOWED_TIERS:
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_INVALID_TIER",
                    scope=f"membership_roles:{slug}",
                    message=(
                        f"Role '{slug}' has access_tier={access_tier!r}; "
                        f"must be one of {sorted(_MEMBERSHIP_ROLE_ALLOWED_TIERS)}"
                    ),
                )
            )

        role_config = entry.get("role_config")
        if role_config is not None and not isinstance(role_config, dict):
            issues.append(
                Issue(
                    level="warning",
                    code="MEMBERSHIP_ROLE_BAD_CONFIG",
                    scope=f"membership_roles:{slug}",
                    message=(
                        f"Role '{slug}' role_config must be a mapping (got "
                        f"{type(role_config).__name__})"
                    ),
                )
            )

        if slug in seen_slugs:
            issues.append(
                Issue(
                    level="error",
                    code="MEMBERSHIP_ROLE_DUPLICATE_SLUG",
                    scope=f"membership_roles:{slug}",
                    message=(
                        f"Role slug '{slug}' appears at indices "
                        f"{seen_slugs[slug]} and {idx}"
                    ),
                    remediation="Rename one of the duplicate entries",
                )
            )
        else:
            seen_slugs[slug] = idx

    return issues


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------


def _discover_packages(root: Path) -> List[Path]:
    """Return every directory under ``root`` that contains a manifest.json."""
    if not root.exists():
        return []
    return sorted(p.parent for p in root.rglob("manifest.json"))


def _aggregate_verdict(
    analyses: List[PackageAnalysis], cross: List[Issue]
) -> Verdict:
    """Worst verdict across all packages + cross-package issues wins."""
    worst: Verdict = "pass"

    def _upgrade(current: Verdict, new: Verdict) -> Verdict:
        order = {"pass": 0, "escalate": 1, "reject": 2}
        return new if order[new] > order[current] else current

    for pa in analyses:
        worst = _upgrade(worst, pa.verdict)

    for issue in cross:
        if issue.level == "error":
            worst = _upgrade(worst, "escalate")

    # Cross-package errors alone don't auto-reject; per-package errors do.
    return worst


def _repo_root() -> Path:
    """Best-effort repo root resolution (analyzer.py -> modules/import_package -> repo)."""
    override = os.environ.get("LABORFORGE_REPO_ROOT")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent.parent
