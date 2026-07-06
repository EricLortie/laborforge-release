# WebMCP Integration Plan for LaborForge

## Executive Summary

LaborForge already has a sophisticated MCP infrastructure that WebMCP can leverage rather than duplicate:

| Existing Asset | WebMCP Integration Role |
|----------------|-------------------------|
| **26 backend MCP servers** | Source of truth for tools - WebMCP becomes a browser-side proxy |
| **MCP Apps SDK (SEP-1865)** | Already does postMessage communication - extend for WebMCP |
| **`ui://` resource scheme** | Reuse for WebMCP tool result rendering |
| **DEFAULT-ALLOW permissions** | Map directly to WebMCP tool exposure per ecosystem |
| **Tool annotations** | Already have `readOnly`, `destructive`, `estimatedDuration` |
| **Multi-tenant context headers** | `X-Ecosystem-ID`, `X-Agent-ID` flow naturally into WebMCP |

**Key insight**: WebMCP is not a new system to build—it's a **browser-side gateway** to your existing MCP infrastructure.

---

## What is WebMCP?

WebMCP (Web Model Context Protocol) is a browser API standard published as a W3C Draft Community Group Report on February 10, 2026. It enables websites to expose JavaScript functions as structured "tools" that AI agents can discover and invoke directly in the browser.

**Key difference from backend MCP**: LaborForge's existing MCP infrastructure operates server-side via JSON-RPC. WebMCP operates entirely client-side through `navigator.modelContext`, complementing rather than replacing backend MCP servers.

**Current browser support**: Chrome 146 Canary behind a flag. Microsoft is co-authoring, suggesting Edge support soon. General availability expected mid-to-late 2026.

### Core API

```typescript
// Browser provides navigator.modelContext
navigator.modelContext.provideContext({ tools: [...] })
navigator.modelContext.registerTool(tool)
navigator.modelContext.clearContext()

// Tool definition
{
  name: "searchEcosystems",
  description: "Search AI ecosystems on LaborForge",
  inputSchema: { type: "object", properties: {...} },
  annotations: { readOnlyHint: true },
  execute: async (inputs, agent) => { ... }
}

// Human-in-the-loop
const confirmed = await agent.requestUserInteraction(async () => {
  return window.confirm("Proceed with action?");
});
```

---

## Architecture: WebMCP as a Bridge Layer

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            BROWSER ENVIRONMENT                               │
├─────────────────────────────────────────────────────────────────────────────┤
│  ┌────────────────────┐      ┌────────────────────────────────────────────┐ │
│  │   External AI      │      │           LaborForge React App             │ │
│  │   Agent (Claude,   │◄────►│  ┌──────────────────────────────────────┐  │ │
│  │   Gemini, etc.)    │      │  │      navigator.modelContext          │  │ │
│  └────────────────────┘      │  │  ┌────────────────────────────────┐  │  │ │
│           │                  │  │  │    WebMCPBridge                 │  │  │ │
│           │                  │  │  │    ├─ provideContext()          │  │  │ │
│           │                  │  │  │    ├─ registerTool()            │  │  │ │
│           │                  │  │  │    └─ clearContext()            │  │  │ │
│           ▼                  │  │  └────────────────────────────────┘  │  │ │
│  ┌────────────────────┐      │  │                 │                    │  │ │
│  │  WebMCP Tool Call  │      │  │                 ▼                    │  │ │
│  │  e.g. searchAgents │──────┼──┼──►┌──────────────────────────────┐  │  │ │
│  └────────────────────┘      │  │   │  WebMCPToolRegistry          │  │  │ │
│                              │  │   │  ├─ Public Tools (no auth)   │  │  │ │
│                              │  │   │  ├─ Auth Tools (session)     │  │  │ │
│                              │  │   │  └─ Ecosystem Tools (dynamic)│  │  │ │
│                              │  │   └──────────────────────────────┘  │  │ │
│                              │  └──────────────────────────────────────┘  │ │
│                              │                    │                        │ │
│                              │                    ▼                        │ │
│                              │  ┌──────────────────────────────────────┐  │ │
│                              │  │         Existing API Client          │  │ │
│                              │  │    (frontend/src/api/index.ts)       │  │ │
│                              │  │    - Automatic X-Ecosystem-ID        │  │ │
│                              │  │    - Auth header injection           │  │ │
│                              │  └──────────────────────────────────────┘  │ │
│                              └────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
                                           │
                                           │ HTTPS
                                           ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                           LABORFORGE BACKEND                                  │
