"""
Capability-gate tests.

Cover `modules.memory.capability_gate.enforce_write_capability`, which is
called from the MCP save_agent_memory tool to stop non-privileged agents from
writing institutional memories. The gate's resolution order is:

  1. agent.settings.memory.* (per-agent override)
  2. ecosystem.settings.memory.agent_capabilities[slug]
  3. role-slug heuristic (historian/strategist/admin/manager/…)
  4. platform default (personal only)

Tests exercise each layer and confirm that denials raise
`MemoryCapabilityError` with a useful message.
"""
from __future__ import annotations

import pytest

from modules.memory.capability_gate import (
    MemoryCapabilityError,
    enforce_write_capability,
    resolve_memory_capabilities,
    infer_requested_capability,
)


class TestCapabilityGate:
    def test_personal_write_always_allowed(self, admin_db, ecosystem, plain_agent):
        caps = enforce_write_capability(
            admin_db,
            ecosystem_id=ecosystem.id,
            agent_id=plain_agent.id,
            requested_capability="personal",
        )
        assert caps["write_personal"] is True

    def test_plain_agent_cannot_write_institutional(
        self, admin_db, ecosystem, plain_agent,
    ):
        with pytest.raises(MemoryCapabilityError) as excinfo:
            enforce_write_capability(
                admin_db,
                ecosystem_id=ecosystem.id,
                agent_id=plain_agent.id,
                requested_capability="institutional",
            )
        msg = str(excinfo.value).lower()
        assert "institutional" in msg
        assert "agent" in msg  # points at the fix location

    def test_historian_slug_heuristic_allows_institutional(
        self, admin_db, ecosystem, historian_agent,
    ):
        """`the-historian` slug is on the INSTITUTIONAL_WRITE_ROLES list."""
        caps = enforce_write_capability(
            admin_db,
            ecosystem_id=ecosystem.id,
            agent_id=historian_agent.id,
            requested_capability="institutional",
        )
        assert caps["write_institutional"] is True

    def test_agent_settings_override_grants_institutional(
        self, admin_db, ecosystem, plain_agent,
    ):
        """
        Per-agent override takes priority over the role heuristic. Without
        the `the-historian` slug, plain_agent can still be granted
        institutional write via `agent.settings.memory.write_institutional`.
        """
        from modules.models import Agent

        agent = admin_db.query(Agent).filter(Agent.id == plain_agent.id).first()
        agent.settings = {"memory": {"write_institutional": True}}
        admin_db.add(agent)
        admin_db.commit()

        caps = enforce_write_capability(
            admin_db,
            ecosystem_id=ecosystem.id,
            agent_id=plain_agent.id,
            requested_capability="institutional",
        )
        assert caps["write_institutional"] is True

    def test_ecosystem_level_agent_map_grants_procedural(
        self, admin_db, ecosystem, plain_agent,
    ):
        """
        ecosystem.settings.memory.agent_capabilities.<slug> is the second tier
        of override after per-agent. Set procedural=true for plain-tester.
        """
        from modules.models import Ecosystem

        eco = admin_db.query(Ecosystem).filter(Ecosystem.id == ecosystem.id).first()
        settings = dict(eco.settings or {})
        mem_cfg = dict(settings.get("memory") or {})
        mem_cfg["agent_capabilities"] = {
            plain_agent.slug: {"write_procedural": True}
        }
        settings["memory"] = mem_cfg
        eco.settings = settings
        admin_db.add(eco)
        admin_db.commit()

        caps = enforce_write_capability(
            admin_db,
            ecosystem_id=ecosystem.id,
            agent_id=plain_agent.id,
            requested_capability="procedural",
        )
        assert caps["write_procedural"] is True

    def test_agent_id_none_bypasses_gate(self, admin_db, ecosystem):
        """
        Admin-initiated writes (user via admin UI, no agent_id) are not
        subject to per-agent capability checks — caller is responsible for
        auth. The gate returns a permissive caps dict.
        """
        caps = enforce_write_capability(
            admin_db,
            ecosystem_id=ecosystem.id,
            agent_id=None,
            requested_capability="institutional",
        )
        assert caps["write_institutional"] is True

    def test_unknown_capability_raises(self, admin_db, ecosystem, plain_agent):
        with pytest.raises(MemoryCapabilityError):
            enforce_write_capability(
                admin_db,
                ecosystem_id=ecosystem.id,
                agent_id=plain_agent.id,
                requested_capability="nuclear_launch_codes",
            )

    def test_infer_requested_capability_mapping(self):
        assert infer_requested_capability() == "personal"
        assert infer_requested_capability(is_institutional=True) == "institutional"
        assert infer_requested_capability(memory_type="procedural_rule") == "procedural"
        # is_institutional wins over memory_type.
        assert infer_requested_capability(
            is_institutional=True, memory_type="procedural_rule",
        ) == "institutional"
