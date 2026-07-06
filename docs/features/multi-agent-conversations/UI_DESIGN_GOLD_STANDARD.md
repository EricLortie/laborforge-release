# Multi-Agent Orchestration UI - Gold Standard Design

## Problem Statement

**Challenge**: Visualize multi-agent orchestrated conversations where:
- Multiple agents speak in coordinated sequences
- An orchestrator makes routing decisions
- Agent expertise and roles matter
- Turn-taking and handoffs need to be clear
- Conversation has phases/stages
- Desktop = efficiency, Mobile = clarity

**No established patterns exist** for this in 2024. We're pioneering UX.

---

## Design Inspiration (What Works Elsewhere)

### 1. **Slack Threads** ✅
- **What works**: Multi-participant threading, clear speaker identification
- **What doesn't**: No orchestration visibility, no routing logic

### 2. **GitHub Actions Workflow Viz** ✅
- **What works**: Node-based flow, status indicators, dependencies
- **What doesn't**: Not conversational, too technical for chat

### 3. **Linear Issue Tracking** ✅
- **What works**: Status flow, assignee changes, clean timeline
- **What doesn't**: Single-threaded, no simultaneity

### 4. **Figma Multiplayer Cursors** ✅
- **What works**: Real-time presence, who's active where
- **What doesn't**: Too ephemeral, no history

### 5. **Discord Server Channels** ✅
- **What works**: Role badges, color coding, threaded replies
- **What doesn't**: No orchestration, free-for-all

### 6. **Gantt Charts / Swim Lanes** ✅
- **What works**: Parallel tracks, time-based, clear ownership
- **What doesn't**: Not conversational, too project-management

---

## Proposed Gold Standard: "Orchestrated Timeline with Swim Lanes"

### Core Concept

**Hybrid approach**: Chat timeline + Swim lanes + Network visualization

**Desktop Layout** (POS efficiency):
```
┌──────────────────────────────────────────────────┐
│ Conversation Header                   │ Controls │
├──────────────────────────────────────────────────┤
│                                       │          │
│  Message Timeline                     │ Routing  │
│  (with swim lanes)                    │ Panel    │
│                                       │          │
│  [Orchestrator Decision Card]         │ Current  │
│  ┌──────────────────────┐             │ State:   │
│  │ 🎯 Orchestrator      │             │          │
│  │ Routing to Researcher│             │ Phase: 2 │
│  │ Reason: Expertise    │             │ Turn: 3  │
│  └──────────────────────┘             │ Next: R  │
│                                       │          │
│  [Agent Message with Context]         │ Agents:  │
│  ┌──────────────────────┐             │ ○ O      │
│  │ 🔍 Researcher        │             │ ● A      │
│  │ → Writer             │             │ ○ W      │
│  │ Message content...   │             │          │
│  └──────────────────────┘             │ Legend:  │
│                                       │ ● Active │
│  [Input Area]                         │ ○ Idle   │
│                                       │          │
└──────────────────────────────────────────────────┘
```

**Mobile Layout** (App feel):
```
┌────────────────────────┐
│ Header + Phase Badge   │
├────────────────────────┤
│ Orchestrator Decision  │
│ ┌────────────────────┐ │
│ │ 🎯 → Researcher    │ │
│ │ Expertise match    │ │
│ └────────────────────┘ │
│                        │
│ Agent Message          │
│ ┌────────────────────┐ │
│ │ 🔍 Researcher      │ │
│ │ → Writer           │ │
│ │ Message...         │ │
│ └────────────────────┘ │
│                        │
│ [Input]                │
├────────────────────────┤
│ [Swipe: Agent Panel] ⟵ │
└────────────────────────┘
```

---

## Key UI Components

### 1. **OrchestratorDecisionCard** (Unique to Multi-Agent)

**Purpose**: Show routing decisions as special message type

**Design**:
```tsx
<Card sx={{ 
  bgcolor: 'primary.light', 
  border: 2, 
  borderColor: 'primary.main',
  borderStyle: 'dashed'
}}>
  <CardHeader 
    avatar={<Avatar>🎯</Avatar>}
    title="Orchestrator"
    subheader="Routing Decision"
    badges={[{ label: 'Phase 2', variant: 'filled' }]}
  />
  <CardSection>
    <CardTextField label="Next Speaker" value="Researcher" icon={<PersonIcon />} />
    <CardDescription>
      Routing to Researcher based on expertise match. Research phase requires
      domain knowledge gathering.
    </CardDescription>
    <CardMetricRow metrics={[
      { label: 'Confidence', value: '0.92' },
      { label: 'Turn', value: '3/20' }
    ]} />
  </CardSection>
</Card>
```