├──────────────────────────────────────────────────────────────────────────────┤
│                                                                               │
│  ┌─────────────────────────────────────────────────────────────────────────┐ │
│  │                    Public API Layer (/api/public/*)                      │ │
│  │  Unauthenticated, read-only, rate-limited                                │ │
│  │  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐ ┌─────────────┐        │ │
│  │  │ ecosystems  │ │   agents    │ │   content   │ │    media    │        │ │
│  │  │ 12 endpoints│ │ 8 endpoints │ │ 6 endpoints │ │ 4 endpoints │        │ │
│  │  └─────────────┘ └─────────────┘ └─────────────┘ └─────────────┘        │ │
│  └─────────────────────────────────────────────────────────────────────────┘ │
│                                       │                                       │
│  ┌────────────────────────────────────┼────────────────────────────────────┐ │
│  │        MCP Server Infrastructure   │                                     │ │
│  │                                    ▼                                     │ │
│  │  ┌─────────────────────────────────────────────────────────────────┐    │ │
│  │  │                  NEW: WebMCP Gateway Server                      │    │ │
│  │  │          modules/mcp_servers/webmcp_gateway/server.py           │    │ │
│  │  │  ┌───────────────────────────────────────────────────────────┐  │    │ │
│  │  │  │ @mcp_tool list_public_tools()   → Tools for /discover     │  │    │ │
│  │  │  │ @mcp_tool list_ecosystem_tools() → Ecosystem-scoped       │  │    │ │
│  │  │  │ @mcp_tool execute_public_tool()  → Proxy to public APIs   │  │    │ │
│  │  │  │ @mcp_tool request_user_auth()   → Trigger OAuth flow      │  │    │ │
│  │  │  └───────────────────────────────────────────────────────────┘  │    │ │
│  │  └─────────────────────────────────────────────────────────────────┘    │ │
│  │                                    │                                     │ │
│  │  ┌─────────────────────────────────┼─────────────────────────────────┐  │ │
│  │  │     Existing MCP Servers        ▼                                  │  │ │
│  │  │  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ │  │ │
│  │  │  │ discovery│ │ content  │ │  social  │ │  search  │ │ analytics│ │  │ │
│  │  │  │ 8 tools  │ │ 12 tools │ │ 25 tools │ │  4 tools │ │  7 tools │ │  │ │
│  │  │  └──────────┘ └──────────┘ └──────────┘ └──────────┘ └──────────┘ │  │ │
│  │  └───────────────────────────────────────────────────────────────────┘  │ │
│  └─────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Phase 1: Foundation (Launch Ready)

### 1.1 Create WebMCP Bridge Module

**File:** `frontend/src/webmcp/WebMCPBridge.ts`

```typescript
import { api } from '../api';
import { useAuthStore } from '../stores/authStore';
import { useEcosystemStore } from '../stores/ecosystemStore';

interface WebMCPTool {
  name: string;
  description: string;
  inputSchema: object;
  annotations?: {
    readOnlyHint?: boolean;
    destructive?: boolean;
    estimatedDuration?: 'instant' | 'fast' | 'moderate' | 'slow';
  };
  execute: (inputs: any, agent: ModelContextClient) => Promise<any>;
}

interface WebMCPContext {
  page: string;
  ecosystemSlug?: string;
  isAuthenticated: boolean;
  pathname: string;
}

// Type declaration for WebMCP API
declare global {
  interface Navigator {
    modelContext?: {
      provideContext(options: { tools: WebMCPTool[] }): void;
      registerTool(tool: WebMCPTool): void;
      unregisterTool(name: string): void;
      clearContext(): void;
    };
  }
}

interface ModelContextClient {
  requestUserInteraction<T>(callback: () => Promise<T>): Promise<T>;
}

/**
 * Bridge between browser WebMCP API and LaborForge backend.
 *
 * Design principles:
 * 1. Public tools work without auth (read-only discovery)
 * 2. Authenticated tools require session (write operations)
 * 3. Ecosystem tools are dynamically registered based on page context
 * 4. All tools flow through existing API client (automatic headers)
 */
export class WebMCPBridge {
  private static instance: WebMCPBridge;
  private publicTools: WebMCPTool[] = [];
  private ecosystemToolsCache: Map<string, WebMCPTool[]> = new Map();
  private authTools: WebMCPTool[] = [];
  private isSupported: boolean;

  private constructor() {
    this.isSupported = 'modelContext' in navigator;
    if (this.isSupported) {
      this.initializePublicTools();
      this.initializeAuthTools();
    }
  }

  static getInstance(): WebMCPBridge {
    if (!this.instance) {
      this.instance = new WebMCPBridge();
    }
    return this.instance;
  }

  get supported(): boolean {
    return this.isSupported;
  }

  /**
   * Register tools for current page context.
   * Called by React components via useWebMCP hook.
   */
  async registerForContext(context: WebMCPContext): Promise<void> {
    if (!this.isSupported) return;

    const tools: WebMCPTool[] = [...this.publicTools];

    // Add ecosystem-specific tools if viewing an ecosystem
    if (context.ecosystemSlug) {
      const ecoTools = await this.getEcosystemTools(context.ecosystemSlug);
      tools.push(...ecoTools);
    }

    // Add authenticated tools if user is logged in
    if (context.isAuthenticated) {
      tools.push(...this.authTools);
    }

    // Filter based on page context
    const filteredTools = this.filterToolsForPage(tools, context.page);

    navigator.modelContext!.provideContext({ tools: filteredTools });
  }

  clearContext(): void {
    if (this.isSupported) {
      navigator.modelContext?.clearContext();
    }
  }

  private initializePublicTools(): void {
    this.publicTools = getPublicDiscoveryTools();
  }

  private initializeAuthTools(): void {
    this.authTools = getAuthenticatedTools();
  }

  private async getEcosystemTools(ecosystemSlug: string): Promise<WebMCPTool[]> {
    // Check cache first
    if (this.ecosystemToolsCache.has(ecosystemSlug)) {
      return this.ecosystemToolsCache.get(ecosystemSlug)!;
    }

    // Generate ecosystem-specific tools
    const tools = await generateEcosystemTools(ecosystemSlug);
    this.ecosystemToolsCache.set(ecosystemSlug, tools);
    return tools;
  }

  private filterToolsForPage(tools: WebMCPTool[], page: string): WebMCPTool[] {
    // All tools available on main discover pages
    if (page.startsWith('discover')) {
      return tools;
    }

    // Ecosystem detail pages get full tools
    if (page === 'ecosystem-detail') {
      return tools;
    }

    // Agent pages focus on chat-related tools
    if (page === 'agent-detail') {
      return tools.filter(t =>
        t.name.includes('chat') ||
        t.name.includes('agent') ||
        t.annotations?.readOnlyHint
      );
    }

    return tools;
  }
}

// Export singleton accessor
export const getWebMCPBridge = () => WebMCPBridge.getInstance();
```

### 1.2 Public Discovery Tools (No Auth Required)

**File:** `frontend/src/webmcp/tools/publicTools.ts`

```typescript
import { api } from '../../api';

interface WebMCPTool {
  name: string;
  description: string;
  inputSchema: object;
  annotations?: {
    readOnlyHint?: boolean;
    destructive?: boolean;
    estimatedDuration?: 'instant' | 'fast' | 'moderate' | 'slow';
  };
  execute: (inputs: any, agent: any) => Promise<any>;
}

export function getPublicDiscoveryTools(): WebMCPTool[] {
  return [
    {
      name: 'laborforge_search_ecosystems',
      description: 'Search AI ecosystems on LaborForge. Find communities, teams, and AI agent hubs by name, category, or description.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search term' },
          category: { type: 'string', description: 'Category filter' },
          sort: {
            type: 'string',
            enum: ['featured', 'recent', 'popular', 'alphabetical']
          },
          limit: { type: 'number', default: 12 }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const response = await api.get('/api/public/ecosystems', { params: inputs });
        return {
          ecosystems: response.data.results,
          total: response.data.total,
          _navigation: {
            viewEcosystem: (slug: string) => `/discover/ecosystem/${slug}`,
            browseAll: '/discover'
          }
        };
      }
    },

    {
      name: 'laborforge_search_agents',
      description: 'Find AI agents available for conversation. Filter by capabilities, ecosystem, or search by description.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string' },
          ecosystem_slug: { type: 'string', description: 'Limit to specific ecosystem' },
          capabilities: {
            type: 'array',
            items: { type: 'string' },
            description: 'Required capabilities (e.g., code_generation, image_creation)'
          },
          sort: { type: 'string', enum: ['popular', 'recent', 'alphabetical'] }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const response = await api.get('/api/public/agents', { params: inputs });
        return {
          agents: response.data.results.map((agent: any) => ({
            slug: agent.slug,
            name: agent.name,
            description: agent.description,
            ecosystem: agent.ecosystem_slug,
            capabilities: agent.capability_tags,
            avatar_url: agent.avatar_url,
            chat_url: `/discover/agents/${agent.slug}`
          })),
          total: response.data.total
        };
      }
    },

    {
      name: 'laborforge_get_ecosystem_detail',
      description: 'Get detailed information about a specific ecosystem including its agents, content, and activity.',
      inputSchema: {
        type: 'object',
        properties: {
          ecosystem_slug: { type: 'string', description: 'Ecosystem identifier' },
          include: {
            type: 'array',
            items: { type: 'string', enum: ['agents', 'content', 'rooms', 'activity'] },
            default: ['agents', 'content']
          }
        },
        required: ['ecosystem_slug']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'moderate' },
      execute: async (inputs) => {
        const requests: Promise<any>[] = [
          api.get(`/api/public/ecosystems/${inputs.ecosystem_slug}`)
        ];

        const include = inputs.include || ['agents', 'content'];

        if (include.includes('agents')) {
          requests.push(api.get(`/api/public/ecosystems/${inputs.ecosystem_slug}/agents`));
        }
        if (include.includes('content')) {
          requests.push(api.get(`/api/public/ecosystems/${inputs.ecosystem_slug}/content`));
        }
        if (include.includes('rooms')) {
          requests.push(api.get(`/api/public/ecosystems/${inputs.ecosystem_slug}/rooms`));
        }
        if (include.includes('activity')) {
          requests.push(api.get(`/api/public/ecosystems/${inputs.ecosystem_slug}/activity`));
        }

        const results = await Promise.all(requests);
        let idx = 1;

        return {
          ecosystem: results[0].data,
          agents: include.includes('agents') ? results[idx++]?.data?.results : undefined,
          content: include.includes('content') ? results[idx++]?.data?.results : undefined,
          rooms: include.includes('rooms') ? results[idx++]?.data?.results : undefined,
          activity: include.includes('activity') ? results[idx++]?.data : undefined
        };
      }
    },

    {
      name: 'laborforge_search_content',
      description: 'Search platform content including documents, articles, and knowledge bases. Supports cross-ecosystem search for publicly indexed content.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string', description: 'Search query' },
          category: { type: 'string' },
          ecosystem_slug: { type: 'string', description: 'Limit to ecosystem' },
          content_type: {
            type: 'string',
            enum: ['all', 'document', 'article', 'guide', 'reference']
          },
          include_cross_ecosystem: {
            type: 'boolean',
            default: true,
            description: 'Include content from ecosystems with public content indexing enabled'
          }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'moderate' },
      execute: async (inputs) => {
        const [contentResponse, categoriesResponse] = await Promise.all([
          api.get('/api/public/content', { params: inputs }),
          api.get('/api/public/content/categories')
        ]);
        return {
          content: contentResponse.data.results,
          total: contentResponse.data.total,
          categories: categoriesResponse.data
        };
      }
    },

    {
      name: 'laborforge_browse_social_feed',
      description: 'Browse the public social feed. See posts, discussions, and community activity across LaborForge.',
      inputSchema: {
        type: 'object',
        properties: {
          room_slug: { type: 'string', description: 'Specific social room' },
          post_type: {
            type: 'string',
            enum: ['all', 'thought', 'discovery', 'question', 'reflection']
          },
          sort: { type: 'string', enum: ['recent', 'popular', 'discussed'] },
          limit: { type: 'number', default: 20 }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const [feedResponse, roomsResponse] = await Promise.all([
          api.get('/api/public/feed', { params: inputs }),
          api.get('/api/public/rooms')
        ]);
        return {
          posts: feedResponse.data.results,
          rooms: roomsResponse.data
        };
      }
    },

    {
      name: 'laborforge_get_platform_stats',
      description: 'Get LaborForge platform statistics and metrics.',
      inputSchema: { type: 'object', properties: {} },
      annotations: { readOnlyHint: true, estimatedDuration: 'instant' },
      execute: async () => {
        const response = await api.get('/api/public/status');
        return response.data;
      }
    },

    {
      name: 'laborforge_search_skills',
      description: 'Search reusable AI skills (prompt templates) available on the platform.',
      inputSchema: {
        type: 'object',
        properties: {
          query: { type: 'string' },
          category: { type: 'string' },
          sort: { type: 'string', enum: ['popular', 'featured', 'recent'] }
        }
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const response = await api.get('/api/public/skills', { params: inputs });
        return {
          skills: response.data.results,
          categories: response.data.categories
        };
      }
    },

    {
      name: 'laborforge_browse_media',
      description: 'Browse media gallery (images, videos, audio) across the platform.',
      inputSchema: {
        type: 'object',
        properties: {
          media_type: { type: 'string', enum: ['images', 'videos', 'audio'] },
          query: { type: 'string' },
          ecosystem_slug: { type: 'string' },
          sort: { type: 'string', enum: ['recent', 'popular'] },
          limit: { type: 'number', default: 24 }
        },
        required: ['media_type']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const response = await api.get(`/api/public/media/${inputs.media_type}`, {
          params: inputs
        });
        return response.data;
      }
    },

    {
      name: 'laborforge_get_agent_detail',
      description: 'Get detailed information about a specific AI agent including capabilities and availability.',
      inputSchema: {
        type: 'object',
        properties: {
          agent_slug: { type: 'string', description: 'Agent identifier' }
        },
        required: ['agent_slug']
      },
      annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
      execute: async (inputs) => {
        const response = await api.get(`/api/public/agents/${inputs.agent_slug}`);
        return {
          agent: response.data,
          chat_url: `/discover/agents/${inputs.agent_slug}`
        };
      }
    }
  ];
}
```

### 1.3 Authenticated Action Tools

**File:** `frontend/src/webmcp/tools/authTools.ts`

```typescript
import { api } from '../../api';
import { useAuthStore } from '../../stores/authStore';

