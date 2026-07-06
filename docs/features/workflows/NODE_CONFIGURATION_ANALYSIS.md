# Workflow Node Configuration Analysis
**Deep Dive: Field Editability, Template Variables, and System Workflow Protection**

## Executive Summary

**CRITICAL ISSUE IDENTIFIED**: The current workflow editor allows unrestricted editing of ALL node configuration fields. This creates serious problems:

1. **System Workflow Integrity**: Workflows like `agent-self-assessment` use template variables (`{{input.agent_id}}`, `{{assessment.id}}`) that are **runtime context values**. Making these user-editable breaks the workflow execution.

2. **Template Variables vs Direct Config**: Many fields use template syntax to reference runtime state. These should be **read-only** or **locked** because they're part of the workflow's programmatic logic.

3. **No Distinction Between System and User Workflows**: System workflows (ecosystem_id=1, is_public=true) serve core functionality and should have restricted editing compared to user-created workflows.

---

## Template Variable System

### How Templates Work

**Template Syntax**: `{{source.field}}`

**Common Sources**:
- `{{input.X}}` - Workflow input parameters (from execute call or trigger)
- `{{state.X}}` - Workflow state data (accumulated during execution)
- `{{node_output.X}}` - Output from previous nodes (using output_key)

**Examples from agent-self-assessment**:
```yaml
agent_id: "{{input.agent_id}}"              # From workflow input
action_type: "{{input.action_type}}"        # From workflow input
assessment_id: "{{assessment.id}}"          # From previous node output
final_cost: "{{validation.validated_cost if validation else self_assessment.cost}}"  # Conditional logic
```

### Why Templates Cannot Be User-Editable

1. **Runtime Resolution**: These values don't exist until execution
2. **Workflow Logic**: They define the data flow between nodes
3. **Type Safety**: Changing them breaks expected input/output contracts
4. **System Integration**: They connect to database records and API calls

---

## Node-by-Node Configuration Analysis

### Category: TRIGGERS (4 nodes)

#### 1. `schedule_trigger` - Schedule Trigger ⏰
**Purpose**: Trigger workflow on cron schedule

**Fields**:
- `cron_expression` (string, required) → **EDITABLE** 
  - Direct config, user sets schedule
- `timezone` (select, optional) → **EDITABLE**
  - Direct config, user preference

**Locking Strategy**: None needed (user-configured values)

---

#### 2. `manual_trigger` - Manual Trigger ▶️
**Purpose**: User-initiated workflow start

**Fields**:
- `require_confirmation` (boolean, optional) → **EDITABLE**
  - User preference for safety check

**Locking Strategy**: None needed

---

#### 3. `webhook_trigger` - Webhook Trigger 🌐
**Purpose**: HTTP webhook trigger

**Fields**:
- `webhook_path` (string, optional) → **EDITABLE**
  - User-defined custom path
- `authentication` (select, required) → **EDITABLE**
  - Security configuration

**Locking Strategy**: None needed for user workflows. For system workflows, authentication should be **LOCKED**.

---

#### 4. `event_trigger` - Event Trigger 📡
**Purpose**: Trigger on system events

**Fields**:
- `event_type` (select, required) → **EDITABLE** for user workflows, **LOCKED** for system
  - Defines what triggers the workflow
- `filter_expression` (string, optional) → **LOCKED** if contains templates
  - JSONPath filter logic

**Locking Strategy**: System workflows lock event_type to prevent breaking integrations.

---

### Category: AGENTS (3 nodes)

#### 5. `agent_call` - Agent Call 🤖
**Purpose**: Call AI agent with message

**Fields**:
- `agent_id` (select, required) → **CONTEXT-AWARE**
  - If template (`{{input.agent_id}}`): **LOCKED** (system workflow)
  - If direct selection: **EDITABLE** (user workflow)
- `user_message` (textarea, required) → **PARTIALLY LOCKED**
  - If contains templates: Show as read-only preview, allow template editing in advanced mode
  - If plain text: **EDITABLE**
