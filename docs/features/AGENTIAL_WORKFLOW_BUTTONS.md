# Agential Workflow Buttons

**Status**: 🚧 In Progress  
**Version**: 0.28.0  
**Date**: 2025-10-30

## Overview

Agential Workflow Buttons enable UI elements to trigger autonomous agent tasks with a single click. This system allows admins to delegate complex, multi-step tasks (like generating branding images) to agents, who execute them asynchronously and update the system automatically.

## Use Case: Auto-Generate Ecosystem Branding

**Problem**: Creating professional branding images (logos, cover photos) requires design skills and time.

**Solution**: Click a button → Admin Agent analyzes the ecosystem → Generates appropriate image → Uploads to storage → Sets as ecosystem branding.

## Architecture

### Components

1. **Agential Workflow Definitions** (`modules/workflows/definitions.py`)
   - Reusable workflow templates
   - Define: trigger, agent, task description, parameters
   - Scalable to any agent task

2. **Workflow Trigger API** (`POST /api/workflows/trigger`)
   - Accepts workflow ID + dynamic parameters
   - Creates agent task via existing task system
   - Returns task ID for tracking

3. **AgentialWorkflowButton Component** (`frontend/src/components/workflows/AgentialWorkflowButton.tsx`)
   - Reusable React component
   - Shows loading state during execution
   - Displays success/error feedback
   - Refreshes data after completion

4. **Image Generation Tool** (`modules/tools/image_generation_tool.py`)
   - Agent tool for generating images
   - Uses ecosystem's image_generation model
   - Automatically uploads to file storage
   - Returns image URL

### Workflow Flow

```
User clicks button
    ↓
Frontend calls /api/workflows/trigger
    ↓
Backend creates Task for Admin Agent
    ↓
Task Scheduler picks up task
    ↓
Admin Agent executes:
    1. Analyzes ecosystem (name, description, purpose)
    2. Crafts image generation prompt
    3. Calls generate_image tool
    4. Receives image URL
    5. Updates ecosystem.cover_photo_url
    ↓
Frontend refreshes ecosystem data
    ↓
New image appears in UI
```

## Workflow Definitions

### Example: Generate Ecosystem Cover Photo

```python
{
    "workflow_id": "generate_ecosystem_cover",
    "name": "Generate Ecosystem Cover Photo",
    "description": "AI-generated cover photo based on ecosystem identity",
    "agent_role": "admin",  # Uses Admin Agent
    "task_template": """
You are tasked with creating a professional cover photo for the ecosystem.

**Ecosystem Details:**
- Name: {ecosystem_name}
- Description: {ecosystem_description}
- Purpose: {ecosystem_purpose}

**Your Task:**
1. Analyze the ecosystem's identity and purpose
2. Design a visual concept for a cover photo that represents this ecosystem
3. Use the generate_image tool to create the image (size: 1792x1024, quality: hd)
4. Once generated, update the ecosystem's cover_photo_url field with the returned URL

**Guidelines:**
- The image should be professional and visually appealing
- Use colors and themes that match the ecosystem's purpose
- Avoid text in the image (logos/names are in separate logo field)
- Make it suitable for a banner/header display

Execute this task and report the results.
""",
    "required_tools": ["generate_image"],
    "parameters": {
        "ecosystem_id": "int",
        "ecosystem_name": "str",
        "ecosystem_description": "str",
        "ecosystem_purpose": "str"
    }
}
```

### Example: Generate Ecosystem Logo

```python
{
    "workflow_id": "generate_ecosystem_logo",
    "name": "Generate Ecosystem Logo",
    "description": "AI-generated logo based on ecosystem identity",
    "agent_role": "admin",
    "task_template": """
You are tasked with creating a professional logo for the ecosystem.

**Ecosystem Details:**
- Name: {ecosystem_name}
- Description: {ecosystem_description}

**Your Task:**
1. Analyze the ecosystem's name and purpose
2. Design a logo concept that is simple, memorable, and professional
3. Use the generate_image tool to create the logo (size: 1024x1024, quality: hd)
4. Once generated, update the ecosystem's logo_url field with the returned URL

**Guidelines:**
- Square format, works well at small sizes
- Simple and iconic design
- Can include the ecosystem name if it fits naturally
- Professional color scheme

Execute this task and report the results.
""",
    "required_tools": ["generate_image"],
    "parameters": {
        "ecosystem_id": "int",
        "ecosystem_name": "str",
        "ecosystem_description": "str"
    }
}
```