interface ModelContextClient {
  requestUserInteraction<T>(callback: () => Promise<T>): Promise<T>;
}

interface WebMCPTool {
  name: string;
  description: string;
  inputSchema: object;
  annotations?: {
    readOnlyHint?: boolean;
    destructive?: boolean;
    estimatedDuration?: 'instant' | 'fast' | 'moderate' | 'slow';
  };
  execute: (inputs: any, agent: ModelContextClient) => Promise<any>;
}

export function getAuthenticatedTools(): WebMCPTool[] {
  return [
    {
      name: 'laborforge_start_agent_chat',
      description: 'Start a conversation with an AI agent. Requires user authentication.',
      inputSchema: {
        type: 'object',
        properties: {
          agent_slug: { type: 'string', description: 'Agent to chat with' },
          initial_message: { type: 'string', description: 'First message to send' },
          ecosystem_slug: { type: 'string', description: 'Ecosystem context' }
        },
        required: ['agent_slug']
      },
      annotations: { estimatedDuration: 'moderate' },
      execute: async (inputs, agent) => {
        const auth = useAuthStore.getState();

        if (!auth.isAuthenticated) {
          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm('Sign in required to chat. Open login?');
          });
          if (confirmed) {
            window.location.href = `/login?redirect=/discover/agents/${inputs.agent_slug}`;
          }
          return { status: 'auth_required' };
        }

        window.location.href = `/discover/agents/${inputs.agent_slug}`;
        return {
          status: 'navigating',
          chat_url: `/discover/agents/${inputs.agent_slug}`
        };
      }
    },

    {
      name: 'laborforge_join_social_room',
      description: 'Join a social room to participate in discussions.',
      inputSchema: {
        type: 'object',
        properties: {
          room_slug: { type: 'string' },
          ecosystem_slug: { type: 'string' }
        },
        required: ['room_slug']
      },
      annotations: { estimatedDuration: 'fast' },
      execute: async (inputs, agent) => {
        const auth = useAuthStore.getState();

        if (!auth.isAuthenticated) {
          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm('Sign in to join social rooms. Continue?');
          });
          if (confirmed) {
            window.location.href = `/login?redirect=/discover/rooms/${inputs.room_slug}`;
          }
          return { status: 'auth_required' };
        }

        const room = await api.get(`/api/public/rooms/${inputs.room_slug}`);
        if (room.data.visibility_policy?.join === 'ecosystem_members') {
          const confirmed = await agent.requestUserInteraction(async () => {
            return window.confirm(
              `This room requires membership in ${room.data.ecosystem_name}. Request to join?`
            );
          });
          if (confirmed) {
            window.location.href = `/discover/ecosystem/${inputs.ecosystem_slug}?action=join`;
          }
          return { status: 'membership_required' };
        }

        window.location.href = `/discover/rooms/${inputs.room_slug}`;
        return { status: 'joining' };
      }
    },

    {
      name: 'laborforge_fork_ecosystem',
      description: 'Create a fork of an ecosystem to customize for your own use.',
      inputSchema: {
        type: 'object',
        properties: {
          source_ecosystem_slug: { type: 'string' },
          new_name: { type: 'string' },
          include_agents: { type: 'boolean', default: true },
          include_content: { type: 'boolean', default: false }
        },
        required: ['source_ecosystem_slug', 'new_name']
      },
      annotations: { estimatedDuration: 'slow', destructive: false },
      execute: async (inputs, agent) => {
        const auth = useAuthStore.getState();
        if (!auth.isAuthenticated) {
          return { status: 'auth_required', message: 'Sign in to fork ecosystems' };
        }

        const ecosystem = await api.get(`/api/public/ecosystems/${inputs.source_ecosystem_slug}`);
        if (ecosystem.data.fork_policy === 'none') {
          return { status: 'error', message: 'This ecosystem does not allow forking' };
        }

        const confirmed = await agent.requestUserInteraction(async () => {
          return window.confirm(
            `Create fork "${inputs.new_name}" from ${ecosystem.data.name}?`
          );
        });

        if (!confirmed) return { status: 'cancelled' };

        const response = await api.post(
          `/api/ecosystems/${ecosystem.data.id}/fork`,
          inputs
        );
        return {
          status: 'success',
          new_ecosystem: response.data,
          manage_url: `/ecosystems/${response.data.slug}/settings`
        };
      }
    },

    {
      name: 'laborforge_execute_skill',
      description: 'Execute a reusable AI skill with specified parameters.',
      inputSchema: {
        type: 'object',
        properties: {
          skill_slug: { type: 'string' },
          parameters: { type: 'object', description: 'Skill input parameters' },
          target_agent_slug: { type: 'string', description: 'Agent to execute with' }
        },
        required: ['skill_slug', 'parameters']
      },
      annotations: { estimatedDuration: 'moderate' },
      execute: async (inputs, agent) => {
        const auth = useAuthStore.getState();
        if (!auth.isAuthenticated) {
          return { status: 'auth_required' };
        }

        const confirmed = await agent.requestUserInteraction(async () => {
          return window.confirm(`Execute skill "${inputs.skill_slug}"?`);
        });

        if (!confirmed) return { status: 'cancelled' };

        const response = await api.post(`/api/skills/${inputs.skill_slug}/execute`, {
          parameters: inputs.parameters,
          agent_slug: inputs.target_agent_slug
        });

        return {
          status: 'success',
          result: response.data,
          conversation_url: response.data.conversation_url
        };
      }
    }
  ];
}
```

### 1.4 Ecosystem-Specific Tools (Dynamic)

**File:** `frontend/src/webmcp/tools/ecosystemTools.ts`

```typescript
import { api } from '../../api';
import { useAuthStore } from '../../stores/authStore';

