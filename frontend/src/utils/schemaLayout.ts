import dagre from 'dagre'
import type { Edge, Node } from 'reactflow'
import type { Relationship, RelationshipPublic, SchemaTableNodeData, TablePublicSummary, TableStats, TableSummary } from '../types/schema'
/**
 * Schema Layout Utility
 *
 * Provides multiple layout algorithms for graph visualization:
 * - Dagre: Hierarchical/grid layout
 * - Tiered: System tables at top, ecosystem below
 * - Radial: Organic "root system" layout branching from center
 * - Force: Physics-based force-directed layout
 *
 * These layouts are reusable across any React Flow graph visualization.
 */



// Layout configuration
const NODE_WIDTH = 260;
const NODE_HEIGHT_BASE = 120;
const NODE_HEIGHT_EXPANDED = 280;
const HORIZONTAL_SPACING = 80;
const VERTICAL_SPACING = 100;

// Golden angle in radians (≈137.5°) - creates organic spiral patterns like sunflower seeds
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

// Layout type enum for toggling
export type LayoutType = 'dagre' | 'tiered' | 'radial' | 'force';

interface LayoutOptions {
  direction?: 'TB' | 'LR' | 'BT' | 'RL';
  nodeWidth?: number;
  nodeHeight?: number;
  rankSeparation?: number;
  nodeSeparation?: number;
}

/**
 * Calculate the height of a node based on expansion state and column count
 */
export function calculateNodeHeight(
  table: TableSummary | TablePublicSummary,
  isExpanded: boolean
): number {
  if (!isExpanded) {
    return NODE_HEIGHT_BASE;
  }

  // Base height + columns (capped)
  const columnCount = 'columns' in table && table.columns
    ? Math.min(table.columns.length, 10)
    : Math.min(table.column_count, 10);

  return NODE_HEIGHT_BASE + columnCount * 18;
}

/**
 * Create React Flow nodes from table data
 */
export function createSchemaNodes(
  tables: (TableSummary | TablePublicSummary)[],
  stats?: Record<string, TableStats>,
  expandedTables: Set<string> = new Set(),
  highlightedTable: string | null = null
): Node<SchemaTableNodeData>[] {
  return tables.map((table) => {
    const isExpanded = expandedTables.has(table.name);
    const tableStats = stats?.[table.name];

    // Create full TableSummary if we have a public summary
    const fullTable: TableSummary = 'columns' in table
      ? table
      : {
          ...table,
          primary_key: [],
          key_columns: [],
          columns: undefined,
          indexes: undefined,
        };

    return {
      id: table.name,
      type: 'schemaTable',
      position: { x: 0, y: 0 }, // Will be set by layout
      data: {
        table: fullTable,
        stats: tableStats,
        isExpanded,
        isHighlighted: table.name === highlightedTable,
      },
      width: NODE_WIDTH,
      height: calculateNodeHeight(table, isExpanded),
    };
  });
}

/**
 * Create React Flow edges from relationships
 */
export function createSchemaEdges(
  relationships: (Relationship | RelationshipPublic)[]
): Edge[] {
  return relationships.map((rel) => ({
    id: rel.id,
    source: rel.source_table,
    target: rel.target_table,
    type: 'smoothstep',
    animated: false,
    markerEnd: {
      type: 'arrowclosed' as const,
      width: 16,
      height: 16,
    },
    style: {
      stroke: '#9c27b0',
      strokeWidth: 2,
    },
    label: 'source_column' in rel ? rel.source_column : undefined,
    labelStyle: {
      fontSize: '0.65rem',
      fontFamily: 'monospace',
      fill: '#9c27b0',
    },
    labelBgStyle: {
      fill: 'white',
      fillOpacity: 0.9,
    },
  }));
}

/**
 * Apply Dagre layout to nodes and edges
 */
