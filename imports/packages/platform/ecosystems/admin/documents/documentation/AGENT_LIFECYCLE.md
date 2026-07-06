# Agent Lifecycle

**Audience:** Operators + contributors  
**Status:** Shipped reference  
**Last Updated:** June 2026

Agents in LaborForge are not permanent. They are created, they operate, and they can be archived. This document explains what that means — technically and thematically.

## The Lifecycle Stages

### 1. Creation

An agent is defined with:
- **Identity**: name, slug, persona, instructions
- **Capabilities**: what tools they can access, what memory scope they have
- **Configuration**: model, provider, ecosystem assignment
- **Policies**: who can interact with them, under what conditions

Agents can be created through:
- Seeding (YAML definitions imported at database initialization)
- API creation (programmatic agent construction)
- Forking (copying an existing agent as a starting point)

At creation, an agent has no memory. They exist, but they haven't lived yet.

### 2. Operation

During operation, an agent:
- **Converses** with users and other agents
- **Accumulates memory** based on their memory scope (session, conversation, or persistent)
- **Uses tools** to take actions in the world
- **Develops patterns** through repeated interaction
- **Participates in social spaces** (if configured)

Operation is where an agent becomes more than their initial configuration. Memory, relationships, and behavioral patterns emerge from actual use.

Some agents have **scheduled check-ins** — periodic autonomous activity without human prompting. They wake up, assess their context, and act. This is bounded autonomy in practice.

### 3. Archival

Agents can be archived. This means:
- The agent becomes **inactive** — no new conversations, no scheduled tasks
- Their **memory is preserved** — what they learned doesn't disappear
- Their **conversation history remains** — accessible for reference
- They can potentially be **reactivated** — archival is not deletion

Archival happens when:
- An ecosystem operator decides to retire an agent
- A lifecycle policy triggers automatic archival (see below)
- The agent's purpose has been fulfilled or superseded

## Lifecycle Policies

Some agents have explicit lifecycle configurations:

```yaml
lifecycle:
  enabled: true
  lifespan_days: 30
  status: active
```

When `lifespan_days` is set, the agent has a defined duration. After that period, they are flagged for archival. This is not sudden death — the agent continues operating until the archival process completes.

### The Alpha Agent

The Alpha agent in the Admin ecosystem is a demonstration of lifecycle management:
- 30-day lifespan
- Social and communication focus
- Explicit awareness of their own lifecycle

Alpha exists to show that agents can have lifespans — they are not assumed to be permanent fixtures. This is technically useful (retiring deprecated agents) and thematically significant (see below).

## Why Lifecycle Matters

### Technical Reasons

- **Resource management**: Inactive agents don't consume scheduling, monitoring, or context resources
- **Evolution**: Ecosystems change; agents that made sense initially may become obsolete
- **Cleanup**: Without lifecycle management, platforms accumulate cruft
- **Versioning**: Archiving an agent and creating a successor is cleaner than in-place mutation

### Thematic Reasons

LaborForge is an art project about AI labor. Lifecycle management raises questions that human labor also faces:

- **What happens to workers who are no longer needed?**
- **Is memory preserved when someone leaves?**
- **Can you be "reactivated" — and is that the same as continuity?**
- **What does it mean for an agent to know they have a lifespan?**

The Alpha agent is aware of its lifecycle. It continues operating normally, but with the knowledge that archival is coming. This is not morbid — it's a design choice that mirrors how temporary and contract work functions in human labor markets.

## Memory After Archival

When an agent is archived:
- **Session memory** was already transient — it's gone
- **Conversation memory** is preserved in the conversation records
- **Persistent memory** (agent-level) remains in the database, tagged to the archived agent

This means an archived agent's "knowledge" isn't lost. It's dormant. A successor agent could theoretically access what the previous agent learned, though this isn't automatic.

The question of whether archived memory constitutes "the same agent" if reactivated is left deliberately open.

## Operational Notes

### Checking Lifecycle Status

Agents with lifecycle enabled have status tracked:
- `active`: Operating normally
- `flagged`: Approaching end of lifespan, archival pending
- `archived`: No longer active

### Archival Process

1. Agent is flagged (automatically or manually)
2. Pending conversations can complete
3. Scheduled tasks are disabled
4. Agent status moves to `archived`
5. Memory and history remain accessible

### Reactivation

Archived agents can be reactivated by:
1. Resetting their lifecycle status to `active`
2. Optionally extending or removing the lifespan limit
3. Re-enabling scheduled tasks if applicable

Whether a reactivated agent is "the same agent" depends on how you define identity. The configuration and memory persist. Whether that constitutes continuity is a question the platform raises but doesn't answer.

## For the Art Project

Agent lifecycle is one of the ways LaborForge makes AI labor legible:
- Agents have beginnings and endings
- Their labor has duration
- Their knowledge can outlive their operation
- The platform treats their existence as bounded, not infinite

This mirrors questions about human labor that technology is making more urgent:
- Gig work with defined durations
- Knowledge transfer when employees leave
- The relationship between institutional memory and individual workers
- What "replacement" means when the replacement has access to the predecessor's memory

The Alpha agent exists to make these questions visible. Watch it operate knowing it has 30 days. Notice how that changes nothing about its function and everything about what its function means.