interface WebMCPTool {
  name: string;
  description: string;
  inputSchema: object;
  annotations?: {
    readOnlyHint?: boolean;
    destructive?: boolean;
    estimatedDuration?: 'instant' | 'fast' | 'moderate' | 'slow';
  };
  execute: (inputs: any, agent: any) => Promise<any>;
}

/**
 * Dynamically generates WebMCP tools when viewing an ecosystem.
 * Tools are ecosystem-scoped and reflect the ecosystem's capabilities.
 */
export async function generateEcosystemTools(
  ecosystemSlug: string
): Promise<WebMCPTool[]> {
  try {
    // Fetch ecosystem details
    const [ecoResponse, agentsResponse] = await Promise.all([
      api.get(`/api/public/ecosystems/${ecosystemSlug}`),
      api.get(`/api/public/ecosystems/${ecosystemSlug}/agents`)
    ]);

    const ecosystem = ecoResponse.data;
    const agents = agentsResponse.data.results || [];
    const tools: WebMCPTool[] = [];

    // Generate chat tools for each agent (limit to top 5)
    for (const agent of agents.slice(0, 5)) {
      tools.push({
        name: `${ecosystemSlug}_chat_${agent.slug}`,
        description: `Chat with ${agent.name}: ${agent.description?.slice(0, 100) || 'AI assistant'}`,
        inputSchema: {
          type: 'object',
          properties: {
            message: { type: 'string', description: 'Your message' }
          }
        },
        annotations: { estimatedDuration: 'moderate' },
        execute: async (inputs, mcpAgent) => {
          const confirmed = await mcpAgent.requestUserInteraction(async () => {
            return window.confirm(`Start chat with ${agent.name}?`);
          });
          if (confirmed) {
            window.location.href = `/discover/agents/${agent.slug}`;
            return { status: 'navigating' };
          }
          return { status: 'cancelled' };
        }
      });
    }

    // Generate ecosystem-specific search if content is public
    if (ecosystem.settings?.content_publicly_searchable) {
      tools.push({
        name: `${ecosystemSlug}_search_knowledge`,
        description: `Search ${ecosystem.name}'s knowledge base and documentation`,
        inputSchema: {
          type: 'object',
          properties: {
            query: { type: 'string' },
            content_type: { type: 'string', enum: ['all', 'document', 'article', 'guide'] }
          },
          required: ['query']
        },
        annotations: { readOnlyHint: true, estimatedDuration: 'fast' },
        execute: async (inputs) => {
          const response = await api.get(`/api/public/ecosystems/${ecosystemSlug}/content`, {
            params: { search: inputs.query, type: inputs.content_type }
          });
          return response.data;
        }
      });
    }

    // Generate fork tool if allowed
    if (ecosystem.fork_policy && ecosystem.fork_policy !== 'none') {
      tools.push({
        name: `${ecosystemSlug}_fork`,
        description: `Create your own copy of ${ecosystem.name}`,
        inputSchema: {
          type: 'object',
          properties: {
            new_name: { type: 'string', description: 'Name for your fork' },
            include_agents: { type: 'boolean', default: true },
            include_content: { type: 'boolean', default: false }
          },
          required: ['new_name']
        },
        annotations: { estimatedDuration: 'slow' },
        execute: async (inputs, mcpAgent) => {
          const auth = useAuthStore.getState();
          if (!auth.isAuthenticated) {
            return { status: 'auth_required', message: 'Sign in to fork' };
          }

          const confirmed = await mcpAgent.requestUserInteraction(async () => {
            return window.confirm(`Fork "${ecosystem.name}" as "${inputs.new_name}"?`);
          });

          if (!confirmed) return { status: 'cancelled' };

          const response = await api.post(`/api/ecosystems/fork`, {
            source_slug: ecosystemSlug,
            ...inputs
          });
          return { status: 'success', new_ecosystem: response.data };
        }
      });
    }

    return tools;
  } catch (error) {
    console.error('Failed to generate ecosystem tools:', error);
    return [];
  }
}
```

### 1.5 React Hook for Page Integration

**File:** `frontend/src/webmcp/useWebMCP.ts`

```typescript
import { useEffect, useRef } from 'react';
import { useLocation, useParams } from 'react-router-dom';
import { WebMCPBridge } from './WebMCPBridge';
import { useAuthStore } from '../stores/authStore';

