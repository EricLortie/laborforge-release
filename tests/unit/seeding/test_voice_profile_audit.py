from modules.seeding.voice_profile_audit import audit_seed_voice_profiles


def test_voice_profile_audit_warns_for_user_facing_agent_without_profile(tmp_path):
    agent_dir = tmp_path / "agents" / "concierge"
    agent_dir.mkdir(parents=True)
    (agent_dir / "agent.yaml").write_text(
        """
name: Concierge
slug: concierge
persona: Helpful front desk agent.
instructions: Answer clearly.
enabled: true
access_policy:
  listed: true
  access_level: public
  chat_policy: authenticated
""".strip(),
        encoding="utf-8",
    )

    report = audit_seed_voice_profiles(tmp_path)

    assert report.status == "warn"
    assert report.checked_agents == 1
    assert report.user_facing_agents == 1
    assert any(f.code == "VOICE_PROFILE_MISSING" and f.level == "warning" for f in report.findings)


def test_voice_profile_audit_accepts_structured_profile(tmp_path):
    agent_dir = tmp_path / "agents" / "edge"
    agent_dir.mkdir(parents=True)
    (agent_dir / "agent.yaml").write_text(
        """
name: EDGE
slug: edge
persona: Implementation agent.
instructions: Ship working code.
public_description: Engineer for implementation work.
enabled: true
access_policy:
  listed: true
  access_level: public
  chat_policy: authenticated
voice_profile:
  archetype: laconic_engineer
  tone:
    directness: high
    verbosity: low
  diction:
    prefer:
      - Implemented.
      - Fixed.
    avoid:
      - Certainly.
  examples:
    - user: Can you check the bug?
      assistant: Found it. Null guard fails before validation.
""".strip(),
        encoding="utf-8",
    )

    report = audit_seed_voice_profiles(tmp_path)

    assert report.status == "pass"
    assert report.checked_agents == 1
    assert report.user_facing_agents == 1
    assert report.agents_with_voice_profile == 1
    assert report.findings == []
