# Operating-Mode Context Defaults (public / private)

How an agent gets a **default operating mode** per conversation — without anyone
setting one explicitly — based on whether the turn is public or private, cascading
from the platform through the ecosystem to the agent. This is the seed → cascade →
resolve path that turns the [operating-modes](AGENT_MODES_AND_RESUMPTION_KEYSTONE.md)
machinery from "available but dormant" into "applied by default."

> TL;DR: a **public/anonymous** chat boots into a constrained, **pinned** read-only-ish
> posture (defense-in-depth against prompt injection from untrusted visitors + cost
> containment); an **authenticated/member** chat gets the full surface (trusted). The
> mechanism is global; activation is **opt-in per ecosystem**.

## Resolution precedence

`operating_mode_resolver.resolve_operating_mode(db, agent, conversation_metadata, conversation)`
runs at the start of every turn (tool scoping in `graph_factory`, cost tagging in
`graph_executor`, posture in `unified_prompt_builder`). Most-specific wins:

1. **Explicit** — `conversation_metadata["operating_mode"]` (the UI composer selector,
   C-1 supervisor orchestration, or a C-2 approved escalation). Always wins.
2. **Agent default** — `agent.settings["mode_policy"]["default"]` (B-2 boot mode), if the
   agent declares one.
3. **Context default** *(new)* — when `conversation` is supplied: the ecosystem's
   public-vs-private default, via `resolve_context_default_mode` →
   `CascadingConfigManager.get_operating_modes_config`.
4. **None** — no mode, full tool surface.

Backward-compatible: a caller that does not pass `conversation` gets only layers 1–2
(the original behavior).

## Public vs private detection

`resolve_context_default_mode` reads the context off the conversation object
(`_is_public_context`). A turn is **public** when:

- `conversation_metadata["guest_session_id"]` is set — an **anonymous visitor** is
  driving the turn (the public chat bubble). The unambiguous signal.
- **or** `conversation.access_level == "public"` — a world-readable conversation.

Everything else — `private`, `participants`, `ecosystem`, and **`authenticated`**
(a logged-in non-member) — is treated as **private/trusted**.

**Why this is safe for autonomous work:** on the live platform, agent-driven autonomous
conversations (`journal`, `workflow`, `agent-agent`) are created `private`; only genuine
user-facing chats (`user-agent`) and public social surfaces are `public`. So a public
default constrains *visitor-facing* turns, not an agent's private autonomous work. (See
"Widening" for the one caveat — ecosystems that make agent **social-room / group**
conversations public.)

## The cascade — where each layer lives

| Layer | Declared in | Stored / read |
|-------|-------------|---------------|
| Platform baseline | `CascadingConfigManager.get_operating_modes_config` (hardcoded) | the Defaults layer |
| Ecosystem override | top-level `operating_modes:` block in `ecosystem.yaml` | `ecosystems.settings["operating_modes"]` (lifted at seed by `yaml_seeder`, like `resource_management`) |
| Agent override | `mode_policy:` under an `agent.yaml` `settings:` block | `agents.settings["mode_policy"]` |

`get_operating_modes_config` deep-merges ecosystem → admin → platform, so a tenant can
override a single field (e.g. just `default_public.mode`) and inherit the rest (e.g.
`pinned`). A value is `{"mode": <slug|null>, "pinned": <bool>}` or a bare slug string;
`mode: null` means "no constraint" (full surface).

## Platform baseline is inert (opt-in rollout)

The hardcoded baseline is **`default_public: {mode: null}` / `default_private: {mode: null}`** —
i.e. **nothing changes** until an ecosystem opts in. This makes the rollout per-ecosystem
("enable one first, then widen") rather than a global flip. The launch's first rollout is
the **`eric`** ecosystem (`default_public: converse, pinned`).

## Security properties

- **Public is pinned.** The public default carries `pinned: true`, so a prompt-injected
  public agent cannot escape into a wider mode. (Backed by `is_mode_pinned`'s third
  source — a pinned context default.)
- **Asymmetric fail-safe.** If a *configured* public mode is missing or forbidden for the
  agent, the resolver floors at `PUBLIC_FAILSAFE_MODE` (`investigate`, read-only, pinned)
  — a misconfiguration never *widens* a public agent. Private (and *unconfigured* public)
  fail open: no mode, full surface.

## Choosing a public mode

The constrained-to-open spectrum for `default_public.mode` (an agent's own reply is
intrinsic to the turn — not a tool — so it can always answer the visitor, even read-only):

| Mode | Surface | Use for |
|------|---------|---------|
| `investigate` | read-only (the fail-safe floor) | pure Q&A / lookup public agents; maximum injection safety |
| `converse` | read + reply-in-thread + escalate/approve to a human | **recommended** public default — bounded but useful (intake, support, gatekeeper) |
| `respond` | read + full direct communication (message, notify, contact, forward) | public agents that must route/contact broadly; least restrictive |

`respond` is intentionally *not* the floor — it can message other agents and arbitrary
people, which an untrusted visitor should not be able to drive.

## Authoring — opt an ecosystem in

Add a top-level block to the ecosystem's `ecosystem.yaml` (the seeder lifts it into
`settings`):

```yaml
operating_modes:
  default_public:
    mode: converse      # investigate | converse | respond | null
    pinned: true        # public should stay pinned (can't be escaped)
  # default_private:    # usually omitted — inherits the inert baseline (full surface)
  #   mode: null
```

Per-agent override (a specific agent always boots a mode regardless of context) goes in
`agent.yaml`:

```yaml
settings:
  mode_policy:
    default: investigate
    pinned: [investigate]   # optional: also pin it
```

Both take effect on the next **reset/seed** (config is seed-time; cascading reads the
seeded `settings`).

## Widening past the first ecosystem

When enabling more ecosystems, note the one caveat the autonomous-work analysis surfaced:
ecosystems that publish **agent social-room / supervised-group** conversations as
`access_level: public` (e.g. The Lofts) would have those agent-driven turns treated as
public too. For such ecosystems either (a) leave `default_public` unset, or (b) extend
`_is_public_context` to additionally gate on a user-facing `conversation_type` before
enabling. Eric's ecosystem has no such public agent-group activity, which is why it is the
safe first rollout.

## Observability

`graph_executor` already tags each cost record with the **resolved** mode, so once a
default is active, per-mode spend and activity show up in cost analytics for *all* turns —
including context-default ones (not just explicitly-set modes). That is the signal that
tells you whether the modes are being applied and whether they help.
