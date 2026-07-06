# BlockMenu Component Pattern Guide

**Version**: 1.0.0  
**Last Updated**: 2025-11-04  
**Standard Since**: v0.31.24

---

## Overview

The **BlockMenu** pattern is the standard navigation menu system for LaborForge. It uses a double-width button layout with icons and descriptions for improved discoverability and user experience.

---

## Component Structure

### Files
- `frontend/src/components/layout/BlockMenu/BlockMenu.tsx` - Main container
- `frontend/src/components/layout/BlockMenu/BlockMenuSection.tsx` - Collapsible sections
- `frontend/src/components/layout/BlockMenu/BlockMenuItem.tsx` - Individual menu buttons

### Usage Locations
- **Main Sidebar**: `frontend/src/components/Sidebar.tsx`
- **Settings Submenu**: `frontend/src/components/settings/SettingsSidebar.tsx`
- **Workflows Submenu**: (Future implementation)

---

## Double-Width Button Style

### Layout Specifications

**Standard Configuration** (as of v0.31.24):
```typescript
{
  layout: 'horizontal', // icon-left, text-right
  dimensions: {
    width: '100%',      // Full-width (12-column grid)
    height: '80px',     // Optimized for description layout
    padding: '16px',    // 2 theme units
  },
  icon: {
    size: '32px',
    position: 'left',
    flexShrink: 0,      // Prevents icon from shrinking
  },
  label: {
    fontSize: '0.875rem',
    fontWeight: 600,
    lineClamp: 1,       // Single line truncation
  },
  description: {
    fontSize: '0.7rem',
    fontWeight: 400,
    lineClamp: 2,       // Maximum 2 lines
    opacity: 0.8,
    color: 'text.secondary',
  }
}
```

### Grid Configuration
```typescript
// ALWAYS use full-width for menu items with descriptions
gridColumns={{ xs: 12, sm: 12, md: 12 }}

// OLD PATTERN (deprecated for described items)
gridColumns={{ xs: 6, sm: 6, md: 6 }} // 2 columns - DON'T USE WITH DESCRIPTIONS
```

---

## Description Writing Guidelines

### Core Principles

1. **Objective** - Describe what the feature IS/DOES, not user actions
2. **Non-Technical** - Accessible to users who don't know technical terms
3. **Concise** - ~40-60 characters (fits 2 lines)
4. **No Personal Pronouns** - Avoid "your", "you", "see", "manage"

### Good Examples ✅

| Menu Item | Good Description | Why It Works |
|-----------|-----------------|--------------|
| Vector Database | "How agents find and access information" | Explains purpose without jargon |
| Content | "Files agents use for context" | Clear, objective, simple |
| Memory | "What agents remember and recall" | Describes the feature itself |
| Tasks | "Scheduled and automated agent work" | Factual, no personal pronouns |
| File Storage | "Where documents and files are stored" | Objective location description |
| Chat History | "Past conversations and messages" | Simple, clear, factual |

### Bad Examples ❌

| Menu Item | Bad Description | Why It's Bad |
|-----------|----------------|--------------|
| Vector Database | "Manage embeddings and semantic search" | Too technical |
| Content | "Upload files for your agents to learn from" | User-focused, personal pronouns |
| Memory | "See what your agents remember" | Personal pronouns, user action |
| Tasks | "Set up automated agent activities" | User action instead of feature description |
| File Storage | "Configure storage providers" | Technical, user action |
| Chat History | "Review past conversations" | User action verb |

### Description Formula

**Preferred Patterns**:
1. **Purpose**: "How agents [verb] [noun]"
   - Example: "How agents find and access information"
2. **Content**: "[What] agents [verb]"
   - Example: "Files agents use for context"
3. **State**: "What agents [verb]"
   - Example: "What agents remember and recall"
4. **Function**: "[Adjective] [noun] and [noun]"
   - Example: "Scheduled and automated agent work"
5. **Location**: "Where [noun] [verb]"
   - Example: "Where documents and files are stored"

---

## Implementation Example

### Adding a New Menu Item

```typescript
// In Sidebar.tsx or SettingsSidebar.tsx

{
  id: 'my-section',
  title: 'My Section',
  icon: <MyIcon />,
  color: '#4CAF50',
  items: [
    { 
      itemKey: 'my-feature',           // Unique key (kebab-case)
      label: 'My Feature',              // Display name (title case)
      description: 'What the feature does for agents', // 40-60 chars, objective
      icon: <FeatureIcon />,            // MUI icon component
      path: `/ecosystem/${slug}/my-feature` // Navigation path
    },
  ]
}
```

### Grid Configuration

```typescript
// For menus WITH descriptions (standard)
<BlockMenu
  sections={menuSections}
  state={menuState}
  gridColumns={{ xs: 12, sm: 12, md: 12 }} // FULL-WIDTH
/>

// For menus WITHOUT descriptions (backward compatibility)
<BlockMenu
  sections={menuSections}
  state={menuState}
  gridColumns={{ xs: 6, sm: 6, md: 6 }} // 2 columns (old pattern)
/>
```

