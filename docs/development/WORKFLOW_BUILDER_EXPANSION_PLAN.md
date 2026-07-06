# Workflow Builder - Expansion Plan

**Purpose**: Comprehensive plan to address usability issues and align the workflow builder with best practices.

**Created**: March 2026
**Route**: `/ecosystem/:slug/workflows/new` and `/ecosystem/:slug/workflows/:id`

---

## Executive Summary

The workflow builder has a solid architectural foundation using ReactFlow, Zustand, React Query, and React Hook Form. However, there are 12 identified issues ranging from high-priority UX problems (native browser dialogs) to low-priority polish items (console.log statements).

---

## Issue Inventory

### 🔴 High Priority (Must Fix)

| ID | Issue | File | Line(s) | Description |
|----|-------|------|---------|-------------|
| W1 | Native `alert()` dialogs | `WorkflowToolbar.tsx` | 154-167, 175-177 | Uses `alert()` for validation results and errors instead of toast notifications |
| W2 | Native `confirm()` dialogs | `WorkflowToolbar.tsx` | 257 | Uses `confirm()` for delete confirmation instead of MUI Dialog |

### 🟡 Medium Priority (Should Fix)

| ID | Issue | File | Line(s) | Description |
|----|-------|------|---------|-------------|
| W3 | Category chip single replace | `NodeConfigPanel.tsx` | 339 | Uses `.replace('_', ' ')` instead of `.replace(/_/g, ' ')` for global replacement |
| W4 | Collapsed palette non-functional | `NodePalette.tsx` | 337-339 | Clicking category icons when collapsed does nothing (TODO comment) |
| W5 | No undo/redo support | `workflowStore.ts` | N/A | No history stack for undo/redo operations |
| W10 | Keyboard shortcuts not implemented | `WorkflowToolbar.tsx` | 500-503 | Menu item exists but does nothing |

### 🟢 Low Priority (Nice to Have)

| ID | Issue | File | Line(s) | Description |
|----|-------|------|---------|-------------|
| W6 | Fixed config panel width | `NodeConfigPanel.tsx` | 238, 273 | 400px fixed width, not resizable |
| W7 | Fixed execution panel height | `ExecutionPanel.tsx` | 138 | 500px fixed height, not resizable |
| W8 | No loading states in palette | `NodePalette.tsx` | N/A | No skeleton if nodes were fetched from server |
| W9 | Console.log in production | Multiple | Various | Debug statements left in production code |
| W11 | Help documentation not implemented | `WorkflowToolbar.tsx` | 504-507 | Menu item exists but does nothing |
| W12 | No visual drag feedback | `WorkflowCanvas.tsx` | 203-206 | No drop zone indicator during drag |

---

## Implementation Plan

### Phase 1: Critical UX Fixes (W1, W2, W3)

**Goal**: Replace native browser dialogs with proper MUI components and fix the category chip bug.

#### W1: Replace `alert()` with Toast Notifications

**Files to modify:**
- `frontend/src/components/workflows/WorkflowToolbar.tsx`

**Changes:**
1. Import `useToast` from `../../components/ToastContext`
2. Replace all `alert()` calls with `toast.success()`, `toast.error()`, or `toast.info()`

**Before:**
```typescript
alert('Workflow is valid!');
alert(`Workflow has ${result.errors.length} errors:\n${result.errors.map((e) => e.message).join('\n')}`);
alert('No workflow to export');
alert('Invalid workflow file');
```

**After:**
```typescript
toast.success('Workflow is valid!');
toast.error(`Workflow has ${result.errors.length} validation errors`);
toast.warning('No workflow to export');
toast.error('Invalid workflow file');
```

#### W2: Replace `confirm()` with MUI Dialog

**Files to modify:**
- `frontend/src/components/workflows/WorkflowToolbar.tsx`

**Changes:**
1. Add state for delete confirmation dialog
2. Create confirmation dialog component
3. Replace `confirm()` with dialog open/close pattern

#### W3: Fix Category Chip Global Replace

**Files to modify:**
- `frontend/src/components/workflows/NodeConfigPanel.tsx`

