"""SBOM (Software Bill of Materials) generation for LaborForge ecosystems.

Generates CycloneDX 1.6 JSON SBOMs from the live database state — agents,
skills, workflows, jobs, MCP servers, and their dependencies/vulnerabilities.
"""

from modules.sbom.generator import generate_ecosystem_sbom, generate_sbom_summary
