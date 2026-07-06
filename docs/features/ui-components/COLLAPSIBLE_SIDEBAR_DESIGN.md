# Collapsible Sidebar Component: Design & Implementation

**Date**: October 5, 2025  
**Status**: 📋 Design Phase  
**Priority**: High (Real Estate Optimization)

---

## Executive Summary

Create a reusable collapsible sidebar component that can be used for both:
1. **Main application navigation** (left sidebar)
2. **Workflow builder node palette** (left sidebar)

This addresses the critical issue of wasted screen real estate, especially on the workflow builder page where both sidebars consume significant horizontal space.

---

## Problem Statement

### Current Issues

**Main Sidebar (280px)**:
- Fixed width of 280px
- Cannot be collapsed to icon-only mode
- Takes up ~18% of screen width on 1536px displays
- No way to reclaim space for content

**Workflow Builder Node Palette (~300px)**:
- Fixed width node palette
- Cannot be collapsed
- Combined with main sidebar = ~580px of horizontal space lost
- Workflow canvas has limited space for complex workflows

**Mobile Consideration**:
- Current sidebar not optimized for mobile
- Future plan: Convert to bottom navigation with icon menu (4 items max)
- Desktop sidebar should prepare for this transition

---

## Design Goals

### Primary Goals
1. **Maximize Content Space** - Reclaim horizontal real estate
2. **Maintain Usability** - Quick access to all menu items
3. **Reusable Component** - Single component for multiple use cases
4. **Smooth Transitions** - Professional animations
5. **Persistent State** - Remember user's collapse preference

### Secondary Goals
1. **Mobile Preparation** - Architecture supports future mobile bottom nav
2. **Accessibility** - Full keyboard navigation and screen reader support
3. **Theme Integration** - Respects dark/light mode
4. **Performance** - No impact on page load or render times

---

## Component Architecture

### Collapsed States

#### State 1: Expanded (Default)
- **Width**: 280px (main) / 300px (workflow palette)
- **Content**: Full text labels, icons, descriptions
- **Use Case**: Primary navigation, detailed browsing

#### State 2: Collapsed (Icons Only)
- **Width**: 64px
- **Content**: Icons only, tooltips on hover
- **Use Case**: Maximized content space, quick access

#### State 3: Mobile (Future)
- **Position**: Bottom of screen
- **Content**: 4 icon buttons
- **Use Case**: Mobile devices < 768px

### Component Structure

```typescript
<CollapsibleSidebar
  // Core Props
  width={280}                    // Expanded width
  collapsedWidth={64}            // Collapsed width
  defaultCollapsed={false}       // Initial state
  position="left"                // "left" | "right"
  
  // Content
  header={<SidebarHeader />}     // Optional header content
  footer={<SidebarFooter />}     // Optional footer content
  children={<MenuContent />}     // Main content
  
  // Behavior
  persistState={true}            // Save collapse state to localStorage
  storageKey="main-sidebar"      // localStorage key
  collapsible={true}             // Can be collapsed
  
  // Styling
  variant="permanent"            // "permanent" | "temporary"
  elevation={0}                  // MUI elevation
  sx={{}}                        // Custom styles
  
  // Callbacks
  onCollapseChange={(collapsed) => {}}
  onHover={(hovering) => {}}     // For peek behavior
/>
```

---

## Implementation Details

### File Structure

```
frontend/src/components/layout/
├── CollapsibleSidebar/
│   ├── index.tsx                    // Main component
│   ├── CollapsibleSidebar.tsx       // Core logic
│   ├── SidebarToggleButton.tsx      // Collapse/expand button
│   ├── SidebarContent.tsx           // Content wrapper
│   ├── SidebarMenuItem.tsx          // Individual menu item
│   ├── SidebarMenuGroup.tsx         // Collapsible group
│   ├── useSidebarState.ts           // State management hook
│   ├── types.ts                     // TypeScript types
│   └── styles.ts                    // Styled components
```

### Core Component

