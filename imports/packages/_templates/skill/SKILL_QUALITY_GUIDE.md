# Skill Quality Guide

This guide establishes quality standards for LaborForge skills, ensuring consistent, high-value prompt templates that agents can leverage effectively.

## Quality Tiers

### TIER 1: Excellent (Target Quality)
- Multi-phase methodology with numbered steps
- Comprehensive `output_schema` with typed properties
- Conditional sections using Handlebars (`{{#if}}`, `{{#eq}}`)
- Actionable guidance for different scenarios
- Required tools and capabilities specified
- 80+ lines of structured content

### TIER 2: Good (Acceptable)
- Basic methodology guidance
- Partial `output_schema` or simpler structure
- Some conditional logic
- 40-80 lines of content

### TIER 3: Thin Wrapper (Needs Upgrade)
- Minimal template ("do X with {{input}}")
- No `output_schema`
- No methodology or guidance
- Under 40 lines
- Simply wraps a tool call

## Required Schema Components

### Core Fields (Required)
```yaml
slug: skill-name              # URL-safe unique identifier
name: Skill Name              # Human-readable display name
description: Brief summary    # One sentence describing purpose
category: category-name       # See categories below
version: "1.0.0"              # Semantic version
visibility: system            # system|ecosystem|public
icon: icon-name               # Lucide icon name
author: LaborForge            # Creator attribution
tags:                         # Discovery keywords
  - tag1
  - tag2
```

### Discovery Fields (Optional, with defaults)
```yaml
# These have sensible defaults for system skills - only override when needed
is_published: true            # Gates public visibility (default: true for system)
listed: true                  # Appears in skill browser (default: true)
featured: false               # Highlighted in discovery UI (set true for key skills)
verified: true                # Official badge (default: true for system)
indexable: false              # Search engine indexing (default: false)

# Fork policy
fork_policy: with_attribution # disabled|with_attribution|open
attribution_required: true    # Require credit when forking
```

**When to use `featured: true`:**
- Skills that activate underutilized platform systems
- High-value skills agents should discover first
- Skills that showcase platform capabilities

### prompt_template (Required)
The core prompt must include:

1. **Clear objective statement**
2. **Input context sections** (using `{{#if}}` for optional inputs)
3. **Multi-phase methodology** (numbered steps)
4. **Output expectations** (what to provide)

### input_schema (Required)
```yaml
input_schema:
  type: object
  properties:
    required_field:
      type: string
      description: Clear description of what this field contains
    optional_field:
      type: string
      description: Description with context
      default: default_value   # For optional fields with sensible defaults
    enum_field:
      type: string
      enum: [option1, option2, option3]
      default: option1
      description: Constrained choice field
  required:
    - required_field
```

### output_schema (Required for TIER 1)
```yaml
output_schema:
  type: object
  properties:
    primary_result:
      type: object
      properties:
        field1:
          type: string
          description: What this field represents
        field2:
          type: array
          items:
            type: object
            properties:
              sub_field:
                type: string
    metadata:
      type: object
      properties:
        timestamp:
          type: string
        processing_notes:
          type: string
    recommendations:
      type: array
      items:
        type: string
```

### Dependencies
```yaml
required_tools:
  - tool_name_1
  - tool_name_2

required_capabilities:
  - category.action
```

## Prompt Template Structure

### Phase-Based Methodology Pattern

```yaml
prompt_template: |
  Brief objective statement explaining the skill's purpose.

  {{#if optional_input}}
  ## Optional Section
  {{optional_input}}
  {{/if}}

  ## Methodology

  **Phase 1: [Phase Name]**
  - Step description
  - What to look for
  - Tools to use: `tool_name(params)`

  **Phase 2: [Phase Name]**
  - Step description
  - Decision criteria
  - Expected outcomes

  **Phase 3: [Phase Name]**
  - Step description
  - Synthesis approach
  - Quality checks

  {{#eq input_type "specific_type"}}
  ## Type-Specific Guidance
  Special instructions for this input type...
  {{/eq}}

  ## Output Requirements

  Provide:
  1. [Primary deliverable]
  2. [Supporting analysis]
  3. [Recommendations or next steps]
```

### Conditional Logic Patterns

```handlebars
{{!-- Simple conditional --}}
{{#if field}}
## Section Title
{{field}}
{{/if}}

{{!-- Conditional with else --}}
{{#if field}}
## With Field
{{field}}
{{else}}
## Default Behavior
Default instructions when field not provided.
{{/if}}

{{!-- Equality check --}}
{{#eq field_name "expected_value"}}
## Specific guidance for this value
{{/eq}}

{{!-- Iteration (when supported) --}}
{{#each items}}
- {{this.name}}: {{this.value}}
{{/each}}
```

## Category Standards

| Category | Purpose | Required Capabilities Pattern |
|----------|---------|------------------------------|
| `content` | Writing, editing, media | `content.*`, `media.*` |
| `development` | Code operations | `coding.*` |
| `intelligence` | Research, analysis | `analysis.*`, `knowledge.*` |
| `operations` | System administration | `admin.*`, `workflow.*` |
| `productivity` | Scheduling, tasks | `productivity.*`, `calendar.*` |
| `social` | Communication, collaboration | `social.*`, `communication.*` |

## TIER 1 Examples

