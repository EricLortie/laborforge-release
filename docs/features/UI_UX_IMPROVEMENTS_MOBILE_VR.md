# UI/UX Improvements for Mobile & VR Experience

## Design Philosophy

**LaborForge should feel like:**
- 🤳 **Mobile**: A native app (iOS/Android), not a website
- 💼 **Desktop**: A POS system (Square/Toast/Clover), not a traditional web app

### What This Means Technically

#### Mobile: Native App Feel
**Inspiration**: iOS Human Interface Guidelines, Material Design 3

**Characteristics**:
```
✅ Full-screen, immersive (no browser chrome visible)
✅ Bottom navigation (thumb-friendly)
✅ Large touch targets (48-56px minimum)
✅ Gesture-based interactions (swipe, long-press)
✅ Card-based layouts with clear hierarchy
✅ Fast, purposeful animations (200-300ms)
✅ Haptic feedback where appropriate
✅ Pull-to-refresh patterns
✅ Native scrolling behavior
✅ Offline-first mentality
```

**Technical Implementation**:
- **PWA with app-like behavior**: `manifest.json`, service workers
- **Touch-optimized components**: Bottom sheets, floating action buttons
- **Mobile-first breakpoints**: Design for 375px first, scale up
- **Reduced nav chrome**: Full-screen modals, slide-out drawers
- **Native transitions**: `transform` and `opacity` animations only
- **System fonts**: `-apple-system, BlinkMacSystemFont, 'Segoe UI'`

**Examples in Code**:
```tsx
// Bottom Navigation (mobile)
<BottomNavigation sx={{ 
  position: 'fixed', 
  bottom: 0, 
  left: 0, 
  right: 0,
  zIndex: 1000 
}} />

// Full-screen modal (not dialog)
<Drawer 
  anchor="bottom" 
  variant="temporary"
  PaperProps={{ 
    sx: { 
      height: '90vh', 
      borderTopLeftRadius: 16,
      borderTopRightRadius: 16 
    } 
  }} 
/>

// Card-based layout
<Grid container spacing={2} sx={{ p: 2 }}>
  <Grid item xs={12}>
    <Card elevation={1} /> {/* Not elevation={3}, subtle */}
  </Grid>
</Grid>
```

#### Desktop: POS System Efficiency
**Inspiration**: Square Register, Toast POS, Clover Station, Lightspeed

**Characteristics**:
```
✅ Task-focused, minimal decoration
✅ Large, square action buttons
✅ High-contrast, scannable layouts
✅ Keyboard shortcuts everywhere
✅ Quick-access side panels
✅ Dense information when needed
✅ Fast workflows (2-3 clicks max)
✅ Clear visual grouping
✅ Status indicators always visible
✅ Undo/redo prominent
```

**Technical Implementation**:
- **Grid-based layouts**: Fixed columns, not fluid
- **Keyboard-first**: Every action has a shortcut
- **Toolbar approach**: Actions at top, content below
- **Split-pane layouts**: Sidebar + main content + details panel
- **Monospaced data**: Use `fontFamily: 'monospace'` for IDs, codes
- **Status chips**: Colored badges for states (enabled/disabled, active/pending)

