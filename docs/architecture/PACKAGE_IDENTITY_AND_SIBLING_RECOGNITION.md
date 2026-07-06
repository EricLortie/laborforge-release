# Package Identity and Cross-Instance Sibling Recognition

## Problem Statement

When the same LaborForge platform package (e.g., `platform/ecosystems/admin`) is seeded on multiple instances (dev, staging, prod), the resulting entities have no way to recognize their relationship. Each instance creates independent ecosystems/agents that happen to share the same slug but have no formal linkage.

This limits federation capabilities:
- Agents can't recognize "you're my counterpart on prod"
- No mechanism to sync configuration between siblings
- No trust escalation based on shared origin
- Version history is instance-local with no cross-instance awareness

## Implementation (Minimal Approach)

We use a single `canonical_id` field to provide cross-instance identity recognition without over-engineering.

### Canonical ID Field

Added to all versioned entities (Ecosystem, Agent, Skill, JobTemplate, LangGraphWorkflow, MCPServerDefinition, SystemPromptTemplate):

```python
canonical_id = Column(String(512), nullable=True, index=True)
# Cross-instance identity: "{package_path}:{slug}"
```

### Format

```
{package_path}:{identifier}
```

Examples:
- `platform/ecosystems/admin:admin` - Admin ecosystem
- `platform/ecosystems/laborforge:laborforge` - LaborForge brand ecosystem
- `agents/researcher:researcher` - Standalone researcher agent package
- `jobs/content-engager:content-engager` - Content engager job package

### How It's Set

During YAML seeding:
1. `YAMLImporter` adds `_source_path` to loaded data based on file location
2. `YAMLSeeder` computes `canonical_id = f"{_source_path}:{slug}"`
3. Services (`EcosystemService`, `AgentService`) store it during create/upsert

### Integration Points

1. **Entity Versioning** - `canonical_id` included in `SNAPSHOT_FIELDS` for all entity types
2. **Federation** - Agents can compare `canonical_id` to recognize siblings on other instances
3. **Tags** - Existing tag system (`admin`, `laborforge`, `platform`) complements `canonical_id` for categorization

### Use Cases

**Sibling Recognition:**
```
Agent A (dev): "My canonical_id is agents/researcher:researcher"
Agent B (prod): "Mine too - we're siblings from the same package!"
```

**Trust Escalation:**
```python
if local_agent.canonical_id == remote_agent.canonical_id:
    # Same package origin - elevated trust
    trust_level += 0.2
```

**Configuration Sync (Future):**
```
"Push my version to sibling on prod"
→ Match by canonical_id, transfer EntityVersion
```

## Database Schema

Migration adds to 7 tables:
- `ecosystems.canonical_id`
- `agents.canonical_id`
- `skills.canonical_id`
- `job_templates.canonical_id`
- `langgraph_workflows.canonical_id`
- `mcp_server_definitions.canonical_id`
- `system_prompt_templates.canonical_id`

All indexed for fast lookup.

## Existing Systems Not Duplicated

**Tags** remain for:
- Job assignment patterns (`match_tags: [operations, governance]`)
- Ecosystem affiliation (`admin`, `laborforge`, `the-lofts`, `platform`)
- Functional categorization

**EntityVersion** already handles:
- Cross-instance sync via `source_instance_id`, `source_version_id`
- Config deduplication via `config_hash`
- Deployment state via `workspace`, `is_active`

`canonical_id` adds **identity recognition** without duplicating these capabilities.

## Future Extensions

When federation matures, `canonical_id` enables:
- **Sibling Discovery**: MCP tool to find entities with matching canonical_id on peer instances
- **Cross-Instance Sync**: Push/pull versions between siblings
- **Trust Bonuses**: Elevated trust for agents with same canonical_id

These are not implemented yet but the foundation is in place.

## Related Documentation

- `docs/architecture/ENTITY_VERSIONING.md`
- `docs/architecture/FEDERATION_PROTOCOL.md`
- `imports/CLAUDE.md` (package structure)
- `imports/packages/platform/system/agent_tag_taxonomy.yaml`