- `system_prompt_override` (textarea, optional) → **EDITABLE**
  - Advanced customization
- `temperature` (number, optional) → **EDITABLE**
  - Model parameter
- `max_tokens` (number, optional) → **EDITABLE**
  - Model parameter
- `output_key` (string, required) → **LOCKED** in system workflows
  - Other nodes depend on this key

**Locking Strategy**: 
- System workflows: Lock agent_id, user_message templates, output_key
- User workflows: Allow all edits

---

#### 6. `agent_stream` - Agent Stream 💬
**Same analysis as agent_call, just with streaming**

---

#### 7. `multi_agent_debate` - Multi-Agent Debate 👥
**Purpose**: Multiple agents debate topic

**Fields**:
- `agent_ids` (multiselect, required) → **EDITABLE** in user workflows only
- `topic` (textarea, required) → **PARTIALLY LOCKED** (template detection)
- `rounds` (number, required) → **EDITABLE**
- `output_key` (string, required) → **LOCKED** in system workflows

---

### Category: DATA SOURCES (7 nodes)

#### 8. `http_request` - HTTP Request 🌐
**Fields**:
- `url` (string, required) → **PARTIALLY LOCKED** (template detection)
- `method` (select, required) → **EDITABLE**
- `headers` (json, optional) → **PARTIALLY LOCKED** (template detection)
- `body` (json, optional) → **PARTIALLY LOCKED** (template detection)
- `output_key` (string, required) → **LOCKED** in system workflows

---

#### 9. `database_query` - Database Query 🗄️
**Fields**:
- `query` (textarea, required) → **LOCKED** in system workflows
  - SQL injection risk, parameter validation critical
- `output_key` (string, required) → **LOCKED** in system workflows

**Locking Strategy**: System workflows must lock queries to prevent security issues.

---

#### 10. `file_read` - File Read 📁
**Fields**:
- `file_path` (string, required) → **PARTIALLY LOCKED** (template detection)
- `provider_override` (select, optional) → **EDITABLE**
- `encoding` (select, optional) → **EDITABLE**
- `output_key` (string, required) → **LOCKED** in system workflows

---

#### 11. `vector_search` - Vector Search 🔍
**Fields**:
- `query` (textarea, required) → **PARTIALLY LOCKED** (template detection)
- `collection_name` (select, optional) → **EDITABLE** in user workflows
- `top_k` (number, optional) → **EDITABLE**
- `filter` (textarea, optional) → **PARTIALLY LOCKED** (template detection)
- `score_threshold` (number, optional) → **EDITABLE**
- `include_metadata` (boolean, optional) → **EDITABLE**
- `provider_override` (select, optional) → **EDITABLE**
- `output_key` (string, optional) → **LOCKED** in system workflows

---

#### 12. `mcp_tool_call` - MCP Tool Call 🔧
**Fields**:
- `tool_name` (select, required) → **LOCKED** in system workflows
- `parameters` (json, optional) → **PARTIALLY LOCKED** (template detection)
- `output_key` (string, required) → **LOCKED** in system workflows

---

#### 13. `vector_upsert` - Vector Upsert 📤
**Fields**:
- `documents_key` (string, required) → **LOCKED** in system workflows (template)
- `auto_generate_collection` (boolean, optional) → **LOCKED** in system workflows
- `collection_name` (string, optional) → **LOCKED** if auto-generate is true
- `agent_id` (number, optional) → **LOCKED** in system workflows (template)
- `conversation_id` (number, optional) → **LOCKED** in system workflows (template)
- `embedding_model` (select, optional) → **EDITABLE**
- `provider_override` (select, optional) → **EDITABLE**
- `batch_size` (number, optional) → **EDITABLE**
- `output_key` (string, optional) → **LOCKED** in system workflows

---

#### 14. `document_process` - Document Process 📄
**Similar locking strategy to vector_upsert**

---