**Examples in Code**:
```tsx
// POS-style toolbar
<AppBar position="static" color="default" elevation={0}>
  <Toolbar sx={{ gap: 1, borderBottom: 1, borderColor: 'divider' }}>
    <Button variant="contained" size="large" sx={{ minWidth: 100 }}>
      New Agent
    </Button>
    <Button variant="outlined" size="large" sx={{ minWidth: 100 }}>
      Import
    </Button>
    <Divider orientation="vertical" flexItem />
    <TextField size="small" placeholder="Search..." />
  </Toolbar>
</AppBar>

// POS-style grid (Square Register layout)
<Box sx={{ display: 'grid', gridTemplateColumns: '1fr 300px', height: '100vh' }}>
  {/* Main content area */}
  <Box sx={{ p: 2, overflow: 'auto', bgcolor: 'grey.50' }}>
    <Grid container spacing={2}>
      {agents.map(agent => (
        <Grid item xs={12} sm={6} md={4} lg={3}>
          <Card sx={{ aspectRatio: '1/1' }}> {/* Square cards */}
            <CardContent sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%' }}>
              <Avatar sx={{ width: 64, height: 64, mb: 2 }} />
              <Typography variant="h6">{agent.name}</Typography>
              <Chip label={agent.status} size="small" />
            </CardContent>
          </Card>
        </Grid>
      ))}
    </Grid>
  </Box>
  
  {/* Side panel (like POS order summary) */}
  <Paper sx={{ p: 2, borderLeft: 1, borderColor: 'divider', overflow: 'auto' }}>
    <Typography variant="h6" gutterBottom>Quick Actions</Typography>
    <Stack spacing={1}>
      <Button variant="contained" fullWidth size="large" sx={{ py: 2 }}>
        Deploy Agent
      </Button>
      <Button variant="outlined" fullWidth size="large" sx={{ py: 2 }}>
        Test Chat
      </Button>
    </Stack>
  </Paper>
</Box>

// POS-style status indicators
<Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
  <Box sx={{ width: 12, height: 12, borderRadius: '50%', bgcolor: 'success.main' }} />
  <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
    ONLINE
  </Typography>
</Box>
```

### Real-World POS System Patterns to Emulate

#### 1. Square Register
- **Grid of square buttons** for products/agents
- **Right sidebar** for cart/current selection
- **Large, high-contrast** action buttons
- **Color-coded** status (green=active, red=disabled, yellow=warning)

#### 2. Toast POS
- **Top toolbar** with primary actions
- **Multi-column layout** with fixed widths
- **Quick-access tabs** for different sections
- **Prominent search** at the top

#### 3. Clover Station
- **Card-based** item selection
- **Bottom action bar** for primary CTAs
- **Side drawer** for details
- **Large touch targets** (designed for use while standing)

### Responsive Behavior

```
Mobile (< 900px):
- Bottom navigation
- Full-screen cards
- Swipe gestures
- Floating action button
- Pull-to-refresh

Desktop (≥ 900px):
- Top toolbar
- Grid layout with sidebar
- Keyboard shortcuts
- Hover states
- Right-click context menus
```

---

## Overview
Design improvements to make LaborForge optimized for mobile and VR experiences with square, centered buttons, improved menus, and consistent card button layouts.

---

## 1. Menu & Submenu Improvements

### Current Implementation
**Desktop Sidebar**: `frontend/src/components/layout/CollapsibleSidebar/SidebarMenuGroup.tsx`
- Horizontal layout: icon + text side-by-side
- Small icons (18-20px)
- Compact vertical spacing
- Expand/collapse arrows

**Mobile Bottom Nav**: `frontend/src/components/settings/SettingsMobileBottomNav.tsx`
- Tabs at bottom with small icons
- Opens drawer with horizontal list items
- Icon + text side-by-side in drawer

### Proposed Changes

#### Visual Design
```
┌─────────────┐
│    [Icon]   │  ← Centered icon (24px for main menu, 20px for submenu)
│   Button    │  ← Centered text
│   Label     │
└─────────────┘
```

**Square Button Style**:
- Width: 80-100px (mobile), 100-120px (desktop)
- Height: Match width (square)
- Border-radius: 8-12px
- Icon size: 24px (menu), 20px (submenu)
- Text: Small for submenu, medium for main menu

**Vertical Layout**:
- Icon centered on top
- Text centered below icon
- More padding: `py: 3` (menu), `py: 2` (submenu)

#### Component Structure
Both menu types should use **the same base component** with different configurations:

**New Component**: `frontend/src/components/layout/SquareMenuButton.tsx`
```typescript
interface SquareMenuButtonProps {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  active?: boolean;
  size?: 'small' | 'medium' | 'large'; // Controls icon/text size
  variant?: 'menu' | 'submenu';
}
```