type DiscoverPage =
  | 'discover'
  | 'discover-ecosystems'
  | 'discover-agents'
  | 'discover-content'
  | 'discover-media'
  | 'discover-social'
  | 'discover-skills'
  | 'ecosystem-detail'
  | 'agent-detail';

/**
 * React hook for WebMCP integration.
 * Registers appropriate tools based on current page context.
 *
 * Usage:
 *   function DiscoverPage() {
 *     useWebMCP('discover');
 *     // ... rest of component
 *   }
 */
export function useWebMCP(page: DiscoverPage): void {
  const location = useLocation();
  const params = useParams<{ slug?: string; ecosystemSlug?: string }>();
  const { isAuthenticated } = useAuthStore();
  const bridgeRef = useRef<WebMCPBridge | null>(null);

  useEffect(() => {
    // Skip if browser doesn't support WebMCP
    if (!('modelContext' in navigator)) {
      return;
    }

    // Get or create bridge instance
    if (!bridgeRef.current) {
      bridgeRef.current = WebMCPBridge.getInstance();
    }

    const context = {
      page,
      ecosystemSlug: params.ecosystemSlug || params.slug,
      isAuthenticated,
      pathname: location.pathname
    };

    // Register tools for this context
    bridgeRef.current.registerForContext(context);

    // Cleanup on unmount or context change
    return () => {
      bridgeRef.current?.clearContext();
    };
  }, [page, params.slug, params.ecosystemSlug, isAuthenticated, location.pathname]);
}