### Category: TRANSFORMATIONS (5 nodes)

#### 15. `json_transform` - JSON Transform 🔄
**Fields**:
- `input_key` (string, required) → **LOCKED** in system workflows
- `transform_expression` (textarea, required) → **LOCKED** in system workflows
- `output_key` (string, required) → **LOCKED** in system workflows

**Locking Strategy**: Data transformation logic is part of workflow design, should not be editable in system workflows.

---

#### 16. `text_process` - Text Process 📝
**Similar to json_transform - lock all fields in system workflows**

---

#### 17. `data_merge` - Data Merge 🔗
**Similar to json_transform - lock all fields in system workflows**

---

#### 18. `template_render` - Template Render 📋
**Fields**:
- `template` (textarea, required) → **LOCKED** in system workflows
- `output_key` (string, required) → **LOCKED** in system workflows

---

#### 19. `function` - Function Call ⚙️
**NEW NODE - Used in agent-self-assessment**

**Fields**:
- `function` (string, required) → **LOCKED** in system workflows
  - Example: `"modules.resource_management.quota_manager.create_assessment_record"`
  - This is a Python module path - CANNOT be user-editable
- `arguments` (json, optional) → **LOCKED** in system workflows
  - Contains templates like `{{input.agent_id}}`
- `output_key` (string, required) → **LOCKED** in system workflows

**Locking Strategy**: **ENTIRE NODE LOCKED** in system workflows. This is calling Python functions directly!

---

### Category: I/O OPERATIONS (4 nodes)

#### 20. `file_write` - File Write 💾
**Fields**:
- `content_key` (string, required) → **LOCKED** in system workflows
- `file_path` (string, required) → **PARTIALLY LOCKED** (template detection)
- `provider_override` (select, optional) → **EDITABLE**
- `encoding` (select, optional) → **EDITABLE**

---

#### 21. `http_response` - HTTP Response 📤
**Fields**:
- `status_code` (select, required) → **EDITABLE** with caution
- `body_key` (string, required) → **LOCKED** in system workflows
- `headers` (json, optional) → **PARTIALLY LOCKED** (template detection)

---

#### 22. `email_send` - Email Send 📧
**Fields**:
- `to` (string, required) → **PARTIALLY LOCKED** (template detection)
- `subject` (string, required) → **PARTIALLY LOCKED** (template detection)
- `body_key` (string, required) → **LOCKED** in system workflows

---

#### 23. `notification` - Notification 🔔
**Similar to email_send**

---

### Category: CONTROL FLOW (4 nodes)

#### 24. `conditional` - Conditional 🔀
**Fields**:
- `condition` (textarea, required) → **LOCKED** in system workflows
  - Example: `"{{self_assessment.cost > 10}}"`
  - This is Boolean logic that controls workflow branching

**Locking Strategy**: **ENTIRE NODE LOCKED** - conditions define workflow logic.

---

#### 25. `loop` - Loop 🔁
**Fields**:
- `collection_key` (string, required) → **LOCKED** in system workflows
- `item_key` (string, required) → **LOCKED** in system workflows
- `max_iterations` (number, optional) → **EDITABLE** (safety parameter)

---

#### 26. `parallel` - Parallel ⚡
**Fields**:
- `max_concurrency` (number, optional) → **EDITABLE**

---

#### 27. `wait` - Wait ⏸️
**Fields**:
- `duration_seconds` (number, required) → **EDITABLE**

---

### Category: SYSTEM (9 nodes)

#### 28. `task_create` - Task Create 📅
**Fields**:
- ALL FIELDS → **LOCKED** in system workflows
  - Creates scheduled tasks - system integration point

---

#### 29. `log` - Log 📝
**Fields**:
- `level` (select, required) → **EDITABLE**
- `message` (textarea, required) → **PARTIALLY LOCKED** (template detection)

---

#### 30. `metrics` - Metrics 📊
**Fields**:
- ALL FIELDS → **LOCKED** in system workflows
  - Metrics collection is part of system observability