**Configuration Differences**:
| Aspect | Main Menu | Submenu |
|--------|-----------|---------|
| Icon Size | 24px | 20px |
| Text Size | 0.875rem | 0.75rem |
| Button Size | 100-120px | 80-100px |
| Padding | py: 3, px: 2 | py: 2, px: 1.5 |
| Font Weight | 500 | 400 |

### Implementation Files to Modify

1. **Create Base Component**:
   - `frontend/src/components/layout/SquareMenuButton.tsx` (NEW)
   - Reusable square button with icon-over-text layout

2. **Update Settings Sidebar**:
   - `frontend/src/components/settings/SettingsSidebar.tsx`
   - Replace `SidebarMenuGroup` with grid of `SquareMenuButton`
   - Use 2-3 columns on desktop

3. **Update Mobile Bottom Nav**:
   - `frontend/src/components/settings/SettingsMobileBottomNav.tsx`
   - Replace horizontal tabs with grid of `SquareMenuButton`
   - Use 3-4 columns on mobile
   - Drawer contents also use `SquareMenuButton` (smaller variant)

4. **Unify Menu Configuration**:
   - `frontend/src/components/settings/SettingsSidebar.tsx` already has `getSettingsMenuGroups()`
   - This function should be used by both desktop and mobile
   - Configuration drives both implementations

---

## 2. Ecosystem Selector Improvements

### Current Implementation
**File**: `frontend/src/components/EcosystemSwitcher.tsx`

**Current Design**:
- Standard MUI Select dropdown
- Horizontal layout: icon + text + chip
- Small icons (16px)
- Cramped for mobile/VR

### Proposed Changes

#### Visual Design
```
┌──────────────────────┐
│     [Business]       │  ← Large centered icon (32px)
│   Ecosystem Name     │  ← Centered, bold
│      [Admin]         │  ← Role chip, centered
└──────────────────────┘
```

**Improvements**:
1. **Card-based layout** instead of dropdown
2. **Grid of ecosystem cards** (2 columns mobile, 3-4 desktop)
3. **Square cards** with icon-over-text
4. **Larger touch targets**: 120-150px squares
5. **Visual hierarchy**: Icon → Name → Role badge

#### New Component Structure

**Replace Select with Grid**:
```typescript
<Grid container spacing={2}>
  {ecosystems.map((ecosystem) => (
    <Grid item xs={6} sm={4} md={3}>
      <Card 
        onClick={() => handleSelect(ecosystem.slug)}
        sx={{
          aspectRatio: '1/1',
          cursor: 'pointer',
          border: selected ? 2 : 1,
          borderColor: selected ? 'primary.main' : 'divider'
        }}
      >
        <CardContent sx={{ 
          display: 'flex', 
          flexDirection: 'column', 
          alignItems: 'center',
          justifyContent: 'center',
          height: '100%',
          gap: 1
        }}>
          <BusinessIcon sx={{ fontSize: 32 }} />
          <Typography variant="body1" fontWeight={600} align="center">
            {ecosystem.name}
          </Typography>
          <Chip label={ecosystem.role} size="small" />
        </CardContent>
      </Card>
    </Grid>
  ))}
</Grid>
```

### Implementation Files

1. **Modify Ecosystem Switcher**:
   - `frontend/src/components/EcosystemSwitcher.tsx`
   - Replace `<Select>` with grid of square cards
   - Add dialog/modal for ecosystem selection
   - Keep current state management logic

2. **New Component (Optional)**:
   - `frontend/src/components/EcosystemSelectorCard.tsx`
   - Reusable square card for ecosystem selection
   - Used in switcher and potentially onboarding

---

## 3. Card Button Layout Component

### Current Patterns in Codebase

**Discovered Card Button Layouts**:

1. **EcosystemCard** (`frontend/src/components/discovery/EcosystemCard.tsx`):
   - 3-4 buttons wrapped in CardActions
   - Mix of `Button` components
   - **Problem**: No grid, just `flexWrap`
   ```jsx
   <CardActions>
     <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
       <Button>View Details</Button>
       <Button>Chat</Button>
       <Button>Login</Button>
       <Button>Fork</Button>
     </Box>
   </CardActions>
   ```