**Changes:**
```typescript
// Before (line 339)
label={metadata.category.replace('_', ' ')}

// After
label={metadata.category.replace(/_/g, ' ')}
```

---

### Phase 2: Collapsed Palette Functionality (W4)

**Goal**: Make collapsed palette categories functional by showing a popover with draggable nodes.

**Files to modify:**
- `frontend/src/components/workflows/NodePalette.tsx`

**Changes:**
1. Add state for popover anchor and selected category
2. Create `CategoryPopover` component with draggable node items
3. Wire up click handler to show popover
4. Position popover to the right of the collapsed sidebar

**New component structure:**
```typescript
const CategoryPopover: React.FC<{
  category: NodeCategory;
  anchorEl: HTMLElement | null;
  open: boolean;
  onClose: () => void;
  onNodeDragStart: (event: React.DragEvent, nodeType: NodeTypeMetadata) => void;
}> = ({ ... }) => {
  // Popover with list of draggable nodes for selected category
};
```

---

### Phase 3: Undo/Redo Support (W5)

**Goal**: Implement history stack for undo/redo operations.

**Files to modify:**
- `frontend/src/stores/workflowStore.ts`
- `frontend/src/components/workflows/WorkflowToolbar.tsx`
- `frontend/src/components/workflows/WorkflowCanvas.tsx`

**Changes:**

1. **Add history state to store:**
```typescript
interface WorkflowStore {
  // ... existing state
  history: Array<{ nodes: Node[]; edges: Edge[] }>;
  historyIndex: number;
  canUndo: boolean;
  canRedo: boolean;

  // Actions
  pushHistory: () => void;
  undo: () => void;
  redo: () => void;
}
```

2. **Wrap node/edge mutations with history push:**
```typescript
addNode: (node) => {
  get().pushHistory();
  set((state) => ({ nodes: [...state.nodes, node] }));
},
```

3. **Add keyboard shortcuts:**
```typescript
useEffect(() => {
  const handleKeyDown = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'z') {
      e.shiftKey ? redo() : undo();
    }
  };
  window.addEventListener('keydown', handleKeyDown);
  return () => window.removeEventListener('keydown', handleKeyDown);
}, []);
```

4. **Add undo/redo buttons to toolbar**

---

### Phase 4: Keyboard Shortcuts (W10)

**Goal**: Implement keyboard shortcuts and help dialog.

**Files to modify:**
- `frontend/src/components/workflows/WorkflowToolbar.tsx`
- `frontend/src/components/workflows/WorkflowCanvas.tsx` (or new hook)

**Shortcuts to implement:**
| Shortcut | Action |
|----------|--------|
| `Ctrl+S` / `Cmd+S` | Save workflow |
| `Ctrl+Z` / `Cmd+Z` | Undo |
| `Ctrl+Shift+Z` / `Cmd+Shift+Z` | Redo |
| `Delete` / `Backspace` | Delete selected (already works) |
| `Escape` | Deselect / close panels |
| `Ctrl+D` / `Cmd+D` | Duplicate selected node |

**Help dialog:**
- Create `KeyboardShortcutsDialog.tsx` component
- Display grid of shortcuts with descriptions

---

### Phase 5: Polish & Cleanup (W6-W9, W11-W12)

#### W6 & W7: Resizable Panels
- Consider using `react-resizable-panels` or CSS resize
- Lower priority as current fixed sizes work reasonably well

#### W9: Remove Console.log Statements
**Files to clean:**
- `WorkflowBuilderPage.tsx:67-71`
- `NodeConfigPanel.tsx:219`
- `ExecutionPanel.tsx:98-101`
- `NodePalette.tsx:339`

#### W11: Help Documentation
- Create documentation page or external link
- Wire up menu item

#### W12: Visual Drag Feedback
- Add drop zone highlight during drag
- Show ghost preview of node being dropped

---

## Implementation Order