---

#### 31. `workflow_input` - Workflow Input 📥
**NEW NODE - Entry point**

**Fields**:
- `input_schema` (json, optional) → **LOCKED** in system workflows
  - Defines expected input structure

**Locking Strategy**: **ENTIRE NODE LOCKED** - defines workflow interface.

---

#### 32. `workflow_output` - Workflow Output 📤
**NEW NODE - Exit point**

**Fields**:
- `output_key` (string, optional) → **LOCKED** in system workflows

**Locking Strategy**: **ENTIRE NODE LOCKED** - defines workflow output.

---

### Category: RESOURCE MANAGEMENT (5 nodes)
**ALL NEW NODES for agent-self-assessment**

#### 33. `request_self_assessment` - Request Self-Assessment 🤔
**Fields**:
- `agent_id` (string, required) → **LOCKED** (template: `{{input.agent_id}}`)
- `action_context` (json, required) → **LOCKED** (template: `{{input.action_details}}`)
- `output_key` (string, optional) → **LOCKED**

**Locking Strategy**: **ENTIRE NODE LOCKED** - part of honor system workflow.

---

#### 34. `validate_cost_assessment` - Validate Assessment ⚖️
**Fields**:
- `assessment_id` (string, required) → **LOCKED** (template: `{{assessment.id}}`)
- `self_assessed_cost` (number, required) → **LOCKED** (template: `{{self_assessment.cost}}`)
- `output_key` (string, optional) → **LOCKED**

**Locking Strategy**: **ENTIRE NODE LOCKED** - validation logic.

---

#### 35. `check_cost_patterns` - Check Patterns 🔍
**Fields**:
- `agent_id` (string, required) → **LOCKED** (template: `{{input.agent_id}}`)
- `current_cost` (number, required) → **LOCKED** (complex template with conditional)
- `output_key` (string, optional) → **LOCKED**

**Locking Strategy**: **ENTIRE NODE LOCKED** - pattern detection logic.

---

#### 36. `record_and_deduct_cost` - Record & Deduct Cost 💰
**Fields**:
- `agent_id` (string, required) → **LOCKED** (template: `{{input.agent_id}}`)
- `assessment_id` (string, required) → **LOCKED** (template: `{{assessment.id}}`)
- `final_cost` (number, required) → **LOCKED** (complex template with conditional)
- `output_key` (string, optional) → **LOCKED**

**Locking Strategy**: **ENTIRE NODE LOCKED** - financial transaction.

---

#### 37. `release_action_slot` - Release Action Slot 🔓
**Fields**:
- `agent_id` (string, required) → **LOCKED** (template: `{{input.agent_id}}`)
- `assessment_id` (string, required) → **LOCKED** (template: `{{assessment.id}}`)
- `output_key` (string, optional) → **LOCKED**

**Locking Strategy**: **ENTIRE NODE LOCKED** - concurrency management.

---

### Category: AI SERVICES (6 nodes)

#### 38-43. Various AI service nodes (web_search, text_to_speech, etc.)
**General Pattern**:
- Input keys: **LOCKED** in system workflows
- Direct input: **EDITABLE** in user workflows
- Output keys: **LOCKED** in system workflows
- Optional parameters: **EDITABLE**

---

## Workflow Type Classification

### System Workflows
**Identification**:
```typescript
workflow.ecosystem_id === 1 && workflow.is_public === true
```

**Examples**:
- `agent-self-assessment` (workflow_category: "resource_management")
- Any workflow in ecosystem 1 marked as public

**Editing Restrictions**:
1. **NO structural changes** (add/remove nodes, change connections)
2. **NO field changes** that contain templates
3. **LIMITED parameter tuning** (timeouts, retries, optional params)
4. **READ-ONLY mode** should be default for system workflows

---

### User Workflows
**Identification**:
```typescript
workflow.ecosystem_id !== 1 || workflow.is_public === false
```