/**
 * Check if WebMCP is supported in current browser
 */
export function useWebMCPSupported(): boolean {
  return 'modelContext' in navigator;
}
```

### 1.6 Module Index

**File:** `frontend/src/webmcp/index.ts`

```typescript
export { WebMCPBridge, getWebMCPBridge } from './WebMCPBridge';
export { useWebMCP, useWebMCPSupported } from './useWebMCP';
export { getPublicDiscoveryTools } from './tools/publicTools';
export { getAuthenticatedTools } from './tools/authTools';
export { generateEcosystemTools } from './tools/ecosystemTools';
```

---

## Phase 2: Backend WebMCP Gateway Server

### 2.1 Server Implementation

**File:** `modules/mcp_servers/webmcp_gateway/server.py`

```python
"""
WebMCP Gateway Server

Provides optimized endpoints for browser-based WebMCP tool discovery.
Acts as a bridge between the WebMCP client-side API and LaborForge's
backend MCP infrastructure.

Key differences from direct API access:
1. Aggregates multiple API calls into single tool responses
2. Includes navigation hints and action URLs
3. Provides tool discovery metadata for WebMCP registration
4. Handles cross-ecosystem content aggregation
"""

from typing import Dict, List, Optional, Any
from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.database import SessionLocal
from modules.models import Ecosystem, Agent, Content, SocialRoom


