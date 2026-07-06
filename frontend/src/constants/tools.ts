import { getToolRegistry, type ToolRegistry } from '../api'
// src/constants/tools.ts



export type ToolKey = string // Now dynamic - any tool_id from backend

export interface ToolOption {
  key: ToolKey
  label: string
  description: string
  implemented: boolean
  category: string
  provider?: string
}

export interface ToolCategory {
  label: string
  options: ToolOption[]
}

// Dynamic tool categories that will be populated from backend
export let TOOL_CATEGORIES: ToolCategory[] = []

// Cache for tool registry data
let toolRegistryCache: ToolRegistry[] | null = null
let toolRegistryCacheTime: number = 0
const CACHE_TTL = 5 * 60 * 1000 // 5 minutes

/**
 * Fetch tools from backend and organize them into categories
 */
export async function fetchToolCategories(): Promise<ToolCategory[]> {
  try {
    // Check cache first
    const now = Date.now()
    if (toolRegistryCache && (now - toolRegistryCacheTime) < CACHE_TTL) {
      return TOOL_CATEGORIES
    }

    // Fetch from backend
    const response = await getToolRegistry({ include_unimplemented: false })
    const tools = response.data
    toolRegistryCache = tools
    toolRegistryCacheTime = now

    // Group tools by category
    const categoryMap = new Map<string, ToolRegistry[]>()
    
    tools.forEach((tool: ToolRegistry) => {
      const category = tool.category || 'Other'
      if (!categoryMap.has(category)) {
        categoryMap.set(category, [])
      }
      categoryMap.get(category)!.push(tool)
    })

    // Convert to ToolCategory format
    TOOL_CATEGORIES = Array.from(categoryMap.entries()).map(([category, categoryTools]) => ({
      label: category,
      options: categoryTools.map(tool => ({
        key: tool.tool_id,
        label: tool.name,
        description: tool.description || tool.prompt_template || 'No description available',
        implemented: tool.implemented,
        category: tool.category,
        provider: tool.provider
      }))
    }))

    return TOOL_CATEGORIES
  } catch (error) {
    console.error('Failed to fetch tool categories:', error)
    // Return fallback categories if API fails
    return getFallbackToolCategories()
  }
}

/**
 * Fallback tool categories for when API is unavailable
 */
function getFallbackToolCategories(): ToolCategory[] {
  return [
    {
      label: 'System Tools',
      options: [
        { 
          key: 'tavily_search_tool', 
          label: 'Tavily Search', 
          description: 'Search the web for current information, news, weather, and real-time data',
          implemented: true,
          category: 'System Tools'
        },
        { 
          key: 'browser_tool', 
          label: 'Web Browser', 
          description: 'Browse and read content from specific websites',
          implemented: true,
          category: 'System Tools'
        },
        { 
          key: 'wikipedia_tool', 
          label: 'Wikipedia Search', 
          description: 'Search Wikipedia for factual information',
          implemented: true,
          category: 'System Tools'
        },
      ],
    },
    {
      label: 'Vector/RAG Tools',
      options: [
        {
          key: 'vector_upload_document_tool',
          label: 'Document Upload',
          description: 'Upload and process documents for vector storage and retrieval',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_search_documents_tool',
          label: 'Document Search',
          description: 'Search through vectorized documents using semantic similarity',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_get_similar_documents_tool',
          label: 'Similar Documents',
          description: 'Find documents similar to a given document or query',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_get_collection_stats_tool',
          label: 'Collection Statistics',
          description: 'Get statistics and metadata about vector collections',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_list_documents_tool',
          label: 'List Documents',
          description: 'List all documents in a vector collection with metadata',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_delete_document_tool',
          label: 'Delete Document',
          description: 'Remove documents from vector collections',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_get_chunk_context_tool',
          label: 'Chunk Context',
          description: 'Get a document chunk with surrounding context for better understanding',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_navigate_document_tool',
          label: 'Document Navigation',
          description: 'Navigate through document chunks (forward/backward)',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
        {
          key: 'vector_synthesize_knowledge_tool',
          label: 'Knowledge Synthesis',
          description: 'Combine multiple chunks into synthesized knowledge',
          implemented: true,
          category: 'Vector/RAG Tools'
        },
      ],
    },
  ]
}

/**
 * Get all implemented tools (now dynamic)
 */
export async function getImplementedTools(): Promise<ToolKey[]> {
  const categories = await fetchToolCategories()
  return categories
    .flatMap(category => category.options)
    .filter(tool => tool.implemented)
    .map(tool => tool.key)
}

/**
 * Get tool information by key (now dynamic)
 */
export async function getToolInfo(key: ToolKey): Promise<ToolOption | undefined> {
  const categories = await fetchToolCategories()
  return categories
    .flatMap(category => category.options)
    .find(tool => tool.key === key)
}

/**
 * Check if a tool is implemented (now dynamic)
 */
export async function isToolImplemented(key: ToolKey): Promise<boolean> {
  const toolInfo = await getToolInfo(key)
  return toolInfo?.implemented ?? false
}

/**
 * Get tool categories synchronously (for immediate use)
 */
export function getToolCategoriesSync(): ToolCategory[] {
  return TOOL_CATEGORIES
}

/**
 * Get implemented tools synchronously (for immediate use)
 */
export function getImplementedToolsSync(): ToolKey[] {
  return TOOL_CATEGORIES
    .flatMap(category => category.options)
    .filter(tool => tool.implemented)
    .map(tool => tool.key)
}

/**
 * Check if a tool is implemented synchronously (for immediate use)
 */
export function isToolImplementedSync(key: ToolKey): boolean {
  const toolInfo = TOOL_CATEGORIES
    .flatMap(category => category.options)
    .find(tool => tool.key === key)
  return toolInfo?.implemented ?? false
}

/**
 * Synchronous equivalent of `getToolInfo`: looks up in the statically-imported
 * TOOL_CATEGORIES without going through the dynamic category fetch. Use for
 * render-time lookups where we can't await a promise.
 */
export function getToolInfoSync(key: ToolKey): ToolOption | undefined {
  return TOOL_CATEGORIES
    .flatMap(category => category.options)
    .find(tool => tool.key === key)
}
