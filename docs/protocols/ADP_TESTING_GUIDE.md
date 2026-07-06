# Agent Discovery Protocol (ADP) - Testing Guide
**Date**: 2025-11-09  
**Status**: Historical — `/api/adp/v1` routes were **not** kept in production

> **Use instead (2026-06-17)**: [PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md) — test `/api/discovery`, A2A (`/.well-known/agent.json`, `/a2a/v1/`), and federation APIs. Curl examples below target removed endpoints.

---

## Quick Start

### 1. Build & Start Containers
```bash
# Build with updated code
docker compose -f docker/docker-compose.dev.yml up -d --build

# Check logs
docker logs -f api-1
```

### 2. Run Migration
```bash
docker exec api-1 alembic upgrade head
```

### 3. Wait for ADP Cache Generation
```bash
# Watch for cache generation (runs every 5 minutes)
docker logs -f api-1 | grep ADP

# Expected output:
# [ADP] Starting cache regeneration
# [ADP] Cache regeneration completed
```

---

## Backend Testing

### Integration Tests

```bash
# Run all ADP tests
docker exec api-1 pytest tests/integration/test_adp.py -v

# Run specific test class
docker exec api-1 pytest tests/integration/test_adp.py::TestADPCache -v

# Run with coverage
docker exec api-1 pytest tests/integration/test_adp.py --cov=modules.protocols.adp --cov-report=html
```

### Manual API Testing

#### 1. Platform Endpoint (No Auth Required)
```bash
# List all public agents
curl http://localhost/api/adp/v1/agents

# Expected response:
{
  "agents": [],
  "total": 0,
  "ecosystem": null,
  "metadata": {
    "generated_at": "2025-11-09T14:00:00Z",
    "source": "cache"
  }
}
```

#### 2. Ecosystem Endpoint (Auth Required)
```bash
# Get JWT token (replace with your credentials)
TOKEN=$(curl -X POST http://localhost/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"eric1","password":"your_password"}' \
  | jq -r '.access_token')

# List agents in admin ecosystem
curl -H "Authorization: Bearer $TOKEN" \
  http://localhost/api/adp/v1/ecosystems/admin/agents

# Expected response:
{
  "agents": [
    {
      "id": "admin-agent",
      "name": "Admin Agent",
      "description": "...",
      "capabilities": {
        "tools": ["search", "calculator"],
        "languages": ["en"],
        "max_context_length": 4096
      },
      "endpoints": {
        "info": "/api/adp/v1/ecosystems/admin/agents/admin-agent",
        "invoke": "/api/adp/v1/ecosystems/admin/agents/admin-agent/invoke"
      },
      "ecosystem": "admin",
      "is_public": false,
      ...
    }
  ],
  "total": 1,
  "ecosystem": "admin"
}
```

#### 3. Resolve @mention
```bash
# Resolve exact match
curl "http://localhost/api/adp/v1/resolve?mention=@admin&ecosystem=admin"

# Expected response:
{
  "resolved": true,
  "agent": {
    "id": "admin-agent",
    "name": "Admin Agent",
    ...
  }
}

# Resolve partial match (multiple results)
curl "http://localhost/api/adp/v1/resolve?mention=@adm&ecosystem=admin"

# Expected response:
{
  "resolved": false,
  "matches": [
    {"id": "admin-agent", ...},
    {"id": "admin-assistant", ...}
  ]
}
```

#### 4. Invoke Agent
```bash
# Invoke an agent
curl -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Hello, can you help me?",
    "context": {}
  }' \
  http://localhost/api/adp/v1/ecosystems/admin/agents/admin-agent/invoke

# Expected response:
{
  "message": "Hello! How can I assist you?",
  "actions": [],
  "metadata": {
    "conversation_id": 123,
    "tokens_used": 45,
    "response_time_ms": 567,
    "model": "gpt-4",
    "provider": "openai"
  }
}
```

---

## Frontend Testing

### 1. Navigate to Chat Page
Open browser and go to: http://localhost/ecosystem/admin/chat

### 2. Test @mention Autocomplete

**Steps**:
1. Click in the chat input field
2. Type `@`
3. **Expected**: Autocomplete dropdown appears above input
4. **Expected**: Shows list of agents with descriptions
5. Type `@adm`
6. **Expected**: Filters to agents matching "adm"
7. Use ↑↓ arrow keys to navigate
8. **Expected**: Highlighted agent changes
9. Press Enter or Tab
10. **Expected**: `@admin ` inserted at cursor position
11. **Expected**: Input stays focused
12. **Expected**: Cursor positioned after @mention

### 3. Test Keyboard Navigation

**Keyboard Shortcuts**:
- `@` - Trigger autocomplete
- `↑` - Previous suggestion
- `↓` - Next suggestion
- `Enter` - Select highlighted agent
- `Tab` - Select highlighted agent
- `Esc` - Close autocomplete

### 4. Visual Verification

**Check These UI Elements**:
- ✅ Autocomplete dropdown appears above input
- ✅ Dropdown shows agent name, description, capabilities
- ✅ Chips show agent capabilities (e.g., "search", "calculator")
- ✅ Keyboard navigation highlights agents
- ✅ Selected agent is inserted correctly
- ✅ No duplicate @symbols
- ✅ Cursor positioned after insertion

### 5. Test Edge Cases

**Test These Scenarios**:
1. Type `@` at beginning of message
2. Type `@` in middle of message
3. Type `@` at end of message
4. Type `@` after another @mention
5. Close autocomplete with Esc
6. Click outside to close autocomplete
7. Send message with @mention