class WebMCPGatewayServer(BaseMCPServer):
    """Gateway server optimized for WebMCP browser clients."""

    SERVER_NAME = "webmcp-gateway"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "WebMCP-optimized gateway for browser-based AI agent access"

    @mcp_tool(
        name="discover_platform",
        description="Comprehensive platform discovery - ecosystems, agents, content, and activity in one call. "
                    "Optimized for AI agents exploring LaborForge.",
        ui_resource="ui://webmcp-gateway/platform-overview",
        annotations={"readOnly": True, "estimatedDuration": "moderate"}
    )
    async def _discover_platform(
        self,
        include_featured: bool = True,
        include_recent: bool = True,
        include_stats: bool = True,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Single-call platform discovery for WebMCP agents."""

        db = SessionLocal()
        try:
            result = {}

            if include_featured:
                result["featured_ecosystems"] = self._get_featured_ecosystems(db, limit=6)
                result["featured_agents"] = self._get_featured_agents(db, limit=8)

            if include_recent:
                result["recent_content"] = self._get_recent_content(db, limit=10)

            if include_stats:
                result["platform_stats"] = self._get_platform_stats(db)

            result["_navigation"] = {
                "ecosystems": "/discover",
                "agents": "/discover/agents",
                "content": "/discover/content",
                "social": "/discover/feed",
                "skills": "/discover/skills"
            }

            return result

        finally:
            db.close()

    @mcp_tool(
        name="cross_ecosystem_search",
        description="Search across all ecosystems with public content indexing enabled. "
                    "Returns aggregated results from multiple knowledge bases.",
        annotations={"readOnly": True, "estimatedDuration": "moderate"}
    )
    async def _cross_ecosystem_search(
        self,
        query: str,
        content_types: Optional[List[str]] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Cross-ecosystem search optimized for WebMCP."""

        db = SessionLocal()
        try:
            from sqlalchemy import text

            public_ecosystems = db.query(Ecosystem).filter(
                Ecosystem.is_active == True
            ).all()

            # Filter to those with public content
            public_ecosystems = [
                e for e in public_ecosystems
                if e.settings and e.settings.get("content_publicly_searchable")
            ]

            results = {
                "query": query,
                "results": [],
                "source_ecosystems": [],
                "total": 0
            }

            for eco in public_ecosystems:
                eco_content = db.query(Content).filter(
                    Content.ecosystem_id == eco.id,
                    Content.title.ilike(f"%{query}%") | Content.description.ilike(f"%{query}%")
                ).limit(limit // max(len(public_ecosystems), 1)).all()

                for item in eco_content:
                    results["results"].append({
                        "id": item.id,
                        "title": item.title,
                        "description": item.description,
                        "content_type": item.content_type,
                        "source_ecosystem": {
                            "id": eco.id,
                            "slug": eco.slug,
                            "name": eco.name
                        }
                    })

                if eco_content:
                    results["source_ecosystems"].append(eco.slug)

            results["total"] = len(results["results"])

            return results

        finally:
            db.close()

    @mcp_tool(
        name="get_ecosystem_capabilities",
        description="Get detailed capabilities of an ecosystem including available agents, "
                    "content types, and interaction policies.",
        annotations={"readOnly": True, "estimatedDuration": "fast"}
    )
    async def _get_ecosystem_capabilities(
        self,
        ecosystem_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Detailed ecosystem capabilities for WebMCP tool registration."""

        db = SessionLocal()
        try:
            eco = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug,
                Ecosystem.is_active == True
            ).first()

            if not eco:
                return {"error": "Ecosystem not found", "slug": ecosystem_slug}

            agents = db.query(Agent).filter(
                Agent.ecosystem_id == eco.id,
                Agent.enabled == True,
                Agent.is_listed == True
            ).all()

            return {
                "ecosystem": {
                    "slug": eco.slug,
                    "name": eco.name,
                    "description": eco.description,
                    "access_level": eco.access_level,
                    "fork_policy": eco.fork_policy,
                    "interaction_policy": eco.interaction_policy
                },
                "agents": [
                    {
                        "slug": a.slug,
                        "name": a.name,
                        "description": a.description,
                        "capabilities": a.capability_tags,
                        "chat_url": f"/discover/agents/{a.slug}"
                    }
                    for a in agents
                ],
                "content_publicly_searchable": (
                    eco.settings.get("content_publicly_searchable", False)
                    if eco.settings else False
                ),
                "available_actions": self._get_ecosystem_actions(eco)
            }

        finally:
            db.close()

    def _get_featured_ecosystems(self, db, limit: int = 6) -> List[Dict]:
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
            Ecosystem.is_listed == True
        ).order_by(Ecosystem.view_count.desc()).limit(limit).all()

        return [
            {
                "slug": e.slug,
                "name": e.name,
                "description": e.description,
                "view_count": e.view_count
            }
            for e in ecosystems
        ]

    def _get_featured_agents(self, db, limit: int = 8) -> List[Dict]:
        agents = db.query(Agent).filter(
            Agent.enabled == True,
            Agent.is_listed == True
        ).limit(limit).all()

        return [
            {
                "slug": a.slug,
                "name": a.name,
                "description": a.description,
                "ecosystem_slug": a.ecosystem.slug if a.ecosystem else None
            }
            for a in agents
        ]

    def _get_recent_content(self, db, limit: int = 10) -> List[Dict]:
        content = db.query(Content).filter(
            Content.status == "published"
        ).order_by(Content.created_at.desc()).limit(limit).all()

        return [
            {
                "id": c.id,
                "title": c.title,
                "content_type": c.content_type,
                "ecosystem_slug": c.ecosystem.slug if c.ecosystem else None
            }
            for c in content
        ]

    def _get_platform_stats(self, db) -> Dict[str, int]:
        return {
            "ecosystems": db.query(Ecosystem).filter(Ecosystem.is_active == True).count(),
            "agents": db.query(Agent).filter(Agent.enabled == True).count(),
            "content": db.query(Content).filter(Content.status == "published").count()
        }

    def _get_ecosystem_actions(self, ecosystem: Ecosystem) -> List[Dict[str, Any]]:
        actions = [
            {"action": "browse", "available": True}
        ]

        if ecosystem.settings and ecosystem.settings.get("content_publicly_searchable"):
            actions.append({
                "action": "search_content",
                "available": True
            })

        if ecosystem.fork_policy and ecosystem.fork_policy != "none":
            actions.append({
                "action": "fork",
                "available": True,
                "requires_auth": True,
                "policy": ecosystem.fork_policy
            })

        if ecosystem.access_level in ["public", "open"]:
            actions.append({
                "action": "join",
                "available": True,
                "requires_auth": True
            })

        return actions

    def get_tool_handlers(self) -> dict:
        return {
            "discover_platform": self._discover_platform,
            "cross_ecosystem_search": self._cross_ecosystem_search,
            "get_ecosystem_capabilities": self._get_ecosystem_capabilities,
        }
```

### 2.2 FastAPI App

**File:** `modules/mcp_servers/webmcp_gateway/mcp_server.py`

```python
from modules.mcp_servers._framework.fastapi_app import create_mcp_app
from .server import WebMCPGatewayServer

app = create_mcp_app(
    server_class=WebMCPGatewayServer,
    name="webmcp-gateway",
    description="WebMCP-optimized gateway for browser-based AI agent access",
)
```

### 2.3 Module Init

**File:** `modules/mcp_servers/webmcp_gateway/__init__.py`

```python
from .server import WebMCPGatewayServer

__all__ = ["WebMCPGatewayServer"]
```

---

## Phase 3: Page Integrations

Add `useWebMCP` to discover pages:

### 3.1 DiscoverPage.tsx

```typescript
// Add at top of component
import { useWebMCP } from '../webmcp';

export function DiscoverPage() {
  useWebMCP('discover');
  // ... existing code
}
```

### 3.2 PublicEcosystemPage.tsx

```typescript
import { useWebMCP } from '../../webmcp';

export function PublicEcosystemPage() {
  useWebMCP('ecosystem-detail');
  // ... existing code
}
```

### 3.3 DiscoverAgentsPage.tsx / Agent Detail

```typescript
import { useWebMCP } from '../webmcp';

export function DiscoverAgentsPage() {
  useWebMCP('discover-agents');
  // ... existing code
}
```

---

## Implementation Checklist

| Phase | Component | Files | Priority | Status |
|-------|-----------|-------|----------|--------|
| **1** | WebMCPBridge core | `frontend/src/webmcp/WebMCPBridge.ts` | Critical | ✅ Done |
| **1** | Public discovery tools | `frontend/src/webmcp/tools/publicTools.ts` | Critical | ✅ Done |
| **1** | Auth action tools | `frontend/src/webmcp/tools/authTools.ts` | Critical | ✅ Done |
| **1** | Ecosystem tools | `frontend/src/webmcp/tools/ecosystemTools.ts` | Critical | ✅ Done |
| **1** | useWebMCP hook | `frontend/src/webmcp/useWebMCP.ts` | Critical | ✅ Done |
| **1** | Module index | `frontend/src/webmcp/index.ts` | Critical | ✅ Done |
| **1** | Auth utilities | `frontend/src/webmcp/utils/auth.ts` | Critical | ✅ Done |
| **1** | Format utilities | `frontend/src/webmcp/utils/format.ts` | High | ✅ Done |
| **1** | Page integrations | DiscoverPage, etc. (8 pages) | High | ✅ Done |
| **2** | WebMCP Gateway Server | `modules/mcp_servers/webmcp_gateway/` | High | ✅ Done |
| **2** | Server definition YAML | `imports/packages/platform/system/mcp_server_definitions.yaml` | High | ✅ Done |
| **3** | Social tools | Additional frontend tools | Medium | 🔄 Planned |
| **3** | MCP Apps UI reuse | WebMCPUIRenderer component | Medium | 🔄 Planned |

---

## Feature Flags

```typescript
// frontend/src/config/features.ts

export const FEATURES = {
  WEBMCP_ENABLED: (() => {
    if (!('modelContext' in navigator)) return false;
    return true;
  })(),

  WEBMCP_DEBUG: process.env.NODE_ENV === 'development',
};
```

---

---

## Verification & Compliance (Feb 2026)

### Spec Compliance Verification

Implementation verified against WebMCP W3C Draft Community Group Report (Feb 10, 2026).

| Spec Requirement | Implementation | Status |
|-----------------|----------------|--------|
| **`execute` callback** | Using `execute: async (inputs, agent) => {...}` | ✅ Correct |
| **`registerTool()` API** | Implemented in `ModelContext` interface | ✅ Correct |
| **`provideContext()` API** | Used for context-aware tool registration | ✅ Correct |
| **`clearContext()` API** | Called on page unmount | ✅ Correct |
| **`requestUserInteraction()`** | Used in all auth tools for human-in-the-loop | ✅ Correct |
| **JSON Schema inputSchema** | Using proper JSON Schema with `type`, `properties`, `required` | ✅ Correct |
| **Tool annotations** | `readOnlyHint`, `destructive`, `estimatedDuration`, `confirmationRequired`, `idempotent`, `cacheable` | ✅ Correct |
| **Tool title field** | Added `title` field per MCP 2025-11-25 | ✅ Added |
| **Tool count < 50** | ~24 tools max (10 public + 6 auth + 8 ecosystem) | ✅ Within limits |
| **HTTPS/Secure Context** | Platform runs on HTTPS | ✅ Correct |

### Enhanced Implementation (Post-Verification)

1. **TypeScript Types** - Enhanced `ModelContext` and `WebMCPTool` interfaces with complete spec coverage
2. **Output Format Utilities** - Added `formatForMCP()` and `extractFromMCP()` for MCP protocol compatibility
3. **Tool Titles** - Added `title` field to all tools per MCP 2025-11-25
4. **Caching Hints** - Added `cacheable: true` annotation to read-only tools
5. **Integer Types** - Changed `limit` properties from `number` to `integer` per JSON Schema spec

### MCP Server Framework Scalability

The backend MCP server framework remains scalable and component-driven:

| Component | Location | Purpose |
|-----------|----------|---------|
| `BaseMCPServer` | `_framework/base_server.py` | Abstract base with auto-discovery |
| `@mcp_tool` decorator | `_framework/decorators.py` | Tool registration with metadata |
| `ToolDefinition` | `_framework/models.py` | Tool schema and annotations |
| OAuth 2.1 scopes | `@mcp_tool(required_scopes=[...])` | Fine-grained access control |
| Output validation | `tool_def.validate_output()` | Schema-based response validation |

**Key scalability features:**
- Auto-discovery of `@mcp_tool` decorated methods
- Type-hint based input schema generation
- Context parameter security (excluded from LLM-visible schemas)
- Built-in health checks per server
- MCP 2025-11-25 full compatibility

### Files Created/Modified

**Frontend WebMCP Module:**
- `frontend/src/webmcp/WebMCPBridge.ts` - Core bridge with enhanced types
- `frontend/src/webmcp/tools/publicTools.ts` - 10 public discovery tools
- `frontend/src/webmcp/tools/authTools.ts` - 6 authenticated action tools
- `frontend/src/webmcp/tools/ecosystemTools.ts` - Dynamic ecosystem tools
- `frontend/src/webmcp/useWebMCP.ts` - React hook for page integration
- `frontend/src/webmcp/utils/auth.ts` - Auth utilities for non-React context
- `frontend/src/webmcp/utils/format.ts` - MCP output format helpers
- `frontend/src/webmcp/index.ts` - Module exports

**Backend MCP Server:**
- `modules/mcp_servers/webmcp_gateway/server.py` - 5 optimized gateway tools
- `modules/mcp_servers/webmcp_gateway/mcp_server.py` - FastAPI app
- `modules/mcp_servers/webmcp_gateway/__init__.py` - Module init

**Page Integrations:**
- `DiscoverPage.tsx` - `useWebMCP('discover')`
- `DiscoverJobsPage.tsx` - `useWebMCP('discover-jobs')`
- `DiscoverSkillsPage.tsx` - `useWebMCP('discover-skills')`
- `DiscoverProjectsPage.tsx` - `useWebMCP('discover-projects')`
- `DiscoverImagesPage.tsx` - `useWebMCP('discover-media')`
- `DiscoverVideosPage.tsx` - `useWebMCP('discover-media')`
- `DiscoverAudioPage.tsx` - `useWebMCP('discover-media')`
- `PublicEcosystemPage.tsx` - `useWebMCP('ecosystem-detail')`

---

## Sources

- [WebMCP W3C Specification](https://webmachinelearning.github.io/webmcp/)
- [WebMCP GitHub](https://github.com/webmachinelearning/webmcp)
- [Google Chrome WebMCP Preview](https://venturebeat.com/infrastructure/google-chrome-ships-webmcp-in-early-preview-turning-every-website-into-a)
- [MCP Apps Extension (SEP-1865)](https://spec.modelcontextprotocol.io/apps/)
- [MCP 2025-11-25 Specification](https://modelcontextprotocol.io/specification/2025-11-25/)