### Before (TIER 3 - Thin Wrapper)
```yaml
slug: check-availability
name: Check Availability
description: Check calendar availability
prompt_template: |
  Check availability for: {{attendees}}
  {{#if time_range}}Time range: {{time_range}}{{/if}}
  Use check_availability to find open slots.
input_schema:
  type: object
  properties:
    attendees:
      type: array
    time_range:
      type: string
  required:
    - attendees
required_tools:
  - check_availability
```

### After (TIER 1 - High Quality)
```yaml
slug: check-availability
name: Check Availability
description: Find optimal meeting times across multiple calendars with conflict detection
category: productivity
visibility: system
icon: calendar-check
author: LaborForge
tags:
  - calendar
  - scheduling
  - availability
  - meetings

prompt_template: |
  Find optimal meeting times for all participants.

  ## Participants
  {{#each attendees}}
  - {{this}}
  {{/each}}

  {{#if duration}}
  ## Meeting Duration
  {{duration}} minutes
  {{/if}}

  {{#if time_range}}
  ## Preferred Time Range
  {{time_range}}
  {{/if}}

  {{#if timezone}}
  ## Timezone
  {{timezone}}
  {{/if}}

  ## Methodology

  **Phase 1: Calendar Gathering**
  - Use `check_availability(attendees, time_range)` to fetch calendar data
  - Identify each participant's working hours
  - Note any out-of-office or blocked periods

  **Phase 2: Conflict Analysis**
  - Identify all existing commitments
  - Map overlapping busy periods
  - Calculate actual available windows

  **Phase 3: Optimal Slot Finding**
  - Find contiguous available periods matching duration
  - Score slots by:
    - Number of participants available
    - Time of day preferences (avoid early morning/late evening)
    - Buffer time before/after existing meetings

  **Phase 4: Recommendations**
  - Rank top 3-5 meeting slots
  - Note any attendees with conflicts
  - Suggest alternatives if no perfect slot exists

  ## Output Requirements

  Provide:
  1. **Availability summary** for each attendee
  2. **Recommended slots** ranked by suitability
  3. **Conflict warnings** if any attendee unavailable
  4. **Alternative options** if primary slots have issues

input_schema:
  type: object
  properties:
    attendees:
      type: array
      items:
        type: string
      description: List of participant emails or user IDs
    duration:
      type: integer
      default: 30
      description: Meeting duration in minutes
    time_range:
      type: string
      description: Preferred date range (e.g., "next week", "2026-02-20 to 2026-02-25")
    timezone:
      type: string
      description: Timezone for displaying results
  required:
    - attendees

output_schema:
  type: object
  properties:
    availability_summary:
      type: object
      properties:
        total_attendees:
          type: integer
        fully_available:
          type: integer
        partially_available:
          type: integer
        unavailable:
          type: integer
    attendee_status:
      type: array
      items:
        type: object
        properties:
          attendee:
            type: string
          status:
            type: string
            description: available|partial|unavailable
          available_windows:
            type: array
          conflicts:
            type: array
    recommended_slots:
      type: array
      items:
        type: object
        properties:
          start_time:
            type: string
          end_time:
            type: string
          attendees_available:
            type: integer
          score:
            type: number
          notes:
            type: string
    conflicts_detected:
      type: array
      items:
        type: object
        properties:
          attendee:
            type: string
          conflict_type:
            type: string
          suggested_resolution:
            type: string

required_tools:
  - check_availability
  - get_calendar_events

required_capabilities:
  - productivity.scheduling
  - calendar.availability
```

## Quality Checklist

Before submitting a skill, verify:

- [ ] **Slug** is URL-safe and descriptive
- [ ] **Description** clearly explains purpose in one sentence
- [ ] **Category** matches content type
- [ ] **Tags** include 3-5 relevant discovery keywords
- [ ] **prompt_template** has clear objective statement
- [ ] **prompt_template** uses `{{#if}}` for optional inputs
- [ ] **prompt_template** has numbered methodology phases
- [ ] **prompt_template** specifies output expectations
- [ ] **input_schema** has descriptions for all properties
- [ ] **input_schema** marks required fields correctly
- [ ] **output_schema** defines expected response structure
- [ ] **output_schema** includes metadata and status fields
- [ ] **required_tools** lists all MCP tools used
- [ ] **required_capabilities** uses taxonomy format

## Upgrade Process

To upgrade a TIER 3 skill to TIER 1:

1. **Analyze the skill's purpose** - What should it actually accomplish?
2. **Design the methodology** - Break into 3-5 logical phases
3. **Add conditional logic** - Handle optional inputs gracefully
4. **Define output contract** - Create comprehensive output_schema
5. **Add type-specific guidance** - Handle different input types
6. **Include examples** - Show tool calls inline
7. **Test mentally** - Walk through execution flow

## Common Patterns

### Tool Call Examples in Templates
```yaml
prompt_template: |
  Use `tool_name(param1="value", param2={{input}})` to perform action.
```

### Error Handling Guidance
```yaml
prompt_template: |
  **If tool returns no results:**
  - Broaden search criteria
  - Try alternative approaches
  - Report gap to user with suggestions
```

### Multi-Tool Coordination
```yaml
prompt_template: |
  **Phase 1: Gather Data**
  - Use `tool_a(...)` to fetch primary data
  - Use `tool_b(...)` in parallel for supplementary data

  **Phase 2: Synthesize**
  - Combine results from both tools
  - Resolve any conflicts between data sources
```

## Maintaining Quality

- Review skills quarterly for relevance
- Update tool references when APIs change
- Add new conditional paths for edge cases
- Expand output_schema as use patterns emerge
- Collect agent feedback on skill effectiveness
