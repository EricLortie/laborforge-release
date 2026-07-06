# MCP Server Consolidation & Data Source Tools

## Overview

Reduce MCP container count from 42 to ~25 while adding new data source capabilities. This improves operational efficiency (less RAM, simpler deployment) and adds the "external data → report" agent workflow.

## Current State

- 42 MCP containers running
- ~8GB RAM for MCP servers alone
- Many small servers (2-5 tools each)
- No structured external API/database tools

## Target State

- ~25 MCP containers
- Data source tools for structured API access
- Cleaner domain boundaries
- Same tool availability to agents

---

## Phase 1: Data Source Tools in Search Server

### 1.1 Extend Search Server

**File:** `modules/mcp_servers/search/server.py`

Add 5 new tools alongside existing brave/tavily/wikipedia:

| Tool | Purpose |
|------|---------|
| `discover_data_source` | Find APIs/datasets for a topic |
| `inspect_source` | Get schema, endpoints, auth requirements |
| `fetch_page` | Get one page of results with cursor |
| `transform_data` | Filter/project/aggregate results |
| `aggregate_pages` | Summarize multi-page fetch progress |

### 1.2 Data Source Registry

**File:** `imports/packages/platform/system/data_sources.yaml`

Seed known public APIs:
- NOAA Climate Data
- OpenAlex (academic papers)
- Data.gov CKAN
- PubMed
- Census Bureau
- World Bank
- UN Data
- OpenStreetMap Nominatim

Registry schema:
```yaml
sources:
  - id: string           # Unique identifier
    name: string         # Human-readable name
    category: string     # environment, academic, government, etc.
    base_url: string     # API base URL
    spec_url: string?    # OpenAPI/Swagger spec if available
    auth:
      type: none | api_key | oauth
      header: string?    # Header name for API key
      signup_url: string? # Where to get credentials
    pagination:
      style: cursor | offset | page
      limit_param: string
      max_per_page: int
    rate_limit: string   # Human-readable rate limit
    tags: string[]       # For discovery matching
```

### 1.3 Fetch State Management

**File:** `modules/mcp_servers/search/fetch_state.py`

Track multi-page fetches within a session:
- Store fetch results temporarily (Redis, TTL 1 hour)
- Generate fetch_ids for aggregation
- Clean up on session end

### 1.4 Schema Discovery

**File:** `modules/mcp_servers/search/schema_discovery.py`

Introspect APIs:
- Parse OpenAPI/Swagger specs
- GraphQL introspection queries
- Probe common REST patterns
- Cache discovered schemas

### 1.5 Implementation Order

1. Add `discover_data_source` (registry lookup + web search fallback)
2. Add `inspect_source` (schema discovery)
3. Add `fetch_page` (single page fetch with cursor return)
4. Add `transform_data` (projection, filtering, grouping)
5. Add `aggregate_pages` (summarize fetched data)
6. Create data_sources.yaml with 10+ sources
7. Add seeding for data sources
8. Test with agent conversation

---

## Phase 2: Server Consolidation

### 2.1 Consolidation Map

| Keep | Merge Into It | Tools After |
|------|---------------|-------------|
| **search** | seo (2) | ~15 |
| **analytics** | reports (5) | ~15 |
| **admin** | — | 137 (unchanged) |
| **content** | — | 38 (unchanged) |
| **social** | — | 37 (unchanged) |
| **workflow** | — | 47 (unchanged) |
| **ontology** | — | 49 (unchanged) |
| **discovery** | registration (5) | ~35 |
| **diagnostics** | simulation (4) | ~35 |
| **memory** | — | 17 (unchanged) |
| **skills** | external_skills (7) | ~27 |
| **projects** | — | 20 (unchanged) |
| **collaboration** | human_interaction (6) | ~30 |
| **entity_management** | org_structure (12) | ~35 |
| **mcp_management** | — | 20 (unchanged) |
| **security** | — | 11 (unchanged) |
| **vector** | — | 15 (unchanged) |
| **versioning** | — | 15 (unchanged) |
| **terminal** | computer_control (4) | ~15 |
| **vm_provisioning** | — | 15 (unchanged) |
| **calendar** | communication (8), media (8) | ~25 |
| **browser** | — | 7 (unchanged) |
| **vision** | — | 5 (unchanged) |
| **federation** | — | 10 (unchanged) |
| **jobs** | — | 14 (unchanged) |
| **donations** | — (move to admin or keep) | 4 |
| **agent_control** | — | 8 (unchanged) |
| **ui_control** | — | 11 (unchanged) |
| **video_editing** | — | 16 (unchanged) |
| **claude_code** | — | 28 (unchanged) |
| **webmcp_gateway** | — | 5 (unchanged) |

### 2.2 Servers to Remove (Merge)

| Server | Tools | Merge Into | Rationale |
|--------|-------|------------|-----------|
| seo | 2 | search | Both external data/web |
| reports | 5 | analytics | Reports are analytics output |
| registration | 5 | discovery | User discovery includes registration |
| simulation | 4 | diagnostics | Testing/simulation is diagnostic |
| external_skills | 7 | skills | Same domain |
| human_interaction | 6 | collaboration | Human collab |
| org_structure | 12 | entity_management | Org is entity type |
| computer_control | 4 | terminal | Both local execution |
| communication | 8 | calendar | Scheduling + comms related |
| media | 8 | calendar | Rename to "comms" or keep calendar |