```typescript
// CollapsibleSidebar.tsx
import React, { useState, useEffect } from 'react';
import { Drawer, Box, IconButton, Tooltip, useTheme, useMediaQuery } from '@mui/material';
import { ChevronLeft, ChevronRight, Menu } from '@mui/icons-material';
import { useSidebarState } from './useSidebarState';

interface CollapsibleSidebarProps {
  width?: number;
  collapsedWidth?: number;
  defaultCollapsed?: boolean;
  position?: 'left' | 'right';
  header?: React.ReactNode;
  footer?: React.ReactNode;
  children: React.ReactNode;
  persistState?: boolean;
  storageKey?: string;
  collapsible?: boolean;
  variant?: 'permanent' | 'temporary';
  elevation?: number;
  sx?: object;
  onCollapseChange?: (collapsed: boolean) => void;
  onHover?: (hovering: boolean) => void;
}

export const CollapsibleSidebar: React.FC<CollapsibleSidebarProps> = ({
  width = 280,
  collapsedWidth = 64,
  defaultCollapsed = false,
  position = 'left',
  header,
  footer,
  children,
  persistState = true,
  storageKey = 'sidebar-collapsed',
  collapsible = true,
  variant = 'permanent',
  elevation = 0,
  sx = {},
  onCollapseChange,
  onHover,
}) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  
  // Use custom hook for state management
  const { collapsed, setCollapsed, isHovering, setIsHovering } = useSidebarState({
    defaultCollapsed,
    persistState,
    storageKey,
  });
  
  // Calculate current width
  const currentWidth = collapsed ? collapsedWidth : width;
  
  // Handle collapse toggle
  const handleToggle = () => {
    const newCollapsed = !collapsed;
    setCollapsed(newCollapsed);
    onCollapseChange?.(newCollapsed);
  };
  
  // Handle hover for peek behavior
  const handleMouseEnter = () => {
    if (collapsed) {
      setIsHovering(true);
      onHover?.(true);
    }
  };
  
  const handleMouseLeave = () => {
    if (collapsed) {
      setIsHovering(false);
      onHover?.(false);
    }
  };
  
  return (
    <Drawer
      variant={variant}
      anchor={position}
      open={true}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      sx={{
        width: currentWidth,
        flexShrink: 0,
        '& .MuiDrawer-paper': {
          width: currentWidth,
          boxSizing: 'border-box',
          transition: theme.transitions.create('width', {
            easing: theme.transitions.easing.sharp,
            duration: theme.transitions.duration.enteringScreen,
          }),
          overflowX: 'hidden',
          ...sx,
        },
      }}
      elevation={elevation}
    >
      {/* Header */}
      {header && (
        <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
          {header}
        </Box>
      )}
      
      {/* Main Content */}
      <Box sx={{ flex: 1, overflow: 'auto' }}>
        {children}
      </Box>
      
      {/* Footer */}
      {footer && (
        <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
          {footer}
        </Box>
      )}
      
      {/* Toggle Button */}
      {collapsible && (
        <Box
          sx={{
            position: 'absolute',
            top: '50%',
            [position === 'left' ? 'right' : 'left']: -16,
            transform: 'translateY(-50%)',
            zIndex: theme.zIndex.drawer + 1,
          }}
        >
          <Tooltip title={collapsed ? 'Expand' : 'Collapse'} placement={position === 'left' ? 'right' : 'left'}>
            <IconButton
              onClick={handleToggle}
              size="small"
              sx={{
                bgcolor: 'background.paper',
                border: 1,
                borderColor: 'divider',
                boxShadow: 2,
                '&:hover': {
                  bgcolor: 'action.hover',
                },
              }}
            >
              {position === 'left' ? (
                collapsed ? <ChevronRight /> : <ChevronLeft />
              ) : (
                collapsed ? <ChevronLeft /> : <ChevronRight />
              )}
            </IconButton>
          </Tooltip>
        </Box>
      )}
    </Drawer>
  );
};
```

### State Management Hook

```typescript
// useSidebarState.ts
import { useState, useEffect } from 'react';

interface UseSidebarStateProps {
  defaultCollapsed: boolean;
  persistState: boolean;
  storageKey: string;
}

export const useSidebarState = ({
  defaultCollapsed,
  persistState,
  storageKey,
}: UseSidebarStateProps) => {
  // Load initial state from localStorage if persistence enabled
  const getInitialState = () => {
    if (!persistState) return defaultCollapsed;
    
    const stored = localStorage.getItem(storageKey);
    return stored !== null ? JSON.parse(stored) : defaultCollapsed;
  };
  
  const [collapsed, setCollapsedState] = useState(getInitialState);
  const [isHovering, setIsHovering] = useState(false);
  
  // Save to localStorage when state changes
  const setCollapsed = (value: boolean) => {
    setCollapsedState(value);
    
    if (persistState) {
      localStorage.setItem(storageKey, JSON.stringify(value));
    }
  };
  
  return {
    collapsed,
    setCollapsed,
    isHovering,
    setIsHovering,
  };
};
```

### Menu Item Component