2. **AgentCard** (`frontend/src/components/AgentCard.tsx`):
   - 1 primary button + 4 icon buttons
   - Horizontal flex layout
   - **Problem**: Not responsive, no grid
   ```jsx
   <CardActions>
     <Box sx={{ display: 'flex', gap: 0.5, width: '100%' }}>
       <Button variant="contained" startIcon={<ChatIcon />} sx={{ flex: 1 }}>
         Chat
       </Button>
       <IconButton><ViewIcon /></IconButton>
       <IconButton><ToggleIcon /></IconButton>
       <IconButton><EditIcon /></IconButton>
       <IconButton><DeleteIcon /></IconButton>
     </Box>
   </CardActions>
   ```

3. **DocumentCard** (likely similar pattern)
4. **ProviderConfigurationTab** (dialog actions)
5. **MCPServerTab** (likely similar)
6. **WorkflowsListPage** (card actions)
7. **VectorDBPage** (card actions)
8. **TasksPage** (card actions)

### Proposed Solution: Reusable CardButtonLayout Component

#### Button Layout Rules
```
1 button:  [━━━━━━━━━━]          (full width)

2 buttons: [━━━━━][━━━━━]        (2 columns)

3 buttons: [━━━━][━━━━][━━━━]    (3 columns)

4 buttons: [━━━━][━━━━]          (2 rows, 2 cols)
           [━━━━][━━━━]

5 buttons: [━━━━][━━━━]          (2 rows of 2)
           [━━━━][━━━━]
           [━━━━━━━━━━]          (1 row of 1)
```

#### Component Design

**New Component**: `frontend/src/components/CardButtonLayout.tsx`

```typescript
interface CardButton {
  label: string;
  icon?: React.ReactNode;
  onClick: () => void;
  variant?: 'contained' | 'outlined' | 'text';
  color?: 'primary' | 'secondary' | 'error' | 'warning' | 'info' | 'success';
  disabled?: boolean;
  loading?: boolean;
  startIcon?: React.ReactNode;
  endIcon?: React.ReactNode;
}

interface CardButtonLayoutProps {
  buttons: CardButton[];
  orientation?: 'horizontal' | 'vertical'; // Default: horizontal
  equalWidth?: boolean; // Default: true
  spacing?: number; // Default: 1
  squareButtons?: boolean; // Default: false
}

export function CardButtonLayout({ 
  buttons, 
  orientation = 'horizontal',
  equalWidth = true,
  spacing = 1,
  squareButtons = false
}: CardButtonLayoutProps) {
  // Calculate grid layout based on button count
  const getGridLayout = () => {
    const count = buttons.length;
    
    if (count === 1) return { columns: 1, rows: 1 };
    if (count === 2) return { columns: 2, rows: 1 };
    if (count === 3) return { columns: 3, rows: 1 };
    if (count === 4) return { columns: 2, rows: 2 };
    if (count === 5) return { columns: 2, rows: 3 }; // 2+2+1
    
    // For 6+, use 3 columns
    return { 
      columns: 3, 
      rows: Math.ceil(count / 3) 
    };
  };

  const { columns } = getGridLayout();

  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: `repeat(${columns}, 1fr)`,
        gap: spacing,
        width: '100%'
      }}
    >
      {buttons.map((button, index) => {
        // 5 buttons: last button spans 2 columns
        const isLastOfFive = buttons.length === 5 && index === 4;
        
        return (
          <Button
            key={index}
            variant={button.variant || 'contained'}
            color={button.color || 'primary'}
            onClick={button.onClick}
            disabled={button.disabled}
            startIcon={button.startIcon}
            endIcon={button.endIcon}
            fullWidth={equalWidth}
            sx={{
              gridColumn: isLastOfFive ? 'span 2' : 'span 1',
              aspectRatio: squareButtons ? '1/1' : 'auto',
              ...(squareButtons && {
                flexDirection: 'column',
                gap: 0.5,
                py: 2
              })
            }}
          >
            {button.icon && squareButtons && (
              <Box sx={{ fontSize: 20 }}>
                {button.icon}
              </Box>
            )}
            <Typography 
              variant={squareButtons ? 'caption' : 'button'}
              sx={{ textAlign: 'center' }}
            >
              {button.label}
            </Typography>
          </Button>
        );
      })}
    </Box>
  );
}
```