**Reduction:** 42 → 32 containers (10 removed)

### 2.3 Consolidation Process (Per Merge)

For each merge (e.g., seo → search):

1. **Copy tools to target server**
   - Move `@mcp_tool` decorated functions
   - Move supporting classes/helpers
   - Update imports

2. **Update tool registration**
   - Ensure tool names don't conflict
   - Preserve exact tool signatures (agent compatibility)

3. **Update docker-compose**
   - Remove old service definition
   - Update depends_on references

4. **Update MCP entrypoint mapping**
   - `modules/mcp_servers/_framework/mcp_entrypoint.py`
   - Remove old server from map

5. **Update tool discovery**
   - Any hardcoded server references
   - Capability mappings

6. **Test**
   - Tools still discoverable
   - Tools still callable
   - No regressions

### 2.4 Consolidation Order

Do easy/low-risk merges first:

1. **seo → search** (2 tools, simple)
2. **reports → analytics** (5 tools, simple)
3. **simulation → diagnostics** (4 tools, related)
4. **computer_control → terminal** (4 tools, related)
5. **external_skills → skills** (7 tools, same domain)
6. **registration → discovery** (5 tools, related)
7. **human_interaction → collaboration** (6 tools, related)
8. **org_structure → entity_management** (12 tools, larger)
9. **communication → calendar** (8 tools, consider rename)
10. **media → calendar** (8 tools, rename to "comms" after)

---

## Phase 3: Docker & Deployment Updates

### 3.1 Update docker-compose.dev.yml

Remove merged service definitions:
```yaml
# REMOVE these services:
# - mcp-seo
# - mcp-reports
# - mcp-simulation
# - mcp-computer-control
# - mcp-external-skills
# - mcp-registration
# - mcp-human-interaction
# - mcp-org-structure
# - mcp-communication
# - mcp-media
```

### 3.2 Update CLI MCP Profiles

**File:** `cli/internal/tools/lifecycle/mcp_profiles.go`

Update server lists for each profile:
- Remove merged servers
- Ensure no broken references

### 3.3 Update Health Checks

Any health checks referencing removed containers.

### 3.4 Memory Reallocation

With fewer containers, can increase limits on remaining:
- Heavy tier: 384m → 512m
- Medium tier: 256m → 384m
- Light tier: 192m → 256m

---

## Phase 4: Testing & Validation

### 4.1 Tool Availability Tests

For each agent capability, verify tools still discoverable:
```python
# Test: Agent with search.* capability sees all search tools
# Test: Agent with analytics.* capability sees analytics + former reports tools
```

### 4.2 Integration Tests

Run existing integration tests to catch regressions.

### 4.3 Agent Workflow Tests

Test the new data source workflow:
```
1. discover_data_source("climate temperature data")
2. inspect_source(source_id="noaa-climate")
3. fetch_page(source_id="noaa-climate", endpoint="/data", params={...})
4. transform_data(data=results, projection=[...])
5. aggregate_pages(source_id="noaa-climate")
6. create_document_file(content=report)
```

---

## Implementation Checklist

### Phase 1: Data Source Tools
- [ ] Design fetch state schema (Redis)
- [ ] Implement `discover_data_source`
- [ ] Implement `inspect_source`
- [ ] Implement `fetch_page`
- [ ] Implement `transform_data`
- [ ] Implement `aggregate_pages`
- [ ] Create data_sources.yaml
- [ ] Add seeding for data sources
- [ ] Test with agent conversation
- [ ] Add unit tests

### Phase 2: Server Consolidation
- [ ] Merge seo → search
- [ ] Merge reports → analytics
- [ ] Merge simulation → diagnostics
- [ ] Merge computer_control → terminal
- [ ] Merge external_skills → skills
- [ ] Merge registration → discovery
- [ ] Merge human_interaction → collaboration
- [ ] Merge org_structure → entity_management
- [ ] Merge communication → calendar
- [ ] Merge media → calendar (rename to comms)

### Phase 3: Deployment Updates
- [ ] Update docker-compose.dev.yml
- [ ] Update docker-compose.yml (prod)
- [ ] Update CLI MCP profiles
- [ ] Update health checks
- [ ] Reallocate memory limits

### Phase 4: Testing
- [ ] Tool availability tests
- [ ] Integration test suite
- [ ] Agent workflow test
- [ ] Performance comparison (memory usage)

---

## Rollback Plan

If consolidation causes issues:
1. Merged servers are additive (old tools still exist in new location)
2. Can re-add removed containers temporarily
3. Tool names unchanged = agent compatibility preserved

---

## Success Metrics

- Container count: 42 → 32 (24% reduction)
- RAM usage: ~8GB → ~6GB (25% reduction)
- New capability: Structured external data access
- No tool availability regressions
- No agent workflow regressions
