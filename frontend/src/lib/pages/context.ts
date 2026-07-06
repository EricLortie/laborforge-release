/**
 * Runtime context handed to section components by the SectionRenderer.
 *
 * Descriptors (see `types.ts`) carry only authorable content. Everything that
 * is live, per-request, or environment-dependent — fetched `/api/public/*`
 * data, auth state, navigation, voice capability — flows through this object
 * instead, so a descriptor stays portable and seedable.
 *
 * Types are intentionally permissive (`any[]` for feed rows) to match the
 * existing landing-page data shapes and avoid widening the typecheck budget.
 * Tightening these is tracked as follow-up, not Phase 0.
 */

import type { OrbitingAgent } from '../../components/landing/OrbitingAgents'
import type { CostMetrics } from '../../types/platformMetrics'

/** Normalised public platform stats (the shape LandingPage builds today). */
export interface PublicStats {
  ecosystems: number
  agents: number
  content: number
  conversations: number
  messages: number
  tool_calls: number
  job_installs: number
  social_rooms: number
  mcp_servers: number
  tasks_completed: number
  memories_total: number
  skills: number
  workflows: number
  workflow_runs: number
  costs: CostMetrics | null
  users: number
}

/** Live data the data-bound sections read. */
export interface SectionData {
  /** Raw normalised stats, or null when the fetch failed (hides the bar). */
  publicStats: PublicStats | null
  /** Whether public cost metrics may be surfaced (transparency opt-in). */
  showCostMetrics: boolean

  systemEcosystems: any[]
  featuredEcosystems: any[]
  myEcoIds: number[]

  publicAgents: any[]
  platformContent: any[]
  nonPlatformContent: any[]

  publicRooms: any[]
  publicRoomsPending: boolean
  publicRoomsError: boolean

  publicJobs: any[]
  publicSkills: any[]

  /** Hero constellation. */
  orbitingAgents: OrbitingAgent[]
  voiceChatAvailable: boolean
}

/** The full context object passed to every section render. */
export interface SectionContext {
  isAuthenticated: boolean
  /** Intent-aware navigation (wraps navigateWithIntent + router navigate). */
  navigate: (to: string) => void
  data: SectionData
}