export function applyDagreLayout(
  nodes: Node<SchemaTableNodeData>[],
  edges: Edge[],
  options: LayoutOptions = {}
): { nodes: Node<SchemaTableNodeData>[]; edges: Edge[] } {
  const {
    direction = 'TB',
    nodeWidth = NODE_WIDTH,
    rankSeparation = VERTICAL_SPACING,
    nodeSeparation = HORIZONTAL_SPACING,
  } = options;

  const dagreGraph = new dagre.graphlib.Graph();
  dagreGraph.setDefaultEdgeLabel(() => ({}));

  // Configure graph
  dagreGraph.setGraph({
    rankdir: direction,
    ranksep: rankSeparation,
    nodesep: nodeSeparation,
    marginx: 50,
    marginy: 50,
  });

  // Add nodes to Dagre graph
  // Separate system and ecosystem tables for tiered layout
  const systemNodes = nodes.filter(n => n.data.table.category === 'system');
  const ecosystemNodes = nodes.filter(n => n.data.table.category === 'ecosystem');

  // Add all nodes
  nodes.forEach((node) => {
    dagreGraph.setNode(node.id, {
      width: node.width || nodeWidth,
      height: node.height || NODE_HEIGHT_BASE,
    });
  });

  // Add edges
  edges.forEach((edge) => {
    dagreGraph.setEdge(edge.source, edge.target);
  });

  // Run layout
  dagre.layout(dagreGraph);

  // Apply positions to nodes
  const layoutedNodes = nodes.map((node) => {
    const nodeWithPosition = dagreGraph.node(node.id);

    return {
      ...node,
      position: {
        x: nodeWithPosition.x - (node.width || nodeWidth) / 2,
        y: nodeWithPosition.y - (node.height || NODE_HEIGHT_BASE) / 2,
      },
    };
  });

  return { nodes: layoutedNodes, edges };
}

/**
 * Apply tiered layout with system tables at top
 */
export function applyTieredLayout(
  nodes: Node<SchemaTableNodeData>[],
  edges: Edge[],
  options: LayoutOptions = {}
): { nodes: Node<SchemaTableNodeData>[]; edges: Edge[] } {
  const {
    nodeWidth = NODE_WIDTH,
    rankSeparation = VERTICAL_SPACING * 1.5,
    nodeSeparation = HORIZONTAL_SPACING,
  } = options;

  // Separate by category
  const systemNodes = nodes.filter(n => n.data.table.category === 'system');
  const ecosystemNodes = nodes.filter(n => n.data.table.category === 'ecosystem');

  // Calculate connection counts for sorting
  const connectionCounts = new Map<string, number>();
  edges.forEach((edge) => {
    connectionCounts.set(edge.source, (connectionCounts.get(edge.source) || 0) + 1);
    connectionCounts.set(edge.target, (connectionCounts.get(edge.target) || 0) + 1);
  });

  // Sort by connection count (most connected first)
  const sortByConnections = (a: Node, b: Node) => {
    const countA = connectionCounts.get(a.id) || 0;
    const countB = connectionCounts.get(b.id) || 0;
    return countB - countA;
  };

  systemNodes.sort(sortByConnections);
  ecosystemNodes.sort(sortByConnections);

  // Layout system tables in first row
  let currentX = 0;
  const systemY = 0;
  const systemLayouted = systemNodes.map((node, index) => {
    const x = currentX;
    currentX += (node.width || nodeWidth) + nodeSeparation;
    return {
      ...node,
      position: { x, y: systemY },
    };
  });

  // Layout ecosystem tables in rows below
  const ecosystemStartY = systemY + NODE_HEIGHT_BASE + rankSeparation;
  const maxNodesPerRow = Math.max(4, Math.ceil(Math.sqrt(ecosystemNodes.length)));
  currentX = 0;
  let currentRow = 0;

  const ecosystemLayouted = ecosystemNodes.map((node, index) => {
    if (index > 0 && index % maxNodesPerRow === 0) {
      currentRow++;
      currentX = 0;
    }

    const x = currentX;
    const y = ecosystemStartY + currentRow * (NODE_HEIGHT_BASE + rankSeparation);
    currentX += (node.width || nodeWidth) + nodeSeparation;

    return {
      ...node,
      position: { x, y },
    };
  });

  return {
    nodes: [...systemLayouted, ...ecosystemLayouted],
    edges,
  };
}

/**
 * Filter tables based on filter state
 */
