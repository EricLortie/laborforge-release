import type { JobTemplateRead } from '../types/jobs'


type MCPRequirement = {
  selectorType?: string
  definitionName?: string
  instanceName?: string
  instanceId?: number
  scope?: string
  required?: boolean
  permissionLevel?: string
  allowedTools?: string[]
  deniedTools?: string[]
}

function asString(v: any): string | undefined {
  if (v == null) return undefined
  const s = String(v).trim()
  return s ? s : undefined
}

function asToolList(v: any): string[] {
  if (!Array.isArray(v)) return []
  return v
    .filter((x) => typeof x === 'string' && x.trim())
    .map((x) => x.trim())
}

export function parseMcpRequirements(job: Pick<JobTemplateRead, 'mcp_requirements'>): MCPRequirement[] {
  const raw = (job.mcp_requirements as any)?.requirements
  if (!Array.isArray(raw)) return []
  return raw
    .filter((r) => r && typeof r === 'object')
    .map((r: any) => ({
      selectorType: asString(r.selectorType) || 'mcp_definition',
      definitionName: asString(r.definitionName),
      instanceName: asString(r.instanceName),
      instanceId: r.instanceId != null ? Number(r.instanceId) : undefined,
      scope: asString(r.scope),
      required: !!r.required,
      permissionLevel: asString(r.permissionLevel),
      allowedTools: asToolList(r.allowedTools),
      deniedTools: asToolList(r.deniedTools),
    }))
}

export function summarizeMcp(job: Pick<JobTemplateRead, 'mcp_requirements'>): {
  total: number
  required: number
  labels: string[]
} {
  const reqs = parseMcpRequirements(job)
  const labels = reqs.map((r) => {
    const perm = r.permissionLevel ? ` ${r.permissionLevel}` : ''
    const req = r.required ? ' required' : ''
    if ((r.selectorType || '').toLowerCase() === 'mcp_instance') {
      const name = r.instanceName || (r.instanceId != null ? `instance#${r.instanceId}` : 'instance')
      return `${name}${perm}${req}`
    }
    const name = r.definitionName || 'definition'
    return `${name}${perm}${req}`
  })
  const required = reqs.filter((r) => r.required).length
  return { total: reqs.length, required, labels }
}

export function summarizeToolPolicy(job: Pick<JobTemplateRead, 'tool_policy'>): {
  fallbackToAll: boolean
  maxTools?: number | null
  includeCount: number
  excludeCount: number
  includePreview: string[]
  excludePreview: string[]
} {
  const p = (job.tool_policy as any) || {}
  const fallbackToAll = p.fallback_to_all !== false
  const include = asToolList(p.always_include)
  const exclude = asToolList(p.always_exclude)
  const maxTools =
    p.max_tools_per_agent != null && !Number.isNaN(Number(p.max_tools_per_agent))
      ? Number(p.max_tools_per_agent)
      : null
  return {
    fallbackToAll,
    maxTools,
    includeCount: include.length,
    excludeCount: exclude.length,
    includePreview: include.slice(0, 4),
    excludePreview: exclude.slice(0, 4),
  }
}

export function getJobToolCounts(job: Pick<JobTemplateRead, 'tool_policy' | 'mcp_requirements'>): {
  allowCount: number
  denyCount: number
  fallbackToAll: boolean
} {
  const p = summarizeToolPolicy(job as any)
  const reqs = parseMcpRequirements(job as any)
  const reqAllowed = reqs.flatMap((r) => r.allowedTools || [])
  const reqDenied = reqs.flatMap((r) => r.deniedTools || [])

  // De-dupe while preserving intent; treat MCP per-surface allow/deny as part of the job policy surface.
  const allow = Array.from(new Set([...reqAllowed, ...asToolList((job.tool_policy as any)?.always_include)]))
  const deny = Array.from(new Set([...reqDenied, ...asToolList((job.tool_policy as any)?.always_exclude)]))

  return {
    allowCount: allow.length,
    denyCount: deny.length,
    fallbackToAll: p.fallbackToAll,
  }
}