#### Usage Example

```tsx
// Replace CardActions content
<CardActions sx={{ p: 2 }}>
  <CardButtonLayout
    squareButtons={true}
    buttons={[
      {
        label: 'View',
        icon: <ViewIcon />,
        onClick: handleView,
        variant: 'contained',
        color: 'primary'
      },
      {
        label: 'Edit',
        icon: <EditIcon />,
        onClick: handleEdit,
        variant: 'outlined'
      },
      {
        label: 'Delete',
        icon: <DeleteIcon />,
        onClick: handleDelete,
        variant: 'outlined',
        color: 'error'
      }
    ]}
  />
</CardActions>
```

### Files That Use Card Button Pattern

**Files to Update** (15 files identified):

1. `frontend/src/components/discovery/EcosystemCard.tsx` - ⭐ **Priority**
   - Currently: 3-4 buttons with flexWrap
   - Update to: CardButtonLayout with 3-4 buttons

2. `frontend/src/components/AgentCard.tsx` - ⭐ **Priority**
   - Currently: 1 button + 4 icon buttons
   - Update to: CardButtonLayout with 5 square buttons

3. `frontend/src/components/DocumentCard.tsx`
   - Review and update with CardButtonLayout

4. `frontend/src/components/artifacts/CardListArtifact.tsx`
   - Check if uses card buttons

5. `frontend/src/components/settings/ProviderConfigurationTab.tsx`
   - Dialog actions, may need CardButtonLayout

6. `frontend/src/components/settings/MCPServerTab.tsx`
   - Check for card buttons

7. `frontend/src/components/settings/ToolManagementTab.tsx`
   - Check for card buttons

8. `frontend/src/components/file-processing/FileProcessingTabPanel.tsx`
   - Check for card buttons

9. `frontend/src/pages/DiscoverPage.tsx`
   - Uses EcosystemCard (will inherit changes)

10. `frontend/src/pages/PublicEcosystemPage.tsx`
    - May have action buttons

11. `frontend/src/pages/TasksPage.tsx`
    - Task cards likely have actions

12. `frontend/src/pages/WorkflowsListPage.tsx`
    - Workflow cards with actions

13. `frontend/src/pages/VectorDBPage.tsx`
    - Vector DB cards with actions

14. `frontend/src/pages/ContentPage.tsx`
    - Content cards with actions

---

## 4. Implementation Roadmap

### Phase 1: Foundation (Create Reusable Components)
**Priority: HIGH**

1. **Create CardButtonLayout Component**
   - File: `frontend/src/components/CardButtonLayout.tsx`
   - Implement grid-based layout with 1-5 button support
   - Support square button mode with icon-over-text
   - Comprehensive prop interface

2. **Create SquareMenuButton Component**
   - File: `frontend/src/components/layout/SquareMenuButton.tsx`
   - Icon-over-text square button
   - Configurable sizes (small, medium, large)
   - Active state styling
   - Touch-friendly (48px minimum)

### Phase 2: Update Card Components
**Priority: HIGH**

3. **Update EcosystemCard**
   - Replace CardActions with CardButtonLayout
   - Square buttons for: View Details, Chat, Login, Fork
   - Test with 2, 3, and 4 button scenarios

4. **Update AgentCard**
   - Replace mixed button layout with CardButtonLayout
   - 5 square buttons: Chat, View, Toggle, Edit, Delete
   - Maintain icon + text style

5. **Update Other Card Components**
   - DocumentCard
   - TasksPage cards
   - WorkflowsListPage cards
   - VectorDBPage cards
   - ContentPage cards

### Phase 3: Update Navigation Menus
**Priority: MEDIUM**

6. **Update Settings Sidebar (Desktop)**
   - Replace SidebarMenuGroup with grid of SquareMenuButton
   - 2-3 columns
   - More vertical spacing