## API Endpoints

### Trigger Workflow

```http
POST /api/workflows/trigger
Content-Type: application/json
Authorization: Bearer {token}
X-Ecosystem-ID: {ecosystem_id}

{
  "workflow_id": "generate_ecosystem_cover",
  "parameters": {
    "ecosystem_id": 1,
    "ecosystem_name": "Admin Ecosystem",
    "ecosystem_description": "System administration and management",
    "ecosystem_purpose": "Manage users, settings, and system configuration"
  }
}
```

**Response**:
```json
{
  "success": true,
  "task_id": "TASK-abc123",
  "message": "Workflow triggered successfully. Task assigned to Admin Agent.",
  "estimated_duration": "30-60 seconds"
}
```

### Check Workflow Status

```http
GET /api/workflows/status/{task_id}
Authorization: Bearer {token}
```

**Response**:
```json
{
  "task_id": "TASK-abc123",
  "status": "completed",
  "result": {
    "image_url": "/api/images/ecosystem_1/branding/cover_20251030_120000.png",
    "updated_field": "cover_photo_url"
  },
  "started_at": "2025-10-30T12:00:00Z",
  "completed_at": "2025-10-30T12:00:45Z"
}
```

## Frontend Integration

### AgentialWorkflowButton Component

```typescript
<AgentialWorkflowButton
  workflowId="generate_ecosystem_cover"
  label="Generate Cover Photo"
  icon={<AutoAwesomeIcon />}
  parameters={{
    ecosystem_id: ecosystemId,
    ecosystem_name: ecosystemName,
    ecosystem_description: ecosystemDescription,
    ecosystem_purpose: "Ecosystem management and collaboration"
  }}
  onSuccess={() => {
    // Refresh ecosystem data
    refreshEcosystem();
  }}
  confirmMessage="This will use AI to generate a new cover photo. Continue?"
/>
```

### Usage in Ecosystem Settings

```typescript
// In EcosystemSettingsTab.tsx, Branding section:

<Grid item xs={12} md={6}>
  <Paper sx={{ p: 2 }}>
    <Typography variant="subtitle2">Cover Photo</Typography>
    
    {/* Existing upload UI */}
    <Box>...</Box>
    
    {/* NEW: AI Generation Button */}
    <Divider sx={{ my: 2 }} />
    <Typography variant="caption" color="text.secondary">
      Or let AI generate one for you:
    </Typography>
    <AgentialWorkflowButton
      workflowId="generate_ecosystem_cover"
      label="Generate with AI"
      icon={<AutoAwesomeIcon />}
      parameters={{
        ecosystem_id: ecosystemId,
        ecosystem_name: localFormData.name,
        ecosystem_description: localFormData.description,
        ecosystem_purpose: "Ecosystem management"
      }}
      onSuccess={refreshEcosystem}
      size="small"
      fullWidth
    />
  </Paper>
</Grid>
```

## Benefits

### Scalability
- ✅ Reusable workflow definitions
- ✅ Any agent task can be triggered via button
- ✅ Not hardcoded to specific use cases

### User Experience
- ✅ One-click complex operations
- ✅ No design skills required
- ✅ Async execution (no blocking)
- ✅ Clear feedback and status

### System Integration
- ✅ Uses existing task system
- ✅ Leverages agent capabilities
- ✅ Respects ecosystem permissions
- ✅ Audit trail via task logs

## Future Enhancements

1. **Workflow Templates**
   - Pre-built workflows for common tasks
   - User-customizable templates
   - Workflow marketplace

2. **Multi-Step Workflows**
   - Chain multiple agent tasks
   - Conditional branching
   - Parallel execution

3. **Workflow Builder UI**
   - Visual workflow designer
   - Drag-and-drop task composition
   - Test and preview workflows

4. **Workflow Analytics**
   - Success rates
   - Execution times
   - Cost tracking

## Implementation Status

- [x] Image generation tool created
- [ ] Workflow definitions system
- [ ] Workflow trigger API
- [ ] AgentialWorkflowButton component
- [ ] Integration into ecosystem settings
- [ ] End-to-end testing

## Related Documentation

- **Agent Task System**: `docs/features/AGENT_TASK_CASCADING_WORKFLOWS.md`
- **Image Upload Service**: `docs/features/IMAGE_UPLOAD_SERVICE.md`
- **Task Execution**: `docs/architecture/TASK_EXECUTION_ROUTING.md`

