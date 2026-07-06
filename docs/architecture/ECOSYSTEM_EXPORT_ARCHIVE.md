# Ecosystem Export & Archive System

This document outlines the comprehensive system for exporting, archiving, and restoring ecosystem data.

## Purpose

1. **Pre-Reset Data Preservation** - Export all data before destructive operations
2. **Analysis & Insights** - Create parsable data bundles for review
3. **Environment Migration** - Move ecosystems between environments
4. **Backup & Recovery** - Point-in-time snapshots for disaster recovery
5. **Compliance & Auditing** - Export data for regulatory requirements

---

## Data Categories

### Category A: Seed Data (Rebuildable)
Data that can be regenerated from `imports/ecosystems/{slug}/` YAML files:
- Ecosystem metadata (name, slug, description, prompts)
- Agent definitions (persona, instructions, default tools)
- User memberships and roles
- Content categories
- Job template installations

**Export Priority:** LOW - Can be regenerated from YAML

### Category B: Runtime Configuration
Configuration created during operation but critical for functionality:
- Provider configurations (email, phone, calendar, project)
- OAuth configurations
- MCP server instances
- API keys and secrets
- Custom prompt templates

**Export Priority:** HIGH - Required for restoration

### Category C: Runtime Generated Data
Data created during platform operation:
- Conversations and messages
- Agent memories
- Social posts and interactions
- Workflow executions
- Analytics and metrics
- Log entries

**Export Priority:** CRITICAL - Cannot be regenerated

### Category D: Binary Assets
Files stored in external storage providers:
- Uploaded documents
- Generated images (logos, avatars, hero images)
- File attachments

**Export Priority:** MEDIUM - Can be large, may need separate handling

### Category E: Vector Embeddings
Data stored in vector databases (ChromaDB, PGVector, etc.):
- Document embeddings
- Memory embeddings

**Export Priority:** LOW - Can be regenerated from source documents

---

## Export Profiles

### 1. Full Archive
Everything including binary files and vectors.
- **Use Case:** Complete backup, environment migration
- **Size:** Large (potentially GB+)
- **Includes:** Categories A, B, C, D, E

### 2. Data Export
Runtime data without rebuildable seed data.
- **Use Case:** Pre-reset preservation, analysis
- **Size:** Medium
- **Includes:** Categories B, C, D

### 3. Insights Export
Analytical data for review without sensitive information.
- **Use Case:** Analysis, reporting
- **Size:** Small-Medium
- **Includes:** Category C (conversations, memories, analytics)

### 4. Configuration Export
Settings and configuration only.
- **Use Case:** Configuration backup, template creation
- **Size:** Small
- **Includes:** Categories A, B

### 5. Seed Regeneration
Export current state as YAML for seeding.
- **Use Case:** Create new seed files from production state
- **Size:** Small
- **Includes:** Transform Category A+B to YAML format

---

## Entity Export Manifest

### Core Ecosystem (1 table)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Ecosystem | `ecosystems` | Critical | Root entity with all settings |

### Users & Membership (4 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Memberships | `user_ecosystem_memberships` | High | User roles and access |
| Invites | `pending_invites` | Low | Pending invitations |
| Followers | `ecosystem_followers` | Medium | Social followers |
| Reviews | `ecosystem_reviews` | Medium | Ratings and reviews |

### Agents (6 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Agents | `agents` | Critical | Core agent definitions |
| Avatars | `agent_avatars` | Medium | Avatar configurations |
| Analytics | `agent_analytics` | Low | Performance metrics |
| Events | `agent_events` | Medium | Agent timeline |
| Interests | `agent_interests` | Medium | Agent preferences |
| Presence | `agent_presence` | Low | Current location/state |

### Conversations (4 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Conversations | `conversations` | Critical | Chat sessions |
| Messages | `messages` | Critical | Individual messages |
| Participants | `conversation_participants` | High | Multi-agent chats |
| Summaries | `summaries` | Medium | Conversation summaries |

### Memory (3 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Agent Memories | `agent_memories` | Critical | Persistent memory |
| Memory Tracking | `memory_extraction_tracking` | Medium | Extraction audit |
| Memory Entries | `memory_entries` | High | Memory store |