**Key Features**:
- ✅ Distinct visual style (dashed border, primary color)
- ✅ Shows reasoning/explanation
- ✅ Displays confidence score
- ✅ Shows phase/turn progress
- ✅ Uses new card component library

---

### 2. **AgentMessageBubble** (Enhanced)

**Purpose**: Show agent messages with sender/target, expertise, metadata

**Design**:
```tsx
<Box sx={{ position: 'relative', mb: 2 }}>
  {/* Swim lane indicator (vertical bar on left) */}
  <Box sx={{ 
    position: 'absolute', 
    left: -16, 
    top: 0, 
    bottom: 0, 
    width: 4, 
    bgcolor: agentColor 
  }} />
  
  <Card elevation={1}>
    <CardContent>
      {/* Header: Avatar, Name, Role, Target */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Avatar sx={{ bgcolor: agentColor, width: 32, height: 32 }}>
          {agentIcon}
        </Avatar>
        <Typography variant="subtitle2" fontWeight="bold">
          {agentName}
        </Typography>
        <Chip label={agentRole} size="small" variant="outlined" />
        
        {targetAgent && (
          <>
            <ArrowForwardIcon fontSize="small" color="action" />
            <Avatar sx={{ width: 24, height: 24 }}>
              {targetIcon}
            </Avatar>
            <Typography variant="caption">{targetName}</Typography>
          </>
        )}
        
        <Box sx={{ flexGrow: 1 }} />
        <Typography variant="caption" color="textSecondary">
          {timestamp}
        </Typography>
      </Box>
      
      {/* Message Content */}
      <Typography variant="body1" sx={{ whiteSpace: 'pre-wrap' }}>
        {content}
      </Typography>
      
      {/* Agent Metadata (collapsible) */}
      {metadata && (
        <Accordion sx={{ mt: 1 }}>
          <AccordionSummary>
            <Typography variant="caption">Agent Metadata</Typography>
          </AccordionSummary>
          <AccordionDetails>
            <CardMetricRow metrics={[
              { label: 'Confidence', value: metadata.confidence },
              { label: 'Trigger', value: metadata.trigger_type }
            ]} />
          </AccordionDetails>
        </Accordion>
      )}
    </CardContent>
  </Card>
</Box>
```

**Key Features**:
- ✅ Swim lane color bar (agent identity)
- ✅ Avatar + name + role badge
- ✅ Target agent indicator (→ icon + avatar)
- ✅ Collapsible metadata
- ✅ Timestamp
- ✅ Integrates with existing MessageRenderer

---

### 3. **ParticipantPanel** (Right Sidebar Desktop, Swipeable Drawer Mobile)

**Purpose**: Show all participants, current state, next speaker

**Desktop (CollapsibleSidebar)**:
```tsx
<CollapsibleSidebar 
  width={320} 
  leftOffset={mainSidebarWidth}
  header={<Typography variant="h6">Participants</Typography>}
>
  {/* Current State */}
  <Paper sx={{ p: 2, mb: 2, bgcolor: 'primary.light' }}>
    <Typography variant="subtitle2" gutterBottom>Current State</Typography>
    <CardMetricRow metrics={[
      { label: 'Phase', value: 'Research' },
      { label: 'Turn', value: '3/20' }
    ]} />
    <Chip 
      label={`Next: ${nextSpeaker.name}`} 
      icon={<Avatar>{nextSpeaker.icon}</Avatar>}
      color="primary"
      sx={{ mt: 1 }}
    />
  </Paper>
  
  {/* Participant List */}
  <List>
    {participants.map(p => (
      <ListItem key={p.id} sx={{ 
        borderLeft: 4, 
        borderColor: p.isActive ? p.color : 'transparent' 
      }}>
        <ListItemAvatar>
          <Badge 
            badgeContent={p.isActive ? '●' : '○'} 
            color={p.isActive ? 'success' : 'default'}
          >
            <Avatar sx={{ bgcolor: p.color }}>{p.icon}</Avatar>
          </Badge>
        </ListItemAvatar>
        <ListItemText
          primary={p.name}
          secondary={
            <>
              <Chip label={p.role} size="small" sx={{ mr: 0.5 }} />
              <Typography variant="caption" color="textSecondary">
                {p.expertise}
              </Typography>
            </>
          }
        />
        <ListItemSecondaryAction>
          <Typography variant="caption">{p.messageCount} msgs</Typography>
        </ListItemSecondaryAction>
      </ListItem>
    ))}
  </List>
  
  {/* Conversation Rules */}
  <Accordion>
    <AccordionSummary>
      <Typography variant="caption">Conversation Rules</Typography>
    </AccordionSummary>
    <AccordionDetails>
      <Typography variant="body2" component="div">
        • Max turns: {rules.max_turns}<br />
        • Strategy: {rules.routing_strategy}<br />
        • Allow handoff: {rules.allow_agent_handoff ? 'Yes' : 'No'}
      </Typography>
    </AccordionDetails>
  </Accordion>
</CollapsibleSidebar>
```

