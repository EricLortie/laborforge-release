# Legacy Tools Removal Plan

## Current Situation Analysis

**Problem**: Legacy tools are still registered alongside MCP tools, causing:
1. Tool name conflicts and confusion
2. Duplicate functionality (e.g., summary tools in both Admin MCP AND Content MCP)
3. Conversation history corruption (tool_use blocks without tool_result)
4. Agents trying to use legacy tools that don't execute properly

**Goal**: Remove ALL legacy tool files and registrations, rely 100% on MCP servers

---

## Legacy Tools Inventory

### Files to DELETE:

#### ✅ Migrated to MCP (Safe to Delete)
1. **`modules/tools/summary_tools.py`**
   - MCP Equivalent: `mcp_server/content_server.py` (create_summary, get_summary, list_summaries, update_summary_feedback)
   - Also duplicated in: `mcp_server/admin_server.py` (SHOULD BE REMOVED FROM ADMIN)
   - Used by: Seeding script line 998-1000

2. **`modules/tools/agential_workflow_tools.py`**
   - MCP Equivalent: `mcp_server/workflow_server.py` (create_agent_task, get_task_status, list_agent_tasks, start_agent_conversation)
   - Internal API: `modules/api/internal_workflow.py`

3. **`modules/tools/file_management_tools.py`**
   - MCP Equivalent: `mcp_server/content_server.py` (create_document_file, get_file_info, list_agent_files, save_report)
   - Internal API: `modules/api/internal_content.py`

4. **`modules/tools/notification_tools.py`**
   - MCP Equivalent: `mcp_server/communication_server.py` (notify_ecosystem_admin, send_notification, send_bulk_notifications, get_email_provider_stats)
   - Internal API: `modules/api/internal_communication.py`

5. **`modules/tools/document_authoring_tools.py`**
   - MCP Equivalent: Partially in `mcp_server/content_server.py`
   - Internal API: `modules/api/internal_content.py`
   - Status: ⚠️ VERIFY before deletion

6. **`modules/tools/mcp_admin_tools.py`**
   - MCP Equivalent: `mcp_server/admin_server.py` (get_system_stats, sync_models_from_provider, list_scheduled_jobs, trigger_job, get_agent_details, health_check)
   - Status: Legacy file, replaced by actual MCP server

#### ❓ Status Unknown (Need Investigation)
7. **`modules/tools/code_analysis_tools.py`**
   - Registered in: seeding script line 950-952
   - MCP Equivalent: UNKNOWN - need to check if Analytics or Admin MCP covers this
   - Status: INVESTIGATE

8. **`modules/tools/human_contact_tools.py`**
   - Registered in: seeding script line 982-984
   - MCP Equivalent: UNKNOWN - possibly Communication MCP
   - Status: INVESTIGATE

9. **`modules/tools/user_lookup_tools.py`**
   - Registered in: seeding script line 990-992
   - MCP Equivalent: UNKNOWN - possibly Admin MCP
   - Status: INVESTIGATE

10. **`modules/tools/video_generation_tool.py`**
    - MCP Equivalent: UNKNOWN - possibly Admin MCP (image generation exists)
    - Status: INVESTIGATE

11. **`modules/tools/focus_status_tool.py`**
    - MCP Equivalent: UNKNOWN
    - Status: INVESTIGATE

12. **`modules/tools/ecosystem_analysis.py`**
    - MCP Equivalent: UNKNOWN - possibly Analytics MCP
    - Status: INVESTIGATE

13. **`modules/tools/system_analysis.py`**
    - MCP Equivalent: Possibly part of Admin MCP (get_system_stats)
    - Status: INVESTIGATE

#### 🔧 Infrastructure (Keep)
14. **`modules/tools/__init__.py`** - KEEP (module definition)
15. **`modules/tools/langchain_adapter.py`** - KEEP (loads tools for LangChain compatibility)
16. **`modules/tools/schemas.py`** - KEEP (tool schema definitions)
17. **`modules/tools/metadata.py`** - KEEP (tool metadata)
18. **`modules/tools/action_registry.py`** - KEEP (action system)
19. **`modules/tools/conversation_actions.py`** - KEEP (conversation actions)
20. **`modules/tools/workflow_nodes.py`** - INVESTIGATE (might use legacy tools)

---

## MCP Server Tools Inventory

### Admin MCP (`mcp_server/admin_server.py`) - 15 tools
- get_system_stats ✅
- sync_models_from_provider
- list_scheduled_jobs
- trigger_job
- get_agent_details
- health_check
- **create_summary** ⚠️ DUPLICATE (should be Content MCP only)
- **get_summary** ⚠️ DUPLICATE
- **list_summaries** ⚠️ DUPLICATE
- **update_summary_feedback** ⚠️ DUPLICATE
- generate_image
- design_my_avatar
- update_my_avatar_expression
- enable_my_avatar
- get_my_avatar_status

### Content MCP (`mcp_server/content_server.py`) - 9 tools
- create_document_file ✅
- get_file_info ✅
- list_agent_files ✅
- save_report ✅
- create_summary ✅
- get_summary ✅
- list_summaries ✅
- update_summary_feedback ✅
- health_check

### Workflow MCP (`mcp_server/workflow_server.py`) - 5 tools
- create_agent_task ✅
- start_agent_conversation ✅
- get_task_status ✅
- list_agent_tasks ✅
- health_check

### Communication MCP (`mcp_server/communication_server.py`) - 5 tools
- notify_ecosystem_admin ✅
- send_notification ✅
- send_bulk_notifications ✅
- get_email_provider_stats ✅
- health_check