---

## Backward Compatibility

### Optional Descriptions

If `description` is **omitted**, the button automatically reverts to the classic vertical layout:

```typescript
// WITH description (double-width horizontal)
{
  label: 'Dashboard',
  description: 'Overview of activity and status', // HORIZONTAL LAYOUT
  icon: <DashboardIcon />
}

// WITHOUT description (icon-over-text vertical)
{
  label: 'Dashboard',
  // No description property // VERTICAL LAYOUT (classic)
  icon: <DashboardIcon />
}
```

This ensures backward compatibility with existing menus that don't have descriptions yet.

---

## Current Menu Items

### Main Navigation (18 items)

**Ecosystem Section** (9 items):
- Dashboard: "Overview of activity and status"
- Analytics: "Usage, costs, and performance trends"
- Settings: "Model configuration and preferences"
- Memory: "What agents remember and recall"
- Logs: "System activity and error tracking"
- System Monitoring: "Real-time system events and health"
- Ecosystem Management: "Multi-workspace administration"
- All Ecosystems: "Platform-wide workspace overview"
- All Users: "Platform-wide user administration"

**Life Section** (3 items):
- Agents: "Create and configure AI agents"
- User Management: "User roles and access control"
- Invites: "Send workspace invitations"

**Body Section** (2 items):
- Chat: "Conversations with agents"
- Content: "Files agents use for context"

**Mind Section** (4 items):
- Chat History: "Past conversations and messages"
- Vector Database: "How agents find and access information"
- Workflow Builder: "Orchestrate multi-agent collaboration"
- Tasks: "Scheduled and automated agent work"
- System Monitor: "Advanced diagnostics and performance"

### Settings Submenu (14 items)

**Account Section** (1 item):
- User Profile: "Personal information and preferences"

**System Section** (3 items, superuser only):
- Configuration: "Platform-wide system settings"
- OAuth2 Clients: "Third-party authentication integrations"
- Tests: "System testing and diagnostics"

**Ecosystem Section** (2 items):
- Settings: "Workspace name, description, and defaults"
- Privacy & Visibility: "Control workspace access and discovery"

**Providers Section** (5 items):
- LLM Providers: "AI model connections and API keys"
- File Storage: "Where documents and files are stored"
- Email Providers: "Email sending and receiving services"
- Database: "Database connections and configurations"
- MCP Servers: "External tool and service integrations"

**AI & ML Section** (3 items):
- Model Configuration: "Default models for each capability"
- Model Testing: "Test model performance and responses"
- Tool Management: "Functions agents can use"

---

## Testing Checklist

When adding/updating menu items:

- [ ] Description is 40-60 characters
- [ ] No personal pronouns ("your", "you")
- [ ] No user action verbs ("see", "track", "manage")
- [ ] Objective and factual tone
- [ ] Non-technical language
- [ ] Grid is set to `{ xs: 12, sm: 12, md: 12 }` for described items
- [ ] `description` field is added to menu item config
- [ ] Backward compatibility maintained (description is optional)
- [ ] Tested in both light and dark modes
- [ ] Tested on mobile, tablet, and desktop
- [ ] Text doesn't overflow (2-line clamp working)

---

## Future Enhancements

### Planned Improvements
1. **Workflow Submenu**: Apply pattern to workflow builder navigation
2. **Contextual Help**: Tooltip expansion on hover for longer descriptions
3. **Search Integration**: Filter menus by description text
4. **Keyboard Navigation**: Enhanced keyboard shortcuts for menu items
5. **Analytics**: Track which menu items are most/least used

### Experimental Features
- **Icon Variants**: Different icon sizes for different screen sizes
- **Description Truncation**: Smart truncation based on viewport width
- **Animated Transitions**: Subtle animations on expand/collapse
- **Badge Integration**: Show notification counts on menu items

---

## Related Documentation

- **Frontend Architecture**: `.cursor/rules/frontend-architecture.mdc`
- **BlockMenu Components**: `frontend/src/components/layout/BlockMenu/`
- **Main Sidebar**: `frontend/src/components/Sidebar.tsx`
- **Settings Sidebar**: `frontend/src/components/settings/SettingsSidebar.tsx`
- **Changelog**: `docs/project-management/version-control/CHANGELOG.md` (v0.31.24)

---

## Questions?

For questions or suggestions about the menu pattern:
1. Check this guide first
2. Review existing implementations in `Sidebar.tsx` and `SettingsSidebar.tsx`
3. Consult the changelog for pattern evolution history
4. Update this guide when making pattern changes

---

**Last Updated**: 2025-11-04  
**Pattern Version**: 1.0.0  
**Standard Since**: v0.31.24

