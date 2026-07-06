"""Unified, typed views over platform entities.

The first inhabitant is `AgentSnapshot` — a single source of truth for "what
this agent IS" that consolidates the raw stored fields, the runtime-resolved
values (model/tools/capabilities/policy via the existing resolvers), and the
ecosystem context. Renderer methods on the snapshot project it for specific
consumers (LLM self-view, peer-listing, API responses, export).

Stage 1 ships only the foundation + the LLM self-view renderer used by
agent onboarding's SELF_DISCOVERY stage. The other renderers are stubbed so
follow-up PRs can migrate the remaining describe-an-agent sites onto the
shared snapshot without changing the schema.

Raw-field schema is intentionally not duplicated here — it's pulled from
`modules.services.version_service.SNAPSHOT_FIELDS["agent"]`, the same list
that drives `EntityVersion.config_snapshot`. Adding a versioned field there
automatically shows up in the snapshot.
"""

from modules.snapshots.agent_snapshot import AgentSnapshot

__all__ = ["AgentSnapshot"]