export function filterTables<T extends { category: string; name: string }>(
  tables: T[],
  showSystem: boolean,
  showEcosystem: boolean,
  searchQuery: string
): T[] {
  return tables.filter((table) => {
    // Category filter
    if (table.category === 'system' && !showSystem) return false;
    if (table.category === 'ecosystem' && !showEcosystem) return false;

    // Search filter
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      return table.name.toLowerCase().includes(query);
    }

    return true;
  });
}

/**
 * Filter edges to only include visible tables
 */
export function filterEdges(
  edges: Edge[],
  visibleTableNames: Set<string>
): Edge[] {
  return edges.filter(
    (edge) => visibleTableNames.has(edge.source) && visibleTableNames.has(edge.target)
  );
}

/**
 * Center the view on a specific node
 */
export function getCenterPosition(
  node: Node,
  viewportWidth: number,
  viewportHeight: number
): { x: number; y: number; zoom: number } {
  return {
    x: viewportWidth / 2 - (node.position.x + (node.width || NODE_WIDTH) / 2),
    y: viewportHeight / 2 - (node.position.y + (node.height || NODE_HEIGHT_BASE) / 2),
    zoom: 1,
  };
}

/**
 * Calculate BFS depth from a root node
 */
function calculateDepths(
  nodeIds: string[],
  edges: Edge[],
  rootId: string
): Map<string, number> {
  const depths = new Map<string, number>();
  const adjacency = new Map<string, Set<string>>();

  // Build adjacency list (undirected)
  nodeIds.forEach(id => adjacency.set(id, new Set()));
  edges.forEach(edge => {
    adjacency.get(edge.source)?.add(edge.target);
    adjacency.get(edge.target)?.add(edge.source);
  });

  // BFS from root
  const queue: { id: string; depth: number }[] = [{ id: rootId, depth: 0 }];
  depths.set(rootId, 0);

  while (queue.length > 0) {
    const { id, depth } = queue.shift()!;
    const neighbors = adjacency.get(id) || new Set();

    neighbors.forEach(neighbor => {
      if (!depths.has(neighbor)) {
        depths.set(neighbor, depth + 1);
        queue.push({ id: neighbor, depth: depth + 1 });
      }
    });
  }

  // Handle disconnected nodes - give them max depth + 1
  const maxDepth = Math.max(...Array.from(depths.values()), 0);
  nodeIds.forEach(id => {
    if (!depths.has(id)) {
      depths.set(id, maxDepth + 1);
    }
  });

  return depths;
}

/**
 * Apply radial "root system" layout
 *
 * Creates an organic, branching layout like viewing a root system from above.
 * Uses golden angle distribution for natural-looking spiral patterns.
 * Most connected node sits at center, others radiate outward by relationship depth.
 */
