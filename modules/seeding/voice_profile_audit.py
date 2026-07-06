"""
Static launch audit for seeded agent voice profiles.

The audit runs before a database reset/seed and inspects YAML packages directly.
It is intentionally provider-agnostic: lexical voice readiness is separate from
TTS provider/model/voice settings.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from modules.agents.voice_profile import normalize_voice_profile


DEFAULT_SEED_ROOT = Path("imports/packages")


@dataclass
class VoiceProfileAuditFinding:
    level: str
    code: str
    path: str
    agent_slug: str
    message: str
    remediation: Optional[str] = None


@dataclass
class VoiceProfileAuditReport:
    checked_agents: int = 0
    user_facing_agents: int = 0
    agents_with_voice_profile: int = 0
    findings: List[VoiceProfileAuditFinding] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(f.level == "error" for f in self.findings):
            return "fail"
        if any(f.level == "warning" for f in self.findings):
            return "warn"
        return "pass"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "checked_agents": self.checked_agents,
            "user_facing_agents": self.user_facing_agents,
            "agents_with_voice_profile": self.agents_with_voice_profile,
            "findings": [asdict(f) for f in self.findings],
        }


def audit_seed_voice_profiles(seed_root: Path | str = DEFAULT_SEED_ROOT) -> VoiceProfileAuditReport:
    """Audit all seeded agent YAML files for launch-ready lexical voice data."""
    root = Path(seed_root)
    report = VoiceProfileAuditReport()

    for agent_path in _iter_agent_yaml_paths(root):
        report.checked_agents += 1
        agent_data = _load_yaml(agent_path)
        slug = str(agent_data.get("slug") or agent_path.stem or agent_path.parent.name)
        settings = agent_data.get("settings") if isinstance(agent_data.get("settings"), dict) else {}
        voice_profile = agent_data.get("voice_profile")
        if voice_profile is None:
            voice_profile = settings.get("voice_profile")

        access_policy = agent_data.get("access_policy") if isinstance(agent_data.get("access_policy"), dict) else {}
        user_facing = _is_user_facing(agent_data, access_policy)
        if user_facing:
            report.user_facing_agents += 1

        if voice_profile is None:
            level = "warning" if user_facing else "info"
            report.findings.append(
                VoiceProfileAuditFinding(
                    level=level,
                    code="VOICE_PROFILE_MISSING",
                    path=str(agent_path),
                    agent_slug=slug,
                    message="Agent has no structured voice_profile.",
                    remediation="Add voice_profile to agent.yaml for launch-facing agents, or mark the agent as non-chat/internal.",
                )
            )
        else:
            try:
                normalized = normalize_voice_profile(voice_profile)
                if normalized:
                    report.agents_with_voice_profile += 1
                _add_quality_findings(report, agent_path, slug, normalized or {}, user_facing)
            except Exception as exc:
                report.findings.append(
                    VoiceProfileAuditFinding(
                        level="error",
                        code="VOICE_PROFILE_INVALID",
                        path=str(agent_path),
                        agent_slug=slug,
                        message=str(exc),
                        remediation="Conform voice_profile to the structured agent voice contract.",
                    )
                )

        if user_facing and not agent_data.get("public_description"):
            report.findings.append(
                VoiceProfileAuditFinding(
                    level="warning",
                    code="PUBLIC_DESCRIPTION_MISSING",
                    path=str(agent_path),
                    agent_slug=slug,
                    message="Launch-facing agent has no public_description.",
                    remediation="Add public_description so discovery/profile copy does not rely on internal persona.",
                )
            )

    return report


def _iter_agent_yaml_paths(root: Path) -> List[Path]:
    candidates = []
    candidates.extend(root.glob("agents/*/agent.yaml"))
    candidates.extend(root.glob("platform/ecosystems/*/agents/*.yaml"))
    candidates.extend(root.glob("integrations/*/agents/*.yaml"))
    candidates.extend(root.glob("templates/agents/*.yaml"))
    return sorted({path for path in candidates if path.exists()})


def _load_yaml(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return data if isinstance(data, dict) else {}


def _is_user_facing(agent_data: Dict[str, Any], access_policy: Dict[str, Any]) -> bool:
    if agent_data.get("enabled") is False:
        return False
    chat_policy = access_policy.get("chat_policy") or agent_data.get("chat_policy")
    access_level = access_policy.get("access_level") or agent_data.get("access_level")
    listed = access_policy.get("listed", agent_data.get("listed"))
    if chat_policy in {"authenticated", "rate_limited", "open", "members_only"}:
        return True
    if access_level in {"public", "authenticated", "members"}:
        return True
    return bool(listed)


def _add_quality_findings(
    report: VoiceProfileAuditReport,
    agent_path: Path,
    slug: str,
    voice_profile: Dict[str, Any],
    user_facing: bool,
) -> None:
    if not user_facing:
        return

    if not voice_profile.get("archetype"):
        report.findings.append(
            VoiceProfileAuditFinding(
                level="warning",
                code="VOICE_ARCHETYPE_MISSING",
                path=str(agent_path),
                agent_slug=slug,
                message="Launch-facing voice_profile has no archetype.",
                remediation="Add a short archetype such as laconic_engineer or forensic_editorial.",
            )
        )

    if not voice_profile.get("examples"):
        report.findings.append(
            VoiceProfileAuditFinding(
                level="warning",
                code="VOICE_EXAMPLES_MISSING",
                path=str(agent_path),
                agent_slug=slug,
                message="Launch-facing voice_profile has no examples.",
                remediation="Add at least one concise user/assistant example to stabilize style across models.",
            )
        )

    diction = voice_profile.get("diction") or {}
    if not diction.get("prefer") and not diction.get("avoid"):
        report.findings.append(
            VoiceProfileAuditFinding(
                level="info",
                code="VOICE_DICTION_LIGHT",
                path=str(agent_path),
                agent_slug=slug,
                message="Voice profile does not specify preferred or avoided diction.",
                remediation="Add prefer/avoid lists when the agent needs a strongly distinct output voice.",
            )
        )


def main() -> None:
    report = audit_seed_voice_profiles()
    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
