import type { Edge, Node } from 'reactflow'
import type { ReactFlowDefinition, WorkflowNodeData } from '../types/workflows'
import { getNodeTypeMetadata } from '../constants/nodeTypes'

/**
 * Resolve the stored React Flow `type` when the canvas uses generic wrappers.
 * Does not rewrite backend node type names (e.g. `function_call` stays as-is for execution parity).
 */
export function resolveReactFlowShapeType(
  reactFlowType: string | undefined,
  data: WorkflowNodeData | undefined,
): string {
  const dataType = data?.type
  if (!reactFlowType || reactFlowType === 'workflow_node' || reactFlowType === 'default') {
    return dataType || 'manual_trigger'
  }
  return reactFlowType
}

/**
 * Normalize saved React Flow nodes for discover (type + interaction flags).
 */
export function normalizeDiscoverWorkflowNodes(raw: Node<WorkflowNodeData>[]): Node<WorkflowNodeData>[] {
  return (raw || []).map((node) => {
    const effectiveType = resolveReactFlowShapeType(node.type, node.data)
    return {
      ...node,
      type: effectiveType,
      draggable: false,
      connectable: false,
    }
  })
}

function dedupeNodesById(nodes: Node<WorkflowNodeData>[]): Node<WorkflowNodeData>[] {
  const map = new Map<string, Node<WorkflowNodeData>>()
  for (const n of nodes) {
    const id = n.id != null ? String(n.id) : ''
    if (!id) continue
    map.set(id, n)
  }
  return Array.from(map.values())
}

const SENSITIVE_CONFIG_KEY = /password|secret|token|api_?key|auth|credential|private|bearer|webhook_url|phone|ssn|dob|credit/i

const LONG_TEXT_CONFIG_KEY = /message|prompt|instruction|template|body|query|sql|content|payload|headers/i

export interface PublicWorkflowSanitizeContext {
  /** Shown instead of numeric ecosystem ids in config preview */
  ecosystemName?: string
  ecosystemSlug?: string
}

/**
 * Strip or replace config entries that should not appear on public discovery surfaces.
 */
export function sanitizeWorkflowConfigForPublic(
  config: Record<string, unknown> | undefined,
  ctx: PublicWorkflowSanitizeContext,
): Record<string, unknown> {
  if (!config || typeof config !== 'object') return {}
  const out: Record<string, unknown> = {}
  const ecosystemLabel =
    ctx.ecosystemName && ctx.ecosystemSlug
      ? `${ctx.ecosystemName} (${ctx.ecosystemSlug})`
      : ctx.ecosystemName || ctx.ecosystemSlug || 'Target workspace (resolved at run time)'

  for (const [rawKey, rawVal] of Object.entries(config)) {
    const key = rawKey
    if (SENSITIVE_CONFIG_KEY.test(key)) continue
    if (key === 'arguments' && rawVal && typeof rawVal === 'object') {
      out[key] = sanitizeWorkflowConfigForPublic(rawVal as Record<string, unknown>, ctx)
      continue
    }
    if (/ecosystem_?id/i.test(key)) {
      out[key] = ecosystemLabel
      continue
    }
    if (/user_?id|created_by|owner_?id/i.test(key)) {
      out[key] = '(resolved from signed-in user or job context)'
      continue
    }
    if (LONG_TEXT_CONFIG_KEY.test(key) && typeof rawVal === 'string') {
      out[key] = '[omitted on public preview — may contain prompts or operational text]'
      continue
    }
    if (typeof rawVal === 'string' && rawVal.length > 160) {
      out[key] = `${rawVal.slice(0, 80)}… [truncated]`
      continue
    }
    if (typeof rawVal === 'object' && rawVal !== null && !Array.isArray(rawVal)) {
      const nested = sanitizeWorkflowConfigForPublic(rawVal as Record<string, unknown>, ctx)
      if (Object.keys(nested).length > 0) out[key] = nested
      continue
    }
    if (Array.isArray(rawVal)) {
      out[key] = rawVal.length > 8 ? `[${rawVal.length} items — list truncated on public preview]` : rawVal
      continue
    }
    out[key] = rawVal
  }
  return out
}

/**
 * Prepare nodes for read-only public graph: dedupe ids, resolve types, redact config.
 */
export function prepareReactFlowNodesForPublicDiscover(
  rawNodes: Node<WorkflowNodeData>[] | undefined,
  ctx: PublicWorkflowSanitizeContext,
): Node<WorkflowNodeData>[] {
  if (!rawNodes?.length) return []
  const deduped = dedupeNodesById(rawNodes)
  return deduped.map((node) => {
    const effectiveType = resolveReactFlowShapeType(node.type, node.data)
    const mergedConfig = { ...(typeof node.data?.config === 'object' && node.data?.config ? node.data.config : {}) }
    const sanitized = sanitizeWorkflowConfigForPublic(mergedConfig as Record<string, unknown>, ctx)
    return {
      ...node,
      type: effectiveType,
      draggable: false,
      connectable: false,
      data: {
        ...node.data,
        type: node.data?.type || effectiveType,
        config: sanitized,
      },
    }
  })
}

export function filterEdgesForNodeSet(edges: Edge[], nodeIds: Set<string>): Edge[] {
  return (edges || []).filter((e) => nodeIds.has(String(e.source)) && nodeIds.has(String(e.target)))
}

export function coerceReactFlowDefinition(raw: unknown): ReactFlowDefinition | null {
  if (!raw || typeof raw !== 'object') return null
  const o = raw as Record<string, unknown>
  if (!Array.isArray(o.nodes)) return null
  return {
    nodes: o.nodes as Node<WorkflowNodeData>[],
    edges: Array.isArray(o.edges) ? (o.edges as Edge[]) : [],
    viewport: o.viewport as ReactFlowDefinition['viewport'],
  }
}

export interface WorkflowNodeTypeSummaryRow {
  type: string
  count: number
  label: string
  category: string
  color: string
}

/**
 * Aggregate node types for discover / marketing views.
 */
export function summarizeWorkflowNodeTypes(nodes: Node<WorkflowNodeData>[]): WorkflowNodeTypeSummaryRow[] {
  const counts = new Map<string, number>()
  for (const n of nodes) {
    const shapeType = resolveReactFlowShapeType(n.type, n.data)
    const meta = getNodeTypeMetadata(shapeType)
    const bucket = meta?.type || shapeType || 'unknown'
    counts.set(bucket, (counts.get(bucket) || 0) + 1)
  }
  const rows: WorkflowNodeTypeSummaryRow[] = []
  counts.forEach((count, type) => {
    const meta = getNodeTypeMetadata(type)
    rows.push({
      type,
      count,
      label: meta?.label || type.replace(/_/g, ' '),
      category: meta?.category || 'system',
      color: meta?.color || '#78909c',
    })
  })
  rows.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label))
  return rows
}

export function formatWorkflowCategory(slug: string | undefined | null): string {
  if (!slug) return ''
  return slug
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
    .join(' ')
}