### Memory MCP (`mcp_server/memory_server.py`) - 5 tools
- save_agent_memory
- recall_agent_memory
- list_agent_memories
- create_team_memory
- health_check

### Vector MCP (`mcp_server/vector_server.py`) - 9 tools
- vector_search_documents_tool
- vector_list_documents_tool
- vector_get_similar_documents_tool
- vector_get_collection_stats_tool
- vector_create_collection_tool
- vector_delete_collection_tool
- vector_list_collections_tool
- vector_reindex_collection_tool
- health_check

### Analytics MCP (`mcp_server/analytics_server.py`) - 6 tools
- get_conversation_analytics
- get_agent_performance
- get_token_usage
- get_top_tools
- get_error_analytics
- health_check

### Collaboration MCP (`mcp_server/collaboration_server.py`) - 5 tools
- list_ecosystem_agents_adp
- get_agent_details_adp
- search_agents_adp
- get_agent_availability_adp
- health_check

### Search MCP (`mcp_server/search_server.py`) - 4 tools
- tavily_search_tool
- browser_tool
- wikipedia_tool
- web_search_tool

---

## Issues Found

### 1. ⚠️ Duplicate Summary Tools
**Problem**: Summary tools exist in BOTH Admin MCP and Content MCP

**Solution**: Remove from Admin MCP, keep only in Content MCP
- Admin MCP is for system-level operations
- Content MCP is for document/content operations (summaries fit here)

**Files to Change**:
- `mcp_server/admin_server.py` - Remove lines with summary tools (create_summary, get_summary, list_summaries, update_summary_feedback)

### 2. 🔧 Legacy Tool Registrations
**Problem**: `modules/seed_complete_database.py` still registers legacy tools

**Solution**: Remove these registration calls:
- Line 942-944: `register_mcp_admin_tools()` - DELETE (replaced by MCP Admin Server)
- Line 998-1000: `register_summary_tools()` - DELETE (replaced by MCP Content Server)
- Lines for other legacy tools (after investigation)

### 3. 🔍 Missing MCP Tools
**Need to verify** these legacy tools have MCP equivalents:
- code_analysis_tools
- human_contact_tools
- user_lookup_tools
- video_generation_tool
- focus_status_tool
- ecosystem_analysis
- system_analysis

---

## Removal Steps (DO NOT EXECUTE YET - PLANNING ONLY)

### Phase 1: Investigation
1. ✅ Inventory all legacy tool files
2. ✅ Inventory all MCP server tools
3. ⏳ Map each legacy tool to MCP equivalent
4. ⏳ Identify missing MCP implementations
5. ⏳ Check all imports/references to legacy tools

### Phase 2: Fix Duplicates
1. Remove summary tools from Admin MCP (keep in Content MCP only)
2. Verify all agents using summary tools still work

### Phase 3: Remove Legacy Tool Registrations
1. Edit `modules/seed_complete_database.py`
2. Comment out legacy tool registrations (don't delete yet - safety)
3. Run optimized reset
4. Test agents with MCP tools only

### Phase 4: Delete Legacy Tool Files
1. Once confirmed MCP tools work 100%
2. Delete legacy `.py` files from `modules/tools/`
3. Remove imports from any remaining code
4. Run optimized reset again
5. Full system test

### Phase 5: Cleanup
1. Remove commented-out code from seeding script
2. Update documentation
3. Commit changes

---

## Dependencies to Check

Files that might import legacy tools:
- ✅ `modules/seed_complete_database.py` - Found imports, need removal
- ⏳ `modules/tools/workflow_nodes.py` - Check for imports
- ⏳ `modules/tools/langchain_adapter.py` - Loads from tool registry, should be OK
- ⏳ `modules/api/` - Check for any direct imports
- ⏳ `modules/conversations/` - Check for any direct imports

---

## Risk Assessment

### Low Risk (Safe to Remove)
- ✅ `summary_tools.py` - Fully migrated to Content MCP
- ✅ `agential_workflow_tools.py` - Fully migrated to Workflow MCP
- ✅ `file_management_tools.py` - Fully migrated to Content MCP
- ✅ `notification_tools.py` - Fully migrated to Communication MCP
- ✅ `mcp_admin_tools.py` - Fully migrated to Admin MCP

### Medium Risk (Verify First)
- ⚠️ `document_authoring_tools.py` - Need to verify Content MCP has all functions
- ⚠️ Summary tools in Admin MCP - Need to ensure only Content MCP version is used

### High Risk (Investigation Required)
- ❓ `code_analysis_tools.py` - Unknown MCP equivalent
- ❓ `human_contact_tools.py` - Unknown MCP equivalent
- ❓ `user_lookup_tools.py` - Unknown MCP equivalent
- ❓ `video_generation_tool.py` - Unknown MCP equivalent
- ❓ `focus_status_tool.py` - Unknown MCP equivalent
- ❓ `ecosystem_analysis.py` - Unknown MCP equivalent
- ❓ `system_analysis.py` - Possibly covered by Admin MCP get_system_stats

---

## Next Actions (REQUIRES USER APPROVAL)

1. **Investigate Unknown Tools**: Check if Analytics, Collaboration, or other MCP servers cover the "Unknown" tools
2. **Remove Summary Tool Duplicates**: Delete summary tools from Admin MCP
3. **Test with Legacy Tools Disabled**: Comment out registrations, run reset, test
4. **Delete Legacy Files**: Once confirmed working
5. **Update Agent Configurations**: Ensure all seeded agents use MCP tools only

**DO NOT PROCEED** without explicit user approval and further investigation.