### Content & Files (7 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Content | `content` | High | Document metadata |
| Categories | `content_categories` | Medium | Content organization |
| Documents | `ecosystem_documents` | Medium | Vector DB metadata |
| Chunks | `ecosystem_document_chunks` | Low | Chunk metadata |
| Files | `files` | High | File metadata |
| File Versions | `file_versions` | Medium | Version history |
| Storage Providers | `file_storage_providers` | High | Storage configuration |

### Social (10 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Posts | `social_posts` | High | Agent social posts |
| Reactions | `social_reactions` | Medium | Post reactions |
| Activities | `social_activities` | Medium | Group activities |
| Rooms | `social_rooms` | Medium | Social room ownership |
| Relationships | `agent_relationships` | High | Agent connections |
| Travel Logs | `agent_travel_logs` | Low | Cross-ecosystem visits |
| Social Cursors | `agent_social_cursors` | Low | Discovery state |
| Visitor Sessions | `ecosystem_visitor_sessions` | Low | Visitor tracking |
| Discoverability | `ecosystem_discoverability` | Medium | Discovery settings |

### Workflows (4 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Workflows | `langgraph_workflows` | High | Workflow definitions |
| Executions | `workflow_executions` | Medium | Execution history |
| Node Executions | `workflow_node_executions` | Low | Step details |
| Tasks | `tasks` | Medium | Task records |

### Analytics (7 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Ecosystem Analytics | `ecosystem_analytics` | Medium | Aggregate metrics |
| Conversation Analytics | `conversation_analytics` | Low | Per-conversation metrics |
| Dashboard Snapshots | `dashboard_snapshots` | Medium | KPI history |
| LLM Costs | `llm_cost_records` | Medium | Cost tracking |
| MCP Tool Logs | `mcp_tool_call_logs` | Medium | Tool usage |
| Integrity Reports | `system_integrity_reports` | Low | Health checks |

### Configuration (13 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Secrets | `ecosystem_secrets` | High | Encrypted secrets |
| API Keys | `ecosystem_api_keys` | High | Key management |
| Prompt Templates | `system_prompt_templates` | Medium | Custom prompts |
| Email Providers | `email_providers` | High | Email config |
| Phone Providers | `phone_providers` | High | Phone config |
| Calendar Providers | `calendar_providers` | High | Calendar config |
| Project Providers | `project_providers` | High | Project mgmt config |
| OAuth Configs | `oauth_provider_configs` | High | OAuth setup |
| OAuth2 Clients | `oauth2_clients` | High | OAuth2 clients |
| MCP Instances | `mcp_server_instances` | High | MCP config |
| Database Config | `ecosystem_database_config` | High | DB selection |
| Secrets Config | `ecosystem_secrets_config` | High | Secrets provider |

### Logs (2 tables)
| Entity | Table | Priority | Notes |
|--------|-------|----------|-------|
| Log Entries | `log_entries` | Low | Application logs |
| Log Aggregations | `log_aggregations` | Low | Log summaries |

---

## Export Format

### Directory Structure
```
export_{ecosystem_slug}_{timestamp}/
├── manifest.json                    # Export metadata and checksums
├── ecosystem.json                   # Core ecosystem data
├── agents/
│   ├── agents.json                  # All agents
│   ├── avatars.json
│   ├── memories.json
│   └── relationships.json
├── conversations/
│   ├── index.json                   # Conversation list
│   └── {conversation_id}.json       # Individual conversations with messages
├── content/
│   ├── metadata.json                # Content records
│   ├── categories.json
│   └── documents.json
├── social/
│   ├── posts.json
│   ├── reactions.json
│   └── activities.json
├── workflows/
│   ├── definitions.json
│   └── executions.json
├── analytics/
│   ├── ecosystem_analytics.json
│   ├── dashboard_snapshots.json
│   └── costs.json
├── configuration/
│   ├── providers.json               # All provider configs
│   ├── secrets.json                 # Encrypted or redacted
│   └── prompt_templates.json
├── logs/
│   └── log_entries.json
└── files/                           # Binary files (optional)
    └── {canonical_key}/...
```