**Mobile (SwipeableDrawer from right)**:
```tsx
<SwipeableDrawer 
  anchor="right" 
  open={drawerOpen}
  onClose={() => setDrawerOpen(false)}
  PaperProps={{
    sx: { 
      width: '80vw',
      maxWidth: 400,
      pb: 'env(safe-area-inset-bottom)'
    }
  }}
>
  {/* Same content as desktop, optimized for touch */}
</SwipeableDrawer>

{/* Floating Action Button to open */}
<Fab 
  color="primary" 
  onClick={() => setDrawerOpen(true)}
  sx={{ position: 'fixed', bottom: 72, right: 16 }}
>
  <GroupIcon />
</Fab>
```

**Key Features**:
- ✅ Current state prominently displayed
- ✅ Next speaker highlighted
- ✅ Active/idle status indicators (● / ○)
- ✅ Message count per participant
- ✅ Expertise tags
- ✅ Conversation rules (collapsible)
- ✅ Mobile: Swipe from right to open
- ✅ Desktop: Fixed sidebar, collapsible

---

### 4. **RoutingVisualization** (Optional Enhanced View)

**Purpose**: Network graph showing message flow (for complex conversations)

**When to Show**: 
- Button in header: "Show Flow"
- Opens dialog/modal with D3.js or React Flow graph

**Design**:
```tsx
<Dialog fullScreen open={flowDialogOpen}>
  <AppBar>
    <Toolbar>
      <Typography variant="h6">Conversation Flow</Typography>
      <IconButton onClick={() => setFlowDialogOpen(false)}>
        <CloseIcon />
      </IconButton>
    </Toolbar>
  </AppBar>
  
  <ReactFlow 
    nodes={[
      { 
        id: 'orchestrator', 
        type: 'orchestrator',
        data: { label: 'Orchestrator', decisions: 5 }
      },
      { 
        id: 'researcher', 
        type: 'agent',
        data: { label: 'Researcher', messages: 3 }
      },
      // ...
    ]}
    edges={[
      { 
        source: 'orchestrator', 
        target: 'researcher',
        label: 'Turn 1',
        animated: true
      },
      // ...
    ]}
  />
</Dialog>
```

**Key Features**:
- ✅ Force-directed graph layout
- ✅ Orchestrator in center
- ✅ Animated edges show message flow
- ✅ Node size = message count
- ✅ Optional: Click node to filter timeline
- ✅ Desktop: Full-screen modal
- ✅ Mobile: Not recommended (too complex)

---

### 5. **ConversationPhaseIndicator** (Timeline Segmentation)

**Purpose**: Show conversation phases visually in timeline

**Design**:
```tsx
{/* Between message groups */}
<Divider sx={{ my: 3 }}>
  <Chip 
    label={`Phase 2: Analysis`}
    icon={<ScienceIcon />}
    color="primary"
    variant="outlined"
  />
</Divider>
```

**Key Features**:
- ✅ Visual separator between phases
- ✅ Phase name + icon
- ✅ Auto-detected from agent_metadata.phase
- ✅ Helps chunk long conversations

---

## Integration with Existing LaborForge UI

### Reuse Existing Components ✅

| Component | Where Used | How to Adapt |
|-----------|------------|--------------|
| `CardHeader` | All cards | Add orchestrator variant |
| `CardSection` | Agent messages | Add target agent display |
| `CardTextField` | Metadata display | Use for routing info |
| `CardMetricRow` | Stats | Show confidence, turn count |
| `CardButtonLayout` | Actions | Continue, handoff, escalate |
| `CollapsibleSidebar` | Participant panel | Nest inside main sidebar |
| `BlockMenu` | Pattern selection | Choose conversation type |
| `MessageRenderer` | Chat display | Extend for multi-agent |
| `ConversationParticipants` | Participant list | Enhance with status |

