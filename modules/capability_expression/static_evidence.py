"""Static-evidence builder — the "built" layer of the Capability Expression System, from files alone.

Reads the committed source of truth (no database, no running platform):
  * ``capability_taxonomy.yaml`` — the declared vocabulary (every ``category.action`` id).
  * job packages (``imports/packages/jobs/*/job.yaml``) — ``required_capabilities`` + the tools in
    ``tool_policy.always_include`` that fulfil them.
  * agent packages (``imports/packages/agents/*/agent.yaml`` and any ecosystem agents) — declared
    ``capabilities``.

For each declared capability it produces a :class:`~modules.capability_expression.contract.StaticEvidence`
record. This is deliberately the *honest, coarse* baseline: file evidence can establish that a
capability is **declared** and **wired into the platform's configured intent** (some job/agent uses
it, some tool is bound to it) — but it can never establish that the capability is *proven*. So the
strongest static verdict is ``wired``; ``proven_once`` / ``proven_reliable`` require runtime
evidence, which the telemetry pass (later) supplies.

Its most useful immediate output is the **orphan** set: capabilities declared in the taxonomy that
no job or agent references and no tool is bound to — names without a referent, which the census
should stop counting as real capabilities.
"""

from __future__ import annotations

import glob
import os
from pathlib import Path
from typing import Dict, Iterable, List

import yaml

from .contract import StaticEvidence

# modules/capability_expression/static_evidence.py -> parents[2] == repo root (/app in containers).
_REPO_ROOT = Path(__file__).resolve().parents[2]
_TAXONOMY_REL = "imports/packages/platform/system/capability_taxonomy.yaml"
_JOB_GLOB = "imports/packages/jobs/*/job.yaml"
_AGENT_GLOBS = (
    "imports/packages/agents/*/agent.yaml",
    "imports/packages/platform/ecosystems/*/agents/*.yaml",
)


def load_taxonomy_capabilities(taxonomy_path: Path) -> List[str]:
    """Flatten the taxonomy YAML to a sorted list of ``category.action`` capability ids."""
    data = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8")) or {}
    caps: List[str] = []
    for category, actions in data.items():
        if not isinstance(actions, dict):
            continue
        for action in actions:
            caps.append(f"{category}.{action}")
    return sorted(caps)


def declaration_matches(declaration: str, capability_id: str) -> bool:
    """Does a declared/required capability token cover a concrete capability id?

    Mirrors the taxonomy's matching rules so wildcard and category-level declarations are credited:
      * exact:     ``content.summarize`` matches ``content.summarize``
      * wildcard:  ``content.*`` matches ``content.summarize``
      * category:  ``content`` matches any ``content.*``
      * global:    ``*`` matches everything
    """
    if declaration == "*":
        return True
    if declaration == capability_id:
        return True
    if declaration.endswith(".*") and capability_id.startswith(declaration[:-1]):
        return True
    if "." not in declaration and capability_id.split(".", 1)[0] == declaration:
        return True
    return False


def _read_yaml(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except Exception:
        return {}


def _as_str_list(value) -> List[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def build_static_evidence(repo_root: Path | None = None) -> Dict[str, StaticEvidence]:
    """Build the per-capability :class:`StaticEvidence` map from the committed package files."""
    root = repo_root or _REPO_ROOT
    capabilities = load_taxonomy_capabilities(root / _TAXONOMY_REL)

    # Gather declarations: each is (set-of-declared-tokens, tools-bound-by-this-source).
    # Jobs contribute both their required_capabilities and the tools that fulfil them; agents
    # contribute only declared capabilities (their tools arrive via jobs).
    job_decls: List[tuple[List[str], List[str]]] = []
    for job_path in glob.glob(str(root / _JOB_GLOB)):
        job = _read_yaml(job_path)
        required = _as_str_list(job.get("required_capabilities"))
        policy = job.get("tool_policy") if isinstance(job.get("tool_policy"), dict) else {}
        tools = _as_str_list(policy.get("always_include"))
        if required:
            job_decls.append((required, tools))

    agent_decls: List[List[str]] = []
    for pattern in _AGENT_GLOBS:
        for agent_path in glob.glob(str(root / pattern)):
            agent = _read_yaml(agent_path)
            declared = _as_str_list(agent.get("capabilities"))
            if declared:
                agent_decls.append(declared)

    evidence: Dict[str, StaticEvidence] = {}
    for cap in capabilities:
        code_sites = 0
        tools: set[str] = set()
        for required, job_tools in job_decls:
            if any(declaration_matches(tok, cap) for tok in required):
                code_sites += 1
                tools.update(job_tools)
        for declared in agent_decls:
            if any(declaration_matches(tok, cap) for tok in declared):
                code_sites += 1
        evidence[cap] = StaticEvidence(
            declared=True,
            implementing_tools=len(tools),
            code_sites=code_sites,
            has_tests=False,  # not derivable from package files; the code-scan pass fills this later
        )
    return evidence


def summarize_static(evidence: Dict[str, StaticEvidence]) -> dict:
    """Aggregate the evidence map into the honest static headline: built vs orphaned."""
    orphans = sorted(cap for cap, ev in evidence.items() if not ev.is_built)
    total = len(evidence)
    return {
        "total": total,
        "built": total - len(orphans),
        "orphaned": len(orphans),
        "orphans": orphans,
    }


def iter_orphans(evidence: Dict[str, StaticEvidence]) -> Iterable[str]:
    """Capabilities declared in the taxonomy that nothing references — the launch-relevant gap."""
    return (cap for cap, ev in evidence.items() if not ev.is_built)