**Editing Permissions**:
- Full edit access
- Can add/remove nodes
- Can change all configurations
- Can fork system workflows into user workflows

---

## Implementation Requirements

### 1. Field-Level Locking Logic

```typescript
interface FieldLockConfig {
  isLocked: boolean;
  reason?: string;  // Why it's locked (for tooltip)
  lockedValue?: any;  // Current value (display-only)
  allowedInAdvancedMode?: boolean;  // Power users can edit
}

function getFieldLockConfig(
  workflow: LangGraphWorkflow,
  nodeType: string,
  fieldKey: string,
  fieldValue: any
): FieldLockConfig {
  // Check if system workflow
  const isSystemWorkflow = workflow.ecosystem_id === 1 && workflow.is_public;
  
  if (!isSystemWorkflow) {
    return { isLocked: false };  // User workflows - no restrictions
  }
  
  // System workflow - apply restrictions
  
  // 1. Check if field contains template syntax
  const hasTemplate = typeof fieldValue === 'string' && /\{\{.*\}\}/.test(fieldValue);
  if (hasTemplate) {
    return {
      isLocked: true,
      reason: 'This field uses runtime template variables',
      lockedValue: fieldValue,
      allowedInAdvancedMode: false
    };
  }
  
  // 2. Check node-specific rules
  const nodeRules = getNodeLockingRules(nodeType);
  const fieldRule = nodeRules[fieldKey];
  
  if (fieldRule?.alwaysLocked) {
    return {
      isLocked: true,
      reason: fieldRule.reason,
      lockedValue: fieldValue,
      allowedInAdvancedMode: fieldRule.allowAdvancedEdit
    };
  }
  
  // 3. Check output_key fields (other nodes depend on these)
  if (fieldKey === 'output_key') {
    return {
      isLocked: true,
      reason: 'Other nodes reference this output key',
      lockedValue: fieldValue,
      allowedInAdvancedMode: true
    };
  }
  
  // 4. Safe to edit
  return { isLocked: false };
}
```

---

### 2. Node-Level Locking Rules

```typescript
const NODE_LOCKING_RULES: Record<string, Record<string, FieldLockRule>> = {
  'function': {
    // Python function calls - NEVER allow editing
    'function': { 
      alwaysLocked: true, 
      reason: 'Python module path cannot be modified',
      allowAdvancedEdit: false
    },
    'arguments': { 
      alwaysLocked: true, 
      reason: 'Function arguments use runtime templates',
      allowAdvancedEdit: false
    },
    'output_key': { 
      alwaysLocked: true, 
      reason: 'Other nodes depend on this key',
      allowAdvancedEdit: true
    }
  },
  'conditional': {
    'condition': { 
      alwaysLocked: true, 
      reason: 'Condition logic controls workflow branching',
      allowAdvancedEdit: true  // Power users might adjust thresholds
    }
  },
  'request_self_assessment': {
    // All fields locked - part of honor system
    '*': { 
      alwaysLocked: true, 
      reason: 'Resource management system workflow',
      allowAdvancedEdit: false
    }
  },
  // ... rules for other node types
};
```

---

### 3. UI Components

#### Locked Field Display
```typescript
<TextField
  label={field.label}
  value={lockedValue}
  disabled={true}
  InputProps={{
    readOnly: true,
    endAdornment: (
      <Tooltip title={lockConfig.reason}>
        <LockIcon color="action" fontSize="small" />
      </Tooltip>
    )
  }}
  helperText={`Locked: ${lockConfig.reason}`}
/>
```

#### System Workflow Badge
```typescript
{workflow.ecosystem_id === 1 && workflow.is_public && (
  <Chip
    icon={<LockIcon />}
    label="System Workflow"
    color="primary"
    variant="outlined"
    size="small"
  />
)}
```

#### Fork Workflow Button
```typescript
<Button
  startIcon={<ForkIcon />}
  onClick={() => forkSystemWorkflow(workflow)}
  disabled={!isSystemWorkflow}
>
  Fork to My Workflows
</Button>
```