### New Components Needed ⚠️

| Component | Lines (Est) | Purpose |
|-----------|-------------|---------|
| `OrchestratorDecisionCard.tsx` | ~150 | Routing decision display |
| `AgentMessageBubble.tsx` | ~200 | Enhanced message with swim lane |
| `ParticipantPanel.tsx` | ~300 | Sidebar with current state |
| `MultiAgentConversationView.tsx` | ~400 | Main view orchestrator |
| `RoutingFlowDialog.tsx` | ~250 | Optional network graph |
| `ConversationPhaseIndicator.tsx` | ~80 | Phase divider |
| **TOTAL** | **~1,380** | 6 new components |

### URL Structure

```
/ecosystem/:slug/conversations/multi-agent          # List all multi-agent
/ecosystem/:slug/conversations/:id                  # View single (existing)
  ?view=timeline                                    # Default: timeline view
  ?view=flow                                        # Network graph view
  ?panel=participants                               # Open participant panel
```

---

## Mobile vs Desktop Differences

### Desktop (POS Efficiency)
- ✅ **Split pane**: Conversation + Participant panel (always visible)
- ✅ **Inline metadata**: Expand/collapse in message cards
- ✅ **Keyboard shortcuts**: N (next turn), H (handoff), E (escalate)
- ✅ **Hover states**: Show agent info on avatar hover
- ✅ **Right-click menus**: Quick actions on messages
- ✅ **Network graph**: Full-screen modal, optional

### Mobile (App Feel)
- ✅ **Single pane**: Conversation only
- ✅ **Swipeable drawer**: Participant panel from right edge
- ✅ **FAB**: Floating button to open participant panel
- ✅ **Pull-to-refresh**: Reload conversation
- ✅ **Bottom sheet**: Actions (continue, handoff, escalate)
- ✅ **No network graph**: Too complex for small screens
- ✅ **Haptic feedback**: On routing decisions, turn changes

---

## Color System for Agents

**Problem**: Need to visually differentiate up to 10 agents

**Solution**: Consistent color palette with semantic meaning

```tsx
const AGENT_COLORS = [
  '#1976d2', // Blue - Orchestrator
  '#2e7d32', // Green - Researcher
  '#ed6c02', // Orange - Analyst
  '#9c27b0', // Purple - Writer
  '#d32f2f', // Red - Support
  '#0288d1', // Cyan - Technical
  '#f57c00', // Amber - Creative
  '#5e35b1', // Deep Purple - Judge
  '#00897b', // Teal - Moderator
  '#c62828', // Deep Red - Admin
]

// Assign by agent ID modulo 10
const getAgentColor = (agentId: number) => AGENT_COLORS[agentId % 10]
```

**Usage**:
- Swim lane bar (left border)
- Avatar background
- Chip outline
- Status indicator

---

## Accessibility Considerations

### ARIA Labels
```tsx
<Card role="article" aria-label={`Message from ${agentName} to ${targetName}`}>
  <Box aria-label="Swim lane indicator" sx={{ ... }} />
  <CardContent>
    <Typography id={`agent-${agentId}-name`}>{agentName}</Typography>
    <Typography aria-labelledby={`agent-${agentId}-name`}>
      {content}
    </Typography>
  </CardContent>
</Card>
```

### Keyboard Navigation
- Tab through messages
- Enter to expand metadata
- Arrow keys to navigate agents in panel
- Esc to close drawers/dialogs

### Screen Reader Support
- Announce routing decisions: "Orchestrator routing to Researcher"
- Announce turn changes: "Turn 3 of 20"
- Announce phase changes: "Entering Analysis phase"

### Color Blindness
- Don't rely on color alone for status
- Use icons: ● (active), ○ (idle), ⏸ (paused)
- Use text labels: "Active", "Idle", "Waiting"

---

## Animation & Transitions

### Message Arrival
```tsx
<Fade in timeout={300}>
  <Slide direction="up" in timeout={300}>
    <Card>{/* message */}</Card>
  </Slide>
</Fade>
```

### Routing Decision
```tsx
<Zoom in timeout={400}>
  <Card sx={{ animation: 'pulse 1s ease-in-out 2' }}>
    {/* orchestrator decision */}
  </Card>
</Zoom>
```

### Agent Status Change
```tsx
<Badge 
  badgeContent="●" 
  color="success"
  sx={{ 
    '& .MuiBadge-badge': {
      animation: 'fadeIn 300ms ease-in'
    }
  }}
>
  <Avatar>{icon}</Avatar>
</Badge>
```

