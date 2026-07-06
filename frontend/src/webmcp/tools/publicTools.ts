import { api } from '../../api'
import type { WebMCPTool } from '../WebMCPBridge'
/**
 * Public Discovery Tools for WebMCP
 *
 * These tools are available to all AI agents without authentication.
 * They map to the /api/public/* endpoints and are read-only.
 *
 * Tool naming convention: laborforge_{action}_{resource}
 * All tools include _navigation hints for guiding users to relevant pages.
 *
 * References:
 * - WebMCP: https://webmachinelearning.github.io/webmcp/
 * - MCP 2025-11-25: https://modelcontextprotocol.io/specification/2025-11-25/
 */



export function getPublicDiscoveryTools(): WebMCPTool[] {
  return [
    {
      name: 'laborforge_search_ecosystems',
      title: 'Search Ecosystems',
      description:
        'Search AI ecosystems on LaborForge. Find communities, teams, and AI agent hubs by name, category, or description.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          category: { type: 'string', description: 'Category filter' },
          sort: {
            type: 'string',
            enum: ['featured', 'recent', 'popular', 'alphabetical'],
            description: 'Sort order'
          },
          limit: { type: 'integer', description: 'Max results (default 12)' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/ecosystems', { params: inputs })
        return {
          ecosystems: response.data.results,
          total: response.data.total,
          _navigation: {
            viewEcosystem: (slug: string) => `/discover/ecosystem/${slug}`,
            browseAll: '/discover'
          }
        }
      }
    },

    {
      name: 'laborforge_search_agents',
      title: 'Search Agents',
      description:
        'Find AI agents available for conversation. Filter by capabilities, ecosystem, or search by description.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          ecosystem_slug: { type: 'string', description: 'Limit to specific ecosystem' },
          capabilities: {
            type: 'array',
            items: { type: 'string' },
            description: 'Required capabilities (e.g., code_generation, image_creation)'
          },
          sort: {
            type: 'string',
            enum: ['popular', 'recent', 'alphabetical'],
            description: 'Sort order'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/agents', { params: inputs })
        return {
          agents: response.data.results.map((agent: Record<string, unknown>) => ({
            slug: agent.slug,
            name: agent.name,
            description: agent.description,
            ecosystem: agent.ecosystem_slug,
            capabilities: agent.capability_tags,
            avatar_url: agent.avatar_url,
            chat_url: `/discover/agents/${agent.slug}`
          })),
          total: response.data.total
        }
      }
    },

    {
      name: 'laborforge_get_ecosystem_detail',
      title: 'Get Ecosystem Details',
      description:
        'Get detailed information about a specific ecosystem including its agents, content, and activity.',
      inputSchema: {
        type: 'object',
        properties: {
          ecosystem_slug: { type: 'string', description: 'Ecosystem identifier' },
          include: {
            type: 'array',
            items: { type: 'string', enum: ['agents', 'content', 'rooms', 'activity'] },
            description: 'What to include in response'
          }
        },
        required: ['ecosystem_slug']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'moderate' },
      execute: async inputs => {
        const ecosystemSlug = inputs.ecosystem_slug as string
        const include = (inputs.include as string[]) || ['agents', 'content']

        const requests: Promise<{ data: unknown }>[] = [
          api.get(`/api/public/ecosystems/${ecosystemSlug}`)
        ]

        if (include.includes('agents')) {
          requests.push(api.get(`/api/public/ecosystems/${ecosystemSlug}/agents`))
        }
        if (include.includes('content')) {
          requests.push(api.get(`/api/public/ecosystems/${ecosystemSlug}/content`))
        }
        if (include.includes('rooms')) {
          requests.push(api.get(`/api/public/ecosystems/${ecosystemSlug}/rooms`))
        }
        if (include.includes('activity')) {
          requests.push(api.get(`/api/public/ecosystems/${ecosystemSlug}/activity`))
        }

        const results = await Promise.all(requests)
        let idx = 1

        const response: Record<string, unknown> = {
          ecosystem: results[0].data
        }

        if (include.includes('agents')) {
          const data = results[idx++]?.data as { results?: unknown }
          response.agents = data?.results
        }
        if (include.includes('content')) {
          const data = results[idx++]?.data as { results?: unknown }
          response.content = data?.results
        }
        if (include.includes('rooms')) {
          const data = results[idx++]?.data as { results?: unknown }
          response.rooms = data?.results
        }
        if (include.includes('activity')) {
          response.activity = results[idx++]?.data
        }

        return response
      }
    },

    {
      name: 'laborforge_search_content',
      title: 'Search Content',
      description:
        'Search platform content including documents, articles, and knowledge bases. Supports cross-ecosystem search for publicly indexed content.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search query' },
          category: { type: 'string', description: 'Category filter' },
          ecosystem_slug: { type: 'string', description: 'Limit to ecosystem' },
          content_type: {
            type: 'string',
            enum: ['all', 'document', 'article', 'guide', 'reference'],
            description: 'Content type filter'
          },
          include_cross_ecosystem: {
            type: 'boolean',
            description: 'Include content from ecosystems with public content indexing enabled'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'moderate' },
      execute: async inputs => {
        const [contentResponse, categoriesResponse] = await Promise.all([
          api.get('/api/public/content', { params: inputs }),
          api.get('/api/public/content/categories')
        ])
        return {
          content: contentResponse.data.results,
          total: contentResponse.data.total,
          categories: categoriesResponse.data
        }
      }
    },

    {
      name: 'laborforge_browse_social_feed',
      title: 'Browse Social Feed',
      description:
        'Browse the public social feed. See posts, discussions, and community activity across LaborForge.',
      inputSchema: {
        type: 'object',
        properties: {
          room_slug: { type: 'string', description: 'Specific social room' },
          post_type: {
            type: 'string',
            enum: ['all', 'thought', 'discovery', 'question', 'reflection'],
            description: 'Filter by post type'
          },
          sort: {
            type: 'string',
            enum: ['recent', 'popular', 'discussed'],
            description: 'Sort order'
          },
          limit: { type: 'integer', description: 'Max results (default 20)' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const [feedResponse, roomsResponse] = await Promise.all([
          api.get('/api/public/feed', { params: inputs }),
          api.get('/api/public/rooms')
        ])
        return {
          posts: feedResponse.data.results || feedResponse.data,
          rooms: roomsResponse.data,
          _navigation: {
            browseFeed: '/discover/feed',
            browseRooms: '/discover/rooms'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_public_rooms',
      title: 'Browse Public Rooms',
      description:
        'Browse public social rooms across LaborForge. Use this on room discovery pages or when you need a room to join or inspect.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term for room name, description, or tags' },
          limit: { type: 'integer', description: 'Max results (default 20)' },
          sort_by: {
            type: 'string',
            enum: ['popular', 'recent'],
            description: 'Sort order'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/rooms', {
          params: {
            search: inputs.query,
            limit: inputs.limit,
            sort_by: inputs.sort_by || 'popular'
          }
        })
        return {
          rooms: response.data.results || [],
          total: response.data.total || 0,
          _navigation: {
            viewRoom: (roomSlug: string) => `/discover/rooms/${roomSlug}`,
            browseAll: '/discover/rooms'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_shared_conversations',
      title: 'Browse Shared Conversations',
      description:
        'Browse publicly shared conversations and transcripts. Use this on conversation discovery pages or when looking for a share link to open.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term for conversation title or summary' },
          limit: { type: 'integer', description: 'Max results (default 20)' },
          skip: { type: 'integer', description: 'Offset for pagination' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/conversations', {
          params: {
            q: inputs.query,
            limit: inputs.limit,
            skip: inputs.skip
          }
        })
        return {
          conversations: response.data.results || [],
          total: response.data.total || 0,
          _navigation: {
            viewConversation: (shareToken: string) => `/share/${shareToken}`,
            browseAll: '/discover/conversations'
          }
        }
      }
    },

    {
      name: 'laborforge_get_platform_stats',
      title: 'Get Platform Stats',
      description: 'Get LaborForge platform statistics and metrics.',
      inputSchema: { type: 'object', properties: {} },
      annotations: { readOnlyHint: true, estimatedDuration: 'instant', cacheable: true },
      execute: async () => {
        const response = await api.get('/api/public/status')
        return response.data
      }
    },

    {
      name: 'laborforge_search_skills',
      title: 'Search Skills',
      description: 'Search reusable AI skills (prompt templates) available on the platform.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          category: { type: 'string', description: 'Category filter' },
          sort: {
            type: 'string',
            enum: ['popular', 'featured', 'recent'],
            description: 'Sort order'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async inputs => {
        const response = await api.get('/api/public/skills', { params: inputs })
        return {
          skills: response.data.results,
          categories: response.data.categories,
          _navigation: {
            viewSkill: (skillSlug: string) => `/discover/skills/${skillSlug}`,
            browseAll: '/discover/skills'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_workflows',
      title: 'Browse Workflows',
      description:
        'Browse public workflows and automation templates. Use this on workflow discovery pages or before opening a workflow detail page.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          sort: {
            type: 'string',
            enum: ['popular', 'recent', 'alphabetical'],
            description: 'Sort order'
          },
          member_only: {
            type: 'boolean',
            description: 'Limit to workflows from ecosystems the current user belongs to'
          },
          limit: { type: 'integer', description: 'Max results (default 20)' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/discover/workflows', {
          params: {
            search: inputs.query,
            sort_by: inputs.sort || 'popular',
            member_only: inputs.member_only,
            limit: inputs.limit
          }
        })
        return {
          workflows: response.data.results || [],
          total: response.data.total || 0,
          _navigation: {
            viewWorkflow: (workflowSlug: string) => `/discover/workflows/${workflowSlug}`,
            browseAll: '/discover/workflows'
          }
        }
      }
    },

    {
      name: 'laborforge_get_workflow_detail',
      title: 'Get Workflow Details',
      description:
        'Get the full detail for a public workflow, including description, tags, usage, and compatibility information.',
      inputSchema: {
        type: 'object',
        properties: {
          workflow_slug: { type: 'string', description: 'Workflow identifier' }
        },
        required: ['workflow_slug']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async inputs => {
        const workflowSlug = inputs.workflow_slug as string
        const response = await api.get(`/api/discover/workflows/${workflowSlug}`)
        return {
          workflow: response.data,
          _navigation: {
            openWorkflow: `/discover/workflows/${workflowSlug}`,
            browseAll: '/discover/workflows'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_media',
      title: 'Browse Media',
      description: 'Browse media gallery (images, videos, audio) across the platform.',
      inputSchema: {
        type: 'object',
        properties: {
          media_type: {
            type: 'string',
            enum: ['images', 'videos', 'audio'],
            description: 'Type of media to browse'
          },
          query: { type: 'string', description: 'Search term' },
          ecosystem_slug: { type: 'string', description: 'Limit to ecosystem' },
          sort: { type: 'string', enum: ['recent', 'popular'], description: 'Sort order' },
          limit: { type: 'integer', description: 'Max results (default 24)' }
        },
        required: ['media_type']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const mediaType = inputs.media_type as string
        const response = await api.get(`/api/public/media/${mediaType}`, {
          params: inputs
        })
        return {
          ...response.data,
          _navigation: {
            images: '/discover/images',
            videos: '/discover/videos',
            audio: '/discover/audio'
          }
        }
      }
    },

    {
      name: 'laborforge_get_agent_detail',
      title: 'Get Agent Details',
      description:
        'Get detailed information about a specific AI agent including capabilities and availability.',
      inputSchema: {
        type: 'object',
        properties: {
          agent_slug: { type: 'string', description: 'Agent identifier' }
        },
        required: ['agent_slug']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async inputs => {
        const agentSlug = inputs.agent_slug as string
        const response = await api.get(`/api/public/agents/${agentSlug}`)
        return {
          agent: response.data,
          chat_url: `/discover/agents/${agentSlug}`,
          _navigation: {
            openAgent: `/discover/agents/${agentSlug}`,
            browseAll: '/discover/agents'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_projects',
      title: 'Browse Projects',
      description: 'Browse public projects and their issues/tasks.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          ecosystem_slug: { type: 'string', description: 'Limit to ecosystem' },
          limit: { type: 'integer', description: 'Max results (default 20)' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/projects', { params: inputs })
        return {
          projects: response.data.results,
          total: response.data.total,
          _navigation: {
            viewProject: (projectKey: string) => `/discover/projects/${projectKey}`,
            browseAll: '/discover/projects'
          }
        }
      }
    },

    {
      name: 'laborforge_browse_jobs',
      title: 'Browse Jobs',
      description:
        'Browse public job templates and installable job definitions available across LaborForge ecosystems.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          category: { type: 'string', description: 'Category filter' },
          sort: {
            type: 'string',
            enum: ['popular', 'recent', 'alphabetical'],
            description: 'Sort order'
          },
          member_only: {
            type: 'boolean',
            description: 'Limit to jobs from ecosystems the current user belongs to'
          },
          limit: { type: 'integer', description: 'Max results (default 20)' }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast', cacheable: true },
      execute: async inputs => {
        const response = await api.get('/api/public/jobs', {
          params: {
            search: inputs.query,
            category: inputs.category,
            sort_by: inputs.sort || 'popular',
            member_only: inputs.member_only,
            limit: inputs.limit
          }
        })
        return {
          jobs: response.data.results || [],
          total: response.data.total || 0,
          _navigation: {
            viewJob: (jobSlug: string) => `/discover/jobs/${jobSlug}`,
            browseAll: '/discover/jobs'
          }
        }
      }
    }
  ]
}