---

### 4. Workflow Forking

**When to Fork**:
- User wants to modify a system workflow
- User wants to experiment with system logic
- User wants to create a variant

**Fork Process**:
1. Copy workflow structure
2. Change `ecosystem_id` to current user's ecosystem
3. Set `is_public = false`
4. Unlock all fields
5. Add `"Forked from: [original-name]"` to description
6. Generate new slug: `{original-slug}-fork-{timestamp}`

---

## Recommended Field Categorization

### Always Editable (User Preference)
- timeout_seconds
- max_retries  
- temperature
- max_tokens
- encoding
- timezone
- batch_size
- max_concurrency
- top_k
- score_threshold

### Conditionally Locked (Template Detection)
- All string/textarea fields that might contain `{{...}}`
- URL, file paths, queries, messages

### Always Locked in System Workflows
- output_key (except in advanced mode)
- input_schema, output_schema
- function (Python module paths)
- conditions (Boolean logic)
- agent_id, assessment_id (when templates)
- collection_name (when auto-generated)

### Never Locked
- Provider overrides
- Optional parameters
- Log levels
- Display preferences

---

## Security Implications

### High Risk if Editable
1. **`database_query.query`** - SQL injection
2. **`function.function`** - Arbitrary code execution
3. **`agent_id` templates** - Break authentication/authorization
4. **`assessment_id` templates** - Financial manipulation
5. **Conditional logic** - Bypass validation/security checks

### Medium Risk
1. **`http_request` fields** - SSRF attacks
2. **`file_path` fields** - Path traversal
3. **Template expressions** - Logic errors

### Low Risk
1. Optional parameters
2. Display/formatting options
3. Provider overrides (already validated)

---

## Summary: What Needs to Change

### Immediate Actions Required

1. **Add `isSystemWorkflow` check to NodeConfigPanel**
   - Detect system workflows: `ecosystem_id === 1 && is_public === true`
   - Show system workflow badge
   - Add "Fork Workflow" button

2. **Implement field locking logic**
   - Template variable detection
   - Node-specific rules
   - Lock UI state in field components

3. **Update field components**
   - Show lock icon for locked fields
   - Display reason in tooltip
   - Make fields read-only
   - Show current value without edit controls

4. **Add workflow forking feature**
   - API endpoint: `POST /api/workflows/{id}/fork`
   - Copy workflow to user's ecosystem
   - Unlock all fields
   - Update metadata

5. **Update WorkflowToolbar**
   - Disable "Save" for system workflows
   - Show warning if user tries to edit
   - Offer "Fork" as alternative

### Long-term Enhancements

1. **Advanced Edit Mode** (for power users)
   - Special permission level
   - Can edit output_keys and some conditions
   - Requires understanding of consequences

2. **Template Variable Editor**
   - Syntax highlighting
   - Autocomplete for available variables
   - Validation of expressions

3. **Workflow Diffing**
   - Show changes between system workflow and user fork
   - Highlight what's been customized
   - Suggest updates when system workflow changes

4. **Field Dependencies**
   - Show which nodes depend on locked output_keys
   - Visualize data flow
   - Warn about downstream impacts

---

## Risk Assessment

**Current State**: **HIGH RISK** ⚠️
- System workflows can be broken by users
- Financial/security logic can be modified
- No protection for production workflows

**After Implementation**: **LOW RISK** ✅
- System workflows protected
- Users can fork for customization
- Clear boundaries between system and user content

---

## Conclusion

The workflow system is powerful but currently lacks critical safeguards. By implementing field-level locking based on:
1. Workflow type (system vs user)
2. Template variable detection
3. Node-specific security rules

We can maintain system integrity while preserving user flexibility through the forking mechanism.

**Next Steps**: Implement the locking logic in `NodeConfigPanel.tsx` and add the system workflow detection throughout the workflow builder UI.