export function applyRadialLayout(
  nodes: Node<SchemaTableNodeData>[],
  edges: Edge[],
  options: LayoutOptions = {}
): { nodes: Node<SchemaTableNodeData>[]; edges: Edge[] } {
  const {
    nodeWidth = NODE_WIDTH,
  } = options;

  if (nodes.length === 0) {
    return { nodes, edges };
  }

  // Calculate connection counts to find the "root" (most connected node)
  const connectionCounts = new Map<string, number>();
  nodes.forEach(node => connectionCounts.set(node.id, 0));
  edges.forEach(edge => {
    connectionCounts.set(edge.source, (connectionCounts.get(edge.source) || 0) + 1);
    connectionCounts.set(edge.target, (connectionCounts.get(edge.target) || 0) + 1);
  });

  // Find the root node (most connected)
  let rootId = nodes[0].id;
  let maxConnections = 0;
  connectionCounts.forEach((count, id) => {
    if (count > maxConnections) {
      maxConnections = count;
      rootId = id;
    }
  });

  // Calculate depth from root for each node
  const depths = calculateDepths(
    nodes.map(n => n.id),
    edges,
    rootId
  );

  // Group nodes by depth
  const nodesByDepth = new Map<number, Node<SchemaTableNodeData>[]>();
  nodes.forEach(node => {
    const depth = depths.get(node.id) || 0;
    if (!nodesByDepth.has(depth)) {
      nodesByDepth.set(depth, []);
    }
    nodesByDepth.get(depth)!.push(node);
  });

  // Calculate layout parameters - generous spacing to prevent overlap
  const maxDepth = Math.max(...Array.from(depths.values()));

  // Base radius needs to accommodate nodes at depth 1 without overlapping center
  // Calculate based on how many nodes are at depth 1
  const nodesAtDepth1 = nodesByDepth.get(1)?.length || 1;
  const circumferenceNeeded1 = nodesAtDepth1 * (nodeWidth + HORIZONTAL_SPACING);
  const minRadius1 = circumferenceNeeded1 / (2 * Math.PI);
  const baseRadius = Math.max(nodeWidth * 2.5, minRadius1 + nodeWidth); // Generous first ring

  // Radius increment should grow to accommodate more nodes at outer rings
  const radiusIncrement = nodeWidth * 2; // Good spacing between rings

  // Position nodes in concentric rings using golden angle
  const layoutedNodes = nodes.map(node => {
    const depth = depths.get(node.id) || 0;
    const nodesAtDepth = nodesByDepth.get(depth) || [];
    const indexAtDepth = nodesAtDepth.indexOf(node);
    const countAtDepth = nodesAtDepth.length;

    let x: number, y: number;

    if (depth === 0) {
      // Root node at center
      x = 0;
      y = 0;
    } else {
      // Calculate radius for this ring - grows with depth
      // Also factor in how many nodes are at this depth to ensure they fit
      const circumferenceNeeded = countAtDepth * (nodeWidth + HORIZONTAL_SPACING * 0.5);
      const minRadiusForCount = circumferenceNeeded / (2 * Math.PI);
      const depthRadius = baseRadius + (depth - 1) * radiusIncrement;
      const radius = Math.max(depthRadius, minRadiusForCount + nodeWidth * 0.5);

      // For small counts, distribute evenly around the circle
      // For larger counts, use golden angle for organic feel
      let angle: number;
      if (countAtDepth <= 8) {
        // Even distribution with offset per depth for visual interest
        const depthOffset = depth * 0.4;
        angle = (indexAtDepth / countAtDepth) * 2 * Math.PI + depthOffset;
      } else {
        // Golden angle distribution for larger rings
        const depthOffset = depth * 0.3;
        angle = indexAtDepth * GOLDEN_ANGLE + depthOffset;
      }

      // Add subtle deterministic variation for organic feel
      const jitter = hashStringToNumber(node.id);
      const radiusJitter = 1 + (jitter - 0.5) * 0.15; // ±7.5% radius variation
      const angleJitter = (jitter - 0.5) * 0.1; // Small angle variation

      x = Math.cos(angle + angleJitter) * radius * radiusJitter;
      y = Math.sin(angle + angleJitter) * radius * radiusJitter;
    }

    // Offset so node center is at calculated position
    return {
      ...node,
      position: {
        x: x - (node.width || nodeWidth) / 2,
        y: y - (node.height || NODE_HEIGHT_BASE) / 2,
      },
    };
  });

  return { nodes: layoutedNodes, edges };
}

/**
 * Simple deterministic hash for adding organic variation
 */
function hashStringToNumber(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    const char = str.charCodeAt(i);
    hash = ((hash << 5) - hash) + char;
    hash = hash & hash; // Convert to 32-bit integer
  }
  return Math.abs(hash % 1000) / 1000; // Normalize to 0-1
}

/**
 * Apply force-directed layout using simple spring physics
 *
 * Creates organic layouts through simulated physics:
 * - Nodes repel each other (like charged particles)
 * - Edges act as springs pulling connected nodes together
 * - Simulation runs until stable
 */