### Phase Transition
```tsx
<Grow in timeout={500}>
  <Chip label="Phase 2: Analysis" />
</Grow>
```

**Principle**: Subtle, purposeful, never distracting

---

## Performance Considerations

### Long Conversations (100+ messages)

**Problem**: Rendering all messages causes lag

**Solution**: Virtual scrolling with `react-window`

```tsx
import { VariableSizeList as List } from 'react-window'

<List
  height={600}
  itemCount={messages.length}
  itemSize={(index) => getMessageHeight(messages[index])}
  width="100%"
>
  {({ index, style }) => (
    <div style={style}>
      <AgentMessageBubble message={messages[index]} />
    </div>
  )}
</List>
```

### Network Graph (10+ agents, 50+ messages)

**Problem**: D3/React Flow can be slow with many nodes

**Solution**: 
1. Lazy load graph (don't render until dialog opened)
2. Limit to last 50 messages
3. Aggregate nodes (e.g., "10 messages" instead of 10 nodes)
4. Use Canvas renderer instead of SVG

### Real-Time Updates

**Problem**: SSE stream causes re-renders

**Solution**: 
1. Use `React.memo` for message components
2. Only update changed messages (keyed by message.id)
3. Debounce metadata updates (100ms)

---

## Example Flow: Research Collaboration

### Initial State
```
┌─────────────────────────────────────┐
│ AI Safety Research Project         │
│ supervised-group • Turn 1/20        │
├─────────────────────────────────────┤
│                                     │
│ [Orchestrator Opens]                │
│ ┌─────────────────────────────────┐ │
│ │ 🎯 Orchestrator                 │ │
│ │ Routing Decision                │ │
│ │                                 │ │
│ │ Next Speaker: Researcher        │ │
│ │ Reason: Research phase requires │ │
│ │ domain expertise                │ │
│ └─────────────────────────────────┘ │
│                                     │
└─────────────────────────────────────┘

SIDEBAR:
Current State
  Phase: Research
  Turn: 1/20
  Next: Researcher

Participants
  ● Orchestrator (active)
  ○ Researcher (idle)
  ○ Analyst (idle)
  ○ Writer (idle)
```

### After Researcher Responds
```
┌─────────────────────────────────────┐
│ [Previous messages...]              │
│                                     │
│ [Researcher Message]                │
│ ┌─────────────────────────────────┐ │
│ │ 🔍 Researcher → Analyst         │ │
│ │ 3 minutes ago                   │ │
│ │                                 │ │
│ │ I've identified 5 key areas:    │ │
│ │ 1. Alignment Problem            │ │
│ │ 2. Robustness & Security        │ │
│ │ 3. Transparency...              │ │
│ │                                 │ │
│ │ [Agent Metadata ▼]              │ │
│ └─────────────────────────────────┘ │
│                                     │
│ [Orchestrator Decision]             │
│ ┌─────────────────────────────────┐ │
│ │ 🎯 Routing to Analyst           │ │
│ │ Reason: Analysis phase          │ │
│ │ Confidence: 0.92                │ │
│ └─────────────────────────────────┘ │
│                                     │
└─────────────────────────────────────┘

SIDEBAR:
Current State
  Phase: Analysis
  Turn: 3/20
  Next: Analyst

Participants
  ○ Orchestrator (idle)
  ○ Researcher (2 msgs)
  ● Analyst (active)
  ○ Writer (idle)
```

---

## Implementation Roadmap

### Week 1: Foundation Components
**Goal**: Build core UI components

- [ ] `OrchestratorDecisionCard.tsx` (150 lines)
  - Routing decision display
  - Confidence metrics
  - Phase indicators
  
- [ ] `AgentMessageBubble.tsx` (200 lines)
  - Extend `MessageRenderer`
  - Add swim lane indicator
  - Target agent display
  - Collapsible metadata

- [ ] `ParticipantPanel.tsx` (300 lines)
  - Current state display
  - Participant list with status
  - Conversation rules
  - Desktop: CollapsibleSidebar
  - Mobile: SwipeableDrawer

**Deliverable**: 3 components, ~650 lines

---

### Week 2: Main View & Integration
**Goal**: Assemble full multi-agent conversation view

- [ ] `MultiAgentConversationView.tsx` (400 lines)
  - Timeline with swim lanes
  - Phase indicators
  - Message grouping
  - Participant panel integration
  - Mobile/desktop responsive

- [ ] Integrate with `/conversations/:id` route
  - Detect `conversation_type` field
  - Switch to multi-agent view if applicable
  - Maintain backward compatibility

- [ ] Extend `ConversationsPage.tsx`
  - Filter by conversation type
  - Multi-agent badge
  - Participant count display

**Deliverable**: Main view + routing, ~500 lines

---

### Week 3: Enhanced Features
**Goal**: Add polish and advanced features

- [ ] `RoutingFlowDialog.tsx` (250 lines)
  - React Flow network graph
  - Animated edges
  - Click to filter timeline
  - Desktop only

- [ ] `ConversationPhaseIndicator.tsx` (80 lines)
  - Phase divider component
  - Auto-detect from metadata

- [ ] Actions & Interactivity
  - Continue conversation
  - Agent handoff
  - Escalate to human
  - Manual routing override (admin)

**Deliverable**: Enhanced features, ~400 lines

---

### Week 4: Testing & Polish
**Goal**: Ensure quality and performance

- [ ] Test with seeded conversations
  - Research collaboration
  - Customer support
  - Creative brainstorm

- [ ] Performance optimization
  - Virtual scrolling (100+ messages)
  - React.memo for message components
  - Lazy load network graph

- [ ] Accessibility audit
  - ARIA labels
  - Keyboard navigation
  - Screen reader testing
  - Color blindness check

- [ ] Mobile testing
  - Swipe gestures
  - Safe area support
  - Bottom sheet actions
  - Haptic feedback

**Deliverable**: Production-ready UI

---

## Total Effort Estimate

| Phase | Components | Lines | Time |
|-------|------------|-------|------|
| **Week 1** | Foundation | ~650 | 3-4 days |
| **Week 2** | Main View | ~500 | 3-4 days |
| **Week 3** | Enhanced | ~400 | 2-3 days |
| **Week 4** | Polish | - | 3-4 days |
| **TOTAL** | 6 components | ~1,550 | **~3 weeks** |

**Assumes**:
- Full-time development
- Existing components (CardHeader, etc.) work well
- No major architectural changes needed
- Testing as you go

---

## Why This Design is Gold Standard

### 1. **Familiar + Novel**
- ✅ Looks like chat (familiar to users)
- ✅ Shows orchestration (novel, powerful)
- ✅ Not intimidating (progressive disclosure)

### 2. **Efficient**
- ✅ Desktop: All info visible at once
- ✅ Mobile: Swipe to access details
- ✅ Keyboard shortcuts (POS mentality)
- ✅ Large touch targets (app mentality)

### 3. **Scalable**
- ✅ Handles 2 agents or 10 agents
- ✅ Works for 10 messages or 100 messages
- ✅ Virtual scrolling prevents lag
- ✅ Color system prevents confusion

### 4. **Accessible**
- ✅ ARIA labels throughout
- ✅ Keyboard navigation
- ✅ Screen reader support
- ✅ Color blind safe (icons + text)

### 5. **Aligned with LaborForge**
- ✅ Uses existing card components
- ✅ Matches BlockMenu aesthetic
- ✅ Mobile-first with desktop enhancements
- ✅ POS efficiency + app feel

### 6. **Demonstrates Innovation**
- ✅ No one else has this UI
- ✅ Shows off technical sophistication
- ✅ Investor-friendly (impressive demo)
- ✅ Patent-worthy (novel UI pattern)

---

## Conclusion

**This is a gold-standard UI** because:
1. No established patterns exist - we're defining the category
2. Balances familiarity (chat) with novelty (orchestration)
3. Mobile + desktop optimized
4. Integrates with existing LaborForge design system
5. Scalable, accessible, performant
6. Impressive for demos/investors

**Next Step**: Build Week 1 foundation components

**Questions?**
- Should we prioritize desktop or mobile first?
- Do you want the network graph view, or skip it?
- Any specific patterns/apps you'd like me to reference?

---

**Files to Create**:
1. `frontend/src/components/multi-agent/OrchestratorDecisionCard.tsx`
2. `frontend/src/components/multi-agent/AgentMessageBubble.tsx`
3. `frontend/src/components/multi-agent/ParticipantPanel.tsx`
4. `frontend/src/components/multi-agent/MultiAgentConversationView.tsx`
5. `frontend/src/components/multi-agent/RoutingFlowDialog.tsx`
6. `frontend/src/components/multi-agent/ConversationPhaseIndicator.tsx`
7. `frontend/src/components/multi-agent/index.ts` (exports)

**Total**: 7 files, ~1,550 lines, 3 weeks

Ready to start? 🚀

