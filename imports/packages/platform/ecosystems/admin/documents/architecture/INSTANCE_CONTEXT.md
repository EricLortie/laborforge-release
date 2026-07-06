# Instance Context

*The text that tells every agent which LaborForge instance it's running on.*

## Why this exists

Every agent on LaborForge runs against a specific physical deployment — a
developer laptop, a staging GCP cluster, the production federation node in
us-east-1. Agents need to know which instance they're on so they can:

- Frame communication correctly ("data may be reset" on dev; "production impact" on prod)
- Decide whether dev-only capabilities like `computer_control` are available
- Present the right federation identity to peers
- Distinguish test users from real ones
- Apply appropriate risk thresholds for destructive operations

If we baked this into agent YAML, every instance would need its own fork of
every agent. Instead, instance context is **one file per deployment**,
injected at prompt-assembly time.

## Where it lives

```
imports/packages/platform/system/instance_config.yaml
```

This YAML is the single source of truth. It is read by
`modules/conversations/instance_context.py` and rendered as the
`instance_context` section of every agent's system prompt — regardless of
which ecosystem or agent is responding.

## What goes in it

### Instance identity
The name, type (`dev | staging | prod`), base URL, and a short
description in natural language that agents can quote directly in
user-facing responses. Example:

> This is a development instance. Data may be reset frequently.
> Not for production use.

### Federation identity
How this instance introduces itself to peer instances — the federation
tier (`development | trusted | public`), whether federation is enabled,
trust configuration.

### Capabilities
What's physically available on this deployment:

- `computer_control` (dev only — sandboxed VM with screen access)
- `vm_provisioning` (dev only — ephemeral Docker sandboxes)
- `video_production` (staging+ — large model quotas)
- `federation` (prod only — accepts inbound federation requests)
- `browser_automation` (local only — no headless browser in prod)

Agents consult this list before suggesting a capability or attempting
a tool call.

### Behavioral framing
Per-instance tone. Dev adds cues like "this is a playground, it's okay
to experiment". Prod adds cues like "production impact — escalate
destructive operations".

## Instance tiering and federation identity

Each deployment declares how it presents to agents and peers in
`imports/packages/platform/system/instance_config.yaml`:

- `instance.type` — `dev | staging | prod`
- `federation.tier` — `development | trusted | public` (dev stacks are typically not implicitly trusted by prod)
- Capability flags — what physical features exist on this install

See [PROTOCOL_STACK.md](PROTOCOL_STACK.md) and [FEDERATION_SYSTEM.md](FEDERATION_SYSTEM.md) for how instance cards and trust levels compose with A2A and federation APIs.

## How it enters the prompt

The prompt assembly order (see `PROMPT_COMPOSITION.md`) places
`instance_context` in section 2 — right after the platform prompt and
before the ecosystem prompt:

```
platform_prompt         (admin ecosystem's system_prompt)
instance_context        ← this doc's subject
ecosystem_prompt        (current ecosystem's description)
ecosystem_system_delta  (tenant-specific override, usually empty)
ecosystem_resources
agent_instructions
... (17 more sections)
```

Because it's a stable section near the top, it participates in
prompt caching — OpenAI/Anthropic/OpenRouter cache the first N tokens
of every request, and `instance_context` rarely changes, so it's
effectively free after the first turn of a conversation.

## What DOES NOT belong here

Do not put the following in `instance_config.yaml`:

- **Per-agent behavior.** Goes in agent YAML.
- **Per-ecosystem narrative.** Goes in ecosystem YAML's `ecosystem_prompt`.
- **Secrets.** API keys live in `config/api_keys.yaml`; credentials use
  `UnifiedCredentialService`.
- **Tool lists.** Tool availability comes from MCP discovery + job policies.
- **Version strings that change per deploy.** Use the version service.

If you're tempted to add something that changes per user, per agent, or
per conversation — it does not belong in instance context.

## Deployment workflow

1. **Each deployment has its own** `instance_config.yaml`. Dev, staging,
   and prod are three separate files checked into their respective
   deployment branches or environment configs.
2. **On API boot**, `instance_context.py` loads the YAML and caches the
   rendered text in-process. Changes require an API restart (or a
   reload signal).
3. **On every chat turn**, the cached text is injected into section 2
   without re-parsing.
4. **Capability flags feed two places**: the prompt text (so agents know
   what's available) AND the `mcp_environment_profiles.py` seed (so the
   actual MCP instances are provisioned to match).

Keep those two in sync. If `capabilities.computer_control: true` but the
`computer_control` MCP server isn't seeded for the current env profile,
agents will propose it and then tool calls will fail.

## Verification

After editing `instance_config.yaml`:

```bash
# Reload instance context without full API restart
docker compose -f docker/docker-compose.dev.yml restart api

# Verify via prompt debugger
# (any agent will show the current instance_context in section 2)
```

Via the MCP admin server:

```
analyze_conversation(conversation_id=N, include_prompt_analysis=True)
```

This returns `prompt_analysis.sections_raw.instance_context` — the exact
text every agent in that conversation saw.

## Related

- `modules/conversations/instance_context.py` — loader/renderer
- `modules/mcp_environment_profiles.py` — capability-to-MCP-instance mapping
- `PROMPT_COMPOSITION.md` — where `instance_context` sits in the 21-section prompt
- `SECURITY_MODEL.md` — why instance identity matters for federation trust