---

## Database Testing

### Verify ADP Cache

```bash
# Connect to database
docker exec -it postgres-1 psql -U postgres laborforge

# Check ADP cache table
SELECT 
  ecosystem_slug,
  total_agents,
  generated_at,
  version
FROM adp_cache
ORDER BY generated_at DESC;

# Check ecosystem ADP settings
SELECT 
  slug,
  adp_enabled,
  adp_public_discovery,
  adp_require_auth
FROM ecosystems
WHERE adp_enabled = true;

# Exit psql
\q
```

### Trigger Cache Regeneration Manually

```bash
# Run cache regeneration script
docker exec api-1 python -c "
from modules.database import SessionLocal
from modules.protocols.adp.collector import regenerate_adp_cache

db = SessionLocal()
try:
    regenerate_adp_cache(db)
    print('Cache regenerated successfully')
finally:
    db.close()
"
```

---

## Agent Collaboration Testing

### Test Agent Tools

```bash
# 1. Login to admin ecosystem
# 2. Go to chat page
# 3. Select an agent
# 4. Send message: "Can you find other agents available in this ecosystem?"
# Expected: Agent uses find_agent tool and lists available agents

# 5. Send message: "Get details about the admin agent"
# Expected: Agent uses get_agent_info tool and shows capabilities

# 6. Send message: "Ask the admin agent to help with this task: [describe task]"
# Expected: Agent uses invoke_agent tool and returns admin agent's response
```

---

## Performance Testing

### Measure Response Times

```bash
# Test platform endpoint (should be <10ms)
time curl http://localhost/api/adp/v1/agents

# Test ecosystem endpoint (should be <10ms)
time curl -H "Authorization: Bearer $TOKEN" \
  http://localhost/api/adp/v1/ecosystems/admin/agents

# Test @mention resolution (should be <10ms)
time curl "http://localhost/api/adp/v1/resolve?mention=@admin&ecosystem=admin"
```

### Expected Performance

| Endpoint | Target | Measured |
|----------|--------|----------|
| Platform agents | <10ms | __ ms |
| Ecosystem agents | <10ms | __ ms |
| @mention resolve | <10ms | __ ms |
| Agent invocation | <500ms | __ ms |

---

## Troubleshooting

### Issue: ADP cache not populating

**Check**:
1. Is the scheduler running? `docker logs api-1 | grep "ADP cache task registered"`
2. Is ADP enabled for ecosystems? Check `ecosystems.adp_enabled`
3. Are there any errors? `docker logs api-1 | grep ERROR | grep ADP`

**Fix**:
```bash
# Manually trigger cache regeneration
docker exec api-1 python -c "
from modules.database import SessionLocal
from modules.protocols.adp.collector import regenerate_adp_cache
db = SessionLocal()
try:
    regenerate_adp_cache(db)
finally:
    db.close()
"
```

### Issue: @mention autocomplete not appearing

**Check**:
1. Is frontend built? `docker exec frontend-1 npm run build`
2. Check browser console for errors
3. Check network tab for API calls to `/api/adp/v1/resolve`

**Fix**:
```bash
# Rebuild frontend
docker exec frontend-1 npm run build

# Clear browser cache and reload
```

### Issue: 401 Unauthorized on ecosystem endpoints

**Check**:
1. Is user logged in?
2. Does user have ecosystem membership?
3. Is JWT token valid?

**Fix**:
```bash
# Check user membership
docker exec -it postgres-1 psql -U postgres laborforge -c "
SELECT u.email, e.slug, m.role 
FROM users u
JOIN user_ecosystem_memberships m ON u.id = m.user_id
JOIN ecosystems e ON m.ecosystem_id = e.id
WHERE u.email = 'your@email.com';
"
```

### Issue: Migration fails

**Error**: `relation "adp_cache" already exists`

**Fix**:
```bash
# Check migration status
docker exec api-1 alembic current

# If stuck, downgrade and upgrade
docker exec api-1 alembic downgrade -1
docker exec api-1 alembic upgrade head
```

---

## Success Criteria

### Backend ✅
- [ ] Integration tests pass
- [ ] Platform endpoint returns data
- [ ] Ecosystem endpoint requires auth
- [ ] @mention resolution works
- [ ] ADP cache regenerates every 5 minutes
- [ ] Agent invocation works
- [ ] Response times <10ms (cache reads)

### Frontend ✅
- [ ] @mention autocomplete appears
- [ ] Keyboard navigation works
- [ ] Agent selection inserts correctly
- [ ] Cursor positioning correct
- [ ] Input focus preserved
- [ ] No JavaScript errors in console

### Integration ✅
- [ ] Agents can find other agents
- [ ] Agents can invoke other agents
- [ ] Agents can tag other agents
- [ ] @mentions work in chat

---

## Next Steps (Optional Enhancements)

1. **Visual @mention Pills**: Show @mentions as clickable chips in messages
2. **Agent Notifications**: Notify agents when tagged
3. **Conversation Participants**: Track multi-agent conversations
4. **Cross-Ecosystem Discovery**: Test agent discovery across ecosystems
5. **Publish ADP Spec**: Create public repo with SDK

---

**Questions?** Check:
- Full specification: `docs/protocols/ADP_SPECIFICATION.md`
- Architecture review: `docs/analysis/ADP_ARCHITECTURE_REVIEW.md`
- Implementation commits: `feature/agent-discovery-protocol` branch