export function applyForceLayout(
  nodes: Node<SchemaTableNodeData>[],
  edges: Edge[],
  options: LayoutOptions & { iterations?: number; centerStrength?: number } = {}
): { nodes: Node<SchemaTableNodeData>[]; edges: Edge[] } {
  const {
    nodeWidth = NODE_WIDTH,
    iterations = 100,
    centerStrength = 0.01,
  } = options;

  if (nodes.length === 0) {
    return { nodes, edges };
  }

  // Initialize positions randomly in a circle
  const positions = new Map<string, { x: number; y: number }>();
  const velocities = new Map<string, { x: number; y: number }>();
  const initialRadius = Math.sqrt(nodes.length) * nodeWidth;

  nodes.forEach((node, i) => {
    const angle = (i / nodes.length) * 2 * Math.PI;
    const r = initialRadius * (0.5 + hashStringToNumber(node.id) * 0.5);
    positions.set(node.id, {
      x: Math.cos(angle) * r,
      y: Math.sin(angle) * r,
    });
    velocities.set(node.id, { x: 0, y: 0 });
  });

  // Build adjacency for spring forces
  const connected = new Set<string>();
  edges.forEach(e => connected.add(`${e.source}-${e.target}`));

  // Simulation parameters
  const repulsionStrength = nodeWidth * nodeWidth * 50;
  const springStrength = 0.05;
  const damping = 0.8;
  const minDistance = nodeWidth * 0.5;

  // Run simulation
  for (let iter = 0; iter < iterations; iter++) {
    const temperature = 1 - iter / iterations; // Cooling schedule

    // Calculate forces
    nodes.forEach(node1 => {
      const pos1 = positions.get(node1.id)!;
      const vel1 = velocities.get(node1.id)!;
      let fx = 0, fy = 0;

      // Repulsion from all other nodes
      nodes.forEach(node2 => {
        if (node1.id === node2.id) return;
        const pos2 = positions.get(node2.id)!;
        const dx = pos1.x - pos2.x;
        const dy = pos1.y - pos2.y;
        const dist = Math.max(Math.sqrt(dx * dx + dy * dy), minDistance);
        const force = repulsionStrength / (dist * dist);
        fx += (dx / dist) * force;
        fy += (dy / dist) * force;
      });

      // Spring attraction for connected nodes
      edges.forEach(edge => {
        let otherId: string | null = null;
        if (edge.source === node1.id) otherId = edge.target;
        else if (edge.target === node1.id) otherId = edge.source;
        if (!otherId) return;

        const pos2 = positions.get(otherId);
        if (!pos2) return;
        const dx = pos2.x - pos1.x;
        const dy = pos2.y - pos1.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist > 0) {
          const force = dist * springStrength;
          fx += (dx / dist) * force;
          fy += (dy / dist) * force;
        }
      });

      // Gentle pull toward center
      fx -= pos1.x * centerStrength;
      fy -= pos1.y * centerStrength;

      // Apply forces with temperature and damping
      vel1.x = (vel1.x + fx * temperature) * damping;
      vel1.y = (vel1.y + fy * temperature) * damping;
    });

    // Update positions
    nodes.forEach(node => {
      const pos = positions.get(node.id)!;
      const vel = velocities.get(node.id)!;
      pos.x += vel.x;
      pos.y += vel.y;
    });
  }

  // Apply final positions
  const layoutedNodes = nodes.map(node => {
    const pos = positions.get(node.id)!;
    return {
      ...node,
      position: {
        x: pos.x - (node.width || nodeWidth) / 2,
        y: pos.y - (node.height || NODE_HEIGHT_BASE) / 2,
      },
    };
  });

  return { nodes: layoutedNodes, edges };
}

/**
 * Unified layout function - applies the specified layout type
 */
export function applyLayout(
  nodes: Node<SchemaTableNodeData>[],
  edges: Edge[],
  layoutType: LayoutType,
  options: LayoutOptions = {}
): { nodes: Node<SchemaTableNodeData>[]; edges: Edge[] } {
  switch (layoutType) {
    case 'radial':
      return applyRadialLayout(nodes, edges, options);
    case 'force':
      return applyForceLayout(nodes, edges, options);
    case 'tiered':
      return applyTieredLayout(nodes, edges, options);
    case 'dagre':
    default:
      return applyDagreLayout(nodes, edges, options);
  }
}

/**
 * Layout metadata for UI display
 */
export const LAYOUT_OPTIONS: { type: LayoutType; label: string; description: string; icon: string }[] = [
  { type: 'radial', label: 'Radial', description: 'Organic root system branching from center', icon: '🌳' },
  { type: 'force', label: 'Force', description: 'Physics-based organic clustering', icon: '🔮' },
  { type: 'dagre', label: 'Hierarchy', description: 'Structured top-to-bottom flow', icon: '📊' },
  { type: 'tiered', label: 'Tiered', description: 'System tables at top, ecosystem below', icon: '📚' },
];
