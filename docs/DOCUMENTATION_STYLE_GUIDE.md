# LaborForge Documentation Style Guide

## Overview

This style guide establishes consistent formatting, structure, and conventions for all LaborForge documentation to ensure clarity, maintainability, and professional presentation.

## Document Structure

### Standard Document Template

```markdown
# [Document Title] - [Subtitle/Context]

## Overview

Brief description of what this document covers and its purpose.

## [Main Section 1]

### [Subsection 1.1]

#### [Sub-subsection 1.1.1]

**Key Points:**
- Bullet point 1
- Bullet point 2

**Code Examples:**
```language
// Code example
```

**Configuration:**
```yaml
# YAML configuration example
```

## [Main Section 2]

### [Subsection 2.1]

## Implementation Details

### [Technical Subsection]

## Related Documentation

- [Link to related doc](./related-doc.md)
- [External reference](https://example.com)

## Status

- **Status**: [Planned/In Progress/Completed]
- **Priority**: [High/Medium/Low]
- **Timeline**: [Estimated duration]
- **Dependencies**: [List dependencies]
```

## Header Hierarchy

### Level 1: Document Title
```markdown
# Document Title - Subtitle/Context
```

### Level 2: Main Sections
```markdown
## Overview
## Architecture
## Implementation
## Configuration
## Testing
## Related Documentation
```

### Level 3: Subsections
```markdown
### Current System
### Enhanced System
### Key Features
### Technical Details
```

### Level 4: Sub-subsections
```markdown
#### Provider Implementation
#### API Endpoints
#### Database Schema
#### Frontend Components
```

## Formatting Conventions

### Code Blocks

#### Language-Specific Code
```markdown
```python
# Python code
def example_function():
    return "example"
```

```typescript
// TypeScript code
interface ExampleInterface {
  property: string;
}
```

```yaml
# YAML configuration
provider: "example"
config:
  setting: "value"
```
```

#### Inline Code
```markdown
Use `function_name()` for function references and `variable_name` for variables.
```

### Lists and Bullets

#### Bullet Points
```markdown
- **Bold Label**: Description of the item
- **Another Label**: Another description
- Regular bullet point without bold
```

#### Numbered Lists
```markdown
1. **Step 1**: Description
2. **Step 2**: Description
3. **Step 3**: Description
```

#### Nested Lists
```markdown
- **Main Category**
  - Sub-item 1
  - Sub-item 2
    - Nested sub-item
```

### Emphasis and Highlighting

#### Bold for Labels and Key Terms
```markdown
- **Priority**: High
- **Status**: In Progress
- **API Endpoint**: `/api/example`
```

#### Italics for Emphasis
```markdown
This is *important* information that needs emphasis.
```

#### Code for Technical Terms
```markdown
The `CascadingConfigManager` handles configuration inheritance.
```

### Tables

```markdown
| Column 1 | Column 2 | Column 3 |
|----------|----------|----------|
| Data 1   | Data 2   | Data 3   |
| Data 4   | Data 5   | Data 6   |
```

### Callouts and Alerts

#### Info Callouts
```markdown
> **ℹ️ Info**: This is informational content.
```

#### Warning Callouts
```markdown
> **⚠️ Warning**: This is a warning message.
```

#### Success Callouts
```markdown
> **✅ Success**: This indicates successful completion.
```

#### Implementation Links
```markdown
> **📋 Implementation Details**: For detailed technical specifications, see the [Implementation Guide](./implementation/) directory.
```

## File Naming Conventions

### Strategic Documents
- `FEATURE_NAME_STRATEGIC_PLAN.md`
- `SYSTEM_ARCHITECTURE_OVERVIEW.md`
- `MULTI_AGENT_ECOSYSTEM_DESIGN.md`

### Implementation Documents
- `FEATURE_NAME_IMPLEMENTATION.md`
- `API_REFERENCE.md`
- `CONFIGURATION_GUIDE.md`
- `TESTING_STRATEGY.md`

### Feature Documentation
- `FEATURE_NAME.md` (main feature doc)
- `FEATURE_NAME_ROADMAP.md` (implementation roadmap)
- `FEATURE_NAME_ARCHITECTURE.md` (technical architecture)

