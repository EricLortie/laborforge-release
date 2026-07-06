import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import ClearIcon from '@mui/icons-material/Clear'
import SearchIcon from '@mui/icons-material/Search'
import SkipNextIcon from '@mui/icons-material/SkipNext'
import SkipPreviousIcon from '@mui/icons-material/SkipPrevious'
import {
  Alert,
  Box,
  CircularProgress,
  IconButton,
  InputAdornment,
  LinearProgress,
  TextField,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import ReactFlow, {
  Background,
  BackgroundVariant,
  Controls,
  Edge,
  MiniMap,
  Node,
  NodeTypes,
  Panel,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow
} from 'reactflow'
import 'reactflow/dist/style.css'
import { api, getAgents } from '../../api'
import { transformToStandardizedEvent } from '../../types/timeline'
import { useEcosystem } from '../EcosystemProvider'
import TimeAxis from './TimeAxis'
import TimelineEventDetailsModal from './TimelineEventDetailsModal'
import TimelineFilters, { ALL_TIMELINE_CATEGORIES } from './TimelineFilters'
import { TimelineLiveFeedPanel } from './TimelineLiveFeedPanel'
import TimelineNode, { TimelineNodeData } from './TimelineNode'
import { GameChip, GameTooltip } from '../game'
/**
 * Timeline Canvas Component
 * 
 * Main ReactFlow canvas for visualizing agent action timelines.
 * Supports both historical view (loaded from API) and real-time
 * view (WebSocket streaming).
 * 
 * Features:
 * - Vertical timeline layout with branching
 * - Category-based filtering
 * - Time range selection
 * - Zoomable and pannable
 * - Auto-layout for new events
 * - Real-time updates via WebSocket
 */

// Register custom node types
const nodeTypes: NodeTypes = {
  timelineEvent: TimelineNode,
};

// Category colors for minimap
// NOTE: Red (#f44336) is RESERVED for errors/failures - not used for categories
const CATEGORY_COLORS: Record<string, string> = {
  conversation: '#2196f3', // Blue
  task: '#9c27b0',         // Purple
  tool: '#ff9800',         // Orange
  memory: '#4caf50',       // Green
  action: '#3f51b5',       // Indigo (NOT red - red reserved for errors)
  instinct: '#673ab7',     // Deep Purple (constrained-output reflex agents)
  workflow: '#00bcd4',     // Cyan
  state: '#78909c',        // Blue Grey
  system: '#8d6e63',       // Brown
  model: '#546e7a',        // Blue Grey (models/catalog/snapshots)
  social: '#00897b',       // Teal (NOT pink - too close to error red)
  document: '#607d8b',     // Blue Grey
  content: '#795548',      // Brown
  summary: '#9c27b0',      // Purple
  notification: '#ff5722', // Deep Orange
  avatar: '#e91e63',       // Pink
  vector: '#26c6da',       // Cyan (lighter than workflow)
  file: '#9e9e9e',         // Grey
};

// Status colors consistent with workflow-builder
const STATUS_COLORS: Record<string, string> = {
  pending: '#9e9e9e',    // Grey
  queued: '#9e9e9e',     // Grey
  running: '#2196f3',    // Blue
  completed: '#4caf50',  // Green
  success: '#4caf50',    // Green
  failed: '#f44336',     // RED - errors
  error: '#f44336',      // RED
  skipped: '#ff9800',    // Orange/Warning
  warning: '#ff9800',    // Orange
};

export interface TimelineCanvasProps {
  /** Ecosystem ID for ecosystem-wide timeline */
  ecosystemId?: number;
  /** Enable real-time WebSocket updates */
  realtime?: boolean;
  /** Initial categories to show */
  initialCategories?: string[];
  /** Callback when event is clicked */
  onEventClick?: (eventId: string, eventData: TimelineNodeData) => void;
  /** Callback when user interaction switches from live to historical */
  onModeChange?: (isLive: boolean) => void;
}

interface TimelineEvent {
  event_id: string;
  ecosystem_id: number;
  agent_id?: number;
  conversation_id?: number;
  category: string;
  event_type: string;
  parent_event_id?: string;
  root_event_id?: string;
  depth: number;
  source_type?: string;
  source_id?: number;
  title: string;
  summary?: string;
  metadata?: Record<string, any>;
  agent_snapshot?: Record<string, any>;
  timestamp: string;
  duration_ms?: number;
  status: string;
}

interface TimelineGraphResponse {
  nodes: Array<{
    id: string;
    type: string;
    position: { x: number; y: number };
    data: TimelineNodeData;
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    type: string;
    animated: boolean;
  }>;
}

/**
 * Time-to-position mapping for synchronizing layout with time axis
 */
export interface TimePositionMapping {
  /** Map of timestamp (ms) to x position */
  timeToX: Map<number, number>;
  /** Earliest timestamp in ms */
  startTimeMs: number;
  /** Latest timestamp in ms */
  endTimeMs: number;
  /** Total x range */
  totalXRange: number;
}

/**
 * Calculate node positions for horizontal timeline layout (newest to right)
 * with branches extending upward using tree-style layout
 */
const calculateLayout = (
  events: TimelineEvent[],
  ecosystemSlug: string,
  options: { 
    minSpacing?: number; 
    timeBasedSpacing?: boolean;
    spacing?: 'compact' | 'normal' | 'spacious';
    pixelsPerHour?: number;
  } = {}
): { nodes: Node<TimelineNodeData>[]; edges: Edge[]; timeMapping: TimePositionMapping } => {
  const nodes: Node<TimelineNodeData>[] = [];
  const edges: Edge[] = [];
  const edgeIds = new Set<string>();
  const incomingCount = new Map<string, number>();
  const outgoingCount = new Map<string, number>();
  
  // Spacing configuration based on mode - MUCH MORE SPACING (especially vertical)
  const spacingConfig: Record<'compact' | 'normal' | 'spacious', { minSpacing: number; pixelsPerHour: number; branchSpacing: number }> = {
    compact: { minSpacing: 300, pixelsPerHour: 200, branchSpacing: 250 },
    normal: { minSpacing: 500, pixelsPerHour: 350, branchSpacing: 450 },
    spacious: { minSpacing: 750, pixelsPerHour: 500, branchSpacing: 650 },
  };
  
  const spacingMode: 'compact' | 'normal' | 'spacious' = options.spacing || 'normal';
  const config = spacingConfig[spacingMode];
  
  const MIN_SPACING = options.minSpacing || config.minSpacing;  // Minimum horizontal spacing between nodes (px)
  const BRANCH_SPACING = config.branchSpacing;  // Vertical spacing for branches (px)
  const TIME_BASED_SPACING = options.timeBasedSpacing !== false;
  const PIXELS_PER_HOUR = options.pixelsPerHour || config.pixelsPerHour;
  
  // Sort events by timestamp (oldest to newest for left-to-right timeline)
  const sortedEvents = [...events].sort((a, b) => 
    new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
  );
  
  if (sortedEvents.length === 0) {
    const emptyTimeMapping: TimePositionMapping = {
      timeToX: new Map(),
      startTimeMs: 0,
      endTimeMs: 0,
      totalXRange: 0,
    };
    return { nodes, edges, timeMapping: emptyTimeMapping };
  }
  
  // Build event maps for efficient lookups
  const eventMap = new Map<string, TimelineEvent>();
  const childrenMap = new Map<string, TimelineEvent[]>();  // parent_id -> children[]
  const rootEvents: TimelineEvent[] = [];
  
  sortedEvents.forEach((event) => {
    eventMap.set(event.event_id, event);
    
    if (event.parent_event_id) {
      if (!childrenMap.has(event.parent_event_id)) {
        childrenMap.set(event.parent_event_id, []);
      }
      childrenMap.get(event.parent_event_id)!.push(event);
    } else {
      // Root event (no parent)
      rootEvents.push(event);
    }
  });
  
  // Track positions: x = time-based horizontal position, y = vertical position
  const nodePositions = new Map<string, { x: number; y: number }>();
  
  // Group events by time slots (events within 1 second are at same x)
  const timeSlots: Map<number, TimelineEvent[]> = new Map();
  sortedEvents.forEach((event) => {
    const timestamp = new Date(event.timestamp).getTime();
    // Round to nearest second for grouping
    const timeSlot = Math.floor(timestamp / 1000) * 1000;
    
    if (!timeSlots.has(timeSlot)) {
      timeSlots.set(timeSlot, []);
    }
    timeSlots.get(timeSlot)!.push(event);
  });
  
  // Calculate x positions (horizontal timeline, oldest to newest = left to right)
  const sortedTimeSlots = Array.from(timeSlots.keys()).sort((a, b) => a - b);
  const xPositions = new Map<number, number>();
  let currentX = 0;
  
  sortedTimeSlots.forEach((timeSlot, slotIndex) => {
    if (slotIndex > 0) {
      const prevSlot = sortedTimeSlots[slotIndex - 1];
      const timeDiffMs = timeSlot - prevSlot;
      const timeDiffHours = timeDiffMs / (1000 * 60 * 60);
      const timeBasedSpacing = TIME_BASED_SPACING ? timeDiffHours * PIXELS_PER_HOUR : 0;
      currentX += Math.max(timeBasedSpacing, MIN_SPACING);
    }
    xPositions.set(timeSlot, currentX);
  });
  
  // Calculate y positions using chain-aware layout
  // Events in chains (conversations, tasks) progressively rise along the y-axis
  // Collision detection prevents overlapping
  
  const NODE_HEIGHT = 180; // Approximate height of a node for collision detection
  const CHAIN_RISE_STEP = 120; // How much to rise per step in a chain
  const COLLISION_MARGIN = 40; // Minimum vertical gap between nodes
  
  // Step 1: Position all events by time (x coordinate) first
  sortedEvents.forEach((event) => {
    const timeSlot = Math.floor(new Date(event.timestamp).getTime() / 1000) * 1000;
    const x = xPositions.get(timeSlot) || 0;
    nodePositions.set(event.event_id, { x, y: 0 });
  });
  
  // Step 2: Build chain information
  // Track conversation chains
  const conversationChains = new Map<number, TimelineEvent[]>();
  sortedEvents.forEach((event) => {
    const convId = event.conversation_id || event.metadata?.conversation_id;
    if (convId) {
      if (!conversationChains.has(convId)) {
        conversationChains.set(convId, []);
      }
      conversationChains.get(convId)!.push(event);
    }
  });
  
  // Track task chains
  const taskChains = new Map<string, TimelineEvent[]>();
  sortedEvents.forEach((event) => {
    const taskId = event.metadata?.task_id || event.metadata?.scheduled_task_id;
    if (taskId) {
      const key = String(taskId);
      if (!taskChains.has(key)) {
        taskChains.set(key, []);
      }
      taskChains.get(key)!.push(event);
    }
  });
  
  // Calculate chain position for each event (how far along in its chain)
  const eventChainDepth = new Map<string, number>();
  
  conversationChains.forEach((events) => {
    const sorted = [...events].sort((a, b) => 
      new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );
    sorted.forEach((event, idx) => {
      const currentDepth = eventChainDepth.get(event.event_id) || 0;
      eventChainDepth.set(event.event_id, Math.max(currentDepth, idx));
    });
  });
  
  taskChains.forEach((events) => {
    const sorted = [...events].sort((a, b) => 
      new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );
    sorted.forEach((event, idx) => {
      const currentDepth = eventChainDepth.get(event.event_id) || 0;
      eventChainDepth.set(event.event_id, Math.max(currentDepth, idx));
    });
  });
  
  // Step 3: Position root events on timeline, considering chains
  // Group by time slot first
  const rootEventsByTime = new Map<number, TimelineEvent[]>();
  rootEvents.forEach((event) => {
    const timeSlot = Math.floor(new Date(event.timestamp).getTime() / 1000) * 1000;
    if (!rootEventsByTime.has(timeSlot)) {
      rootEventsByTime.set(timeSlot, []);
    }
    rootEventsByTime.get(timeSlot)!.push(event);
  });
  
  // Position root events with chain-aware y positioning
  rootEventsByTime.forEach((events) => {
    // Sort events in this time slot by chain depth (deeper = higher = more negative y)
    const sortedByDepth = [...events].sort((a, b) => {
      const depthA = eventChainDepth.get(a.event_id) || 0;
      const depthB = eventChainDepth.get(b.event_id) || 0;
      return depthA - depthB; // Lower depth first (closer to y=0)
    });
    
    sortedByDepth.forEach((event) => {
      const pos = nodePositions.get(event.event_id);
      if (!pos) return;
      
      const chainDepth = eventChainDepth.get(event.event_id) || 0;
      // Base y from chain depth (events further in chain go higher/more negative)
      let targetY = -chainDepth * CHAIN_RISE_STEP;
      
      // Collision avoidance: check for overlaps with already-positioned nodes
      // Only check nodes that are horizontally close (within MIN_SPACING)
      const nearbyNodes = Array.from(nodePositions.entries())
        .filter(([id, p]) => {
          if (id === event.event_id) return false;
          const xDist = Math.abs(p.x - pos.x);
          return xDist < MIN_SPACING * 0.8; // Nodes that could visually overlap
        });
      
      // Adjust y to avoid collisions
      let attempts = 0;
      const maxAttempts = 20;
      while (attempts < maxAttempts) {
        const hasCollision = nearbyNodes.some(([, p]) => {
          const yDist = Math.abs(p.y - targetY);
          return yDist < NODE_HEIGHT + COLLISION_MARGIN;
        });
        
        if (!hasCollision) break;
        
        // Move up (more negative) to avoid collision
        targetY -= NODE_HEIGHT + COLLISION_MARGIN;
        attempts++;
      }
      
      pos.y = targetY;
      nodePositions.set(event.event_id, pos);
    });
  });
  
  // Step 4: Position children (from parent_event_id relationships)
  const positionChildren = (parentEvent: TimelineEvent, parentY: number): void => {
    const children = childrenMap.get(parentEvent.event_id) || [];
    if (children.length === 0) return;
    
    const sortedChildren = [...children].sort((a, b) =>
      new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );
    
    sortedChildren.forEach((child, idx) => {
      const pos = nodePositions.get(child.event_id);
      if (!pos) return;
      
      // Position above parent
      const baseY = parentY - BRANCH_SPACING;
      const offset = (idx - (sortedChildren.length - 1) / 2) * (BRANCH_SPACING * 0.8);
      let targetY = baseY + offset;
      
      // Collision avoidance for children too
      const nearbyNodes = Array.from(nodePositions.entries())
        .filter(([id, p]) => {
          if (id === child.event_id) return false;
          const xDist = Math.abs(p.x - pos.x);
          return xDist < MIN_SPACING * 0.8;
        });
      
      let attempts = 0;
      while (attempts < 10) {
        const hasCollision = nearbyNodes.some(([, p]) => {
          const yDist = Math.abs(p.y - targetY);
          return yDist < NODE_HEIGHT + COLLISION_MARGIN;
        });
        if (!hasCollision) break;
        targetY -= NODE_HEIGHT + COLLISION_MARGIN;
        attempts++;
      }
      
      pos.y = targetY;
      nodePositions.set(child.event_id, pos);
      positionChildren(child, pos.y);
    });
  };
  
  rootEvents.forEach((rootEvent) => {
    const pos = nodePositions.get(rootEvent.event_id);
    if (pos) {
      positionChildren(rootEvent, pos.y);
    }
  });
  
  // Step 5: Handle orphaned events
  sortedEvents.forEach((event) => {
    if (event.parent_event_id && !eventMap.has(event.parent_event_id)) {
      const pos = nodePositions.get(event.event_id);
      if (pos) {
        const chainDepth = eventChainDepth.get(event.event_id) || 0;
        pos.y = -BRANCH_SPACING * 0.5 - (chainDepth * CHAIN_RISE_STEP * 0.5);
        nodePositions.set(event.event_id, pos);
      }
    }
  });

  // Build parent/branch edges first (direct parent-child relationship)
  sortedEvents.forEach((event) => {
    if (event.parent_event_id && eventMap.has(event.parent_event_id)) {
      const edgeId = `parent:${event.parent_event_id}->${event.event_id}`;
      if (!edgeIds.has(edgeId)) {
        edges.push({
          id: edgeId,
          source: event.parent_event_id,
          target: event.event_id,
          type: 'smoothstep',
          animated: event.status === 'running',
          style: { 
            stroke: CATEGORY_COLORS[event.category] || '#757575',
            strokeWidth: 2,
            opacity: 0.45,
            strokeLinecap: 'round',
          },
        });
        edgeIds.add(edgeId);
        outgoingCount.set(event.parent_event_id, (outgoingCount.get(event.parent_event_id) || 0) + 1);
        incomingCount.set(event.event_id, (incomingCount.get(event.event_id) || 0) + 1);
      }
    }
  });
  
  // Create edges for conversation sequences (same conversation_id)
  const conversationGroups = new Map<number, TimelineEvent[]>();
  sortedEvents.forEach((event) => {
    const convId = event.conversation_id || event.metadata?.conversation_id;
    if (convId) {
      if (!conversationGroups.has(convId)) {
        conversationGroups.set(convId, []);
      }
      conversationGroups.get(convId)!.push(event);
    }
  });
  
  // Connect events within same conversation (chronological order)
  const convRoleById = new Map<string, { role: 'start' | 'middle' | 'end' | 'solo'; color: string }>();
  conversationGroups.forEach((convEvents) => {
    if (convEvents.length < 2) return;
    
    // Sort by timestamp
    const sorted = [...convEvents].sort((a, b) => 
      new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );

    // Mark chain roles
    sorted.forEach((ev, idx) => {
      const role: 'start' | 'middle' | 'end' = idx === 0 ? 'start' : (idx === sorted.length - 1 ? 'end' : 'middle');
      convRoleById.set(ev.event_id, { role, color: CATEGORY_COLORS['conversation'] || '#2196f3' });
    });
    
    // Create edges between consecutive events
    for (let i = 0; i < sorted.length - 1; i++) {
      const source = sorted[i];
      const target = sorted[i + 1];
      const edgeId = `conv:${source.event_id}->${target.event_id}`;
      
      if (!edgeIds.has(edgeId)) {
        edges.push({
          id: edgeId,
          source: source.event_id,
          target: target.event_id,
          type: 'smoothstep',
          animated: false,
          style: { 
            stroke: CATEGORY_COLORS['conversation'] || '#2196f3',
            strokeWidth: 2,
            strokeDasharray: '10,6',  // More "indicator" than "wire"
            opacity: 0.35,
            strokeLinecap: 'round',
          },
        });
        edgeIds.add(edgeId);
        outgoingCount.set(source.event_id, (outgoingCount.get(source.event_id) || 0) + 1);
        incomingCount.set(target.event_id, (incomingCount.get(target.event_id) || 0) + 1);
      }
    }
  });
  
  // Create edges for task sequences (same task_id in metadata)
  const taskGroups = new Map<string, TimelineEvent[]>();
  sortedEvents.forEach((event) => {
    const taskId = event.metadata?.task_id || event.metadata?.scheduled_task_id;
    if (taskId) {
      const taskKey = String(taskId);
      if (!taskGroups.has(taskKey)) {
        taskGroups.set(taskKey, []);
      }
      taskGroups.get(taskKey)!.push(event);
    }
  });
  
  // Connect events within same task
  const taskRoleById = new Map<string, { role: 'start' | 'middle' | 'end' | 'solo'; color: string }>();
  taskGroups.forEach((taskEvents) => {
    if (taskEvents.length < 2) return;
    
    const sorted = [...taskEvents].sort((a, b) => 
      new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );

    sorted.forEach((ev, idx) => {
      const role: 'start' | 'middle' | 'end' = idx === 0 ? 'start' : (idx === sorted.length - 1 ? 'end' : 'middle');
      taskRoleById.set(ev.event_id, { role, color: CATEGORY_COLORS['task'] || '#9c27b0' });
    });
    
    for (let i = 0; i < sorted.length - 1; i++) {
      const source = sorted[i];
      const target = sorted[i + 1];
      const edgeId = `task:${source.event_id}->${target.event_id}`;
      
      if (!edgeIds.has(edgeId)) {
        edges.push({
          id: edgeId,
          source: source.event_id,
          target: target.event_id,
          type: 'smoothstep',
          animated: false,
          style: { 
            stroke: CATEGORY_COLORS['task'] || '#9c27b0',
            strokeWidth: 2,
            strokeDasharray: '14,7',  // Different dash pattern for tasks
            opacity: 0.35,
            strokeLinecap: 'round',
          },
        });
        edgeIds.add(edgeId);
        outgoingCount.set(source.event_id, (outgoingCount.get(source.event_id) || 0) + 1);
        incomingCount.set(target.event_id, (incomingCount.get(target.event_id) || 0) + 1);
      }
    }
  });

  // Create nodes with calculated positions (after edges so we can include connectivity + chain roles)
  sortedEvents.forEach((event) => {
    const pos = nodePositions.get(event.event_id);
    if (!pos) {
      console.warn(`[TIMELINE] No position calculated for event ${event.event_id}`);
      return;
    }

    const standardizedEvent = transformToStandardizedEvent(event, ecosystemSlug || '');
    const convRole = convRoleById.get(event.event_id);
    const taskRole = taskRoleById.get(event.event_id);

    // Prefer conversation chain styling when available; otherwise task.
    const chain = convRole
      ? { kind: 'conversation' as const, role: convRole.role, color: convRole.color }
      : taskRole
      ? { kind: 'task' as const, role: taskRole.role, color: taskRole.color }
      : undefined;

    nodes.push({
      id: event.event_id,
      type: 'timelineEvent',
      position: { x: pos.x, y: pos.y },
      data: {
        event_id: event.event_id,
        category: event.category,
        event_type: event.event_type,
        displayName: standardizedEvent.displayName,
        title: event.title,  // Keep for backward compatibility
        summary: event.summary,
        timestamp: event.timestamp,
        duration_ms: event.duration_ms,
        status: event.status,
        agent_id: event.agent_id,
        depth: event.depth,
        resource_refs: standardizedEvent.resourceRefs,
        urls: standardizedEvent.urls as Record<string, string>,
        metadata: event.metadata,
        agent_snapshot: event.agent_snapshot,
        size: event.depth === 0 ? 'large' : 'small',  // Small cards for child events
        hasIncoming: (incomingCount.get(event.event_id) || 0) > 0,
        hasOutgoing: (outgoingCount.get(event.event_id) || 0) > 0,
        chain,
      },
    });
  });
  
  // Build time mapping for axis synchronization
  const startTimeMs = sortedTimeSlots.length > 0 ? sortedTimeSlots[0] : 0;
  const endTimeMs = sortedTimeSlots.length > 0 ? sortedTimeSlots[sortedTimeSlots.length - 1] : 0;
  const totalXRange = currentX;
  
  const timeMapping: TimePositionMapping = {
    timeToX: xPositions,
    startTimeMs,
    endTimeMs,
    totalXRange,
  };
  
  return { nodes, edges, timeMapping };
};

/**
 * Main Timeline Canvas Component
 */
const TimelineCanvasInner: React.FC<TimelineCanvasProps> = ({
  ecosystemId,
  realtime = false,
  initialCategories,
  onEventClick,
  onModeChange,
}) => {
  const theme = useTheme();
  const { slug: ecosystemSlug } = useEcosystem();
  const TIME_AXIS_HEIGHT_PX = 64;
  const flowWrapperRef = useRef<HTMLDivElement>(null);
  
  // Auto-scroll state for live mode
  const [isAutoScrolling, setIsAutoScrolling] = useState(realtime);
  const autoScrollRef = useRef<number | null>(null);
  const lastScrollTimeRef = useRef<number>(Date.now());
  const userInteractedRef = useRef<boolean>(false);
  
  // Live mode settings
  const MAX_LIVE_EVENTS = 200; // Max events to keep in live mode for performance
  const MAX_WS_RECONNECT_ATTEMPTS = 10;
  /** Default zoom when entering live mode (0.18 was illegible on laptops). */
  const LIVE_ZOOM_DEFAULT = 0.42;
  const LIVE_ZOOM_MIN = 0.12;
  const LIVE_ZOOM_MAX = 1.35;
  const clampLiveZoom = (z: number) =>
    Math.min(LIVE_ZOOM_MAX, Math.max(LIVE_ZOOM_MIN, z));
  // Viewport anchor: fraction from left edge where the newest activity stripe is aligned (0.8 = 80% from left)
  const NEWEST_EVENT_POSITION = 0.8;
  
  // Filter state
  const [categories, setCategories] = useState<string[]>(
    initialCategories || [...ALL_TIMELINE_CATEGORIES]
  );
  const [startTime, setStartTime] = useState<Date | null>(null);
  const [endTime, setEndTime] = useState<Date | null>(null);
  const [showChildren, setShowChildren] = useState(true);
  const [spacing, setSpacing] = useState<'compact' | 'normal' | 'spacious'>('normal');
  const [selectedAgentIds, setSelectedAgentIds] = useState<number[]>([]);
  const [searchQuery, setSearchQuery] = useState<string>('');
  
  // Fetch agents for multi-agent filter (with caching to reduce refetches)
  const { data: agents = [] } = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then(r => r.data),
    enabled: !!ecosystemId,
    staleTime: 5 * 60 * 1000, // 5 minutes - agents don't change often
    gcTime: 10 * 60 * 1000,   // Keep in cache for 10 minutes
  });
  
  // Data state
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [loading, setLoading] = useState(false); // initial load / full refresh
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [loadingNewer, setLoadingNewer] = useState(false);
  const [isProcessingLayout, setIsProcessingLayout] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  // Windowed chunking state (Minecraft-style)
  const CHUNK_SIZE = 200;
  const MAX_HISTORICAL_EVENTS = 600;
  const [hasOlder, setHasOlder] = useState(false);
  const [hasNewer, setHasNewer] = useState(false);
  const prefetchInFlightRef = useRef<{ older: boolean; newer: boolean }>({ older: false, newer: false });
  
  // ReactFlow state
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  
  // WebSocket connection for real-time updates
  const [wsConnected, setWsConnected] = useState(false);
  const [wsReconnectTick, setWsReconnectTick] = useState(0);
  const [wsError, setWsError] = useState<string | null>(null);

  // Modal state for event details
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [selectedEventData, setSelectedEventData] = useState<any>(null);

  // Big-gap jump targets (for real-elapsed-time timelines with large empty spans)
  const [gapJumpTargets, setGapJumpTargets] = useState<{
    gapLabel?: string;
    gapFromMs?: number;
    gapToMs?: number;
    prev?: { id: string; label: string };
    next?: { id: string; label: string };
  }>({});
  
  // Track if initial viewport positioning is done (only do it once)
  const initialViewportPositionedRef = React.useRef(false);
  const initialEventCountRef = React.useRef<number | null>(null);
  
  // Keyboard navigation state
  const [focusedNodeIndex, setFocusedNodeIndex] = useState<number>(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  
  // WebSocket ref for cleanup
  const wsRef = useRef<WebSocket | null>(null);
  const refreshInFlightRef = useRef(false);
  const wsDuringRefreshRef = useRef<TimelineEvent[]>([]);
  const wsBatchRef = useRef<TimelineEvent[]>([]);
  const wsBatchRafRef = useRef<number | null>(null);
  const categoriesWsRef = useRef(categories);
  const selectedAgentIdsWsRef = useRef(selectedAgentIds);
  const realtimeRef = useRef(realtime);
  const mountedRef = useRef(true);
  const intentionalWsCloseRef = useRef(false);
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimerRef = useRef<number | null>(null);
  const tabVisibleRef = useRef(typeof document !== 'undefined' ? document.visibilityState === 'visible' : true);

  // Layout cache ref - prevents recalculation when event IDs haven't changed
  const layoutCacheRef = useRef<{
    cacheKey: string;
    nodes: Node<TimelineNodeData>[];
    edges: Edge[];
    timeMapping: TimePositionMapping;
  } | null>(null);
  
  // Time range for time axis
  const timeRange = useMemo(() => {
    if (events.length === 0) return { start: null, end: null };
    
    const timestamps = events.map(e => new Date(e.timestamp).getTime());
    const minTime = Math.min(...timestamps);
    const maxTime = Math.max(...timestamps);
    
    return {
      start: new Date(minTime),
      end: new Date(maxTime),
    };
  }, [events]);
  
  // Time-to-position mapping for axis synchronization
  const [timeMapping, setTimeMapping] = useState<TimePositionMapping | null>(null);
  
  // Get layout configuration for time axis
  const layoutConfig = useMemo(() => {
    const spacingConfig: Record<'compact' | 'normal' | 'spacious', { minSpacing: number; pixelsPerHour: number }> = {
      compact: { minSpacing: 300, pixelsPerHour: 200 },
      normal: { minSpacing: 500, pixelsPerHour: 350 },
      spacious: { minSpacing: 750, pixelsPerHour: 500 },
    };
    return spacingConfig[spacing];
  }, [spacing]);
  
  // Get ReactFlow instance for viewport control (must be before effects that use it)
  const reactFlowInstance = useReactFlow();

  useEffect(() => {
    categoriesWsRef.current = categories;
  }, [categories]);
  useEffect(() => {
    selectedAgentIdsWsRef.current = selectedAgentIds;
  }, [selectedAgentIds]);
  useEffect(() => {
    realtimeRef.current = realtime;
  }, [realtime]);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  useEffect(() => {
    const onVis = () => {
      tabVisibleRef.current = document.visibilityState === 'visible';
    };
    document.addEventListener('visibilitychange', onVis);
    return () => document.removeEventListener('visibilitychange', onVis);
  }, []);

  const mergePendingTimelineEvents = useCallback((pending: TimelineEvent[], prev: TimelineEvent[]) => {
    const map = new Map(prev.map(e => [e.event_id, e]));
    for (const e of pending) {
      if (!map.has(e.event_id)) map.set(e.event_id, e);
    }
    const merged = Array.from(map.values());
    merged.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
    return merged;
  }, []);

  const flushWsBatch = useCallback(() => {
    wsBatchRafRef.current = null;
    const batch = wsBatchRef.current.splice(0);
    if (batch.length === 0) return;
    const cats = categoriesWsRef.current;
    const agents = selectedAgentIdsWsRef.current;
    setEvents(prev => {
      const additions: TimelineEvent[] = [];
      for (const ev of batch) {
        if (!cats.includes(ev.category)) continue;
        if (agents.length > 0 && (!ev.agent_id || !agents.includes(ev.agent_id))) continue;
        additions.push(ev);
      }
      if (additions.length === 0) return prev;
      let merged = mergePendingTimelineEvents(additions, prev);
      if (realtimeRef.current && merged.length > MAX_LIVE_EVENTS) {
        merged = merged.slice(0, MAX_LIVE_EVENTS);
      }
      return merged;
    });
    initialViewportPositionedRef.current = false;
  }, [mergePendingTimelineEvents, MAX_LIVE_EVENTS]);

  const scheduleWsTimelineEvent = useCallback(
    (newEvent: TimelineEvent) => {
      if (refreshInFlightRef.current) {
        wsDuringRefreshRef.current.push(newEvent);
        return;
      }
      wsBatchRef.current.push(newEvent);
      if (wsBatchRafRef.current == null) {
        wsBatchRafRef.current = requestAnimationFrame(() => {
          flushWsBatch();
        });
      }
    },
    [flushWsBatch]
  );

  /**
   * Compute bounds of loaded nodes in world coordinates.
   * Used for soft clamping and translateExtent.
   */
  const nodeBounds = useMemo(() => {
    if (!nodes || nodes.length === 0) return null;
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const n of nodes) {
      const x = n.position?.x ?? 0;
      const y = n.position?.y ?? 0;
      minX = Math.min(minX, x);
      maxX = Math.max(maxX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y);
    }
    if (!Number.isFinite(minX) || !Number.isFinite(maxX) || !Number.isFinite(minY) || !Number.isFinite(maxY)) {
      return null;
    }
    return { minX, maxX, minY, maxY };
  }, [nodes]);

  /**
   * Soft clamp configuration:
   * - desiredExtent: where we want the viewport to end up after interaction
   * - translateExtent: hard outer guard rail to prevent getting totally lost
   */
  const desiredExtent = useMemo(() => {
    if (!nodeBounds) return null;
    // Small padding so nodes aren't pinned to edges after snap
    const PAD_X = 600;
    const PAD_Y = 500;
    return {
      minX: nodeBounds.minX - PAD_X,
      maxX: nodeBounds.maxX + PAD_X,
      minY: nodeBounds.minY - PAD_Y,
      maxY: nodeBounds.maxY + PAD_Y,
    };
  }, [nodeBounds]);

  const translateExtent = useMemo(() => {
    if (!nodeBounds) return undefined;
    // Larger overscroll buffer so users can "pull past" edges a bit without hard-stop feeling
    const OVERSCROLL_X = 2000;
    const OVERSCROLL_Y = 1600;
    return [
      [nodeBounds.minX - OVERSCROLL_X, nodeBounds.minY - OVERSCROLL_Y],
      [nodeBounds.maxX + OVERSCROLL_X, nodeBounds.maxY + OVERSCROLL_Y],
    ] as [[number, number], [number, number]];
  }, [nodeBounds]);

  const clampViewportToDesiredExtent = useCallback((source: 'moveEnd' | 'windowTrim' | 'manual') => {
    if (realtime) return;
    if (!reactFlowInstance || !desiredExtent) return;
    if (!flowWrapperRef.current) return;

    const viewport = reactFlowInstance.getViewport();
    const zoom = viewport.zoom || 1;
    const containerWidth = flowWrapperRef.current.offsetWidth || window.innerWidth;
    const containerHeight = flowWrapperRef.current.offsetHeight || (window.innerHeight - 120);

    // Current visible bounds in world coords
    const visibleLeftX = -viewport.x / zoom;
    const visibleRightX = (containerWidth - viewport.x) / zoom;
    const visibleTopY = -viewport.y / zoom;
    const visibleBottomY = (containerHeight - viewport.y) / zoom;

    // Compute clamped viewport translation range so visible bounds stay within desiredExtent
    // See derivation in analysis: x in [W - maxX*zoom, -minX*zoom]
    const minViewportX = containerWidth - desiredExtent.maxX * zoom;
    const maxViewportX = -desiredExtent.minX * zoom;
    const minViewportY = containerHeight - desiredExtent.maxY * zoom;
    const maxViewportY = -desiredExtent.minY * zoom;

    let nextX = viewport.x;
    let nextY = viewport.y;

    // If visible bounds exceed desired bounds, adjust towards nearest allowed value.
    if (visibleLeftX < desiredExtent.minX) nextX = Math.min(nextX, maxViewportX);
    if (visibleRightX > desiredExtent.maxX) nextX = Math.max(nextX, minViewportX);
    if (visibleTopY < desiredExtent.minY) nextY = Math.min(nextY, maxViewportY);
    if (visibleBottomY > desiredExtent.maxY) nextY = Math.max(nextY, minViewportY);

    // Final clamp (avoid inverted ranges at extreme zoom)
    nextX = Math.max(Math.min(nextX, maxViewportX), minViewportX);
    nextY = Math.max(Math.min(nextY, maxViewportY), minViewportY);

    const changed = Math.abs(nextX - viewport.x) > 0.5 || Math.abs(nextY - viewport.y) > 0.5;
    if (!changed) return;

    reactFlowInstance.setViewport(
      { x: nextX, y: nextY, zoom },
      { duration: 220 }
    );
  }, [realtime, reactFlowInstance, desiredExtent]);
  
  /**
   * Helpers for cursor-based window fetches
   */
  const getOldestTimestamp = useCallback((list: TimelineEvent[]): Date | null => {
    if (!list.length) return null;
    let min = Infinity;
    for (const e of list) {
      const t = new Date(e.timestamp).getTime();
      if (!Number.isNaN(t)) min = Math.min(min, t);
    }
    return Number.isFinite(min) ? new Date(min) : null;
  }, []);

  const getNewestTimestamp = useCallback((list: TimelineEvent[]): Date | null => {
    if (!list.length) return null;
    let max = -Infinity;
    for (const e of list) {
      const t = new Date(e.timestamp).getTime();
      if (!Number.isNaN(t)) max = Math.max(max, t);
    }
    return Number.isFinite(max) ? new Date(max) : null;
  }, []);

  const mergeAndTrimEvents = useCallback((
    prev: TimelineEvent[],
    incoming: TimelineEvent[],
    trimSide: 'older' | 'newer' | 'none'
  ): TimelineEvent[] => {
    const map = new Map<string, TimelineEvent>();
    for (const e of prev) map.set(e.event_id, e);
    for (const e of incoming) map.set(e.event_id, e);

    let merged = Array.from(map.values());
    // Keep newest-first for consistency (layout sorts internally anyway)
    merged.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());

    if (trimSide !== 'none' && merged.length > MAX_HISTORICAL_EVENTS) {
      if (trimSide === 'older') {
        // Keep newest window; trim oldest tail
        merged = merged.slice(0, MAX_HISTORICAL_EVENTS);
      } else {
        // Keep oldest window; trim newest head
        merged = merged.slice(Math.max(0, merged.length - MAX_HISTORICAL_EVENTS));
      }
    }
    return merged;
  }, []);

  const fetchTimelineWindow = useCallback(async (opts: {
    before?: Date;
    after?: Date;
    replace?: boolean;
    direction?: 'older' | 'newer' | 'initial';
  }) => {
    const { before, after, replace, direction } = opts;
    if (!ecosystemId) {
      throw new Error('ecosystemId must be provided');
    }

    const params = new URLSearchParams();
    if (categories.length > 0) params.set('categories', categories.join(','));
    if (startTime) params.set('start_time', startTime.toISOString());
    if (endTime) params.set('end_time', endTime.toISOString());
    if (selectedAgentIds.length > 0) params.set('agent_ids', selectedAgentIds.join(','));
    params.set('include_children', showChildren.toString());
    params.set('limit', CHUNK_SIZE.toString());
    if (before) params.set('before', before.toISOString());
    if (after) params.set('after', after.toISOString());

    const url = `/api/timeline/ecosystem/${ecosystemId}/window?${params.toString()}`;
    const response = await api.get(url);
    const data = response.data || {};

    const incomingEvents: TimelineEvent[] = data.events || [];
    setHasOlder(!!data.has_older);
    setHasNewer(!!data.has_newer);

    if (replace) {
      setEvents(incomingEvents);
      return;
    }

    // Trim the far side to keep the visible window performant.
    // - If we fetched older, trim the newer side if needed.
    // - If we fetched newer, trim the older side if needed.
    const trimSide: 'older' | 'newer' | 'none' =
      direction === 'older' ? 'newer' :
      direction === 'newer' ? 'older' :
      'none';

    setEvents(prev => mergeAndTrimEvents(prev, incomingEvents, trimSide));
  }, [ecosystemId, categories, startTime, endTime, selectedAgentIds, showChildren, CHUNK_SIZE, mergeAndTrimEvents]);
  
  /**
   * Manual refresh (replaces current window).
   * While a replace fetch is in flight, WebSocket payloads are buffered and merged after
   * the HTTP response is applied so live events are not lost (TIMELINE_LIVE_NEXT_STEPS).
   */
  const refreshTimeline = useCallback(async () => {
    refreshInFlightRef.current = true;
    setLoading(true);
    setError(null);
    try {
      await fetchTimelineWindow({ replace: true, direction: 'initial' });
      initialViewportPositionedRef.current = false;
      initialEventCountRef.current = null;
    } catch (err: any) {
      if (import.meta.env.DEV) {
        console.error('Failed to refresh timeline window:', err);
      }
      setError(err.message || 'Failed to load timeline');
    } finally {
      refreshInFlightRef.current = false;
      const pending = wsDuringRefreshRef.current;
      wsDuringRefreshRef.current = [];
      if (pending.length > 0) {
        setEvents(prev => {
          let merged = mergePendingTimelineEvents(pending, prev);
          if (realtimeRef.current && merged.length > MAX_LIVE_EVENTS) {
            merged = merged.slice(0, MAX_LIVE_EVENTS);
          }
          return merged;
        });
      }
      setLoading(false);
    }
  }, [fetchTimelineWindow, mergePendingTimelineEvents, MAX_LIVE_EVENTS]);

  /**
   * Load the next older chunk (append older events, trim newer end if needed)
   */
  const loadOlderChunk = useCallback(async (source: 'auto' | 'manual' = 'manual') => {
    if (realtime) return;
    if (loadingOlder || prefetchInFlightRef.current.older) return;
    if (!hasOlder) return;

    const oldest = getOldestTimestamp(events);
    if (!oldest) return;

    prefetchInFlightRef.current.older = true;
    setLoadingOlder(true);
    try {
      await fetchTimelineWindow({ before: oldest, replace: false, direction: 'older' });
    } catch (err) {
      console.warn('[Timeline] Failed loading older chunk', { source, err });
    } finally {
      setLoadingOlder(false);
      prefetchInFlightRef.current.older = false;
    }
  }, [realtime, loadingOlder, hasOlder, events, getOldestTimestamp, fetchTimelineWindow]);

  /**
   * Load the next newer chunk (prepend newer events, trim older end if needed)
   */
  const loadNewerChunk = useCallback(async (source: 'auto' | 'manual' = 'manual') => {
    if (realtime) return;
    if (loadingNewer || prefetchInFlightRef.current.newer) return;
    if (!hasNewer) return;

    const newest = getNewestTimestamp(events);
    if (!newest) return;

    prefetchInFlightRef.current.newer = true;
    setLoadingNewer(true);
    try {
      await fetchTimelineWindow({ after: newest, replace: false, direction: 'newer' });
    } catch (err) {
      console.warn('[Timeline] Failed loading newer chunk', { source, err });
    } finally {
      setLoadingNewer(false);
      prefetchInFlightRef.current.newer = false;
    }
  }, [realtime, loadingNewer, hasNewer, events, getNewestTimestamp, fetchTimelineWindow]);
  
  /**
   * Connect to WebSocket for real-time updates (with backoff reconnect).
   */
  const connectWebSocket = useCallback(() => {
    if (!realtime || !ecosystemId) return;

    if (reconnectTimerRef.current != null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsQuery = new URLSearchParams();
    if (selectedAgentIds.length > 0) {
      wsQuery.set('agent_ids', selectedAgentIds.join(','));
    }
    if (categories.length > 0) {
      wsQuery.set('categories', categories.join(','));
    }
    const qs = wsQuery.toString();
    const wsUrl = `${protocol}//${window.location.host}/api/timeline/stream/${ecosystemId}${qs ? `?${qs}` : ''}`;

    intentionalWsCloseRef.current = false;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setWsConnected(true);
      setWsError(null);
      reconnectAttemptsRef.current = 0;
      if (import.meta.env.DEV) {
        console.log('Timeline WebSocket connected');
      }
    };

    ws.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message.type === 'timeline_event') {
          const newEvent = message.data as TimelineEvent;
          scheduleWsTimelineEvent(newEvent);
        }
      } catch (err) {
        if (import.meta.env.DEV) {
          console.error('Failed to parse WebSocket message:', err);
        }
      }
    };

    ws.onclose = () => {
      setWsConnected(false);
      wsRef.current = null;
      if (import.meta.env.DEV) {
        console.log('Timeline WebSocket closed');
      }
      if (intentionalWsCloseRef.current) {
        return;
      }
      if (!realtimeRef.current) {
        return;
      }
      const nextAttempt = reconnectAttemptsRef.current + 1;
      if (nextAttempt > MAX_WS_RECONNECT_ATTEMPTS) {
        setWsError('Live stream disconnected. Reconnect or refresh the page.');
        return;
      }
      reconnectAttemptsRef.current = nextAttempt;
      const delay = Math.min(30000, 1000 * Math.pow(2, nextAttempt - 1));
      reconnectTimerRef.current = window.setTimeout(() => {
        reconnectTimerRef.current = null;
        if (!mountedRef.current) return;
        setWsReconnectTick((t) => t + 1);
      }, delay);
    };

    ws.onerror = () => {
      if (import.meta.env.DEV) {
        console.error('Timeline WebSocket error');
      }
    };

    return () => {
      intentionalWsCloseRef.current = true;
      if (reconnectTimerRef.current != null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      if (wsBatchRafRef.current != null) {
        cancelAnimationFrame(wsBatchRafRef.current);
        wsBatchRafRef.current = null;
      }
      wsBatchRef.current = [];
      ws.close();
      wsRef.current = null;
    };
  }, [
    realtime,
    ecosystemId,
    categories,
    selectedAgentIds,
    scheduleWsTimelineEvent,
    wsReconnectTick,
  ]);

  const handleWsManualReconnect = useCallback(() => {
    setWsError(null);
    reconnectAttemptsRef.current = 0;
    setWsReconnectTick((t) => t + 1);
  }, []);

  // Fetch initial window on mount and filter changes
  useEffect(() => {
    refreshTimeline();
  }, [ecosystemId, categories, startTime, endTime, showChildren, selectedAgentIds, refreshTimeline]);

  // Connect WebSocket for real-time mode
  useEffect(() => {
    if (realtime) {
      return connectWebSocket();
    }
    return undefined;
  }, [connectWebSocket, realtime]);
  
  // When leaving live mode, stop auto-scrolling
  useEffect(() => {
    if (!realtime) {
      setIsAutoScrolling(false);
    }
  }, [realtime]);
  
  /**
   * Stop auto-scroll (stay in live mode, but pause so user can explore without jarring mode flip)
   */
  const pauseAutoScroll = useCallback(() => {
    if (isAutoScrolling && realtime) {
      setIsAutoScrolling(false);
      userInteractedRef.current = true;
    }
  }, [isAutoScrolling, realtime]);

  /**
   * Jump to live position - centers viewport on newest events
   * Zooms out for better overview and positions newest event 10% from right edge
   */
  const jumpToLive = useCallback(() => {
    if (!reactFlowInstance || nodes.length === 0) {
      if (import.meta.env.DEV) {
        console.log('[Timeline] jumpToLive skipped - no instance or nodes');
      }
      return;
    }
    
    // Filter out nodes with invalid positions (x=0, y=0 often means unpositioned)
    const validNodes = nodes.filter(n => n.position.x !== 0 || n.position.y !== 0);
    if (validNodes.length === 0) {
      if (import.meta.env.DEV) {
        console.log('[Timeline] jumpToLive skipped - no valid node positions yet');
      }
      // Fallback: zoom out and fit what we have
      reactFlowInstance.fitView({
        padding: 0.25,
        duration: 400,
        minZoom: LIVE_ZOOM_DEFAULT,
        maxZoom: LIVE_ZOOM_DEFAULT,
      });
      return;
    }
    
    // Find the bounds of all nodes
    const rightmostX = Math.max(...validNodes.map(n => n.position.x));
    const leftmostX = Math.min(...validNodes.map(n => n.position.x));
    
    // Calculate Y bounds - find the center of recent events (last 30% of x range)
    const xRange = rightmostX - leftmostX;
    const recentThreshold = xRange > 0 ? rightmostX - (xRange * 0.3) : leftmostX;
    
    const recentNodes = validNodes.filter(n => n.position.x >= recentThreshold);
    const relevantNodes = recentNodes.length > 0 ? recentNodes : validNodes;
    
    const nodeYs = relevantNodes.map(n => n.position.y);
    const minY = Math.min(...nodeYs);
    const maxY = Math.max(...nodeYs);
    const centerY = (minY + maxY) / 2;
    
    // Get viewport dimensions
    const viewportWidth = containerRef.current?.offsetWidth || window.innerWidth;
    const viewportHeight = containerRef.current?.offsetHeight || window.innerHeight - 120;
    const zoom = LIVE_ZOOM_DEFAULT;

    // Position newest event at 90% from left (10% from right)
    // ReactFlow viewport: to see world coordinate at screen position:
    //   screenX = worldX * zoom + viewport.x
    //   viewport.x = screenX - worldX * zoom
    // But ReactFlow uses negative values for panning right (positive world coords)
    // So we need: viewport.x = -(worldX - screenX/zoom) * zoom = screenX - worldX * zoom
    const targetScreenX = viewportWidth * NEWEST_EVENT_POSITION;
    
    // The correct formula: to see rightmostX at position targetScreenX
    // We need to calculate where the viewport origin should be
    // viewport.x such that rightmostX appears at targetScreenX:
    // targetScreenX = rightmostX * zoom + viewport.x
    // viewport.x = targetScreenX - rightmostX * zoom
    const targetViewportX = targetScreenX - (rightmostX * zoom);
    
    // Position Y so content appears in upper portion of viewport (not centered)
    // Use minY to ensure top of content is visible, with some padding from top
    const topPadding = viewportHeight * 0.15; // 15% from top
    const targetViewportY = topPadding - (minY * zoom);
    
    if (import.meta.env.DEV) {
      console.log('[Timeline] jumpToLive calculation:', {
        rightmostX,
        leftmostX,
        minY,
        maxY,
        viewportWidth,
        viewportHeight,
        zoom,
        targetScreenX,
        targetViewportX,
        targetViewportY,
        validNodesCount: validNodes.length,
        recentNodesCount: recentNodes.length,
      });
    }
    
    // Use fitView first to ensure nodes are on screen, then adjust.
    // We hard clamp zoom in live mode to keep an overview.
    reactFlowInstance.fitView({
      padding: 0.35,
      duration: 0, // Instant fit
      minZoom: LIVE_ZOOM_DEFAULT,
      maxZoom: LIVE_ZOOM_DEFAULT,
    });
    
    // Then adjust to our desired position after a tiny delay
    window.setTimeout(() => {
      if (!mountedRef.current || !reactFlowInstance) return;
      reactFlowInstance.setViewport(
        { x: targetViewportX, y: targetViewportY, zoom },
        { duration: 300 }
      );
    }, 50);
  }, [reactFlowInstance, nodes]);

  /**
   * Resume live auto-scroll and recenter on the newest events.
   * NOTE: Declared after jumpToLive to avoid TDZ runtime errors.
   */
  const resumeLive = useCallback(() => {
    if (!realtime) return;
    userInteractedRef.current = false;
    isDraggingRef.current = false;
    if (nodes.length > 0) {
      jumpToLive();
    }
    window.setTimeout(() => {
      if (mountedRef.current) setIsAutoScrolling(true);
    }, 250);
  }, [realtime, nodes.length, jumpToLive]);
  
  /**
   * Auto-scroll animation loop for live mode
   * Anchors viewport so the current time position stays at right edge
   * New events appear on the right, old events scroll off left
   */
  useEffect(() => {
    if (!isAutoScrolling || !realtime || !reactFlowInstance) {
      if (autoScrollRef.current) {
        cancelAnimationFrame(autoScrollRef.current);
        autoScrollRef.current = null;
      }
      return;
    }
    
    if (import.meta.env.DEV) {
      console.log('[Timeline] Auto-scroll effect started, isAutoScrolling:', isAutoScrolling);
    }

    const animate = () => {
      if (!tabVisibleRef.current) {
        autoScrollRef.current = requestAnimationFrame(animate);
        return;
      }
      if (!reactFlowInstance) {
        autoScrollRef.current = requestAnimationFrame(animate);
        return;
      }
      
      // Calculate current "now" position based on elapsed time since last event
      const now = Date.now();
      const viewportWidth = containerRef.current?.offsetWidth || window.innerWidth;
      const viewport = reactFlowInstance.getViewport();
      // Preserve user wheel/trackpad zoom while auto-scrolling (clamped to sane live bounds)
      const zoom = clampLiveZoom(viewport.zoom);
      
      // Find rightmost node (newest event position)
      const rightmostX = nodes.length > 0 
        ? Math.max(...nodes.map(n => n.position.x)) 
        : 0;
      
      if (rightmostX === 0 && nodes.length === 0) {
        // No nodes yet, keep waiting
        autoScrollRef.current = requestAnimationFrame(animate);
        return;
      }
      
      // Calculate time elapsed since newest event (only if we have time mapping)
      let elapsedPixels = 0;
      if (timeMapping) {
        const newestEventTime = timeMapping.endTimeMs || now;
        const timeSinceNewest = now - newestEventTime;
        // Convert elapsed time to pixels (using layout config)
        elapsedPixels = (timeSinceNewest / (1000 * 60 * 60)) * layoutConfig.pixelsPerHour;
      }
      
      // Target position: newest event at 90% from left (10% from right)
      const targetRightEdge = rightmostX + elapsedPixels;
      const targetScreenX = viewportWidth * NEWEST_EVENT_POSITION;
      const targetViewportX = targetScreenX - (targetRightEdge * zoom);
      
      // Smoothly interpolate to target position
      const currentX = viewport.x;
      const diff = targetViewportX - currentX;
      
      // Only scroll if difference is significant (avoid jitter)
      if (Math.abs(diff) > 0.5) {
        // Faster smoothing for better responsiveness
        const smoothingFactor = 0.15;
        const newX = currentX + diff * smoothingFactor;
        
        reactFlowInstance.setViewport({
          x: newX,
          y: viewport.y,
          zoom,
        });
      }
      
      autoScrollRef.current = requestAnimationFrame(animate);
    };
    
    lastScrollTimeRef.current = Date.now();
    autoScrollRef.current = requestAnimationFrame(animate);
    
    return () => {
      if (import.meta.env.DEV) {
        console.log('[Timeline] Auto-scroll effect cleanup');
      }
      if (autoScrollRef.current) {
        cancelAnimationFrame(autoScrollRef.current);
        autoScrollRef.current = null;
      }
    };
  }, [isAutoScrolling, realtime, reactFlowInstance, timeMapping, nodes, layoutConfig.pixelsPerHour]);
  
  /**
   * Cap live buffer even when auto-scroll is paused (memory safety)
   */
  useEffect(() => {
    if (!realtime) return;
    setEvents(prev => {
      if (prev.length <= MAX_LIVE_EVENTS) return prev;
      return prev.slice(0, MAX_LIVE_EVENTS);
    });
  }, [events.length, realtime, MAX_LIVE_EVENTS]);
  
  // Track previous realtime state for jump-to-live detection
  const prevRealtimeRef = useRef(realtime);
  const liveBootstrappedRef = useRef(false);
  
  /**
   * Jump to live - position viewport to show newest events and restart auto-scroll
   * Called when user clicks "Live" button from historical mode
   */
  useEffect(() => {
    if (!realtime) {
      liveBootstrappedRef.current = false;
    }
    // Detect switch from historical to live mode
    const switchingToLive = realtime && !prevRealtimeRef.current;
    prevRealtimeRef.current = realtime;

    const shouldBootstrapLive = realtime && nodes.length > 0 && !liveBootstrappedRef.current;

    let startScrollTimer: number | undefined;
    if (switchingToLive || shouldBootstrapLive) {
      if (import.meta.env.DEV) {
        console.log('[Timeline] Switching to live mode');
      }
      userInteractedRef.current = false;
      isDraggingRef.current = false;
      liveBootstrappedRef.current = true;

      if (nodes.length > 0) {
        jumpToLive();
      }

      startScrollTimer = window.setTimeout(() => {
        if (import.meta.env.DEV) {
          console.log('[Timeline] Starting auto-scroll');
        }
        if (mountedRef.current) setIsAutoScrolling(true);
      }, 450);
    }
    return () => {
      if (startScrollTimer !== undefined) window.clearTimeout(startScrollTimer);
    };
  }, [realtime, jumpToLive, nodes.length]);
  
  // Calculate layout when events change (with memoization to prevent redundant calculations)
  useEffect(() => {
    if (events.length === 0) {
      setNodes([]);
      setEdges([]);
      setTimeMapping(null);
      layoutCacheRef.current = null;
      return;
    }

    // Generate cache key from event IDs and spacing (much faster than full layout)
    // Use a hash-like approach: concatenate sorted event IDs
    const sortedEventIds = events.map(e => e.event_id).sort().join(',');
    const cacheKey = `${sortedEventIds}:${spacing}:${ecosystemSlug || ''}`;

    // Check if we can use cached layout
    if (layoutCacheRef.current && layoutCacheRef.current.cacheKey === cacheKey) {
      // Use cached results directly without recalculation
      setNodes(layoutCacheRef.current.nodes);
      setEdges(layoutCacheRef.current.edges);
      setTimeMapping(layoutCacheRef.current.timeMapping);
      return;
    }

    // Flag heavy processing so the UI can warn about potential perf impact.
    setIsProcessingLayout(true);

    // Defer computation one tick so the indicator can render first.
    const t = window.setTimeout(() => {
      const { nodes: newNodes, edges: newEdges, timeMapping: newTimeMapping } = calculateLayout(events, ecosystemSlug || '', {
        spacing: spacing,
        timeBasedSpacing: true,
      });

      // Cache the results
      layoutCacheRef.current = {
        cacheKey,
        nodes: newNodes,
        edges: newEdges,
        timeMapping: newTimeMapping,
      };

      setNodes(newNodes);
      setEdges(newEdges);
      setTimeMapping(newTimeMapping);
      setIsProcessingLayout(false);
    }, 0);

    return () => window.clearTimeout(t);
  }, [events, spacing, ecosystemSlug, setNodes, setEdges]);

  // If window trimming removed far-end nodes, softly clamp viewport back into the remaining bounds.
  useEffect(() => {
    if (realtime) return;
    if (!events.length) return;
    // Defer slightly so ReactFlow has applied node positions
    const t = window.setTimeout(() => {
      clampViewportToDesiredExtent('windowTrim');
    }, 50);
    return () => window.clearTimeout(t);
  }, [events.length, realtime, clampViewportToDesiredExtent]);
  
  // Position viewport to show rightmost (newest) events ONCE on initial load
  // Don't reposition on node clicks or updates - only on initial data load
  
  useEffect(() => {
    // Skip initial positioning if in live/realtime mode - let jumpToLive handle it
    if (realtime) {
      if (import.meta.env.DEV) {
        console.log('[Timeline] Skipping initial positioning - in live mode');
      }
      initialEventCountRef.current = events.length;
      return;
    }
    
    // Only position viewport once when events are first loaded (historical mode)
    // Track by event count to avoid repositioning on card clicks
    const isInitialLoad = initialEventCountRef.current === null && events.length > 0;
    const eventCountChangedDramatically = initialEventCountRef.current !== null && 
      events.length > (initialEventCountRef.current || 0) * 1.5; // 50%+ increase
    
    if ((isInitialLoad || eventCountChangedDramatically) && nodes.length > 0 && !initialViewportPositionedRef.current) {
      const timer = setTimeout(() => {
        if (!reactFlowInstance || !flowWrapperRef.current) return;
        if (initialViewportPositionedRef.current) return;

        const viewportWidth = flowWrapperRef.current.offsetWidth || (typeof window !== 'undefined' ? window.innerWidth : 1200);
        const viewportHeightTotal = flowWrapperRef.current.offsetHeight || (typeof window !== 'undefined' ? window.innerHeight : 800);
        const viewportHeight = Math.max(200, viewportHeightTotal - TIME_AXIS_HEIGHT_PX);

        // Let ReactFlow pick a sane zoom for the current node set (avoid custom zoom math).
        reactFlowInstance.fitView({ padding: 0.28, duration: 0, maxZoom: 0.9 });
        const zoom = reactFlowInstance.getViewport().zoom || 0.75;

        // Anchor newest (rightmost) a bit inset from the right.
        let newest = nodes[0];
        let oldest = nodes[0];
        for (const n of nodes) {
          if (n.position.x > newest.position.x) newest = n;
          if (n.position.x < oldest.position.x) oldest = n;
        }

        const newestX = newest.position.x;
        const targetScreenX = viewportWidth * 0.78;
        const targetViewportX = targetScreenX - (newestX * zoom);

        // Vertical centering: newest by default, oldest if we know we're looking at an older window (hasNewer=true).
        const pivotY = hasNewer ? oldest.position.y : newest.position.y;
        const targetScreenY = viewportHeight * 0.45;
        const targetViewportY = targetScreenY - (pivotY * zoom);

        reactFlowInstance.setViewport(
          { x: targetViewportX, y: targetViewportY, zoom },
          { duration: 320 }
        );

        initialViewportPositionedRef.current = true;
        initialEventCountRef.current = events.length;
      }, 250);

      return () => clearTimeout(timer);
    } else if (initialEventCountRef.current === null && events.length > 0) {
      // Track initial event count even if we don't position yet
      initialEventCountRef.current = events.length;
    }
  }, [events.length, nodes.length, reactFlowInstance, realtime, hasNewer, TIME_AXIS_HEIGHT_PX]); // Only reposition when data actually changes
  
  // Only reset viewport positioning if event count changes dramatically (major data reload)
  // This prevents repositioning on normal interactions
  useEffect(() => {
    const currentCount = initialEventCountRef.current ?? 0;
    if (currentCount > 0) {
      const eventCountChange = Math.abs(events.length - currentCount);
      // Only reset if event count changed by more than 50% (indicates major reload, not just UI update)
      if (eventCountChange > currentCount * 0.5) {
        initialViewportPositionedRef.current = false;
        initialEventCountRef.current = 0; // Reset to allow repositioning
      }
    }
  }, [events.length]);
  
  /**
   * Filter nodes by search query (client-side filtering for display)
   */
  const filteredNodes = useMemo(() => {
    if (!searchQuery.trim()) return nodes;
    
    const query = searchQuery.toLowerCase().trim();
    return nodes.filter(node => {
      const data = node.data as TimelineNodeData;
      // Search in displayName, title, event_type, summary, and category
      return (
        data.displayName?.toLowerCase().includes(query) ||
        data.title?.toLowerCase().includes(query) ||
        data.event_type?.toLowerCase().includes(query) ||
        data.summary?.toLowerCase().includes(query) ||
        data.category?.toLowerCase().includes(query)
      );
    });
  }, [nodes, searchQuery]);
  
  // Filter edges to only show connections between visible nodes
  const filteredEdges = useMemo(() => {
    if (!searchQuery.trim()) return edges;
    
    const visibleNodeIds = new Set(filteredNodes.map(n => n.id));
    return edges.filter(edge => 
      visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target)
    );
  }, [edges, filteredNodes, searchQuery]);
  
  /**
   * Get sorted nodes by x-position (time) for keyboard navigation
   */
  const sortedNodeIds = useMemo(() => {
    return [...filteredNodes]
      .sort((a, b) => a.position.x - b.position.x)
      .map(n => n.id);
  }, [filteredNodes]);
  
  /**
   * Navigate to a specific node (pan viewport and optionally select)
   * Centers the node in the viewport, accounting for smaller screens
   */
  const navigateToNode = useCallback((nodeId: string, select: boolean = false) => {
    const node = filteredNodes.find(n => n.id === nodeId);
    if (!node || !reactFlowInstance) return;
    
    // Get current zoom level to calculate proper centering
    const currentViewport = reactFlowInstance.getViewport();
    const zoom = currentViewport.zoom || 1.0;
    
    // Use the actual ReactFlow canvas area for dimensions (not the whole page chrome)
    const containerWidth = flowWrapperRef.current?.offsetWidth || window.innerWidth;
    const containerHeight = flowWrapperRef.current?.offsetHeight || window.innerHeight;
    
    // No header subtraction needed: flowWrapperRef points at the canvas area
    const effectiveHeight = containerHeight;
    
    // Center the node in the viewport
    // Position node at 40% from left (leaving room for navigation controls on left)
    // Position node at 35% from top (slightly above center, toward top-left as requested)
    const targetX = -(node.position.x * zoom - containerWidth * 0.4);
    const targetY = -(node.position.y * zoom - effectiveHeight * 0.35);
    
    reactFlowInstance.setViewport(
      { x: targetX, y: targetY, zoom },
      { duration: 200 }
    );
    
    if (select) {
      // Find and open event details
      const event = events.find(ev => ev.event_id === nodeId);
      if (event) {
        setSelectedEventData(event);
        setSelectedEventId(event.event_id);
      }
    }
  }, [filteredNodes, events, reactFlowInstance]);
  
  /**
   * Keyboard navigation handlers
   */
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Don't handle if user is typing in an input field
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) {
        return;
      }
      
      // Check if container is focused or inside it
      if (!containerRef.current?.contains(document.activeElement) && document.activeElement !== document.body) {
        return;
      }
      
      if (sortedNodeIds.length === 0) return;
      
      let newIndex = focusedNodeIndex;
      let handled = false;
      
      switch (e.key) {
        case 'ArrowRight':
        case 'ArrowDown':
          // Move to next (newer) event
          newIndex = focusedNodeIndex < sortedNodeIds.length - 1 
            ? focusedNodeIndex + 1 
            : sortedNodeIds.length - 1;
          handled = true;
          break;
        case 'ArrowLeft':
        case 'ArrowUp':
          // Move to previous (older) event
          newIndex = focusedNodeIndex > 0 ? focusedNodeIndex - 1 : 0;
          handled = true;
          break;
        case 'Home':
          // Jump to oldest (leftmost)
          newIndex = 0;
          handled = true;
          break;
        case 'End':
          // Jump to newest (rightmost)
          newIndex = sortedNodeIds.length - 1;
          handled = true;
          break;
        case 'Enter':
        case ' ':
          // Open event details
          if (focusedNodeIndex >= 0 && focusedNodeIndex < sortedNodeIds.length) {
            const nodeId = sortedNodeIds[focusedNodeIndex];
            const event = events.find(ev => ev.event_id === nodeId);
            if (event) {
              setSelectedEventData(event);
              setSelectedEventId(event.event_id);
            }
          }
          handled = true;
          break;
        case 'Escape':
          // Clear focus
          setFocusedNodeIndex(-1);
          handled = true;
          break;
      }
      
      if (handled) {
        e.preventDefault();
        if (newIndex !== focusedNodeIndex && newIndex >= 0) {
          setFocusedNodeIndex(newIndex);
          navigateToNode(sortedNodeIds[newIndex], false);
        }
      }
    };
    
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [focusedNodeIndex, sortedNodeIds, events, navigateToNode]);
  
  // Track if user is currently dragging (to distinguish from auto-scroll)
  const isDraggingRef = useRef(false);

  // Throttled prefetch check timer (historical mode)
  const prefetchCheckTimerRef = useRef<number | null>(null);

  /**
   * Check viewport proximity to loaded window edges and prefetch older/newer chunks.
   * This enables "Minecraft chunk" style incremental loading as the user pans.
   */
  const maybePrefetchChunks = useCallback(() => {
    if (realtime) return;
    if (!reactFlowInstance) return;
    if (!nodes || nodes.length === 0) return;
    if (!flowWrapperRef.current) return;

    const viewport = reactFlowInstance.getViewport();
    const zoom = viewport.zoom || 1;
    const containerWidth = flowWrapperRef.current.offsetWidth || window.innerWidth;

    const visibleLeftX = -viewport.x / zoom;
    const visibleRightX = (containerWidth - viewport.x) / zoom;

    const leftmostX = Math.min(...nodes.map(n => n.position.x));
    const rightmostX = Math.max(...nodes.map(n => n.position.x));

    // Prefetch when within ~35% of a screen from the edge (in world coords)
    const marginWorld = (containerWidth / zoom) * 0.35;

    if (hasOlder && visibleLeftX <= leftmostX + marginWorld) {
      loadOlderChunk('auto');
    }
    if (hasNewer && visibleRightX >= rightmostX - marginWorld) {
      loadNewerChunk('auto');
    }
  }, [realtime, reactFlowInstance, nodes, hasOlder, hasNewer, loadOlderChunk, loadNewerChunk]);

  /**
   * Big-gap jump helpers (preserve real elapsed time but make large empty spans navigable)
   */
  const formatGap = useCallback((ms: number): string => {
    const abs = Math.max(0, Math.floor(ms));
    const minutes = Math.floor(abs / (60 * 1000));
    const hours = Math.floor(minutes / 60);
    const days = Math.floor(hours / 24);
    const remHours = hours % 24;
    const remMinutes = minutes % 60;
    if (days > 0) return `${days}d ${remHours}h`;
    if (hours > 0) return `${hours}h ${remMinutes}m`;
    return `${remMinutes}m`;
  }, []);

  const updateGapJumpTargets = useCallback(() => {
    if (!timeMapping || events.length < 2 || !reactFlowInstance || !flowWrapperRef.current) {
      setGapJumpTargets({});
      return;
    }

    // Build sorted event timeline (by time)
    const points = events
      .map(e => ({ id: e.event_id, t: new Date(e.timestamp).getTime() }))
      .filter(p => Number.isFinite(p.t))
      .sort((a, b) => a.t - b.t);

    if (points.length < 2) {
      setGapJumpTargets({});
      return;
    }

    // Viewport center x (world coords)
    const viewport = reactFlowInstance.getViewport();
    const zoom = viewport.zoom || 1;
    const containerWidth = flowWrapperRef.current.offsetWidth || window.innerWidth;
    const visibleLeftX = -viewport.x / zoom;
    const visibleRightX = (containerWidth - viewport.x) / zoom;
    const centerX = (visibleLeftX + visibleRightX) / 2;

    // Convert x -> time using the timeMapping (reverse interpolation)
    const timeSlots = Array.from(timeMapping.timeToX.entries()).sort((a, b) => a[1] - b[1]); // (timeMs, x)
    const xToTimeMs = (x: number): number => {
      if (timeSlots.length === 0) return Date.now();
      if (timeSlots.length === 1) return timeSlots[0][0];
      if (x <= timeSlots[0][1]) return timeMapping.startTimeMs;
      if (x >= timeSlots[timeSlots.length - 1][1]) return timeMapping.endTimeMs;
      for (let i = 0; i < timeSlots.length - 1; i++) {
        const [t1, x1] = timeSlots[i];
        const [t2, x2] = timeSlots[i + 1];
        if (x >= x1 && x <= x2) {
          const frac = (x - x1) / (x2 - x1 || 1);
          return Math.round(t1 + frac * (t2 - t1));
        }
      }
      return Date.now();
    };

    const centerTimeMs = xToTimeMs(centerX);

    // Find adjacent events around centerTimeMs
    let lo = 0;
    let hi = points.length - 1;
    while (lo <= hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (points[mid].t < centerTimeMs) lo = mid + 1;
      else hi = mid - 1;
    }
    const next = points[Math.min(lo, points.length - 1)];
    const prev = points[Math.max(lo - 1, 0)];

    // Only show jump buttons if the viewport center is inside a "big gap"
    const GAP_THRESHOLD_MS = 60 * 60 * 1000; // 1 hour
    if (!prev || !next || prev.id === next.id) {
      setGapJumpTargets({});
      return;
    }

    const inGap = prev.t < centerTimeMs && centerTimeMs < next.t;
    const gapMs = next.t - prev.t;
    if (!inGap || gapMs < GAP_THRESHOLD_MS) {
      setGapJumpTargets({});
      return;
    }

    const prevDistance = centerTimeMs - prev.t;
    const nextDistance = next.t - centerTimeMs;

    const formatTargetTime = (ms: number): string => {
      const d = new Date(ms);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    };

    // Only show a direction if it's meaningfully far from the current viewport time
    const MIN_SHOW_MS = Math.min(GAP_THRESHOLD_MS / 2, 20 * 60 * 1000); // 20m or half threshold
    setGapJumpTargets({
      gapLabel: formatGap(gapMs),
      gapFromMs: prev.t,
      gapToMs: next.t,
      prev: prevDistance >= MIN_SHOW_MS ? { id: prev.id, label: `Jump to ${formatTargetTime(prev.t)} (-${formatGap(prevDistance)})` } : undefined,
      next: nextDistance >= MIN_SHOW_MS ? { id: next.id, label: `Jump to ${formatTargetTime(next.t)} (+${formatGap(nextDistance)})` } : undefined,
    });
  }, [timeMapping, events, reactFlowInstance, formatGap]);

  const schedulePrefetchCheck = useCallback(() => {
    if (realtime) return;
    if (prefetchCheckTimerRef.current) {
      window.clearTimeout(prefetchCheckTimerRef.current);
    }
    prefetchCheckTimerRef.current = window.setTimeout(() => {
      maybePrefetchChunks();
      updateGapJumpTargets();
    }, 200);
  }, [realtime, maybePrefetchChunks, updateGapJumpTargets]);
  
  /**
   * Handle viewport move - detect user panning to pause auto-scroll
   * Note: This fires frequently during both user drag and auto-scroll
   */
  const handleMove = useCallback(() => {
    // Only consider this a user interaction if they're actively dragging
    // The auto-scroll doesn't set isDragging, so this filters those out
    schedulePrefetchCheck();
  }, [schedulePrefetchCheck]);
  
  /**
   * Handle move start - user started dragging/panning
   */
  const handleMoveStart = useCallback(() => {
    isDraggingRef.current = true;
    userInteractedRef.current = true;
  }, []);
  
  /**
   * Handle move end - user finished dragging
   * This is when we switch to historical mode if they were dragging in live mode
   */
  const handleMoveEnd = useCallback(() => {
    if (isDraggingRef.current && realtime && isAutoScrolling) {
      // User manually panned/dragged while live is running - pause (don't force mode flip)
      pauseAutoScroll();
    }
    isDraggingRef.current = false;
    // In historical mode, approaching an edge should trigger chunk fetch
    if (!realtime) {
      maybePrefetchChunks();
      updateGapJumpTargets();
      // Soft clamp after user finishes interacting so they don't get "lost" in empty space
      clampViewportToDesiredExtent('moveEnd');
    }
  }, [realtime, isAutoScrolling, pauseAutoScroll, maybePrefetchChunks, updateGapJumpTargets, clampViewportToDesiredExtent]);

  /**
   * Handle node click - open event details modal
   */
  const openEventDetails = useCallback(
    (eventId: string, nodeData: TimelineNodeData) => {
      const nodeIndex = sortedNodeIds.indexOf(eventId);
      if (nodeIndex >= 0) {
        setFocusedNodeIndex(nodeIndex);
      }
      const event = events.find((ev) => ev.event_id === eventId);
      if (event) {
        setSelectedEventData(event);
        setSelectedEventId(event.event_id);
      }
      if (onEventClick) {
        onEventClick(eventId, nodeData);
      }
    },
    [events, onEventClick, sortedNodeIds]
  );

  const handleNodeClick = useCallback(
    (e: React.MouseEvent, node: Node<TimelineNodeData>) => {
      e.stopPropagation();
      openEventDetails(node.id, node.data);
    },
    [openEventDetails]
  );
  
  /**
   * Get minimap node color based on category and status
   * Errors are always shown in red regardless of category
   */
  const getMinimapColor = (node: Node): string => {
    const data = node.data as TimelineNodeData;
    const status = data?.status?.toLowerCase?.() || '';
    
    // Errors and failures always show red
    if (status === 'failed' || status === 'error') {
      return STATUS_COLORS.failed;
    }
    // Warnings show orange
    if (status === 'skipped' || status === 'warning') {
      return STATUS_COLORS.warning;
    }
    // Otherwise use category color
    return CATEGORY_COLORS[data?.category] || '#757575';
  };

  return (
    <Box 
      ref={containerRef}
      sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}
      tabIndex={0} // Make focusable for keyboard navigation
    >
      {/* Filters */}
      <TimelineFilters
        categories={categories}
        onCategoriesChange={setCategories}
        startTime={startTime}
        endTime={endTime}
        onStartTimeChange={setStartTime}
        onEndTimeChange={setEndTime}
        agents={agents}
        selectedAgentIds={selectedAgentIds}
        onAgentsChange={setSelectedAgentIds}
        showChildren={showChildren}
        onShowChildrenChange={setShowChildren}
        spacing={spacing}
        onSpacingChange={setSpacing}
        onRefresh={refreshTimeline}
        isLoading={loading || loadingOlder || loadingNewer}
      />
      
      {/* Status bar with search */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 1,
          py: 0.5,
          bgcolor: 'background.default',
          borderBottom: '1px solid',
          borderColor: 'divider',
          flexWrap: 'wrap',
        }}
      >
        {/* Search input */}
        <TextField
          size="small"
          placeholder="Search events..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          sx={{ 
            minWidth: 180,
            maxWidth: 250,
            '& .MuiOutlinedInput-root': {
              height: 28,
              fontSize: '0.75rem',
            },
          }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon sx={{ fontSize: 16, color: 'text.secondary' }} />
              </InputAdornment>
            ),
            endAdornment: searchQuery ? (
              <InputAdornment position="end">
                <IconButton 
                  size="small" 
                  onClick={() => setSearchQuery('')}
                  sx={{ p: 0.25 }}
                >
                  <ClearIcon sx={{ fontSize: 14 }} />
                </IconButton>
              </InputAdornment>
            ) : null,
          }}
        />
        
        <Typography variant="caption" color="text.secondary">
          {searchQuery ? `${filteredNodes.length} of ${events.length} events` : `${events.length} events in view`}
        </Typography>

        {/* Window status (historical chunking) */}
        {!realtime && (
          <>
            {hasOlder && (
              <GameChip
                label={loadingOlder ? 'Loading older…' : 'More older'}
                size="small"
                variant="outlined"
                color={loadingOlder ? 'info' : 'default'}
                onClick={loadingOlder ? undefined : () => loadOlderChunk('manual')}
                sx={{ height: 20, fontSize: '0.65rem' }}
              />
            )}
            {hasNewer && (
              <GameChip
                label={loadingNewer ? 'Loading newer…' : 'More newer'}
                size="small"
                variant="outlined"
                color={loadingNewer ? 'info' : 'default'}
                onClick={loadingNewer ? undefined : () => loadNewerChunk('manual')}
                sx={{ height: 20, fontSize: '0.65rem' }}
              />
            )}
          </>
        )}
        
        {realtime && (
          <>
            <GameChip
              label={wsConnected ? 'Stream' : 'Connecting…'}
              size="small"
              color={wsConnected ? 'success' : 'default'}
              sx={{ height: 20, fontSize: '0.65rem' }}
            />
            {isAutoScrolling && (
              <GameChip
                label="Auto-scrolling"
                size="small"
                color="info"
                variant="outlined"
                sx={{ height: 18, fontSize: '0.6rem' }}
              />
            )}
            {!isAutoScrolling && wsConnected && (
              <GameChip
                label="Paused - click to resume"
                size="small"
                color="warning"
                variant="outlined"
                onClick={resumeLive}
                sx={{ height: 18, fontSize: '0.6rem', cursor: 'pointer' }}
              />
            )}
          </>
        )}
        
        {/* Keyboard navigation hint */}
        <GameTooltip title="Use arrow keys to navigate, Enter to view details, Escape to clear">
          <GameChip
            label="← → Navigate"
            size="small"
            variant="outlined"
            sx={{ height: 18, fontSize: '0.6rem', ml: 'auto' }}
          />
        </GameTooltip>
        
        {(loading || loadingOlder || loadingNewer) && <CircularProgress size={14} />}
      </Box>

      {/* Non-blocking processing indicator (fetching + heavy layout work) */}
      {(loading || loadingOlder || loadingNewer || isProcessingLayout) && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            px: 1.5,
            py: 0.5,
            bgcolor: 'var(--game-warning-glow)',
            borderBottom: '1px solid var(--game-warning)',
          }}
        >
          <Typography variant="caption" sx={{ fontWeight: 700, color: 'text.primary' }}>
            Processing timeline events (performance may be reduced)
          </Typography>
          <Box sx={{ flex: 1, minWidth: 120 }}>
            <LinearProgress
              color="warning"
              variant="indeterminate"
              sx={{ height: 6, borderRadius: 999 }}
            />
          </Box>
        </Box>
      )}
      
      {/* Error display */}
      {error && (
        <Alert severity="error" sx={{ m: 1 }}>
          {error}
        </Alert>
      )}
      {realtime && wsError && (
        <Alert
          severity="warning"
          sx={{ m: 1 }}
          action={
            <IconButton color="inherit" size="small" onClick={handleWsManualReconnect}>
              Reconnect
            </IconButton>
          }
        >
          {wsError}
        </Alert>
      )}
      
      {/* ReactFlow + optional live feed (list = readable; graph = spatial / structural) */}
      <Box
        sx={{
          flex: 1,
          minHeight: 0,
          display: 'flex',
          flexDirection: { xs: 'column', md: 'row' },
          alignItems: 'stretch',
        }}
      >
        <Box
          sx={{
            order: { xs: 2, md: 1 },
            flex: 1,
            minWidth: 0,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          <Box
            ref={flowWrapperRef}
            sx={{ flex: 1, position: 'relative', pb: `${TIME_AXIS_HEIGHT_PX}px` }}
          >
        {/* Loading Overlay (initial load only; non-blocking for incremental chunk loads) */}
        {loading && events.length === 0 && (
          <Box
            sx={{
              position: 'absolute',
              top: 0,
              left: 0,
              right: 0,
              bottom: TIME_AXIS_HEIGHT_PX, // Above time axis
              bgcolor: alpha(theme.palette.background.default, 0.85),
              zIndex: 100,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              backdropFilter: 'blur(4px)',
            }}
          >
            <CircularProgress size={48} thickness={4} />
            <Typography 
              variant="body2" 
              color="text.secondary" 
              sx={{ mt: 2, fontWeight: 500 }}
            >
              Loading timeline events...
            </Typography>
          </Box>
        )}
        
        <ReactFlow
          nodes={filteredNodes}
          edges={filteredEdges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={handleNodeClick}
          onMoveStart={handleMoveStart}
          onMove={handleMove}
          onMoveEnd={handleMoveEnd}
          nodeTypes={nodeTypes}
          fitView={false}  // Don't auto-fit, we position manually to show newest events
          minZoom={realtime ? LIVE_ZOOM_MIN : 0.05}
          maxZoom={realtime ? LIVE_ZOOM_MAX : 2}
          defaultViewport={{ x: 0, y: 0, zoom: 1.0 }}  // Neutral start, we position via setViewport
          nodeOrigin={[0, 0]}  // Center nodes at their position
          translateExtent={translateExtent}
          proOptions={{ hideAttribution: true }}
        >
          <Background variant={BackgroundVariant.Dots} gap={16} size={1} />
          <Controls showInteractive={false} />
          <MiniMap
            nodeColor={getMinimapColor}
            maskColor="rgba(0, 0, 0, 0.1)"
            pannable={true}
            zoomable={true}
            style={{
              backgroundColor: 'var(--game-surface-medium)',
              border: '2px solid var(--game-border-medium)',
              borderRadius: 8,
              boxShadow: '0 4px 12px rgba(0, 0, 0, 0.4)',
            }}
          />
          
          {/* Empty state */}
          {!loading && filteredNodes.length === 0 && (
            <Panel position="top-center">
              <Box
                sx={{
                  p: 3,
                  bgcolor: 'background.paper',
                  borderRadius: 2,
                  boxShadow: 1,
                  textAlign: 'center',
                }}
              >
                <Typography variant="body1" color="text.secondary">
                  {searchQuery ? 'No matching events found' : 'No timeline events found'}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {searchQuery 
                    ? `No events match "${searchQuery}". Try a different search term.`
                    : 'Try adjusting your filters or time range'
                  }
                </Typography>
              </Box>
            </Panel>
          )}
        </ReactFlow>
        
        {/* Time Axis - fixed at bottom */}
        {events.length > 0 && timeMapping && (
          <TimeAxis
            startTime={timeRange.start}
            endTime={timeRange.end}
            pixelsPerHour={layoutConfig.pixelsPerHour}
            minSpacing={layoutConfig.minSpacing}
            timeMapping={timeMapping}
            gapIndicator={
              gapJumpTargets.gapFromMs && gapJumpTargets.gapToMs && gapJumpTargets.gapLabel
                ? { fromMs: gapJumpTargets.gapFromMs, toMs: gapJumpTargets.gapToMs, label: gapJumpTargets.gapLabel }
                : undefined
            }
          />
        )}

        {/* Big gap jump controls (preserve real time; make empty spans navigable) */}
        {!realtime && (gapJumpTargets.prev || gapJumpTargets.next) && (
          <>
            {gapJumpTargets.prev && (
              <Box
                sx={{
                  position: 'absolute',
                  left: 64,
                  top: '50%',
                  transform: 'translateY(-50%)',
                  zIndex: 30,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1,
                  bgcolor: alpha(theme.palette.background.paper, 0.92),
                  borderRadius: 2,
                  px: 1,
                  py: 0.5,
                  boxShadow: 2,
                  border: `1px solid ${alpha(theme.palette.divider, 0.6)}`,
                  backdropFilter: 'blur(6px)',
                }}
              >
                <GameTooltip title="Jump to previous event across this gap" placement="right">
                  <IconButton
                    size="small"
                    onClick={() => navigateToNode(gapJumpTargets.prev!.id, false)}
                    sx={{ bgcolor: 'background.default' }}
                  >
                    <SkipPreviousIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
                <Typography variant="caption" sx={{ fontSize: '0.7rem', fontWeight: 600 }}>
                  {gapJumpTargets.prev.label}
                </Typography>
              </Box>
            )}
            {gapJumpTargets.next && (
              <Box
                sx={{
                  position: 'absolute',
                  right: 64,
                  top: '50%',
                  transform: 'translateY(-50%)',
                  zIndex: 30,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1,
                  bgcolor: alpha(theme.palette.background.paper, 0.92),
                  borderRadius: 2,
                  px: 1,
                  py: 0.5,
                  boxShadow: 2,
                  border: `1px solid ${alpha(theme.palette.divider, 0.6)}`,
                  backdropFilter: 'blur(6px)',
                }}
              >
                <Typography variant="caption" sx={{ fontSize: '0.7rem', fontWeight: 600 }}>
                  {gapJumpTargets.next.label}
                </Typography>
                <GameTooltip title="Jump to next event across this gap" placement="left">
                  <IconButton
                    size="small"
                    onClick={() => navigateToNode(gapJumpTargets.next!.id, false)}
                    sx={{ bgcolor: 'background.default' }}
                  >
                    <SkipNextIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
              </Box>
            )}
          </>
        )}
        
        {/* Navigation Controls - Left side (Older/Past) */}
        {hasOlder && !realtime && (
          <Box
            sx={{
              position: 'absolute',
              left: 8,
              top: '50%',
              transform: 'translateY(-50%)',
              display: 'flex',
              flexDirection: 'column',
              gap: 0.5,
              zIndex: 20,
              bgcolor: alpha(theme.palette.background.paper, 0.9),
              borderRadius: 2,
              p: 0.5,
              boxShadow: 2,
              backdropFilter: 'blur(4px)',
            }}
          >
            <GameTooltip title="Load older events" placement="right">
              <span>
                <IconButton 
                  onClick={() => loadOlderChunk('manual')}
                  disabled={!hasOlder || loading || loadingOlder}
                  size="medium"
                  sx={{ 
                    bgcolor: hasOlder ? 'primary.main' : 'background.default',
                    color: hasOlder ? 'primary.contrastText' : 'text.disabled',
                    '&:hover': { 
                      bgcolor: hasOlder ? 'primary.dark' : 'action.hover' 
                    },
                  }}
                >
                  <ChevronLeftIcon />
                </IconButton>
              </span>
            </GameTooltip>
            <Typography 
              variant="caption" 
              sx={{ 
                textAlign: 'center', 
                fontSize: '0.6rem',
                color: 'text.secondary',
              }}
            >
              {loadingOlder ? 'Loading…' : 'Older'}
            </Typography>
          </Box>
        )}
        
        {/* Navigation Controls - Right side (Newer/Recent) */}
        {hasNewer && !realtime && (
          <Box
            sx={{
              position: 'absolute',
              right: 8,
              top: '50%',
              transform: 'translateY(-50%)',
              display: 'flex',
              flexDirection: 'column',
              gap: 0.5,
              zIndex: 20,
              bgcolor: alpha(theme.palette.background.paper, 0.9),
              borderRadius: 2,
              p: 0.5,
              boxShadow: 2,
              backdropFilter: 'blur(4px)',
            }}
          >
            <Typography 
              variant="caption" 
              sx={{ 
                textAlign: 'center', 
                fontSize: '0.6rem',
                color: 'text.secondary',
              }}
            >
              {loadingNewer ? 'Loading…' : 'Newer'}
            </Typography>
            <GameTooltip title="Load newer events" placement="left">
              <span>
                <IconButton 
                  onClick={() => loadNewerChunk('manual')}
                  disabled={!hasNewer || loading || loadingNewer}
                  size="medium"
                  sx={{ 
                    bgcolor: hasNewer ? 'primary.main' : 'background.default',
                    color: hasNewer ? 'primary.contrastText' : 'text.disabled',
                    '&:hover': { 
                      bgcolor: hasNewer ? 'primary.dark' : 'action.hover' 
                    },
                  }}
                >
                  <ChevronRightIcon />
                </IconButton>
              </span>
            </GameTooltip>
          </Box>
        )}
          </Box>
        </Box>
        {realtime && (
          <Box
            sx={{
              order: { xs: 1, md: 2 },
              flexShrink: 0,
              display: 'flex',
              flexDirection: 'column',
              minHeight: 0,
              maxHeight: { xs: 'none', md: '100%' },
            }}
          >
            <TimelineLiveFeedPanel
              nodes={filteredNodes}
              categoryColors={CATEGORY_COLORS}
              onSelect={(id, data) => openEventDetails(id, data)}
            />
          </Box>
        )}
      </Box>

      {/* Event Details Modal */}
      <TimelineEventDetailsModal
        open={selectedEventId !== null}
        onClose={() => {
          setSelectedEventId(null);
          setSelectedEventData(null);
        }}
        eventId={selectedEventId}
        eventData={selectedEventData}
      />
    </Box>
  );
};

/**
 * Wrapped with ReactFlowProvider for external use
 */
export const TimelineCanvas: React.FC<TimelineCanvasProps> = (props) => {
  return (
    <ReactFlowProvider>
      <TimelineCanvasInner {...props} />
    </ReactFlowProvider>
  );
};

export default TimelineCanvas;