7. **Update Settings Mobile Bottom Nav**
   - Replace horizontal tabs with grid of SquareMenuButton
   - 3-4 columns
   - Drawer uses smaller SquareMenuButton

### Phase 4: Update Ecosystem Selector
**Priority: MEDIUM**

8. **Redesign EcosystemSwitcher**
   - Replace Select dropdown with grid of square cards
   - Large icons (32px)
   - Better touch targets
   - Modal/dialog for selection

### Phase 5: Polish & Consistency
**Priority: LOW**

9. **Theme Updates**
   - Add square button variants to theme
   - Standardize spacing for card actions
   - VR-friendly focus states

10. **Documentation**
    - Usage examples for CardButtonLayout
    - Design guidelines for square buttons
    - Mobile/VR best practices

---

## Design Specifications

### Touch Target Sizes
- **Minimum**: 48px × 48px (mobile)
- **Recommended**: 56px × 56px (VR)
- **Menu buttons**: 80-120px square
- **Card buttons**: Full width, 48px+ height (or square)

### Spacing
- **Between buttons**: 8px (theme.spacing(1))
- **Card padding**: 16px (theme.spacing(2))
- **Vertical spacing in menus**: 24px (theme.spacing(3))

### Typography
- **Menu labels**: 0.875rem (14px), weight 500
- **Submenu labels**: 0.75rem (12px), weight 400
- **Card button text**: 0.875rem (14px), weight 600

### Icons
- **Menu icons**: 24px
- **Submenu icons**: 20px
- **Card button icons**: 20px

### Border Radius
- **Square buttons**: 8-12px
- **Cards**: 8px (theme default)

---

## Benefits

### Mobile Experience
✅ Larger touch targets (48-56px minimum)
✅ Square buttons easier to tap
✅ Icon-over-text more readable
✅ Consistent spacing improves scannability
✅ Grid layouts prevent wrapping issues

### VR Experience
✅ Square buttons easier to target with controllers
✅ Larger icons improve visibility
✅ Centered layouts work better with head tracking
✅ Consistent button sizes reduce targeting errors
✅ High contrast makes buttons stand out

### Consistency
✅ Reusable components across all cards
✅ Same menu component for desktop and mobile
✅ Predictable button layouts
✅ Unified design language

### Maintainability
✅ Single CardButtonLayout component
✅ Single SquareMenuButton component
✅ Configuration-driven menus
✅ Easy to add new buttons to cards
✅ Consistent behavior across app

---

## Testing Checklist

- [ ] CardButtonLayout with 1, 2, 3, 4, 5 buttons
- [ ] Square button mode with icons
- [ ] EcosystemCard on mobile and desktop
- [ ] AgentCard on mobile and desktop
- [ ] Settings menu on mobile (portrait and landscape)
- [ ] Settings menu on desktop (various screen sizes)
- [ ] Ecosystem selector on mobile
- [ ] Touch target sizes (48px+ everywhere)
- [ ] Keyboard navigation
- [ ] Screen reader accessibility
- [ ] VR headset testing (if available)

---

## Files Summary

### New Files to Create
1. `frontend/src/components/CardButtonLayout.tsx` - Reusable card button grid
2. `frontend/src/components/layout/SquareMenuButton.tsx` - Square menu button

### Files to Modify
**High Priority** (2):
1. `frontend/src/components/discovery/EcosystemCard.tsx`
2. `frontend/src/components/AgentCard.tsx`

**Medium Priority** (4):
3. `frontend/src/components/EcosystemSwitcher.tsx`
4. `frontend/src/components/settings/SettingsSidebar.tsx`
5. `frontend/src/components/settings/SettingsMobileBottomNav.tsx`
6. `frontend/src/components/DocumentCard.tsx`

**Lower Priority** (8):
7-14. Various page components with card actions

---

## Next Steps

1. Review and approve this design document
2. Create CardButtonLayout component (Phase 1.1)
3. Test with EcosystemCard and AgentCard
4. Iterate based on mobile/VR testing
5. Roll out to remaining components
6. Document patterns in design system

