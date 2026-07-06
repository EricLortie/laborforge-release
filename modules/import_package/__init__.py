"""
Import Package Module

Provides a unified package format for importing ecosystems, agents, documents, and other
platform resources. Packages are self-describing archives that can be shared, versioned,
and installed to set up ecosystems.

Package Format:
    packages/{package_id}/
    ├── manifest.json           # Required: Package metadata
    ├── system/                 # Optional: System-wide configs
    │   ├── workflows.yaml
    │   └── ...
    └── ecosystems/
        └── {slug}/
            ├── ecosystem.yaml  # Or ecosystem.json
            ├── agents/
            │   ├── index.json  # Agent manifest
            │   └── *.yaml      # Individual agent configs
            ├── documents/
            │   ├── index.json  # Document manifest with metadata
            │   └── {category}/{files}
            └── jobs/
                └── index.json
"""

from modules.import_package.models import (
    PackageManifest,
    DocumentEntry,
    DocumentIndex,
    AgentEntry,
    AgentIndex,
    JobEntry,
    JobIndex,
    EcosystemConfig,
    ContentPackageManifest,
    SkillEntry,
    SkillIndex,
    SkillPackageManifest,
    WorkflowEntry,
    WorkflowIndex,
    WorkflowPackageManifest,
    TenantStatePackageManifest,
)
from modules.import_package.reader import (
    PackageReader,
    AgentPackageReader,
    JobPackageReader,
    OperatingModePackageReader,
    MCPServerPackageReader,
    SkillPackageReader,
    WorkflowPackageReader,
    ContentPackageReader,
    TenantStatePackageReader,
    find_all_packages,
    find_agent_packages,
    find_job_packages,
    find_mcp_server_packages,
    find_skill_packages,
    find_workflow_packages,
    find_content_packages,
    find_tenant_state_packages,
)
from modules.import_package.security import (
    SecurityValidationResult,
    validate_capabilities,
    scan_for_prompt_injection,
    validate_instructions,
    calculate_import_risk_score,
    validate_zip_security,
    get_security_verdict,
    should_auto_approve,
    should_auto_reject,
    requires_auditor_review,
    MAX_CAPABILITIES_PER_AGENT,
    MAX_AGENTS_PER_IMPORT,
    AUTO_APPROVE_MAX_RISK,
    AUTO_REJECT_MIN_RISK,
)
from modules.import_package.signature_verifier import (
    ManifestSignatureVerifier,
    ManifestSigner,
    SignatureVerificationError,
    generate_signing_keypair,
    verify_manifest_in_zip,
)

__all__ = [
    # Models
    "PackageManifest",
    "DocumentEntry",
    "DocumentIndex",
    "AgentEntry",
    "AgentIndex",
    "JobEntry",
    "JobIndex",
    "EcosystemConfig",
    "ContentPackageManifest",
    "SkillEntry",
    "SkillIndex",
    "SkillPackageManifest",
    "WorkflowEntry",
    "WorkflowIndex",
    "WorkflowPackageManifest",
    "TenantStatePackageManifest",
    "PackageReader",
    "AgentPackageReader",
    "JobPackageReader",
    "OperatingModePackageReader",
    "MCPServerPackageReader",
    "SkillPackageReader",
    "WorkflowPackageReader",
    "ContentPackageReader",
    "TenantStatePackageReader",
    "find_all_packages",
    "find_agent_packages",
    "find_job_packages",
    "find_mcp_server_packages",
    "find_skill_packages",
    "find_workflow_packages",
    "find_content_packages",
    "find_tenant_state_packages",
    # Security
    "SecurityValidationResult",
    "validate_capabilities",
    "scan_for_prompt_injection",
    "validate_instructions",
    "calculate_import_risk_score",
    "validate_zip_security",
    "get_security_verdict",
    "should_auto_approve",
    "should_auto_reject",
    "requires_auditor_review",
    "MAX_CAPABILITIES_PER_AGENT",
    "MAX_AGENTS_PER_IMPORT",
    "AUTO_APPROVE_MAX_RISK",
    "AUTO_REJECT_MIN_RISK",
    # Signature verification
    "ManifestSignatureVerifier",
    "ManifestSigner",
    "SignatureVerificationError",
    "generate_signing_keypair",
    "verify_manifest_in_zip",
]