```typescript
// SidebarMenuItem.tsx
import React from 'react';
import { ListItemButton, ListItemIcon, ListItemText, Tooltip, alpha } from '@mui/material';
import { NavLink } from 'react-router-dom';

interface SidebarMenuItemProps {
  text: string;
  icon: React.ReactNode;
  path: string;
  collapsed: boolean;
  onClick?: () => void;
  disabled?: boolean;
  badge?: number;
}

export const SidebarMenuItem: React.FC<SidebarMenuItemProps> = ({
  text,
  icon,
  path,
  collapsed,
  onClick,
  disabled = false,
  badge,
}) => {
  const content = (
    <ListItemButton
      component={NavLink}
      to={path}
      onClick={onClick}
      disabled={disabled}
      sx={{
        minHeight: 48,
        justifyContent: collapsed ? 'center' : 'initial',
        px: 2.5,
        '&.active': {
          bgcolor: (theme) => alpha(theme.palette.primary.main, 0.12),
          borderLeft: 3,
          borderColor: 'primary.main',
        },
      }}
    >
      <ListItemIcon
        sx={{
          minWidth: 0,
          mr: collapsed ? 0 : 3,
          justifyContent: 'center',
        }}
      >
        {icon}
      </ListItemIcon>
      
      {!collapsed && (
        <ListItemText 
          primary={text}
          sx={{
            opacity: collapsed ? 0 : 1,
            transition: 'opacity 0.2s',
          }}
        />
      )}
      
      {!collapsed && badge && (
        <Box
          sx={{
            bgcolor: 'error.main',
            color: 'white',
            borderRadius: '50%',
            width: 20,
            height: 20,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '0.75rem',
            fontWeight: 'bold',
          }}
        >
          {badge}
        </Box>
      )}
    </ListItemButton>
  );
  
  // Wrap in tooltip when collapsed
  if (collapsed) {
    return (
      <Tooltip title={text} placement="right" arrow>
        {content}
      </Tooltip>
    );
  }
  
  return content;
};
```

---

## Integration Plans

### 1. Main Application Sidebar

**File**: `frontend/src/components/Sidebar.tsx`

**Changes**:
```typescript
// Before
<Drawer
  variant="permanent"
  sx={{ width: drawerWidth, ... }}
>
  {/* Menu content */}
</Drawer>

// After
<CollapsibleSidebar
  width={280}
  collapsedWidth={64}
  defaultCollapsed={false}
  position="left"
  persistState={true}
  storageKey="main-sidebar-collapsed"
  header={<EcosystemSwitcher />}
  footer={<ThemeToggle />}
>
  {/* Existing menu groups */}
</CollapsibleSidebar>
```

**Benefits**:
- Reclaim ~216px of horizontal space when collapsed
- Maintain full functionality with tooltips
- Improve workflow builder experience

### 2. Workflow Builder Node Palette

**File**: `frontend/src/components/workflows/NodePalette.tsx`

**Changes**:
```typescript
// Before
<Box sx={{ width: 300, ... }}>
  {/* Node palette content */}
</Box>

// After
<CollapsibleSidebar
  width={300}
  collapsedWidth={64}
  defaultCollapsed={false}
  position="left"
  persistState={true}
  storageKey="workflow-palette-collapsed"
  header={
    <Typography variant="h6">Node Library</Typography>
  }
>
  {/* Existing node palette content */}
</CollapsibleSidebar>
```

**Collapsed State Behavior**:
- Show category icons only
- Tooltip shows category name + node count
- Click category icon to expand temporarily (hover overlay)
- Drag nodes from overlay to canvas

**Benefits**:
- Reclaim ~236px when collapsed
- Combined with main sidebar collapse = ~452px reclaimed
- Significantly more canvas space for complex workflows

---

## Responsive Behavior

### Desktop (> 1024px)
- **Expanded**: Full width with text labels
- **Collapsed**: Icon-only with tooltips
- **Toggle**: Circular button on sidebar edge
- **Hover**: Optional peek behavior (expand on hover when collapsed)

### Tablet (768px - 1024px)
- **Default**: Collapsed to icons
- **Expand**: Temporary overlay on click
- **Auto-collapse**: After navigation

### Mobile (< 768px) - Future
- **Main Nav**: Bottom navigation bar (4 icons)
- **Workflow Palette**: Floating action button → drawer
- **Full Screen**: Maximize content area

---

## Animation & Transitions

### Collapse/Expand Animation
```typescript
transition: theme.transitions.create('width', {
  easing: theme.transitions.easing.sharp,
  duration: theme.transitions.duration.enteringScreen, // 225ms
})
```

### Content Fade
```typescript
// Text fades out when collapsing
opacity: collapsed ? 0 : 1,
transition: 'opacity 150ms ease-in-out'
```

### Icon Movement
```typescript
// Icons center when collapsed
justifyContent: collapsed ? 'center' : 'flex-start',
transition: 'all 200ms ease-in-out'
```

### Hover Peek (Optional)
```typescript
// Temporarily expand on hover when collapsed
width: collapsed && isHovering ? expandedWidth : currentWidth,
transition: 'width 200ms ease-in-out'
```

---

## Accessibility

### Keyboard Navigation
- **Tab**: Navigate through menu items
- **Enter/Space**: Activate menu item
- **Arrow Keys**: Navigate within groups
- **Escape**: Close temporary overlays
- **Ctrl+B**: Toggle sidebar collapse (global shortcut)