### Project Management
- `PROJECT_NAME_PHASE_X.md` (phase-specific docs)
- `PROJECT_NAME_SUMMARY.md` (project summaries)
- `PROJECT_NAME_ANALYSIS.md` (analysis documents)

## Directory Structure Conventions

### Strategic Level
```
strategic/
├── FEATURE_STRATEGIC_PLAN.md
├── SYSTEM_ARCHITECTURE.md
└── ECOSYSTEM_DESIGN.md
```

### Implementation Level
```
implementation/
├── feature-name/
│   ├── README.md
│   ├── TECHNICAL_ARCHITECTURE.md
│   ├── API_REFERENCE.md
│   ├── CONFIGURATION_GUIDE.md
│   └── TESTING_STRATEGY.md
```

### Planned Features
```
planned-features/
├── feature-name/
│   ├── README.md
│   ├── IMPLEMENTATION_ROADMAP.md
│   └── TECHNICAL_SPECIFICATION.md
```

## Cross-Reference Standards

### Internal Links
```markdown
- [Related Document](./related-doc.md)
- [Implementation Details](./implementation/feature-name/)
- [API Reference](./implementation/feature-name/API_REFERENCE.md)
```

### External Links
```markdown
- [External Documentation](https://example.com/docs)
- [GitHub Repository](https://github.com/example/repo)
```

### Status References
```markdown
- **Status**: See [Project Status](./PROJECT_STATUS.md)
- **Dependencies**: See [Dependencies](./DEPENDENCIES.md)
```

## Content Guidelines

### Document Purpose
- Each document should have a clear, single purpose
- Include a brief overview in the first section
- State the target audience (developers, users, stakeholders)

### Technical Accuracy
- Use precise technical terminology
- Include code examples where appropriate
- Reference actual file paths and function names
- Keep examples up-to-date with current codebase

### Clarity and Readability
- Use short, clear sentences
- Break up long paragraphs
- Use bullet points for lists
- Include diagrams for complex concepts

### Consistency
- Use the same terminology throughout
- Follow the established header hierarchy
- Maintain consistent formatting patterns
- Use standard section names where applicable

## Review Checklist

Before publishing any documentation:

- [ ] Document follows the standard template structure
- [ ] Headers use proper hierarchy (H1 → H2 → H3 → H4)
- [ ] Code blocks have proper language tags
- [ ] Internal links are working and accurate
- [ ] External links are valid
- [ ] File naming follows conventions
- [ ] Content is technically accurate
- [ ] Examples are current and functional
- [ ] Cross-references are properly formatted
- [ ] Status information is up-to-date

## Examples

### Good Example
```markdown
# Agent Memory System - Strategic Plan

## Overview

This document outlines the strategic plan for implementing persistent agent memory capabilities in LaborForge's multi-tenant AI platform.

## Key Features

- **Persistent Memory**: Agents maintain context across conversations
- **Bounded Access**: Memory usage is controlled and monitored
- **Tenant Isolation**: Memory is properly isolated between ecosystems

### Memory Types

#### **Working Memory**
- Short-term context for current conversation
- Automatically managed and cleaned up
- Limited size to prevent memory bloat

#### **Persistent Memory**
- Long-term knowledge and learned patterns
- User-controlled retention policies
- Searchable and queryable by agents

## Implementation Strategy

> **📋 Implementation Details**: For detailed technical specifications, see the [Agent Memory Implementation](./implementation/agent-memory/) directory.

## Related Documentation

- [Multi-Agent Ecosystem](./strategic/GOVERNED_AUTONOMOUS_MULTI_AGENT_ECOSYSTEM.md)
- [Agent Communication Protocol](./implementation/advanced-agent-orchestration/AGENT_COMMUNICATION_PROTOCOL.md)

## Status

- **Status**: Planned
- **Priority**: High
- **Timeline**: 6-8 weeks
- **Dependencies**: Enhanced Tool Calling System (completed)
```

This style guide ensures all LaborForge documentation maintains professional consistency while being clear and maintainable.
