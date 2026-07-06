#!/usr/bin/env python3
"""
Sync standalone job package manifests from their canonical job.yaml files.

This keeps runtime-facing metadata aligned without throwing away package-level
metadata that is still useful for packaging, discovery, and signature checks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))


def _normalize_visibility(value: str | None) -> str:
    mapping = {
        "system": "system",
        "public": "public",
        "private": "private",
    }
    return mapping.get((value or "system").strip().lower(), "system")


def _normalize_assignability(value: str | None) -> str:
    mapping = {
        "any_agent": "any_agent",
        "any": "any_agent",
        "platform_agents_only": "platform_agents_only",
        "system_agents_only": "platform_agents_only",
        "system": "platform_agents_only",
        "system_only": "platform_agents_only",
        "non_platform_only": "non_platform_only",
        "non_system_only": "non_platform_only",
        "non_system": "non_platform_only",
        "ecosystem_agents": "any_agent",
    }
    return mapping.get((value or "any_agent").strip().lower(), "any_agent")


def _dedupe_strings(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        output.append(normalized)
    return output


def _extract_required_mcp_definitions(job_config: dict[str, Any]) -> list[str]:
    mcp_requirements = job_config.get("mcp_requirements") or {}
    requirements = mcp_requirements.get("requirements") or []
    definitions: list[str] = []
    for requirement in requirements:
        if not isinstance(requirement, dict):
            continue
        if requirement.get("selectorType") != "mcp_definition":
            continue
        definition_name = requirement.get("definitionName")
        if isinstance(definition_name, str) and definition_name.strip():
            definitions.append(definition_name.strip())
    return sorted(_dedupe_strings(definitions))


def _count_tools(job_config: dict[str, Any]) -> int:
    tool_policy = job_config.get("tool_policy") or {}
    if not isinstance(tool_policy, dict):
        return 0
    always_include = tool_policy.get("always_include") or []
    if not isinstance(always_include, list):
        return 0
    return len(_dedupe_strings(always_include))


def _build_synced_manifest(existing: dict[str, Any], job_config: dict[str, Any]) -> dict[str, Any]:
    slug = str(job_config.get("slug") or existing.get("job_slug") or existing.get("package_id") or "").strip()
    display_name = str(job_config.get("display_name") or existing.get("job_display_name") or slug).strip()
    description = job_config.get("description")
    if isinstance(description, str):
        description = description.strip()
    else:
        description = existing.get("description", "")

    version = str(job_config.get("version") or existing.get("version") or "1.0.0")
    category = str(job_config.get("category") or existing.get("job_category") or "general").strip()
    required_capabilities = _dedupe_strings(job_config.get("required_capabilities") or [])
    required_mcp_definitions = _extract_required_mcp_definitions(job_config)
    scheduled_tasks = job_config.get("scheduled_tasks") or []
    seed_installs = _dedupe_strings(job_config.get("seed_installs") or [])
    tags = existing.get("tags")
    if not isinstance(tags, list) or not tags:
        tags = _dedupe_strings(["job", category] + list(job_config.get("tags") or []))
    else:
        tags = _dedupe_strings(tags)

    manifest = dict(existing)
    manifest.pop("signature", None)
    manifest.pop("signature_metadata", None)
    manifest.pop("capabilities", None)

    manifest["format_version"] = "1.0"
    manifest["package_id"] = slug
    manifest["package_type"] = "job"
    manifest["display_name"] = str(existing.get("display_name") or f"{display_name} Job").strip()
    manifest["description"] = description
    manifest["version"] = version
    manifest["job_slug"] = slug
    manifest["job_display_name"] = display_name
    manifest["job_category"] = category
    manifest["owner_scope"] = str(job_config.get("owner_scope") or existing.get("owner_scope") or "system")
    manifest["visibility"] = _normalize_visibility(job_config.get("visibility") or existing.get("visibility"))
    manifest["assignability"] = _normalize_assignability(
        job_config.get("assignability") or existing.get("assignability")
    )
    if "requires" in manifest or "dependencies" not in manifest:
        manifest["requires"] = _dedupe_strings(manifest.get("requires") or ["platform"]) or ["platform"]
    manifest["required_mcp_servers"] = required_mcp_definitions
    manifest["required_mcp_definitions"] = required_mcp_definitions
    manifest["required_capabilities"] = required_capabilities
    manifest["components"] = {
        "tools": _count_tools(job_config),
        "mcp_requirements": len((job_config.get("mcp_requirements") or {}).get("requirements") or []),
        "scheduled_tasks": len(scheduled_tasks) if isinstance(scheduled_tasks, list) else 0,
    }
    manifest["has_scheduled_tasks"] = bool(scheduled_tasks)
    manifest["has_workflow_policy"] = bool(job_config.get("workflow_policy"))
    if seed_installs:
        manifest["target_ecosystems"] = seed_installs
    else:
        manifest.pop("target_ecosystems", None)
    manifest["tags"] = tags

    return manifest


def _serialize_manifest(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def _sync_job_manifest(job_dir: Path, dry_run: bool, signer: Any = None, verifier: Any = None) -> tuple[bool, bool]:
    manifest_path = job_dir / "manifest.json"
    job_yaml_path = job_dir / "job.yaml"

    if not manifest_path.exists() or not job_yaml_path.exists():
        return (False, False)

    with open(manifest_path, "r", encoding="utf-8") as handle:
        existing_manifest = json.load(handle)
    with open(job_yaml_path, "r", encoding="utf-8") as handle:
        job_config = yaml.safe_load(handle) or {}

    synced_manifest = _build_synced_manifest(existing_manifest, job_config)
    existing_text = _serialize_manifest({k: v for k, v in existing_manifest.items() if k not in {"signature", "signature_metadata"}})
    synced_text = _serialize_manifest(synced_manifest)
    changed = existing_text != synced_text

    if not changed:
        return (False, False)

    if dry_run:
        return (True, False)

    with open(manifest_path, "w", encoding="utf-8") as handle:
        handle.write(synced_text)

    if signer is not None:
        signer.sign_manifest(manifest_path, signer_name="LaborForge Platform <platform@laborforge.com>")
        if verifier is not None:
            is_valid, error = verifier.verify_manifest(manifest_path)
            if not is_valid:
                raise RuntimeError(f"signature verification failed for {manifest_path}: {error}")

    return (True, True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync standalone job package manifests from job.yaml")
    parser.add_argument("--dry-run", action="store_true", help="Report changes without writing files")
    parser.add_argument(
        "--path-prefix",
        type=str,
        default="",
        help="Optional relative path under imports/packages/jobs to limit sync scope",
    )
    parser.add_argument(
        "--no-sign",
        action="store_true",
        help="Do not re-sign changed manifests after sync",
    )
    args = parser.parse_args()

    jobs_root = project_root / "imports" / "packages" / "jobs"
    if args.path_prefix:
        jobs_root = jobs_root / args.path_prefix
    if not jobs_root.exists():
        print(f"ERROR: jobs path not found: {jobs_root}")
        return 1

    signer = None
    verifier = None
    if not args.dry_run and not args.no_sign:
        from modules.import_package.signature_verifier import ManifestSignatureVerifier, ManifestSigner

        private_key_path = project_root / "keys" / "manifest_private.pem"
        public_key_path = project_root / "keys" / "manifest_public.pem"
        if not private_key_path.exists() or not public_key_path.exists():
            print("ERROR: signing keys are required unless --no-sign is provided")
            return 1
        signer = ManifestSigner(private_key_path)
        verifier = ManifestSignatureVerifier(public_key_path)

    changed_dirs: list[str] = []
    written_dirs: list[str] = []
    for job_dir in sorted(path for path in jobs_root.iterdir() if path.is_dir()):
        changed, written = _sync_job_manifest(job_dir, dry_run=args.dry_run, signer=signer, verifier=verifier)
        if changed:
            changed_dirs.append(job_dir.name)
        if written:
            written_dirs.append(job_dir.name)

    mode = "DRY RUN" if args.dry_run else "SYNC COMPLETE"
    print(mode)
    print(f"Changed: {len(changed_dirs)}")
    print(f"Written: {len(written_dirs)}")
    if changed_dirs:
        print("Jobs:")
        for job_name in changed_dirs:
            print(f"  - {job_name}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
