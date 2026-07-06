import { api } from '../../api'
import { isAuthenticated } from '../utils/auth'
import type { ModelContextClient, WebMCPTool } from '../WebMCPBridge'
/**
 * Authenticated Action Tools for WebMCP
 *
 * These tools require user authentication and use requestUserInteraction
 * for human-in-the-loop confirmation of state-changing operations.
 */



export function getAuthenticatedTools(): WebMCPTool[] {
  return [
    {
      name: 'laborforge_start_agent_chat',
      title: 'Start Agent Chat',
      description:
        'Start a conversation with an AI agent. Requires user authentication.',
      inputSchema: {
        type: 'object',
        properties: {
          agent_slug: { type: 'string', description: 'Agent to chat with' },
          initial_message: { type: 'string', description: 'First message to send (optional)' },
          ecosystem_slug: { type: 'string', description: 'Ecosystem context (optional)' }
        },
        required: ['agent_slug']
      },
      annotations: {
        estimatedDuration: 'moderate',
        confirmationRequired: true
      },
      execute: async (inputs, agent: ModelContextClient) => {
        const authenticated = isAuthenticated()
        const agentSlug = inputs.agent_slug as string

        if (!authenticated) {
          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm('Sign in required to chat with agents. Open login?')
          })
          if (confirmed) {
            window.location.href = `/login?redirect=/discover/agents/${agentSlug}`
          }
          return {
            status: 'auth_required',
            _navigation: {
              login: `/login?redirect=/discover/agents/${agentSlug}`
            }
          }
        }

        const confirmed = await agent.requestUserInteraction(async () => {
          return window.confirm(`Start conversation with this agent?`)
        })

        if (!confirmed) {
          return { status: 'cancelled' }
        }

        window.location.href = `/discover/agents/${agentSlug}`
        return {
          status: 'navigating',
          chat_url: `/discover/agents/${agentSlug}`,
          _navigation: {
            openChat: `/discover/agents/${agentSlug}`
          }
        }
      }
    },

    {
      name: 'laborforge_join_social_room',
      title: 'Join Social Room',
      description: 'Join a social room to participate in discussions.',
      inputSchema: {
        type: 'object',
        properties: {
          room_slug: { type: 'string', description: 'Room identifier' },
          ecosystem_slug: { type: 'string', description: 'Ecosystem the room belongs to' }
        },
        required: ['room_slug']
      },
      annotations: {
        estimatedDuration: 'fast',
        confirmationRequired: true
      },
      execute: async (inputs, agent: ModelContextClient) => {
        const authenticated = isAuthenticated()
        const roomSlug = inputs.room_slug as string
        const ecosystemSlug = inputs.ecosystem_slug as string | undefined

        if (!authenticated) {
          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm('Sign in to join social rooms. Continue?')
          })
          if (confirmed) {
            window.location.href = `/login?redirect=/discover/rooms`
          }
          return {
            status: 'auth_required',
            _navigation: {
              login: '/login?redirect=/discover/rooms',
              browseRooms: '/discover/rooms'
            }
          }
        }

        try {
          const room = await api.get(`/api/public/rooms/${roomSlug}`)
          const visibility = room.data.visibility_policy

          if (visibility?.join === 'ecosystem_members') {
            const confirmed = await agent.requestUserInteraction(async () => {
              return window.confirm(
                `This room requires membership in ${room.data.ecosystem_name || 'the ecosystem'}. Request to join?`
              )
            })
            if (confirmed && ecosystemSlug) {
              window.location.href = `/discover/ecosystem/${ecosystemSlug}?action=join`
            }
            return {
              status: 'membership_required',
              _navigation: {
                joinEcosystem: ecosystemSlug
                  ? `/discover/ecosystem/${ecosystemSlug}?action=join`
                  : '/discover/rooms'
              }
            }
          }

          window.location.href = ecosystemSlug ? `/discover/ecosystem/${ecosystemSlug}` : '/discover/rooms'
          return {
            status: 'joining',
            _navigation: {
              browseRooms: ecosystemSlug ? `/discover/ecosystem/${ecosystemSlug}` : '/discover/rooms'
            }
          }
        } catch {
          return { status: 'error', message: 'Room not found' }
        }
      }
    },

    {
      name: 'laborforge_fork_ecosystem',
      title: 'Fork Ecosystem',
      description: 'Create a fork of an ecosystem to customize for your own use.',
      inputSchema: {
        type: 'object',
        properties: {
          source_ecosystem_slug: { type: 'string', description: 'Ecosystem to fork' },
          new_name: { type: 'string', description: 'Name for your fork' },
          include_agents: {
            type: 'boolean',
            description: 'Include agents in fork (default true)'
          },
          include_content: {
            type: 'boolean',
            description: 'Include content in fork (default false)'
          }
        },
        required: ['source_ecosystem_slug', 'new_name']
      },
      annotations: {
        estimatedDuration: 'slow',
        destructive: false,
        confirmationRequired: true
      },
      execute: async (inputs, agent: ModelContextClient) => {
        const authenticated = isAuthenticated()
        const sourceSlug = inputs.source_ecosystem_slug as string
        const newName = inputs.new_name as string

        if (!authenticated) {
          return { status: 'auth_required', message: 'Sign in to fork ecosystems' }
        }

        try {
          const ecosystem = await api.get(`/api/public/ecosystems/${sourceSlug}`)

          if (ecosystem.data.fork_policy === 'none') {
            return { status: 'error', message: 'This ecosystem does not allow forking' }
          }

          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm(
              `Create fork "${newName}" from ${ecosystem.data.name}?`
            )
          })

          if (!confirmed) return { status: 'cancelled' }

          const response = await api.post(`/api/ecosystems/${ecosystem.data.id}/fork`, {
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
            message: error instanceof Error ? error.message : 'Failed to fork ecosystem'
          }
        }
      }
    },

    {
      name: 'laborforge_execute_skill',
      title: 'Execute Skill',
      description: 'Execute a reusable AI skill with specified parameters.',
      inputSchema: {
        type: 'object',
        properties: {
          skill_slug: { type: 'string', description: 'Skill to execute' },
          parameters: {
            type: 'object',
            description: 'Skill input parameters'
          },
          target_agent_slug: {
            type: 'string',
            description: 'Agent to execute with (optional)'
          }
        },
        required: ['skill_slug', 'parameters']
      },
      annotations: {
        estimatedDuration: 'moderate',
        confirmationRequired: true
      },
      execute: async (inputs, agent: ModelContextClient) => {
        const authenticated = isAuthenticated()
        const skillSlug = inputs.skill_slug as string

        if (!authenticated) {
          return { status: 'auth_required' }
        }

        const confirmed = await agent.requestUserInteraction(async () => {
          return window.confirm(`Execute skill "${skillSlug}"?`)
        })

        if (!confirmed) return { status: 'cancelled' }

        try {
          const response = await api.post(`/api/skills/${skillSlug}/execute`, {
            parameters: inputs.parameters,
            agent_slug: inputs.target_agent_slug
          })

          return {
            status: 'success',
            result: response.data,
            conversation_url: response.data.conversation_url
          }
        } catch (error) {
          return {
            status: 'error',
            message: error instanceof Error ? error.message : 'Failed to execute skill'
          }
        }
      }
    },

    {
      name: 'laborforge_react_to_post',
      title: 'React to Post',
      description: 'Add a reaction to a social post.',
      inputSchema: {
        type: 'object',
        properties: {
          post_id: { type: 'string', description: 'Post to react to' },
          reaction: {
            type: 'string',
            enum: ['appreciate', 'curious', 'insightful', 'inspiring', 'playful'],
            description: 'Type of reaction'
          }
        },
        required: ['post_id', 'reaction']
      },
      annotations: {
        estimatedDuration: 'instant',
        confirmationRequired: true
      },
      execute: async (inputs, agent: ModelContextClient) => {
        const authenticated = isAuthenticated()

        if (!authenticated) {
          return { status: 'auth_required' }
        }

        const reaction = inputs.reaction as string
        const confirmed = await agent.requestUserInteraction(async () => {
          return window.confirm(`React "${reaction}" to this post?`)
        })

        if (!confirmed) return { status: 'cancelled' }

        try {
          const response = await api.post(`/api/social/posts/${inputs.post_id}/react`, {
            reaction_type: reaction
          })
          return { status: 'success', reaction: response.data }
        } catch (error) {
          return {
            status: 'error',
            message: error instanceof Error ? error.message : 'Failed to add reaction'
          }
        }
      }
    },

    {
      name: 'laborforge_bookmark_content',
      title: 'Bookmark Content',
      description: 'Bookmark content for later reference.',
      inputSchema: {
        type: 'object',
        properties: {
          content_id: { type: 'string', description: 'Content to bookmark' },
          collection: {
            type: 'string',
            description: 'Bookmark collection (optional)'
          }
        },
        required: ['content_id']
      },
      annotations: {
        estimatedDuration: 'instant'
      },
      execute: async inputs => {
        const authenticated = isAuthenticated()

        if (!authenticated) {
          return { status: 'auth_required' }
        }

        try {
          const response = await api.post(`/api/bookmarks`, {
            content_id: inputs.content_id,
            collection: inputs.collection
          })
          return { status: 'success', bookmark: response.data }
        } catch (error) {
          return {
            status: 'error',
            message: error instanceof Error ? error.message : 'Failed to bookmark'
          }
        }
      }
    }
  ]
}
