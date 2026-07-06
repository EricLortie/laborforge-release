
export interface JobReleaseRead {
  id: number;
  version: string;
}

export interface JobTemplateRead {
  id: number;
  owner_ecosystem_id: number | null;
  slug: string;
  display_name: string;
  description?: string | null;
  category?: string | null;
  visibility: string;
  assignability: string;
  mcp_requirements: Record<string, any>;
  tool_policy: Record<string, any>;
  scheduled_tasks: Array<Record<string, any>>;
  is_published: boolean;
  latest_release?: JobReleaseRead | null;
  installed: boolean;
}

export interface JobInstallRead {
  id: number;
  ecosystem_id: number;
  release_id: number;
  status: string;
  install_config_overrides: Record<string, any>;
  template: JobTemplateRead;
  release: JobReleaseRead;
}

export interface AgentJobAssignmentRead {
  id: number;
  agent_id: number;
  job_install_id: number;
  stack_order: number;
  assignment_overrides: Record<string, any>;
  job_install: JobInstallRead;
}

export interface AgentJobAssignmentUpsert {
  job_install_id: number;
  stack_order: number;
  assignment_overrides?: Record<string, any>;
}

// =============================================================================
// Public Jobs Discovery Types
// =============================================================================

/**
 * AI-generated summary of a job template
 * Provides human-friendly descriptions for laypeople
 */
export interface JobSummary {
  title: string // Human-friendly title (e.g., "Memory & Recall")
  summary: string // Plain-English description of what the capability does
  key_points?: string[] // User benefits (e.g., "Remembers your preferences")
  tags?: string[] // Keywords for discoverability
  use_cases?: string[] // Example use cases
}

/**
 * Public job template from catalog
 */
export interface PublicJobTemplate {
  id: number
  slug: string
  display_name: string
  description?: string
  category: string // core, advanced, creation, system
  visibility: string
  tool_count: number
  scheduled_task_count: number
  enabled_task_count: number
  install_count: number // how many ecosystems have installed
  agent_count: number // how many agents have assigned
  summary?: JobSummary | null // AI-generated human-friendly summary
}

/**
 * Public job install (template installed in an ecosystem)
 */
export interface PublicJobInstall {
  id: number
  status: string
  template: {
    id: number
    slug: string
    display_name: string
    description?: string
    category: string
    visibility: string
    tool_count: number
    scheduled_task_count: number
    enabled_task_count: number
    summary?: JobSummary | null // AI-generated human-friendly summary
  }
  release: {
    id: number
    version: string
  }
  agent_count: number // agents in this ecosystem with this job
}

/**
 * Job in an agent's job stack
 */
export interface PublicAgentJob {
  job_install_id: number
  stack_order: number
  job_slug: string
  job_display_name: string
  job_category?: string
  job_description?: string
  job_version?: string | null
  scheduled_tasks_enabled_count?: number
  next_scheduled_run_at?: string | null
}

/**
 * Response from GET /api/public/jobs
 */
export interface PublicJobsCatalogResponse {
  total: number
  skip: number
  limit: number
  results: PublicJobTemplate[]
}

/**
 * Response from GET /api/public/ecosystems/{slug}/jobs
 */
export interface PublicEcosystemJobsResponse {
  ecosystem_id: number
  ecosystem_slug: string
  total: number
  results: PublicJobInstall[]
}

/**
 * Job category colors for UI
 */
export const JOB_CATEGORY_COLORS: Record<string, { bg: string; text: string; glow: string }> = {
  core: {
    bg: 'rgba(0, 188, 212, 0.15)',
    text: 'var(--game-primary)',
    glow: 'var(--game-primary-glow)',
  },
  advanced: {
    bg: 'rgba(255, 152, 0, 0.15)',
    text: 'var(--game-warning)',
    glow: 'rgba(255, 152, 0, 0.5)',
  },
  creation: {
    bg: 'rgba(76, 175, 80, 0.15)',
    text: 'var(--game-success)',
    glow: 'rgba(76, 175, 80, 0.5)',
  },
  system: {
    bg: 'rgba(244, 67, 54, 0.15)',
    text: 'var(--game-error)',
    glow: 'rgba(244, 67, 54, 0.5)',
  },
  knowledge: {
    bg: 'rgba(156, 39, 176, 0.15)',
    text: 'var(--game-accent, #9c27b0)',
    glow: 'rgba(156, 39, 176, 0.5)',
  },
  integration: {
    bg: 'rgba(33, 150, 243, 0.15)',
    text: '#2196f3',
    glow: 'rgba(33, 150, 243, 0.5)',
  },
}

/**
 * Get category color config with fallback
 */
const DEFAULT_CATEGORY_COLOR = {
  bg: 'rgba(158, 158, 158, 0.15)',
  text: 'var(--game-text-secondary)',
  glow: 'rgba(158, 158, 158, 0.5)',
}

export function getJobCategoryColor(category: string | undefined | null): { bg: string; text: string; glow: string } {
  if (!category) return DEFAULT_CATEGORY_COLOR
  return JOB_CATEGORY_COLORS[category] || DEFAULT_CATEGORY_COLOR
}