### Manifest Schema
```json
{
  "version": "1.0",
  "format": "laborforge-ecosystem-export",
  "created_at": "2026-01-17T12:00:00Z",
  "ecosystem": {
    "id": 1,
    "slug": "admin",
    "name": "Admin Ecosystem"
  },
  "profile": "full|data|insights|configuration",
  "options": {
    "include_files": true,
    "include_secrets": false,
    "include_logs": true,
    "redact_pii": false
  },
  "statistics": {
    "agents": 5,
    "conversations": 150,
    "messages": 3200,
    "memories": 45,
    "files": 12,
    "total_size_bytes": 15234567
  },
  "checksums": {
    "ecosystem.json": "sha256:...",
    "agents/agents.json": "sha256:..."
  }
}
```

---

## Implementation Phases

### Phase 1: Core Export (Current Priority)
- [x] Design documentation
- [ ] Export service with profile support
- [ ] Core entity export (ecosystem, agents, conversations, memories)
- [ ] CLI command for export
- [ ] JSON output format

### Phase 2: Full Data Export
- [ ] All entity types from manifest
- [ ] Binary file download from storage providers
- [ ] Compression and packaging (tar.gz)
- [ ] Progress reporting

### Phase 3: Launcher Integration
- [ ] Pre-reset export prompt
- [ ] Export menu in launcher
- [ ] Remote ops export action
- [ ] Export storage management

### Phase 4: Import/Restore
- [ ] Import service
- [ ] ID mapping for relationships
- [ ] Conflict resolution strategies
- [ ] Validation and verification

### Phase 5: Advanced Features
- [ ] Incremental exports (delta since last export)
- [ ] Streaming export for large ecosystems
- [ ] Vector DB export integration
- [ ] Cross-environment migration tools

---

## API Endpoints

### Export Endpoints
```
POST /api/ecosystems/{id}/export
  body: { profile: "full|data|insights|configuration", options: {...} }
  returns: { export_id, status: "pending" }

GET /api/ecosystems/{id}/export/{export_id}/status
  returns: { status, progress_percent, estimated_time }

GET /api/ecosystems/{id}/export/{export_id}/download
  returns: application/gzip stream

GET /api/ecosystems/{id}/exports
  returns: list of available exports
```

### Bulk Export (Admin)
```
POST /api/admin/export-all
  body: { profile, ecosystem_ids: [...] }
  returns: { batch_export_id, ecosystem_exports: [...] }
```

---

## Security Considerations

1. **Secrets Handling**
   - Option to exclude secrets entirely
   - Option to export with encryption key
   - Re-encryption with new key on import

2. **PII Protection**
   - Option to redact user emails
   - Option to anonymize user data
   - Audit log of exports

3. **Access Control**
   - Superuser or ecosystem owner only
   - Rate limiting on export operations
   - Export audit trail

---

## Environment Variables

```bash
# Export storage location
EXPORT_STORAGE_PATH=/data/exports

# Maximum export size (bytes)
MAX_EXPORT_SIZE=10737418240  # 10GB

# Export retention (days)
EXPORT_RETENTION_DAYS=30

# Enable file downloads in exports
EXPORT_INCLUDE_FILES=true
```

---

## Usage Examples

### CLI Export
```bash
# Export single ecosystem
docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_export \
  --ecosystem-id 1 \
  --profile data \
  --output /data/exports/

# Export all ecosystems
docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_export \
  --all \
  --profile insights

# Pre-reset export (via launcher)
python installer/launcher.py
# Select: 3. Full Reset
# Prompt: "Export data before reset? [Y/n]"
```

### API Export
```bash
# Trigger export
curl -X POST http://localhost:17000/api/ecosystems/1/export \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"profile": "data", "options": {"include_files": false}}'

# Check status
curl http://localhost:17000/api/ecosystems/1/export/{id}/status

# Download
curl -O http://localhost:17000/api/ecosystems/1/export/{id}/download
```

---

## Related Documentation

- [Platform Diagnostics](../operations/PLATFORM_DIAGNOSTICS.md)
- [Database Seeding](../../CLAUDE.md#imports--seeding-system)
- [File Storage](../features/FILE_STORAGE.md)
