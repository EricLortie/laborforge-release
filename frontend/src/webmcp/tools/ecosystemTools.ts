import { api } from '../../api'
import { isAuthenticated } from '../utils/auth'
import type { ModelContextClient, WebMCPTool } from '../WebMCPBridge'
/**
 * Ecosystem-Specific Tools for WebMCP
 *
 * Dynamically generates tools when viewing a specific ecosystem.
 * These tools are ecosystem-scoped and reflect that ecosystem's capabilities.
 */



interface EcosystemAgent {
  slug: string
  name: string
  description?: string
  capability_tags?: string[]
}

interface EcosystemData {
  id: number
  slug: string
  name: string
  description?: string
  fork_policy?: string
  access_level?: string
  settings?: {
    content_publicly_searchable?: boolean
  }
}

/**
 * Dynamically generates WebMCP tools when viewing an ecosystem.
 * Tools are ecosystem-scoped and reflect the ecosystem's capabilities.
 */
export async function generateEcosystemTools(ecosystemSlug: string): Promise<WebMCPTool[]> {
  try {
    // Fetch ecosystem details and agents in parallel
    const [ecoResponse, agentsResponse] = await Promise.all([
      api.get(`/api/public/ecosystems/${ecosystemSlug}`),
      api.get(`/api/public/ecosystems/${ecosystemSlug}/agents`)
    ])

    const ecosystem: EcosystemData = ecoResponse.data
    const agents: EcosystemAgent[] = agentsResponse.data.results || []
    const tools: WebMCPTool[] = []

    // Generate chat tools for each agent (limit to top 5 to avoid tool spam)
    for (const agent of agents.slice(0, 5)) {
      const capabilityDesc = agent.capability_tags?.slice(0, 3).join(', ') || 'AI assistant'

      tools.push({
        name: `${sanitizeSlug(ecosystemSlug)}_chat_${sanitizeSlug(agent.slug)}`,
        description: `Chat with ${agent.name} in ${ecosystem.name}. Capabilities: ${capabilityDesc}`,
        inputSchema: {
          type: 'object',
          properties: {
            message: {
              type: 'string',
              description: 'Your message to the agent'
            }
          }
        },
        annotations: { estimatedDuration: 'moderate' },
        execute: async (_inputs, mcpAgent: ModelContextClient) => {
          const confirmed = await mcpAgent.requestUserInteraction(async () => {
            return window.confirm(`Start chat with ${agent.name}?`)
          })
          if (confirmed) {
            window.location.href = `/discover/agents/${agent.slug}`
            return {
              status: 'navigating',
              agent: agent.slug,
              _navigation: {
                openChat: `/discover/agents/${agent.slug}`
              }
            }
          }
          return { status: 'cancelled' }
        }
      })
    }

    // Generate ecosystem-specific search if content is publicly searchable
    if (ecosystem.settings?.content_publicly_searchable) {
      tools.push({
        name: `${sanitizeSlug(ecosystemSlug)}_search_knowledge`,
        description: `Search ${ecosystem.name}'s knowledge base and documentation`,
        inputSchema: {
          type: 'object',
          properties: {
            query: { type: 'string', description: 'Search query' },
            content_type: {
              type: 'string',
              enum: ['all', 'document', 'article', 'guide'],
              description: 'Content type filter'
            }
          },
          required: ['query']
        },
        annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
        execute: async inputs => {
          const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/content`, {
            params: { search: inputs.query, type: inputs.content_type }
          })
          return {
            results: response.data.results,
            total: response.data.total,
            ecosystem: ecosystem.name,
            _navigation: {
              browseContent: `/discover/ecosystem/${ecosystemSlug}/content`
            }
          }
        }
      })
    }

    // Generate list agents tool
    tools.push({
      name: `${sanitizeSlug(ecosystemSlug)}_list_agents`,
      description: `List all available AI agents in ${ecosystem.name}`,
      inputSchema: {
        type: 'object',
        properties: {
          capability: {
            type: 'string',
            description: 'Filter by capability'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async inputs => {
        const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/agents`, {
          params: inputs
        })
        return {
          agents: response.data.results.map((a: EcosystemAgent) => ({
            slug: a.slug,
            name: a.name,
            description: a.description,
            capabilities: a.capability_tags,
            chat_url: `/discover/agents/${a.slug}`
          })),
          total: response.data.total,
          ecosystem: ecosystem.name,
          _navigation: {
            browseAgents: `/discover/ecosystem/${ecosystemSlug}`,
            openAgent: (agentSlug: string) => `/discover/agents/${agentSlug}`
          }
        }
      }
    })

    // Generate fork tool if allowed
    if (ecosystem.fork_policy && ecosystem.fork_policy !== 'none') {
      tools.push({
        name: `${sanitizeSlug(ecosystemSlug)}_fork`,
        description: `Create your own copy of ${ecosystem.name}`,
        inputSchema: {
          type: 'object',
          properties: {
            new_name: {
              type: 'string',
              description: 'Name for your fork'
            },
            include_agents: {
              type: 'boolean',
              description: 'Include agents in fork'
            },
            include_content: {
              type: 'boolean',
              description: 'Include content in fork'
            }
          },
          required: ['new_name']
        },
        annotations: { estimatedDuration: 'slow', confirmationRequired: true },
        execute: async (inputs, mcpAgent: ModelContextClient) => {
          const authenticated = isAuthenticated()
          const newName = inputs.new_name as string

          if (!authenticated) {
            const confirmed = await mcpAgent.requestUserInteraction(async () => {
              return window.confirm('Sign in required to fork ecosystems. Open login?')
            })
            if (confirmed) {
              window.location.href = `/login?redirect=/discover/ecosystem/${ecosystemSlug}`
            }
            return { status: 'auth_required', message: 'Sign in to fork' }
          }

          const confirmed = await mcpAgent.requestUserInteraction(async () => {
            return window.confirm(`Fork "${ecosystem.name}" as "${newName}"?`)
          })

          if (!confirmed) return { status: 'cancelled' }

          try {
            const response = await api.post(`/api/ecosystems/fork`, {
              source_slug: ecosystemSlug,
              new_name: newName,
              include_agents: inputs.include_agents !== false,
              include_content: inputs.include_content === true
            })
            return {
              status: 'success',
              new_ecosystem: response.data,
              manage_url: `/ecosystem/${response.data.slug}/settings`
            }
          } catch (error) {
            return {
              status: 'error',
              message: error instanceof Error ? error.message : 'Fork failed'
            }
          }
        }
      })
    }

    // Generate join ecosystem tool if public/open
    if (ecosystem.access_level === 'public' || ecosystem.access_level === 'open') {
      tools.push({
        name: `${sanitizeSlug(ecosystemSlug)}_join`,
        description: `Join ${ecosystem.name} to access members-only features`,
        inputSchema: {
          type: 'object',
          properties: {}
        },
        annotations: { estimatedDuration: 'fast', confirmationRequired: true },
        execute: async (_inputs, mcpAgent: ModelContextClient) => {
          const authenticated = isAuthenticated()

          if (!authenticated) {
            const confirmed = await mcpAgent.requestUserInteraction(async () => {
              return window.confirm('Sign in required to join ecosystems. Open login?')
            })
            if (confirmed) {
              window.location.href = `/login?redirect=/discover/ecosystem/${ecosystemSlug}?action=join`
            }
            return { status: 'auth_required' }
          }

          const confirmed = await mcpAgent.requestUserInteraction(async () => {
            return window.confirm(`Join ${ecosystem.name}?`)
          })

          if (!confirmed) return { status: 'cancelled' }

          try {
            const response = await api.post(`/api/ecosystems/${ecosystem.id}/join`)
            return {
              status: 'success',
              membership: response.data
            }
          } catch (error) {
            return {
              status: 'error',
              message: error instanceof Error ? error.message : 'Failed to join'
            }
          }
        }
      })
    }

    // Generate browse rooms tool
    tools.push({
      name: `${sanitizeSlug(ecosystemSlug)}_browse_rooms`,
      description: `Browse social rooms in ${ecosystem.name}`,
      inputSchema: {
        type: 'object',
        properties: {}
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async () => {
        const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/rooms`)
        return {
          rooms: response.data.results || response.data,
          ecosystem: ecosystem.name,
          _navigation: {
            browseRooms: `/discover/ecosystem/${ecosystemSlug}`
          }
        }
      }
    })

    return tools
  } catch (error) {
    console.error(`[WebMCP] Failed to generate ecosystem tools for ${ecosystemSlug}:`, error)
    return []
  }
}

/**
 * Sanitize slug for use in tool names
 * Converts dashes to underscores and removes invalid characters
 */
function sanitizeSlug(slug: string): string {
  return slug.replace(/-/g, '_').replace(/[^a-z0-9_]/gi, '')
}