### Screen Reader Support
```typescript
<IconButton
  onClick={handleToggle}
  aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
  aria-expanded={!collapsed}
  aria-controls="sidebar-content"
>
  {/* Icon */}
</IconButton>

<Box
  id="sidebar-content"
  role="navigation"
  aria-label="Main navigation"
>
  {/* Menu items */}
</Box>
```

### Focus Management
- Maintain focus on toggle button after collapse/expand
- Announce state changes to screen readers
- Visible focus indicators on all interactive elements

---

## Performance Considerations

### Optimization Strategies

1. **Lazy Rendering**
   - Don't render hidden text content when collapsed
   - Use CSS visibility instead of conditional rendering

2. **Memoization**
   - Memoize menu items to prevent unnecessary re-renders
   - Use `React.memo` for menu item components

3. **Transition Performance**
   - Use `transform` and `opacity` for animations (GPU accelerated)
   - Avoid animating `width` of content (use wrapper)

4. **State Persistence**
   - Debounce localStorage writes
   - Use `useEffect` cleanup to prevent memory leaks

### Bundle Size Impact
- **Estimated**: +5KB gzipped
- **Dependencies**: None (uses existing MUI components)
- **Tree Shaking**: Fully tree-shakeable

---

## Implementation Phases

### Phase 1: Core Component ✅ COMPLETE
- [x] Create `CollapsibleSidebar` component
- [x] Implement collapse/expand logic
- [x] Add state persistence
- [x] Create menu item components
- [x] Add animations and transitions
- [x] Context system for state sharing

**Completed**: 2025-10-05  
**Commit**: `2a5cff6` - feat: implement CollapsibleSidebar component system

### Phase 2: Main Sidebar Integration ✅ COMPLETE
- [x] Refactor existing `Sidebar.tsx` to use new component
- [x] Migrate menu groups
- [x] Test with all menu items
- [x] Ensure RBAC still works
- [x] Test theme integration

**Completed**: 2025-10-05  
**Commit**: `2709b0a` - feat: integrate CollapsibleSidebar into main Sidebar

### Phase 3: Workflow Palette Integration ✅ COMPLETE
- [x] Refactor `NodePalette.tsx` to use new component
- [x] Implement collapsed state for categories
- [x] Add category icons with node counts
- [x] Test drag-and-drop from collapsed state (preserved)
- [x] Ensure search still works

**Completed**: 2025-10-05  
**Commit**: `8559c49` - feat: integrate CollapsibleSidebar into workflow NodePalette

### Phase 4: Polish & Testing ⏳ READY FOR USER TESTING
- [ ] User testing and feedback
- [ ] Accessibility audit (if needed)
- [ ] Cross-browser testing (if issues arise)
- [ ] Performance optimization (if needed)
- [ ] Additional documentation (if needed)

**Status**: Core implementation complete, ready for real-world testing

---

## Success Metrics

### User Experience
- **Space Reclaimed**: Up to 452px horizontal space when both sidebars collapsed
- **Navigation Speed**: No increase in time to reach menu items
- **User Adoption**: 50%+ users use collapse feature within first week
- **Satisfaction**: Positive feedback on space optimization

### Technical Metrics
- **Performance**: No impact on page load times
- **Bundle Size**: < 10KB increase
- **Accessibility**: WCAG 2.1 AA compliance
- **Browser Support**: All modern browsers

---

## Future Enhancements

### Phase 5: Mobile Bottom Navigation (Future)
- Convert main sidebar to bottom navigation on mobile
- 4 icon buttons: Workspace, AI & Agents, Content, Settings
- Fly-up submenus on tap
- Prepare architecture during desktop implementation

### Advanced Features
- **Auto-collapse**: Automatically collapse on small screens
- **Smart Peek**: Expand on hover with delay
- **Favorites**: Pin frequently used items
- **Search**: Global search within collapsed sidebar
- **Customization**: User-configurable collapse behavior

---

## Dependencies

### Required Packages
- ✅ Material-UI (already included)
- ✅ React Router (already included)
- ✅ Framer Motion (optional, for advanced animations)

### No New Dependencies Required
All functionality can be implemented with existing packages.

---

## Conclusion

The collapsible sidebar component will:

1. **Maximize Content Space** - Reclaim up to 452px of horizontal space
2. **Maintain Usability** - Full functionality with tooltips and peek behavior
3. **Reusable Design** - Single component for multiple use cases
4. **Future-Proof** - Architecture supports mobile bottom navigation
5. **Professional UX** - Smooth animations and accessibility

**Estimated Development Time**: 2 weeks  
**Impact**: High (significant UX improvement)  
**Priority**: High (addresses critical real estate issue)

---

**Document Version**: 1.0  
**Last Updated**: October 5, 2025  
**Next Review**: After Phase 1 completion