```
Phase 1 (Critical):
├── W1: Replace alert() with toasts
├── W2: Replace confirm() with dialog
└── W3: Fix category chip replace

Phase 2 (UX Enhancement):
└── W4: Collapsed palette popover

Phase 3 (Major Feature):
└── W5: Undo/redo support

Phase 4 (Productivity):
└── W10: Keyboard shortcuts + help dialog

Phase 5 (Polish):
├── W9: Remove console.log
├── W11: Help documentation
└── W12: Visual drag feedback
└── W6/W7: Resizable panels (if time permits)
```

---

## Success Criteria

- [x] No native `alert()` or `confirm()` calls in workflow components
- [x] Category chip displays correctly for all categories (global replace)
- [x] Collapsed palette allows node selection via popover
- [x] Undo/redo works with Ctrl+Z / Ctrl+Shift+Z
- [x] Keyboard shortcuts dialog shows available shortcuts
- [x] No console.log statements in production code
- [ ] All changes pass existing tests

---

## Files Affected Summary

| File | Phases | Status |
|------|--------|--------|
| `WorkflowToolbar.tsx` | 1, 3, 4 | ✅ Complete |
| `NodeConfigPanel.tsx` | 1 | ✅ Complete |
| `NodePalette.tsx` | 2 | ✅ Complete |
| `workflowStore.ts` | 3 | ✅ Complete |
| `types/workflows.ts` | 3 | ✅ Complete |
| `WorkflowCanvas.tsx` | 3, 4 | ✅ Complete |
| `WorkflowBuilderPage.tsx` | 5 | ✅ Complete |
| `ExecutionPanel.tsx` | 5 | ✅ Complete |
| New: `KeyboardShortcutsDialog.tsx` | 4 | ✅ Created |
| `useWorkflowExecution.ts` | Security | ✅ Fixed (missing header) |

---

## Implementation Log (March 2026)

### Completed

| Issue | Description | Files Changed |
|-------|-------------|---------------|
| W1 | Replaced `alert()` with `showToast()` | `WorkflowToolbar.tsx` |
| W2 | Replaced `confirm()` with MUI Dialog | `WorkflowToolbar.tsx` |
| W3 | Fixed category chip `.replace('_', ' ')` → `.replace(/_/g, ' ')` | `NodeConfigPanel.tsx` |
| W4 | Added `CategoryPopover` for collapsed palette | `NodePalette.tsx` |
| W5 | Added history state and undo/redo actions | `workflowStore.ts`, `types/workflows.ts`, `WorkflowCanvas.tsx`, `WorkflowToolbar.tsx` |
| W9 | Removed console.log statements | `WorkflowBuilderPage.tsx`, `NodeConfigPanel.tsx`, `ExecutionPanel.tsx` |
| W10 | Created `KeyboardShortcutsDialog` and wired to menu | `KeyboardShortcutsDialog.tsx`, `WorkflowToolbar.tsx` |
| S1 | Added missing `X-Ecosystem-ID` header to workflow execution | `useWorkflowExecution.ts` |

### Security Audit (March 2026)

| Finding | Status | Details |
|---------|--------|---------|
| DiscoverWorkflowsPage | ✅ Secure | READ-ONLY - no forms, only display and search/sort filters |
| useWorkflowExecution.ts | ✅ Fixed | Was missing `X-Ecosystem-ID` header; backend is secure (fails with 400), but caused usability bug |
| Backend execute_workflow | ✅ Secure | Requires authentication + ecosystem membership validation |
| Public workflow routes | ✅ Secure | All workflow management behind authentication |

### Deferred (Low Priority)

| Issue | Reason |
|-------|--------|
| W6 | Fixed panel widths work acceptably; resizing adds complexity |
| W7 | Fixed execution panel height works acceptably |
| W8 | NODE_TYPES is a constant, no server fetch needed |
| W11 | Help docs link added; actual docs can be created later |
| W12 | Visual drag feedback is a polish item |

---

## Notes

- The app already has `ToastContext` - use it for W1
- ReactFlow has built-in delete key support - leverage for W10
- Consider using `zustand/middleware` for history (temporal middleware pattern)
- Test with system workflows to ensure field locking still works after changes
